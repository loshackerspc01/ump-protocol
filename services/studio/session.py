"""Owner-scoped browser identities and their separate existing UMP credentials."""

from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from hmac import compare_digest
import json
import os
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import Depends, Header, HTTPException, Request, Response

from services.common import connect, secret
from services.distributed.wire import now

ROLE = "ump_studio"
COOKIE = "ump_studio"
EXPIRY = 3600
ATTEMPTS = []
GUARD = Lock()


@dataclass(frozen=True)
class Session:
    actor: str
    owner: str
    role: str
    digest: str
    csrf: str


def db():
    return connect(ROLE)


def secrets_map():
    return json.loads(secret("studio/accounts.json"))


def upstream_tokens(owner):
    return json.loads(secret("studio/upstream.json"))[owner]


def digest(raw):
    return sha256(raw.encode()).hexdigest()


def origin(request):
    # The browser-facing reverse proxy overwrites this header. The BFF is not published.
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    expected = f"{scheme}://{request.headers.get('host', '')}"
    if request.headers.get("origin") != expected:
        raise HTTPException(403, "Studio requires a same-origin request")


def login(request, response, body):
    origin(request)
    if body.keys() != {"token"} or not isinstance(body["token"], str) or not 20 <= len(body["token"]) <= 96:
        raise HTTPException(422, "Provide a Studio sign-in credential")
    with GUARD:
        timestamp = monotonic()
        ATTEMPTS[:] = [tick for tick in ATTEMPTS if tick > timestamp - 60]
        if len(ATTEMPTS) >= 30:
            raise HTTPException(429, "Studio sign-in rate limit reached")
        ATTEMPTS.append(timestamp)
    presented = body["token"].encode()
    for actor, account in secrets_map().items():
        if compare_digest(account["token"].encode(), presented):
            token = token_urlsafe(32)
            with db() as connection:
                connection.execute("DELETE FROM studio.sessions WHERE expires_at<=now()")
                connection.execute("INSERT INTO studio.sessions VALUES (%s,%s,%s)",
                                   (digest(token), actor, now() + timedelta(seconds=EXPIRY)))
            response.set_cookie(COOKIE, token, httponly=True, secure=os.environ.get("UMP_STUDIO_SECURE_COOKIE") == "1",
                                samesite="strict", path="/api/v1/studio", max_age=EXPIRY)
            return {"actor": actor, "owner": account["owner"], "role": account["role"], "csrf": digest("csrf:" + token)}
    raise HTTPException(401, "Studio sign-in credential rejected")


def current(request: Request):
    token = request.cookies.get(COOKIE, "")
    if len(token) != 43:
        raise HTTPException(401, "Studio sign-in required")
    key = digest(token)
    with db() as connection:
        row = connection.execute("SELECT actor FROM studio.sessions WHERE digest=%s AND expires_at>now()", (key,)).fetchone()
    account = secrets_map().get(row["actor"]) if row else None
    if not account:
        raise HTTPException(401, "Studio session expired or revoked")
    return Session(row["actor"], account["owner"], account["role"], key, digest("csrf:" + token))


def mutation(request: Request, x_studio_csrf: str = Header(default=""), session: Session = Depends(current)):
    origin(request)
    if not compare_digest(x_studio_csrf.encode(), session.csrf.encode()):
        raise HTTPException(403, "Studio CSRF token rejected")
    return session


def developer(session: Session = Depends(mutation)):
    if session.role != "developer":
        raise HTTPException(403, "Developer authorization required")
    return session


def approver(session: Session = Depends(mutation)):
    if session.role != "approver":
        raise HTTPException(403, "Approver authorization required")
    return session


def logout(response: Response, session):
    with db() as connection:
        connection.execute("DELETE FROM studio.sessions WHERE digest=%s", (session.digest,))
    response.delete_cookie(COOKIE, path="/api/v1/studio", httponly=True, samesite="strict",
                           secure=os.environ.get("UMP_STUDIO_SECURE_COOKIE") == "1")
