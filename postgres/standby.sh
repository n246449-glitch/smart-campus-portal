#!/bin/sh
set -eu

if [ "$(id -u)" -eq 0 ]; then
    install -d -m 0700 -o postgres -g postgres "$(dirname "$PGDATA")"
    exec gosu postgres sh "$0"
fi

umask 077
username=$(printf '%s' "$POSTGRES_USER" | sed 's/[\\:]/\\&/g')
password=$(printf '%s' "$POSTGRES_PASSWORD" | sed 's/[\\:]/\\&/g')
printf 'postgres_primary:5432:replication:%s:%s\n' "$username" "$password" > "$PGPASSFILE"

if [ ! -e "$PGDATA" ]; then
    staging=$(mktemp -d "$(dirname "$PGDATA")/.basebackup.XXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    trap 'exit 1' HUP INT TERM
    pg_basebackup -h postgres_primary -U "$POSTGRES_USER" -D "$staging" -X stream -R -w
    mv -T "$staging" "$PGDATA"
    trap - EXIT HUP INT TERM
fi

if [ ! -s "$PGDATA/PG_VERSION" ] || [ ! -f "$PGDATA/standby.signal" ]; then
    echo "Expected an initialized PostgreSQL standby at $PGDATA" >&2
    exit 1
fi

exec postgres
