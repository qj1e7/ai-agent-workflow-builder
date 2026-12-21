variable "subscription_id" {
  description = "Azure subscription to deploy into."
  type        = string
}

variable "environment" {
  description = "Environment name, part of every resource name."
  type        = string
  default     = "dev"
}

variable "location" {
  description = "Azure region for every resource."
  type        = string
  default     = "southeastasia"
}

variable "image_tag" {
  description = "Tag of our four images in the registry. The deploy workflow uses the commit SHA."
  type        = string
}

# The sign-in variables follow docs/auth/entra-setup.md, which says where each value comes from.
# Their rules match the checks platform-api and the Portal (portal/nginx/16-portal-auth.envsh) run
# at startup, so plan refuses a value that would stop an app. infra/scripts/check-variables.sh
# tests them.

variable "oidc_issuer" {
  description = "Issuer that platform-api trusts (OIDC_ISSUER), and the authority the Portal signs people in with (OIDC_AUTHORITY). For Entra ID, https://login.microsoftonline.com/<tenant-id>/v2.0."
  type        = string

  validation {
    condition     = can(regex("^https://[A-Za-z0-9._~%-]+([:/][A-Za-z0-9._~:/%-]*)?$", var.oidc_issuer))
    error_message = "oidc_issuer must be an https URL with a host and no query or fragment, made of letters, digits and . _ ~ : / % -."
  }
}

variable "oidc_audience" {
  description = "Audience that platform-api expects in access tokens (OIDC_AUDIENCE): the Application (client) ID of platform-api's app registration."
  type        = string

  validation {
    condition     = trimspace(var.oidc_audience) != ""
    error_message = "oidc_audience is not set. platform-api refuses to start without it."
  }

  validation {
    condition     = !startswith(var.oidc_audience, "api://")
    error_message = "oidc_audience is platform-api's Application (client) ID, not its api:// Application ID URI. Entra puts the client ID in the tokens' aud claim."
  }
}

variable "oidc_jwks_url" {
  description = "Where platform-api reads the signing keys (OIDC_JWKS_URL). Leave it empty, and platform-api reads the address from the issuer's discovery document."
  type        = string
  default     = ""

  validation {
    condition     = var.oidc_jwks_url == "" || can(regex("^https://[A-Za-z0-9._~%-]+([:/][A-Za-z0-9._~:/%-]*)?$", var.oidc_jwks_url))
    error_message = "oidc_jwks_url must be empty, or an https URL with a host and no query or fragment, made of letters, digits and . _ ~ : / % -."
  }
}

variable "oidc_client_id" {
  description = "Application (client) ID of the Portal's app registration (OIDC_CLIENT_ID). The Portal serves it from /config.json."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9._-]+$", var.oidc_client_id))
    error_message = "oidc_client_id must be set, and may only hold letters, digits and . _ -. The Portal refuses to start otherwise."
  }
}

variable "oidc_scope" {
  description = "Scopes the Portal asks for at sign-in (OIDC_SCOPE). For Entra ID, openid profile offline_access api://<api-client-id>/access_as_user."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9._:/-]+( [A-Za-z0-9._:/-]+)*$", var.oidc_scope))
    error_message = "oidc_scope must be scopes separated by single spaces, made of letters, digits and . _ : / -. The Portal refuses to start otherwise."
  }

  validation {
    condition     = contains(split(" ", var.oidc_scope), "openid")
    error_message = "oidc_scope must include openid. The Portal refuses to start without it."
  }
}

variable "n8n_owner_email" {
  description = "Email of the n8n owner account that the bootstrap job creates."
  type        = string
}

# n8n's editor on Azure (ADR 0034). Off, n8n is internal, as before. On, its ingress is external.
# With no addresses listed, every address reaches n8n's sign-in page. With addresses, Container
# Apps lets in only those and the inside ranges below, and refuses the rest.

variable "n8n_editor_external" {
  description = "True opens n8n's editor at https://n8n.<domain>, behind n8n's own sign-in. False keeps n8n internal, reachable only by the other apps."
  type        = bool
  default     = false
}

