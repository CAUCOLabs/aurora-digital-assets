# Kubernetes Deployment Architecture

## Scope

Aurora Digital Assets supports a real local Kubernetes deployment
using Kind and Kustomize.

The application remains a simulated banking and digital asset
prototype. The Kubernetes infrastructure is real, but the
application's infrastructure security scenarios remain simulated.

## Architecture

    Browser (127.0.0.1:8080)
        |
    kubectl port-forward
        |
    Frontend Pod (selected through frontend Service)
        |
    React / Nginx
        |
    Backend Service (ClusterIP:8000)
        |
    FastAPI Backend Deployment
        |
    Persistent Volume Claim (1 GiB)
        |
    SQLite databases

The frontend and backend run in the dedicated aurora namespace.
Neither Service is exposed externally.

## Validated Environment

| Component | Version |
|---|---|
| Host architecture | Apple Silicon ARM64 |
| Docker Engine | 28.3.2 |
| Kind | 0.33.0 |
| Kubernetes server | 1.37.0 |
| kubectl | 1.37.4 |
| Kustomize | 5.8.1 |
| Backend image | aurora-backend:0.1.2-local |
| Frontend image | aurora-frontend:0.1.1-local |
| Nginx | 1.31.7 |
| Python | 3.12.16 |

Validation date: 2026-12-16.

## Kubernetes Resources

| Resource | Name |
|---|---|
| Namespace | aurora |
| Backend Deployment | aurora-backend |
| Frontend Deployment | aurora-frontend |
| Backend Service | backend |
| Frontend Service | frontend |
| Persistent Volume Claim | aurora-backend-data |
| StorageClass | standard |

All resources are managed through:

    infra/kubernetes/kustomization.yaml

The backend uses a single replica and the Recreate deployment
strategy to avoid overlapping backend instances sharing SQLite.

## Local Deployment

Prerequisites:

- Docker Engine
- Docker Compose
- Kind
- kubectl compatible with Kubernetes 1.37

Build the local container images:

    docker compose build

Stop the Compose deployment if it is running:

    docker compose stop

Create the local Kubernetes cluster:

    kind create cluster --name aurora-local \
      --image kindest/node:v1.37.0 --wait 180s

Load the local images:

    kind load docker-image \
      aurora-backend:0.1.2-local \
      aurora-frontend:0.1.1-local \
      --name aurora-local

Validate the manifests locally:

    kubectl kustomize infra/kubernetes

Apply the namespace first:

    kubectl --context kind-aurora-local apply \
      -f infra/kubernetes/namespace.yaml

Validate the remaining resources against the API server:

    kubectl --context kind-aurora-local apply \
      --dry-run=server -k infra/kubernetes

Deploy the application:

    kubectl --context kind-aurora-local apply \
      -k infra/kubernetes

Wait for both deployments:

    kubectl --context kind-aurora-local -n aurora \
      rollout status deployment/aurora-backend --timeout=120s

    kubectl --context kind-aurora-local -n aurora \
      rollout status deployment/aurora-frontend --timeout=120s

Inspect the deployed resources:

    kubectl --context kind-aurora-local -n aurora \
      get deployments,pods,services,pvc

Access the application:

    kubectl --context kind-aurora-local -n aurora \
      port-forward --address 127.0.0.1 \
      service/frontend 8080:8080

Open http://127.0.0.1:8080 in a browser.

Health checks from a separate terminal:

    curl -fsS http://127.0.0.1:8080/healthz
    curl -fsS http://127.0.0.1:8080/api/health

## Container Security

Both deployments implement:

- Non-root execution.
- Explicit user and group identities.
- Disabled privilege escalation.
- All Linux capabilities dropped.
- RuntimeDefault seccomp profile.
- Disabled automatic service account token mounting.
- CPU and memory requests and limits.
- Startup, readiness and liveness probes.

The backend runs as UID/GID 10001.
The frontend runs as UID/GID 101.

Resource allocations are initial configuration values,
not production capacity recommendations.

## Pod Security Admission

The aurora namespace applies Kubernetes Pod Security Standards
at the Restricted level, pinned to version v1.37.

Configured admission modes:

- enforce
- audit
- warn

A server-side dry-run negative test deliberately requested
a privileged container running as UID 0.

The Kubernetes API server rejected the request with Forbidden,
identifying six Restricted policy violations.

This confirms admission enforcement for the tested configuration.
It does not establish comprehensive runtime security or
the availability of an API server audit log.

## Persistent Storage

The backend mounts a 1 GiB ReadWriteOnce PVC at /app/data.

The local-path provisioner provides node-local storage.
The Kubernetes PVC is independent of the Docker Compose volume.

Persistence was validated by:

- Writing or identifying a unique marker on the PVC.
- Recording the original pod UID.
- Restarting the backend Deployment.
- Confirming a different pod UID.
- Confirming that the original PVC remained Bound.
- Reading the identical persistence marker.
- Running SQLite integrity checks on both databases.
- Removing the test marker.

