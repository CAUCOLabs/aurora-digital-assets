variable "postgresql_server_name" {
  type        = string
  description = "Globally unique PostgreSQL server name."
}

variable "postgresql_admin_password" {
  type        = string
  sensitive   = true
  ephemeral   = true
  description = "PostgreSQL administrator password."
}

resource "azurerm_postgresql_flexible_server" "aurora" {
  name                = var.postgresql_server_name
  resource_group_name = azurerm_resource_group.aurora.name
  location            = azurerm_resource_group.aurora.location

  version    = "17"
  sku_name   = var.postgresql_sku
  storage_mb = 32768

  administrator_login               = "aurora_admin"
  administrator_password_wo         = var.postgresql_admin_password
  administrator_password_wo_version = 1

  delegated_subnet_id           = azurerm_subnet.postgresql.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgresql.id
  public_network_access_enabled = false

  backup_retention_days        = 14
  geo_redundant_backup_enabled = false
  auto_grow_enabled            = true

  authentication {
    active_directory_auth_enabled = false
    password_auth_enabled         = true
  }

  depends_on = [
    azurerm_private_dns_zone_virtual_network_link.postgresql
  ]
}
