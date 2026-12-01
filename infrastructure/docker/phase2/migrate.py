"""Run ordered, immutable development migrations as a one-shot database owner."""

from hashlib import sha256
import os
from pathlib import Path

import psycopg
from psycopg import sql

from services.common import secret

with psycopg.connect(host="postgres", dbname="ump", user="postgres", password=secret("admin/password"), connect_timeout=5) as db:
    db.execute("SELECT pg_advisory_xact_lock(721078020)")
    db.execute("CREATE TABLE IF NOT EXISTS ump_migrations (version text PRIMARY KEY, checksum text NOT NULL)")
    roles = ("artifact", "dispatcher")
    paths = list(Path(__file__).parent.glob("*.sql"))
    if os.environ.get("UMP_FACTORY") == "1":
        roles += ("factory", "builder", "validator", "policy", "controller")
        paths += list(Path("/app/phase3").glob("*.sql"))
    if os.environ.get("UMP_COGNITIVE") == "1":
        roles += ("cognitive",)
        paths += list(Path("/app/phase4").glob("*.sql"))
    if os.environ.get("UMP_ADAPTIVE") == "1":
        if os.environ.get("UMP_COGNITIVE") != "1":
            raise RuntimeError("The adaptive profile requires the cognitive schema")
        roles += ("adaptive", "adaptive_validator", "adaptive_policy")
        paths += list(Path("/app/phase5").glob("*.sql"))
    if os.environ.get("UMP_STUDIO") == "1":
        roles += ("studio",)
        paths += list(Path("/app/phase6").glob("*.sql"))
    if os.environ.get("UMP_FEDERATION") == "1":
        roles += ("federation",)
        paths += list(Path("/app/phase7").glob("*.sql"))
    for role in roles:
        name = f"ump_{role}"
        directory = role.replace("_", "-")
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone():
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(secret(f"{directory}/password"))
            ))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE ump TO {}").format(sql.Identifier(name)))
    for path in sorted(paths):
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        previous = db.execute("SELECT checksum FROM ump_migrations WHERE version = %s", (path.name,)).fetchone()
        if previous is not None:
            if previous[0] != digest:
                raise RuntimeError(f"Applied migration changed: {path.name}")
            continue
        db.execute(data.decode())
        db.execute("INSERT INTO ump_migrations VALUES (%s, %s)", (path.name, digest))
        print(f"Applied {path.name}")
