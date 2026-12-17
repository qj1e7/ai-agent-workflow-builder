# n8n with every built-in block (ADR 0051, spike P9, build step 12): n8n and the bootstrap job get
# the same guards, n8n has no allow list, the task runner runs in an app of its own that holds none
# of n8n's secrets and gives no container its identity, and n8n's editor opens as ADR 0034 chose,
# to the addresses listed or, with none, to every address. Every provider is mocked, so this runs offline. deploy/compose.yaml holds the same, and
# scripts/n8n-guards.sh checks it there.

mock_provider "azapi" {}
mock_provider "time" {}

# The same mocks as langfuse.tftest.hcl's. OpenTofu can't read them from a shared file.
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "11111111-2222-3333-4444-555555555555"
      object_id       = "22222222-3333-4444-5555-666666666666"
      subscription_id = "00000000-0000-0000-0000-000000000000"
    }
  }
  mock_data "azurerm_resource_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev"
    }
  }
  mock_data "azurerm_role_definition" {
    defaults = {
      role_definition_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Authorization/roleDefinitions/33333333-4444-5555-6666-777777777777"
    }
  }
  mock_resource "azurerm_log_analytics_workspace" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.OperationalInsights/workspaces/log-wab-dev" }
  }
  mock_resource "azurerm_container_registry" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.ContainerRegistry/registries/crwabdevabcde"
      login_server = "crwabdevabcde.azurecr.io"
    }
  }
  mock_resource "azurerm_container_app_environment" {
    defaults = {
      id             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.App/managedEnvironments/cae-wab-dev"
      default_domain = "example.southeastasia.azurecontainerapps.io"
    }
  }
  mock_resource "azurerm_container_app" {
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.App/containerApps/app"
      outbound_ip_addresses = ["20.0.0.1", "20.0.0.2"]
    }
  }
  mock_resource "azurerm_container_app_job" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.App/jobs/job" }
  }
  mock_resource "azurerm_postgresql_flexible_server" {
    defaults = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql-wab-dev-abcde"
      fqdn = "psql-wab-dev-abcde.postgres.database.azure.com"
    }
  }
  mock_resource "azurerm_cosmosdb_account" {
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-wab-dev-abcde"
      endpoint = "https://cosmos-wab-dev-abcde.documents.azure.com:443/"
    }
  }
  mock_resource "azurerm_key_vault" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.KeyVault/vaults/kv-wab-dev-abcde" }
  }
  mock_resource "azurerm_key_vault_secret" {
    defaults = {
      versionless_id          = "https://kv-wab-dev-abcde.vault.azure.net/secrets/secret"
      resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.KeyVault/vaults/kv-wab-dev-abcde/secrets/secret"
    }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id"
      principal_id = "44444444-5555-6666-7777-888888888888"
      client_id    = "55555555-6666-7777-8888-999999999999"
    }
  }
  mock_resource "azurerm_virtual_network" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Network/virtualNetworks/vnet" }
  }
  mock_resource "azurerm_subnet" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Network/virtualNetworks/vnet/subnets/snet" }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Network/networkSecurityGroups/nsg" }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Network/publicIPAddresses/pip"
      fqdn = "langfuse-wab-dev-abcde.southeastasia.cloudapp.azure.com"
    }
  }
  mock_resource "azurerm_network_interface" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Network/networkInterfaces/nic" }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Compute/virtualMachines/vm" }
  }
  mock_resource "azurerm_storage_account" {
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Storage/storageAccounts/stlfwabdevabcde"
      primary_blob_endpoint = "https://stlfwabdevabcde.blob.core.windows.net/"
    }
  }
  mock_resource "azurerm_monitor_action_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Insights/actionGroups/ag" }
  }
  mock_resource "azurerm_monitor_data_collection_rule" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Insights/dataCollectionRules/dcr" }
  }
}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  image_tag       = "test"
  n8n_owner_email = "owner@example.test"
  oidc_issuer     = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
  oidc_audience   = "66666666-7777-8888-9999-000000000000"
  oidc_client_id  = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
  oidc_scope      = "openid profile"
}