# The addresses are not secret, but they point at people, and the deploy logs are public. Sensitive
# only keeps them out of Terraform's errors there.
variable "n8n_editor_allowed_ips" {
  description = "Public IPv4 addresses or ranges, separated by commas, that may reach n8n when n8n_editor_external is true, such as 203.0.113.7,198.51.100.0/24. One address means that address alone (/32). Empty lets every address reach n8n. Unused while n8n_editor_external is false."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition = alltrue([
      for entry in split(",", var.n8n_editor_allowed_ips) :
      can(regex("^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])[.]){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])(/(1[6-9]|2[0-9]|3[0-2]))?$", trimspace(entry)))
      if trimspace(entry) != ""
    ])
    error_message = "Each entry in n8n_editor_allowed_ips must be an IPv4 address, such as 203.0.113.7, or a range of /16 or narrower, such as 198.51.100.0/24."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.n8n_editor_allowed_ips) :
      try(cidrhost(trimspace(entry), 0) == split("/", trimspace(entry))[0], true)
      if strcontains(entry, "/")
    ])
    error_message = "A range in n8n_editor_allowed_ips must start at its first address, such as 198.51.100.0/24, not 198.51.100.7/24."
  }

  # Azure only sees an address from the internet. These ranges are inside a home, an office, an
  # internet provider or Azure, so an entry in one of them can never match.
  validation {
    condition = alltrue([
      for entry in split(",", var.n8n_editor_allowed_ips) :
      !anytrue([
        for private in ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"] :
        try(cidrhost("${split("/", trimspace(entry))[0]}/${split("/", private)[1]}", 0) == split("/", private)[0], false)
      ])
      if trimspace(entry) != ""
    ])
    error_message = "n8n_editor_allowed_ips must hold public addresses. Addresses such as 10.x, 172.16.x to 172.31.x, 192.168.x and 100.64.x to 100.127.x are inside a network, so Azure never sees them. Use the address that a \"what is my IP\" page shows."
  }
}

variable "n8n_internal_allowed_cidrs" {
  description = "IPv4 ranges, separated by commas, that n8n's allow list also lets in, so platform-api and the bootstrap job still reach n8n. Empty uses the ranges Microsoft reserves in a workload profiles environment: 100.100.0.0/17, 100.100.128.0/19, 100.100.160.0/19 and 100.100.192.0/19. Used only when n8n_editor_allowed_ips is set and n8n_editor_external is true."
  type        = string
  default     = ""

  validation {
    condition = alltrue([
      for entry in split(",", var.n8n_internal_allowed_cidrs) :
      can(regex("^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])[.]){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])(/(1[6-9]|2[0-9]|3[0-2]))?$", trimspace(entry)))
      if trimspace(entry) != ""
    ])
    error_message = "Each entry in n8n_internal_allowed_cidrs must be an IPv4 address or a range of /16 or narrower, such as 100.100.0.0/17."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.n8n_internal_allowed_cidrs) :
      try(cidrhost(trimspace(entry), 0) == split("/", trimspace(entry))[0], true)
      if strcontains(entry, "/")
    ])
    error_message = "A range in n8n_internal_allowed_cidrs must start at its first address, such as 100.100.0.0/17, not 100.100.0.51/17."
  }
}

variable "teams_channel" {
  description = "The Teams channel the approval card names (TEAMS_CHANNEL). Empty keeps platform-api's default, CODESparks Ops."
  type        = string
  default     = ""

  validation {
    condition     = var.teams_channel == "" || can(regex("^[^\\x00-\\x1f]{1,100}$", var.teams_channel))
    error_message = "teams_channel must be empty, or a channel name of at most 100 characters on one line."
  }
}

variable "teams_webhook_url" {
  description = "Optional Teams Workflows webhook that receives the approval cards (TEAMS_WEBHOOK_URL, ADR 0036). Its address carries its own signature, so it is a secret. Empty keeps the practice Teams copy."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.teams_webhook_url == "" || can(regex("^https://[^\\s]+$", var.teams_webhook_url))
    error_message = "teams_webhook_url must be empty, or the https address Teams Workflows gave, with no spaces."
  }
}

variable "teams_tell_webhook_url" {
  description = "Optional Power Automate flow that posts each Tell's notice to the team's channel and emails the team's list (TEAMS_TELL_WEBHOOK_URL, ENGINE-PLAN D1). Its address carries its own signature, so it is a secret. Empty keeps the practice copy."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.teams_tell_webhook_url == "" || can(regex("^https://[^\\s]+$", var.teams_tell_webhook_url))
    error_message = "teams_tell_webhook_url must be empty, or the https address the Tell flow gave, with no spaces."
  }
}

variable "teams_requests_webhook_url" {
  description = "Optional Teams Workflows webhook that receives new team requests (TEAMS_REQUESTS_WEBHOOK_URL, ADR 0038). Its address carries its own signature, so it is a secret. Empty sends new team requests to teams_webhook_url."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.teams_requests_webhook_url == "" || can(regex("^https://[^\\s]+$", var.teams_requests_webhook_url))
    error_message = "teams_requests_webhook_url must be empty, or the https address Teams Workflows gave, with no spaces."
  }
}

