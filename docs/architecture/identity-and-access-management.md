# Identity and Access Management

Phase 05 introduces an isolated Keycloak OIDC boundary for the local Aurora
prototype. Keycloak 26.8.3 is the selected provider: it is the official
Apache-licensed distribution, supports OpenID Connect authorization-code flow,
PKCE, TOTP and JWKS rotation, and its verified image manifest contains both
AMD64 and ARM64 images. The image is pinned in `compose.iam.yaml`.

The provider is not a custom identity implementation. It runs only in the
isolated `aurora-iam-*` Compose project with its own volume and local HTTP
port. The existing Aurora databases, volumes and laboratory resources are
not used or modified. `start-dev`, local HTTP and generated bootstrap
credentials are restricted to disposable development/integration tests.

## Flow and token handling

```text
Browser ── Authorization Code + PKCE ──> Keycloak
   │                                      │
   │<──────── short-lived code ───────────┘
   │── backend exchange / session scope ──> sessionStorage token
   │                                      │
   └──────── Bearer access token ────────> Aurora API
```

The frontend PKCE helper stores only a short-lived code verifier and access
token in `sessionStorage`; it does not use `localStorage` for tokens. The
backend validates RS256 signatures, issuer, audience, required `sub`/`iat`/
`exp` claims and expiry. JWKS keys are cached for five minutes and an unknown
key ID causes one forced refresh, allowing safe signing-key rotation without
trusting a token-provided key.

The browser integration initially exposed an audience defect: Keycloak issued
`aud: account` with `azp: aurora-web`, while the API correctly required
`aud: aurora-web`. The API does not treat `azp` as an audience substitute. The
realm now contains an explicit `oidc-audience-mapper` for `aurora-web`; verified
tokens contain both `aurora-web` and `account` audiences and the protected admin
endpoint returns 200.

The current local test provisions users through the disposable Keycloak
management interface, then authenticates the application user through the
authorization-code flow. Browser verification covers the required profile
attributes, PKCE exchange and admin endpoint access. TOTP enrollment and
privileged-user MFA remain outstanding integration work; the simulated banking
mobile approval is not treated as identity-provider MFA.

## Role matrix and route boundary

| Role | Intended access | Administrative demo reset/seed |
|---|---|---|
| customer | Own customer-facing resources and permitted simulated actions | Denied |
| reviewer | Review and evidence workflows | Denied |
| auditor | Audit read access | Denied |
| admin | Local administration and demo lifecycle | Allowed |

The backend enforces the admin role on every `/api/admin/demo/*` route. With
`AURORA_IAM_ENABLED=1`, missing or malformed tokens return 401 and valid
tokens without `admin` return 403. The frontend cannot grant this access.
The existing default unit-test mode keeps IAM disabled to preserve isolated
legacy prototype tests; all IAM Compose and CI integration tests enable it.
This is an explicit local-test compatibility mode, not a production default.

## Audit and session controls

Denied admin authorization attempts are recorded with the verified token
subject and a correlation identifier. Passwords, access tokens, refresh
tokens, TOTP secrets and code verifiers are never written to audit events.
Keycloak access tokens expire after ten seconds in the isolated Phase 05-C
test realm (the production-oriented baseline remains five minutes). Refresh
tokens are rotated with zero reuse (`revokeRefreshToken=true` and
`refreshTokenMaxReuse=0`); a reused or logged-out refresh token is rejected by
Keycloak. SSO sessions idle out after 30 minutes and have a one-hour maximum
lifespan. The frontend stores access tokens only in `sessionStorage`, clears
them on an API 401, and emits a session-expired event for the UI.

Logout revokes the refresh-token/session at Keycloak. Previously issued JWT
access tokens are self-contained and remain valid at the backend until their
five-minute `exp` unless the backend adds an external denylist; this is the
measured revocation window and is not immediate access-token revocation.
The backend caches JWKS for five minutes and forces a refresh when a token's
`kid` is absent. Unknown keys remain rejected. Old-key acceptance after key
retirement depends on Keycloak's active key set and token expiry.

