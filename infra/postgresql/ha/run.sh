#!/usr/bin/env bash

set -Eeuo pipefail

# Reproducible, single-host laboratory exercise. Every resource is unique and
# is removed by the EXIT trap; this runner never addresses the normal Compose
# deployment or existing aurora-ha-* resources.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RUN_ID="aurora-ha-dr-${USER:-user}-$(date +%s)-$$"
NETWORK="${RUN_ID}-network"
PRIMARY="${RUN_ID}-primary"
STANDBY="${RUN_ID}-standby"
RESTORE="${RUN_ID}-restore"
PRIMARY_VOLUME="${RUN_ID}-primary-data"
STANDBY_VOLUME="${RUN_ID}-standby-data"
RESTORE_VOLUME="${RUN_ID}-restore-data"
IMAGE="aurora-postgres:17.12-local"
DB_PASSWORD="$(openssl rand -hex 32)"
REPLICATION_PASSWORD="$(openssl rand -hex 32)"
BACKUP="$(mktemp "${TMPDIR:-/tmp}/${RUN_ID}.XXXXXX.dump")"
STARTED=0

cleanup() {
  set +e
  docker logs "$PRIMARY" 2>/dev/null | tail -80 || true
  docker logs "$STANDBY" 2>/dev/null | tail -80 || true
  docker logs "$RESTORE" 2>/dev/null | tail -80 || true
  docker rm -f "$PRIMARY" "$STANDBY" "$RESTORE" >/dev/null 2>&1 || true
  docker volume rm "$PRIMARY_VOLUME" "$STANDBY_VOLUME" "$RESTORE_VOLUME" >/dev/null 2>&1 || true
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
  rm -f "$BACKUP"
}
trap cleanup EXIT

command -v docker >/dev/null
command -v openssl >/dev/null
docker image inspect "$IMAGE" >/dev/null || docker build -t "$IMAGE" "$ROOT/infra/postgresql"
docker network create --internal "$NETWORK" >/dev/null

run_db() {
  local name="$1" volume="$2"
  docker run -d --name "$name" --network "$NETWORK" \
    -e POSTGRES_DB=aurora -e POSTGRES_USER=aurora_admin \
    -e POSTGRES_PASSWORD="$DB_PASSWORD" -e POSTGRES_INITDB_ARGS='--data-checksums --auth-host=scram-sha-256' \
    -v "$volume:/var/lib/postgresql/data" "$IMAGE" \
    postgres -c wal_level=replica -c max_wal_senders=10 -c wal_keep_size=64MB \
      -c password_encryption=scram-sha-256 >/dev/null
}

wait_ready() {
  local name="$1"
  for _ in $(seq 1 60); do
    docker exec "$name" pg_isready -U aurora_admin -d aurora >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "ERROR: $name did not become ready" >&2
  return 1
}

psql_db() {
  docker exec -e PGPASSWORD="$DB_PASSWORD" "$1" psql -U aurora_admin -d aurora -v ON_ERROR_STOP=1 "$@"
}

echo "Building/using $IMAGE"
run_db "$PRIMARY" "$PRIMARY_VOLUME"
wait_ready "$PRIMARY"
docker exec -e PGPASSWORD="$DB_PASSWORD" "$PRIMARY" psql -U aurora_admin -d aurora -v ON_ERROR_STOP=1 \
  -c "CREATE ROLE aurora_repl WITH REPLICATION LOGIN PASSWORD '$REPLICATION_PASSWORD';" \
  -c "CREATE TABLE ha_probe (id integer PRIMARY KEY, payload text NOT NULL);" \
  -c "INSERT INTO ha_probe SELECT id, md5(id::text || ':aurora-ha-dr') FROM generate_series(1,11000) AS id;" \
  -c "SELECT pg_reload_conf();" >/dev/null

# pg_hba is intentionally narrowed to this isolated Docker network and role.
docker exec "$PRIMARY" sh -ec "printf '%s\n' 'host replication aurora_repl 172.16.0.0/12 scram-sha-256' >> \"\${PGDATA}/pg_hba.conf\""
docker exec -e PGPASSWORD="$DB_PASSWORD" "$PRIMARY" psql -U aurora_admin -d aurora -c 'SELECT pg_reload_conf()' >/dev/null