variable "nvd_api_key" {
  description = "Optional free key from NVD for agent-runtime's version checker (NVD_API_KEY, ADR 0025). With it NVD is asked every 0.6 seconds, not every 6. Empty sends no key."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.nvd_api_key == "" || can(regex("^[!-~]+$", var.nvd_api_key))
    error_message = "nvd_api_key must be empty, or one line of plain letters, digits and symbols."
  }
}

variable "teams_flow_hosts" {
  description = "The whole host names of the team's own Power Automate environment, separated by commas, such as <environment id>.<nn>.environment.api.powerplatform.com (TEAMS_FLOW_HOSTS, ADR 0063). Matched exactly. Empty means no Teams address can be saved on Settings, Teams posts, while the values below keep working."
  type        = string
  default     = ""

  validation {
    condition = alltrue([
      for host in split(",", var.teams_flow_hosts) :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?([.][a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", lower(trimspace(host)))) if trimspace(host) != ""
    ])
    error_message = "Each name in teams_flow_hosts must be one whole host name, separated by commas."
  }
}

variable "private_system_hosts" {
  description = "The whole host names of systems on a private network, such as DevNet, that workflows may reach, separated by commas (PRIVATE_SYSTEM_HOSTS). platform-api and n8n get the same list. Empty means no private address is reached. A one-word name is refused, because inside the Container Apps environment it names one of our own apps."
  type        = string
  default     = ""

  validation {
    condition = alltrue([
      for host in split(",", var.private_system_hosts) :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?([.][a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", lower(trimspace(host)))) &&
      !can(regex("^[0-9.]+$", trimspace(host))) &&
      !endswith(lower(trimspace(host)), ".azurecontainerapps.io")
      if trimspace(host) != ""
    ])
    error_message = "Each name in private_system_hosts must be one whole host name with a dot, never an address, a range, a wildcard or one of the platform's own apps."
  }
}

variable "company_certificates" {
  description = "The text of the PEM file with the certificates of the company's own authority (COMPANY_CERTIFICATES, ADR 0071, section 9). platform-api and n8n trust them on top of the public ones, and don't start when the text can't be read. Certificates only, never a key. Empty means the public ones alone."
  type        = string
  default     = ""

  validation {
    condition = trimspace(var.company_certificates) == "" || (
      strcontains(var.company_certificates, "-----BEGIN CERTIFICATE-----") &&
      strcontains(var.company_certificates, "-----END CERTIFICATE-----") &&
      !strcontains(var.company_certificates, "PRIVATE KEY-----")
    )
    error_message = "company_certificates must be the text of a PEM file that holds certificates and no private key."
  }
}

variable "tell_email_domains" {
  description = "The domains the Tell list on Settings, Teams posts may hold, separated by commas (TELL_EMAIL_DOMAINS, ADR 0063). Empty means the domains of people who signed in through the organisation's sign-in."
  type        = string
  default     = ""

  validation {
    condition = alltrue([
      for domain in split(",", var.tell_email_domains) :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?([.][a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", lower(trimspace(domain)))) if trimspace(domain) != ""
    ])
    error_message = "Each name in tell_email_domains must be one domain, separated by commas."
  }
}

variable "tell_email_to" {
  description = "The team's fixed email list that every Tell emails, separated by commas (TELL_EMAIL_TO, ENGINE-PLAN D19). A plain setting, shown to anyone signed in. Required with teams_tell_webhook_url. Empty keeps nobody on it."
  type        = string
  default     = ""

  validation {
    condition = alltrue([
      for email in split(",", var.tell_email_to) :
      can(regex("^[^@,;[:space:]]+@[^,;[:space:]]*[.][^,;[:space:]]*$", trimspace(email))) if trimspace(email) != ""
    ])
    error_message = "Each address in tell_email_to must be an email, separated by commas."
  }

  validation {
    condition     = var.teams_tell_webhook_url == "" || trimspace(var.tell_email_to) != ""
    error_message = "teams_tell_webhook_url needs tell_email_to, the team's email list."
  }
}

# Confluence (ENGINE-PLAN E12, D2). Leave confluence_base_url empty to keep Confluence not
# connected. The rules match platform-api's startup check, so plan refuses what would stop it.

variable "confluence_base_url" {
  description = "The wiki's address (CONFLUENCE_BASE_URL), such as https://your-site.atlassian.net/wiki. Empty keeps Confluence not connected. The token goes there with every call, so it must be https."
  type        = string
  default     = ""

  validation {
    condition     = var.confluence_base_url == "" || can(regex("^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~:/%-]*)?$", var.confluence_base_url))
    error_message = "confluence_base_url must be empty, or an https URL: a host of letters, digits, . and -, an optional port, and a path of letters, digits and . _ ~ : / % -, with no query or fragment."
  }
}

variable "confluence_api_token" {
  description = "The Confluence token (CONFLUENCE_API_TOKEN), kept in Key Vault as confluence-api-token: an API token for Cloud with confluence_email, or a personal access token for Data Center. Empty signs in with jira_api_token when Jira is on the same site."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.confluence_base_url == "" || var.confluence_api_token != "" || var.jira_api_token != ""
    error_message = "confluence_api_token must be set when confluence_base_url is, unless Jira on the same site lends its token."
  }
}

variable "confluence_email" {
  description = "The Confluence account's email (CONFLUENCE_EMAIL). It names the account and is not secret. Cloud signs in with it and the token. Empty sends the token alone, as Data Center takes it."
  type        = string
  default     = ""
}

variable "confluence_pages" {
  description = "The only Confluence pages the platform reads (CONFLUENCE_PAGES), as id=title, separated by a semicolon, such as 123456=Software inventory."
  type        = string
  default     = ""

  validation {
    condition     = var.confluence_base_url == "" || can(regex("^ *[0-9]{1,20} *=[^;=]+(; *[0-9]{1,20} *=[^;=]+)* *;? *$", var.confluence_pages))
    error_message = "confluence_pages must list the pages as id=title, separated by a semicolon, such as 123456=Software inventory, when confluence_base_url is set."
  }
}

variable "github_api_base" {
  description = "GitHub API that the release checker reads."
  type        = string
  default     = "https://api.github.com"
}

# A real Jira (ADR 0035). Leave jira_base_url empty to keep platform-api's own practice Jira. The
# rules match platform-api's startup check, so plan refuses what would stop it.

variable "jira_base_url" {
  description = "A real Jira's address (JIRA_BASE_URL), such as https://jira.example.com. Empty uses platform-api's own practice Jira. The token goes there with every call, so it must be https."
  type        = string
  default     = ""

  validation {
    # The Portal's browse address is built from it, so it takes the Portal's own rule (16-portal-auth.envsh).
    condition     = var.jira_base_url == "" || can(regex("^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~:/%-]*)?$", var.jira_base_url))
    error_message = "jira_base_url must be empty, or an https URL: a host of letters, digits, . and -, an optional port, and a path of letters, digits and . _ ~ : / % -, with no query or fragment."
  }
}

variable "jira_api_flavor" {
  description = "Which Jira API to speak (JIRA_API_FLAVOR): datacenter (REST v2) or cloud (REST v3). The practice Jira speaks both."
  type        = string
  default     = "datacenter"

  validation {
    condition     = contains(["datacenter", "cloud"], var.jira_api_flavor)
    error_message = "jira_api_flavor must be datacenter or cloud."
  }
}

variable "jira_api_token" {
  description = "The Jira token (JIRA_API_TOKEN), kept in Key Vault as jira-api-token: a personal access token for Data Center, or an API token for Cloud. Needed with jira_base_url."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.jira_base_url == "" || var.jira_api_token != ""
    error_message = "jira_api_token must be set when jira_base_url is."
  }
}

variable "jira_email" {
  description = "The Jira account's email (JIRA_EMAIL). Cloud signs in with it and the token."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.jira_base_url == "" || var.jira_api_flavor != "cloud" || trimspace(var.jira_email) != ""
    error_message = "jira_email must be set for a Cloud Jira."
  }
}

variable "jira_issue_type" {
  description = "The issue type of each new ticket (JIRA_ISSUE_TYPE)."
  type        = string
  default     = "Task"

  validation {
    condition     = trimspace(var.jira_issue_type) != ""
    error_message = "jira_issue_type must name an issue type, such as Task."
  }
}

variable "jira_browse_url" {
  description = "Where people open a ticket (JIRA_BROWSE_URL), with {key} where the key goes. Empty uses jira_base_url/browse/{key}, or the Portal's Practice Jira page."
  type        = string
  default     = ""

  validation {
    # The same rule as the Portal's start-up check (portal/nginx/16-portal-auth.envsh), so a value
    # that passes the plan never stops the Portal starting.
    condition     = var.jira_browse_url == "" || can(regex("^https?://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._~:/%-]*[{]key[}][A-Za-z0-9._~:/%-]*$", var.jira_browse_url))
    error_message = "jira_browse_url must be empty, or an http or https address with {key} in its path, such as https://jira.example.com/browse/{key}, with no query or fragment."
  }
}

variable "watchlist_jira_project" {
  description = "The Jira project the watchlist raises tickets in (WATCHLIST_JIRA_PROJECT). MOCK is the practice Jira's."
  type        = string
  default     = "MOCK"

  validation {
    condition     = can(regex("^[A-Z][A-Z0-9_]{1,254}$", var.watchlist_jira_project))
    error_message = "watchlist_jira_project must be a Jira project key: a capital letter, then 1 or more capital letters, digits or underscores."
  }
}

variable "planner_mode" {
  description = "Which Planner answers on Home (PLANNER_MODE): rules, today's Planner, or ai_led, where the model leads through checked tools on top of the rules (ADR 0049)."
  type        = string
  default     = "rules"

  validation {
    condition     = contains(["rules", "ai_led"], var.planner_mode)
    error_message = "planner_mode must be rules or ai_led."
  }
}

# The Planner's task state (ADR 0083, proposed). Both apps read it: agent-runtime builds a
# follow-up into the whole request, and platform-api keeps each chat's task state.
variable "planner_task_state" {
  description = "Turn on the Planner's task state (PLANNER_TASK_STATE), for agent-runtime and platform-api: off answers as before, on keeps each chat's task for two hours and builds a follow-up into the whole request (ADR 0083)."
  type        = string
  default     = "off"

  validation {
    condition     = contains(["off", "on"], var.planner_task_state)
    error_message = "planner_task_state must be off or on."
  }
}

variable "team_time_zone" {
  description = "The zone the team works in, an IANA name such as Asia/Singapore (TEAM_TIME_ZONE). The Portal's times, a new schedule, the agents' today and the Jira days are in it, and n8n runs on it (GENERIC_TIMEZONE)."
  type        = string
  default     = "Asia/Singapore"

  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}$", var.team_time_zone)) && length(var.team_time_zone) <= 64
    error_message = "team_time_zone must be a time zone name, such as Asia/Singapore or Europe/London."
  }
}

# The first people (ADR 0030). platform-api reads them only while its People list is empty, so a
# later deploy cannot hand out roles. The rules match platform-api's startup check, so plan refuses
# what would stop it. Real addresses go in the azure-dev environment's variables, never in git.
# They are not secret. Sensitive only keeps the addresses out of Terraform's errors in the deploy log.

variable "first_operator" {
  description = "Work email of the first Operator (FIRST_OPERATOR). Needed on the first deploy, when the People list is empty."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = trimspace(var.first_operator) == "" || can(regex("^[^@,[:space:]]+@[^,[:space:]]*[.][^,[:space:]]*$", trimspace(var.first_operator)))
    error_message = "first_operator must be empty or one email address."
  }
}

