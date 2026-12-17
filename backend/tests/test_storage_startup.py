"""Storage startup contract tests."""

import os
import unittest
from unittest.mock import patch

from app.main import app


DSN = "postgresql://aurora_app:test@127.0.0.1:15432/aurora"

POSTGRES_ENV = {
    "AURORA_STORAGE_BACKEND": "postgresql",
    "AURORA_POSTGRES_DSN": DSN,
}


class StorageStartupTests(unittest.IsolatedAsyncioTestCase):

    async def assert_startup(
        self,
        environment,
        expected_calls,
        expected_error=None,
        validation_error=None,
    ):
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("app.main.initialize_database") as primary,
            patch("app.main.init_db") as evidence,
            patch(
                "app.main.validate_postgresql_startup",
                side_effect=validation_error,
            ) as postgres,
        ):
            entered = False

            if expected_error is None:
                async with app.router.lifespan_context(app):
                    entered = True
            else:
                with self.assertRaises(RuntimeError) as raised:
                    async with app.router.lifespan_context(app):
                        entered = True

                self.assertIn(
                    expected_error,
                    str(raised.exception),
                )

                self.assertNotIn(
                    DSN,
                    str(raised.exception),
                )

            self.assertEqual(
                entered,
                expected_error is None,
            )

            self.assertEqual(
                (
                    primary.call_count,
                    evidence.call_count,
                    postgres.call_count,
                ),
                expected_calls,
            )

    async def test_default_sqlite_startup(self):
        await self.assert_startup(
            {},
            (1, 1, 0),
        )

    async def test_explicit_sqlite_startup(self):
        await self.assert_startup(
            {"AURORA_STORAGE_BACKEND": "sqlite"},
            (1, 1, 0),
        )

    async def test_postgresql_startup(self):
        await self.assert_startup(
            POSTGRES_ENV,
            (0, 0, 1),
        )

    async def test_invalid_backend_aborts_startup(self):
        await self.assert_startup(
            {"AURORA_STORAGE_BACKEND": "mysql"},
            (0, 0, 0),
            "Invalid AURORA_STORAGE_BACKEND",
        )

    async def test_missing_dsn_aborts_startup(self):
        await self.assert_startup(
            {"AURORA_STORAGE_BACKEND": "postgresql"},
            (0, 0, 0),
            "AURORA_POSTGRES_DSN is required",
        )

    async def test_legacy_selectors_abort_startup(self):
        for variable in (
            "AURORA_AUTH_BACKEND",
            "AURORA_AUDIT_BACKEND",
            "AURORA_REVIEW_BACKEND",
        ):
            with self.subTest(variable=variable):
                await self.assert_startup(
                    {variable: "sqlite"},
                    (0, 0, 0),
                    "Legacy storage selectors are unsupported",
                )

    async def test_connection_failure_without_fallback(self):
        await self.assert_startup(
            POSTGRES_ENV,
            (0, 0, 1),
            "PostgreSQL startup validation failed",
            RuntimeError(
                "PostgreSQL startup validation failed"
            ),
        )

    async def test_unmigrated_database_without_fallback(self):
        await self.assert_startup(
            POSTGRES_ENV,
            (0, 0, 1),
            "Missing PostgreSQL table",
            RuntimeError(
                "Missing PostgreSQL table: core.bank_customers"
            ),
        )


if __name__ == "__main__":
    unittest.main()
