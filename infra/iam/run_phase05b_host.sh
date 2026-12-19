#!/usr/bin/env bash
set -euo pipefail

PROJECT="aurora-iam-phase05b-${RANDOM}"
export AURORA_KEYCLOAK_ADMIN_USERNAME="kc-admin-${RANDOM}"
export AURORA_KEYCLOAK_ADMIN_PASSWORD="$(openssl rand -hex 24)"
cleanup() { docker compose -p "$PROJECT" -f compose.iam.yaml down --volumes --remove-orphans; }
trap cleanup EXIT

docker compose -p "$PROJECT" -f compose.iam.yaml up -d --build --wait --wait-timeout 180 keycloak backend-iam
curl --fail --retry 30 --retry-delay 2 --retry-all-errors "http://127.0.0.1:8180/realms/aurora/.well-known/openid-configuration" >/dev/null
curl --fail --retry 30 --retry-delay 2 --retry-all-errors "http://127.0.0.1:8181/api/health" >/dev/null
docker run --rm --network "${PROJECT}_iam" \
  -e AURORA_KEYCLOAK_ADMIN_USERNAME -e AURORA_KEYCLOAK_ADMIN_PASSWORD \
  -e KEYCLOAK_BASE=http://keycloak:8080 -e BACKEND_BASE=http://backend-iam:8000 \
  -v "$PWD/infra/iam:/work/infra/iam:ro" mcr.microsoft.com/playwright:v1.58.2-noble \
  bash -euc 'npm install --prefix /tmp/iam-playwright --no-save playwright@1.58.2 && NODE_PATH=/tmp/iam-playwright/node_modules node /work/infra/iam/browser_oidc_test.cjs'
test "$(curl --silent --output /dev/null --write-out '%{http_code}' http://127.0.0.1:8181/api/admin/demo/status)" = 401
echo "PASS Phase 05-B Docker OIDC/MFA smoke integration"
