"""Restricted OCI distribution client and deterministic image assembly."""

import gzip
from hashlib import sha256
import http.client
import io
import json
import re
import tarfile
from urllib.parse import urlsplit

from services.common import json_bytes

CANDIDATES = "ump/candidates"
APPROVED = "ump/approved"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"
LAYER = "application/vnd.oci.image.layer.v1.tar"
MAX_ARCHIVE = 160 * 1024 * 1024
MAX_BLOB = 64 * 1024 * 1024
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
WORKER_CMD = ["python", "/app/factory-worker/src/main.py"]
WORKER_ENV = ["PATH=/usr/local/bin:/usr/bin:/bin", "PYTHONPATH=/app/src:/app",
              "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1"]


def checksum(data):
    return "sha256:" + sha256(data).hexdigest()


def path(digest):
    if not DIGEST.fullmatch(digest):
        raise ValueError("Invalid OCI digest")
    return "blobs/sha256/" + digest.split(":")[1]


def descriptor(data, media_type):
    return {"digest": checksum(data), "size": len(data), "mediaType": media_type}


def member(archive, name, limit=MAX_BLOB):
    if name.startswith("/") or ".." in name.split("/"):
        raise ValueError("Unsafe OCI archive member")
    record = archive.getmember(name)
    if not record.isfile() or record.size > limit:
        raise ValueError("OCI member exceeds allowed type or size")
    with archive.extractfile(record) as source:
        return source.read()


