terraform {
  source = "../../cortex"
}
remote_state {
  backend = "azurerm"
  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }
  config = {
    use_azuread_auth     = true
    resource_group_name  = get_env("TFSTATE_RG")
    storage_account_name = get_env("TFSTATE_ACCOUNT")
    container_name       = get_env("TFSTATE_CONTAINER")
    key                  = "cortex/pilot/platform.tfstate"
  }
}
inputs = jsondecode(file(get_env("CORTEX_PILOT_INPUTS")))
