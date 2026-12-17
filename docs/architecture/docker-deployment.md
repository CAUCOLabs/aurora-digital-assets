# Docker Deployment Architecture

## Scope

Aurora Digital Assets supports a real local containerized
deployment of its simulated banking application.

The banking operations, customer records, authentication
flows and infrastructure security scenarios remain fictional.
This deployment is not certified for production use.

## Architecture

    Browser (127.0.0.1:8080)
        |
        v
    Nginx / React frontend
        |
        | /api reverse proxy
        v
    FastAPI backend (internal port 8000)
        |
        v
    Persistent SQLite volume
        |-- aurora.db
        |-- aurora_demo.db

## Container Configuration

| Component | Configuration |
|---|---|
| Backend image | aurora-backend:0.1.2-local |
| Frontend image | aurora-frontend:0.1.1-local |
| Python | 3.12.16 |
| Node.js build environment | 26.8.1 |
| Nginx | 1.31.7 |
| Backend UID/GID | 10001:10001 |
| Frontend UID/GID | 101:101 |
| Validated platform | Linux ARM64 |
| Persistent volume | aurora-backend-data |
| Data directory | /app/data |

Both containers run as non-root users.

Only the frontend port is published to the host,
bound to the loopback interface.

The backend is accessible through the private Docker
network and the Nginx reverse proxy.

Both services include health checks.

## Local Deployment

Requirements:

- Docker Engine or Docker Desktop
- Docker Compose v2

From the repository root:

    docker volume create aurora-backend-data
    docker compose build
    docker compose up -d --wait --wait-timeout 120

Open:

    http://127.0.0.1:8080

Verify:

    docker compose ps
    curl -fsS http://127.0.0.1:8080/healthz
    curl -fsS http://127.0.0.1:8080/api/health
    curl -fsS http://127.0.0.1:8080/api/accounts

Stop services:

    docker compose stop

Remove containers and the Compose network:

    docker compose down

The external named volume is retained independently
of the Compose application lifecycle.

## Dependency Management

- Python dependencies are pinned in requirements.lock.txt.
- Frontend dependencies are locked in package-lock.json.
- Container base images are pinned by digest.
- Operating system packages are updated during image builds.
- The frontend uses a multi-stage build.
- Build tools are excluded from the frontend runtime image.

Operating system package upgrades depend on repository
availability at build time. Builds are therefore not
guaranteed to be byte-for-byte reproducible.

## Security Assessment

Assessment date: 2026-12-16.
Scanner: Docker Scout CLI 1.18.1.
Platform: Linux ARM64.

| Severity | Backend before | Backend after | Frontend before | Frontend after |
|---|---:|---:|---:|---:|
| Critical | 0 | 0 | 14 | 0 |
| High | 7 | 2 | 39 | 3 |
| Medium | 7 | 2 | 25 | 1 |
| Low | 41 | 28 | 6 | 1 |
| Unspecified | 7 | 6 | 12 | 12 |
| Total | 62 | 38 | 96 | 17 |

Combined findings decreased from 158 to 55,
a reduction of approximately 65.2 percent.

High-severity findings decreased from 46 to 5.
No critical findings remained in the final scans.

These counts represent scanner findings across both
images, not necessarily unique CVEs.

Final scanned image digest prefixes:

- Backend: 6ce6fe9b74ba
- Frontend: 2fc4c5f05f4c

### Residual Findings

The backend retains findings associated with Perl
and setuptools.

The installed and imported setuptools version is 84.1.0.
Docker Scout also identifies version 70.3.0 through
the internal pip SBOM:

    /usr/local/lib/python3.12/site-packages/pip/_vendor/bom.cdx.json

The original SBOM has been preserved.
The finding has not been suppressed or classified
as a confirmed false positive.

Residual frontend findings also remain.
Zero critical findings does not imply zero security risk.

To repeat the scans:

    docker scout cves local://aurora-backend:0.1.2-local
    docker scout cves local://aurora-frontend:0.1.1-local

## Functional Validation

The following checks were completed during development:

- 204 backend tests passed inside the final Linux image.
- Python dependency consistency check passed.
- Frontend lint and production build passed.
- Frontend and backend container health checks passed.
- Nginx reverse proxy and backend API access verified.
- Simulated authentication lifecycle verified through Nginx.
- SQLite persistence across container recreation verified.
- Both SQLite database integrity checks passed.
- Non-root container execution verified.

The authentication smoke test was performed before
the final backend security rebuild. Health and accounts
API checks were repeated after the final deployment.

## PostgreSQL Alternative

PostgreSQL is available through the separate
`compose.postgresql.yaml` file. The default `compose.yaml`
continues to use SQLite and the external `aurora-backend-data`
volume.

The PostgreSQL profile uses:

- `aurora-postgres:17.12-local` without a published database port;
- a dedicated `aurora-postgresql-data` volume;
- private `app` and internal `database` networks;
- a one-shot migration container that provisions the application
  login and applies the three checksummed migrations;
- backend startup only after the migration container succeeds;
- read-only file secrets, with the administrative secret mounted
  only by PostgreSQL and the migration job;
- the Alpine backend image `aurora-backend:0.2.0-alpine`.

Generate local credentials before starting it:

    ./infra/postgresql/generate-secrets.sh
    docker compose -f compose.postgresql.yaml up -d --wait --wait-timeout 180

Validated locally on 2026-12-17:

- HTTP health and accounts API through the frontend proxy;
- demo authentication lifecycle;
- three migrations applied once and skipped on repeat execution;
- persistence after PostgreSQL restart;
- full 342-test regression against PostgreSQL;
- backend UID 10001 without the administrative secret.

The PostgreSQL image remains a local prototype image. Trivy
reports residual SQLite and BusyBox findings documented in
`postgresql-image-security.md`; no findings are suppressed.

## Current Limitations

- Local development deployment only.
- Linux ARM64 validated; AMD64 not yet validated.
- SQLite remains the default persistence layer; PostgreSQL is an
  explicit local alternative.
- Residual image vulnerabilities remain.
- No production authentication or authorization.
- No production TLS configuration.
- Kubernetes PostgreSQL deployment is validated locally; managed
  Kubernetes deployment is out of scope.
- No Terraform-managed infrastructure yet.
- No Azure deployment yet.
- GitHub Actions now scans the PostgreSQL application images and
  preserves the reports as artifacts.
- No production observability or high availability.

This infrastructure is a foundation for subsequent
Kubernetes, infrastructure-as-code and cloud deployment work.
