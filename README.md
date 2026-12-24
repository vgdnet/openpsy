# OpenPsy CMS

Self-hosted site editor for independent practices. One installation serves one domain. FastAPI, PostgreSQL 17 and Alembic run without an external publishing service. The UI is in Russian. Licensed under [AGPL-3.0-only](LICENSE).

## Start locally in three commands

Use Docker Engine with Compose v2.24.4 or newer. Run in the project directory.

```sh
cp .env.example .env
docker compose up -d
docker compose logs -f cms
```

Wait for the single `CMS bootstrap` line. Open [the editor](http://localhost:8000/admin/) in a local browser, enter that token and set an owner password of at least 12 characters. Use only the password on future visits. Ctrl+C exits log following. Restrict log access until setup is complete. The original log may retain the spent token. Recreating a container does not issue another token.

The first launch creates isolated volumes, generates credentials, runs migrations and seeds `/`, `/privacy/` and `/contacts/`. Edit these placeholders before publishing. The editor has five settings sections for branding, navigation, contacts, SEO, and legal text and integrations. The contact form saves requests locally. It starts disabled. The analytics ID is stored as metadata only. No tracking script loads automatically.

## One site per installation

Use separate project directories, Compose project names, ports, secrets, data volumes and backups. Never share the database between sites. Configure the six variables in [.env.example](.env.example). Keep `.env` private. Use `DATABASE_URL=auto` with the bundled stack. Database and session secrets are generated once and persisted. Preserve the credentials volume together with the database. For a native installation supply an explicit PostgreSQL URL, a writable media directory and a unique random session secret. Use a dedicated database owner with schema creation privileges.

For a local test use `SITE_DOMAIN=localhost`. For any other hostname set the bare DNS name and use HTTPS. The browser session is restricted to secure transport except on local development hosts. Leave indexing disabled until review. Both `INDEXING_ENABLED=true` and the SEO switch are required. Page-level `noindex` excludes pages from the sitemap. The five module switches control visibility of the paths under `/blog/`, `/services/`, `/events/`, `/tests/` and `/shop/`. Create their pages in the editor. Domain-specific business logic is outside this core.

## External Nginx with TLS

After editing `.env`, use the following in the same shell for **all** commands including backups.

```sh
export COMPOSE_FILE=compose.yml:compose.proxy.yml
docker compose up -d --build
docker compose logs -f cms
```

The proxy variant binds to 127.0.0.1 port 8080. Keep the Compose network private. Only the trusted host proxy should reach this port. It must overwrite forwarded headers. Add the following to the HTTPS virtual host. Configure the certificate and server name separately.

```nginx
location / {
    client_max_body_size 6m;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_pass http://127.0.0.1:8080;
}
```

Use one application worker per instance for in-memory IP limits. Keep admin and API routes behind appropriate access controls. Test `/health/ready`, `/robots.txt` and `/sitemap.xml` before changing traffic.

## Use a verified image from CI

A push to the upstream project is checked by an isolated external builder.
Look for the **OpenPsy / tests and image** commit status. CI checks the code,
runs the test suite against a temporary PostgreSQL 17 database, starts the
resulting read-only image and verifies its compressed Docker archive.
A successful check does not deploy the site.

For a private delivery, use the matching source checkout and the trusted build
directory containing `manifest.json`, `SHA256SUMS`, `image.id` and `image.tar.gz`.
Confirm the approved revision and digest against an independent trusted record.
Use this procedure only for a PASS build. Prepare the site environment as above.
The following example uses the standalone port. For the TLS proxy, insert
`compose.proxy.yml` between the two Compose files.

```sh
export OPENPSY_REVISION="$(git rev-parse HEAD)"
export COMPOSE_FILE=compose.yml:compose.image.yml
(
  set -eu
  cd "${BUNDLE:?Set BUNDLE to a trusted build directory}"
  sha256sum --check SHA256SUMS
  docker load -i image.tar.gz
  test "$(docker image inspect "openpsy:$OPENPSY_REVISION" --format '{{.Id}}')" = "$(cat image.id)"
  test "$(docker image inspect "openpsy:$OPENPSY_REVISION" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$OPENPSY_REVISION"
) && docker compose up -d --no-build
```

Keep the previous source revision, verified image and database and media
backup for rollback. Repeat verification for each update.

## Publish from Markdown

[OpenAPI JSON](http://localhost:8000/openapi.json) and [interactive docs](http://localhost:8000/docs) describe the public connector contract. The interactive viewer may load assets from a CDN. The API itself works offline. Any client can send raw bytes. No connector account or vault access is required.

Create an import key in the fifth settings tab. Source labels are `obsidian` or `vsepsy`. The key is displayed once. Store it in your connector's secret store. Revoking a key blocks subsequent requests. Use a new key for each connector. Both endpoints require `Authorization: Bearer <token>`. Each IP has 15 requests per minute across ingest endpoints. Login and contact forms each have a separate limit.

Send UTF-8 Markdown with YAML frontmatter to `POST /api/v1/ingest/pages` with content type `text/markdown`.

```markdown
---
external_id: article-001
title: First article
path: /articles/first/
publish: false
meta:
  noindex: true
  description: An example
---
See [[/contacts/|contact details]].
```

```sh
curl --fail-with-body -H "Authorization: Bearer $TOKEN" -H 'Content-Type: text/markdown' --data-binary @article.md "$BASE/api/v1/ingest/pages"
curl --fail-with-body -H "Authorization: Bearer $TOKEN" -H 'Content-Type: image/png' --data-binary @photo.png "$BASE/api/v1/ingest/media"
```

Use a stable unique external ID and lowercase ASCII paths with a trailing slash. The ID, source and URL must stay together. A changed submission replaces the current version. A draft also withdraws an earlier publication. Explicit `publish: true` publishes. Identical submissions return `changed: false`. Wiki links resolve by path, ID or title to visible published pages. Use paths for ambiguous titles. Images up to 6 MB and 16 megapixels are converted to WebP. Use the returned `src` in Markdown. Media URLs are publicly readable.

Detaching transfers control to the local owner and permanently blocks further writes for that ID. Conflicts return 409, invalid notes 422, invalid keys 401, rate limits 429. There is no automatic scanning, deletion or full vault sync.

## Backup, restore and update

Use the bundled database and a trusted local filesystem with restricted permissions. Choose a **new** directory outside the checkout. Backups contain private data. Encrypt them before external storage. Keep the previous source revision and environment separately.

```sh
./backup.sh backup /absolute/path/to/new-backup
git pull --ff-only && docker compose pull --ignore-buildable && docker compose up -d --build
docker compose ps
```

For release archives extract the new sources first and retain the same project name and private environment. Startup applies migrations. Never delete volumes during an update.

For a restore use a fresh project and empty volumes, matching source version, a separate port and indexing disabled. Use a trusted backup taken after owner setup. The restore checks hashes and refuses a populated database or media directory. The stored password and connector keys are restored. Rotate keys if needed.

```sh
./backup.sh restore /absolute/path/to/new-backup
docker compose up -d --build
```

Confirm the owner can log in, inspect settings and media, and test links before switching traffic. To roll back, switch traffic back to the previous intact instance.

## Development

Python 3.12, uv, PostgreSQL 17. Set `TEST_DATABASE_URL` to a disposable PostgreSQL 17 server with permission to create databases. Install pg_dump and pg_restore for the logical restore test.

```sh
uv sync --locked
uv run ruff check .
uv run pytest -q
uv run uvicorn cms.main:app --host 127.0.0.1 --no-proxy-headers
```

For the last command use native connection settings as described above. Application modules live in `cms/`, the first migration in `migrations/versions/0001_initial_core.py` and integration tests in `tests/`.

## Licensing

OpenPsy CMS is available under the GNU Affero General Public License, version 3 only
(SPDX identifier `AGPL-3.0-only`). See [LICENSE](LICENSE) for the full terms.

If you run a modified version that supports remote interaction, prominently offer
its network users free access to the corresponding source for that version.
Keep deployment secrets and private site data outside the source tree.

The copyright holders may offer separate commercial terms in the future for code
they have the rights to license. This repository grants no additional commercial
exception. Contributors retain their copyright. Any alternative licensing of
their contributions requires the necessary rights or separate permission.

### Личный кабинет

Владелец создаёт учётную запись в разделе «Пользователи» панели /admin/.
Открытой регистрации нет. На /my-account/ пользователь входит по логину
и паролю, меняет отображаемое имя и пароль, завершает сеанс. Передавайте
первый пароль лично и попросите пользователя сразу заменить его.
Смена пароля завершает все сеансы пользователя. Отключение учётной записи
сохраняет профиль и блокирует вход. Срок сеанса составляет восемь часов.
Сеансы посетителей отделены от администрирования и исключены из резервной копии.
Путь /my-account/ зарезервирован. Перед обновлением проверьте отсутствие
одноимённой страницы или перенаправления.
