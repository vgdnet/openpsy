import re
from html import unescape

import nh3
import yaml
from fastapi import HTTPException
from markdown_it import MarkdownIt
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from cms.db import config, digest
from cms.schema import External, active, reserved


class Frontmatter(yaml.BaseLoader):
    """Keep identifiers as strings and forbid ambiguous mapping keys."""

    def construct_mapping(self, node, deep=False):
        fields = super().construct_mapping(node, deep=deep)
        if len(fields) != len(node.value):
            raise ValueError
        for k, v in node.value:
            if k.value == "publish":
                if (
                    not isinstance(v, yaml.ScalarNode)
                    or v.style is not None
                    or v.value not in ("true", "false")
                ):
                    raise ValueError
                fields["publish"] = v.value == "true"
        return fields


def parse_note(note):
    note = note.replace("\r\n", "\n")
    match = re.match(r"\A---\n(.{1,8192}?)\n---(?:\n|$)", note, re.S)
    if not match:
        raise HTTPException(422, "Нужен YAML frontmatter")
    try:
        raw = match[1]
        if any(isinstance(t, (yaml.AliasToken, yaml.AnchorToken)) for t in yaml.scan(raw)):
            raise ValueError
        data = yaml.load(raw, Loader=Frontmatter)
        if not isinstance(data, dict):
            raise ValueError
        if isinstance(data.get("meta"), dict) and "noindex" in data["meta"]:
            if data["meta"]["noindex"] not in ("true", "false"):
                raise ValueError
            data["meta"]["noindex"] = data["meta"]["noindex"] == "true"
        return External(**data, body=note[match.end() :])
    except (yaml.YAMLError, ValidationError, TypeError, ValueError, RecursionError):
        raise HTTPException(422, "Проверьте YAML, external_id, path и title") from None


def render(body, targets):
    md = MarkdownIt("commonmark", {"html": False, "maxNesting": 24})

    def wiki(state, silent):
        if not state.src.startswith("[[", state.pos):
            return False
        m = re.match(r"\[\[([^\]\n]{1,300})\]\]", state.src[state.pos : state.pos + 304])
        if not m:
            return False
        if not silent:
            name, _, label = m[1].partition("|")
            target = targets.get(name.strip()) if state.linkLevel == 0 else None
            if target:
                state.push("link_open", "a", 1).attrSet("href", target)
            state.push("text", "", 0).content = label or name
            if target:
                state.push("link_close", "a", -1)
        state.pos += len(m[0])
        return True

    md.inline.ruler.before("link", "wiki", wiki)
    return nh3.clean(
        md.render(body), url_schemes={"https", "mailto", "tel"}, link_rel="noopener noreferrer"
    )


def published(c, s):
    return [
        row
        for row in c.execute(
            "SELECT path,title,meta,external_id FROM pages WHERE published ORDER BY path"
        )
        if active(row["path"], s)
    ]


def save(c, p, source="cms"):
    c.execute("SELECT pg_advisory_xact_lock(4872)")
    s = config(c)
    if reserved(p.path) or p.path in s.seo.redirects:
        raise HTTPException(409, "Адрес занят")
    ext = getattr(p, "external_id", None)
    checksum = digest(p.model_dump_json(exclude={"version"}))
    row = c.execute("SELECT * FROM pages WHERE path=%s", (p.path,)).fetchone()
    if ext:
        if c.execute("SELECT 1 FROM detached WHERE external_id=%s", (ext,)).fetchone():
            raise HTTPException(409, "Страница отвязана")
        previous = c.execute("SELECT * FROM pages WHERE external_id=%s", (ext,)).fetchone()
        if previous and (previous["source"] != source or previous["path"] != p.path):
            raise HTTPException(409, "Смена источника или URL требует согласования")
        if row and row["external_id"] != ext:
            raise HTTPException(409, "Адрес занят")
        if previous and previous["content_hash"] == checksum:
            return {"version": previous["version"], "changed": False}
    elif (row and row["source"] != "cms") or p.version != (row["version"] if row else 0):
        raise HTTPException(409, "Сначала отвяжите страницу или обновите версию")
    if not p.publish and p.path in s.seo.redirects.values():
        raise HTTPException(409, "Сначала измените перенаправление")
    plain = unescape(re.sub("<[^>]*>", " ", render(p.body, {})))
    result = c.execute(
        """INSERT INTO pages(path,title,body,source,external_id,content_hash,
      synced_at,published,meta,search_text) VALUES (%s,%s,%s,%s,%s,%s,
      CASE WHEN %s THEN now() END,%s,%s,%s)
      ON CONFLICT(path) DO UPDATE SET title=excluded.title,body=excluded.body,
      content_hash=excluded.content_hash,synced_at=excluded.synced_at,
      published=excluded.published,meta=excluded.meta,search_text=excluded.search_text,
      version=pages.version+1 RETURNING version""",
        (
            p.path,
            p.title,
            p.body,
            source,
            ext,
            checksum,
            bool(ext),
            p.publish,
            Jsonb(p.meta.model_dump()),
            plain,
        ),
    ).fetchone()
    revision(c, p.path)
    return {**result, "changed": True}


def revision(c, path):
    c.execute(
        """INSERT INTO revisions(path,snapshot)
      SELECT path,to_jsonb(p)-'tokens'-'search_vector'-'search_text' FROM pages p WHERE path=%s""",
        (path,),
    )