def add(archive, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o444
    archive.addfile(info, io.BytesIO(data))


def layer(bundle):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, content in sorted(bundle.items()):
            add(archive, "app/factory-worker/" + name, content.encode())
    raw = stream.getvalue()
    return gzip.compress(raw, compresslevel=6, mtime=0), checksum(raw)


def request(method, url, data=None, *, content_type="application/octet-stream", limit=1024 * 1024):
    connection = http.client.HTTPConnection("oci-registry", 5000, timeout=12)
    try:
        connection.request(method, url, body=data, headers={"Content-Type": content_type, "Accept": MANIFEST})
        response = connection.getresponse()
        value = response.read(limit + 1)
        if len(value) > limit:
            raise ValueError("Registry response exceeds configured budget")
        return response.status, dict((key.lower(), val) for key, val in response.getheaders()), value
    finally:
        connection.close()


def upload(repo, meta, data):
    name = meta["digest"]
    path(name)
    if len(data) != meta["size"] or checksum(data) != name:
        raise ValueError("Blob does not match OCI descriptor")
    status, _, _ = request("HEAD", f"/v2/{repo}/blobs/{name}")
    if status == 200:
        return
    status, headers, _ = request("POST", f"/v2/{repo}/blobs/uploads/", b"")
    if status != 202:
        raise ValueError("Registry did not begin blob upload")
    location = urlsplit(headers["location"])
    if not location.path.startswith(f"/v2/{repo}/blobs/uploads/"):
        raise ValueError("Registry returned an unrelated upload location")
    url = f"{location.path}?{location.query}&digest={name}"
    status, headers, _ = request("PUT", url, data)
    if status != 201 or headers.get("docker-content-digest") != name:
        raise ValueError("Registry rejected the blob")


def publish(repo, tag, manifest):
    data = json_bytes(manifest)
    status, headers, _ = request("PUT", f"/v2/{repo}/manifests/{tag}", data, content_type=MANIFEST)
    if status != 201 or headers.get("docker-content-digest") != checksum(data):
        raise ValueError("Registry rejected the image manifest")
    return checksum(data)


def image(repo, image_digest):
    path(image_digest)
    status, headers, data = request("GET", f"/v2/{repo}/manifests/{image_digest}")
    if status != 200 or headers.get("docker-content-digest") != image_digest or checksum(data) != image_digest:
        raise ValueError("Exact image manifest unavailable")
    record = json.loads(data)
    if record.get("mediaType") != MANIFEST or record.get("schemaVersion") != 2:
        raise ValueError("Unexpected OCI manifest type")
    return record, data


def blob(repo, meta):
    ident = meta["digest"]
    path(ident)
    if not 1 <= meta["size"] <= MAX_BLOB:
        raise ValueError("OCI descriptor exceeds allowed size")
    status, _, result = request("GET", f"/v2/{repo}/blobs/{ident}", limit=meta["size"])
    if status != 200 or len(result) != meta["size"] or checksum(result) != ident:
        raise ValueError("OCI blob failed integrity verification")
    return result


def base_matches(archive, pinned, config_digest, layer_names):
    if pinned == config_digest:
        return True
    # With the containerd image store, Docker can report an OCI index/manifest ID.
    root = json.loads(member(archive, "index.json", 64 * 1024))
    pending = [(meta, False) for meta in root["manifests"]]
    count = 0
    while pending:
        count += 1
        if count > 32:
            raise ValueError("SDK image index exceeds traversal budget")
        meta, matched = pending.pop()
        data = member(archive, path(meta["digest"]), 64 * 1024)
        if checksum(data) != meta["digest"] or len(data) != meta["size"]:
            raise ValueError("SDK image index descriptor failed verification")
        record = json.loads(data)
        matched = matched or meta["digest"] == pinned
        if "manifests" in record:
            pending.extend((item, matched) for item in record["manifests"])
        elif matched and record.get("config", {}).get("digest") == config_digest:
            if [path(item["digest"]) for item in record["layers"]] == layer_names:
                return True
    return False


def assemble(base, pinned_base, request_id, candidate, *, persist=True):
    path(pinned_base)
    with tarfile.open(fileobj=base, mode="r:*") as archive:
        manifest_list = json.loads(member(archive, "manifest.json", 64 * 1024))
        if len(manifest_list) != 1:
            raise ValueError("Provide exactly one trusted SDK image")
        spec = manifest_list[0]
        config_data = member(archive, spec["Config"], 64 * 1024)
        if not base_matches(archive, pinned_base, checksum(config_data), spec["Layers"]):
            raise ValueError("SDK image ID differs from the operator-pinned value")
        config = json.loads(config_data)
        if config["os"] != "linux" or config["config"].get("User") != "999:999":
            raise ValueError("Unexpected SDK base platform or user")
        if config["architecture"] not in {"amd64", "arm64"} or len(spec["Layers"]) > 24:
            raise ValueError("SDK base exceeds the supported platform or layer budget")
        if len(spec["Layers"]) != len(config["rootfs"]["diff_ids"]):
            raise ValueError("SDK image has incomplete filesystem metadata")

        layers = []
        for name in spec["Layers"]:
            data = member(archive, name)
            if name.startswith("blobs/sha256/") and name != path(checksum(data)):
                raise ValueError("SDK layer digest mismatch")
            meta = descriptor(data, LAYER + ("+gzip" if data.startswith(b"\x1f\x8b") else ""))
            if persist:
                upload(CANDIDATES, meta, data)
            layers.append(meta)

    contents, diff_id = layer(candidate["bundle"])
    appended = descriptor(contents, LAYER + "+gzip")
    if persist:
        upload(CANDIDATES, appended, contents)
    layers.append(appended)
    config["rootfs"]["diff_ids"].append(diff_id)
    config.setdefault("history", []).append({"created_by": "UMP trusted offline OCI layer assembly"})
    config.pop("created", None)
    # Inherit filesystem layers only. The execution config belongs to the trusted recipe.
    config["config"] = {
        "User": "999:999", "WorkingDir": "/app", "Cmd": WORKER_CMD,
        "Env": WORKER_ENV,
    }
    config_data = json_bytes(config)
    config_meta = descriptor(config_data, CONFIG)
    if persist:
        upload(CANDIDATES, config_meta, config_data)
    manifest = {
        "schemaVersion": 2, "mediaType": MANIFEST, "config": config_meta, "layers": layers,
        "annotations": {"org.opencontainers.image.base.digest": pinned_base,
                        "org.ump.candidate.digest": candidate["digest"]},
    }
    manifest_digest = publish(CANDIDATES, request_id, manifest) if persist else checksum(json_bytes(manifest))
    return manifest_digest, config_meta["digest"]


def promote(image_digest, tag):
    manifest, _ = image(CANDIDATES, image_digest)
    for item in [manifest["config"], *manifest["layers"]]:
        upload(APPROVED, item, blob(CANDIDATES, item))
    if publish(APPROVED, tag, manifest) != image_digest:
        raise ValueError("Promotion changed the image digest")


def forget_approved(image_digest):
    path(image_digest)
    status, _, _ = request("DELETE", f"/v2/{APPROVED}/manifests/{image_digest}")
    if status not in {202, 404}:
        raise ValueError("Registry could not retire the approved manifest")


def export(repo, image_digest, tag, output):
    manifest, raw = image(repo, image_digest)
    config = manifest["config"]
    with tarfile.open(fileobj=output, mode="w|", format=tarfile.USTAR_FORMAT) as archive:
        add(archive, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        reference = descriptor(raw, MANIFEST)
        reference["annotations"] = {"io.containerd.image.name": f"docker.io/library/{tag}",
                                    "org.opencontainers.image.ref.name": tag.rsplit(":", 1)[1]}
        add(archive, "index.json", json_bytes({
            "schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": [reference]
        }))
        add(archive, path(image_digest), raw)
        add(archive, "manifest.json", json_bytes([{"Config": path(config["digest"]), "RepoTags": [tag],
                                                   "Layers": [path(item["digest"]) for item in manifest["layers"]]}]))
        for item in [config, *manifest["layers"]]:
            add(archive, path(item["digest"]), blob(repo, item))