variable "first_approvers" {
  description = "Work emails of the first two Approvers, separated by a comma (FIRST_APPROVERS). They must be two different people, and the first Operator may be one of them."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition = trimspace(var.first_approvers) == "" || (
      length([for email in split(",", var.first_approvers) : email if trimspace(email) != ""]) == 2 &&
      length(distinct([for email in split(",", var.first_approvers) : lower(trimspace(email)) if trimspace(email) != ""])) == 2
    )
    error_message = "first_approvers must name two different people, separated by a comma, so nobody has to approve their own work."
  }

  validation {
    condition = alltrue([
      for email in split(",", var.first_approvers) :
      can(regex("^[^@,[:space:]]+@[^,[:space:]]*[.][^,[:space:]]*$", trimspace(email))) if trimspace(email) != ""
    ])
    error_message = "Each address in first_approvers must be an email."
  }

  validation {
    condition     = (trimspace(var.first_operator) == "") == (trimspace(var.first_approvers) == "")
    error_message = "first_operator and first_approvers go together: one email, and two emails separated by a comma."
  }
}

# The first two Admins (ADR 0069). platform-api reads them only while nobody holds the Admin role,
# and refuses to start while nobody does, so the deploy that brings the role must set it. A named
# person who is not on the People list is added as an Admin.
variable "first_admins" {
  description = "Work emails of the first two Admins, separated by a comma (FIRST_ADMINS). They must be two different people. Needed on the deploy that brings the Admin role."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition = trimspace(var.first_admins) == "" || (
      length([for email in split(",", var.first_admins) : email if trimspace(email) != ""]) == 2 &&
      length(distinct([for email in split(",", var.first_admins) : lower(trimspace(email)) if trimspace(email) != ""])) == 2
    )
    error_message = "first_admins must name two different people, separated by a comma, because at least two people must be Admins."
  }

  validation {
    condition = alltrue([
      for email in split(",", var.first_admins) :
      can(regex("^[^@,[:space:]]+@[^,[:space:]]*[.][^,[:space:]]*$", trimspace(email))) if trimspace(email) != ""
    ])
    error_message = "Each address in first_admins must be an email."
  }
}

