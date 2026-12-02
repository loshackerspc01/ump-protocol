"""Create disposable namespace credentials using the same initializers as Compose."""

import json
import os
from pathlib import Path
import runpy
from secrets import token_urlsafe
import sys

ROOT = Path("/run/ump")
NS, REPLICAS = sys.argv[1:3]
DIRECTORIES = """
admin registry runtime registration artifact artifact-auth broker bus-admin client observer dispatcher runtime-auth object extractor
analyzer classifier aggregator echo cognitive cognitive-test cognitive-reporter external studio studio-test infrastructure
""".split()
for name in DIRECTORIES:
    (ROOT / name).mkdir(mode=0o700, exist_ok=True)

os.environ.update(UMP_COGNITIVE="1", UMP_STUDIO="1")
runpy.run_path("/source/infrastructure/docker/init_secrets.py")
runpy.run_path("/source/infrastructure/docker/phase2/init_mesh.py")
for role in ("registry", "runtime"):
    directory = ROOT / f"{role}-db"
    directory.mkdir(mode=0o700, exist_ok=True)
    (directory / "password").write_bytes((ROOT / role / "password").read_bytes())

(ROOT / "infrastructure/token").write_text(token_urlsafe(32) + "\n", encoding="ascii")
if REPLICAS == "3":
    path = ROOT / "broker/nats.conf"
    config = json.loads(path.read_text())
    password = token_urlsafe(32)
    config["cluster"] = {
        "name": "ump",
        "listen": "0.0.0.0:6222",
        "authorization": {"user": "route", "password": password},
        "routes": [f"nats://route:{password}@nats-{i}.nats-peers.{NS}.svc.cluster.local:6222" for i in range(3)],
    }
    path.write_text(json.dumps(config), encoding="ascii")