run "n8n_and_bootstrap_get_the_same_guards_and_n8n_has_no_allow_list" {
  command = apply

  assert {
    condition = alltrue([
      for name, value in local.n8n_guards :
      local.apps.n8n.env[name] == value && local.jobs.bootstrap.env[name] == value
    ])
    error_message = "n8n and the bootstrap job must get every guard, with the same value."
  }

  assert {
    condition = (
      local.n8n_guards.N8N_BLOCK_ENV_ACCESS_IN_NODE == "true" &&
      local.n8n_guards.N8N_RUNNERS_MODE == "external" &&
      local.n8n_guards.N8N_EXPRESSION_ENGINE == "vm" &&
      local.n8n_guards.N8N_DEPRECATED_NODES_BLOCK != "false" &&
      local.n8n_guards.N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES != "false" &&
      trimspace(local.n8n_guards.N8N_RESTRICT_FILE_ACCESS_TO) != ""
    )
    error_message = "The guards must keep $env closed, run code in the external runner, run expressions in the vm engine, refuse the deprecated blocks and keep the file blocks in their own folder."
  }

  assert {
    condition = length(setsubtract(
      [
        "n8n-nodes-base.executeCommand",
        "n8n-nodes-base.localFileTrigger",
        "n8n-nodes-base.function",
        "n8n-nodes-base.functionItem",
        "@n8n/n8n-nodes-langchain.code",
        "n8n-nodes-base.git",
        "n8n-nodes-base.gitTool",
      ],
      jsondecode(local.apps.n8n.env.NODES_EXCLUDE),
    )) == 0
    error_message = "NODES_EXCLUDE must leave out every block that reaches n8n's own secrets, disk or host (n8n_blocks.LEFT_OUT)."
  }

  assert {
    condition = alltrue([
      for name in ["NODES_INCLUDE", "NODE_FUNCTION_ALLOW_BUILTIN", "NODE_FUNCTION_ALLOW_EXTERNAL", "N8N_RUNNERS_INSECURE_MODE"] :
      !contains(keys(local.apps.n8n.env), name) && !contains(keys(local.apps.n8n.secrets), name)
    ])
    error_message = "n8n must have no allow list and none of the settings that let code reach further."
  }

  assert {
    condition     = contains(keys(local.apps.n8n.secrets), "N8N_RUNNERS_AUTH_TOKEN") && contains(keys(module.key_vault.secrets), "n8n-runners-auth-token")
    error_message = "n8n must read the runner's token from Key Vault."
  }

  assert {
    condition     = local.internal_ports.n8n == [5679] && local.apps.n8n.env.N8N_RUNNERS_BROKER_LISTEN_ADDRESS == "0.0.0.0"
    error_message = "n8n's broker must listen on 5679, open only inside the environment."
  }

  assert {
    condition     = local.apps.n8n.env.WAB_REQUEST_TIMEOUT_SECONDS == "30"
    error_message = "n8n's own blocks must give up on a read after 30 seconds a try, as platform-api's stop words say (ADR 0056)."
  }

  assert {
    condition = (
      local.apps.n8n.env.N8N_SSRF_PROTECTION_ENABLED == "true" &&
      startswith(local.apps.n8n.env.N8N_SSRF_BLOCKED_IP_RANGES, "default,") &&
      alltrue([
        for range in ["100.64.0.0/10", "168.63.129.16/32", "224.0.0.0/4", "240.0.0.0/4", "::/128"] :
        contains(split(",", local.apps.n8n.env.N8N_SSRF_BLOCKED_IP_RANGES), range)
      ]) &&
      local.apps.n8n.env.N8N_SSRF_ALLOWED_HOSTNAMES == "platform-api" &&
      local.apps.n8n.env.WAB_API_URL == "http://platform-api:8001" &&
      !contains(keys(local.apps.n8n.env), "N8N_SSRF_ALLOWED_IP_RANGES") &&
      !contains(keys(local.jobs.bootstrap.env), "N8N_SSRF_PROTECTION_ENABLED")
    )
    error_message = "n8n's SSRF protection must be on, refuse n8n's own ranges and the checker's, and allow by name only our API's door (ADR 0059, DG-NET)."
  }

  assert {
    condition = (
      local.apps["platform-api"].env.WAB_API_URL == local.apps.n8n.env.WAB_API_URL &&
      local.internal_ports["platform-api"] == [8001] &&
      local.ingress["platform-api"].target_port == 8000 &&
      local.apps["platform-api"].env.AUTH_MODE == "oidc" &&
      !contains(keys(local.apps["platform-api"].env), "WAB_API_OWN_NETWORK")
    )
    error_message = "platform-api must read n8n's WAB_API_URL and open its port inside the environment alone, and the public ingress stays on 8000 with Entra sign-in, which a block reaches as anyone on the internet does. Container Apps has no network of its own for the door (DG-NET)."
  }

  assert {
    condition     = sort(keys(local.ingress)) == sort(keys(local.callers_need_a_key))
    error_message = "Every app with ingress must say in local.callers_need_a_key how it refuses a caller without its own key. A block in n8n reaches any of them through the environment's shared ingress by writing its name in a Host header (DG-NET)."
  }
}

