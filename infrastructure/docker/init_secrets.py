"""Initialize private Compose volumes with persistent, independently generated secrets."""

import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile

for location in ("admin/password", "registry/password", "runtime/password", "registration/token"):
    path = Path("/run/ump") / location
    if path.exists():
        continue
    # Publish only after the complete secret has been flushed. A hard link avoids replacing
    # a credential if another initializer created it concurrently.
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="ascii") as pending:
        pending.write(token_urlsafe(32) + "\n")
        pending.flush()
        os.fsync(pending.fileno())
        try:
            os.link(pending.name, path)
        except FileExistsError:
            pass
