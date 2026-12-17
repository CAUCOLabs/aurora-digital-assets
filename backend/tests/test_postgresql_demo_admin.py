import os
import unittest
import time

from concurrent.futures import ThreadPoolExecutor

from unittest.mock import patch

from psycopg.errors import UniqueViolation

from app.db.postgresql import get_connection
from app.db.postgresql_coordination import lock_operational_data
from app.services.audit_service import AuditService
from app.services.review_case_service import ReviewCaseService
from app.storage import postgresql_demo_store
from app.services.demo_admin_service import DemoAdminService
from app.services.risk_operations_service import RiskOperationsService
from tests.helpers import request_json


DSN = os.environ.get("AURORA_ADMIN_TEST_DSN")
ALLOW_RESET = os.environ.get("AURORA_ADMIN_TEST_ALLOW_RESET") == "1"


@unittest.skipUnless(
    DSN and ALLOW_RESET,
    "Disposable PostgreSQL admin test database not authorized",
)
class PostgreSQLDemoAdminTests(unittest.TestCase):

    TABLES = (
        "core.audit_events",
        "evidence.audit_events",
        "core.review_cases",
        "evidence.review_cases",
    )

    PROTECTED_TABLES = (
        "core.bank_customers",
        "core.auth_challenges",
        "core.bank_sessions",
    )

    def setUp(self):
        environment = patch.dict(
            os.environ,
            {
                "AURORA_POSTGRES_DSN": DSN,
                "AURORA_AUDIT_BACKEND": "postgresql",
                "AURORA_REVIEW_BACKEND": "postgresql",
            },
        )

        environment.start()
        self.addCleanup(environment.stop)

        with get_connection() as connection:
            identity = connection.execute(
                "SELECT current_user AS role, "
                "current_database() AS database"
            ).fetchone()

            self.assertEqual(identity["role"], "aurora_app")
            self.assertEqual(identity["database"], "aurora")

        self.service = DemoAdminService()

        self.service.reset_demo_data()
        self.addCleanup(self.service.reset_demo_data)

    def api(self, method, endpoint):
        status, response = request_json(
            method,
            f"/api/admin/demo/{endpoint}",
        )

        self.assertEqual(status, 200, response)

        return response

    def physical_counts(self):
        with get_connection() as connection:
            return tuple(
                connection.execute(
                    f"SELECT COUNT(*) AS total FROM {table}"
                ).fetchone()["total"]
                for table in self.TABLES
            )

    def snapshot(self, tables=None):
        with get_connection() as connection:
            return {
                table: connection.execute(
                    f"SELECT * FROM {table} ORDER BY 1"
                ).fetchall()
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
            "database": "PostgreSQL local prototype database",
        }

        for key, value in expected.items():
            self.assertEqual(response[key], value, key)

    def test_initial_status_and_seed(self):
        self.assert_status(0, 0, 0, 0)

        response = self.api("POST", "seed")

        self.assertEqual(response["status"], "seeded")
        self.assertEqual(response["created_audit_events"], 4)
        self.assertEqual(response["created_review_cases"], 3)

        self.assertEqual(
            self.physical_counts(),
            (4, 4, 3, 3),
        )

        self.assert_status(4, 3, 2, 1)

    def test_logical_counts_and_evidence_precedence(self):
        self.service.seed_demo_data()

        with get_connection() as connection:
            connection.execute(
                """
                UPDATE evidence.review_cases
                SET status = 'Rejected'
                WHERE review_case_id = %s
                """,
                ("CASE-DA-2026-001",),
            )

            connection.execute(
                "DELETE FROM evidence.audit_events "
                "WHERE event_id = %s",
                ("AUDIT-DA-2026-001",),
            )

            connection.execute(
                "DELETE FROM core.audit_events "
                "WHERE event_id = %s",
                ("AUDIT-DA-2026-002",),
            )

        self.assertEqual(
            self.physical_counts(),
            (3, 3, 3, 3),
        )

        self.assert_status(4, 3, 1, 1, 1)

    def test_reset_removes_operational_records(self):
        self.service.seed_demo_data()

        workflow = RiskOperationsService().create_review_case(
            action_id="RO-ACTION-002",
            reviewer_id="reviewer-admin-test",
            priority="high",
        )

        self.assertIsNotNone(workflow)

        self.assertEqual(
            self.physical_counts(),
            (5, 5, 4, 4),
        )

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

        response = self.api("POST", "reset")

        self.assertEqual(response["deleted_audit_events"], 0)
        self.assertEqual(response["deleted_review_cases"], 0)

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

    def test_repeated_seed(self):
        protected = self.snapshot(self.PROTECTED_TABLES)

        for _ in range(2):
            response = self.api("POST", "seed")

            self.assertEqual(response["created_audit_events"], 4)
            self.assertEqual(response["created_review_cases"], 3)

            self.assertEqual(
                self.physical_counts(),
                (4, 4, 3, 3),
            )

            self.assert_status(4, 3, 2, 1)

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

    def test_failed_seed_rolls_back_both_schemas(self):
        self.service.seed_demo_data()

        before = self.snapshot()
        protected = self.snapshot(self.PROTECTED_TABLES)

        original_builder = self.service._build_seed_audit_events

        def duplicate_events(timestamp):
            events = original_builder(timestamp)
            return events + [events[0]]

        with patch.object(
            self.service,
            "_build_seed_audit_events",
            side_effect=duplicate_events,
        ):
            with self.assertRaises(UniqueViolation):
                self.service.seed_demo_data()

        self.assertEqual(self.snapshot(), before)

        self.assertEqual(
            self.snapshot(self.PROTECTED_TABLES),
            protected,
        )

        self.assert_status(4, 3, 2, 1)


    def wait_for_blocked_workers(
        self,
        blocker_pid,
        futures,
        expected,
    ):
        deadline = time.monotonic() + 10

        with get_connection() as observer:
            observer.autocommit = True

            while time.monotonic() < deadline:
                for future in futures:
                    if future.done():
                        result = future.result()
                        self.fail(
                            f"Worker completed before lock release: "
                            f"{result}"
                        )

                rows = observer.execute(
                    """
                    SELECT pid
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND application_name = 'aurora-backend'
                      AND %s = ANY(pg_blocking_pids(pid))
                    """,
                    (blocker_pid,),
                ).fetchall()

                if len(rows) == expected:
                    return

                time.sleep(0.05)

        self.fail(
            f"Expected {expected} blocked workers"
        )

    def bounded_connection(self):
        connection = get_connection()

        try:
            connection.execute(
                "SET LOCAL lock_timeout = '20s'"
            )
            connection.execute(
                "SET LOCAL statement_timeout = '30s'"
            )
        except BaseException:
            connection.close()
            raise

        return connection

    def test_reset_waits_for_operational_transaction(self):
        self.service.seed_demo_data()

        with patch(
            "app.services.demo_admin_service.get_postgresql_connection",
            side_effect=self.bounded_connection,
        ):
            with ThreadPoolExecutor(max_workers=1) as executor:
                with get_connection() as writer:
                    lock_operational_data(writer)

                    event = AuditService().record_event(
                        module="admin_coordination_test",
                        action_type="operational_write",
                        status="Completed",
                        connection=writer,
                    )

                    self.assertFalse(event.persisted)

                    future = executor.submit(
                        self.service.reset_demo_data
                    )

                    self.wait_for_blocked_workers(
                        writer.info.backend_pid,
                        [future],
                        expected=1,
                    )

                    self.assertEqual(
                        self.physical_counts(),
                        (4, 4, 3, 3),
                    )

                    writer.commit()

                response = future.result(timeout=30)

        self.assertEqual(
            response.deleted_audit_events,
            5,
        )

        self.assertEqual(
            response.deleted_review_cases,
            3,
        )

        self.assertEqual(
            self.physical_counts(),
            (0, 0, 0, 0),
        )

    def test_administration_blocks_operational_workflows(self):
        self.service.seed_demo_data()

        def create_event():
            return AuditService().record_event(
                module="admin_coordination_test",
                action_type="administrative_lock_test",
                status="Completed",
            )

        def create_case():
            return ReviewCaseService().create_risk_operations_case(
                title="Administrative coordination test",
                summary="Exclusive lock validation",
                required_action="Review",
                missing_evidence=[],
                source_action_id="RO-COORDINATION-TEST",
                source_id="COORDINATION-TEST",
                reviewer_id="reviewer-coordination-test",
                priority="high",
                risk_type="operational",
            )

        def create_workflow():
            return RiskOperationsService().create_review_case(
                action_id="RO-ACTION-002",
                reviewer_id="reviewer-coordination-test",
                priority="high",
            )

        with patch(
            "app.services.audit_service.get_postgresql_connection",
            side_effect=self.bounded_connection,
        ), patch(
            "app.services.review_case_service.get_postgresql_connection",
            side_effect=self.bounded_connection,
        ), patch(
            "app.services.risk_operations_service.get_postgresql_connection",
            side_effect=self.bounded_connection,
        ):
            with ThreadPoolExecutor(max_workers=3) as executor:
                with get_connection() as admin:
                    deleted = postgresql_demo_store.reset_data(
                        admin
                    )

                    self.assertEqual(deleted, (4, 3))

                    futures = [
                        executor.submit(create_event),
                        executor.submit(create_case),
                        executor.submit(create_workflow),
                    ]

                    self.wait_for_blocked_workers(
                        admin.info.backend_pid,
                        futures,
                        expected=3,
                    )

                    self.assertEqual(
                        self.physical_counts(),
                        (4, 4, 3, 3),
                    )

                    admin.commit()

                event, case, workflow = [
                    future.result(timeout=30)
                    for future in futures
                ]

        self.assertTrue(event.persisted)
        self.assertTrue(case.persisted)
        self.assertIsNotNone(workflow)

        self.assertEqual(
            self.physical_counts(),
            (2, 2, 2, 2),
        )

        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                for event_id in (
                    event.event_id,
                    workflow.audit_event_id,
                ):
                    row = connection.execute(
                        f"SELECT event_id FROM {table} "
                        "WHERE event_id = %s",
                        (event_id,),
                    ).fetchone()

                    self.assertIsNotNone(row, table)

            for table, column in (
                ("core.review_cases", "case_id"),
                ("evidence.review_cases", "review_case_id"),
            ):
                for case_id in (
                    case.case_id,
                    workflow.review_case_id,
                ):
                    row = connection.execute(
                        f"SELECT {column} FROM {table} "
                        f"WHERE {column} = %s",
                        (case_id,),
                    ).fetchone()

                    self.assertIsNotNone(row, table)

        status = self.service.get_status()

        self.assertEqual(status.audit_events_count, 2)
        self.assertEqual(status.review_cases_count, 2)


if __name__ == "__main__":
    unittest.main()
