# Unified Storage Configuration

## Status

Validated locally on 2026-12-17.

Aurora supports SQLite and PostgreSQL through a unified
application storage configuration.

PostgreSQL support remains experimental and is not approved
for production deployment.

## Configuration

| Variable | Purpose |
| --- | --- |
| AURORA_STORAGE_BACKEND | sqlite (default) or postgresql |
| AURORA_POSTGRES_DSN | PostgreSQL application connection |
| AURORA_MIGRATION_DSN | Separate migration connection |
| AURORA_DATA_DIR | SQLite persistence directory |

Backend values are normalized by trimming whitespace and
converting to lowercase.

PostgreSQL requires an explicit application DSN.
Migration credentials cannot replace the application DSN.

The following legacy selectors are rejected:

- AURORA_AUTH_BACKEND
- AURORA_AUDIT_BACKEND
- AURORA_REVIEW_BACKEND

Legacy selectors are rejected even when their values match
the centralized configuration.

## Service integration

The centralized resolver is used by:

- AuthService
- AuditService
- ReviewCaseService
- DemoAdminService

PostgreSQL connection management also uses the centralized
DSN resolver.

Mixed storage backends are no longer supported.

## Application startup

FastAPI resolves the storage backend during its lifespan.

SQLite startup initializes both local databases:

- aurora.db
- aurora_demo.db

PostgreSQL startup performs read-only validation of:

- Database connectivity.
- Application and session identity: aurora_app.
- Database name: aurora.
- Access to core and evidence schemas.
- Seven required tables.
- Four required sequences.
- Required table and sequence privileges.

PostgreSQL startup does not initialize SQLite, execute
migrations or silently fall back to another storage backend.

Invalid configuration or failed database validation prevents
application startup.

Database driver exceptions are sanitized during startup
validation to avoid exposing connection details.

## Required PostgreSQL objects

### Tables

- core.bank_customers
- core.auth_challenges
- core.bank_sessions
- core.audit_events
- core.review_cases
- evidence.audit_events
- evidence.review_cases

### Sequences

- core.audit_event_number_seq
- core.review_case_number_seq
- evidence.audit_events_id_seq
- evidence.review_cases_id_seq

## Migration separation

Database bootstrap and migrations must be completed before
starting Aurora in PostgreSQL mode.

Migration execution remains the responsibility of:

    backend/scripts/migrate_postgresql.py

The application role does not require access to the
migration registry.

The startup validator checks required database objects and
permissions, not migration registry checksums.

## Verification results

Local verification completed on 2026-12-17.

| Verification | Result |
| --- | --- |
| Initial configuration contract | 22/22 |
| Permanent configuration tests | 19/19 |
| Connection factory contract | 5/5 |
| Unified service selector contract | 32/32 |
| Real PostgreSQL startup validation | 12/12 |
| Permanent lifespan tests | 8/8 |
| Real FastAPI startup scenarios | 8/8 |
| Default regression | 254 passed, 53 skipped |
| Full SQLite and PostgreSQL regression | 307/307 passed |
| Full regression skips | 0 |
| Latest full regression duration | 3.688 seconds |
| Dependency consistency | PASS |
| Orphan evidence records | 0 |
| Residual advisory locks | 0 |
| Operational migration checksums | 3/3 |

The full regression used separate disposable PostgreSQL
instances for operational and destructive administrative
tests.

Real Uvicorn startup tests confirmed that PostgreSQL mode
does not generate SQLite files in the configured data
directory.

Failed startup did not apply migrations automatically.

The administrative test database retained its demo customer
and contained no operational records after test cleanup.

## Logical identifier mappings

Audit events:

    core.audit_events.event_id
    evidence.audit_events.event_id

Review cases:

    core.review_cases.case_id
    evidence.review_cases.review_case_id

These mappings were used for the final orphan checks.

## Known limitations

- The PostgreSQL container image has unresolved security
  findings and is restricted to experimental local testing.
- PostgreSQL is not yet integrated into Docker Compose,
  Kubernetes or the CI pipeline.
- The health endpoint remains static and does not provide
  continuous database readiness verification.
- Startup validation does not certify every column,
  constraint, index, migration checksum or privilege boundary.
- Real database startup checks were executed manually.
  Permanent lifespan tests use mocks.
- Existing SQLite data migration into PostgreSQL has not
  been implemented or validated.
- PostgreSQL production readiness has not been established.

## Deployment policy

SQLite remains the default backend.

PostgreSQL requires explicit configuration and a previously
prepared database.

Do not deploy the experimental PostgreSQL image to production.
