"""Owner-scoped knowledge retrieval and consented memory."""

from datetime import timedelta
from hashlib import sha256
import math
import re
from typing import Protocol
import unicodedata
from uuid import uuid5, NAMESPACE_URL

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.contracts import check
from services.distributed.wire import now, stamp, validate_text
from .store import event, fingerprint, open_db


class Embeddings(Protocol):
    def embed(self, text: str) -> list[float]: ...


FAMILIES = {"estadistica": "statistics", "estadisticas": "statistics", "analisis": "analysis",
            "informe": "report", "documento": "document", "palabras": "words", "normalizar": "normalize"}
STOP = {"the", "of", "and", "for", "una", "las", "los", "del", "que", "para", "con", "esta"}


class FeatureHash:
    """Small reproducible lexical vectors. No learned semantic model is implied."""

    def embed(self, text):
        normalized = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
        vector = [0.0] * 96
        for word in re.findall(r"\w{2,}", normalized):
            if word in STOP:
                continue
            hashed = sha256(FAMILIES.get(word, word).encode()).digest()
            vector[int.from_bytes(hashed[:2], "big") % len(vector)] += 1 if hashed[2] & 1 else -1
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector


def split(content):
    # Split on whitespace when practical without discarding text or exceeding chunk width.
    chunks = []
    while content:
        end = len(content) if len(content) <= 480 else content.rfind(" ", 0, 480)
        if end <= 0:
            end = min(480, len(content))
        chunks.append(content[:end])
        content = content[end:]
    return chunks


def ingest(owner, document, embeddings=FeatureHash()):
    check("cognitive-document", document)
    validate_text(document)
    raw = document["content"]
    if not raw.strip():
        raise HTTPException(422, "Document text is empty")
    with open_db() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078044))", (document["document_id"],))
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078041))", (owner,))
        previous = db.execute("SELECT owner,hash,title,sensitivity FROM cognitive.documents WHERE id=%s",
                              (document["document_id"],)).fetchone()
        digest = sha256(raw.encode()).hexdigest()
        if previous:
            if (previous["owner"], previous["hash"], previous["title"], previous["sensitivity"]) != (
                owner, digest, document["title"], document["sensitivity"]
            ):
                raise HTTPException(409, "Document identifier conflict")
            return {"document_id": document["document_id"], "content_hash": digest}
        count = db.execute("SELECT count(*) AS n FROM cognitive.documents WHERE owner=%s AND expires_at>now()", (owner,)).fetchone()["n"]
        if count >= 20:
            raise HTTPException(429, "Document retention quota reached")
        db.execute("""
            INSERT INTO cognitive.documents(id,owner,title,sensitivity,hash,expires_at) VALUES (%s,%s,%s,%s,%s,%s)
        """, (document["document_id"], owner, document["title"], document["sensitivity"], digest,
              now() + timedelta(hours=document["retention_hours"])))
        with db.cursor() as cursor:
            cursor.executemany("INSERT INTO cognitive.chunks VALUES (%s,%s,%s,%s,%s)", [
                (document["document_id"], index, text, sha256(text.encode()).hexdigest(), embeddings.embed(text))
                for index, text in enumerate(split(raw))
            ])
        event(db, owner, "knowledge.indexed", state="indexed")
    return {"document_id": document["document_id"], "content_hash": digest}


def read_source(db, owner, document_id):
    row = db.execute("""
        SELECT d.id,d.hash, string_agg(c.content,'' ORDER BY c.position) AS content, d.created_at
        FROM cognitive.documents d JOIN cognitive.chunks c ON c.document_id=d.id
        WHERE d.owner=%s AND d.id=%s AND d.expires_at>now() GROUP BY d.id
    """, (owner, document_id)).fetchone()
    if not row or sha256(row["content"].encode()).hexdigest() != row["hash"]:
        raise HTTPException(404, "Document unavailable")
    return row


def retrieve(db, owner, query, *, limit=4, embeddings=FeatureHash()):
    vector = embeddings.embed(query)
    # Scope the SQL search before scoring or returning candidates.
    rows = db.execute("""
        SELECT d.id,d.created_at,c.position,c.content,c.hash,c.embedding
        FROM cognitive.documents d JOIN cognitive.chunks c ON c.document_id=d.id
        WHERE d.owner=%s AND d.expires_at>now() ORDER BY d.id,c.position
    """, (owner,)).fetchall()
    matches = []
    for item in rows:
        score = sum(a * b for a, b in zip(vector, item["embedding"]))
        if score >= 0.05 and sha256(item["content"].encode()).hexdigest() == item["hash"]:
            matches.append({
                "source_id": str(item["id"]), "document_id": str(item["id"]), "chunk_id": item["position"],
                "source_reference": f"urn:ump:document:{item['id']}:chunk:{item['position']}",
                "access_policy": "owner-only", "timestamp": stamp(item["created_at"]),
                "content_hash": item["hash"], "relevance_score": round(score, 4), "content": item["content"],
            })
    return sorted(matches, key=lambda match: -match["relevance_score"])[:limit]


