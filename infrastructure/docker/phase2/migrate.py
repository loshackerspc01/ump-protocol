"""Run ordered, immutable development migrations as a one-shot database owner."""

from hashlib import sha256
from pathlib import Path

import psycopg
from psycopg import sql

from services.common import secret

with psycopg.connect(host="postgres", dbname="ump", user="postgres", password=secret("admin/password"), connect_timeout=5) as db:
    db.execute("SELECT pg_advisory_xact_lock(721078020)")
    db.execute("CREATE TABLE IF NOT EXISTS ump_migrations (version text PRIMARY KEY, checksum text NOT NULL)")
    for role in ("artifact", "dispatcher"):
        name = f"ump_{role}"
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone():
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(secret(f"{role}/password"))
            ))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE ump TO {}").format(sql.Identifier(name)))
    for path in sorted(Path(__file__).parent.glob("*.sql")):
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
