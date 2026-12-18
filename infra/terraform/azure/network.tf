resource "azurerm_resource_group" "aurora" {
  name     = "rg-aurora-${var.environment}"
  location = var.location
}

resource "azurerm_virtual_network" "aurora" {
  name                = "vnet-aurora-${var.environment}"
  location            = azurerm_resource_group.aurora.location
  resource_group_name = azurerm_resource_group.aurora.name
  address_space       = ["10.40.0.0/16"]
}

resource "azurerm_subnet" "aks" {
  name                 = "snet-aks"
  resource_group_name  = azurerm_resource_group.aurora.name
  virtual_network_name = azurerm_virtual_network.aurora.name
  address_prefixes     = ["10.40.0.0/20"]
}

resource "azurerm_subnet" "postgresql" {
  name                 = "snet-postgresql"
  resource_group_name  = azurerm_resource_group.aurora.name
  virtual_network_name = azurerm_virtual_network.aurora.name
  address_prefixes     = ["10.40.16.0/24"]

  delegation {
    name = "postgresql"

    service_delegation {
      name = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = [
        "Microsoft.Network/virtualNetworks/subnets/join/action"
      ]
    }
  }
}

resource "azurerm_private_dns_zone" "postgresql" {
  name                = "aurora.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.aurora.name
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgresql" {
  name                 = "aurora-postgresql-dns-link"
  private_dns_zone_id  = azurerm_private_dns_zone.postgresql.id
  virtual_network_id   = azurerm_virtual_network.aurora.id
  registration_enabled = false
}
