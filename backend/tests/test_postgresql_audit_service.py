"""PostgreSQL audit service integration tests."""

import os
import unittest

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from psycopg.errors import UniqueViolation

from app.db.postgresql import get_connection
from app.services.audit_service import (
    AuditService,
    DEMO_AUDIT_EVENTS,
)
from app.storage import postgresql_audit_store


@unittest.skipUnless(
    os.environ.get("AURORA_AUDIT_TEST_DSN"),
    "Disposable PostgreSQL audit test instance required",
)
class TestPostgreSQLAuditService(unittest.TestCase):

    def setUp(self):
        environment = patch.dict(
            os.environ,
            {
                "AURORA_STORAGE_BACKEND": "postgresql",
                "AURORA_POSTGRES_DSN": os.environ[
                    "AURORA_AUDIT_TEST_DSN"
                ],
            },
        )

        environment.start()
        self.addCleanup(environment.stop)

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

        for name in (
            "get_connection",
            "save_audit_event",
            "list_persisted_audit_events",
            "get_audit_event_by_id",
        ):
            patcher = patch(
                f"app.services.audit_service.{name}",
                side_effect=AssertionError(
                    "Unexpected SQLite access"
                ),
            )

            patcher.start()
            self.addCleanup(patcher.stop)

        self.service = AuditService()

    def record_event(self):
        return self.service.record_event(
            module="audit_test",
            action_type="validate_persistence",
            status="completed",
            risk_level="medium",
            decision="accepted",
            reasons=["Integration test"],
        )

    def sensitive_payload(self):
        return {
            "event_id": f"AUD-TEST-{uuid4().hex}",
            "actor_id": "audit-test",
            "actor_type": "service",
            "source_module": "audit_test",
            "action": "validate_sensitive_action",
            "object_type": "test_object",
            "object_id": "test-001",
            "decision": "accepted",
            "severity": "medium",
            "summary": "Audit integration test",
            "correlation_id": f"CORR-{uuid4().hex}",
            "risk_score": 42,
            "metadata": {"version": 1},
        }

    def test_generated_event_round_trip(self):
        event = self.record_event()

        self.assertTrue(event.persisted)
        self.assertTrue(
            event.event_id.startswith(
                postgresql_audit_store.GENERATED_ID_PREFIX
            )
        )

        persisted = self.service.get_persisted_event(
            event.event_id
        )

        self.assertIsNotNone(persisted)
        self.assertTrue(persisted.persisted)
        self.assertEqual(persisted.decision, "accepted")

        with get_connection() as connection:
            core = connection.execute(
                """
                SELECT event_id
                FROM core.audit_events
                WHERE event_id = %s
                """,
                (event.event_id,),
            ).fetchone()

        self.assertIsNotNone(core)

    def test_deterministic_event_upsert(self):
        payload = self.sensitive_payload()

        first = (
            self.service.create_audit_event_from_sensitive_action(
                **payload
            )
        )

        self.assertTrue(first.persisted)

        payload["decision"] = "review_required"
        payload["metadata"] = {"version": 2}

        self.service.create_audit_event_from_sensitive_action(
            **payload
        )

        persisted = self.service.get_persisted_event(
            first.event_id
        )

        self.assertIsNotNone(persisted)
        self.assertEqual(
            persisted.decision,
            "review_required",
        )
        self.assertEqual(
            persisted.metadata,
            {"version": 2},
        )

    def test_reserved_identifier_rejected(self):
        event = self.record_event()

        payload = self.sensitive_payload()
        payload["event_id"] = event.event_id
        payload["decision"] = "unexpected_overwrite"

        with self.assertRaisesRegex(
            ValueError,
            "namespace is reserved",
        ):
            self.service.create_audit_event_from_sensitive_action(
                **payload
            )

        persisted = self.service.get_persisted_event(
            event.event_id
        )

        self.assertEqual(persisted.decision, "accepted")

    def test_concurrent_generated_events(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            events = list(
                executor.map(
                    lambda _: self.record_event(),
                    range(32),
                )
            )

        identifiers = {
            event.event_id for event in events
        }

        self.assertEqual(len(identifiers), 32)

        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                rows = connection.execute(
                    f"""
                    SELECT event_id
                    FROM {table}
                    WHERE event_id = ANY(%s)
                    """,
                    (list(identifiers),),
                ).fetchall()

                self.assertEqual(len(rows), 32)

                self.assertEqual(
                    {row["event_id"] for row in rows},
                    identifiers,
                )

    def test_concurrent_demo_initialization(self):
        expected = {
            event.event_id for event in DEMO_AUDIT_EVENTS
        }

        with get_connection() as connection:
            evidence_before = connection.execute(
                """
                SELECT *
                FROM evidence.audit_events
                WHERE event_id = ANY(%s)
                ORDER BY event_id
                """,
                (list(expected),),
            ).fetchall()

        barrier = Barrier(8)

        def read_events(_):
            barrier.wait(timeout=15)
            return AuditService().list_events()

        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(read_events, range(8))
            )

        for events in results:
            identifiers = [
                event.event_id for event in events
            ]

            self.assertTrue(
                expected.issubset(identifiers)
            )

            self.assertEqual(
                len(identifiers),
                len(set(identifiers)),
            )

        with get_connection() as connection:
            evidence = connection.execute(
                """
                SELECT *
                FROM evidence.audit_events
                WHERE event_id = ANY(%s)
                ORDER BY event_id
                """,
                (list(expected),),
            ).fetchall()

        self.assertEqual(evidence, evidence_before)

    def test_evidence_failure_rolls_back_core(self):
        original = self.record_event()

        probe = original.model_copy(
            update={
                "event_id": f"AUD-ROLLBACK-{uuid4().hex}"
            }
        )

        with get_connection() as connection:
            postgresql_audit_store.write_evidence_event(
                connection,
                probe,
                replace=False,
            )

        with self.assertRaises(UniqueViolation) as error:
            with get_connection() as connection:
                postgresql_audit_store.write_event(
                    connection,
                    probe,
                    replace=False,
                )

        self.assertEqual(
            error.exception.diag.schema_name,
            "evidence",
        )

        with get_connection() as connection:
            core = connection.execute(
                """
                SELECT event_id
                FROM core.audit_events
                WHERE event_id = %s
                """,
                (probe.event_id,),
            ).fetchone()

            evidence = connection.execute(
                """
                SELECT event_id
                FROM evidence.audit_events
                WHERE event_id = %s
                """,
                (probe.event_id,),
            ).fetchone()

            self.assertIsNone(core)
            self.assertIsNotNone(evidence)

            connection.execute(
                """
                DELETE FROM evidence.audit_events
                WHERE event_id = %s
                """,
                (probe.event_id,),
            )


if __name__ == "__main__":
    unittest.main()
