variable "prefix" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{3,8}$", var.prefix))
    error_message = "Use a globally unique 4-9 character pilot prefix."
  }
}
variable "domains" {
  type = set(string)
  validation {
    condition     = length(var.domains) > 0 && alltrue([for d in var.domains : can(regex("^[a-z][a-z0-9]{1,11}$", d))])
    error_message = "Use short lowercase domain names."
  }
}
variable "network" {
  type = object({
    vnet_id         = string
    endpoint_subnet = string
    app_subnet      = string
    dns_group       = string
  })
}
locals {
  prefix = "${var.prefix}-pilot"
  dns = {
    dfs               = "privatelink.dfs.core.windows.net"
    blob              = "privatelink.blob.core.windows.net"
    databricks_ui_api = "privatelink.azuredatabricks.net"
  }
  endpoints = { for pair in setproduct(var.domains, keys(local.dns)) : "${pair[0]}-${pair[1]}" => { domain = pair[0], kind = pair[1] } }
}
resource "azurerm_resource_group" "pilot" {
  name     = local.prefix
  location = "canadacentral"
  tags     = { environment = "pilot", workload = "cortex" }
}
resource "azurerm_storage_account" "domain" {
  for_each                         = var.domains
  name                             = "${var.prefix}${each.key}dl"
  location                         = azurerm_resource_group.pilot.location
  resource_group_name              = azurerm_resource_group.pilot.name
  account_tier                     = "Standard"
  account_replication_type         = "LRS"
  is_hns_enabled                   = true
  public_network_access_enabled    = false
  allow_nested_items_to_be_public  = false
  shared_access_key_enabled        = false
  default_to_oauth_authentication  = true
  local_user_enabled               = false
  min_tls_version                  = "TLS1_2"
  cross_tenant_replication_enabled = false
}
resource "azurerm_databricks_access_connector" "domain" {
  for_each            = var.domains
  name                = "${local.prefix}-${each.key}"
  location            = azurerm_resource_group.pilot.location
  resource_group_name = azurerm_resource_group.pilot.name
  identity { type = "SystemAssigned" }
}
resource "azurerm_role_assignment" "domain" {
  for_each             = var.domains
  scope                = azurerm_storage_account.domain[each.key].id
  principal_id         = azurerm_databricks_access_connector.domain[each.key].identity[0].principal_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_type       = "ServicePrincipal"
}
resource "azurerm_databricks_workspace" "domain" {
  for_each                              = var.domains
  name                                  = "${local.prefix}-${each.key}"
  location                              = azurerm_resource_group.pilot.location
  resource_group_name                   = azurerm_resource_group.pilot.name
  sku                                   = "premium"
  public_network_access_enabled         = false
  network_security_group_rules_required = "NoAzureDatabricksRules"
  custom_parameters {
    no_public_ip                                         = true
    virtual_network_id                                   = var.network.vnet_id
    public_subnet_name                                   = "${each.key}-host"
    private_subnet_name                                  = "${each.key}-container"
    public_subnet_network_security_group_association_id  = "${var.network.vnet_id}/subnets/${each.key}-host"
    private_subnet_network_security_group_association_id = "${var.network.vnet_id}/subnets/${each.key}-container"
  }
}
data "azurerm_private_dns_zone" "existing" {
  for_each            = local.dns
  name                = each.value
  resource_group_name = var.network.dns_group
}
resource "azurerm_private_endpoint" "domain" {
  for_each            = local.endpoints
  name                = "${local.prefix}-${replace(each.key, "_", "-")}"
  location            = azurerm_resource_group.pilot.location
  resource_group_name = azurerm_resource_group.pilot.name
  subnet_id           = "${var.network.vnet_id}/subnets/${var.network.endpoint_subnet}"
  private_service_connection {
    name                           = replace(each.key, "_", "-")
    private_connection_resource_id = each.value.kind == "databricks_ui_api" ? azurerm_databricks_workspace.domain[each.value.domain].id : azurerm_storage_account.domain[each.value.domain].id
    subresource_names              = [each.value.kind]
    is_manual_connection           = false
  }
  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [data.azurerm_private_dns_zone.existing[each.value.kind].id]
  }
}
output "workspaces" {
  value = { for d, w in azurerm_databricks_workspace.domain : d => { host = w.workspace_url, connector = azurerm_databricks_access_connector.domain[d].id, storage = azurerm_storage_account.domain[d].name } }
}
