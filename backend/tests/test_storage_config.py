"""Contract tests for centralized persistence configuration."""

import os
import unittest
from unittest.mock import patch

from app.core.storage_config import (
    LEGACY_BACKEND_VARIABLES,
    get_postgresql_dsn,
    get_storage_backend,
)


DSN = "postgresql://aurora_app:test@127.0.0.1:15432/aurora"


class StorageConfigTests(unittest.TestCase):

    def assert_backend(self, environment, expected):
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(get_storage_backend(), expected)

    def assert_invalid(self, environment, expected_message):
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaises(RuntimeError) as raised:
                get_storage_backend()

            message = str(raised.exception)

            self.assertIn(expected_message, message)
            self.assertNotIn(DSN, message)

    def test_default_sqlite(self):
        self.assert_backend({}, "sqlite")

    def test_explicit_sqlite(self):
        self.assert_backend(
            {"AURORA_STORAGE_BACKEND": "sqlite"},
            "sqlite",
        )

    def test_normalized_sqlite(self):
        self.assert_backend(
            {"AURORA_STORAGE_BACKEND": " SQLite "},
            "sqlite",
        )

    def test_explicit_postgresql(self):
        self.assert_backend(
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_POSTGRES_DSN": DSN,
            },
            "postgresql",
        )

    def test_normalized_postgresql(self):
        self.assert_backend(
            {
                "AURORA_STORAGE_BACKEND": " POSTGRESQL ",
                "AURORA_POSTGRES_DSN": DSN,
            },
            "postgresql",
        )

    def test_sqlite_with_unused_postgresql_dsn(self):
        self.assert_backend(
            {"AURORA_POSTGRES_DSN": DSN},
            "sqlite",
        )

    def test_empty_selector(self):
        self.assert_invalid(
            {"AURORA_STORAGE_BACKEND": ""},
            "Invalid AURORA_STORAGE_BACKEND",
        )

    def test_whitespace_selector(self):
        self.assert_invalid(
            {"AURORA_STORAGE_BACKEND": "   "},
            "Invalid AURORA_STORAGE_BACKEND",
        )

    def test_unsupported_selector(self):
        self.assert_invalid(
            {"AURORA_STORAGE_BACKEND": "mysql"},
            "Invalid AURORA_STORAGE_BACKEND",
        )

    def test_missing_postgresql_dsn(self):
        self.assert_invalid(
            {"AURORA_STORAGE_BACKEND": "postgresql"},
            "AURORA_POSTGRES_DSN is required",
        )

    def test_empty_postgresql_dsn(self):
        self.assert_invalid(
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_POSTGRES_DSN": "",
            },
            "AURORA_POSTGRES_DSN is required",
        )

    def test_whitespace_postgresql_dsn(self):
        self.assert_invalid(
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_POSTGRES_DSN": "   ",
            },
            "AURORA_POSTGRES_DSN is required",
        )

    def test_migration_dsn_cannot_replace_application_dsn(self):
        self.assert_invalid(
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_MIGRATION_DSN": DSN,
            },
            "AURORA_POSTGRES_DSN is required",
        )

    def test_legacy_selectors_rejected(self):
        for variable in LEGACY_BACKEND_VARIABLES:
            with self.subTest(variable=variable):
                self.assert_invalid(
                    {variable: "sqlite"},
                    variable,
                )

    def test_matching_legacy_selectors_rejected(self):
        for variable in LEGACY_BACKEND_VARIABLES:
            with self.subTest(variable=variable):
                self.assert_invalid(
                    {
                        "AURORA_STORAGE_BACKEND": "sqlite",
                        variable: "sqlite",
                    },
                    variable,
                )

    def test_conflicting_legacy_selectors_rejected(self):
        for variable in LEGACY_BACKEND_VARIABLES:
            with self.subTest(variable=variable):
                self.assert_invalid(
                    {
                        "AURORA_STORAGE_BACKEND": "postgresql",
                        "AURORA_POSTGRES_DSN": DSN,
                        variable: "sqlite",
                    },
                    variable,
                )

    def test_dsn_returned_without_modification(self):
        with patch.dict(
            os.environ,
            {"AURORA_POSTGRES_DSN": DSN},
            clear=True,
        ):
            self.assertEqual(get_postgresql_dsn(), DSN)

    def test_dsn_resolved_dynamically(self):
        with patch.dict(
            os.environ,
            {"AURORA_POSTGRES_DSN": DSN},
            clear=True,
        ):
            self.assertEqual(get_postgresql_dsn(), DSN)

            updated = DSN.replace("15432", "25432")
            os.environ["AURORA_POSTGRES_DSN"] = updated

            self.assertEqual(get_postgresql_dsn(), updated)

    def test_direct_dsn_resolution_rejects_missing_values(self):
        for environment in (
            {},
            {"AURORA_POSTGRES_DSN": ""},
            {"AURORA_POSTGRES_DSN": "   "},
        ):
            with self.subTest(environment=environment):
                with patch.dict(
                    os.environ,
                    environment,
                    clear=True,
                ):
                    with self.assertRaisesRegex(
                        RuntimeError,
                        "AURORA_POSTGRES_DSN is required",
                    ):
                        get_postgresql_dsn()


if __name__ == "__main__":
    unittest.main()
