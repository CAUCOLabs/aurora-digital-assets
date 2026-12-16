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


@unittest.skipUnless(
    DSN,
    "AURORA_REVIEW_TEST_DSN not configured",
)
class PostgreSQLReviewLifecycleTests(unittest.TestCase):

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
        self.case_id = f"CASE-LIFECYCLE-TEST-{self.token}"
        self.evidence_id = f"EP-LIFECYCLE-TEST-{self.token}"
        self.endpoint = f"/api/review-cases/{self.case_id}"

        self.addCleanup(self.cleanup_case)

        summary = self.service.get_lifecycle_summary(
            self.case_id
        )

        self.assertEqual(summary.current_status, "open")

    def cleanup_case(self):
        with get_connection() as connection:
            connection.execute(
                "DELETE FROM evidence.audit_events "
                "WHERE review_case_id = %s",
                (self.case_id,),
            )

            connection.execute(
                "DELETE FROM core.audit_events "
                "WHERE case_id = %s OR review_case_id = %s",
                (self.case_id, self.case_id),
            )

            connection.execute(
                "DELETE FROM evidence.review_cases "
                "WHERE review_case_id = %s",
                (self.case_id,),
            )

            connection.execute(
                "DELETE FROM core.review_cases "
                "WHERE case_id = %s",
                (self.case_id,),
            )

    def snapshot(self):
        with get_connection() as connection:
            queries = {
                "core.review_cases": (
                    "WHERE case_id = %s",
                    (self.case_id,),
                ),
                "evidence.review_cases": (
                    "WHERE review_case_id = %s",
                    (self.case_id,),
                ),
                "core.audit_events": (
                    "WHERE case_id = %s OR review_case_id = %s",
                    (self.case_id, self.case_id),
                ),
                "evidence.audit_events": (
                    "WHERE review_case_id = %s",
                    (self.case_id,),
                ),
            }

            return {
                table: connection.execute(
                    f"SELECT * FROM {table} "
                    f"{condition} ORDER BY 1",
                    parameters,
                ).fetchall()
                for table, (condition, parameters)
                in queries.items()
            }

    def read_case(self):
        with get_connection() as connection:
            core = store.get_core_case(
                connection,
                self.case_id,
            )

            evidence = store.get_persisted_case(
                connection,
                self.case_id,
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

    def transition(self, target_status):
        return self.service.transition_lifecycle(
            case_id=self.case_id,
            target_status=target_status,
            reviewer_id="reviewer-test",
            decision_note=f"Transition to {target_status}",
            evidence_package_id=self.evidence_id,
        )

    def close(self, risk_acceptance=False):
        return self.service.close_lifecycle_case(
            case_id=self.case_id,
            reviewer_id="reviewer-test",
            decision_note="Synthetic closure decision",
            final_decision=(
                "risk_accepted"
                if risk_acceptance
                else "mitigated"
            ),
            evidence_package_id=self.evidence_id,
            risk_acceptance=risk_acceptance,
        )

    def advance_to_mitigated(self):
        for target in (
            "under_review",
            "action_required",
            "mitigation_in_progress",
            "mitigated",
        ):
            response = self.transition(target)
            self.assertTrue(response.transition_allowed)

    def verify_history(self, expected_actions):
        case = self.read_case()

        summary = self.service.get_lifecycle_summary(
            self.case_id
        )

        self.assertEqual(
            len(summary.actions),
            expected_actions,
        )

        self.assertEqual(
            len(case.metadata["lifecycle_actions"]),
            expected_actions,
        )

        action_ids = {
            action.action_id
            for action in summary.actions
        }

        event_ids = {
            action.audit_event_id
            for action in summary.actions
        }

        self.assertEqual(
            len(action_ids),
            expected_actions,
        )

        self.assertEqual(
            len(event_ids),
            expected_actions,
        )

        self.assertNotIn(None, event_ids)

        self.assertTrue(
            event_ids.issubset(
                set(summary.linked_audit_events)
            )
        )

        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                rows = connection.execute(
                    f"SELECT event_id, correlation_id "
                    f"FROM {table} "
                    "WHERE review_case_id = %s",
                    (self.case_id,),
                ).fetchall()

                self.assertEqual(
                    len(rows),
                    expected_actions,
                    table,
                )

                self.assertEqual(
                    {row["event_id"] for row in rows},
                    event_ids,
                )

                for row in rows:
                    self.assertEqual(
                        row["correlation_id"],
                        case.correlation_id,
                    )

        return summary

    def test_complete_lifecycle_via_api(self):
        previous = "open"

        for target in (
            "under_review",
            "action_required",
            "mitigation_in_progress",
            "mitigated",
        ):
            status, body = request_json(
                "POST",
                f"{self.endpoint}/transition",
                {
                    "target_status": target,
                    "reviewer_id": "reviewer-test",
                    "decision_note": f"Transition to {target}",
                    "evidence_package_id": self.evidence_id,
                },
            )

            self.assertEqual(status, 200, body)
            self.assertTrue(body["transition_allowed"])
            self.assertTrue(body["audit_event_created"])
            self.assertEqual(body["previous_status"], previous)
            self.assertEqual(body["new_status"], target)
            self.assertEqual(self.read_case().status, target)

            previous = target

        status, body = request_json(
            "POST",
            f"{self.endpoint}/close",
            {
                "reviewer_id": "reviewer-test",
                "decision_note": "Mitigation verified",
                "final_decision": "mitigated",
                "evidence_package_id": self.evidence_id,
            },
        )

        self.assertEqual(status, 200, body)
        self.assertTrue(body["transition_allowed"])
        self.assertEqual(body["new_status"], "closed")

        status, summary = request_json(
            "GET",
            f"{self.endpoint}/lifecycle",
        )

        self.assertEqual(status, 200, summary)
        self.assertEqual(summary["current_status"], "closed")
        self.assertEqual(summary["final_decision"], "mitigated")

        self.assertIn(
            self.evidence_id,
            summary["linked_evidence_packages"],
        )

        self.verify_history(5)

    def test_invalid_transitions_leave_state_unchanged(self):
        baseline = self.snapshot()

        response = self.transition("mitigated")

        self.assertFalse(response.transition_allowed)
        self.assertFalse(response.audit_event_created)
        self.assertEqual(self.snapshot(), baseline)

        response = self.close()

        self.assertFalse(response.transition_allowed)
        self.assertEqual(self.snapshot(), baseline)

        self.advance_to_mitigated()
        self.assertTrue(self.close().transition_allowed)

        baseline = self.snapshot()

        response = self.transition("under_review")

        self.assertFalse(response.transition_allowed)
        self.assertFalse(response.audit_event_created)
        self.assertEqual(self.snapshot(), baseline)

        self.verify_history(5)

    def test_concurrent_transitions(self):
        self.assertTrue(
            self.transition("under_review").transition_allowed
        )

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(
                    lambda _: self.transition("action_required"),
                    range(32),
                )
            )

        accepted = [
            result for result in results
            if result.transition_allowed
        ]

        rejected = [
            result for result in results
            if not result.transition_allowed
        ]

        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 31)

        self.assertTrue(
            all(
                not result.audit_event_created
                for result in rejected
            )
        )

        self.assertEqual(
            self.read_case().status,
            "action_required",
        )

        self.verify_history(2)

    def test_concurrent_actions_preserve_history(self):
        def add_action(index):
            return self.service.add_lifecycle_action(
                case_id=self.case_id,
                action_type="reviewer_note",
                actor_id="reviewer-test",
                note=f"Synthetic note {index}",
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(add_action, range(32))
            )

        self.assertEqual(
            len({action.action_id for action in results}),
            32,
        )

        self.assertEqual(
            len({action.audit_event_id for action in results}),
            32,
        )

        summary = self.verify_history(32)

        self.assertEqual(
            {action.note for action in summary.actions},
            {
                f"Synthetic note {index}"
                for index in range(32)
            },
        )

        self.assertEqual(summary.current_status, "open")

    def test_transition_rollback_and_recovery(self):
        baseline = self.snapshot()
        original = self.service._persist_lifecycle_case
        observed = []

        def fail_after_persistence(case, **kwargs):
            updated = original(case, **kwargs)
            connection = kwargs["connection"]

            self.assertFalse(updated.persisted)

            self.assertEqual(
                store.get_core_case(
                    connection,
                    self.case_id,
                ).status,
                "under_review",
            )

            self.assertEqual(
                store.get_persisted_case(
                    connection,
                    self.case_id,
                ).status,
                "under_review",
            )

            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                row = connection.execute(
                    f"SELECT event_id FROM {table} "
                    "WHERE event_id = %s",
                    (kwargs["audit_event_id"],),
                ).fetchone()

                self.assertIsNotNone(row)

            self.assertEqual(self.snapshot(), baseline)

            observed.append(kwargs["audit_event_id"])

            connection.execute("SELECT 1 / 0")

        with patch.object(
            self.service,
            "_persist_lifecycle_case",
            side_effect=fail_after_persistence,
        ):
            with self.assertRaises(DivisionByZero):
                self.transition("under_review")

        self.assertEqual(len(observed), 1)
        self.assertEqual(self.snapshot(), baseline)

        response = self.transition("under_review")

        self.assertTrue(response.transition_allowed)
        self.assertEqual(response.audit_event_id, observed[0])

        self.verify_history(1)

    def test_closure_rollback_and_concurrent_recovery(self):
        self.advance_to_mitigated()

        baseline = self.snapshot()
        original = self.service._persist_lifecycle_case
        observed = []

        def fail_after_final_decision(case, **kwargs):
            updated = original(case, **kwargs)

            if kwargs.get("final_decision") is not None:
                connection = kwargs["connection"]

                persisted = store.get_persisted_case(
                    connection,
                    self.case_id,
                )

                self.assertEqual(persisted.status, "closed")

                self.assertEqual(
                    persisted.metadata["final_decision"],
                    "mitigated",
                )

                self.assertEqual(self.snapshot(), baseline)

                observed.append(persisted.case_id)

                connection.execute("SELECT 1 / 0")

            return updated

        with patch.object(
            self.service,
            "_persist_lifecycle_case",
            side_effect=fail_after_final_decision,
        ):
            with self.assertRaises(DivisionByZero):
                self.close()

        self.assertEqual(observed, [self.case_id])
        self.assertEqual(self.snapshot(), baseline)

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(
                    lambda _: self.close(),
                    range(16),
                )
            )

        self.assertEqual(
            sum(
                result.transition_allowed
                for result in results
            ),
            1,
        )

        summary = self.verify_history(5)

        self.assertEqual(summary.current_status, "closed")
        self.assertEqual(summary.final_decision, "mitigated")

    def test_explicit_risk_acceptance(self):
        baseline = self.snapshot()

        rejected = self.close()

        self.assertFalse(rejected.transition_allowed)
        self.assertEqual(self.snapshot(), baseline)

        accepted = self.close(risk_acceptance=True)

        self.assertTrue(accepted.transition_allowed)
        self.assertTrue(accepted.audit_event_created)
        self.assertEqual(accepted.previous_status, "open")
        self.assertEqual(accepted.new_status, "closed")

        summary = self.verify_history(1)

        self.assertEqual(summary.current_status, "closed")
        self.assertEqual(summary.final_decision, "risk_accepted")

        self.assertEqual(
            self.read_case().metadata["final_decision"],
            "risk_accepted",
        )


if __name__ == "__main__":
    unittest.main()
