#!/bin/sh
set -eu
# Generated password consists only of lowercase hexadecimal characters.
psql -v ON_ERROR_STOP=1 --username postgres --dbname cms <<SQL
CREATE ROLE cms LOGIN PASSWORD '$(cat /run/cms/db)';
ALTER DATABASE cms OWNER TO cms;
SQL
