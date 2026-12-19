"""OIDC access-token validation for the local Keycloak integration."""

import json
import os
import threading
import time
import os
from dataclasses import dataclass
from urllib.request import Request, urlopen

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.services.audit_service import audit_service


@dataclass(frozen=True)
class Identity:
    subject: str
    username: str | None
    roles: frozenset[str]
    claims: dict

    @property
    def mfa_satisfied(self) -> bool:
        """Return only IdP-authenticated MFA evidence; never a client flag."""
        amr = self.claims.get("amr", [])
        if isinstance(amr, str):
            amr = [amr]
        return any(str(method).lower() in {"otp", "totp", "mfa"} for method in amr)


class OIDCValidator:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: dict[str, dict] = {}
        self._expires_at = 0.0

    @property
    def enabled(self) -> bool:
        return os.getenv("AURORA_IAM_ENABLED", "0") == "1"

    @property
    def issuer(self) -> str:
        return os.getenv("AURORA_OIDC_ISSUER", "").rstrip("/")

    @property
    def audience(self) -> str:
        return os.getenv("AURORA_OIDC_AUDIENCE", "aurora-api")

    @property
    def jwks_url(self) -> str:
        configured = os.getenv("AURORA_OIDC_JWKS_URL", "")
        return configured or f"{self.issuer}/protocol/openid-connect/certs"

    def validate(self, token: str) -> Identity:
        if not self.enabled:
            return Identity("local-prototype", "local-prototype", frozenset({"admin"}), {})
        if not self.issuer:
            raise HTTPException(status_code=503, detail="OIDC is not configured")

        try:
            header = jwt.get_unverified_header(token)
            key = self._get_key(header.get("kid"), force_refresh=False)
            try:
                claims = jwt.decode(
                    token,
                    key,
                    algorithms=["RS256"],
                    audience=self.audience,
                    issuer=self.issuer,
                    options={"require": ["exp", "iat", "iss", "sub"]},
                )
            except jwt.PyJWKClientError:
                key = self._get_key(header.get("kid"), force_refresh=True)
                claims = jwt.decode(
                    token,
                    key,
                    algorithms=["RS256"],
                    audience=self.audience,
                    issuer=self.issuer,
                    options={"require": ["exp", "iat", "iss", "sub"]},
                )
        except (jwt.PyJWTError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid access token",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        roles = set(claims.get("realm_access", {}).get("roles", []))
        client_roles = claims.get("resource_access", {}).get(self.audience, {})
        roles.update(client_roles.get("roles", []))
        identity = Identity(
            subject=claims["sub"],
            username=claims.get("preferred_username"),
            roles=frozenset(roles),
            claims=claims,
        )
        return identity

    def _get_key(self, kid: str | None, force_refresh: bool) -> object:
        now = time.time()
        with self._lock:
            if force_refresh or now >= self._expires_at or kid not in self._keys:
                request = Request(self.jwks_url, headers={"Accept": "application/json"})
                with urlopen(request, timeout=5) as response:
                    payload = json.load(response)
                self._keys = {item["kid"]: item for item in payload["keys"]}
                self._expires_at = now + 300
            jwk = self._keys.get(kid or "")
            if jwk is None:
                raise jwt.PyJWKClientError("Signing key is not available")
            return jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))


validator = OIDCValidator()
bearer = HTTPBearer(auto_error=False)


def current_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Identity:
    if not validator.enabled:
        return validator.validate("")
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer access token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return validator.validate(credentials.credentials)


def require_admin(identity: Identity = Depends(current_identity)) -> Identity:
    if "admin" not in identity.roles:
        audit_service.create_audit_event_from_sensitive_action(
            event_id=f"AUD-IAM-DENY-{identity.subject[:24]}",
            actor_id=identity.subject,
            actor_type="staff",
            source_module="iam",
            action="admin_access_denied",
            object_type="admin_endpoint",
            object_id="demo-admin",
            decision="deny",
            severity="high",
            summary="Authenticated identity lacked the admin role.",
            correlation_id=f"CORR-IAM-DENY-{identity.subject[:24]}",
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return identity


def require_roles(*allowed_roles: str, require_mfa: bool = False):
    """Build a deny-by-default dependency for an explicit authorization set."""
    allowed = frozenset(allowed_roles)

    def dependency(identity: Identity = Depends(current_identity)) -> Identity:
        if not (identity.roles & allowed):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        if require_mfa and not identity.mfa_satisfied:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA required")
        return identity

    return dependency


def require_customer_owner(customer_id: str, identity: Identity = Depends(current_identity)) -> Identity:
    """Authorize a resource only when its server-side customer binding matches."""
    if "admin" in identity.roles:
        return identity
    if "customer" not in identity.roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer role required")
    if identity.claims.get("customer_id") != customer_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Resource ownership required")
    return identity


def trusted_account_ids(identity: Identity) -> frozenset[str]:
    """Resolve ownership from server configuration keyed by verified OIDC sub."""
    if "admin" in identity.roles:
        return frozenset()
    raw = os.getenv("AURORA_CUSTOMER_ACCOUNT_BINDINGS", "")
    if not raw:
        return frozenset()
    try:
        bindings = json.loads(raw)
    except (TypeError, ValueError):
        return frozenset()
    values = bindings.get(identity.subject, [])
    return frozenset(value for value in values if isinstance(value, str))
