#!/bin/sh
# For the bundled database only. Use the same COMPOSE_PROJECT_NAME and COMPOSE_FILE as the site.
set -eu
umask 077
cd "$(dirname "$0")"
[ "$#" -eq 2 ] || { echo "usage: ./backup.sh backup|restore DIRECTORY" >&2; exit 2; }
grep -qx 'DATABASE_URL=auto' .env || { echo 'Bundled PostgreSQL required' >&2; exit 1; }
dir=$2
case "$1" in
backup)
  mkdir -- "$dir"
  docker compose exec -T db pg_dump --exclude-table-data=public.member_sessions -U cms -d cms --no-owner --no-acl -Fc > "$dir/db.dump"
  docker compose exec -T cms python -m cms.archive backup > "$dir/media.tar"
  (cd "$dir" && sha256sum db.dump media.tar > SHA256SUMS)
  ;;
restore)
  (cd "$dir" && sha256sum -c SHA256SUMS)
  [ -z "$(docker compose ps -q cms)" ] || { echo 'Requires a new, stopped instance' >&2; exit 1; }
  docker compose up -d --wait db
  count=$(docker compose exec -T db psql -U cms -d cms -Atc "SELECT count(*) FROM pg_tables WHERE schemaname='public'")
  [ "$count" = 0 ] || { echo 'Requires an empty database' >&2; exit 1; }
  docker compose run -T --build --no-deps --rm cms python -m cms.archive restore < "$dir/media.tar"
  docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-acl -U cms -d cms < "$dir/db.dump"
  docker compose exec -T db psql -v ON_ERROR_STOP=1 -U cms -d cms -c "DELETE FROM sessions"
  ;;
*) exit 2;;
esac
