"""Pinned mTLS transport and a scoped local Federation SDK."""

from dataclasses import dataclass, field
from hashlib import sha256
from hmac import compare_digest
import http.client
import json
import re
import ssl
from urllib.parse import quote

from .ai import ClientError, outbound


@dataclass(frozen=True)
class PeerTransport:
    host: str
    fingerprint: str
    certificate: str
    key: str
    ca: str

    def call(self, path, *, method="GET", body=None):
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,126}", self.host) or not re.fullmatch(
                r"^/[a-z0-9/-]{1,90}$", path):
            raise ValueError("Invalid preconfigured federation endpoint or operation")
        context = ssl.create_default_context(cafile=self.ca)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(self.certificate, self.key)
        connection = http.client.HTTPSConnection(self.host, 8443, timeout=2.5, context=context)
        try:
            connection.connect()
            identity = sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            if not compare_digest(identity, self.fingerprint):
                raise ClientError(403)
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else None
            connection.request(method, "/federation/v1" + path, body=data,
                               headers={"Accept": "application/json", "Content-Type": "application/json"})
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                raise ClientError(response.status if response.status >= 400 else 502)
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ClientError(502)
            return json.loads(raw)
        except ssl.SSLCertVerificationError as exc:
            raise ClientError(403) from exc
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            raise ClientError(503) from exc
        finally:
            connection.close()


@dataclass(frozen=True)
class FederationClient:
    token: str = field(repr=False)
    host: str = "federation"

    def call(self, path, *, method="GET", body=None):
        raw, _ = outbound(self.host, "/federation/local" + path, token=self.token, method=method, body=body)
        return json.loads(raw)

    def snapshot(self):
        return self.call("/snapshot")

    def executions(self, workflow, owner):
        return self.call("/executions/" + quote(str(workflow), safe="") + "?owner=" + quote(owner, safe=""))

    def revoke_peer(self, peer):
        return self.call("/peers/" + quote(peer, safe="") + "/revoke", method="POST")
