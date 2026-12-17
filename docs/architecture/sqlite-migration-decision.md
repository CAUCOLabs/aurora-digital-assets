# SQLite Data Migration Decision

## Status

Accepted on 2026-12-17.

## Context

Aurora is a banking integration prototype with synthetic
demonstration data.

PostgreSQL application support has passed the complete
307-test regression suite.

## Verified inventory

The default local SQLite database files were not present.

Docker and Kubernetes persistence were inspected using
read-only SQLite connections.

| Record type | Docker | Kubernetes |
| --- | ---: | ---: |
| Known demo customers | 1 | 1 |
| Other customers | 0 | 0 |
| Authentication challenges | 1 | 1 |
| Bank sessions | 1 | 1 |
| Audit events | 0 | 0 |
| Review cases | 0 | 0 |
| Evidence records | 0 | 0 |

All four inspected SQLite databases passed integrity checks.

Docker database sizes:

- aurora.db: 57344 bytes
- aurora_demo.db: 32768 bytes

Kubernetes database sizes:

- aurora.db: 49152 bytes
- aurora_demo.db: 24576 bytes

## Decision

Do not implement a SQLite-to-PostgreSQL data migration tool
for the current prototype.

The known demonstration customer is reproducible through
the initial PostgreSQL migration.

Existing authentication challenges and sessions do not
require migration.

No audit or review records requiring preservation were
identified in the inspected databases.

## Rationale

A migration tool would introduce implementation, testing
and maintenance costs without a demonstrated benefit.

## Data preservation

Retain the existing Docker volume and Kubernetes PVC.

This decision does not authorize deleting, overwriting
or resetting existing SQLite data.

## Limitations

The inventory covers the default local database paths,
the known Docker volume and the active Aurora Kubernetes PVC.

It does not certify the absence of other database copies
or external datasets.

Customer identity was checked against the known demo
identifier without printing credentials or session tokens.

## Reconsideration criteria

Reconsider this decision if Aurora introduces:

- Non-reproducible business records.
- Audit evidence requiring retention.
- External datasets requiring preservation.
- Production migration requirements.

## Next phase

Evaluate PostgreSQL infrastructure integration.

The existing PostgreSQL image remains experimental due
to unresolved security findings.
