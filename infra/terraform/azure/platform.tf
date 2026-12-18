variable "container_registry_name" {
  type        = string
  description = "Globally unique Azure Container Registry name."
}

variable "key_vault_name" {
  type        = string
  description = "Globally unique Azure Key Vault name."
}

variable "tenant_id" {
  type        = string
  description = "Microsoft Entra tenant ID."
}

resource "azurerm_user_assigned_identity" "aks" {
  name                = "id-aurora-aks-${var.environment}"
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location
}

resource "azurerm_user_assigned_identity" "kubelet" {
  name                = "id-aurora-kubelet-${var.environment}"
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location
}

resource "azurerm_container_registry" "aurora" {
  name                = var.container_registry_name
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location

  sku                           = "Premium"
  admin_enabled                 = false
  anonymous_pull_enabled        = false
  public_network_access_enabled = false
}

resource "azurerm_key_vault" "aurora" {
  name                = var.key_vault_name
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location
  tenant_id           = var.tenant_id

  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  purge_protection_enabled      = true
  soft_delete_retention_days    = 90
  public_network_access_enabled = false

  network_acls {
    bypass         = "None"
    default_action = "Deny"
  }
}

resource "azurerm_log_analytics_workspace" "aurora" {
  name                = "law-aurora-${var.environment}"
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location

  sku               = "PerGB2018"
  retention_in_days = 30
  daily_quota_gb    = 1
}

resource "azurerm_postgresql_flexible_server_database" "aurora" {
  name      = "aurora"
  server_id = azurerm_postgresql_flexible_server.aurora.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}
