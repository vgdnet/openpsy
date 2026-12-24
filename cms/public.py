import re
from collections import OrderedDict
from html import escape as e
from threading import Lock

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse

from cms.content import published, render
from cms.db import config
from cms.schema import active


def document(p, s, rows, origin, index):
    b, n, c, seo, legal = s.brand, s.navigation, s.contacts, s.seo, s.legal
    path = p["path"]
    paths = {r["path"] for r in rows}
    targets = {r["title"]: r["path"] for r in rows}
    targets.update({r["external_id"]: r["path"] for r in rows if r["external_id"]})
    targets.update({x: x for x in paths})

    def links(items):
        return " ".join(f'<a href="{e(i.path)}">{e(i.label)}</a>' for i in items if i.path in paths)

    title = seo.title.replace("{title}", p["title"]).replace("{name}", b.name).strip(" ·")
    head = (
        f'<link rel="canonical" href="{origin}{e(path)}">'
        if index
        else '<meta name="robots" content="noindex,nofollow">'
    )
    if b.favicon:
        head += f'<link rel="icon" href="{b.favicon}">'
    if seo.og:
        head += f'<meta property="og:image" content="{origin}{seo.og}">'
    for name, value in (
        ("yandex-verification", seo.yandex),
        ("google-site-verification", seo.google),
        ("description", p["meta"].get("description")),
    ):
        if value:
            head += f'<meta name="{name}" content="{e(value)}">'
    logo = f'<img width="48" alt="" src="{b.logo}">' if b.logo else ""
    hero = f'<p class="hero">{e(n.hero)}</p>' if path == "/" and n.layout == "hero" else ""
    extra = ""
    if path == "/privacy/":
        extra = f'<div class="legal">{e(legal.privacy)}</div>'
    if path == "/contacts/":
        extra = f"<p>{e(c.city)} · {e(c.phone)} · {e(c.email)}</p>"
        for url, label in (
            (c.telegram, "Telegram"),
            (c.whatsapp, "WhatsApp"),
            (c.booking, "Записаться"),
        ):
            if url:
                extra += f'<a href="{e(url)}">{label}</a> '
        if c.form:
            extra += """<form id="contact"><label>Как с вами связаться?
<input name="contact" required minlength="3" maxlength="250"></label>
<label><input type="checkbox" required> Согласие на обработку данных</label>
<button>Оставить заявку</button><output></output></form><script defer src="/static/contact.js"></script>"""
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>{head}<link rel="stylesheet" href="/static/core.css"></head>
<body class="{b.theme} {b.fonts}" style="--accent:{b.accent}" data-counter="{seo.metrika}">
<header><a href="/">{logo}{e(b.name)}</a><span>{e(b.subtitle)}</span><nav>{links(n.menu)} <a href="/my-account/">Личный кабинет</a></nav></header>
<main>{hero}<h1>{e(p["title"])}</h1>{render(p["body"], targets)}{extra}</main>
<footer><nav>{links(n.footer)}</nav><div class="legal">{e(b.footer)}
{e(legal.details)}
{e(legal.offer)}
{e(legal.disclaimer)}</div></footer></body></html>"""


def register(app):
    cache = OrderedDict()
    lock = Lock()

    @app.get("/media/{name}")
    def photo(name: str):
        file = app.state.media / name
        if not re.fullmatch(r"[a-f0-9]{64}\.webp", name) or file.is_symlink() or not file.is_file():
            raise HTTPException(404)
        return FileResponse(file)

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots():
        with app.state.pool.connection() as c:
            if not app.state.index or not config(c).seo.indexing:
                return "User-agent: *\nDisallow: /\n"
        return f"User-agent: *\nDisallow: /admin/\nDisallow: /api/\nSitemap: https://{app.state.domain}/sitemap.xml\n"

    @app.get("/sitemap.xml")
    def sitemap():
        with app.state.pool.connection() as c:
            s = config(c)
            rows = published(c, s) if app.state.index and s.seo.indexing else []
        entries = "".join(
            f"<url><loc>https://{app.state.domain}{e(r['path'])}</loc></url>"
            for r in rows
            if not r["meta"].get("noindex")
        )
        return Response(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + entries + "</urlset>",
            media_type="application/xml",
        )

    @app.get("/search")
    def search(q: str):
        # Russian stemming sometimes splits soft-sign nouns and their inflections.
        word = q.casefold().strip()
        prefix = word[:-1] + ":*" if re.fullmatch("[а-яё]{4,48}[ьи]", word) else None
        with app.state.pool.connection() as c:
            s = config(c)
            return [
                r
                for r in c.execute(
                    """SELECT path,title FROM pages WHERE published AND
                (search_vector @@ plainto_tsquery('russian',%s) OR tokens @@ to_tsquery('simple',%s)) ORDER BY path""",
                    (q[:200], prefix),
                )
                if active(r["path"], s)
            ]

    @app.get("/{slug:path}", include_in_schema=False)
    def page(slug: str, request: Request):
        path = "/" + slug
        origin = "https://" + app.state.domain
        with app.state.pool.connection() as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            s = config(c)
            if not active(path, s):
                raise HTTPException(404)
            if path in s.seo.redirects:
                return RedirectResponse(s.seo.redirects[path], 301)
            enabled = app.state.index and s.seo.indexing
            version = c.execute("SELECT max(id) AS v FROM revisions").fetchone()["v"]
            key = (origin, path, s.revision, version, enabled)
            with lock:
                if key in cache:
                    cache.move_to_end(key)
                    return HTMLResponse(*cache[key])
            p = c.execute(
                "SELECT path,title,body,meta FROM pages WHERE path=%s AND published", (path,)
            ).fetchone()
            if not p:
                raise HTTPException(404)
            rows = published(c, s)
        index = enabled and not p["meta"].get("noindex")
        html = document(p, s, rows, origin, index)
        headers = {} if index else {"X-Robots-Tag": "noindex, nofollow"}
        with lock:
            cache[key] = (html, 200, headers)
            if len(cache) > 96:
                cache.popitem(last=False)
        return HTMLResponse(html, headers=headers)
