import io
import os
import re
import secrets

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg import sql

from cms.main import create


@pytest.fixture
def db(tmp_path, monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    name = "test_" + secrets.token_hex(8)
    base, sep, options = url.partition("?")
    with psycopg.connect(url, autocommit=True) as conn:
        assert conn.info.server_version // 10000 == 17
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            value = base.rsplit("/", 1)[0] + "/" + name + sep + options
            for k, v in dict(
                DATABASE_URL=value,
                MEDIA_DIR=str(tmp_path),
                SESSION_SECRET=secrets.token_hex(32),
                SITE_DOMAIN="example.org",
                INDEXING_ENABLED="true",
            ).items():
                monkeypatch.setenv(k, v)
            yield value
        finally:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def client():
    return TestClient(create(), base_url="https://example.org", headers={"X-CMS": "1"})


@pytest.fixture
def site(db, capsys):
    with client() as c:
        token = re.search(r"CMS bootstrap: (\S+)", capsys.readouterr().out)[1]
        data = {"token": token, "password": secrets.token_urlsafe(24)}
        assert c.post("/admin/login", json=data).status_code == 200
        yield c, data


def test_start(site, capsys):
    c, data = site
    assert len(c.get("/admin/pages").json()) == 3
    assert c.get("/admin/").status_code == 200
    assert c.post("/admin/logout").is_success
    assert c.get("/admin/settings").status_code == 401
    with client() as second:
        assert "CMS bootstrap" not in capsys.readouterr().out
        assert second.post("/admin/login", json=data).status_code == 401
        assert second.post("/admin/login", json={"password": data["password"]}).is_success
        assert second.get("/admin/settings").is_success


def test_settings(site, monkeypatch):
    c, _ = site
    assert "Disallow: /\n" in c.get("/robots.txt").text
    assert "canonical" not in c.get("/").text
    s = c.get("/admin/settings").json()
    s["brand"].update(name="A & B", theme="sage", accent="#123456", fonts="sans")
    s["contacts"].update(phone="123", form=True)
    s["navigation"].update(layout="hero", hero="<script>bad()</script>")
    s["legal"].update(privacy="Policy")
    s["seo"].update(indexing=True, redirects={"/old/": "/contacts/"})
    for module in s["legal"]["modules"]:
        path = f"/{module}/"
        assert c.put(
            "/admin/page", json=dict(path=path, title=module, body="test", publish=True)
        ).is_success
        assert c.get(path).status_code == 404
        s["legal"]["modules"][module] = True
    assert c.put("/admin/settings", json=s).is_success
    assert c.put("/admin/settings", json=s).status_code == 409
    s["revision"] = 1
    assert c.get("/admin/settings").json() == s
    assert c.get("/old/", follow_redirects=False).status_code == 301
    assert "123" in c.get("/contacts/").text
    assert "Policy" in c.get("/privacy/").text
    assert c.post("/forms/contact", json={"contact": "123"}).is_success
    assert c.get("/admin/requests").json()[0]["contact"] == "123"
    assert "Sitemap:" in c.get("/robots.txt").text
    assert "A &amp; B" in c.get("/").text and "<script>bad" not in c.get("/").text
    for module in s["legal"]["modules"]:
        assert f"/{module}/" in c.get("/sitemap.xml").text
        assert 'rel="canonical"' in c.get(f"/{module}/").text
        s["legal"]["modules"][module] = False
    assert c.put("/admin/settings", json=s).is_success
    for module in s["legal"]["modules"]:
        assert c.get(f"/{module}/").status_code == 404
        assert f"/{module}/" not in c.get("/sitemap.xml").text
    assert c.put(
        "/admin/page",
        json=dict(path="/private/", title="X", body="body", publish=True, meta={"noindex": True}),
    ).is_success
    assert "noindex" in c.get("/private/").headers["x-robots-tag"]
    assert "/private/" not in c.get("/sitemap.xml").text
    monkeypatch.setenv("INDEXING_ENABLED", "false")
    with client() as off:
        assert "Disallow: /\n" in off.get("/robots.txt").text
        assert "<loc>" not in off.get("/sitemap.xml").text
        assert "canonical" not in off.get("/").text


def test_ingest(site):
    c, _ = site
    key = c.post("/admin/keys?source=obsidian").json()
    h = {"Authorization": "Bearer " + key["token"]}

    def send(note):
        return c.post(
            "/api/v1/ingest/pages",
            content=note.encode(),
            headers={**h, "Content-Type": "text/markdown"},
        )

    note = "---\nexternal_id: test\ntitle: Title\npath: /note/\n---\n[[Контакты]] [[missing]] <script>alert(1)</script> [x](javascript:alert(1))"
    for ambiguous in ("yes", '"true"', "false\npublish: true"):
        assert send(note.replace("title:", "publish: " + ambiguous + "\ntitle:")).status_code == 422
    assert send(note).is_success
    assert c.get("/note/").status_code == 404
    note = note.replace("title:", "publish: true\ntitle:")
    assert send(note).json()["version"] == 2
    assert send(note).json() == dict(version=2, changed=False)
    page = c.get("/note/").text
    assert 'href="/contacts/" rel=' in page and "missing" in page and "[[" not in page
    assert "<script>alert" not in page and 'href="javascript:' not in page
    assert send(note + " новая запись").json()["version"] == 3
    assert "новая запись" in c.get("/note/").text
    assert c.get("/search?q=записи").json()[0]["path"] == "/note/"
    assert c.get("/search?q=новой").json()[0]["path"] == "/note/"
    edit = dict(path="/note/", title="Local", body="ok", version=3)
    assert c.put("/admin/page", json=edit).status_code == 409
    assert c.post("/admin/detach?path=/note/&version=3").is_success
    assert send(note).status_code == 409
    edit["version"] = 4
    assert c.put("/admin/page", json=edit).is_success
    buf = io.BytesIO()
    Image.new("RGB", (3, 3)).save(buf, "PNG")
    url = c.post("/api/v1/ingest/media", headers=h, content=buf.getvalue()).json()["src"]
    assert c.get(url).content[8:12] == b"WEBP"
    assert c.delete("/admin/keys/" + str(key["id"])).is_success
    assert send(note).status_code == 401
    assert c.get("/openapi.json").json()["paths"]["/api/v1/ingest/pages"]["post"]["security"]


@pytest.mark.parametrize("endpoint", ["/admin/login", "/forms/contact", "/api/v1/ingest/media"])
def test_rate(db, endpoint):
    with client() as c:
        for _ in range(15):
            assert c.post(endpoint, json={}).status_code != 429
        assert c.post(endpoint, json={}).status_code == 429
        from starlette.testclient import TestClient

        with TestClient(c.app, client=("192.0.2.2", 1234)) as other:
            assert other.post(endpoint, json={}).status_code != 429


def test_private_links(site):
    c, _ = site
    c.put("/admin/page", json=dict(path="/hidden/", title="Hidden", body="Draft"))
    c.put(
        "/admin/page",
        json=dict(path="/links/", title="Links", body="[[Hidden|Text]]", publish=True),
    )
    assert 'href="/hidden/"' not in c.get("/links/").text
    response = c.put(
        "/admin/page",
        json=dict(path="/hidden/", title="Hidden", version=1, body="Live", publish=True),
    )
    assert response.is_success
    assert 'href="/hidden/"' in c.get("/links/").text
    assert c.put("/admin/page", json=dict(path="/admin/", title="x", body="x")).status_code == 409
    assert c.get("/media/..%2F.env").status_code == 404
    assert c.post("/admin/keys?source=vsepsy", headers={"X-CMS": "0"}).status_code == 403


def test_dump_restore(site, db, tmp_path):
    import shutil
    import subprocess

    if not shutil.which("pg_dump") or not shutil.which("pg_restore"):
        pytest.skip("PostgreSQL client tools required for logical restore")
    c, _ = site
    conf = c.get("/admin/settings").json()
    conf["brand"]["name"] = "Restored site"
    assert c.put("/admin/settings", json=conf).is_success
    dump = tmp_path / "db.dump"
    subprocess.run(["pg_dump", "--no-owner", "--no-acl", "-Fc", "-f", str(dump), db], check=True)
    name = "restore_" + secrets.token_hex(8)
    base, sep, options = db.partition("?")
    target = base.rsplit("/", 1)[0] + "/" + name + sep + options
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            subprocess.run(
                [
                    "pg_restore",
                    "--single-transaction",
                    "--exit-on-error",
                    "--no-owner",
                    "--no-acl",
                    "-d",
                    target,
                    str(dump),
                ],
                check=True,
            )
            with psycopg.connect(target) as restored:
                assert restored.execute("SELECT count(*) FROM pages").fetchone()[0] == 3
                assert (
                    restored.execute("SELECT data FROM site_settings").fetchone()[0]["brand"][
                        "name"
                    ]
                    == "Restored site"
                )
        finally:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def test_members(site):
    c, _ = site
    root = "/my-account/"
    data = {"username": "member", "password": secrets.token_urlsafe(18)}
    assert c.post("/admin/members", json=data).status_code == 200
    assert c.post("/admin/members", json=data).status_code == 409
    assert c.get("/admin/members").json() == [{"username": "member", "enabled": True}]
    assert root in c.get("/").text
    assert root not in c.get("/sitemap.xml").text
    assert "noindex" in c.get(root).headers["x-robots-tag"]
    c.cookies.clear()
    assert c.post("/admin/members", json=data).status_code == 401
    assert c.get(root + "profile").status_code == 401
    assert c.post(root + "login", json=data, headers={"X-CMS": "0"}).status_code == 403
    result = c.post(root + "login", json=data)
    assert result.status_code == 200
    assert "HttpOnly" in result.headers["set-cookie"]
    assert c.get("/admin/settings").status_code == 401
    assert c.get(root + "profile").json() == {"username": "member", "display_name": ""}
    assert c.post(root + "profile", json={"display_name": "Ира"}).status_code == 200
    assert c.get(root + "profile").json()["display_name"] == "Ира"
    before = dict(c.cookies)
    new = secrets.token_urlsafe(16)
    assert (
        c.post(root + "password", json={"current": data["password"], "password": new}).status_code
        == 200
    )
    c.cookies.update(before)
    assert c.get(root + "profile").status_code == 401
    assert c.post(root + "login", json=data).status_code == 401
    data["password"] = new
    assert c.post(root + "login", json=data).status_code == 200
    assert c.post(root + "logout").status_code == 200
    assert c.get(root + "profile").status_code == 401


def test_disable_member(site):
    c, _ = site
    data = {"username": "visitor", "password": secrets.token_urlsafe(20)}
    assert c.post("/admin/members", json=data).status_code == 200
    assert c.post("/my-account/login", json=data).status_code == 200
    assert c.post("/admin/members/visitor/disable").status_code == 200
    assert c.get("/my-account/profile").status_code == 401
    assert c.get("/admin/settings").status_code == 200
    for _ in range(14):
        assert c.post("/my-account/login", json={}).status_code == 422
    assert c.post("/my-account/login", json=data).status_code == 429
