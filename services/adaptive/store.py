"""Bounded experiments and owner-scoped operational records."""

from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from services.common import connect
from services.contracts import check
from services.distributed.wire import now
from . import model

ROLE = "ump_adaptive"
VALIDATOR = "ump_adaptive_validator"
POLICY = "ump_adaptive_policy"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def db(role=ROLE):
    return connect(role)


def audit(connection, owner, kind, subject):
    value = model.event_record(kind, subject, uuid4())
    connection.execute(
        "INSERT INTO adaptive.audit(owner,message_id,event,subject_id) VALUES (%s,%s,%s,%s) ON CONFLICT(owner,event,subject_id) DO NOTHING",
        (owner, value["message_id"], value["event"], value["subject_id"]),
    )


def lock(connection, key):
    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 721078050))", (str(key),))


def scoped(connection, table, identifier, owner):
    check("uuid", str(identifier))
    allowed = {"runs", "experiments", "proposals"}
    if table not in allowed:
        raise ValueError("Unavailable adaptive table")
    row = connection.execute(f"SELECT * FROM adaptive.{table} WHERE id=%s AND owner=%s", (identifier, owner)).fetchone()
    if not row or (table == "runs" and row["expires_at"] <= now()):
        raise HTTPException(404, "Adaptive record unavailable")
    return row


def active(connection, owner):
    return connection.execute("""
        SELECT a.*,p.candidate,p.baseline,p.expires_at FROM adaptive.activations a
        JOIN adaptive.proposals p ON p.id=a.proposal_id WHERE a.owner=%s
    """, (owner,)).fetchone()


def regression(connection, owner, proposal_id, since):
    return connection.execute("""
        SELECT r.id,t.status,t.duration_ms FROM adaptive.runs r JOIN adaptive.telemetry t ON t.workflow_id=r.id
        WHERE r.owner=%s AND r.proposal_id=%s AND r.kind='active' AND r.created_at>%s AND t.status='FAILED'
        ORDER BY r.created_at DESC LIMIT 1
    """, (owner, proposal_id, since)).fetchone()


def run_row(connection, identifier, owner, kind, fixture, plan, *, experiment=None, proposal=None, position=0, source=None,
            pins=None, requested_cache=False):
    config = {"plan": plan, "bindings": pins} if pins else {"plan": plan}
    return connection.execute("""
        INSERT INTO adaptive.runs(id,owner,experiment_id,proposal_id,kind,dataset,position,definition,
                                  source_workflow_id,outcome,requested_cache)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
    """, (identifier, owner, experiment, proposal, kind, fixture, position, Jsonb(config), source,
          "COMPLETED" if source else "QUEUED", requested_cache)).fetchone()


def propose(owner):
    with db() as connection:
        lock(connection, owner)
        rows = connection.execute("""
            SELECT r.id,t.duration_ms,r.dataset,t.tasks FROM adaptive.runs r JOIN adaptive.telemetry t ON t.workflow_id=r.id
            WHERE r.owner=%s AND r.kind='observation' AND r.outcome='COMPLETED' AND t.status='COMPLETED'
            ORDER BY r.created_at DESC LIMIT 30
        """, (owner,)).fetchall()
        by_fixture = {row["dataset"]: row for row in reversed(rows)}
        client = model.runtime_client()
        qualified = {}
        for fixture, row in by_fixture.items():
            artifact = next((task["artifact"] for task in row["tasks"] if task["task_id"] == "report"), None)
            if artifact and model.verified_report(client, artifact, fixture):
                qualified[fixture] = row
        if len(qualified) < 3:
            raise HTTPException(409, "Three distinct successful observations are required")
        baseline, candidate = model.blueprint(1), model.blueprint(2)
        evidence = [str(qualified[key]["id"]) for key in sorted(qualified)]
        fingerprint = model.fingerprint([baseline, candidate, evidence])
        row = connection.execute("""
            INSERT INTO adaptive.proposals(id,owner,baseline,candidate,evidence,fingerprint)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(owner,fingerprint) DO NOTHING RETURNING *
        """, (uuid4(), owner, Jsonb(baseline), Jsonb(candidate), Jsonb(evidence), fingerprint)).fetchone()
        if not row:
            return connection.execute("SELECT * FROM adaptive.proposals WHERE owner=%s AND fingerprint=%s",
                                      (owner, fingerprint)).fetchone()
        audit(connection, owner, "recommendation.created", row["id"])
        audit(connection, owner, "optimization.proposed", row["id"])
        return row


