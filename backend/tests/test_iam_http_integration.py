import os
import tempfile
import unittest
from unittest.mock import patch
from unittest.mock import PropertyMock

from fastapi.testclient import TestClient

from app.main import app
from app.services.iam_service import Identity, validator


class IAMHTTPIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.identities = {
            "customer-a": Identity("customer-a", "a", frozenset({"customer"}), {}),
            "customer-b": Identity("customer-b", "b", frozenset({"customer"}), {}),
            "admin-mfa": Identity("admin-mfa", "admin", frozenset({"admin"}), {"amr": ["pwd", "otp"]}),
            "admin-no-mfa": Identity("admin-no-mfa", "admin", frozenset({"admin"}), {"amr": ["pwd"]}),
            "reviewer": Identity("reviewer", "reviewer", frozenset({"reviewer"}), {}),
        }
        self.binding = patch.dict(os.environ, {"AURORA_CUSTOMER_ACCOUNT_BINDINGS": '{"customer-a":["aurora-current"],"customer-b":["other-account"]}'}, clear=False)
        self.binding.start()
        enabled = patch.object(type(validator), "enabled", new_callable=PropertyMock, return_value=True)
        self.enabled = enabled.start()
        self.addCleanup(enabled.stop)
        self.addCleanup(self.binding.stop)
        self.validation = patch.object(validator, "validate", side_effect=lambda token: self.identities[token])
        self.validation.start()
        self.addCleanup(self.validation.stop)
        data_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "AURORA_STORAGE_BACKEND": "sqlite",
            "AURORA_DATA_DIR": data_dir,
        }))
        self.client = self.enterContext(TestClient(app))

    def test_explicit_route_and_method_authorization(self):
        self.assertEqual(self.client.get("/api/accounts", headers={"Authorization": "Bearer customer-a"}).status_code, 200)
        self.assertEqual(self.client.post("/api/accounts", headers={"Authorization": "Bearer customer-a"}).status_code, 403)
        self.assertEqual(self.client.get("/api/review-cases", headers={"Authorization": "Bearer customer-a"}).status_code, 403)
        self.assertNotEqual(self.client.get("/api/audit-events", headers={"Authorization": "Bearer reviewer"}).status_code, 200)

    def test_missing_and_unmapped_requests_are_rejected(self):
        self.assertEqual(self.client.get("/api/accounts").status_code, 401)
        self.assertEqual(self.client.get("/api/not-mounted", headers={"Authorization": "Bearer customer-a"}).status_code, 403)

    def test_two_customers_are_isolated(self):
        self.assertEqual(self.client.get("/api/accounts/aurora-current/transactions", headers={"Authorization": "Bearer customer-a"}).status_code, 200)
        self.assertEqual(self.client.get("/api/accounts/aurora-current/transactions", headers={"Authorization": "Bearer customer-b"}).status_code, 403)

    def test_admin_mfa_is_required(self):
        self.assertEqual(self.client.get("/api/admin/demo/status", headers={"Authorization": "Bearer admin-no-mfa"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/demo/status", headers={"Authorization": "Bearer admin-mfa"}).status_code, 200)
