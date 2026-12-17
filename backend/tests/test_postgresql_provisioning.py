"""Preconnection validation tests for PostgreSQL provisioning."""

import os
import unittest
from unittest.mock import patch

from psycopg.conninfo import make_conninfo

from scripts import provision_postgresql as runner


ADMIN_DSN = (
    "postgresql://aurora_admin:admin_probe@postgres:5432/aurora"
)

APP_DSN = (
    "postgresql://aurora_app:application_probe@postgres:5432/aurora"
)


class ProvisioningValidationTests(unittest.TestCase):

    def environment(self, **overrides):
        return {
            "AURORA_MIGRATION_DSN": ADMIN_DSN,
            "AURORA_POSTGRES_DSN": APP_DSN,
            **overrides,
        }

    def assert_rejected(self, environment, expected):
        with patch.dict(os.environ, environment, clear=True):
            with patch.object(
                runner.psycopg, "connect"
            ) as connect:
                with self.assertRaises(RuntimeError) as raised:
                    runner.provision()

                connect.assert_not_called()

        message = str(raised.exception)

        self.assertIn(expected, message)
        self.assertNotIn("admin_probe", message)
        self.assertNotIn("application_probe", message)

    def test_missing_administrative_credentials(self):
        self.assert_rejected(
            {"AURORA_POSTGRES_DSN": APP_DSN},
            "AURORA_MIGRATION_DSN is required",
        )

    def test_missing_application_credentials(self):
        self.assert_rejected(
            {"AURORA_MIGRATION_DSN": ADMIN_DSN},
            "AURORA_POSTGRES_DSN is required",
        )

    def test_invalid_administrative_identity(self):
        self.assert_rejected(
            self.environment(
                AURORA_MIGRATION_DSN=make_conninfo(
                    ADMIN_DSN, user="postgres"
                )
            ),
            "Invalid administrative identity",
        )

    def test_invalid_application_identity(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, user="aurora_admin"
                )
            ),
            "Invalid application identity",
        )

    def test_different_hosts(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, host="other-postgres"
                )
            ),
            "PostgreSQL connection targets differ",
        )

    def test_different_ports(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, port="15432"
                )
            ),
            "PostgreSQL connection targets differ",
        )

    def test_different_databases(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, dbname="other"
                )
            ),
            "PostgreSQL connection targets differ",
        )

    def test_invalid_database(self):
        self.assert_rejected(
            self.environment(
                AURORA_MIGRATION_DSN=make_conninfo(
                    ADMIN_DSN, dbname="other"
                ),
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, dbname="other"
                ),
            ),
            "Invalid PostgreSQL database",
        )

    def test_shared_password_rejected(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, password="admin_probe"
                )
            ),
            "Invalid application credentials",
        )

    def test_empty_application_password(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN=make_conninfo(
                    APP_DSN, password=""
                )
            ),
            "Invalid application credentials",
        )

    def test_conflicting_administrative_sources(self):
        self.assert_rejected(
            self.environment(
                AURORA_MIGRATION_DSN_FILE="/nonexistent"
            ),
            "mutually exclusive",
        )

    def test_conflicting_application_sources(self):
        self.assert_rejected(
            self.environment(
                AURORA_POSTGRES_DSN_FILE="/nonexistent"
            ),
            "mutually exclusive",
        )


if __name__ == "__main__":
    unittest.main()
