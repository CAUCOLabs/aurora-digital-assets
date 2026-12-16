import os
import unittest

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from psycopg.errors import DivisionByZero

from app.db.postgresql import get_connection
from app.services.review_case_service import ReviewCaseService
from app.storage import postgresql_review_store as store
from tests.helpers import request_json


DSN = os.environ.get("AURORA_REVIEW_TEST_DSN")

ENDPOINT = "/api/review-cases/create-from-evidence-package"


@unittest.skipUnless(
    DSN,
    "AURORA_REVIEW_TEST_DSN not configured",
)
class PostgreSQLEvidenceReviewTests(unittest.TestCase):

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

        self.service = ReviewCaseService()
        self.token = uuid4().hex.upper()

        self.payload = {
            "package_id": f"EP-TEST-{self.token}",
            "source_audit_event_id": f"AUD-TEST-{self.token}",
            "correlation_id": f"CORR-TEST-{self.token}",
            "reviewer_id": "reviewer-test",
            "priority": "medium",
        }

        self.case_ids = set()
        self.addCleanup(self.cleanup_cases)

    def cleanup_cases(self):
        with get_connection() as connection:
            for case_id in self.case_ids:
                connection.execute(
                    "DELETE FROM evidence.audit_events "
                    "WHERE review_case_id = %s "
                    "OR event_id IN ("
                    "SELECT event_id FROM core.audit_events "
                    "WHERE case_id = %s OR review_case_id = %s"
                    ")",
                    (case_id, case_id, case_id),
                )

                connection.execute(
                    "DELETE FROM core.audit_events "
                    "WHERE case_id = %s OR review_case_id = %s",
                    (case_id, case_id),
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

    def create(self, payload=None):
        response = self.service.create_from_evidence_package(
            **(payload or self.payload)
        )

        self.case_ids.add(response.case_id)
        return response

    def read_case(self, case_id):
        with get_connection() as connection:
            core = store.get_core_case(connection, case_id)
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

            return evidence

    def snapshot(self, case_id):
        with get_connection() as connection:
            queries = {
                "core.review_cases": (
                    "WHERE case_id = %s",
                    (case_id,),
                ),
                "evidence.review_cases": (
                    "WHERE review_case_id = %s",
                    (case_id,),
                ),
                "core.audit_events": (
                    "WHERE case_id = %s OR review_case_id = %s",
                    (case_id, case_id),
                ),
                "evidence.audit_events": (
                    "WHERE review_case_id = %s "
                    "OR event_id IN ("
                    "SELECT event_id FROM core.audit_events "
                    "WHERE case_id = %s OR review_case_id = %s"
                    ")",
                    (case_id, case_id, case_id),
                ),
            }

            return {
                table: connection.execute(
                    f"SELECT * FROM {table} "
                    f"{condition} ORDER BY 1",
                    parameters,
                ).fetchall()
                for table, (
                    condition,
                    parameters,
                ) in queries.items()
            }

    def test_creation_and_idempotent_repetition(self):
        first = self.create()

        self.assertTrue(first.audit_event_created)
        self.assertEqual(first.status, "open")

        stored = self.read_case(first.case_id)

        self.assertEqual(
            stored.metadata["evidence_creation_response"],
            first.model_dump(mode="json"),
        )

        baseline = self.snapshot(first.case_id)

        for rows in baseline.values():
            self.assertEqual(len(rows), 1)

        repeated = self.create()

        self.assertFalse(repeated.audit_event_created)
        self.assertEqual(repeated.case_id, first.case_id)
        self.assertEqual(repeated.created_at, first.created_at)
        self.assertEqual(
            repeated.audit_event_id,
            first.audit_event_id,
        )

        self.assertEqual(
            self.snapshot(first.case_id),
            baseline,
        )

    def test_repetition_preserves_lifecycle_and_current_links(self):
        first = self.create()

        transition = self.service.transition_lifecycle(
            case_id=first.case_id,
            target_status="under_review",
            reviewer_id="reviewer-test",
            decision_note="Synthetic review",
            evidence_package_id=f"EP-ADDITIONAL-{self.token}",
        )

        self.assertTrue(transition.transition_allowed)

        baseline = self.snapshot(first.case_id)
        repeated = self.create()

        self.assertEqual(repeated.status, "under_review")
        self.assertFalse(repeated.audit_event_created)

        self.assertIn(
            transition.audit_event_id,
            repeated.linked_audit_events,
        )

        self.assertIn(
            f"EP-ADDITIONAL-{self.token}",
            repeated.linked_evidence_packages,
        )

        self.assertEqual(
            self.snapshot(first.case_id),
            baseline,
        )

    def test_conflicting_requests_return_http_409(self):
        first = self.create()
        baseline = self.snapshot(first.case_id)

        for field, value in (
            ("priority", "critical"),
            ("source_audit_event_id", "AUD-CONFLICT"),
            ("correlation_id", "CORR-CONFLICT"),
        ):
            with self.subTest(field=field):
                status, body = request_json(
                    "POST",
                    ENDPOINT,
                    {
                        **self.payload,
                        field: value,
                    },
                )

                self.assertEqual(status, 409, body)

                self.assertEqual(
                    self.snapshot(first.case_id),
                    baseline,
                )

    def test_concurrent_creation(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(
                    lambda _: self.service.create_from_evidence_package(
                        **self.payload
                    ),
                    range(32),
                )
            )

        self.case_ids.update(
            result.case_id for result in results
        )

        self.assertEqual(
            len({result.case_id for result in results}),
            1,
        )

        self.assertEqual(
            len({result.audit_event_id for result in results}),
            1,
        )

        self.assertEqual(
            len({result.created_at for result in results}),
            1,
        )

        self.assertEqual(
            sum(result.audit_event_created for result in results),
            1,
        )

        snapshot = self.snapshot(results[0].case_id)

        for rows in snapshot.values():
            self.assertEqual(len(rows), 1)

    def test_atomic_rollback_and_recovery(self):
        original_write = store.write_case
        observed = []

        def fail_after_write(connection, case, **kwargs):
            original_write(connection, case, **kwargs)

            if "evidence_creation_response" not in case.metadata:
                return

            self.case_ids.add(case.case_id)
            observed.append(case.case_id)

            self.assertIsNotNone(
                store.get_core_case(connection, case.case_id)
            )

            self.assertIsNotNone(
                store.get_persisted_case(
                    connection,
                    case.case_id,
                )
            )

            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"SELECT event_id FROM {table} "
                    "WHERE event_id = %s",
                    (case.audit_event_id,),
                ).fetchone()

                self.assertIsNotNone(row)

            for rows in self.snapshot(case.case_id).values():
                self.assertEqual(rows, [])

            connection.execute("SELECT 1 / 0")

        with patch.object(
            store,
            "write_case",
            side_effect=fail_after_write,
        ):
            with self.assertRaises(DivisionByZero):
                self.create()

        self.assertEqual(len(observed), 1)

        for rows in self.snapshot(observed[0]).values():
            self.assertEqual(rows, [])

        recovered = self.create()

        self.assertEqual(recovered.case_id, observed[0])
        self.assertTrue(recovered.audit_event_created)


    def test_preliminary_case_formalization(self):
        case_id = "CASE-INFRA-CHAIN-REACTION"

        # Never overwrite an existing unrelated test case.
        with get_connection() as connection:
            self.assertIsNone(
                store.get_core_case(connection, case_id)
            )

            self.assertIsNone(
                store.get_persisted_case(
                    connection,
                    case_id,
                )
            )

        self.case_ids.add(case_id)

        preliminary = self.service._resolve_lifecycle_case(
            case_id
        )

        self.assertEqual(
            preliminary.action_type,
            "review_case_lifecycle_prepared",
        )

        self.service.persist_case_trace(
            preliminary,
            source_module=preliminary.source_module,
            source_id=preliminary.source_id,
            source_action_id=preliminary.source_action_id,
            reviewer_id="reviewer-original",
            recommended_next_action="Preserve review plan.",
            audit_event_id=preliminary.audit_event_id,
            correlation_id=preliminary.correlation_id,
            metadata=preliminary.metadata,
        )

        transition = self.service.transition_lifecycle(
            case_id=case_id,
            target_status="under_review",
            reviewer_id="reviewer-original",
            decision_note="Synthetic preliminary review",
        )

        self.assertTrue(transition.transition_allowed)

        before = self.read_case(case_id)

        self.assertTrue(
            before.metadata["lifecycle_actions"]
        )

        payload = {
            "package_id": "EP-FROM-AUD-INFRA-CHAIN-REACTION",
            "source_audit_event_id": "AUD-INFRA-CHAIN-REACTION",
            "correlation_id": before.correlation_id,
            "reviewer_id": "reviewer-formalization",
            "priority": "critical",
        }

        baseline = self.snapshot(case_id)

        status, body = request_json(
            "POST",
            ENDPOINT,
            {
                **payload,
                "correlation_id": "CORR-INCOMPATIBLE-TEST",
            },
        )

        self.assertEqual(status, 409, body)

        self.assertEqual(
            self.snapshot(case_id),
            baseline,
        )

        status, body = request_json(
            "POST",
            ENDPOINT,
            payload,
        )

        self.assertEqual(status, 200, body)
        self.assertEqual(body["case_id"], case_id)
        self.assertTrue(body["audit_event_created"])

        after = self.read_case(case_id)

        self.assertEqual(
            after.action_type,
            "evidence_package_review_case_created",
        )

        for field in (
            "created_at",
            "status",
            "reviewer_id",
            "correlation_id",
            "recommended_next_action",
            "reviewer_decision",
            "reviewer_notes",
        ):
            self.assertEqual(
                getattr(after, field),
                getattr(before, field),
                field,
            )

        self.assertEqual(
            after.metadata["lifecycle_actions"],
            before.metadata["lifecycle_actions"],
        )

        for field in (
            "linked_audit_events",
            "linked_evidence_packages",
        ):
            self.assertTrue(
                set(before.metadata[field]).issubset(
                    after.metadata[field]
                ),
                field,
            )

        transition = self.service.transition_lifecycle(
            case_id=case_id,
            target_status="action_required",
            reviewer_id="reviewer-original",
            decision_note="Synthetic action required",
            evidence_package_id=f"EP-ADDITIONAL-{self.token}",
        )

        self.assertTrue(transition.transition_allowed)

        baseline = self.snapshot(case_id)

        status, repeated = request_json(
            "POST",
            ENDPOINT,
            payload,
        )

        self.assertEqual(status, 200, repeated)
        self.assertEqual(
            repeated["status"],
            "action_required",
        )

        self.assertFalse(repeated["audit_event_created"])

        self.assertEqual(
            repeated["created_at"],
            before.created_at,
        )

        self.assertIn(
            transition.audit_event_id,
            repeated["linked_audit_events"],
        )

        self.assertIn(
            f"EP-ADDITIONAL-{self.token}",
            repeated["linked_evidence_packages"],
        )

        self.assertEqual(
            self.snapshot(case_id),
            baseline,
        )

        expected_counts = {
            "core.review_cases": 1,
            "evidence.review_cases": 1,
            "core.audit_events": 3,
            "evidence.audit_events": 3,
        }

        for table, rows in baseline.items():
            self.assertEqual(
                len(rows),
                expected_counts[table],
                table,
            )


if __name__ == "__main__":
    unittest.main()
