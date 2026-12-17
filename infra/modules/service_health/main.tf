# Prometheus and Grafana in one app with one replica (ADR 0073). Their settings, alert rules,
# dashboards and Teams words are in the two images, built from deploy/service-health as a laptop's are.

locals {
  entra_login = "https://login.microsoftonline.com/${var.entra_tenant_id}/oauth2/v2.0"
}

module "identity" {
  source = "../workload_identity"

  name                = "${var.name}-${var.name_stem}"
  location            = var.location
  resource_group_name = var.resource_group_name
  registry_id         = var.registry_id
  secret_scopes       = { for env_name, secret in merge(var.grafana_secrets, var.prometheus_secrets) : env_name => secret.scope }
  tags                = var.tags
}

resource "azurerm_container_app" "this" {
  name                         = var.name
  container_app_environment_id = var.environment_id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [module.identity.id]
  }

  registry {
    server   = var.registry_server
    identity = module.identity.id
  }

  dynamic "secret" {
    for_each = merge(var.grafana_secrets, var.prometheus_secrets)
    content {
      name                = lower(replace(secret.key, "_", "-"))
      key_vault_secret_id = secret.value.url
      identity            = module.identity.id
    }
  }

  # Only Grafana's port. Prometheus has no sign-in, and listens on the replica's own localhost.
  ingress {
    external_enabled = var.ingress.external
    target_port      = var.ingress.target_port

    dynamic "ip_security_restriction" {
      for_each = var.ingress.allowed_cidrs
      content {
        name             = ip_security_restriction.value.name
        action           = "Allow"
        ip_address_range = ip_security_restriction.value.cidr
      }
    }

    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  template {
    min_replicas = 1
    max_replicas = 1

    # Kept when a container restarts, and lost with the replica.
    volume {
      name         = "prometheus"
      storage_type = "EmptyDir"
    }
    volume {
      name         = "grafana"
      storage_type = "EmptyDir"
    }

    container {
      name   = "grafana"
      image  = var.grafana_image
      cpu    = 0.25
      memory = "0.5Gi"

      volume_mounts {
        name = "grafana"
        path = "/var/lib/grafana"
      }

      liveness_probe {
        transport               = "HTTP"
        port                    = var.ingress.target_port
        path                    = "/api/health"
        initial_delay           = 60
        interval_seconds        = 30
        timeout                 = 10
        failure_count_threshold = 5
      }

      dynamic "env" {
        for_each = {
          GF_SERVER_ROOT_URL            = "${var.url}/"
          GF_SECURITY_COOKIE_SECURE     = "true"
          GF_AUTH_DISABLE_LOGIN_FORM    = "true"
          GF_AUTH_BASIC_ENABLED         = "false"
          GF_AUTH_AZUREAD_ENABLED       = "true"
          GF_AUTH_AZUREAD_NAME          = "Entra ID"
          GF_AUTH_AZUREAD_CLIENT_ID     = var.entra_client_id
          GF_AUTH_AZUREAD_AUTH_URL      = "${local.entra_login}/authorize"
          GF_AUTH_AZUREAD_TOKEN_URL     = "${local.entra_login}/token"
          GF_AUTH_AZUREAD_SCOPES        = "openid email profile"
          GF_AUTH_AZUREAD_ALLOW_SIGN_UP = "true"
          # One tenant, and only a person with a role on Grafana's Entra app. Without the second,
          # Grafana lets in everyone in the tenant when "Assignment required" is left off there.
          GF_AUTH_AZUREAD_ALLOWED_ORGANIZATIONS = var.entra_tenant_id
          GF_AUTH_AZUREAD_ROLE_ATTRIBUTE_STRICT = "true"
          # No admin with a password exists (deploy/service-health/grafana/start.sh).
          GF_SECURITY_DISABLE_INITIAL_ADMIN_CREATION = "true"
        }
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = var.grafana_secrets
        content {
          name        = env.key
          secret_name = lower(replace(env.key, "_", "-"))
        }
      }
    }

    # No health check: Azure's checks can't reach localhost. A Prometheus that exits is started
    # again, and for one that hangs, Grafana posts "Prometheus down".
    container {
      name   = "prometheus"
      image  = var.prometheus_image
      cpu    = 0.25
      memory = "0.5Gi"

      volume_mounts {
        name = "prometheus"
        path = "/prometheus"
      }

      dynamic "env" {
        for_each = var.prometheus_secrets
        content {
          name        = env.key
          secret_name = lower(replace(env.key, "_", "-"))
        }
      }
    }
  }
}

resource "azurerm_monitor_action_group" "this" {
  name                = "ag-${var.name}-${var.name_stem}"
  resource_group_name = var.resource_group_name
  short_name          = "svc-health"
  tags                = var.tags

  email_receiver {
    name                    = "team"
    email_address           = var.alert_email
    use_common_alert_schema = true
  }
}

# Grafana can't say that Grafana is down, so Azure Monitor does, by email.
resource "azurerm_monitor_metric_alert" "no_replica" {
  name                = "alert-${var.name}-${var.name_stem}-down"
  resource_group_name = var.resource_group_name
  scopes              = [azurerm_container_app.this.id]
  description         = "Service health is down: Prometheus and Grafana run no copy, so no service alert can reach Teams. Open the app ${var.name} in the Azure portal, read its log and start it again (ADR 0073)."
  severity            = 1
  frequency           = "PT1M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.App/containerapps"
    metric_name      = "Replicas"
    aggregation      = "Maximum"
    operator         = "LessThan"
    threshold        = 1
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}