# Act as (ADR 0069, section 5). Off unless the deploy turns it on. platform-api refuses to start
# with it on unless the Portal's host is on its short list in code, so a new environment built
# from this folder never gets it by accident.
variable "act_as" {
  description = "Turn on Act as, so an Admin can switch people from the person menu (ACT_AS). Only for the Azure test environment, whose Portal host is on platform-api's list."
  type        = bool
  default     = false
}

variable "cosmos_serverless" {
  description = "False makes the Cosmos DB account on the free tier, which a subscription may have once. True makes it serverless, which has no free tier and bills each request. Use true only when the free tier is refused (ADR 0031)."
  type        = bool
  default     = false
}

variable "cosmos_location" {
  description = "Region for the Cosmos DB account. Empty uses location. Set it when the subscription's policy or Azure's capacity refuses Cosmos DB in location."
  type        = string
  default     = ""
}

variable "log_daily_quota_gb" {
  description = "Daily Log Analytics ingestion cap in GB."
  type        = number
  default     = 1
}

# The keys the platform makes in n8n for n8n's own blocks (ADR 0045, ENGINE-PLAN E16). Each must
# be a key the system itself shows can only read or post, or platform-api refuses it and says why.

variable "n8n_key_jira_token" {
  description = "Optional key for n8n's own Jira block (N8N_KEY_JIRA_TOKEN), kept in Key Vault as n8n-key-jira-token: a personal access token for Data Center, or an API token for Cloud with n8n_key_jira_email, of an account that may only browse. Empty with the practice Jira lends its browse-only account; empty with a real Jira makes no key."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.n8n_key_jira_token == "" || can(regex("^[!-~]+$", var.n8n_key_jira_token))
    error_message = "n8n_key_jira_token must be empty, or one line of plain letters, digits and symbols."
  }
}

