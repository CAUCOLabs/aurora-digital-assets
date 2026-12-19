import unittest

from app.main import _required_roles
from app.services.iam_service import Identity, require_customer_owner
from fastapi import HTTPException


class IAMPolicyTests(unittest.TestCase):
    def test_every_mounted_policy_is_explicit_or_denied(self):
        self.assertEqual(_required_roles("/api/admin/demo/status"), frozenset({"admin"}))
        self.assertEqual(_required_roles("/api/accounts/aurora-current/transactions"), frozenset({"customer", "admin"}))
        self.assertEqual(_required_roles("/api/review-cases/CASE-1"), frozenset({"reviewer", "admin"}))
        self.assertIsNone(_required_roles("/api/new-unmapped-surface"))

    def test_customer_ownership_uses_verified_claim(self):
        identity = Identity("subject-1", "customer", frozenset({"customer"}), {"customer_id": "cust-1"})
        self.assertIs(require_customer_owner("cust-1", identity), identity)
        with self.assertRaises(HTTPException):
            require_customer_owner("cust-2", identity)

    def test_admin_can_access_owned_resources_without_customer_claim(self):
        identity = Identity("admin-1", "admin", frozenset({"admin"}), {})
        self.assertIs(require_customer_owner("cust-2", identity), identity)
