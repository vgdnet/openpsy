"""Owner-provisioned accounts, isolated from administrator sessions."""

import hmac
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr

from cms.db import ROOT
from cms.security import fingerprint, owner, password, session_name

Username = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,47}$")]
Password = Annotated[SecretStr, Field(min_length=12, max_length=256)]


class Credentials(BaseModel):
    username: Username
    password: Password


class Change(BaseModel):
    current: Password
    password: Password


class Profile(BaseModel):
    display_name: str = Field(max_length=80)


def limit_account(request: Request):
    request.app.state.account_limit(request)


def guard(request: Request):
    if request.method != "GET" and request.headers.get("x-cms") != "1":
        raise HTTPException(403)


router = APIRouter(prefix="/my-account", dependencies=[Depends(guard)], include_in_schema=False)
manage = APIRouter(prefix="/admin/members", dependencies=[Depends(owner)], include_in_schema=False)


def hash_new(value):
    return password(value.get_secret_value(), secrets.token_hex(16))


def verify(value, stored):
    candidate = password(
        value.get_secret_value(), stored.partition(":")[0] if stored else "00" * 16
    )
    if not stored or not hmac.compare_digest(candidate, stored):
        raise HTTPException(401, "Проверьте логин и пароль")


@manage.post("")
def provision(data: Credentials, request: Request):
    hashed = hash_new(data.password)
    with request.app.state.pool.connection() as c:
        if not c.execute(
            """INSERT INTO members(username,password) VALUES (%s,%s)
        ON CONFLICT DO NOTHING RETURNING username""",
            (data.username, hashed),
        ).fetchone():
            raise HTTPException(409, "Логин занят")
    return {"ok": True}


@manage.get("")
def accounts(request: Request):
    with request.app.state.pool.connection() as c:
        return c.execute("SELECT username, enabled FROM members ORDER BY username").fetchall()


@manage.post("/{username}/disable")
def disable(username: Username, request: Request):
    with request.app.state.pool.connection() as c:
        c.execute("UPDATE members SET enabled=false WHERE username=%s", (username,))
        c.execute("DELETE FROM member_sessions WHERE username=%s", (username,))
    return {"ok": True}


def cookie(request):
    return session_name(request) + "-member"


def key(request):
    return fingerprint(request, "member:" + request.cookies.get(cookie(request), ""))


def member(c, request):
    row = c.execute(
        """SELECT m.* FROM members m JOIN member_sessions s USING(username)
    WHERE s.digest=%s AND s.expires>now() AND m.enabled FOR UPDATE OF m""",
        (key(request),),
    ).fetchone()
    if not row:
        raise HTTPException(401)
    return row


@router.get("/")
def panel():
    return FileResponse(ROOT / "cms/account.html")


@router.post("/login", dependencies=[Depends(limit_account)])
def signin(data: Credentials, request: Request, response: Response):
    token = secrets.token_urlsafe(32)
    with request.app.state.pool.connection() as c:
        row = c.execute(
            "SELECT password FROM members WHERE username=%s AND enabled FOR UPDATE",
            (data.username,),
        ).fetchone()
        verify(data.password, row and row["password"])
        c.execute("DELETE FROM member_sessions WHERE expires<=now() OR digest=%s", (key(request),))
        c.execute(
            "INSERT INTO member_sessions VALUES (%s,%s,now()+interval '8 hours')",
            (fingerprint(request, "member:" + token), data.username),
        )
    response.set_cookie(
        cookie(request),
        token,
        secure=cookie(request).startswith("__Host-"),
        httponly=True,
        samesite="strict",
        max_age=28800,
    )
    return {"ok": True}


@router.get("/profile")
def profile(request: Request):
    with request.app.state.pool.connection() as c:
        row = member(c, request)
        return {k: row[k] for k in ("username", "display_name")}


@router.post("/profile")
def edit(data: Profile, request: Request):
    with request.app.state.pool.connection() as c:
        row = member(c, request)
        c.execute(
            "UPDATE members SET display_name=%s WHERE username=%s",
            (data.display_name.strip(), row["username"]),
        )
    return {"ok": True}


def clear(request, response):
    response.delete_cookie(
        cookie(request),
        secure=cookie(request).startswith("__Host-"),
        httponly=True,
        samesite="strict",
    )
    return {"ok": True}


@router.post("/password", dependencies=[Depends(limit_account)])
def change(data: Change, request: Request, response: Response):
    with request.app.state.pool.connection() as c:
        row = member(c, request)
        verify(data.current, row["password"])
        c.execute(
            "UPDATE members SET password=%s WHERE username=%s",
            (hash_new(data.password), row["username"]),
        )
        c.execute("DELETE FROM member_sessions WHERE username=%s", (row["username"],))
    return clear(request, response)


@router.post("/logout")
def logout(request: Request, response: Response):
    with request.app.state.pool.connection() as c:
        c.execute("DELETE FROM member_sessions WHERE digest=%s", (key(request),))
    return clear(request, response)
