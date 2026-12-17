# Service health off adds nothing and changes no app. On, Prometheus and Grafana run in one app, and
# each key reaches only the apps that check it and Prometheus (ADR 0073). The mocks are
# langfuse.tftest.hcl's. OpenTofu can't read them from a shared file.

mock_provider "azapi" {}
mock_provider "time" {}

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
  mock_resource "azurerm_monitor_action_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.Insights/actionGroups/ag" }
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

run "service_health_off_adds_nothing" {
  command = apply

  assert {
    condition     = length(module.service_health) == 0 && length(random_password.service_health) == 0 && output.grafana_url == "" && !contains(keys(local.ingress), "service-health")
    error_message = "With service_health_enabled false, there must be no Prometheus, Grafana, key or address."
  }

  assert {
    condition = alltrue([
      for app in values(local.apps) : length(setintersection(keys(app.secrets), ["WAB_METRICS_KEY", "WAB_N8N_METRICS_KEY"])) == 0
    ])
    error_message = "With service_health_enabled false, no app may get a metrics key, so none opens port 9464."
  }

  assert {
    condition     = length(local.metrics_ports) == 0 && local.apps["agent-runtime"].min_replicas == 0 && local.apps.portal.min_replicas == 0
    error_message = "With service_health_enabled false, no port may open, and agent-runtime and the Portal must still sleep."
  }

  assert {
    condition     = length(setintersection(keys(module.key_vault.secrets), ["wab-metrics-key", "wab-n8n-metrics-key", "grafana-entra-client-secret", "service-alerts-webhook-url"])) == 0
    error_message = "With service_health_enabled false, Key Vault must hold none of its secrets."
  }
}

run "service_health_on_watches_the_four_services" {
  command = apply

  variables {
    service_health_enabled         = true
    service_health_image_tag       = "0123456789abcdef0123456789abcdef01234567"
    service_health_entra_client_id = "12345678-1234-1234-1234-123456789012"
    service_health_allowed_ips     = "203.0.113.7, 198.51.100.0/24"
    service_health_alert_email     = "ops@example.test"
  }

  assert {
    condition     = length(module.service_health) == 1 && output.grafana_url == "https://service-health.example.southeastasia.azurecontainerapps.io"
    error_message = "With service_health_enabled true, there must be one app, and Grafana at its https address."
  }

  assert {
    condition = alltrue([
      for name in ["platform-api", "agent-runtime", "portal"] :
      contains(keys(local.apps[name].secrets), "WAB_METRICS_KEY") && !contains(keys(local.apps[name].secrets), "WAB_N8N_METRICS_KEY")
    ])
    error_message = "platform-api, agent-runtime and the Portal must get the shared key, and never n8n's."
  }

  assert {
    condition     = contains(keys(local.apps.n8n.secrets), "WAB_N8N_METRICS_KEY") && !contains(keys(local.apps.n8n.secrets), "WAB_METRICS_KEY")
    error_message = "n8n runs people's blocks, so it must hold its own key and never the one that opens the other pages."
  }

  assert {
    condition     = local.metrics_ports == tolist([9464]) && alltrue([for ingress in values(local.ingress) : ingress.target_port != 9464])
    error_message = "Port 9464 must open inside the environment, and must never be the port an address leads to."
  }

  assert {
    condition     = alltrue([for app in values(local.apps) : app.min_replicas == 1 && app.max_replicas == 1])
    error_message = "Every watched app must keep exactly one copy. A sleeping one looks down, and two would mix their counts."
  }

  assert {
    condition     = [for rule in local.ingress["service-health"].allowed_cidrs : rule.cidr] == ["203.0.113.7/32", "198.51.100.0/24"]
    error_message = "Only the listed addresses may reach Grafana."
  }

  assert {
    condition     = sort(keys(local.ingress)) == sort(keys(local.callers_need_a_key))
    error_message = "Grafana must say in local.callers_need_a_key how it refuses a caller without its own sign-in (DG-NET)."
  }
}

run "grafana_stays_closed_to_the_internet_without_a_list" {
  command = apply

  variables {
    service_health_enabled         = true
    service_health_image_tag       = "0123456789abcdef0123456789abcdef01234567"
    service_health_entra_client_id = "12345678-1234-1234-1234-123456789012"
    service_health_alert_email     = "ops@example.test"
  }

  assert {
    condition     = !local.ingress["service-health"].external && output.grafana_url == "https://service-health.internal.example.southeastasia.azurecontainerapps.io"
    error_message = "With no addresses listed, Grafana must be reachable only from inside the environment."
  }
}

