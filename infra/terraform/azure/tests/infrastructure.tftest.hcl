mock_provider "azurerm" {}

variables {
  postgresql_server_name    = "aurora-dev-mock-test"
  postgresql_admin_password = "MockOnly-Test-2026!"
  container_registry_name   = "auroradevmocktest"
  key_vault_name            = "kv-aurora-dev-mock"
  tenant_id                 = "00000000-0000-0000-0000-000000000001"
}

run "validate_resource_group" {
  command = plan

  assert {
    condition     = azurerm_resource_group.aurora.name == "rg-aurora-dev"
    error_message = "Unexpected resource group name."
  }

  assert {
    condition     = azurerm_resource_group.aurora.location == "North Europe"
    error_message = "Unexpected Azure region."
  }
}

run "validate_network_segmentation" {
  command = plan

  assert {
    condition = (
      toset(azurerm_subnet.aks.address_prefixes) == toset(["10.40.0.0/20"]) &&
      toset(azurerm_subnet.postgresql.address_prefixes) == toset(["10.40.16.0/24"]) &&
      toset(azurerm_subnet.private_endpoints.address_prefixes) == toset(["10.40.17.0/24"])
    )
    error_message = "Unexpected subnet configuration."
  }
}

run "validate_postgresql_security" {
  command = plan

  assert {
    condition     = !azurerm_postgresql_flexible_server.aurora.public_network_access_enabled
    error_message = "PostgreSQL must not expose public network access."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.aurora.version == "17"
    error_message = "PostgreSQL 17 is required."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.aurora.backup_retention_days >= 14
    error_message = "Insufficient backup retention."
  }
}

run "validate_registry_security" {
  command = plan

  assert {
    condition = (
      !azurerm_container_registry.aurora.admin_enabled &&
      !azurerm_container_registry.aurora.anonymous_pull_enabled &&
      !azurerm_container_registry.aurora.public_network_access_enabled
    )
    error_message = "Container Registry security requirements violated."
  }
}

run "validate_key_vault_security" {
  command = plan

  assert {
    condition = (
      azurerm_key_vault.aurora.rbac_authorization_enabled &&
      azurerm_key_vault.aurora.purge_protection_enabled &&
      !azurerm_key_vault.aurora.public_network_access_enabled
    )
    error_message = "Key Vault security requirements violated."
  }
}

run "validate_aks_security" {
  command = plan

  assert {
    condition = (
      azurerm_kubernetes_cluster.aurora.private_cluster_enabled &&
      !azurerm_kubernetes_cluster.aurora.private_cluster_public_fqdn_enabled &&
      azurerm_kubernetes_cluster.aurora.local_account_disabled &&
      azurerm_kubernetes_cluster.aurora.role_based_access_control_enabled &&
      azurerm_kubernetes_cluster.aurora.workload_identity_enabled &&
      azurerm_kubernetes_cluster.aurora.oidc_issuer_enabled &&
      !azurerm_kubernetes_cluster.aurora.run_command_enabled
    )
    error_message = "AKS security requirements violated."
  }
}

run "validate_private_endpoints" {
  command = plan

  assert {
    condition = (
      length(azurerm_private_endpoint.services) == 2 &&
      contains(keys(azurerm_private_endpoint.services), "acr") &&
      contains(keys(azurerm_private_endpoint.services), "keyvault")
    )
    error_message = "Required private endpoints are missing."
  }
}

run "reject_invalid_environment" {
  command = plan

  variables {
    environment = "invalid"
  }

  expect_failures = [
    var.environment
  ]
}

run "reject_single_node" {
  command = plan

  variables {
    aks_node_count = 1
  }

  expect_failures = [
    var.aks_node_count
  ]
}

run "reject_fractional_node_count" {
  command = plan

  variables {
    aks_node_count = 2.5
  }

  expect_failures = [
    var.aks_node_count
  ]
}

run "validate_alternative_environment" {
  command = plan

  variables {
    environment    = "staging"
    location       = "West Europe"
    aks_node_count = 3
  }

  assert {
    condition = (
      azurerm_resource_group.aurora.name == "rg-aurora-staging" &&
      azurerm_resource_group.aurora.location == "West Europe" &&
      azurerm_kubernetes_cluster.aurora.default_node_pool[0].node_count == 3
    )
    error_message = "Environment parameterization failed."
  }
}
