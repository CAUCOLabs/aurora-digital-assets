# Security Engineering and Vulnerability Management

This document records the phase 04 security baseline for the local Aurora
prototype. It is an evidence-oriented engineering baseline, not a penetration
test, production certification, regulatory assessment, or claim of production
readiness.

## Scope and trust boundaries

```text
Browser / synthetic DAST client
        │ HTTP :8080 (frontend Nginx)
        │ same-origin /api proxy
        ▼
Frontend container ───── internal HTTP ───── Backend container
                                               │
                         SQLite local file or │ private PostgreSQL network
                                               ▼
                                   Prototype persistence and audit evidence
```

Assets are customer-like demo records, simulated sessions and challenges,
transaction/review decisions, audit events and evidence packages, database
files, credentials/configuration, container images, dependency lockfiles and
CI artifacts. Actors are an anonymous HTTP client, a simulated customer,
prototype staff/admin user, a malicious user, a compromised dependency or
container, and a CI/repository maintainer. Entry points include the frontend
HTTP listener, the `/api` proxy, FastAPI routes, login/mobile approval,
administrative demo routes, and CI/build inputs.

The frontend-to-backend boundary is trusted only for routing, not identity.
The backend-to-database boundary is private network/file access. CI is a
separate trust boundary with repository contents, build credentials and
artifact publication. The prototype contains no real customer data, payment
execution, custody provider or external banking integration.

## STRIDE threat register

| ID | STRIDE / asset | Threat and classification | Severity | Existing controls | Missing control / status |
|---|---|---|---|---|---|
| T01 | Spoofing / sessions | A caller can submit a simulated bank login and mobile approval flow; session identifiers are returned as bearer-like values. | High, confirmed prototype gap | Login challenge, expiry, logout, deterministic tests | Real identity provider, MFA, secure cookie/token policy and session binding deferred to phase 05. Documented, not remediated in this phase. |
| T02 | Elevation / admin data | `/api/admin/demo/*` has no authentication or authorization. | High, confirmed by route inspection and local DAST | Endpoint is explicitly demo-only; local synthetic data | RBAC and administrative authorization deferred to phase 05. Local-only exposure must be maintained. |
| T03 | Tampering / transactions | Client-controlled request fields could influence simulated decisions if service validation is incomplete. | High, theoretical pending endpoint-specific review | Pydantic schemas, deterministic service decisions, audit/evidence tests | Expand negative authorization and transaction-integrity tests in phases 05/06. |
| T04 | Repudiation / audit evidence | SQLite or PostgreSQL local stores can be modified by a process with database/file access. | Medium, confirmed architectural limitation | Audit service, evidence packages, persistence tests, PostgreSQL roles | Append-only/WORM storage, signing and operational access controls are future work. |
| T05 | Information disclosure / errors | API or proxy could disclose framework/server details or permissive browser capabilities. | Medium, confirmed header gap; remediated | `server_tokens off`; structured responses | Security headers now added to backend and Nginx; DAST regression asserts them. |
| T06 | Denial of service / HTTP | No production rate limiting, quotas, WAF or workload isolation. | Medium, theoretical local prototype risk | Bounded local containers and health checks | Production edge controls deferred; no external active testing. |
| T07 | Spoofing/tampering / database | Exposed or weak database credentials could permit direct data access. | High, theoretical outside local deployment | SCRAM, file-based ephemeral credentials, private networks, non-root images, pinned image | TLS, secret manager and segmentation deferred to phase 06. |
| T08 | Supply chain / build | Dependency, base-image or action compromise could enter builds. | High, confirmed residual risk | Lockfiles, pip/npm audits, pinned base image digests, Trivy and SBOM artifacts, immutable action SHAs where available | Provenance/signing and dependency policy enforcement remain future work. |
| T09 | CI artifact disclosure | Reports could accidentally contain secrets or sensitive local data. | Medium, theoretical | Synthetic data, redacted secret scanner output, temporary reports, artifact retention | Formal artifact classification and signed attestations remain future work. |

Severity is prioritization, not exploitability proof. “Confirmed” means the
behavior is directly observable in this repository or local deployment;
“theoretical” means a plausible risk requiring additional conditions or
production architecture. No confirmed critical vulnerability is accepted by
the phase 04 gates.

## Reproduction and gates

The dedicated workflow `.github/workflows/security-hardening.yml` runs:

- Bandit `1.8.6` against Python application code and the existing pinned ESLint
  plus npm audit checks for TypeScript dependencies.
- Gitleaks `8.24.2` against the working tree and relevant Git history with
  redacted output. Three initial matches were validated as non-secret audit
  and control identifiers; `gitleaks.toml` allows only those exact identifier
  namespaces in the two known source files.
- Trivy `0.77.0` filesystem and image scans, including CycloneDX SBOMs for the
  backend, frontend and PostgreSQL images.
- OWASP ZAP `2.16.1` baseline scanning only an isolated local deployment,
  with machine-readable JSON/HTML artifacts and targeted header/admin checks.

Run the application checks locally with the existing project commands. The
DAST and image/SBOM jobs require Docker. Reports are CI artifacts and are not
committed.

Security gates fail on confirmed critical findings, malformed SBOMs, secret
scanner matches, failed targeted assertions, or failed existing regression
checks. High/medium/low findings are reviewed and tracked here rather than
blanket-suppressed. Scanner findings without a reachable runtime path remain
classified as uncertain until validated.

## Deferred boundaries

Phase 04 does not implement OAuth2/OIDC, MFA, RBAC, secure production session
cookies, TLS termination, network segmentation, rate limiting, WAF controls,
immutable audit storage, key management, image signing, cloud identity, or
production monitoring. Those controls belong to later phases and must not be
implied by this local baseline.
