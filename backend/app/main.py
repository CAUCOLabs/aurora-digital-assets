from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.api.routes.accounts import router as accounts_router
from app.api.routes.agent_abuse_detection import (
    router as agent_abuse_detection_router,
)
from app.api.routes.agent_identity_governance import (
    router as agent_identity_governance_router,
)
from app.api.routes.ai_threat_defense import router as ai_threat_defense_router
from app.api.routes.agent_actions import router as agent_actions_router
from app.api.routes.agent_permissions import router as agent_permissions_router
from app.api.routes.agent_passport import router as agent_passport_router
from app.api.routes.agent_policy_engine import router as agent_policy_engine_router
from app.api.routes.agent_registry import router as agent_registry_router
from app.api.routes.agent_revocation import router as agent_revocation_router
from app.api.routes.agent_sensitive_action_guard import (
    router as agent_sensitive_action_guard_router,
)
from app.api.routes.api_security import router as api_security_router
from app.api.routes.asset_rail_governance import (
    router as asset_rail_governance_router,
)
from app.api.routes.audit_events import router as audit_events_router
from app.api.routes.auth import router as auth_router
from app.api.routes.bank_access import router as bank_access_router
from app.api.routes.bank_staff import router as bank_staff_router
from app.api.routes.buy_sell import router as buy_sell_router
from app.api.routes.cloud_kubernetes_guardrails import (
    router as cloud_kubernetes_guardrails_router,
)
from app.api.routes.compliance_intelligence import (
    router as compliance_intelligence_router,
)
from app.api.routes.custody import router as custody_router
from app.api.routes.crypto_agility import router as crypto_agility_router
from app.api.routes.demo_admin import router as demo_admin_router
from app.api.routes.digital_assets import router as digital_assets_router
from app.api.routes.custodian_integration_guardrails import (
    router as custodian_integration_guardrails_router,
)
from app.api.routes.evidence_packages import router as evidence_packages_router
from app.api.routes.external_partner_agent_readiness import (
    router as external_partner_agent_readiness_router,
)
from app.api.routes.financial_crime import router as financial_crime_router
from app.api.routes.health import router as health_router
from app.api.routes.infrastructure_security import (
    router as infrastructure_security_router,
)
from app.api.routes.human_approval_integrity import (
    router as human_approval_integrity_router,
)
from app.api.routes.operational_resilience import (
    router as operational_resilience_router,
)
from app.api.routes.payments import router as payments_router
from app.api.routes.reports import router as reports_router
from app.api.routes.review_cases import router as review_cases_router
from app.api.routes.risk_operations import router as risk_operations_router
from app.api.routes.sensitive_approval import router as sensitive_approval_router
from app.api.routes.secret_exposure_guard import (
    router as secret_exposure_guard_router,
)
from app.api.routes.staff_customer_access import (
    router as staff_customer_access_router,
)
from app.api.routes.withdrawals import router as withdrawals_router
from app.api.routes import software_delivery_trust
from app.core.config import settings
from app.core.storage_config import get_storage_backend
from app.db.postgresql_startup import validate_postgresql_startup
from app.db.database import initialize_database
from app.storage.sqlite_store import init_db
from app.services.iam_service import validator


PUBLIC_IAM_PATHS = {("GET", "/api/health")}

# Every mounted API surface is listed here. Unlisted paths are denied when IAM
# is enabled; this prevents a newly mounted endpoint from silently becoming
# accessible to every authenticated role.
ENDPOINT_POLICY = {
    "/api/accounts": {"customer", "admin"},
    "/api/digital-assets": {"customer", "admin"},
    "/api/custody": {"customer", "admin"},
    "/api/payments": {"customer", "admin"},
    "/api/withdrawals": {"customer", "admin"},
    "/api/bank-access": {"customer", "reviewer", "admin"},
    "/api/bank-staff": {"reviewer", "admin"},
    "/api/bank-staff/customer-access": {"reviewer", "admin"},
    "/api/reports": {"customer", "reviewer", "auditor", "admin"},
    "/api/review-cases": {"reviewer", "admin"},
    "/api/audit-events": {"auditor", "admin"},
    "/api/evidence-packages": {"reviewer", "auditor", "admin"},
    "/api/financial-crime": {"reviewer", "auditor", "admin"},
    "/api/compliance-intelligence": {"reviewer", "auditor", "admin"},
    "/api/risk-operations": {"reviewer", "auditor", "admin"},
    "/api/operational-resilience": {"reviewer", "auditor", "admin"},
    "/api/human-approval-integrity": {"reviewer", "admin"},
    "/api/sensitive-approval": {"reviewer", "admin"},
    "/api/agent-registry": {"reviewer", "admin"},
    "/api/agent-passports": {"reviewer", "admin"},
    "/api/agent-actions": {"reviewer", "admin"},
    "/api/agent-permissions": {"reviewer", "admin"},
    "/api/agent-policy-engine": {"reviewer", "admin"},
    "/api/agent-revocation": {"reviewer", "admin"},
    "/api/agent-identity-governance": {"reviewer", "admin"},
    "/api/agent-abuse-detection": {"reviewer", "admin"},
    "/api/agent-sensitive-action-guard": {"reviewer", "admin"},
    "/api/ai-threat-defense": {"reviewer", "admin"},
    "/api/asset-rail-governance": {"reviewer", "admin"},
    "/api/api-security": {"admin"},
    "/api/infrastructure-security": {"admin"},
    "/api/crypto-agility": {"reviewer", "admin"},
    "/api/cloud-kubernetes-guardrails": {"reviewer", "admin"},
    "/api/custodian-integration-guardrails": {"reviewer", "admin"},
    "/api/external-partner-agent-readiness": {"reviewer", "admin"},
    "/api/secret-exposure-guard": {"admin"},
    "/api/admin/demo": {"admin"},
    "/api/auth": set(),
    "/api/software-delivery-trust": {"admin"},
}

