"""Apply versioned Aurora PostgreSQL migrations."""

import hashlib
import re
import sys
from pathlib import Path

import psycopg

# Preserve direct script execution from outside the backend directory.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.storage_config import resolve_dsn


MIGRATIONS_DIR = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "postgresql"
)

MIGRATION_PATTERN = re.compile(r"(\d{3})_[a-z0-9_]+\.sql")

LOCK_ID = 731820260001


def discover_migrations():
    migrations = {}

    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = MIGRATION_PATTERN.fullmatch(path.name)

        if not match:
            raise RuntimeError(f"Invalid migration filename: {path.name}")

        version = int(match.group(1))

        if version <= 0 or version in migrations:
            raise RuntimeError(f"Invalid or duplicate version: {version}")

        content = path.read_bytes()
        checksum = hashlib.sha256(content).hexdigest()

        migrations[version] = (
            path.name,
            checksum,
            content.decode("utf-8"),
        )

    if not migrations:
        raise RuntimeError("No migrations found")

    if sorted(migrations) != list(range(1, len(migrations) + 1)):
        raise RuntimeError("Migration versions must be contiguous")

    return migrations


def migrate():
    migrations = discover_migrations()
    dsn = resolve_dsn("AURORA_MIGRATION_DSN")

    applied_now = []

    with psycopg.connect(dsn) as connection:
        connection.execute("SET LOCAL ROLE aurora_migrator")
        connection.execute("SET LOCAL search_path TO pg_catalog")

        connection.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (LOCK_ID,),
        )

        rows = connection.execute(
            """
            SELECT version, filename, checksum_sha256
            FROM migration.schema_migrations
            ORDER BY version
            """
        ).fetchall()

        applied = {
            version: (filename, checksum)
            for version, filename, checksum in rows
        }

        if sorted(applied) != list(range(1, len(applied) + 1)):
            raise RuntimeError("Invalid migration history")

        for version, recorded in applied.items():
            if version not in migrations:
                raise RuntimeError(
                    f"Applied migration missing: {version}"
                )

            filename, checksum, _ = migrations[version]

            if recorded != (filename, checksum):
                raise RuntimeError(
                    f"Migration integrity mismatch: {filename}"
                )

        for version, migration in migrations.items():
            filename, checksum, sql = migration

            if version in applied:
                print(f"SKIP: {filename}")
                continue

            print(f"APPLY: {filename}")

            connection.execute(sql, prepare=False)

            connection.execute(
                """
                INSERT INTO migration.schema_migrations (
                    version,
                    filename,
                    checksum_sha256
                )
                VALUES (%s, %s, %s)
                """,
                (version, filename, checksum),
            )

            applied_now.append(filename)

    for filename in applied_now:
        print(f"COMMITTED: {filename}")

    print(f"SUCCESS: {len(applied_now)} migrations applied")


if __name__ == "__main__":
    migrate()
