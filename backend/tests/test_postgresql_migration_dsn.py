"""Credential resolution tests for the PostgreSQL migration runner."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import migrate_postgresql as runner


DSN = "postgresql://aurora_admin:probe_only@postgres:5432/aurora"
VARIABLE = "AURORA_MIGRATION_DSN"
FILE_VARIABLE = "AURORA_MIGRATION_DSN_FILE"


class MigrationDSNTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.secret = Path(directory.name) / "migration-dsn"
        self.secret.write_text(DSN, encoding="utf-8")
        self.secret.chmod(0o600)

    def assert_connection_dsn(self, environment):
        with patch.dict(os.environ, environment, clear=True):
            with patch.object(
                runner.psycopg, "connect"
            ) as connect:
                connection = connect.return_value.__enter__.return_value
                connection.execute.return_value.fetchall.return_value = []

                runner.migrate()

                connect.assert_called_once_with(DSN)

    def assert_invalid(self, environment, expected):
        with patch.dict(os.environ, environment, clear=True):
            with patch.object(
                runner.psycopg, "connect"
            ) as connect:
                with self.assertRaises(RuntimeError) as raised:
                    runner.migrate()

                connect.assert_not_called()

        message = str(raised.exception)
        self.assertIn(expected, message)
        self.assertNotIn(DSN, message)
        self.assertNotIn(str(self.secret), message)

    def test_environment_dsn(self):
        self.assert_connection_dsn({VARIABLE: DSN})

    def test_file_dsn(self):
        self.assert_connection_dsn(
            {FILE_VARIABLE: str(self.secret)}
        )

    def test_file_dsn_with_newline(self):
        self.secret.write_text(
            DSN + "\n", encoding="utf-8"
        )

        self.assert_connection_dsn(
            {FILE_VARIABLE: str(self.secret)}
        )

    def test_conflicting_variables(self):
        self.assert_invalid(
            {
                VARIABLE: DSN,
                FILE_VARIABLE: str(self.secret),
            },
            "mutually exclusive",
        )

    def test_missing_credentials(self):
        self.assert_invalid({}, "AURORA_MIGRATION_DSN is required")

    def test_missing_secret_file(self):
        self.secret.unlink()

        self.assert_invalid(
            {FILE_VARIABLE: str(self.secret)},
            "Unable to read",
        )

    def test_empty_secret_file(self):
        self.secret.write_text("", encoding="utf-8")

        self.assert_invalid(
            {FILE_VARIABLE: str(self.secret)},
            "contains an empty DSN",
        )

    def test_application_dsn_cannot_replace_migration_dsn(self):
        self.assert_invalid(
            {"AURORA_POSTGRES_DSN": DSN},
            "AURORA_MIGRATION_DSN is required",
        )

    def test_application_file_cannot_replace_migration_file(self):
        self.assert_invalid(
            {"AURORA_POSTGRES_DSN_FILE": str(self.secret)},
            "AURORA_MIGRATION_DSN is required",
        )


if __name__ == "__main__":
    unittest.main()