# Method-specific policy entries are materialized for every mounted surface.
# A method absent from an entry is denied, even when another method is allowed.
ENDPOINT_METHOD_POLICY = {
    prefix: {
        "GET": frozenset(roles),
        "POST": frozenset(role for role in roles if role != "auditor"),
        "PUT": frozenset(role for role in roles if role != "auditor"),
        "PATCH": frozenset(role for role in roles if role != "auditor"),
        "DELETE": frozenset({"admin"}) if "admin" in roles else frozenset(),
    }
    for prefix, roles in ENDPOINT_POLICY.items()
}


def _required_roles(path: str, method: str = "GET") -> frozenset[str] | None:
    matches = [prefix for prefix in ENDPOINT_POLICY if path == prefix or path.startswith(prefix + "/")]
    if not matches:
        return None
    return ENDPOINT_METHOD_POLICY[max(matches, key=len)].get(method)


@asynccontextmanager
async def lifespan(app: FastAPI):
    backend = get_storage_backend()

    if backend == "sqlite":
        initialize_database()
        init_db()
    else:
        validate_postgresql_startup()

    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.project_name,
        version=settings.version,
        description=(
            "Simulated backend for the Aurora Digital Assets banking prototype."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router, prefix=settings.api_prefix)
    app.include_router(withdrawals_router, prefix=settings.api_prefix)
    app.include_router(payments_router, prefix=settings.api_prefix)
    app.include_router(buy_sell_router, prefix=settings.api_prefix)
    app.include_router(review_cases_router, prefix=settings.api_prefix)
    app.include_router(audit_events_router, prefix=settings.api_prefix)
    app.include_router(demo_admin_router, prefix=settings.api_prefix)
    app.include_router(reports_router, prefix=settings.api_prefix)
    app.include_router(accounts_router, prefix=settings.api_prefix)
    app.include_router(digital_assets_router, prefix=settings.api_prefix)
    app.include_router(custody_router, prefix=settings.api_prefix)
    app.include_router(bank_access_router, prefix=settings.api_prefix)
    app.include_router(bank_staff_router, prefix=settings.api_prefix)
    app.include_router(staff_customer_access_router, prefix=settings.api_prefix)
    app.include_router(financial_crime_router, prefix=settings.api_prefix)
    app.include_router(compliance_intelligence_router, prefix=settings.api_prefix)
    app.include_router(evidence_packages_router, prefix=settings.api_prefix)
    app.include_router(operational_resilience_router, prefix=settings.api_prefix)
    app.include_router(risk_operations_router, prefix=settings.api_prefix)
    app.include_router(api_security_router, prefix=settings.api_prefix)
    app.include_router(infrastructure_security_router, prefix=settings.api_prefix)
    app.include_router(crypto_agility_router, prefix=settings.api_prefix)
    app.include_router(sensitive_approval_router, prefix=settings.api_prefix)
    app.include_router(ai_threat_defense_router, prefix=settings.api_prefix)
    app.include_router(secret_exposure_guard_router, prefix=settings.api_prefix)
    app.include_router(agent_abuse_detection_router, prefix=settings.api_prefix)
    app.include_router(agent_registry_router, prefix=settings.api_prefix)
    app.include_router(agent_passport_router, prefix=settings.api_prefix)
    app.include_router(agent_policy_engine_router, prefix=settings.api_prefix)
    app.include_router(agent_permissions_router, prefix=settings.api_prefix)
    app.include_router(agent_actions_router, prefix=settings.api_prefix)
    app.include_router(agent_revocation_router, prefix=settings.api_prefix)
    app.include_router(agent_identity_governance_router, prefix=settings.api_prefix)
    app.include_router(asset_rail_governance_router, prefix=settings.api_prefix)
    app.include_router(human_approval_integrity_router, prefix=settings.api_prefix)
    app.include_router(
        agent_sensitive_action_guard_router,
        prefix=settings.api_prefix,
    )
    app.include_router(
        external_partner_agent_readiness_router,
        prefix=settings.api_prefix,
    )
    app.include_router(
        cloud_kubernetes_guardrails_router,
        prefix=settings.api_prefix,
    )
    app.include_router(
        custodian_integration_guardrails_router,
        prefix=settings.api_prefix,
    )
    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(software_delivery_trust.router)

    return app


app = create_app()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply browser-facing defense-in-depth headers to every API response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if validator.enabled and request.url.path.startswith("/api/") and (request.method, request.url.path) not in PUBLIC_IAM_PATHS:
            credentials = request.headers.get("authorization", "")
            if not credentials.lower().startswith("bearer "):
                return JSONResponse({"detail": "Bearer access token required"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            try:
                identity = validator.validate(credentials[7:].strip())
            except Exception:
                return JSONResponse({"detail": "Invalid access token"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            required_roles = _required_roles(request.url.path, request.method)
            if required_roles is None or not identity.roles.intersection(required_roles):
                return JSONResponse({"detail": "Insufficient role"}, status_code=403)
            if required_roles == {"admin"} and not identity.mfa_satisfied:
                return JSONResponse({"detail": "MFA required"}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'",
        )
        return response


app.add_middleware(SecurityHeadersMiddleware)
