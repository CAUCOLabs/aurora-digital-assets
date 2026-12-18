# High Availability and Disaster Recovery

## Reproducible automated laboratory test

The isolated integration test can be run locally from the repository root:

```sh
./infra/postgresql/ha/run.sh
```

It builds or reuses the pinned `aurora-postgres:17.12-local` image, creates
unique ephemeral Docker resources, initializes a checksummed primary, creates
an asynchronous physical standby with `pg_basebackup`, verifies matching
checksums, sends `SIGKILL` to the primary, asserts that it is stopped before
promotion, promotes the standby, performs a post-failover write, and restores
an independent `pg_dump` archive into a third database. Credentials, Docker
volumes, the internal network, and the temporary archive are removed by the
runner's cleanup trap. The dedicated workflow is
`.github/workflows/ha-dr.yml`.

## Validation environment

- PostgreSQL 17.12 hardened Aurora image.
- macOS ARM64 with Docker Desktop.
- Isolated internal Docker network.
- Independent primary, standby and restore volumes.
- Non-root UID/GID 70:70.
- All Linux capabilities dropped.
- No published database ports.
- SCRAM authentication and data checksums.

## Observed results

| Test | Result |
|---|---|
| Physical base backup | PASS, 31273 KiB |
| pg_verifybackup | PASS |
| Asynchronous streaming replication | PASS |
| Replicated records | 11000 |
| Logical checksum comparison | PASS |
| Abrupt primary termination (SIGKILL) | PASS |
| Manual standby promotion | PASS |
| Post-failover write | PASS |
| Observed record loss | 0 |
| Observed database recovery time | 0.612 seconds |
| Logical backup and catalog validation | PASS |
| Backup size | 82.8 KiB |
| Backup generation and catalog check | 0.187 seconds |
| Independent transactional restore | PASS |
| Restored records | 11001 |
| Restore SQL execution time | 0.124 seconds |

Replication checksum:
4b7f1a70c7cf623d377c489d0d1f82ac

Restoration checksum:
e7543cd0013cf604d24700b79fc9bef6

## Limitations

- Single-host laboratory, not independent failure domains.
- Synthetic data, not a complete Aurora application database.
- Manual failover, not automatic high availability.
- No application reconnection or endpoint switching test.
- Asynchronous replication does not guarantee zero data loss.
- Recovery timing excludes automated failure detection.
- Restore timing excludes infrastructure provisioning.
- No sustained workload or network partition testing.
- No automated fencing or split-brain prevention.
- Replication slot WAL retention requires monitoring.
- Backup encryption, offsite storage and PITR remain pending.
- Global database roles were not included in the logical backup.
- Azure availability and disaster recovery remain unverified.
- The automated runner is a single-host Docker exercise; it does not provide
  fencing, automatic failover, independent failure domains, or production
  monitoring.

These measurements are laboratory observations, not production
RPO/RTO guarantees or service-level agreements.
