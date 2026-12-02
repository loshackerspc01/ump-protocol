"""Export and verify the bounded artifact inventory of a quiesced lab."""

from base64 import b64decode, b64encode
import json
import sys
from uuid import UUID

from services.artifacts.app import BUCKET, storage
from services.distributed.wire import MAX_ARTIFACT_BYTES, digest

MAX_OBJECTS = 1024
MAX_DOCUMENT = 8 * 1024 * 1024


def read(client, key):
    with client.get_object(Bucket=BUCKET, Key=key)["Body"] as body:
        data = body.read(MAX_ARTIFACT_BYTES + 1)
    if len(data) > MAX_ARTIFACT_BYTES:
        raise ValueError("Artifact exceeds size limit")
    return data


def capture(client):
    rows = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for item in page.get("Contents", []):
            key = item["Key"]
            if str(UUID(key)) != key or len(rows) == MAX_OBJECTS:
                raise ValueError("Unexpected keys or size of lab inventory")
            data = read(client, key)
            rows[key] = {"sha256": digest(data), "data": b64encode(data).decode("ascii")}
    if not rows:
        raise ValueError("Lab backup should contain at least one artifact")
    return rows


def restore(client, rows):
    if not 0 < len(rows) <= MAX_OBJECTS:
        raise ValueError("Unexpected size of lab inventory")
    for key, row in rows.items():
        data = b64decode(row["data"], validate=True)
        if str(UUID(key)) != key or len(data) > MAX_ARTIFACT_BYTES or digest(data) != row["sha256"]:
            raise ValueError("Artifact backup integrity check failed")
        client.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType="application/json")
    if capture(client) != rows:
        raise ValueError("Restored object inventory differs from backup")
    print(len(rows))


def main():
    client = storage()
    if sys.argv[1] == "capture":
        payload = json.dumps(capture(client), sort_keys=True)
        if len(payload) > MAX_DOCUMENT:
            raise ValueError("Lab backup exceeds its transfer limit")
        print(payload)
    elif sys.argv[1] == "restore":
        payload = sys.stdin.buffer.read(MAX_DOCUMENT + 1)
        if len(payload) > MAX_DOCUMENT:
            raise ValueError("Lab backup exceeds its transfer limit")
        restore(client, json.loads(payload))
    else:
        raise ValueError("Unknown backup operation")


if __name__ == "__main__":
    main()
