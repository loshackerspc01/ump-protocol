"""Start the single-node S3 reference with private key material."""

import os
from pathlib import Path

root = Path("/run/ump/object")
for variable, name in (("GARAGE_DEFAULT_ACCESS_KEY", "access"), ("GARAGE_DEFAULT_SECRET_KEY", "secret")):
    os.environ[variable] = (root / name).read_text().strip()
os.environ["GARAGE_DEFAULT_BUCKET"] = "ump-artifacts"
os.environ["GARAGE_CONFIG_FILE"] = str(root / "garage.toml")
os.execv("/garage", ["/garage", "server", "--single-node", "--default-bucket"])
