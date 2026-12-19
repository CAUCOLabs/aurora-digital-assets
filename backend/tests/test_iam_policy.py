import os
import unittest
from unittest.mock import patch

from app.main import _required_roles
from app.services.iam_service import Identity, trusted_account_ids


class IAMPolicyTests(unittest.TestCase):
    def test_every_mounted_policy_is_explicit_or_denied(self):
        self.assertEqual(_required_roles("/api/admin/demo/status", "GET"), frozenset({"admin"}))
        self.assertEqual(_required_roles("/api/accounts/aurora-current/transactions", "GET"), frozenset({"customer", "admin"}))
        self.assertEqual(_required_roles("/api/review-cases/CASE-1", "GET"), frozenset({"reviewer", "admin"}))
        self.assertNotIn("auditor", _required_roles("/api/review-cases/CASE-1", "POST"))
        self.assertIsNone(_required_roles("/api/review-cases/CASE-1", "DELETE"))
        self.assertIsNone(_required_roles("/api/new-unmapped-surface", "GET"))

    def test_account_binding_is_server_side_and_keyed_by_subject(self):
        identity = Identity("subject-1", "customer", frozenset({"customer"}), {"account_ids": ["attacker-supplied"]})
        with patch.dict(os.environ, {"AURORA_CUSTOMER_ACCOUNT_BINDINGS": '{"subject-1":["aurora-current"]}'}, clear=False):
            self.assertEqual(trusted_account_ids(identity), frozenset({"aurora-current"}))
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(trusted_account_ids(identity), frozenset())
        for malformed in ("[]", '{"subject-1":"aurora-current"}', '{"subject-1":[]}', "not-json"):
            with patch.dict(os.environ, {"AURORA_CUSTOMER_ACCOUNT_BINDINGS": malformed}, clear=False):
                self.assertEqual(trusted_account_ids(identity), frozenset())
