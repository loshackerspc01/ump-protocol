"""Independent, engine-free trusted image builder."""

from datetime import timedelta
import json
import signal
import sys
from tempfile import TemporaryFile
from uuid import uuid4

from fastapi import HTTPException

from services.common import connect
from services.distributed.wire import now
from . import oci
from .store import event, get_build, get_request, lock, verified_candidate

ROLE = "ump_builder"
LEASE = 75


def claim(request_id):
    with connect(ROLE) as db:
        lock(db, request_id)
        record = get_request(db, request_id, active=True)
        candidate = verified_candidate(db, request_id)
        prior = db.execute("SELECT * FROM factory.builds WHERE request_id=%s", (request_id,)).fetchone()
        if prior and prior["state"] == "BUILT":
            return record, candidate, None, prior
        if prior and prior["state"] == "BUILDING" and prior["lease_until"] > now():
            raise HTTPException(409, "Build lease is active")
        attempts = 1 if not prior else prior["attempts"] + 1
        if attempts > record["document"]["generation_budget"]["builds"]:
            raise HTTPException(409, "Build budget exhausted")
        lease = uuid4()
        until = now() + timedelta(seconds=LEASE)
        db.execute("""
            INSERT INTO factory.builds (request_id,state,attempts,lease_until,lease_id)
            VALUES (%s,'BUILDING',%s,%s,%s)
            ON CONFLICT (request_id) DO UPDATE SET state='BUILDING',attempts=excluded.attempts,
                  lease_until=excluded.lease_until,lease_id=excluded.lease_id
        """, (request_id, attempts, until, lease))
        event(db, record["document"], "build.requested", "building", source="builder")
        event(db, record["document"], "build.started", "building", source="builder")
    return record, candidate, lease, None


def build(request_id, base_digest):
    oci.path(base_digest)
    record, candidate, lease, prior = claim(request_id)
    if prior:
        # Drain the caller's image stream before returning so Docker save can finish.
        remaining = oci.MAX_ARCHIVE
        while block := sys.stdin.buffer.read(1024 * 1024):
            remaining -= len(block)
            if remaining < 0:
                raise ValueError("Input archive exceeds budget")
        if prior["base_digest"] != base_digest:
            raise ValueError("A built request cannot change its SDK digest")
        return {"image_digest": prior["image_digest"], "config_digest": prior["config_digest"]}
    try:
        with TemporaryFile(dir="/tmp") as archive:
            while block := sys.stdin.buffer.read(1024 * 1024):
                if archive.tell() + len(block) > oci.MAX_ARCHIVE:
                    raise ValueError("SDK base archive exceeds build budget")
                archive.write(block)
            archive.seek(0)
            image_digest, config_digest = oci.assemble(archive, base_digest, request_id, candidate)
        with connect(ROLE) as db:
            lock(db, request_id)
            get_request(db, request_id, active=True)
            updated = db.execute("""
                UPDATE factory.builds SET state='BUILT',image_digest=%s,config_digest=%s,base_digest=%s
                WHERE request_id=%s AND lease_id=%s AND state='BUILDING' AND lease_until>now()
            """, (image_digest, config_digest, base_digest, request_id, lease))
            if not updated.rowcount:
                raise HTTPException(409, "Build lease expired")
            event(db, record["document"], "build.completed", "built", source="builder", image_digest=image_digest)
    except Exception:
        with connect(ROLE) as db:
            lock(db, request_id)
            updated = db.execute("""
                UPDATE factory.builds SET state='FAILED'
                WHERE request_id=%s AND lease_id=%s AND state='BUILDING'
            """, (request_id, lease))
            if updated.rowcount:
                event(db, record["document"], "build.failed", "failed", source="builder")
        raise
    return {"image_digest": image_digest, "config_digest": config_digest}


def build_with_timeout(request_id, base_digest):
    def expired(signum, frame):
        raise TimeoutError("Builder exceeded its execution budget")

    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, LEASE - 2)
    try:
        return build(request_id, base_digest)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def main():
    command, request_id, *args = sys.argv[1:]
    if command == "build":
        print(json.dumps(build_with_timeout(request_id, *args)))
    elif command == "claim-test":
        # Acquires the same real lease without sending source or bytes to any executor.
        _, _, lease, _ = claim(request_id)
        print(lease)
    elif command == "identity":
        with connect(ROLE) as db:
            get_request(db, request_id, active=True)
            verified_candidate(db, request_id)
            row = get_build(db, request_id)
            print(row["config_digest"], row["image_digest"])
    elif command in {"export", "export-approved"}:
        with connect(ROLE) as db:
            get_request(db, request_id, active=True)
            row = get_build(db, request_id)
        repo = oci.APPROVED if command == "export-approved" else oci.CANDIDATES
        oci.export(repo, row["image_digest"], f"ump-factory-candidate:{request_id}", sys.stdout.buffer)
    else:
        raise SystemExit("Unknown builder command")


if __name__ == "__main__":
    try:
        main()
    except HTTPException as exc:
        raise SystemExit(f"HTTP {exc.status_code}: {exc.detail}") from None
