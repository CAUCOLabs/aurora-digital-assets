import os
import unittest

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from psycopg.errors import DivisionByZero

from app.db.postgresql import get_connection
from app.services.risk_operations_service import (
    RiskOperationsService,
    review_case_service,
)
from app.storage import postgresql_review_store as store
from tests.helpers import request_json


DSN = os.environ.get("AURORA_REVIEW_TEST_DSN")

ENDPOINT = "/api/risk-operations/create-review-case"


@unittest.skipUnless(
    DSN,
    "AURORA_REVIEW_TEST_DSN not configured",
)
class PostgreSQLRiskOperationsTests(unittest.TestCase):

    def setUp(self):
        environment = patch.dict(
            os.environ,
            {
                "AURORA_POSTGRES_DSN": DSN,
                "AURORA_REVIEW_BACKEND": "postgresql",
                "AURORA_AUDIT_BACKEND": "postgresql",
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

        self.service = RiskOperationsService()

        self.payload = {
            "action_id": "RO-ACTION-002",
            "reviewer_id": f"reviewer-test-{uuid4().hex}",
            "priority": "high",
        }

        self.addCleanup(self.cleanup_cases)

    def cleanup_cases(self):
        with get_connection() as connection:
            rows = connection.execute(
                "SELECT review_case_id, audit_event_id "
                "FROM evidence.review_cases "
                "WHERE reviewer_id = %s "
                "AND source_module = %s",
                (
                    self.payload["reviewer_id"],
                    "risk_operations",
                ),
            ).fetchall()

            for row in rows:
                case_id = row["review_case_id"]
                event_id = row["audit_event_id"]

                connection.execute(
                    "DELETE FROM evidence.audit_events "
                    "WHERE event_id = %s "
                    "AND review_case_id = %s",
                    (event_id, case_id),
                )

                connection.execute(
                    "DELETE FROM core.audit_events "
                    "WHERE event_id = %s "
                    "AND review_case_id = %s",
                    (event_id, case_id),
                )

                connection.execute(
                    "DELETE FROM evidence.review_cases "
                    "WHERE review_case_id = %s",
                    (case_id,),
                )

                connection.execute(
                    "DELETE FROM core.review_cases "
                    "WHERE case_id = %s",
                    (case_id,),
                )

    def snapshot(self):
        with get_connection() as connection:
            tables = (
                "core.review_cases",
                "evidence.review_cases",
                "core.audit_events",
                "evidence.audit_events",
            )

            return {
                table: connection.execute(
                    f"SELECT * FROM {table} ORDER BY 1"
                ).fetchall()
                for table in tables
            }

    def verify_response(self, response):
        self.assertIsNotNone(response)
        self.assertEqual(response.status, "created")
        self.assertTrue(response.audit_event_created)

        case_id = response.review_case_id
        event_id = response.audit_event_id

        self.assertEqual(
            event_id,
            f"AUD-RISK-RO-ACTION-002-{case_id}",
        )

        self.assertEqual(
            response.correlation_id,
            "CORR-RISK-RO-ACTION-002",
        )

        with get_connection() as connection:
            core = store.get_core_case(
                connection,
                case_id,
            )

            evidence = store.get_persisted_case(
                connection,
                case_id,
            )

            self.assertIsNotNone(core)
            self.assertIsNotNone(evidence)

            for field in store.CORE_COLUMNS:
                self.assertEqual(
                    getattr(core, field),
                    getattr(evidence, field),
                    field,
                )

            self.assertEqual(
                evidence.source_module,
                "risk_operations",
            )

            self.assertEqual(
                evidence.source_action_id,
                "RO-ACTION-002",
            )

            self.assertEqual(
                evidence.source_id,
                "EP-2026-002",
            )

            self.assertEqual(
                evidence.reviewer_id,
                self.payload["reviewer_id"],
            )

            self.assertEqual(
                evidence.audit_event_id,
                event_id,
            )

            self.assertEqual(
                evidence.correlation_id,
                response.correlation_id,
            )

            self.assertEqual(
                evidence.metadata["missing_evidence"],
                response.missing_evidence,
            )

            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"SELECT event_id, review_case_id, "
                    f"correlation_id FROM {table} "
                    "WHERE event_id = %s",
                    (event_id,),
                ).fetchone()

                self.assertIsNotNone(row, table)

                self.assertEqual(
                    row["review_case_id"],
                    case_id,
                )

                self.assertEqual(
                    row["correlation_id"],
                    response.correlation_id,
                )

    def test_complete_creation_and_traceability(self):
        response = self.service.create_review_case(
            **self.payload
        )

        self.verify_response(response)

    def test_repeated_action_preserves_previous_audit(self):
        first = self.service.create_review_case(
            **self.payload
        )

        second = self.service.create_review_case(
            **self.payload
        )

        self.assertNotEqual(
            first.review_case_id,
            second.review_case_id,
        )

        self.assertNotEqual(
            first.audit_event_id,
            second.audit_event_id,
        )

        self.assertEqual(
            first.correlation_id,
            second.correlation_id,
        )

        self.verify_response(first)
        self.verify_response(second)

    def test_concurrent_creation(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(
                    lambda _: self.service.create_review_case(
                        **self.payload
                    ),
                    range(32),
                )
            )

        self.assertEqual(
            len({
                result.review_case_id
                for result in results
            }),
            32,
        )

        self.assertEqual(
            len({
                result.audit_event_id
                for result in results
            }),
            32,
        )

        for result in results:
            self.verify_response(result)

    def test_unknown_action_produces_no_writes(self):
        baseline = self.snapshot()

        response = self.service.create_review_case(
            **{
                **self.payload,
                "action_id": "RO-NONEXISTENT-TEST",
            }
        )

        self.assertIsNone(response)
        self.assertEqual(self.snapshot(), baseline)

    def test_atomic_rollback_and_api_recovery(self):
        baseline = self.snapshot()
        original_persist = review_case_service.persist_case_trace
        observed = []

        def fail_after_persistence(case, **kwargs):
            updated = original_persist(case, **kwargs)
            connection = kwargs["connection"]

            observed.append(updated.case_id)

            self.assertFalse(updated.persisted)

            self.assertIsNotNone(
                store.get_core_case(
                    connection,
                    updated.case_id,
                )
            )

            self.assertIsNotNone(
                store.get_persisted_case(
                    connection,
                    updated.case_id,
                )
            )

            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"SELECT event_id FROM {table} "
                    "WHERE event_id = %s",
                    (updated.audit_event_id,),
                ).fetchone()

                self.assertIsNotNone(row)

            self.assertEqual(
                self.snapshot(),
                baseline,
            )

            connection.execute("SELECT 1 / 0")

        with patch.object(
            review_case_service,
            "persist_case_trace",
            side_effect=fail_after_persistence,
        ):
            with self.assertRaises(DivisionByZero):
                self.service.create_review_case(
                    **self.payload
                )

        self.assertEqual(len(observed), 1)
        self.assertEqual(self.snapshot(), baseline)

        status, body = request_json(
            "POST",
            ENDPOINT,
            self.payload,
        )

        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "created")
        self.assertTrue(body["audit_event_created"])

        self.assertNotEqual(
            body["review_case_id"],
            observed[0],
        )

        self.assertEqual(
            body["audit_event_id"],
            f"AUD-RISK-RO-ACTION-002-{body['review_case_id']}",
        )

        final = self.snapshot()

        for table, rows in final.items():
            self.assertEqual(
                len(rows),
                len(baseline[table]) + 1,
                table,
            )


if __name__ == "__main__":
    unittest.main()
