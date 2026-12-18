# Azure Infrastructure as Code

## Status

Locally validated infrastructure blueprint.
No Azure resources have been deployed.

## Toolchain

- Terraform 1.17.3
- AzureRM 5.16.0
- Provider checksums locked for macOS ARM64,
  Linux AMD64 and Linux ARM64.

## Infrastructure

- Azure Resource Group and Virtual Network.
- Dedicated AKS, PostgreSQL and Private Endpoint subnets.
- Private AKS cluster with managed identities,
  Azure RBAC, OIDC and workload identity.
- PostgreSQL Flexible Server 17 with private networking
  and 14-day backup retention.
- Premium Azure Container Registry.
- Key Vault with RBAC and purge protection.
- Private Endpoints and Private DNS.
- Log Analytics workspace.

## Verification

- Terraform formatting: PASS.
- Terraform validation: PASS.
- Mock infrastructure tests: 11/11 PASS.
- GitHub Actions workflow lint: PASS.

## Reproduction

From infra/terraform/azure:

    terraform init -backend=false -input=false -lockfile=readonly
    terraform fmt -check -recursive
    terraform validate
    terraform test

Tests use mocked providers and synthetic credentials.
No Azure subscription is required.

## Limitations

- No actual Azure deployment or connectivity testing.
- Region availability, quotas and costs remain unverified.
- Remote state management is not configured.
- High availability and disaster recovery remain pending.
- Private cluster administrative access requires configuration.
- Application workload identity and secret integration remain pending.
- Existing Kubernetes manifests require Azure adaptation.
- Managed PostgreSQL provisioning requires compatibility testing.
- Subnet separation alone does not guarantee traffic isolation.
- CI action references are not pinned to immutable commit SHAs.
- This blueprint does not establish production readiness
  or regulatory compliance.
