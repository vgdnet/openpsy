import hashlib
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from cms.schema import Settings

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def config(c):
    row = c.execute("SELECT data,revision FROM site_settings").fetchone()
    return Settings(**row["data"], revision=row["revision"])


@asynccontextmanager
async def lifespan(app):
    load_dotenv(ROOT / ".env", interpolate=False)
    state = app.state
    url = os.environ["DATABASE_URL"]
    if url == "auto":
        password = Path("/run/cms/db").read_text().strip()
        url = f"postgresql://cms:{password}@db/cms"
    state.domain = os.environ["SITE_DOMAIN"].lower()
    state.secret = os.environ["SESSION_SECRET"]
    if state.secret == "auto":
        state.secret = Path("/run/cms/session").read_text().strip()
    if (
        state.domain != "localhost"
        and not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", state.domain
        )
        or len(state.secret) < 32
    ):
        raise RuntimeError("Invalid SITE_DOMAIN or SESSION_SECRET")
    state.index = os.getenv("INDEXING_ENABLED", "false").lower() == "true"
    state.media = Path(os.environ["MEDIA_DIR"])
    state.media.mkdir(parents=True, exist_ok=True)
    state.quota = int(os.getenv("MEDIA_QUOTA_MB", "150")) * 1000000
    engine = create_engine(
        url.replace("postgresql://", "postgresql+psycopg://", 1), poolclass=NullPool
    )
    with engine.begin() as conn:
        if conn.dialect.server_version_info[0] != 17:
            raise RuntimeError("PostgreSQL 17 required")
        conn.exec_driver_sql("SELECT pg_advisory_xact_lock(4871)")
        cfg = Config()
        cfg.set_main_option("script_location", str(ROOT / "migrations"))
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    with ConnectionPool(
        url,
        min_size=1,
        max_size=8,
        timeout=5,
        kwargs={"row_factory": dict_row},
        check=ConnectionPool.check_connection,
    ) as pool:
        state.pool = pool
        with pool.connection() as c:
            token = secrets.token_urlsafe(32)
            created = c.execute(
                "INSERT INTO owner_account(bootstrap) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id",
                (digest(token),),
            ).fetchone()
        if created:
            print("CMS bootstrap: " + token, flush=True)
        yield