run "the_app_itself" {
  command = apply

  module {
    source = "../../modules/service_health"
  }

  variables {
    name                = "service-health"
    name_stem           = "wab-dev"
    location            = "southeastasia"
    resource_group_name = "rg-wab-dev"
    environment_id      = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.App/managedEnvironments/cae-wab-dev"
    registry_id         = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.ContainerRegistry/registries/crwabdevabcde"
    registry_server     = "crwabdevabcde.azurecr.io"
    grafana_image       = "crwabdevabcde.azurecr.io/grafana:test"
    prometheus_image    = "crwabdevabcde.azurecr.io/prometheus:test"
    url                 = "https://service-health.example.test"
    ingress             = { external = true, target_port = 3000, allowed_cidrs = [{ name = "team-1", cidr = "203.0.113.7/32" }] }
    entra_tenant_id     = "11111111-2222-3333-4444-555555555555"
    entra_client_id     = "12345678-1234-1234-1234-123456789012"
    grafana_secrets = {
      GF_AUTH_AZUREAD_CLIENT_SECRET = { url = "https://kv-wab-dev-abcde.vault.azure.net/secrets/a", scope = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.KeyVault/vaults/kv-wab-dev-abcde/secrets/a" }
    }
    prometheus_secrets = {
      WAB_N8N_METRICS_KEY = { url = "https://kv-wab-dev-abcde.vault.azure.net/secrets/b", scope = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.KeyVault/vaults/kv-wab-dev-abcde/secrets/b" }
    }
    alert_email = "ops@example.test"
    tags        = {}
  }

  assert {
    condition     = azurerm_container_app.this.template[0].min_replicas == 1 && azurerm_container_app.this.template[0].max_replicas == 1 && sum([for c in azurerm_container_app.this.template[0].container : c.cpu]) == 0.5
    error_message = "The app must be one replica of 0.5 vCPU, the size the cost in infra/README.md is for."
  }

  assert {
    condition     = azurerm_container_app.this.ingress[0].target_port == 3000 && [for rule in azurerm_container_app.this.ingress[0].ip_security_restriction : "${rule.action} ${rule.ip_address_range}"] == ["Allow 203.0.113.7/32"]
    error_message = "Only Grafana's port may have an address, and only for the listed addresses. Prometheus has no sign-in."
  }

  assert {
    condition     = !contains([for env in azurerm_container_app.this.template[0].container[0].env : env.name], "WAB_N8N_METRICS_KEY") && !contains([for env in azurerm_container_app.this.template[0].container[1].env : env.name], "GF_AUTH_AZUREAD_CLIENT_SECRET")
    error_message = "Grafana must not hold a metrics key, and Prometheus must not hold Grafana's sign-in secret."
  }

  assert {
    condition = alltrue([
      for name, value in {
        GF_AUTH_DISABLE_LOGIN_FORM                 = "true"
        GF_AUTH_BASIC_ENABLED                      = "false"
        GF_SECURITY_DISABLE_INITIAL_ADMIN_CREATION = "true"
        GF_AUTH_AZUREAD_ROLE_ATTRIBUTE_STRICT      = "true"
        GF_AUTH_AZUREAD_ALLOWED_ORGANIZATIONS      = "11111111-2222-3333-4444-555555555555"
      } : contains([for env in azurerm_container_app.this.template[0].container[0].env : "${env.name}=${env.value}" if env.secret_name == null || env.secret_name == ""], "${name}=${value}")
    ])
    error_message = "Grafana must take only Entra ID sign-in, from our tenant, by a person with a role on its app."
  }

  assert {
    condition     = length(azurerm_monitor_metric_alert.no_replica.action) == 1 && azurerm_monitor_action_group.this.email_receiver[0].email_address == "ops@example.test"
    error_message = "Azure must email someone when Prometheus and Grafana themselves are down."
  }
}

run "grafana_never_opens_to_everyone" {
  command = plan

  module {
    source = "../../modules/service_health"
  }

  variables {
    name                = "service-health"
    name_stem           = "wab-dev"
    location            = "southeastasia"
    resource_group_name = "rg-wab-dev"
    environment_id      = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.App/managedEnvironments/cae-wab-dev"
    registry_id         = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-wab-dev/providers/Microsoft.ContainerRegistry/registries/crwabdevabcde"
    registry_server     = "crwabdevabcde.azurecr.io"
    grafana_image       = "crwabdevabcde.azurecr.io/grafana:test"
    prometheus_image    = "crwabdevabcde.azurecr.io/prometheus:test"
    url                 = "https://service-health.example.test"
    ingress             = { external = true, target_port = 3000, allowed_cidrs = [] }
    entra_tenant_id     = "11111111-2222-3333-4444-555555555555"
    entra_client_id     = "12345678-1234-1234-1234-123456789012"
    grafana_secrets     = {}
    prometheus_secrets  = {}
    alert_email         = "ops@example.test"
    tags                = {}
  }

  expect_failures = [var.ingress]
}
