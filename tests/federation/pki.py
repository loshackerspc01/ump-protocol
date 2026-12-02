"""Generate ephemeral test-only PKI and disjoint Compose network overlays."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys

ROOT, TAG, RANGE, TOPOLOGY = sys.argv[1:]
root = Path(ROOT)
instances = "ab" if TOPOLOGY == "two" else "abc"
ports = ("reference registry-db runtime-db bus artifacts s3 artifact-db dispatcher-db direct "
         "federation-db federation-workers")
optional = "factory-db oci factory-test cognitive-db studio-db studio-ui studio-edge"
caps = {"a": [], "b": ["classifier"], "c": ["analyzer"]}
if TOPOLOGY == "two":
    caps["b"].append("analyzer")


def openssl(*args):
    subprocess.run(["openssl", *map(str, args)], cwd=root, check=True, capture_output=True)


def host(lane):
    return f"ump-{TAG}-{lane}-edge"


openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
        "-subj", "/CN=UMP Federation Development CA", "-days", "1", "-keyout", "ca.key", "-out", "ca.pem",
        "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
fingerprints = {}
for lane in instances:
    directory = root / lane
    directory.mkdir()
    key, cert, request = (directory / file for file in ("key.pem", "cert.pem", "request.csr"))
    extensions = directory / "extensions"
    extensions.write_text(f"subjectAltName=DNS:{host(lane)}\nextendedKeyUsage=serverAuth,clientAuth\n"
                          "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n")
    openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-subj", f"/CN={host(lane)}", "-out", request, "-keyout", key)
    openssl("x509", "-req", "-in", request, "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
            "-days", "1", "-out", cert, "-extfile", extensions)
    (directory / "ca.pem").write_bytes((root / "ca.pem").read_bytes())
    fingerprints[lane] = sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    # The scratch parent is restricted to the invoking user. Each container mounts only its own directory.
    key.chmod(0o644)
    request.unlink()
    extensions.unlink()
(root / "ca.key").unlink()

expiry = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat().replace("+00:00", "Z")
for index, lane in enumerate(instances):
    peers = instances[1:] if lane == "a" else "a"
    config = {
        "identity": {"instance_id": f"ump-{lane}", "instance_name": "UMP Instance " + lane.upper(),
                     "protocol_versions": ["0.7"], "public_identity": fingerprints[lane],
                     "trust_domain": f"domain-{lane}", "environment_id": "local-test", "region": f"region-{lane}",
                     "identity_expiration": expiry, "supported_features": ["discovery", "execution", "artifact-transfer"],
                     "status": "ACTIVE"},
        "exports": caps[lane], "peer_limit": 8, "local_owners": ["client", "tenant-a.client"] if lane == "a" else [],
        "routes": {kind: f"ump-{other}" for other in peers for kind in caps[other]} if lane == "a" else {},
        "peers": {f"ump-{other}": {"host": host(other), "fingerprint": fingerprints[other], "region": f"region-{other}",
                                  "trust_domain": f"domain-{other}", "imports": caps[other], "exports": caps[lane],
                                  "expiration": expiry} for other in peers},
    }
    (root / lane / "config.json").write_text(json.dumps(config, indent=2))
    names = (ports + (" " + optional if lane == "a" else "")).split()
    overlay = ["networks:"]
    for offset, name in enumerate(names):
        slot = index * 48 + offset
        overlay.extend((f"  {name}:", "    ipam:", "      config:",
                        f"        - subnet: {RANGE}.{slot // 8}.{slot % 8 * 32}/27"))
    (root / f"{lane}.yaml").write_text("\n".join(overlay) + "\n")


# Project-private runtime state stays separate. The instances share only copies of the same built code.
images = {
    "app": "migrate registry runtime orchestrator outbox-dispatcher bus-init artifact-store federation federation-peer "
           "extractor analyzer classifier aggregator fed-proxy-classifier fed-proxy-analyzer "
           "fed-export-classifier fed-export-analyzer normalizer cognitive studio-api",
    "mesh-init": "mesh-init", "secrets": "secrets", "postgres": "postgres", "nats": "nats",
    "object-storage": "object-storage", "tools": "tools", "studio-web": "studio-web", "studio-tests": "studio-tests",
}
origin_only = {"normalizer", "cognitive", "studio-api", "studio-web", "studio-tests"}
for lane in instances:
    with (root / f"{lane}.yaml").open("a") as overlay:
        overlay.write("services:\n")
        for image, services in images.items():
            for service in services.split():
                if lane != "a" and service in origin_only:
                    continue
                overlay.write(f"  {service}:\n    image: ump7-test-{TAG}:{image}\n")