Production session cookies, back-channel logout, recovery/reset assurance,
TLS, network segmentation, rate limiting and immutable audit storage remain
deployment work for later phases.

## Phase 05-B authorization matrix

When `AURORA_IAM_ENABLED=1`, `/api/health` is the only public API endpoint.
All other API requests require a validated Bearer token. The backend derives
the subject and roles from the verified Keycloak token; client-supplied actor
identifiers and MFA flags are not authorization inputs.

| Surface | Allowed roles | Additional control |
| --- | --- | --- |
| Accounts, digital assets, custody, payments, buy/sell, withdrawals | customer, admin | customer resources must be scoped to the validated subject |
| Reports, review cases, audit events, evidence packages, risk operations, financial crime, compliance | reviewer, auditor, admin | least-privilege read/write policy per operation |
| Administrative, API security, infrastructure security | admin | IdP-derived `amr` must contain `otp`, `totp`, or `mfa` |
| Health | public | no customer or operational data |

The complete mounted endpoint policy is explicit: customer surfaces are
`accounts`, `digital-assets`, `custody`, `payments`, and `withdrawals`; staff
surfaces are `reports`, `review-cases`, `audit-events`, `evidence-packages`,
`financial-crime`, `compliance-intelligence`, `risk-operations`, and the
agent/governance review surfaces; administrative surfaces are `admin/demo`,
`api-security`, `infrastructure-security`, `secret-exposure-guard`, and
software-delivery trust. `/api/auth/*` is explicitly denied when IAM is on.
Any `/api` path not in the policy is denied rather than inheriting a broad
authenticated-role default.

Method policy is also explicit: `GET` permits the listed read roles; `POST`,
`PUT`, and `PATCH` exclude auditors; `DELETE` is admin-only. A method absent
from a policy entry is denied. Review-case lifecycle actor and reviewer fields
are overwritten with the validated OIDC subject, so request-body impersonation
cannot change audit attribution.

Customer resource access requires a server-side `AURORA_CUSTOMER_ACCOUNT_BINDINGS`
mapping keyed by the verified OIDC `sub`. The backend does not use a client
request field or arbitrary token `account_ids` claim as proof of ownership. A
customer without an established server-side binding receives no resources and
receives 403 for direct resource access. Admin access is separately MFA-gated
and is the only staff role that can bypass customer ownership for operational
support.

Legacy `/api/auth/*` endpoints are not an authentication bypass when IAM is
enabled. They remain available only for the documented local prototype mode
with IAM disabled. The middleware is deny-by-default for unlisted API paths.

The implemented MFA gate consumes only Keycloak-issued authentication-method
evidence (`amr`). A client-provided `mfa`, `auth_level`, or actor field cannot
satisfy it. Real Keycloak TOTP enrollment and browser enforcement remain a
validation item until the Docker-backed Phase 05-B integration job is run.

Residual limitations: TLS, production IdP hardening, refresh-token rotation,
and a complete per-resource customer-to-subject mapping are outside this
local phase and are not production certification.

## Reproduction

```sh
export AURORA_KEYCLOAK_ADMIN_USERNAME="kc-admin-$RANDOM"
export AURORA_KEYCLOAK_ADMIN_PASSWORD="$(openssl rand -hex 24)"
docker compose -p aurora-iam-local -f compose.iam.yaml up -d --wait --wait-timeout 180 keycloak backend-iam
curl --fail --retry 30 --retry-delay 2 http://127.0.0.1:8180/realms/aurora/.well-known/openid-configuration
python3 infra/iam/verify_oidc.py
curl --fail --silent --output /dev/null --write-out '%{http_code}\n' http://127.0.0.1:8181/api/admin/demo/status
docker compose -p aurora-iam-local -f compose.iam.yaml down --volumes --remove-orphans
```

The expected unauthenticated admin status is 401. The integration script
prints only pass/fail evidence and synthetic user identifiers; credentials and
the identity-provider volume are ephemeral.