variable "n8n_key_jira_url" {
  description = "Optional Jira the key reads (N8N_KEY_JIRA_URL). Empty reads jira_base_url. https only."
  type        = string
  default     = ""

  validation {
    condition     = var.n8n_key_jira_url == "" || can(regex("^https://[^\\s?#]+$", var.n8n_key_jira_url))
    error_message = "n8n_key_jira_url must be empty, or an https address with no query or fragment."
  }
}

variable "n8n_key_jira_email" {
  description = "The account's email for a Cloud Jira key (N8N_KEY_JIRA_EMAIL). Not secret."
  type        = string
  default     = ""
}

variable "n8n_key_github_token" {
  description = "Optional key for n8n's own GitHub block (N8N_KEY_GITHUB_TOKEN), kept in Key Vault as n8n-key-github-token: a classic token with read scopes only, or none, which reads public repositories. GitHub does not say what a fine-grained token may do, so platform-api refuses one."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.n8n_key_github_token == "" || can(regex("^[!-~]+$", var.n8n_key_github_token))
    error_message = "n8n_key_github_token must be empty, or one line of plain letters, digits and symbols."
  }
}

variable "n8n_key_github_url" {
  description = "Optional GitHub API the key reads (N8N_KEY_GITHUB_URL), for GitHub Enterprise. Empty is https://api.github.com."
  type        = string
  default     = ""

  validation {
    condition     = var.n8n_key_github_url == "" || can(regex("^https://[^\\s?#]+$", var.n8n_key_github_url))
    error_message = "n8n_key_github_url must be empty, or an https address with no query or fragment."
  }
}

variable "n8n_key_slack_token" {
  description = "Optional key for n8n's own Slack block (N8N_KEY_SLACK_TOKEN), kept in Key Vault as n8n-key-slack-token: a bot token with chat:write, and only scopes that read the lists of channels and people."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = var.n8n_key_slack_token == "" || can(regex("^[!-~]+$", var.n8n_key_slack_token))
    error_message = "n8n_key_slack_token must be empty, or one line of plain letters, digits and symbols."
  }
}

# Langfuse (ADR 0050). Off, plan makes nothing for it, and agent-runtime and platform-api get no
# Langfuse setting, so tracing stays off. infra/README.md says what a person does before turning it on.

