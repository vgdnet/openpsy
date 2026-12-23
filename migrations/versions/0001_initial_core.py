from alembic import op

revision = "0001_initial_core"
down_revision = None


def upgrade():
    op.execute("""
CREATE TABLE owner_account (
 id boolean PRIMARY KEY DEFAULT true CHECK(id), bootstrap text, password text,
 CHECK ((bootstrap IS NULL) <> (password IS NULL))
);
CREATE TABLE sessions (digest text PRIMARY KEY, expires timestamptz NOT NULL);
CREATE TABLE api_keys (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 source text NOT NULL CHECK(source IN ('obsidian','vsepsy')), digest text UNIQUE NOT NULL,
 created timestamptz NOT NULL DEFAULT now());
CREATE TABLE site_settings (id boolean PRIMARY KEY DEFAULT true CHECK(id),
 data jsonb NOT NULL DEFAULT '{}', revision bigint NOT NULL DEFAULT 0);
INSERT INTO site_settings DEFAULT VALUES;
CREATE TABLE pages (
 path text PRIMARY KEY, title text NOT NULL, body text NOT NULL DEFAULT '',
 source text NOT NULL DEFAULT 'cms' CHECK(source IN ('cms','obsidian','vsepsy')),
 external_id text UNIQUE, content_hash text NOT NULL DEFAULT '', synced_at timestamptz,
 published boolean NOT NULL DEFAULT false, meta jsonb NOT NULL DEFAULT '{}',
 search_text text NOT NULL DEFAULT '',
 search_vector tsvector GENERATED ALWAYS AS
 (to_tsvector('russian'::regconfig, title || ' ' || search_text)) STORED,
 tokens tsvector GENERATED ALWAYS AS
 (to_tsvector('simple'::regconfig, title || ' ' || search_text)) STORED,
 version bigint NOT NULL DEFAULT 1,
 CHECK ((source='cms') = (external_id IS NULL))
);
CREATE INDEX pages_search ON pages USING gin(search_vector);
CREATE INDEX pages_tokens ON pages USING gin(tokens);
CREATE TABLE detached (external_id text PRIMARY KEY);
CREATE TABLE revisions (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 path text NOT NULL, snapshot jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now());
CREATE INDEX revision_path ON revisions(path,id DESC);
CREATE TABLE requests (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 contact text NOT NULL, created timestamptz NOT NULL DEFAULT now());
INSERT INTO pages(path,title,published) VALUES
 ('/','Главная',true),('/privacy/','Политика конфиденциальности',true),
 ('/contacts/','Контакты',true);
""")


def downgrade():
    raise RuntimeError("Restore the matching backup to a fresh database")
