"""Integration tests for the PostgreSQL migration runner."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import psycopg

from scripts import migrate_postgresql as runner


@unittest.skipUnless(
    os.environ.get("AURORA_MIGRATION_TEST_DSN"),
    "Disposable PostgreSQL test instance required",
)
class MigrationIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.dsn = os.environ["AURORA_MIGRATION_TEST_DSN"]

        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.root = Path(self.temp_dir.name)

        for path in runner.MIGRATIONS_DIR.glob("*.sql"):
            shutil.copy2(path, self.root / path.name)

        patcher = patch.object(
            runner, "MIGRATIONS_DIR", self.root
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        env_patcher = patch.dict(
            os.environ,
            {"AURORA_MIGRATION_DSN": self.dsn},
        )
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

        runner.migrate()

    def history(self):
        with psycopg.connect(self.dsn) as connection:
            return connection.execute(
                """
                SELECT version, filename, checksum_sha256
                FROM migration.schema_migrations
                ORDER BY version
                """
            ).fetchall()

    def test_repeated_execution(self):
        before = self.history()

        runner.migrate()

        self.assertEqual(self.history(), before)
        expected_files = sorted(
            path.name
            for path in self.root.glob("*.sql")
        )

        self.assertGreater(len(before), 0)

        self.assertEqual(
            [row[1] for row in before],
            expected_files,
        )

    def test_modified_migration_rejected(self):
        before = self.history()

        path = self.root / "001_initial_schema.sql"

        with path.open("a", encoding="utf-8") as file:
            file.write("\n-- Modified migration\n")

        with self.assertRaisesRegex(
            RuntimeError, "Migration integrity mismatch"
        ):
            runner.migrate()

        self.assertEqual(self.history(), before)

    def test_missing_applied_migration_rejected(self):
        before = self.history()

        latest_filename = before[-1][1]

        (self.root / latest_filename).unlink()

        expected_error = (
            f"Applied migration missing: {before[-1][0]}"
            if len(before) > 1
            else "No migrations found"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            f"^{expected_error}$",
        ):
            runner.migrate()

        self.assertEqual(self.history(), before)

    def test_failed_migration_rolls_back(self):
        before = self.history()

        next_version = before[-1][0] + 1

        path = self.root / (
            f"{next_version:03d}_rollback_probe.sql"
        )

        path.write_text(
            """
            CREATE TABLE core.rollback_probe (
                id INTEGER PRIMARY KEY
            );

            SELECT 1 / 0;
            """,
            encoding="utf-8",
        )

        with self.assertRaises(
            psycopg.errors.DivisionByZero
        ):
            runner.migrate()

        self.assertEqual(self.history(), before)

        with psycopg.connect(self.dsn) as connection:
            result = connection.execute(
                "SELECT to_regclass('core.rollback_probe')"
            ).fetchone()[0]

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
