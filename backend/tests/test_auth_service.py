"""Authentication service regression tests."""

import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from app.db import database
from app.schemas.auth import BankLoginRequest
from app.services.auth_service import AuthService


class AuthServiceContract:
    def login(self, pin="1234"):
        return self.service.login(
            BankLoginRequest(
                bank_user_id="12345678",
                pin=pin,
            )
        )

    def test_invalid_credentials(self):
        result = self.login("9999")

        self.assertEqual(result.status, "rejected")
        self.assertIsNone(result.challenge_id)

    def test_valid_credentials(self):
        result = self.login()

        self.assertEqual(
            result.status,
            "pending_mobile_approval",
        )
        self.assertIsNotNone(result.challenge_id)

    def test_mobile_approval_and_session(self):
        login = self.login()

        approval = self.service.process_mobile_approval(
            login.challenge_id,
            True,
        )

        self.assertEqual(approval.status, "authenticated")
        self.assertIsNotNone(approval.session_id)

        session = self.service.get_session(
            approval.session_id
        )

        self.assertTrue(session.authenticated)
        self.assertEqual(
            session.customer_id,
            "CUST-DA-2026-001",
        )

    def test_mobile_rejection(self):
        login = self.login()

        result = self.service.process_mobile_approval(
            login.challenge_id,
            False,
        )

        self.assertEqual(result.status, "rejected")
        self.assertIsNone(result.session_id)

        replay = self.service.process_mobile_approval(
            login.challenge_id,
            True,
        )

        self.assertEqual(replay.status, "rejected")
        self.assertIsNone(replay.session_id)

    def test_sequential_replay(self):
        login = self.login()

        first = self.service.process_mobile_approval(
            login.challenge_id,
            True,
        )

        second = self.service.process_mobile_approval(
            login.challenge_id,
            True,
        )

        self.assertEqual(first.status, "authenticated")
        self.assertEqual(second.status, "rejected")
        self.assertIsNone(second.session_id)

    def test_logout_invalidates_session(self):
        login = self.login()

        approval = self.service.process_mobile_approval(
            login.challenge_id,
            True,
        )

        result = self.service.logout(
            approval.session_id
        )

        self.assertEqual(result.status, "logged_out")

        session = self.service.get_session(
            approval.session_id
        )

        self.assertFalse(session.authenticated)

    def test_unknown_session(self):
        result = self.service.get_session(
            "SESSION-NONEXISTENT"
        )

        self.assertFalse(result.authenticated)

    def test_unknown_challenge(self):
        result = self.service.process_mobile_approval(
            "CHALLENGE-NONEXISTENT",
            True,
        )

        self.assertEqual(result.status, "rejected")
        self.assertIsNone(result.session_id)


class TestSQLiteAuthService(
    AuthServiceContract,
    unittest.TestCase,
):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        database_patch = patch.object(
            database,
            "DATABASE_PATH",
            Path(directory.name) / "aurora.db",
        )

        database_patch.start()
        self.addCleanup(database_patch.stop)

        environment_patch = patch.dict(
            os.environ,
            {"AURORA_STORAGE_BACKEND": "sqlite"},
        )

        environment_patch.start()
        self.addCleanup(environment_patch.stop)

        database.initialize_database()

        self.service = AuthService()


@unittest.skipUnless(
    os.environ.get("AURORA_AUTH_TEST_DSN"),
    "Disposable PostgreSQL authentication test instance required",
)
class TestPostgreSQLAuthService(
    AuthServiceContract,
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

        self.service = AuthService()


    def test_concurrent_approval(self):
        import time
        from concurrent.futures import ThreadPoolExecutor

        from app.db.postgresql import get_connection

        login = self.login()
        challenge_id = login.challenge_id

        self.assertIsNotNone(challenge_id)

        with get_connection() as connection:
            before = connection.execute(
                "SELECT COUNT(*) AS total FROM core.bank_sessions"
            ).fetchone()["total"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            with get_connection() as blocker:
                blocker.execute(
                    """
                    SELECT challenge_id
                    FROM core.auth_challenges
                    WHERE challenge_id = %s
                    FOR UPDATE
                    """,
                    (challenge_id,),
                )

                blocker_pid = blocker.info.backend_pid

                futures = [
                    executor.submit(
                        AuthService().process_mobile_approval,
                        challenge_id,
                        True,
                    )
                    for _ in range(2)
                ]

                deadline = time.monotonic() + 15

                with get_connection() as observer:
                    observer.autocommit = True

                    while True:
                        for future in futures:
                            if future.done():
                                result = future.result()
                                self.fail(
                                    f"Approval completed prematurely: "
                                    f"{result.status}"
                                )

                        waiting = observer.execute(
                            """
                            SELECT COUNT(*) AS total
                            FROM pg_stat_activity
                            WHERE application_name = 'aurora-backend'
                              AND pid <> %s
                              AND pid <> pg_backend_pid()
                              AND wait_event_type = 'Lock'
                              AND cardinality(
                                  pg_blocking_pids(pid)
                              ) > 0
                            """,
                            (blocker_pid,),
                        ).fetchone()["total"]

                        if waiting == 2:
                            break

                        if time.monotonic() >= deadline:
                            self.fail(
                                f"Expected two waiting approvals, "
                                f"got {waiting}"
                            )

                        time.sleep(0.1)

            results = [
                future.result(timeout=30)
                for future in futures
            ]

        self.assertEqual(
            sorted(result.status for result in results),
            ["authenticated", "rejected"],
        )

        accepted = next(
            result for result in results
            if result.status == "authenticated"
        )

        rejected = next(
            result for result in results
            if result.status == "rejected"
        )

        self.assertIsNotNone(accepted.session_id)
        self.assertIsNone(rejected.session_id)

        with get_connection() as connection:
            after = connection.execute(
                "SELECT COUNT(*) AS total FROM core.bank_sessions"
            ).fetchone()["total"]

            challenge = connection.execute(
                """
                SELECT status
                FROM core.auth_challenges
                WHERE challenge_id = %s
                """,
                (challenge_id,),
            ).fetchone()

        self.assertEqual(after - before, 1)
        self.assertEqual(challenge["status"], "approved")


if __name__ == "__main__":
    unittest.main()