variable "langfuse_enabled" {
  description = "True makes the Langfuse VM with its storage, database, secrets and alerts, and gives agent-runtime and platform-api Langfuse's keys and address. False makes none of them."
  type        = bool
  default     = false

  validation {
    condition     = !var.langfuse_enabled || can(regex("^https://login\\.microsoftonline\\.com/[0-9a-fA-F-]{36}/", var.oidc_issuer))
    error_message = "Langfuse's Entra app takes its tenant from oidc_issuer, which must then be https://login.microsoftonline.com/<tenant-id>/v2.0."
  }
}

# Sensitive only keeps the address out of Terraform's errors in the public deploy log.
variable "langfuse_owner_email" {
  description = "Work email of the team lead, whom Langfuse makes its organization's Owner at first start (LANGFUSE_INIT_USER_EMAIL). They sign in with Entra ID under this email. Needed with langfuse_enabled."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = !var.langfuse_enabled || can(regex("^[^@,\"$[:space:]]+@[^,\"$[:space:]]*[.][^,\"$[:space:]]*$", trimspace(var.langfuse_owner_email)))
    error_message = "langfuse_owner_email must be one email address when langfuse_enabled is true."
  }
}

variable "deploy_principal_object_id" {
  description = "Object ID of the deploy workflow's identity, id-wab-deploy, which gets run-command on the Langfuse VM. Terraform does not take it from whoever runs apply, so a person applying from a laptop never gets the role. infra/bootstrap/setup-azure.sh prints it. Needed with langfuse_enabled."
  type        = string
  default     = ""

  validation {
    condition     = !var.langfuse_enabled || can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.deploy_principal_object_id))
    error_message = "deploy_principal_object_id must be the deploy identity's object ID, a GUID, when langfuse_enabled is true."
  }
}

variable "langfuse_entra_client_id" {
  description = "Application (client) ID of Langfuse's own Entra app registration (AUTH_AZURE_AD_CLIENT_ID), which only the team's group may use. A person puts its secret in Key Vault as langfuse-entra-client-secret. Needed with langfuse_enabled."
  type        = string
  default     = ""

  validation {
    condition     = !var.langfuse_enabled || can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.langfuse_entra_client_id))
    error_message = "langfuse_entra_client_id must be an Application (client) ID, such as 11111111-2222-3333-4444-555555555555, when langfuse_enabled is true."
  }
}

# The addresses are not secret, but they point at people, and the deploy logs are public.
variable "langfuse_allowed_ips" {
  description = "The team's public IPv4 addresses or ranges, separated by commas, that may reach Langfuse on port 443, such as 203.0.113.7,198.51.100.0/24. One address means that address alone (/32). The apps' own outbound addresses are always allowed. Empty lets in only the apps."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition = alltrue([
      for entry in split(",", var.langfuse_allowed_ips) :
      can(regex("^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])[.]){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])(/(1[6-9]|2[0-9]|3[0-2]))?$", trimspace(entry)))
      if trimspace(entry) != ""
    ])
    error_message = "Each entry in langfuse_allowed_ips must be an IPv4 address, such as 203.0.113.7, or a range of /16 or narrower, such as 198.51.100.0/24."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.langfuse_allowed_ips) :
      try(cidrhost(trimspace(entry), 0) == split("/", trimspace(entry))[0], true)
      if strcontains(entry, "/")
    ])
    error_message = "A range in langfuse_allowed_ips must start at its first address, such as 198.51.100.0/24, not 198.51.100.7/24."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.langfuse_allowed_ips) :
      !anytrue([
        for private in ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"] :
        try(cidrhost("${split("/", trimspace(entry))[0]}/${split("/", private)[1]}", 0) == split("/", private)[0], false)
      ])
      if trimspace(entry) != ""
    ])
    error_message = "langfuse_allowed_ips must hold public addresses. Addresses such as 10.x, 172.16.x to 172.31.x, 192.168.x and 100.64.x to 100.127.x are inside a network, so Azure never sees them. Use the address that a \"what is my IP\" page shows."
  }
}

variable "langfuse_alert_email" {
  description = "Email that the Langfuse VM's CPU credit and disk alerts go to. Empty sends them nowhere, and they show only in Azure Monitor."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = trimspace(var.langfuse_alert_email) == "" || can(regex("^[^@,\"$[:space:]]+@[^,\"$[:space:]]*[.][^,\"$[:space:]]*$", trimspace(var.langfuse_alert_email)))
    error_message = "langfuse_alert_email must be empty or one email address."
  }
}