def document_delete(owner, document_id):
    check("uuid", document_id)
    with open_db() as db:
        if not db.execute("DELETE FROM cognitive.documents WHERE id=%s AND owner=%s", (document_id, owner)).rowcount:
            raise HTTPException(404, "Document unavailable")
        event(db, owner, "knowledge.deleted", state="deleted")


def remember(owner, data):
    check("cognitive-memory", data)
    validate_text(data)
    with open_db() as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078045))", (data["memory_id"],))
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,721078042))", (owner,))
        current = db.execute("SELECT * FROM cognitive.memories WHERE id=%s FOR UPDATE", (data["memory_id"],)).fetchone()
        body = Jsonb({"content": data["content"]})
        until = now() + timedelta(hours=data["retention_hours"])
        if not current:
            if "version" in data:
                raise HTTPException(409, "Memory version not found")
            count = db.execute("""
                SELECT count(*) AS n FROM cognitive.memories WHERE owner=%s AND expires_at>now() AND kind IN ('fact','preference')
            """, (owner,)).fetchone()["n"]
            if count >= 30:
                raise HTTPException(429, "Memory retention quota reached")
            db.execute("""
                INSERT INTO cognitive.memories(id,owner,kind,body,sensitivity,source,confidence,expires_at)
                VALUES (%s,%s,%s,%s,%s,'explicit-consent',0.5,%s)
            """, (data["memory_id"], owner, data["kind"], body, data["sensitivity"], until))
            version = 1
        else:
            if current["owner"] != owner or current["kind"] != data["kind"] or current["version"] != data.get("version"):
                raise HTTPException(409, "Memory version conflict")
            version = current["version"] + 1
            db.execute("""
                UPDATE cognitive.memories SET body=%s,version=%s,sensitivity=%s,expires_at=%s,updated_at=now() WHERE id=%s
            """, (body, version, data["sensitivity"], until, data["memory_id"]))
        event(db, owner, "memory.updated" if current else "memory.created", state="stored")
    return {"memory_id": data["memory_id"], "version": version}


def memories(owner):
    with open_db() as db:
        rows = db.execute("""
            SELECT id AS memory_id,owner AS owner_id,kind AS memory_type,body,version,sensitivity,source,confidence,
                   evidence_reference,expires_at AS expiration,created_at,updated_at
            FROM cognitive.memories WHERE owner=%s AND expires_at>now() ORDER BY updated_at DESC LIMIT 60
        """, (owner,)).fetchall()
        event(db, owner, "memory.retrieved", state="retrieved")
    return [row | {"access_policy": "owner-only"} for row in rows]


def forget(owner, memory_id):
    check("uuid", memory_id)
    with open_db() as db:
        if not db.execute("DELETE FROM cognitive.memories WHERE id=%s AND owner=%s", (memory_id, owner)).rowcount:
            raise HTTPException(404, "Memory unavailable")
        event(db, owner, "memory.deleted", state="deleted")


def saved_procedure(db, owner, depth):
    procedure_id = uuid5(NAMESPACE_URL, f"ump:procedure:{owner}:{depth}")
    return db.execute("""
        SELECT body,version FROM cognitive.memories WHERE id=%s AND owner=%s AND kind='procedure' AND expires_at>now()
    """, (procedure_id, owner)).fetchone()


def retain(db, row, evaluation, signature, steps):
    owner = row["owner"]
    depth = row["document"]["analysis_depth"]
    until = now() + timedelta(days=7)
    reference = evaluation["evidence_references"][-1]
    experience_id = uuid5(NAMESPACE_URL, f"ump:experience:{row['id']}")
    db.execute("""
        INSERT INTO cognitive.memories(id,owner,kind,body,sensitivity,source,confidence,evidence_reference,expires_at)
        VALUES (%s,%s,'episodic',%s,'private','accepted-evaluation',1,%s,%s) ON CONFLICT DO NOTHING
    """, (experience_id, owner, Jsonb({
        "objective_id": str(row["objective"]["objective_id"]), "workflow_id": evaluation["workflow_id"],
        "criteria": evaluation["acceptance_criteria_results"], "meter": row["meter"], "binding_digest": fingerprint(signature),
    }), reference, until))
    procedure_id = uuid5(NAMESPACE_URL, f"ump:procedure:{owner}:{depth}")
    event(db, owner, "procedure.proposed", request=row, state="evaluated")
    body = {"profile": depth, "signature": signature, "plan_policy": "pure-only", "steps": steps}
    db.execute("""
        INSERT INTO cognitive.memories(id,owner,kind,body,sensitivity,source,confidence,evidence_reference,expires_at)
        VALUES (%s,%s,'procedure',%s,'private','validated-workflow',1,%s,%s)
        ON CONFLICT (id) DO UPDATE SET body=excluded.body,evidence_reference=excluded.evidence_reference,
            expires_at=excluded.expires_at,updated_at=now(),
            version=cognitive.memories.version + (cognitive.memories.body IS DISTINCT FROM excluded.body)::int
    """, (procedure_id, owner, Jsonb(body), reference, until))
    event(db, owner, "procedure.validated", request=row, state="validated")
