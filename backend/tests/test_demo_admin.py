import os
import sqlite3
import unittest

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.db import database
from app.services.demo_admin_service import DemoAdminService
from app.storage import sqlite_demo_store, sqlite_store
from tests.helpers import request_json


class SQLiteDemoAdminTests(unittest.TestCase):

    TABLES = (
        "main.audit_events",
        "evidence.audit_events",
        "main.review_cases",
        "evidence.review_cases",
    )

    PROTECTED_TABLES = (
        "main.bank_customers",
        "main.auth_challenges",
        "main.bank_sessions",
    )

    def setUp(self):
        environment = patch.dict(
            os.environ,
            {
                "AURORA_AUDIT_BACKEND": "sqlite",
                "AURORA_REVIEW_BACKEND": "sqlite",
            },
        )

        environment.start()
        self.addCleanup(environment.stop)

        temporary = TemporaryDirectory(
            prefix="aurora-admin-tests-"
        )

        self.addCleanup(temporary.cleanup)

        root = Path(temporary.name)

        primary = patch.object(
            database,
            "DATABASE_PATH",
            root / "aurora.db",
        )

        evidence = patch.object(
            sqlite_store,
            "DATABASE_PATH",
            root / "data" / "aurora_demo.db",
        )

        primary.start()
        self.addCleanup(primary.stop)

        evidence.start()
        self.addCleanup(evidence.stop)

        database.initialize_database()
        sqlite_store.init_db()

        self.service = DemoAdminService()

    def api(self, method, endpoint):
        status, response = request_json(
            method,
            f"/api/admin/demo/{endpoint}",
        )

        self.assertEqual(status, 200, response)

        return response

    def physical_counts(self):
        with sqlite_demo_store.administrative_connection() as connection:
            return tuple(
                connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
                for table in self.TABLES
            )

    def snapshot(self, tables=None):
        with sqlite_demo_store.administrative_connection() as connection:
            return {
                table: [
                    tuple(row)
                    for row in connection.execute(
                        f"SELECT * FROM {table} ORDER BY 1"
                    ).fetchall()
                ]
                for table in (tables or self.TABLES)
            }

    def assert_status(
        self,
        events,
        cases,
        pending,
        approved,
        rejected=0,
    ):
        response = self.api("GET", "status")

        expected = {
            "audit_events_count": events,
            "review_cases_count": cases,
            "pending_cases_count": pending,
            "approved_cases_count": approved,
            "rejected_cases_count": rejected,
            "database": "SQLite local prototype database",
        }

        for key, value in expected.items():
            self.assertEqual(response[key], value, key)

    def populate_both_databases(self):
        self.service.seed_demo_data()

        timestamp = datetime.now(timezone.utc).isoformat()

        cases = self.service._build_seed_cases(timestamp)
        events = self.service._build_seed_audit_events(timestamp)

        for case in cases:
            sqlite_store.save_review_case(case)

        for event in events:
            sqlite_store.save_audit_event(event)

        residual_case = cases[0].model_copy(
            update={"case_id": "CASE-RESIDUAL-TEST"}
        )

        residual_event = events[0].model_copy(
            update={
                "event_id": "AUD-RESIDUAL-TEST",
                "case_id": residual_case.case_id,
                "review_case_id": residual_case.case_id,
            }
        )

        sqlite_store.save_review_case(residual_case)
        sqlite_store.save_audit_event(residual_event)

        self.assertEqual(
            self.physical_counts(),
            (4, 5, 3, 4),
        )

        return cases, events

    def test_initial_status_and_seed(self):
        self.assert_status(0, 0, 0, 0)

        response = self.api("POST", "seed")

        self.assertEqual(response["status"], "seeded")
        self.assertEqual(response["created_audit_events"], 4)
        self.assertEqual(response["created_review_cases"], 3)

        self.assertEqual(
            self.physical_counts(),
            (4, 0, 3, 0),
        )

        self.assert_status(4, 3, 2, 1)

    def test_logical_counts_and_evidence_precedence(self):
        self.populate_both_databases()

        self.assert_status(5, 4, 3, 1)

        with sqlite_demo_store.administrative_connection(
            write=True,
        ) as connection:
            connection.execute(
                """
                UPDATE evidence.review_cases
                SET status = 'Rejected'
                WHERE review_case_id = ?
                """,
                ("CASE-DA-2026-001",),
            )

        self.assert_status(5, 4, 2, 1, 1)

    def test_reset_removes_both_representations(self):
        self.populate_both_databases()

        protected = self.snapshot(self.PROTECTED_TABLES)

        response = self.api("POST", "reset")

        self.assertEqual(response["status"], "cleared")
        self.assertEqual(response["deleted_audit_events"], 5)
        self.assertEqual(response["deleted_review_cases"], 4)

        self.assertEqual(
            self.physical_counts(),
            (0, 0, 0, 0),
        )

        self.assert_status(0, 0, 0, 0)

        status, response = request_json(
            "GET",
            "/api/review-cases",
        )

        self.assertEqual(status, 200)
        self.assertNotIn("CASE-RESIDUAL-TEST", str(response))

        status, response = request_json(
            "GET",
            "/api/audit-events/persisted",
        )

        self.assertEqual(status, 200)
        self.assertNotIn("AUD-RESIDUAL-TEST", str(response))

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

    def test_repeated_reset(self):
        self.populate_both_databases()

        self.api("POST", "reset")

        response = self.api("POST", "reset")

        self.assertEqual(response["deleted_audit_events"], 0)
        self.assertEqual(response["deleted_review_cases"], 0)

        self.assert_status(0, 0, 0, 0)

    def test_seed_removes_previous_evidence(self):
        self.populate_both_databases()

        protected = self.snapshot(self.PROTECTED_TABLES)

        for _ in range(2):
            response = self.api("POST", "seed")

            self.assertEqual(
                response["created_audit_events"], 4
            )

            self.assertEqual(
                response["created_review_cases"], 3
            )

            self.assertEqual(
                self.physical_counts(),
                (4, 0, 3, 0),
            )

            self.assert_status(4, 3, 2, 1)

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

    def test_failed_seed_rolls_back_both_databases(self):
        _, events = self.populate_both_databases()

        before = self.snapshot()
        protected = self.snapshot(self.PROTECTED_TABLES)

        with patch.object(
            self.service,
            "_build_seed_audit_events",
            return_value=events + [events[0]],
        ):
            with self.assertRaises(sqlite3.IntegrityError):
                self.service.seed_demo_data()

        self.assertEqual(self.snapshot(), before)

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

        self.assert_status(5, 4, 3, 1)


if __name__ == "__main__":
    unittest.main()