Both SQLite integrity checks returned ok.

The local-path provisioner creates the volume directory
with permissions 0777 and ownership root:root.

The database files were manually restricted to 0600,
with ownership 10001:10001.

A private directory with permissions 0700 was also
successfully tested without elevated privileges.

The parent directory remains world-writable.
Database file permissions do not prevent deletion or
replacement by another process with write access to
the parent directory.

The manual permission adjustment is not automatically
reproduced on a newly provisioned volume.

## Functional Validation

The following checks passed:

| Check | Result |
|---|---|
| Kind cluster initialization | PASS |
| Local container image loading | PASS |
| Backend Deployment rollout | PASS |
| Frontend Deployment rollout | PASS |
| Internal Service DNS resolution | PASS |
| Backend Service HTTP connectivity | PASS |
| Nginx reverse proxy to FastAPI | PASS |
| Non-root runtime identities | PASS |
| PVC binding | PASS |
| Persistence after pod replacement | PASS |
| SQLite database integrity | PASS |
| Browser application access | PASS |
| Simulated user authentication | PASS |
| Restricted admission negative test | PASS |
| Database permission restriction | PASS |
| Kustomize manifest generation | PASS |
| Server-side manifest validation | PASS |

An initial Service connection attempt returned Connection
Refused immediately after Service creation. Subsequent
diagnostic checks returned HTTP 200 without configuration
changes. The exact cause was not established.

## PostgreSQL Overlay

SQLite remains the default Kustomize deployment at
`infra/kubernetes`. PostgreSQL is an explicit alternative at
`infra/kubernetes/postgresql`.

The PostgreSQL overlay contains a non-root PostgreSQL 17 StatefulSet,
headless internal Service, PVC, migration Job and dedicated backend
and frontend resources. Credentials are created at deployment time
from `.secrets` and are not versioned. The backend receives only the
application DSN. Its init container waits until the migrated schema is
available, so the backend cannot become ready before migrations finish.

The PostgreSQL data directory uses `PGDATA` below the PVC mount and
`fsGroup` so the hardened UID 70 image works with kind's local-path
provisioner without a root init container. Secret volumes use group
read permissions for the non-root runtime identities.

Deployment procedure:

    ./infra/postgresql/generate-secrets.sh
    kind create cluster --name aurora-postgres-local --wait 180s
    kind load docker-image aurora-backend:0.2.0-alpine \
      aurora-migration:0.3.0-local aurora-postgres:17.12-local \
      aurora-frontend:0.1.1-local --name aurora-postgres-local
    kubectl --context kind-aurora-postgres-local apply \
      -f infra/kubernetes/postgresql/namespace.yaml
    kubectl --context kind-aurora-postgres-local -n aurora create secret generic \
      aurora-postgresql-admin --from-file=postgres-password=.secrets/postgres-password
    kubectl --context kind-aurora-postgres-local -n aurora create secret generic \
      aurora-postgresql-migration --from-file=dsn=.secrets/migration-dsn
    kubectl --context kind-aurora-postgres-local -n aurora create secret generic \
      aurora-postgresql-application --from-file=dsn=.secrets/application-dsn
    kubectl --context kind-aurora-postgres-local apply -k \
      infra/kubernetes/postgresql

The migration Job must complete before the backend rollout is
considered successful. Re-running a deployment requires deleting the
completed Job first because Kubernetes Jobs are immutable.

Validated locally on 2026-12-17:

- StatefulSet, PVC and internal services became ready;
- migration Job completed with three migrations;
- frontend proxy returned health and accounts responses;
- backend ran as UID 10001 and PostgreSQL as UID 70;
- administrative credentials were not mounted into the backend;
- PostgreSQL data survived a StatefulSet restart;
- Restricted Pod Security remained enabled.

## Current Limitations

- Local single-node ARM64 Kubernetes cluster only.
- No production or managed cloud Kubernetes deployment.
- No high availability or multi-node failover validation.
- SQLite remains the default engine; the PostgreSQL overlay is an
  explicit local alternative.
- Local-path storage is tied to the node lifecycle.
- The storage reclaim policy is Delete.
- PVC capacity is a storage request, not a verified disk quota.
- Database permission hardening is manual and partial.
- No verified network isolation through NetworkPolicy.
- No external Ingress, TLS or public endpoint.
- No production authentication or secrets management.
- No Kubernetes-specific automated vulnerability scanning.
- CI validates the PostgreSQL overlay in an ephemeral kind cluster;
  there is no production deployment pipeline.
- No production load or capacity testing.
- No Terraform or Azure infrastructure provisioning.
- No backup or disaster recovery validation.

Deleting the PVC, namespace or Kind cluster can destroy
persistent application data.

The deployment demonstrates practical local Kubernetes
orchestration and selected security controls. It is not
a production-ready banking infrastructure.
