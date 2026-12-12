mock_provider "azurerm" {
  mock_data "azurerm_private_dns_zone" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/pilot/providers/Microsoft.Network/privateDnsZones/test.local" }
  }
}
variables {
  prefix = "cxtest7"
  network = {
    vnet_id         = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/pilot/providers/Microsoft.Network/virtualNetworks/hub"
    endpoint_subnet = "endpoints"
    app_subnet      = "apps"
    dns_group       = "pilot"
  }
  domains = ["finance", "sales"]
}
run "closed_domains" {
  command = plan
  assert {
    condition     = length(azurerm_storage_account.domain) == 2 && alltrue([for s in azurerm_storage_account.domain : s.is_hns_enabled && !s.public_network_access_enabled && !s.shared_access_key_enabled])
    error_message = "Each domain requires private ADLS with Entra authentication."
  }
  assert {
    condition     = length(azurerm_databricks_workspace.domain) == 2 && alltrue([for w in azurerm_databricks_workspace.domain : w.sku == "premium" && !w.public_network_access_enabled])
    error_message = "Domain workspaces must be private."
  }
}

run "private_app" {
  command = plan
  assert {
    condition     = azurerm_container_app_environment.runtime.internal_load_balancer_enabled && azurerm_container_app_environment.runtime.public_network_access == "Disabled"
    error_message = "Application environment must be internal."
  }
}