# Prometheus and Grafana (ADR 0073). Off, plan makes nothing for them, no app opens its metrics port, and
# agent-runtime and the Portal still sleep. infra/README.md says what a person does before turning it on.

variable "service_health_enabled" {
  description = "True makes the service-health app with Prometheus and Grafana, its keys and its email alert, opens each app's metrics port inside the environment, and keeps agent-runtime and the Portal awake. False makes none of them."
  type        = bool
  default     = false

  validation {
    condition     = !var.service_health_enabled || can(regex("^https://login\\.microsoftonline\\.com/[0-9a-fA-F-]{36}/", var.oidc_issuer))
    error_message = "Grafana's Entra app takes its tenant from oidc_issuer, which must then be https://login.microsoftonline.com/<tenant-id>/v2.0."
  }
}

variable "service_health_image_tag" {
  description = "Tag of our Prometheus and Grafana images: the git hash of the folder deploy/service-health, not the commit's. So a deploy that leaves the folder alone doesn't restart the app and lose its numbers. The deploy workflow sets it. Needed with service_health_enabled."
  type        = string
  default     = ""

  validation {
    condition     = !var.service_health_enabled || can(regex("^[0-9a-f]{40}$", var.service_health_image_tag))
    error_message = "service_health_image_tag must be what git rev-parse HEAD:deploy/service-health prints, when service_health_enabled is true."
  }
}

variable "service_health_entra_client_id" {
  description = "Application (client) ID of Grafana's own Entra app registration. A person puts its secret in Key Vault as grafana-entra-client-secret. Needed with service_health_enabled."
  type        = string
  default     = ""

  validation {
    condition     = !var.service_health_enabled || can(regex("^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", var.service_health_entra_client_id))
    error_message = "service_health_entra_client_id must be an Application (client) ID, such as 11111111-2222-3333-4444-555555555555, when service_health_enabled is true."
  }
}

# The addresses are not secret, but they point at people, and the deploy logs are public.
variable "service_health_allowed_ips" {
  description = "The team's public IPv4 addresses or ranges, separated by commas, that may open Grafana, such as 203.0.113.7,198.51.100.0/24. One address means that address alone (/32). Empty keeps Grafana closed to the internet. Alerts still reach Teams."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition = alltrue([
      for entry in split(",", var.service_health_allowed_ips) :
      can(regex("^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])[.]){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])(/(1[6-9]|2[0-9]|3[0-2]))?$", trimspace(entry)))
      if trimspace(entry) != ""
    ])
    error_message = "Each entry in service_health_allowed_ips must be an IPv4 address, such as 203.0.113.7, or a range of /16 or narrower, such as 198.51.100.0/24."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.service_health_allowed_ips) :
      try(cidrhost(trimspace(entry), 0) == split("/", trimspace(entry))[0], true)
      if strcontains(entry, "/")
    ])
    error_message = "A range in service_health_allowed_ips must start at its first address, such as 198.51.100.0/24, not 198.51.100.7/24."
  }

  validation {
    condition = alltrue([
      for entry in split(",", var.service_health_allowed_ips) :
      !anytrue([
        for private in ["0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"] :
        try(cidrhost("${split("/", trimspace(entry))[0]}/${split("/", private)[1]}", 0) == split("/", private)[0], false)
      ])
      if trimspace(entry) != ""
    ])
    error_message = "service_health_allowed_ips must hold public addresses. Addresses such as 10.x, 172.16.x to 172.31.x, 192.168.x and 100.64.x to 100.127.x are inside a network, so Azure never sees them. Use the address that a \"what is my IP\" page shows."
  }
}

variable "service_health_alert_email" {
  description = "Email that Azure writes to when Prometheus and Grafana themselves are down. Nothing else says so, so it is needed with service_health_enabled."
  type        = string
  default     = ""
  sensitive   = true

  validation {
    condition     = !var.service_health_enabled || can(regex("^[^@,\"$[:space:]]+@[^,\"$[:space:]]*[.][^,\"$[:space:]]*$", trimspace(var.service_health_alert_email)))
    error_message = "service_health_alert_email must be one email address when service_health_enabled is true."
  }
}

# The simulation n8n (ADR 0054, simulation.tf). Off, Terraform makes none of it. Turning it on
# also needs the deploy to push mock GitHub's image and run the simulation's jobs, which it does
# not do yet. infra/README.md lists the steps.

variable "enable_simulation" {
  description = "True makes the simulation n8n: its own network, Container Apps environment, PostgreSQL, n8n, task runner, mock GitHub and jobs, with keys of its own and none of the platform's. False makes none of them."
  type        = bool
  default     = false
}
