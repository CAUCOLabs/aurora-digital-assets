resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-private-endpoints"
  resource_group_name  = azurerm_resource_group.aurora.name
  virtual_network_name = azurerm_virtual_network.aurora.name
  address_prefixes     = ["10.40.17.0/24"]
}

locals {
  private_services = {
    acr = {
      resource_id = azurerm_container_registry.aurora.id
      subresource = "registry"
      dns_zone    = "privatelink.azurecr.io"
    }
    keyvault = {
      resource_id = azurerm_key_vault.aurora.id
      subresource = "vault"
      dns_zone    = "privatelink.vaultcore.azure.net"
    }
  }
}

resource "azurerm_private_dns_zone" "services" {
  for_each = local.private_services

  name                = each.value.dns_zone
  resource_group_name = azurerm_resource_group.aurora.name
}

resource "azurerm_private_dns_zone_virtual_network_link" "services" {
  for_each = local.private_services

  name                 = "aurora-${each.key}-dns-link"
  private_dns_zone_id  = azurerm_private_dns_zone.services[each.key].id
  virtual_network_id   = azurerm_virtual_network.aurora.id
  registration_enabled = false
}

resource "azurerm_private_endpoint" "services" {
  for_each = local.private_services

  name                = "pe-aurora-${each.key}"
  location            = azurerm_resource_group.aurora.location
  resource_group_name = azurerm_resource_group.aurora.name
  subnet_id           = azurerm_subnet.private_endpoints.id

  private_service_connection {
    name                           = "psc-aurora-${each.key}"
    private_connection_resource_id = each.value.resource_id
    subresource_names              = [each.value.subresource]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.services[each.key].id]
  }
}
