"""Emit the selected namespace Secret documents to the operator's kubectl stdin."""

from base64 import b64encode
import json
from pathlib import Path
import sys

ROOT = Path("/run/ump")
NAMES = """
postgres-admin registry-db runtime-db registration artifact artifact-auth broker bus-admin client
dispatcher runtime runtime-auth object extractor analyzer classifier aggregator echo cognitive cognitive-test
studio studio-test infrastructure
""".split()
print(json.dumps({
    "apiVersion": "v1", "kind": "List", "items": [
        {"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
         "metadata": {"name": f"ump-{name}", "namespace": sys.argv[1]},
         "data": {key.name: b64encode(key.read_bytes()).decode("ascii")
                  for key in (ROOT / ("admin" if name == "postgres-admin" else name)).iterdir()}}
        for name in NAMES
    ],
}))
