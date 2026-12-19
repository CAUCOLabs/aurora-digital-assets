import json
import os
import time
import unittest
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.iam_service import OIDCValidator, current_identity
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        return iter(())

    def read(self):
        return json.dumps(self.payload).encode()


class IAMValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = cls.private_key.public_key().public_numbers()
        cls.jwk = {
            "kty": "RSA",
            "kid": "test-key",
            "use": "sig",
            "alg": "RS256",
            "n": jwt.utils.base64url_encode(public.n.to_bytes((public.n.bit_length() + 7) // 8, "big")).decode(),
            "e": jwt.utils.base64url_encode(public.e.to_bytes((public.e.bit_length() + 7) // 8, "big")).decode(),
        }

    def setUp(self):
        self.env = patch.dict(os.environ, {
            "AURORA_IAM_ENABLED": "1",
            "AURORA_OIDC_ISSUER": "https://issuer.example/realms/aurora",
            "AURORA_OIDC_AUDIENCE": "aurora-web",
            "AURORA_OIDC_JWKS_URL": "https://issuer.example/certs",
        })
        self.env.start()
        self.validator = OIDCValidator()

    def tearDown(self):
        self.env.stop()

    def token(self, **overrides):
        claims = {
            "sub": "user-1",
            "preferred_username": "user",
            "iss": "https://issuer.example/realms/aurora",
            "aud": "aurora-web",
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
            "realm_access": {"roles": ["admin"]},
        }
        claims.update(overrides)
        return jwt.encode(claims, self.private_key, algorithm="RS256", headers={"kid": "test-key"})

    def validate(self, token):
        with patch("app.services.iam_service.urlopen", return_value=FakeResponse({"keys": [self.jwk]})):
            return self.validator.validate(token)

    def test_valid_admin_token(self):
        self.assertIn("admin", self.validate(self.token()).roles)

    def test_mfa_requires_idp_amr_evidence(self):
        self.assertFalse(self.validate(self.token()).mfa_satisfied)
        self.assertTrue(self.validate(self.token(amr=["pwd", "otp"])).mfa_satisfied)
        self.assertTrue(self.validate(self.token(amr="totp")).mfa_satisfied)

    def test_client_supplied_mfa_boolean_is_ignored(self):
        identity = self.validate(self.token(mfa=True, auth_level="mfa"))
        self.assertFalse(identity.mfa_satisfied)

    def test_missing_or_malformed_tokens_rejected(self):
        for token in ("", "not-a-jwt"):
            with self.assertRaises(HTTPException) as error:
                self.validate(token)
            self.assertEqual(error.exception.status_code, 401)

    def test_issuer_audience_and_expiry_rejected(self):
        for claims in (
            {"iss": "https://wrong.example/realm"},
            {"aud": "wrong-audience"},
            {"exp": int(time.time()) - 1},
        ):
            with self.assertRaises(HTTPException) as error:
                self.validate(self.token(**claims))
            self.assertEqual(error.exception.status_code, 401)

    def test_invalid_signature_rejected(self):
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode({
            "sub": "user-1",
            "iss": "https://issuer.example/realms/aurora",
            "aud": "aurora-web",
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        }, other_key, algorithm="RS256", headers={"kid": "test-key"})
        with self.assertRaises(HTTPException) as error:
            self.validate(token)
        self.assertEqual(error.exception.status_code, 401)

    def test_expired_access_token_rejected(self):
        with self.assertRaises(HTTPException) as error:
            self.validate(self.token(exp=int(time.time()) - 1))
        self.assertEqual(error.exception.status_code, 401)

    def test_unknown_signing_key_forces_jwks_refresh(self):
        validator = OIDCValidator()
        responses = [FakeResponse({"keys": []}), FakeResponse({"keys": [self.jwk]})]
        with patch("app.services.iam_service.urlopen", side_effect=responses) as fetch:
            self.assertIn("admin", validator.validate(self.token()).roles)
            self.assertEqual(fetch.call_count, 2)

    def test_missing_bearer_is_unauthorized_when_enabled(self):
        with self.assertRaises(HTTPException) as error:
            current_identity(None)
        self.assertEqual(error.exception.status_code, 401)

    def test_wrong_scheme_is_unauthorized(self):
        with self.assertRaises(HTTPException) as error:
            current_identity(HTTPAuthorizationCredentials(scheme="Basic", credentials="x"))
        self.assertEqual(error.exception.status_code, 401)
