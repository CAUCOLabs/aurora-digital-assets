# Continuous Integration Architecture

## Scope

Aurora Digital Assets implements an automated continuous integration
pipeline using GitHub Actions.

The pipeline validates application code, dependencies, container images,
Docker Compose deployment and Kubernetes deployment.

The infrastructure validation is real. The banking, digital asset,
compliance and application-level infrastructure security scenarios
remain simulated.

This pipeline implements CI, not continuous deployment to production.

## Architecture

    GitHub Actions
        |
        +-- Backend validation
        |     Python / unittest / pip-audit
        |
        +-- Frontend validation
              TypeScript / ESLint / Vite / npm audit
        |
        Both validation jobs must succeed
        |
        Docker integration
        |
        +-- Container image builds
        +-- Trivy vulnerability assessment
        +-- Critical vulnerability security gate
        +-- Security report artifacts
        +-- Docker Compose deployment
        +-- HTTP and non-root execution checks
        +-- Database persistence verification
        |
        Ephemeral Kubernetes cluster
        |
        +-- Pinned Kind and kubectl tooling
        +-- DNS and storage provisioner readiness
        +-- Load previously built container images
        +-- Kustomize and server-side validation
        +-- Application deployment
        +-- HTTP connectivity verification
        +-- Pod Security Admission enforcement
        +-- Database persistence verification
        |
        Diagnostics and resource cleanup

## Workflow Configuration

Workflow:

    .github/workflows/ci.yml

