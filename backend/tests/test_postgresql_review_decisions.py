import os
import unittest

from unittest.mock import patch
from uuid import uuid4

from psycopg.errors import DivisionByZero

from app.db.postgresql import get_connection
from tests.helpers import request_json
from app.services.audit_service import audit_service
from app.services.review_case_service import (
    REVIEW_DECISION_STATUSES,
    ReviewCaseService,
)
from app.storage import postgresql_review_store as store


@unittest.skipUnless(
    os.environ.get("AURORA_REVIEW_TEST_DSN"),
    "PostgreSQL review test DSN not configured",
)
class PostgreSQLReviewDecisionTests(unittest.TestCase):

    def setUp(self):
        self.environment = patch.dict(
            os.environ,
            {
                "AURORA_POSTGRES_DSN": os.environ[
                    "AURORA_REVIEW_TEST_DSN"
                ],
                "AURORA_REVIEW_BACKEND": "postgresql",
                "AURORA_AUDIT_BACKEND": "postgresql",
            },
        )

        self.environment.start()
        self.addCleanup(self.environment.stop)

        with get_connection() as connection:
            identity = connection.execute(
                """
                SELECT current_user AS role,
                       current_database() AS database
                """
            ).fetchone()

            self.assertEqual(identity["role"], "aurora_app")
            self.assertEqual(identity["database"], "aurora")

        self.case_id = (
            f"CASE-DECISION-TEST-{uuid4().hex.upper()}"
        )

        self.service = ReviewCaseService()

        self.addCleanup(self.cleanup_case)

        self.service._resolve_lifecycle_case(
            self.case_id
        )

    def cleanup_case(self):
        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                connection.execute(
                    f"""
                    DELETE FROM {table}
                    WHERE review_case_id = %s
                    """,
                    (self.case_id,),
                )

            connection.execute(
                """
                DELETE FROM core.audit_events
                WHERE case_id = %s
                """,
                (self.case_id,),
            )

            connection.execute(
                """
                DELETE FROM core.review_cases
                WHERE case_id = %s
                """,
                (self.case_id,),
            )

            connection.execute(
                """
                DELETE FROM evidence.review_cases
                WHERE review_case_id = %s
                """,
                (self.case_id,),
            )

    def request(self, decision, notes=None, case_id=None):
        return request_json(
            "POST",
            f"/api/review-cases/{case_id or self.case_id}/decision",
            {
                "decision": decision,
                "notes": notes,
            },
        )

    def snapshot(self):
        with get_connection() as connection:
            return {
                "core_case": store.get_core_case(
                    connection,
                    self.case_id,
                ).model_dump(),
                "evidence_case": store.get_persisted_case(
                    connection,
                    self.case_id,
                ).model_dump(),
                "core_audit": connection.execute(
                    """
                    SELECT *
                    FROM core.audit_events
                    WHERE case_id = %s
                    ORDER BY event_id
                    """,
                    (self.case_id,),
                ).fetchall(),
                "evidence_audit": connection.execute(
                    """
                    SELECT *
                    FROM evidence.audit_events
                    WHERE review_case_id = %s
                    ORDER BY event_id
                    """,
                    (self.case_id,),
                ).fetchall(),
            }

    def test_supported_decisions_and_audit(self):
        for decision, status in (
            REVIEW_DECISION_STATUSES.items()
        ):
            with self.subTest(decision=decision):
                notes = f"Synthetic decision: {decision}"

                status_code, body = self.request(
                    decision,
                    notes,
                )

                self.assertEqual(
                    status_code,
                    200,
                    body,
                )

                self.assertEqual(
                    body["case_id"],
                    self.case_id,
                )
                self.assertEqual(body["status"], status)
                self.assertEqual(
                    body["reviewer_decision"],
                    decision,
                )
                self.assertEqual(
                    body["reviewer_notes"],
                    notes,
                )
                self.assertTrue(body["persisted"])

                with get_connection() as connection:
                    core = store.get_core_case(
                        connection,
                        self.case_id,
                    )

                    evidence = store.get_persisted_case(
                        connection,
                        self.case_id,
                    )

                    for field in store.CORE_COLUMNS:
                        self.assertEqual(
                            getattr(core, field),
                            getattr(evidence, field),
                            field,
                        )

                    self.assertEqual(core.status, status)
                    self.assertEqual(
                        evidence.metadata["reviewer_decision"],
                        decision,
                    )
                    self.assertEqual(
                        evidence.metadata["reviewer_notes"],
                        notes,
                    )

        state = self.snapshot()

        self.assertEqual(
            len(state["core_audit"]),
            len(REVIEW_DECISION_STATUSES),
        )

        core_ids = {
            row["event_id"]
            for row in state["core_audit"]
        }

        with get_connection() as connection:
            for event_id in core_ids:
                row = connection.execute(
                    """
                    SELECT event_id
                    FROM evidence.audit_events
                    WHERE event_id = %s
                    """,
                    (event_id,),
                ).fetchone()

                self.assertIsNotNone(row)

    def test_missing_case_returns_404(self):
        missing_id = (
            f"CASE-MISSING-{uuid4().hex.upper()}"
        )

        status_code, _ = self.request(
            "approve",
            case_id=missing_id,
        )

        self.assertEqual(status_code, 404)

        with get_connection() as connection:
            self.assertIsNone(
                store.get_core_case(
                    connection,
                    missing_id,
                )
            )
            self.assertIsNone(
                store.get_persisted_case(
                    connection,
                    missing_id,
                )
            )

            row = connection.execute(
                """
                SELECT COUNT(*) AS total
                FROM core.audit_events
                WHERE case_id = %s
                """,
                (missing_id,),
            ).fetchone()

            self.assertEqual(row["total"], 0)

    def test_invalid_decision_leaves_case_unchanged(self):
        baseline = self.snapshot()

        status_code, _ = self.request("unsupported")

        self.assertIn(
            status_code,
            (400, 422),
        )

        self.assertEqual(
            self.snapshot(),
            baseline,
        )

    def test_audit_failure_rolls_back_decision(self):
        baseline = self.snapshot()
        original_record_event = audit_service.record_event
        observed = []

        def fail_after_audit(*args, **kwargs):
            event = original_record_event(
                *args,
                **kwargs,
            )

            connection = kwargs["connection"]

            core = store.get_core_case(
                connection,
                self.case_id,
            )

            evidence = store.get_persisted_case(
                connection,
                self.case_id,
            )

            self.assertEqual(core.status, "Approved")
            self.assertEqual(evidence.status, "Approved")

            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"""
                    SELECT event_id
                    FROM {table}
                    WHERE event_id = %s
                    """,
                    (event.event_id,),
                ).fetchone()

                self.assertIsNotNone(row)

            self.assertEqual(
                self.snapshot(),
                baseline,
            )

            observed.append(event.event_id)

            connection.execute("SELECT 1 / 0")

        with patch.object(
            audit_service,
            "record_event",
            side_effect=fail_after_audit,
        ):
            with self.assertRaises(DivisionByZero):
                self.request(
                    "approve",
                    "Must be rolled back",
                )

        self.assertEqual(len(observed), 1)
        self.assertEqual(self.snapshot(), baseline)

        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"""
                    SELECT event_id
                    FROM {table}
                    WHERE event_id = %s
                    """,
                    (observed[0],),
                ).fetchone()

                self.assertIsNone(row)

        status_code, body = self.request(
            "approve",
            "Successful recovery",
        )

        self.assertEqual(
            status_code,
            200,
            body,
        )


if __name__ == "__main__":
    unittest.main()