def create_experiment(owner, specification):
    check("adaptive-experiment", specification)
    with db() as connection:
        lock(connection, specification["experiment_id"])
        lock(connection, owner)
        row = connection.execute("SELECT * FROM adaptive.experiments WHERE id=%s", (specification["experiment_id"],)).fetchone()
        if row:
            if row["owner"] != owner or row["specification"] != specification:
                raise HTTPException(409, "Experiment identifier conflict")
            return row
        proposal = scoped(connection, "proposals", specification["proposal_id"], owner)
        if proposal["expires_at"] <= now():
            raise HTTPException(409, "Optimization has expired")
        if specification["max_workflows"] < 2 * specification["pairs"]:
            raise HTTPException(422, "Paired holdout exceeds the workflow budget")
        exists = connection.execute("""
            SELECT 1 FROM adaptive.experiments WHERE owner=%s AND state IN ('QUEUED','RUNNING')
        """, (owner,)).fetchone()
        if exists:
            raise HTTPException(429, "An experiment is already in progress")
        row = connection.execute("""
            INSERT INTO adaptive.experiments(id,owner,proposal_id,specification,deadline)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
        """, (specification["experiment_id"], owner, proposal["id"], Jsonb(specification),
              now() + timedelta(seconds=specification["deadline_seconds"]))).fetchone()
        position = 0
        for idx, fixture in enumerate(model.HOLDOUT[:specification["pairs"]]):
            for kind in (("baseline", "candidate") if idx % 2 == 0 else ("candidate", "baseline")):
                identity = model.uid(row["id"], f"{fixture}:{kind}")
                run_row(connection, identity, owner, kind, fixture, proposal[kind], experiment=row["id"],
                        proposal=proposal["id"], position=position)
                position += 1
        audit(connection, owner, "experiment.created", row["id"])
        return row


def create_run(owner, document):
    check("adaptive-run", document)
    identity = document["run_id"]
    fixture = document["fixture"]
    observation = fixture.startswith("observation-")
    reuse = document.get("reuse_artifact", False)
    with db() as connection:
        lock(connection, identity)
        lock(connection, owner)
        existing = connection.execute("SELECT * FROM adaptive.runs WHERE id=%s", (identity,)).fetchone()
        if existing:
            if (existing["owner"] != owner or existing["dataset"] != fixture or existing["experiment_id"]
                    or existing["requested_cache"] != reuse):
                raise HTTPException(409, "Run identifier conflict")
            return existing
        count = connection.execute("""
            SELECT count(*) AS total FROM adaptive.runs WHERE owner=%s AND experiment_id IS NULL
                AND created_at>now()-interval '1 minute'
        """, (owner,)).fetchone()["total"]
        if count >= 15:
            raise HTTPException(429, "Adaptive run quota reached")
        selected = None if observation else active(connection, owner)
        if selected and selected["expires_at"] <= now():
            selected = None
        if selected and regression(connection, owner, selected["proposal_id"], selected["activated_at"]):
            raise HTTPException(409, "Active procedure suspended pending policy rollback")
        profiles = {}
        if selected:
            evaluation = connection.execute("SELECT report FROM adaptive.evaluations WHERE experiment_id=%s", (selected["experiment_id"],)).fetchone()
            for arm in ("baseline", "candidate"):
                stats = evaluation["report"][arm]
                profiles[arm] = {"samples": stats["samples"], "median_ms": stats["median_ms"],
                                 "success_rate": stats["successful"] / stats["samples"]}
        eligible = {"baseline", "candidate"} if profiles else {"baseline"}
        use_candidate = model.choose(eligible, profiles) == "candidate"
        plan = selected["candidate"] if use_candidate else model.blueprint(1)
        kind = "observation" if observation else "active"
        proposal = selected["proposal_id"] if use_candidate else None
        client = model.runtime_client()
        _, pins = model.definition(client, identity, fixture, plan)
        source = None
        if reuse and not observation and model.cache_enabled():
            entries = connection.execute("""
                SELECT r.id,t.tasks FROM adaptive.runs r JOIN adaptive.telemetry t ON t.workflow_id=r.id
                WHERE r.owner=%s AND r.kind='active' AND r.outcome='COMPLETED' AND r.dataset=%s AND r.definition=%s
                    AND r.created_at>now()-interval '10 minutes' AND r.proposal_id IS NOT DISTINCT FROM %s
                ORDER BY r.created_at DESC LIMIT 1
            """, (owner, fixture, Jsonb({"plan": plan,"bindings": pins}), proposal)).fetchone()
            if entries:
                artifact = next((task["artifact"] for task in entries["tasks"] if task["task_id"] == "report" and task["artifact"]), None)
                if artifact and model.verified_report(client, artifact, fixture):
                    source, kind = entries["id"], "cache"
        row = run_row(connection, identity, owner, kind, fixture, plan, proposal=proposal, source=source, pins=pins, requested_cache=reuse)
        if source:
            audit(connection, owner, "artifact.reused", row["id"])
        return row
