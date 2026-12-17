# PostgreSQL Migration Job

## Status

Validated on 2026-12-17 for local prototype deployment.

The migration job is a dedicated, one-shot container responsible
for application credential provisioning and PostgreSQL schema
migrations.

It is not a production-approved deployment.

## Implementation

- Dockerfile: backend/Dockerfile.migration
- Build context: backend/
- Context restrictions: backend/Dockerfile.migration.dockerignore
- Python: 3.12.16
- Operating system: Alpine Linux 3.25.1
- Runtime UID/GID: 10001:10001
- PostgreSQL compatibility: 17.12
- Psycopg binary implementation
- libpq: 18.7

Pinned base image:

python:3.12-alpine@sha256:cacea6413405af7efdaae645a67f890109dc8a3b5f138162491a2e56e87306a8

## Dependency minimization

The original Debian-based migration image reused the entire
backend dependency lock containing 22 application packages.

The dedicated Alpine image extracts only three dependencies
from the existing backend lock:

- psycopg==3.3.10
- psycopg-binary==3.3.10
- typing_extensions==4.16.0

All dependencies are installed using binary wheels.

Pip is upgraded during construction, dependency consistency
is checked, and pip is subsequently uninstalled.

No separate dependency lock is maintained.

The runtime does not include the backend web application,
FastAPI, Uvicorn or Pydantic.

## Execution

The container executes:

1. scripts/provision_postgresql.py
2. scripts/migrate_postgresql.py

The migration command runs only if provisioning succeeds.

The container exits after completion and is not intended
to run as a persistent service.

## Credentials

The job supports file-based credentials:

- AURORA_MIGRATION_DSN_FILE
- AURORA_POSTGRES_DSN_FILE

Credentials are supplied at runtime through read-only mounts.

The image does not contain application credentials.

The administrative DSN is required by the migration job,
not by the regular backend runtime.

Existing application credentials are verified rather than
automatically rotated.

## Image identities

ARM64:

- Tag: aurora-migration:0.3.0-arm64
- Image ID: sha256:9ddb7e9b8aa4d627d6c6d11c808b3de731121c298fb6c0a9b0756f7b2eafcc14
- Size: 23387106 bytes

AMD64:

- Tag: aurora-migration:0.3.0-amd64
- Image ID: sha256:80c0633289ffb191b99156773750ed7fdcbaca4507c624261b8069e0448ef14e
- Size: 24062547 bytes

Original Debian ARM64 image size: 77976534 bytes.

ARM64 image size reduction: approximately 70 percent.

## Security validation

Scanners:

- Docker Scout 1.18.1
- Trivy 0.77.0

Results on 2026-12-17:

| Architecture | Scanner | Critical | High | Medium | Low |
|--------------|---------|----------|------|--------|-----|
| ARM64 | Scout | 0 | 0 | 0 | 0 |
| ARM64 | Trivy | 0 | 1 | 3 | 0 |
| AMD64 | Scout | 0 | 0 | 0 | 0 |
| AMD64 | Trivy | 0 | 0 | 0 | 0 |

No vulnerabilities were reported in the three installed
Python distributions.

Removing pip from the active runtime filesystem eliminated
the reported setuptools findings.

No vulnerability suppression rules were introduced.

## Residual vulnerabilities

ARM64:

- CVE-2026-119586: sqlite-libs, HIGH
- CVE-2026-38753: busybox, MEDIUM
- CVE-2026-38753: busybox-binsh, MEDIUM
- CVE-2026-38753: ssl_client, MEDIUM

These represent four package-level findings and two
distinct CVE identifiers.

Installed package versions:

| Package | ARM64 | AMD64 |
|---------|-------|-------|
| busybox | 1.38.0-r9 | 1.38.0-r10 |
| busybox-binsh | 1.38.0-r9 | 1.38.0-r10 |
| ssl_client | 1.38.0-r9 | 1.38.0-r10 |
| sqlite-libs | 3.54.1-r0 | 3.54.1-r1 |

AMD64 contains the versions identified by Trivy as fixed.

The ARM64 fixes were unavailable in the official repositories
during the preceding package policy checks.

No repository mixing, forced package removal or vulnerability
suppression was performed.

Residual risk is accepted only for local prototype validation.

## Functional integration

Both final images were tested against separate fresh
PostgreSQL 17.12 instances.

Test environments used:

- Isolated internal Docker networks
- No published database ports
- Temporary randomly generated credentials
- Read-only credential mounts
- Non-root execution
- All Linux capabilities dropped
- No-new-privileges enabled
- PostgreSQL data checksums
- SCRAM-SHA-256 authentication

Verified on ARM64 and AMD64:

- Initial application login provisioning
- Three migrations applied on first execution
- Existing application credentials verified on second execution
- Zero migrations applied on second execution
- All three migration SHA-256 checksums matched
- Seven application tables
- One synthetic demo customer
- Application authentication as aurora_app
- Migration registry schema inaccessible to aurora_app
- PostgreSQL data checksums enabled

Existing Aurora databases, credentials and persistent
volumes were not used.

## Limitations

- AMD64 execution was emulated, not native.
- ARM64 retains one high and three medium package findings.
- Scanner coverage and vulnerability databases are incomplete.
- Zero detected vulnerabilities does not establish security.
- Pip is absent from the active runtime but remains in
  historical base-image layers.
- Bundled ensurepip wheels were not independently audited.
- OS package upgrades are time-dependent.
- Cache-free byte-for-byte reproducibility is not established.
- Native bundled library security is not exhaustively verified.
- Docker Compose orchestration remains pending.
- Kubernetes and CI integration remain pending.
- Full application regression with PostgreSQL remains pending
  for the latest provisioning changes.

## Conclusion

The migration job is functionally validated for the local
Aurora PostgreSQL prototype.

Further image optimization is deferred until relevant
security updates or new evidence justify additional work.

The next implementation step is Docker Compose integration.
