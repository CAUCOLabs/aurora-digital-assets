"""Contract tests for file-based PostgreSQL credentials."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.storage_config import (
    get_postgresql_dsn,
    get_storage_backend,
)


DSN = "postgresql://aurora_app:probe_only@postgres:5432/aurora"
VARIABLE = "AURORA_POSTGRES_DSN"
FILE_VARIABLE = "AURORA_POSTGRES_DSN_FILE"


class StorageDSNFileTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.secret = Path(directory.name) / "application-dsn"
        self.secret.write_text(DSN, encoding="utf-8")
        self.secret.chmod(0o600)

    def environment(self, **overrides):
        return {
            FILE_VARIABLE: str(self.secret),
            **overrides,
        }

    def assert_invalid(self, environment, expected):
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(RuntimeError) as raised:
                get_postgresql_dsn()

        message = str(raised.exception)
        self.assertIn(expected, message)
        self.assertNotIn(DSN, message)
        self.assertNotIn(str(self.secret), message)

    def test_file_dsn(self):
        with patch.dict(
            os.environ, self.environment(), clear=True
        ):
            self.assertEqual(get_postgresql_dsn(), DSN)

    def test_postgresql_backend_with_file(self):
        with patch.dict(
            os.environ,
            self.environment(
                AURORA_STORAGE_BACKEND="postgresql"
            ),
            clear=True,
        ):
            self.assertEqual(
                get_storage_backend(), "postgresql"
            )

    def test_trailing_newlines_removed(self):
        self.secret.write_bytes(
            (DSN + "\r\n\n").encode("utf-8")
        )

        with patch.dict(
            os.environ, self.environment(), clear=True
        ):
            self.assertEqual(get_postgresql_dsn(), DSN)

    def test_conflicting_variables(self):
        for value in (DSN, "", " "):
            with self.subTest(value=value):
                self.assert_invalid(
                    self.environment(**{VARIABLE: value}),
                    "mutually exclusive",
                )

    def test_empty_file_path(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                self.assert_invalid(
                    {FILE_VARIABLE: value},
                    "must specify a file",
                )

    def test_missing_file(self):
        self.secret.unlink()

        self.assert_invalid(
            self.environment(),
            "Unable to read",
        )

    def test_empty_file(self):
        self.secret.write_text("", encoding="utf-8")

        self.assert_invalid(
            self.environment(),
            "contains an empty DSN",
        )

    def test_whitespace_file(self):
        self.secret.write_text(" \t\n", encoding="utf-8")

        self.assert_invalid(
            self.environment(),
            "contains an empty DSN",
        )

    def test_unreadable_file(self):
        with patch.object(
            Path,
            "read_text",
            side_effect=PermissionError(str(self.secret)),
        ):
            self.assert_invalid(
                self.environment(),
                "Unable to read",
            )

    def test_invalid_utf8(self):
        self.secret.write_bytes(b"\xff\xfe")

        self.assert_invalid(
            self.environment(),
            "Unable to read",
        )

    def test_directory_instead_of_file(self):
        self.assert_invalid(
            {FILE_VARIABLE: str(self.secret.parent)},
            "Unable to read",
        )

    def test_file_resolved_dynamically(self):
        with patch.dict(
            os.environ, self.environment(), clear=True
        ):
            self.assertEqual(get_postgresql_dsn(), DSN)

            updated = DSN.replace("5432", "15432")
            self.secret.write_text(updated, encoding="utf-8")

            self.assertEqual(
                get_postgresql_dsn(), updated
            )

    def test_sqlite_does_not_read_unused_secret(self):
        self.secret.unlink()

        with patch.dict(
            os.environ, self.environment(), clear=True
        ):
            self.assertEqual(get_storage_backend(), "sqlite")

    def test_migration_file_cannot_replace_application_file(self):
        self.assert_invalid(
            {"AURORA_MIGRATION_DSN_FILE": str(self.secret)},
            "AURORA_POSTGRES_DSN is required",
        )


if __name__ == "__main__":
    unittest.main()
