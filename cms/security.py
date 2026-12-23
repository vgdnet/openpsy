import hashlib
import hmac
import secrets
import time
from collections import OrderedDict, deque
from threading import Lock

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field

from cms.db import digest


class Login(BaseModel):
    password: str = Field(min_length=12, max_length=256)
    token: str = Field(default="", max_length=128)


def limiter():
    queues = OrderedDict()
    lock = Lock()

    def check(request: Request):
        key = request.client.host if request.client else "unknown"
        with lock:
            now = time.monotonic()
            q = queues.setdefault(key, deque())
            queues.move_to_end(key)
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= 15:
                raise HTTPException(429, "Повторите через минуту")
            q.append(now)
            if len(queues) > 4096:
                queues.popitem(last=False)

    return check


def password(value, salt):
    return (
        salt
        + ":"
        + hashlib.scrypt(
            value.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=3, maxmem=67108864
        ).hex()
    )


def fingerprint(request, value):
    return hmac.digest(request.app.state.secret.encode(), value.encode(), "sha256").hex()


def session_name(request):
    if request.app.state.domain == "localhost" and request.url.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        return "cms-local"
    return "__Host-cms"


def login(data: Login, request: Request, response: Response):
    with request.app.state.pool.connection() as c:
        row = c.execute("SELECT * FROM owner_account FOR UPDATE").fetchone()
        if row["bootstrap"]:
            if not hmac.compare_digest(row["bootstrap"], digest(data.token)):
                raise HTTPException(401)
            c.execute(
                "UPDATE owner_account SET bootstrap=NULL,password=%s",
                (password(data.password, secrets.token_hex(16)),),
            )
        elif data.token or not hmac.compare_digest(
            row["password"], password(data.password, row["password"].split(":")[0])
        ):
            raise HTTPException(401)
        token = secrets.token_urlsafe(32)
        c.execute("DELETE FROM sessions WHERE expires<=now()")
        c.execute(
            "INSERT INTO sessions VALUES(%s,now()+interval '8 hours')",
            (fingerprint(request, token),),
        )
    response.set_cookie(
        session_name(request),
        token,
        secure=session_name(request) != "cms-local",
        httponly=True,
        samesite="strict",
        max_age=28800,
    )
    return {"ok": True}


def owner(request: Request):
    token = request.cookies.get(session_name(request), "")
    if request.method != "GET" and request.headers.get("x-cms") != "1":
        raise HTTPException(403)
    with request.app.state.pool.connection() as c:
        if (
            not token
            or not c.execute(
                "SELECT 1 FROM sessions WHERE digest=%s AND expires>now()",
                (fingerprint(request, token),),
            ).fetchone()
        ):
            raise HTTPException(401)


def bearer(request: Request):
    header = request.headers.get("authorization", "")
    if header.startswith("Bearer "):
        with request.app.state.pool.connection() as c:
            row = c.execute(
                "SELECT source FROM api_keys WHERE digest=%s", (digest(header[7:]),)
            ).fetchone()
            if row:
                return row["source"]
    raise HTTPException(401)
