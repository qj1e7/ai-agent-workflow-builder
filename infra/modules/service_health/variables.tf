variable "name" {
  description = "Container App name, service-health."
  type        = string
}

variable "name_stem" {
  description = "Environment stem, such as wab-dev, added to the names of the identity and the alert."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group that holds the app and its alert."
  type        = string
}

variable "environment_id" {
  description = "Container Apps environment ID."
  type        = string
}

variable "registry_id" {
  description = "Registry resource ID, the AcrPull scope."
  type        = string
}

variable "registry_server" {
  description = "Registry login server."
  type        = string
}

variable "grafana_image" {
  description = "Full reference of our Grafana image, built from deploy/service-health."
  type        = string
}

variable "prometheus_image" {
  description = "Full reference of our Prometheus image, built from deploy/service-health."
  type        = string
}

variable "url" {
  description = "Grafana's own address, which Entra ID sends people back to after they sign in."
  type        = string
}

variable "ingress" {
  description = "Whether Grafana is reachable from the internet, its port, and the only addresses that may reach it."
  type = object({
    external    = bool
    target_port = number
    allowed_cidrs = list(object({
      name = string
      cidr = string
    }))
  })

  validation {
    condition     = !var.ingress.external || length(var.ingress.allowed_cidrs) > 0
    error_message = "Grafana opens to the internet only with a list of the addresses that may reach it."
  }
}

variable "entra_tenant_id" {
  description = "Tenant of Grafana's Entra app registration. Nobody from another tenant can sign in."
  type        = string
}

variable "entra_client_id" {
  description = "Application (client) ID of Grafana's Entra app registration."
  type        = string
}

variable "grafana_secrets" {
  description = "Environment variables only Grafana reads from Key Vault, by variable name."
  type = map(object({
    url   = string
    scope = string
  }))
}

variable "prometheus_secrets" {
  description = "Environment variables only Prometheus reads from Key Vault, by variable name."
  type = map(object({
    url   = string
    scope = string
  }))
}

variable "alert_email" {
  description = "Email that Azure writes to when the app runs no copy."
  type        = string
  sensitive   = true
}

variable "tags" {
  description = "Tags for every resource."
  type        = map(string)
}
