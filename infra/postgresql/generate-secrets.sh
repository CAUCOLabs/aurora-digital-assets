#!/usr/bin/env bash

set -euo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SECRET_DIR="$ROOT/.secrets"

command -v openssl >/dev/null

if [ -L "$SECRET_DIR" ]; then
    echo "ERROR: secret directory cannot be a symbolic link" >&2
    exit 1
fi

mkdir -p "$SECRET_DIR"
chmod 700 "$SECRET_DIR"

for filename in postgres-password migration-dsn application-dsn; do
    if [ -e "$SECRET_DIR/$filename" ] || \
       [ -L "$SECRET_DIR/$filename" ]; then
        echo "ERROR: credentials already exist; refusing overwrite" >&2
        exit 1
    fi
done

ADMIN_PASSWORD="$(openssl rand -hex 32)"
APP_PASSWORD="$(openssl rand -hex 32)"

test "${#ADMIN_PASSWORD}" -eq 64
test "${#APP_PASSWORD}" -eq 64
test "$ADMIN_PASSWORD" != "$APP_PASSWORD"

# Prevent accidental overwrites.
set -C

printf '%s' "$ADMIN_PASSWORD" \
    > "$SECRET_DIR/postgres-password"

printf 'postgresql://aurora_admin:%s@postgres:5432/aurora' \
    "$ADMIN_PASSWORD" > "$SECRET_DIR/migration-dsn"

printf 'postgresql://aurora_app:%s@postgres:5432/aurora' \
    "$APP_PASSWORD" > "$SECRET_DIR/application-dsn"

unset ADMIN_PASSWORD APP_PASSWORD

echo "SUCCESS: PostgreSQL credentials generated"
