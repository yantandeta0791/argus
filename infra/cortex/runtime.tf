variable "runtime" {
  description = "Optional approved image and user-assigned identity with registry pull and Key Vault secret read access."
  type = object({
    image            = string
    identity_id      = string
    config_secret_id = string
    credentials      = optional(map(string), {})
  })
  default = null
  validation {
    condition     = var.runtime == null ? true : can(regex("^[a-z0-9]+\\.azurecr\\.io/[-a-z0-9./]+@sha256:[a-f0-9]{64}$", var.runtime.image))
    error_message = "Use an immutable Azure Container Registry digest."
  }
}
resource "azurerm_log_analytics_workspace" "logs" {
  name                = "${local.prefix}-logs"
  location            = azurerm_resource_group.pilot.location
  resource_group_name = azurerm_resource_group.pilot.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}
resource "azurerm_container_app_environment" "runtime" {
  name                           = "${local.prefix}-apps"
  location                       = azurerm_resource_group.pilot.location
  resource_group_name            = azurerm_resource_group.pilot.name
  infrastructure_subnet_id       = "${var.network.vnet_id}/subnets/${var.network.app_subnet}"
  internal_load_balancer_enabled = true
  public_network_access          = "Disabled"
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.logs.id
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}
resource "azurerm_container_app" "api" {
  count                        = var.runtime == null ? 0 : 1
  name                         = "${local.prefix}-api"
  resource_group_name          = azurerm_resource_group.pilot.name
  container_app_environment_id = azurerm_container_app_environment.runtime.id
  revision_mode                = "Single"
  identity {
    type         = "UserAssigned"
    identity_ids = [var.runtime.identity_id]
  }
  registry {
    server   = split("/", var.runtime.image)[0]
    identity = var.runtime.identity_id
  }
  dynamic "secret" {
    for_each = merge(var.runtime.credentials, { CORTEX_CONFIG = var.runtime.config_secret_id })
    content {
      name                = replace(lower(secret.key), "_", "-")
      key_vault_secret_id = secret.value
      identity            = var.runtime.identity_id
    }
  }
  ingress {
    external_enabled           = true
    target_port                = 8766
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
  template {
    min_replicas = 1
    max_replicas = 1
    container {
      name   = "cortex"
      image  = var.runtime.image
      cpu    = 1
      memory = "2Gi"
      dynamic "env" {
        for_each = merge(var.runtime.credentials, { CORTEX_CONFIG = var.runtime.config_secret_id })
        content {
          name        = env.key
          secret_name = replace(lower(env.key), "_", "-")
        }
      }
    }
  }
}
output "app_dns" {
  value = { zone = azurerm_container_app_environment.runtime.default_domain, ip = azurerm_container_app_environment.runtime.static_ip_address }
}