run "the_task_runner_holds_none_of_n8n_s_secrets_and_no_identity" {
  command = apply

  assert {
    condition     = toset(module.n8n_runners.container_settings) == toset(["N8N_RUNNERS_TASK_BROKER_URI", "N8N_RUNNERS_AUTH_TOKEN", "N8N_RUNNERS_AUTO_SHUTDOWN_TIMEOUT", "GENERIC_TIMEZONE"])
    error_message = "The runner may get only its broker's address, its token and its runners' own settings."
  }

  assert {
    condition     = !module.n8n_runners.identity_in_containers
    error_message = "No container in the runner app may ask for its identity's token."
  }

  assert {
    condition     = output.n8n_runners_app_name == "n8n-runners"
    error_message = "The runner is its own app."
  }
}

# The team lead kept ADR 0034's choice of 1 Nov: with the switch on and no addresses listed, the
# editor's sign-in page answers every address.
run "n8n_s_editor_opens_to_every_address_without_a_list" {
  command = apply

  variables {
    n8n_editor_external = true
  }

  assert {
    condition     = local.ingress.n8n.external && output.n8n_editor_url != "" && length(local.n8n_allowed_cidrs) == 0
    error_message = "With the switch on and no addresses listed, n8n's editor opens to every address, as ADR 0034 chose."
  }

  assert {
    condition     = length(setintersection(keys(local.apps["platform-api"].env), ["N8N_STAFF_ACCESS", "N8N_EDITOR_URL"])) == 0
    error_message = "Staff get no accounts in the platform's n8n, even with its editor open (ADR 0058, decision 5)."
  }
}

run "n8n_s_editor_stays_internal_while_the_switch_is_off" {
  command = apply

  assert {
    condition     = !local.ingress.n8n.external && output.n8n_editor_url == ""
    error_message = "With the switch off, n8n stays internal."
  }
}

run "n8n_s_editor_opens_to_the_addresses_listed" {
  command = apply

  variables {
    n8n_editor_external    = true
    n8n_editor_allowed_ips = "203.0.113.7"
  }

  assert {
    condition     = local.ingress.n8n.external && output.n8n_editor_url != "" && contains([for rule in local.n8n_allowed_cidrs : rule.cidr], "203.0.113.7/32")
    error_message = "With addresses listed, n8n's editor must open to them alone."
  }
}

