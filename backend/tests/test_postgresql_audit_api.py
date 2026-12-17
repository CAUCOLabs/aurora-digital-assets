"""PostgreSQL audit API integration tests."""

import os
import unittest

from unittest.mock import patch
from uuid import uuid4

from app.db.postgresql import get_connection
from app.services.audit_service import (
    AuditService,
    DEMO_AUDIT_EVENTS,
)
from tests.helpers import request_json


@unittest.skipUnless(
    os.environ.get("AURORA_AUDIT_TEST_DSN"),
    "Disposable PostgreSQL audit test instance required",
)
class TestPostgreSQLAuditAPI(unittest.TestCase):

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
                    "Unexpected SQLite audit access"
                ),
            )

            patcher.start()
            self.addCleanup(patcher.stop)

    def create_event(self):
        return AuditService().record_event(
            module=f"audit_api_test_{uuid4().hex}",
            action_type="validate_api",
            status="completed",
            risk_level="medium",
            decision="accepted",
            reasons=["ASGI integration test"],
        )

    def test_list_audit_events(self):
        event = self.create_event()

        status, response = request_json(
            "GET",
            "/api/audit-events",
        )

        self.assertEqual(status, 200)
        self.assertIsInstance(response, list)

        identifiers = [
            item["event_id"] for item in response
        ]

        self.assertEqual(
            len(identifiers),
            len(set(identifiers)),
        )

        demo_ids = {
            item.event_id for item in DEMO_AUDIT_EVENTS
        }

        self.assertTrue(
            demo_ids.issubset(identifiers)
        )

        matching = [
            item for item in response
            if item["event_id"] == event.event_id
        ]

        self.assertEqual(len(matching), 1)
        self.assertTrue(matching[0]["persisted"])
        self.assertEqual(
            matching[0]["decision"],
            "accepted",
        )
        self.assertEqual(
            matching[0]["module"],
            event.module,
        )

    def test_list_persisted_audit_events(self):
        event = self.create_event()

        status, response = request_json(
            "GET",
            "/api/audit-events/persisted",
        )

        self.assertEqual(status, 200)
        self.assertIsInstance(response, list)

        self.assertTrue(
            all(item["persisted"] for item in response)
        )

        matching = [
            item for item in response
            if item["event_id"] == event.event_id
        ]

        self.assertEqual(len(matching), 1)
        self.assertEqual(
            matching[0]["decision"],
            "accepted",
        )

        with get_connection() as connection:
            rows = connection.execute(
                """
                SELECT event_id
                FROM evidence.audit_events
                """
            ).fetchall()

        self.assertEqual(
            {item["event_id"] for item in response},
            {row["event_id"] for row in rows},
        )

    def test_scenario_endpoint_persists_audit_event(self):
        event_id = "AUD-API-GRAPHQL-PIN"

        status, response = request_json(
            "POST",
            "/api/api-security/evaluate-scenario",
            {
                "scenario_id": (
                    "graphql_batching_pin_verification"
                ),
                "operation_name": "verifyTransferPin",
                "attempts": 8,
                "object_authorized": True,
                "batching_detected": True,
                "sensitive_fields_requested": False,
            },
        )

        self.assertEqual(status, 200)

        with get_connection() as connection:
            for table in (
                "core.audit_events",
                "evidence.audit_events",
            ):
                rows = connection.execute(
                    f"""
                    SELECT event_id
                    FROM {table}
                    WHERE event_id = %s
                    """,
                    (event_id,),
                ).fetchall()

                self.assertEqual(len(rows), 1)

        for endpoint in (
            "/api/audit-events",
            "/api/audit-events/persisted",
        ):
            status, response = request_json(
                "GET",
                endpoint,
            )

            self.assertEqual(status, 200)

            matching = [
                item for item in response
                if item["event_id"] == event_id
            ]

            self.assertEqual(len(matching), 1)
            self.assertTrue(matching[0]["persisted"])


if __name__ == "__main__":
    unittest.main()