docker volume create "$STANDBY_VOLUME" >/dev/null
docker run --rm --name "${RUN_ID}-basebackup" --entrypoint pg_basebackup --network "$NETWORK" \
  -e PGPASSWORD="$REPLICATION_PASSWORD" -v "$STANDBY_VOLUME:/var/lib/postgresql/data" "$IMAGE" \
  -h "$PRIMARY" -U aurora_repl -D /var/lib/postgresql/data -Fp -Xs -P -R >/dev/null
docker run --rm --entrypoint sh -v "$STANDBY_VOLUME:/var/lib/postgresql/data" "$IMAGE" \
  -ec 'test -f /var/lib/postgresql/data/standby.signal'

run_db "$STANDBY" "$STANDBY_VOLUME"
wait_ready "$STANDBY"
for _ in $(seq 1 60); do
  state=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -tAc 'SELECT pg_is_in_recovery()' | tr -d '[:space:]')
  [ "$state" = t ] && break
  sleep 1
done
[ "${state:-}" = t ] || { echo 'ERROR: standby did not enter recovery' >&2; exit 1; }

checksum_before=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$PRIMARY" psql -U aurora_admin -d aurora -tAc "SELECT md5(string_agg(id || ':' || payload, ',' ORDER BY id)) FROM ha_probe" | tr -d '[:space:]')
checksum_standby=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -tAc "SELECT md5(string_agg(id || ':' || payload, ',' ORDER BY id)) FROM ha_probe" | tr -d '[:space:]')
[ "$checksum_before" = "$checksum_standby" ] || { echo 'ERROR: initial checksum mismatch' >&2; exit 1; }

docker kill -s KILL "$PRIMARY" >/dev/null
running=$(docker inspect -f '{{.State.Running}}' "$PRIMARY")
[ "$running" = false ] || { echo 'ERROR: original primary is still running' >&2; exit 1; }
failure_ns=$(date +%s%N)
docker exec "$STANDBY" pg_ctl -D /var/lib/postgresql/data promote -w >/dev/null
promotion_ns=$(date +%s%N)
recovery_ms=$(( (promotion_ns - failure_ns) / 1000000 ))
wait_ready "$STANDBY"
promoted=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -tAc 'SELECT NOT pg_is_in_recovery()' | tr -d '[:space:]')
[ "$promoted" = t ] || { echo 'ERROR: standby promotion failed' >&2; exit 1; }

docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -v ON_ERROR_STOP=1 \
  -c "INSERT INTO ha_probe VALUES (11001, md5('post-failover-write'));" >/dev/null
count=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -tAc 'SELECT count(*) FROM ha_probe' | tr -d '[:space:]')
[ "$count" = 11001 ] || { echo "ERROR: expected 11001 records, got $count" >&2; exit 1; }
checksum_after=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" psql -U aurora_admin -d aurora -tAc "SELECT md5(string_agg(id || ':' || payload, ',' ORDER BY id)) FROM ha_probe" | tr -d '[:space:]')

docker exec -e PGPASSWORD="$DB_PASSWORD" "$STANDBY" pg_dump -U aurora_admin -d aurora --format=custom --no-owner --no-acl > "$BACKUP"
[ -s "$BACKUP" ] || { echo 'ERROR: logical backup is empty' >&2; exit 1; }
run_db "$RESTORE" "$RESTORE_VOLUME"
wait_ready "$RESTORE"
docker exec -i -e PGPASSWORD="$DB_PASSWORD" "$RESTORE" pg_restore -U aurora_admin -d aurora --no-owner --no-acl < "$BACKUP"
restore_checksum=$(docker exec -e PGPASSWORD="$DB_PASSWORD" "$RESTORE" psql -U aurora_admin -d aurora -tAc "SELECT md5(string_agg(id || ':' || payload, ',' ORDER BY id)) FROM ha_probe" | tr -d '[:space:]')
[ "$restore_checksum" = "$checksum_after" ] || { echo 'ERROR: restoration checksum mismatch' >&2; exit 1; }

echo "PASS: records=11000 before failure, 11001 after failover, record_loss=0"
echo "PASS: recovery_time_ms=$recovery_ms"
echo "PASS: replication_checksum=$checksum_before"
echo "PASS: post_failover_checksum=$checksum_after"
echo "PASS: restoration_checksum=$restore_checksum"
echo "NOTE: single-host laboratory observation; this does not establish production RPO/RTO guarantees."
