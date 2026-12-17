# PostgreSQL Image Security

## Scope

Aurora uses a derived PostgreSQL 17.12 Alpine image for
local development and integration testing.

This image is not certified or approved for production use.

## Upstream image

- PostgreSQL: 17.12
- Alpine: 3.25.1
- Architectures: linux/arm64 and linux/amd64
- Upstream image: postgres:17-alpine
- Pinned multi-architecture digest:

  sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428

## Security decision

The upstream image contains gosu 1.20, compiled with
Go 1.24.6, associated with multiple vulnerability findings.

Aurora runs PostgreSQL directly as UID/GID 70:70.
Root-to-postgres privilege switching is not required.

The derived image removes gosu and reconstructs the
filesystem using a multi-stage build with FROM scratch.

Removing the executable in a conventional additional
layer was rejected because the original executable
remained present in the historical image layers.

The final image contains one filesystem layer.

## Build

Dockerfile:

    infra/postgresql/Dockerfile

ARM64:

    docker build --platform linux/arm64 \
        -t aurora-postgres:17.12-arm64 \
        -f infra/postgresql/Dockerfile infra/postgresql

AMD64:

    docker build --platform linux/amd64 \
        -t aurora-postgres:17.12-amd64 \
        -f infra/postgresql/Dockerfile infra/postgresql

The image must run as UID/GID 70:70 with a writable
PostgreSQL data directory.

Running the official entrypoint as root is unsupported
because gosu has intentionally been removed.

## Vulnerability assessment

Assessment date: 2026-12-17.

Scanners:

- Docker Scout 1.18.1
- Trivy 0.77.0

Docker Scout reported zero vulnerabilities in both
derived architectures and indexed 62 packages.

Trivy reported the following results per architecture:

| Severity | Upstream | Derived |
|----------|---------:|--------:|
| Critical | 1 | 0 |
| High     | 30 | 0 |
| Medium   | 34 | 3 |
| Low      | 4 | 0 |
| Total    | 69 | 3 |

Reduction in Trivy findings: 95.65%.

No vulnerability exclusions were added.

Scanner results are point-in-time observations and
do not establish the absence of vulnerabilities.

## Residual vulnerability

Trivy identified CVE-2026-38753 in three packages:

| Package | Installed | Reported fixed version |
|---------|-----------|------------------------|
| busybox | 1.38.0-r9 | 1.38.0-r10 |
| busybox-binsh | 1.38.0-r9 | 1.38.0-r10 |
| ssl_client | 1.38.0-r9 | 1.38.0-r10 |

Severity: MEDIUM.

The refreshed Alpine 3.25 ARM64 package indexes
did not offer the reported fixed version.

A targeted upgrade simulation proposed no updates.

The residual risk is accepted for local development
and integration testing only.

Do not mix Alpine repositories or suppress this finding
to obtain a clean scanner report.

Reassess when the corrected packages become available.

Docker Scout did not report this vulnerability.
The discrepancy between scanners remains unresolved.

## PostgreSQL security advisories

The official PostgreSQL 17 security advisory registry
was reviewed on 2026-12-17.

No advisory requiring a release later than PostgreSQL
17.12 was identified in the consulted registry.

References:

- https://www.postgresql.org/support/security/17/
- https://www.postgresql.org/about/news/postgresql-187-1712-1616-1520-1425-and-19-rc-2-released-3442/

This review complements Trivy, which did not identify
the PostgreSQL engine as an independent component.

## Binary integrity

SHA256 checksums were compared against the corresponding
official upstream architecture for:

- postgres
- psql
- initdb
- pg_ctl
- pg_dump
- pg_restore
- pg_isready
- docker-entrypoint.sh

Result: 16 of 16 comparisons passed.

The inspected files are identical to the upstream files.

This does not constitute a complete filesystem or
shared-library integrity audit.

## Physical layer inspection

| Architecture | Filesystem layers | Entries inspected |
|--------------|------------------:|------------------:|
| ARM64 | 1 | 3896 |
| AMD64 | 1 | 3899 |

No filesystem entries or links referencing gosu
were detected in the exported final layers.

## Runtime validation

Both architectures passed:

- Fresh database initialization.
- PostgreSQL 17.12 version verification.
- UID/GID 70:70.
- Zero effective Linux capabilities.
- NoNewPrivs enabled.
- PGDATA permissions 0700.
- Data checksums enabled.
- SCRAM-SHA-256 authentication.
- Seven valid SCRAM authentication rules.
- Invalid password rejection.
- Exact persistence marker recovery after restart.

AMD64 was executed through emulation on Apple Silicon.

Native AMD64 validation remains pending in CI.

## Application regression

The complete Aurora backend test suite was executed
against the derived ARM64 PostgreSQL image.

Two independent disposable database instances were
used for operational and destructive administrative tests.

Results:

- Tests executed: 307
- Passed: 307
- Failures: 0
- Errors: 0
- Skipped: 0
- Duration: 3.769 seconds
- Migration checksums: 3/3 per instance
- Orphan evidence records: 0
- Residual advisory locks: 0

Temporary containers were removed after testing.

Existing PostgreSQL and SQLite volumes were preserved.

## Repository build verification

The repository Dockerfile was built for both architectures.

The filesystem layer digests and inspected runtime
configuration matched the validated experimental images.

ARM64 filesystem layer:

    sha256:c069b7a3ba75281d67ac3ea0580b02f90809889fc4db0a035ecb537fe2f4199f

AMD64 filesystem layer:

    sha256:ab073bf11ca2fe9679f9def08de0697624b59729c9822ad3ee01a9fd76d3e6c8

BuildKit reported no Dockerfile warnings.

The verification reused cached build layers.
Independent cache-free reproducibility was not established.

## Maintenance requirements

- Monitor upstream PostgreSQL security releases.
- Monitor Alpine fixes for CVE-2026-38753.
- Rebuild and scan both architectures after base updates.
- Revalidate manually restored image configuration
  when changing the upstream base.
- Repeat functional and application integration tests.
- Update Docker Scout during normal tooling maintenance.
- Validate AMD64 natively in GitHub Actions.

The image is approved for the next local integration
phase, subject to the limitations documented above.

Docker Compose, Kubernetes and CI integration are
separate subsequent implementation phases.
