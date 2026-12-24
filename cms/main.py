import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from cms import accounts
from cms.content import parse_note, published, revision, save
from cms.db import ROOT, config, digest, lifespan
from cms.media import upload
from cms.public import register
from cms.schema import Page, Settings, active, reserved
from cms.security import bearer, fingerprint, limiter, login, owner, session_name


def create():
    app = FastAPI(title="OpenPsy CMS", version="0.1.0", lifespan=lifespan)

    def pool():
        return app.state.pool

    @app.middleware("http")
    async def headers(request: Request, call_next):
        res = await call_next(request)
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["Cache-Control"] = "no-store"
        if (
            request.url.path.startswith(
                (
                    "/admin",
                    "/my-account",
                    "/api",
                    "/health",
                    "/docs",
                    "/openapi",
                    "/redoc",
                    "/forms",
                    "/search",
                    "/media",
                    "/static",
                )
            )
            or not app.state.index
        ):
            res.headers["X-Robots-Tag"] = "noindex, nofollow"
        if not request.url.path.startswith(("/docs", "/redoc")):
            res.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        return res

    @app.get("/health/ready")
    def ready():
        with pool().connection() as c:
            return {"ready": bool(c.execute("SELECT 1 FROM owner_account").fetchone())}

    @app.get("/admin/", include_in_schema=False)
    def editor():
        return FileResponse(ROOT / "cms/admin.html")

    app.state.account_limit = limiter()
    app.include_router(accounts.router)
    app.include_router(accounts.manage)
    app.mount("/static", StaticFiles(directory=ROOT / "cms/static"))
    app.post("/admin/login", dependencies=[Depends(limiter())], include_in_schema=False)(login)
    admin = APIRouter(prefix="/admin", dependencies=[Depends(owner)], include_in_schema=False)

    @admin.post("/logout")
    def logout(request: Request, response: Response):
        with pool().connection() as c:
            c.execute(
                "DELETE FROM sessions WHERE digest=%s",
                (fingerprint(request, request.cookies[session_name(request)]),),
            )
        response.delete_cookie(
            session_name(request),
            secure=session_name(request) != "cms-local",
            httponly=True,
            samesite="strict",
        )
        return {"ok": True}

    @admin.get("/settings")
    def get_settings():
        with pool().connection() as c:
            return config(c)

    @admin.put("/settings")
    def update(s: Settings):
        with pool().connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(4872)")
            paths = {r["path"] for r in published(c, s)}
            all_paths = {r["path"] for r in c.execute("SELECT path FROM pages")}
            for old, new in s.seo.redirects.items():
                if reserved(old) or old in all_paths or new not in paths or not active(old, s):
                    raise HTTPException(422, "Нужен свободный адрес и опубликованная цель")
            row = c.execute(
                """UPDATE site_settings SET data=%s,revision=revision+1
                WHERE revision=%s RETURNING revision""",
                (Jsonb(s.model_dump(exclude={"revision"})), s.revision),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Обновите настройки")
            return row

    @admin.get("/pages")
    def pages():
        with pool().connection() as c:
            return c.execute("""SELECT p.path,p.title,p.published,p.source,p.version,r.created
                FROM pages p LEFT JOIN (SELECT DISTINCT ON(path) path,created FROM revisions
                ORDER BY path,id DESC) r USING(path) ORDER BY p.path""").fetchall()

    @admin.get("/page")
    def get_page(path: str):
        with pool().connection() as c:
            row = c.execute(
                """SELECT path,title,body,published AS publish,meta,source,version
             FROM pages WHERE path=%s""",
                (path,),
            ).fetchone()
            if not row:
                raise HTTPException(404)
            return row

    @admin.put("/page")
    def edit(page: Page):
        with pool().connection() as c:
            return save(c, page)

    @admin.post("/detach")
    def detach(path: str, version: int):
        with pool().connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(4872)")
            row = c.execute(
                "SELECT external_id FROM pages WHERE path=%s AND version=%s", (path, version)
            ).fetchone()
            if not row or not row["external_id"]:
                raise HTTPException(409)
            c.execute("INSERT INTO detached VALUES(%s)", (row["external_id"],))
            c.execute(
                """UPDATE pages SET source='cms',external_id=NULL,synced_at=NULL,
                version=version+1 WHERE path=%s""",
                (path,),
            )
            revision(c, path)
            return {"ok": True}

    @admin.post("/keys")
    def new_key(source: Literal["obsidian", "vsepsy"]):
        token = secrets.token_urlsafe(32)
        with pool().connection() as c:
            row = c.execute(
                "INSERT INTO api_keys(source,digest) VALUES(%s,%s) RETURNING id",
                (source, digest(token)),
            ).fetchone()
            return {**row, "token": token}

    @admin.get("/keys")
    def keys():
        with pool().connection() as c:
            return c.execute("SELECT id,source,created FROM api_keys").fetchall()

    @admin.delete("/keys/{key_id}")
    def revoke(key_id: int):
        with pool().connection() as c:
            c.execute("DELETE FROM api_keys WHERE id=%s", (key_id,))
            return {"ok": True}

    admin.post("/media")(upload)

    @admin.get("/requests")
    def requests():
        with pool().connection() as c:
            return c.execute(
                "SELECT contact,created FROM requests ORDER BY id DESC LIMIT 100"
            ).fetchall()

    app.include_router(admin)

    def authenticate(
        request: Request,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ):
        return bearer(request)

    api = APIRouter(
        prefix="/api/v1/ingest",
        tags=["Ingest"],
        dependencies=[Depends(limiter()), Depends(authenticate)],
    )

    @api.post("/pages", summary="Upsert Markdown by external_id")
    def ingest(
        note: Annotated[
            str,
            Body(
                media_type="text/markdown",
                max_length=510000,
                examples=["---\nexternal_id: note-1\npath: /note/\ntitle: Note\n---\nHello"],
            ),
        ],
        source: Annotated[str, Depends(authenticate)],
    ):
        """YAML frontmatter requires external_id, path and title. Draft unless publish: true.
        Use [[title]], [[/path/]] or [[external_id|label]]. A detached ID or URL conflict returns 409."""
        page = parse_note(note)
        with pool().connection() as c:
            return save(c, page, source)

    @api.post(
        "/media",
        summary="Upload raw JPEG, PNG or WebP (6 MB maximum)",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    mime: {"schema": {"type": "string", "format": "binary"}}
                    for mime in ("image/jpeg", "image/png", "image/webp")
                },
            }
        },
    )
    async def media(request: Request):
        """Returns src, a relative /media/ URL of the converted WebP."""
        return await upload(request)

    app.include_router(api)

    class Inquiry(BaseModel):
        contact: str = Field(min_length=3, max_length=250)

    @app.post("/forms/contact", dependencies=[Depends(limiter())])
    def contact(data: Inquiry):
        with pool().connection() as c:
            if not config(c).contacts.form:
                raise HTTPException(404)
            c.execute("INSERT INTO requests(contact) VALUES(%s)", (data.contact,))
        return {"ok": True}

    register(app)
    return app


app = create()
