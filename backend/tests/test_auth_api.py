"""Authentication API integration tests."""

import os
import unittest

from urllib.parse import urlencode
from unittest.mock import patch

from tests.helpers import request_json


class AuthAPIContract:
    def test_authentication_lifecycle(self):
        status, response = request_json(
            "POST",
            "/api/auth/login",
            {
                "bank_user_id": "12345678",
                "pin": "9999",
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "rejected")
        self.assertIsNone(response["challenge_id"])

        status, response = request_json(
            "POST",
            "/api/auth/login",
            {
                "bank_user_id": "12345678",
                "pin": "1234",
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            response["status"],
            "pending_mobile_approval",
        )

        challenge_id = response["challenge_id"]
        self.assertIsNotNone(challenge_id)

        status, response = request_json(
            "POST",
            "/api/auth/mobile-approval",
            {
                "challenge_id": challenge_id,
                "approved": True,
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "authenticated")

        session_id = response["session_id"]
        self.assertIsNotNone(session_id)

        session_path = (
            "/api/auth/session?"
            + urlencode({"session_id": session_id})
        )

        status, response = request_json(
            "GET",
            session_path,
        )

        self.assertEqual(status, 200)
        self.assertTrue(response["authenticated"])
        self.assertEqual(
            response["customer_id"],
            "CUST-DA-2026-001",
        )

        status, response = request_json(
            "POST",
            "/api/auth/mobile-approval",
            {
                "challenge_id": challenge_id,
                "approved": True,
            },
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "rejected")
        self.assertIsNone(response["session_id"])

        status, response = request_json(
            "POST",
            "/api/auth/logout",
            {"session_id": session_id},
        )

        self.assertEqual(status, 200)
        self.assertEqual(response["status"], "logged_out")

        status, response = request_json(
            "GET",
            session_path,
        )

        self.assertEqual(status, 200)
        self.assertFalse(response["authenticated"])

    def test_missing_session_parameter(self):
        status, _ = request_json(
            "GET",
            "/api/auth/session",
        )

        self.assertEqual(status, 422)


class TestSQLiteAuthAPI(
    AuthAPIContract,
    unittest.TestCase,
):
    def setUp(self):
        environment_patch = patch.dict(
            os.environ,
            {"AURORA_STORAGE_BACKEND": "sqlite"},
        )

        environment_patch.start()
        self.addCleanup(environment_patch.stop)


@unittest.skipUnless(
    os.environ.get("AURORA_AUTH_TEST_DSN"),
    "Disposable PostgreSQL authentication test instance required",
)
class TestPostgreSQLAuthAPI(
    AuthAPIContract,
    unittest.TestCase,
):
    def setUp(self):
        environment_patch = patch.dict(
            os.environ,
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_POSTGRES_DSN": os.environ[
                    "AURORA_AUTH_TEST_DSN"
                ],
            },
        )

        environment_patch.start()
        self.addCleanup(environment_patch.stop)

        from app.db.postgresql import get_connection

        with get_connection() as connection:
            identity = connection.execute(
                """
                SELECT
                    current_user AS role,
                    current_database() AS database
                """
            ).fetchone()

            self.assertEqual(identity["role"], "aurora_app")
            self.assertEqual(identity["database"], "aurora")


if __name__ == "__main__":
    unittest.main()