| Configuration | Value |
|---|---|
| Workflow name | Aurora CI |
| Runner | Ubuntu 24.04 |
| Validated architecture | Linux AMD64 |
| Push branches | main, feature/** |
| Pull request target | main |
| Manual execution | workflow_dispatch |
| Repository permissions | contents: read |
| Concurrent runs | Previous run cancelled for the same workflow/ref |
| Backend timeout | 10 minutes |
| Frontend timeout | 10 minutes |
| Integration timeout | 20 minutes |

Backend and frontend validation run independently and in parallel.

The integration job requires both validation jobs to succeed.

Direct GitHub Actions references are pinned to commit SHAs.
Repository checkout does not persist Git credentials.

## Validated Toolchain

| Component | Version |
|---|---|
| Python | 3.12 |
| Python version observed in CI | 3.12.16 |
| pip | 26.3.1 |
| pip-audit | 2.10.1 |
| Node.js | 26.8.1 |
| npm | 11.19.0 |
| Trivy | 0.77.0 |
| Kind | 0.33.0 |
| Kubernetes server | 1.37.0 |
| kubectl | 1.37.4 |
| Kustomize | 5.8.1 |
| Backend image | aurora-backend:0.1.2-local |
| Frontend image | aurora-frontend:0.1.1-local |

Kind and kubectl binaries are verified against pinned SHA-256 checksums.

The Kubernetes node image is pinned to an OCI image digest.

Python uses the 3.12 release series rather than an exact patch version.
Runner-provided Docker tooling and operating system packages can change.

## Backend Validation

The backend job installs dependencies from:

    backend/requirements.lock.txt

Validation includes:

- Dependency consistency using pip check.
- Execution of 204 unittest tests.
- Temporary database storage.
- Dependency vulnerability assessment using pip-audit.
- Strict audit execution in an isolated virtual environment.

The dependency audit evaluates the application requirements lock file.

The audit does not replace operating system or container image scanning.

## Frontend Validation

The frontend job uses the committed package-lock.json.

Validation includes:

- Dependency installation using npm ci --ignore-scripts.
- ESLint validation.
- TypeScript compilation and Vite production build.
- npm audit with a low-severity failure threshold.

The audit includes development dependencies.

Browser-based functional testing and accessibility testing are not
currently included in this workflow.

## Container Integration

The integration job builds both application images using Docker Compose.

Container validation includes:

- Compose configuration validation.
- Container vulnerability assessment.
- Isolated SQLite storage.
- Container health checks.
- HTTP connectivity through the Nginx reverse proxy.
- Backend execution as UID 10001.
- Frontend execution as UID 101.

The following endpoints are exercised:

    /healthz
    /api/health
    /api/accounts

The backend container is recreated during the persistence test.

A generated UUID is written into both SQLite databases before
container recreation.

The test verifies:

- A different container identity.
- Exact recovery of the stored UUID.
- SQLite integrity checks.
- Removal of temporary probe tables.
- Application connectivity after recreation.

The frontend is restarted to refresh backend name resolution
following container replacement.

## Container Security Policy

Trivy scans both application images before deployment.

The workflow evaluates vulnerability findings at all severity levels:

- CRITICAL
- HIGH
- MEDIUM
- LOW
- UNKNOWN

Unfixed vulnerabilities are not excluded.

The scanner produces JSON reports. A separate policy evaluation
step rejects the pipeline if either report contains critical findings.

High, medium, low and unknown findings remain visible but do not
independently block the container security gate.

Missing reports, invalid JSON and empty Results collections cause
the policy evaluation to fail.

The policy evaluator does not implement full report schema validation
or independent verification of the reported image identity.

### Recorded Vulnerability Assessment

Assessment date: 2026-12-16.

Reference execution:

https://github.com/CAUCOLabs/aurora-digital-assets/actions/runs/49742582095

| Severity | Backend | Frontend |
|---|---:|---:|
| Critical | 0 | 0 |
| High | 50 | 0 |
| Medium | 61 | 0 |
| Low | 69 | 0 |
| Unknown | 20 | 0 |
| Total findings | 200 | 0 |

The backend report contained 101 unique vulnerability identifiers.

Three findings indicated an available fixed version.
All three referenced setuptools 70.3.0.

The installed setuptools version in the hardened backend image
was previously verified as 84.1.0.

Docker Scout identified a reference to the older setuptools version
inside pip's bundled CycloneDX SBOM metadata during ARM64 assessment.

Trivy also reported the older version during AMD64 assessment.
Its precise source was not independently confirmed on AMD64.

The findings have not been suppressed or classified as confirmed
false positives.

These results represent a historical scanner snapshot, not a
permanent security guarantee.

Docker Scout ARM64 results and Trivy AMD64 results are not directly
comparable because their scanners, architectures, vulnerability
databases and severity classifications differ.

### Security Gate Validation

The policy evaluator was tested locally using five synthetic cases:

| Test case | Expected result | Observed result |
|---|---|---|
| No findings | Accept | PASS |
| High-severity finding | Accept | PASS |
| Critical finding | Reject | PASS |
| Empty Results collection | Reject | PASS |
| Missing report | Reject | PASS |

A deliberately failing security gate has not been exercised remotely.

### Security Artifacts

Artifact name:

    container-security-reports

Files:

    backend-trivy.json
    frontend-trivy.json

Retention: 30 days.

Artifact upload is configured to run unless the workflow is cancelled,
including after a failed security gate.

Successful artifact upload and download have been verified.
Artifact upload following a deliberately failed gate remains untested.

The repository is public. Reports must not contain confidential
customer data or production credentials.

## Kubernetes Integration

The workflow creates an ephemeral Kind cluster named aurora-ci.

The cluster is created after successful Docker integration checks.

The workflow waits for:

- Kubernetes node readiness.
- CoreDNS deployment readiness.
- Local-path storage provisioner readiness.

The previously built and scanned application images are loaded
directly into the Kind cluster.

No external container registry is required.

Kubernetes resources are deployed from:

    infra/kubernetes/kustomization.yaml

Validation includes:

- Namespace creation.
- Server-side dry-run validation.
- Declarative deployment using Kustomize.
- Backend and frontend rollout completion.
- Persistent Volume Claim binding.
- Non-root execution in both application pods.

### HTTP Connectivity

A temporary port-forward exposes the frontend Service on:

    http://127.0.0.1:18080

The workflow checks frontend health and API connectivity through Nginx.

Both API responses must return HTTP 200 and valid, non-empty JSON.

The health request includes connection retries to accommodate
port-forward startup.

The port-forward process is terminated when the test step exits.

These checks do not constitute full API contract or browser testing.

### Pod Security Admission

The aurora namespace enforces the Restricted v1.37 security profile.

A negative server-side dry-run test attempts to create a privileged
container running as root.

The workflow requires rejection by Pod Security Admission.

The observed rejection identified:

- Privileged container execution.
- Missing privilege escalation restrictions.
- Unrestricted Linux capabilities.
- Missing non-root enforcement.
- Root user execution.
- Missing seccomp profile.

No privileged test pod is actually created.

### Database Persistence

A generated UUID is inserted into both SQLite databases:

    /app/data/aurora.db
    /app/data/aurora_demo.db

The backend Deployment is restarted.

The workflow verifies:

- A different backend pod UID.
- An unchanged PVC UID.
- An unchanged bound PersistentVolume name.
- Exact recovery of the stored UUID in both databases.
- Successful SQLite integrity checks.
- Removal of temporary probe tables.
- Restored API connectivity through the frontend.

The backend uses a single replica with the Recreate strategy.

This test demonstrates persistence across pod replacement,
not uninterrupted service or recovery after node loss.

## Diagnostics and Cleanup

The workflow collects Kubernetes node, pod and event information.

Docker Compose status and recent container logs are also collected.

Cleanup steps are configured with always() conditions.

The ephemeral Kubernetes cluster, Compose containers and isolated
CI storage volume are removed at the end of the integration job.

The workflow uses explicit Kubernetes contexts to target the
ephemeral CI cluster.

These cleanup operations are intended for isolated GitHub-hosted
runners, not existing local or production environments.

## Validation Evidence

Validation date: 2026-12-16.

Validated implementation commit:

    80ac5d4

Complete successful execution:

https://github.com/CAUCOLabs/aurora-digital-assets/actions/runs/49759279304

| Job | Result | Duration |
|---|---|---|
| Backend validation | PASS | 25 seconds |
| Frontend validation | PASS | 36 seconds |
| Docker and Kubernetes integration | PASS | 136 seconds |

Additional verification evidence:

| Validation | GitHub Actions run |
|---|---|
| Backend tests and dependency audit | 49734864977 |
| Frontend validation | 49735216038 |
| Docker integration | 49735703333 |
| Critical vulnerability gate | 49742582095 |
| Security artifact upload/download | 49751415465 |
| Docker database persistence | 49753199981 |
| Ephemeral Kubernetes cluster | 49754263505 |
| Kubernetes deployment | 49755047762 |
| Kubernetes HTTP connectivity | 49756696287 |
| Kubernetes security enforcement | 49757497670 |
| Kubernetes database persistence | 49759279304 |

All three jobs completed successfully in the final recorded execution.

## Local Workflow Validation

From the repository root:

    actionlint .github/workflows/ci.yml
    git diff --check

These commands validate workflow syntax and whitespace consistency.

They do not execute the GitHub Actions pipeline locally.

To inspect recent remote executions:

    gh run list --branch feature/aurora-ci --limit 5

To inspect the final recorded integration run:

    gh run view 49759279304

## Known Limitations

The current pipeline does not implement:

- Continuous deployment to production.
- Managed cloud Kubernetes deployment.
- External container registry publishing.
- Container image signing or provenance enforcement.
- Production runtime security monitoring.
- A blocking policy for high-severity container findings.
- Full security report schema validation.
- Full browser-based end-to-end testing.
- Automated accessibility testing.
- Production authentication and authorization.
- Production database migrations.
- High availability or multi-node storage recovery.
- Production observability.

The workflow has been validated remotely on Linux AMD64.
Docker and Kubernetes deployments have also been validated
locally on ARM64 in separate assessments.

Successful CI execution does not establish regulatory compliance,
production readiness or the absence of security vulnerabilities.

## Related Documentation

- [Docker Deployment Architecture](docker-deployment.md)
- [Kubernetes Deployment Architecture](kubernetes-deployment.md)

## PostgreSQL Integration Job

The `postgresql` GitHub Actions job complements the existing SQLite
validation without changing the default path. It:

- generates ephemeral credentials outside Git;
- builds the Alpine backend, migration image, PostgreSQL image and
  frontend image for Linux AMD64;
- scans the backend and PostgreSQL images with Trivy 0.77.0 across
  all severities and blocks on critical findings;
- uploads both JSON reports as workflow artifacts;
- starts `compose.postgresql.yaml` and waits for the migration job;
- runs the complete 342-test suite with SQLite tests retaining their
  default backend and PostgreSQL tests selecting PostgreSQL explicitly;
- verifies authentication, persistence after PostgreSQL restart and
  that the backend cannot read the administrative secret;
- creates a separate kind cluster, loads all four images, creates
  runtime Secrets and deploys `infra/kubernetes/postgresql`;
- waits for the migration Job and both application rollouts, then
  verifies HTTP access through the frontend Service.

The workflow does not publish images, use cloud services, delete
developer volumes or suppress vulnerability findings. Residual
non-critical image findings remain visible in the uploaded reports.