# agent-runtime has not read GITHUB_TOKEN since DG13. `github_token` is the variable that used to
# bring it one. Setting it here is what makes this run fail if the wiring comes back, and Terraform
# only warns that no such variable is declared.
run "agent_runtime_gets_no_github_token" {
  command = apply

  variables {
    github_token         = "made-up-github-token"
    n8n_key_github_token = "made-up-n8n-github-token"
  }

  assert {
    condition = (
      !contains(keys(local.apps["agent-runtime"].env), "GITHUB_TOKEN") &&
      !contains(keys(local.apps["agent-runtime"].secrets), "GITHUB_TOKEN")
    )
    error_message = "agent-runtime must get no GITHUB_TOKEN, as a setting or a secret."
  }

  assert {
    condition     = !contains(keys(module.key_vault.secrets), "github-token")
    error_message = "Key Vault must hold no github-token secret."
  }
}

run "the_optional_keys_reach_their_app_only_when_set" {
  command = apply

  assert {
    condition = (
      !contains(keys(local.apps["platform-api"].secrets), "TEAMS_REQUESTS_WEBHOOK_URL") &&
      !contains(keys(local.apps["agent-runtime"].secrets), "NVD_API_KEY") &&
      !contains(keys(module.key_vault.secrets), "teams-requests-webhook-url") &&
      !contains(keys(module.key_vault.secrets), "nvd-api-key")
    )
    error_message = "With neither key set, neither app and not Key Vault gets one."
  }
}

run "the_requests_webhook_reaches_platform_api_and_the_nvd_key_reaches_agent_runtime" {
  command = apply

  variables {
    teams_requests_webhook_url = "https://hook.example.test/requests"
    nvd_api_key                = "made-up-nvd-key"
  }

  assert {
    condition = (
      contains(keys(local.apps["platform-api"].secrets), "TEAMS_REQUESTS_WEBHOOK_URL") &&
      contains(keys(local.apps["agent-runtime"].secrets), "NVD_API_KEY") &&
      !contains(keys(local.apps["agent-runtime"].secrets), "TEAMS_REQUESTS_WEBHOOK_URL") &&
      !contains(keys(local.apps["platform-api"].secrets), "NVD_API_KEY")
    )
    error_message = "The requests webhook goes to platform-api alone, and the NVD key to agent-runtime alone."
  }

  assert {
    condition     = contains(keys(module.key_vault.secrets), "teams-requests-webhook-url") && contains(keys(module.key_vault.secrets), "nvd-api-key")
    error_message = "Both keys are kept in Key Vault."
  }
}

run "nothing_is_set_for_a_company_network_by_default" {
  command = apply

  assert {
    condition = alltrue([
      for app in values(local.apps) :
      !contains(keys(app.env), "PRIVATE_SYSTEM_HOSTS") && !contains(keys(app.env), "COMPANY_CERTIFICATES")
    ])
    error_message = "With nothing set, no app may reach a private address or trust more than the public certificates."
  }
}

run "systems_inside_a_company_network_reach_platform_api_and_n8n_alone" {
  command = apply

  variables {
    private_system_hosts = " GitLab.ncs.example ,jira.ncs.example"
    company_certificates = "-----BEGIN CERTIFICATE-----\nbWFkZS11cA==\n-----END CERTIFICATE-----\n"
  }

  assert {
    condition = (
      local.apps["platform-api"].env.PRIVATE_SYSTEM_HOSTS == "gitlab.ncs.example,jira.ncs.example" &&
      local.apps.n8n.env.N8N_SSRF_ALLOWED_HOSTNAMES == "platform-api,gitlab.ncs.example,jira.ncs.example" &&
      startswith(local.apps.n8n.env.N8N_SSRF_BLOCKED_IP_RANGES, "default,")
    )
    error_message = "platform-api and n8n must get the same names, and n8n's own blocked ranges stay."
  }

  assert {
    condition = alltrue([
      for name, app in local.apps :
      contains(keys(app.env), "COMPANY_CERTIFICATES") == contains(["platform-api", "n8n"], name)
    ])
    error_message = "platform-api and n8n alone trust the company's certificates."
  }

  assert {
    condition     = alltrue([for app in values(local.apps) : !contains(keys(app.env), "NODE_TLS_REJECT_UNAUTHORIZED")])
    error_message = "No app may stop checking certificates."
  }
}
