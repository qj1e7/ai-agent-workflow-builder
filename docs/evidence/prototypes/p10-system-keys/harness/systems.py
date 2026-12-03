"""The sketch's 21 systems (docs/design/chat-first/prototype.html, CAT and SYS_ORDER), the n8n
credential type each one maps to, the fields the sketch draws, and made-up data that points the key
at the stand-in. `tok` is a made-up key value: p10good-... passes the stand-in, p10bad-... fails."""

from dataclasses import dataclass
from typing import Callable

S = "http://stand-in:8080"


@dataclass(frozen=True)
class System:
    key: str
    said: str
    kind: str
    sketch: tuple[str, ...]
    data: Callable[[str], dict]
    why: str = ""
    """Why this n8n type, when there was a choice."""


def oauth(tok: str) -> dict:
    return {"clientId": "p10-client", "clientSecret": tok}


SYSTEMS: tuple[System, ...] = (
    System("jira", "Jira", "jiraSoftwareCloudApi", ("Address", "Email", "API token"),
           lambda t: {"domain": S, "email": "p10@example.com", "apiToken": t},
           "Cloud key with an API token, as the sketch asks; jiraSoftwareServerPatApi is the Data Center one"),
    System("gitlab", "GitLab", "gitlabApi", ("Server address", "Access token"),
           lambda t: {"server": S, "accessToken": t}),
    System("teams", "Microsoft Teams", "microsoftTeamsOAuth2Api", ("Sign in with Microsoft",), oauth,
           "n8n's Teams block takes only this sign-in key"),
    System("slack", "Slack", "slackApi", ("Bot token",), lambda t: {"accessToken": t}),
    System("servicenow", "ServiceNow", "serviceNowBasicApi", ("Instance address", "User name", "Password"),
           lambda t: {"subdomain": "p10", "user": "p10-user", "password": t}),
    System("zendesk", "Zendesk", "zendeskApi", ("Address", "Email", "API token"),
           lambda t: {"subdomain": "p10", "email": "p10@example.com", "apiToken": t}),
    System("confluence", "Confluence", "confluenceCloudOAuth2Api", ("Web address", "Email", "API token"), oauth,
           "the only key n8n's Confluence block takes"),
    System("sheets", "Google Sheets", "googleSheetsOAuth2Api", ("Sign in with Google",), oauth),
    System("notion", "Notion", "notionApi", ("Integration token",), lambda t: {"apiKey": t}),
    System("airtable", "Airtable", "airtableTokenApi", ("Access token",), lambda t: {"accessToken": t},
           "airtableApi, the API-key one, is deprecated"),
    System("pagerduty", "PagerDuty", "pagerDutyApi", ("API key",), lambda t: {"apiToken": t}),
    System("hubspot", "HubSpot", "hubspotAppToken", ("Access token",), lambda t: {"appToken": t},
           "the private-app token, as the sketch's one field"),
    System("outlook", "Outlook", "microsoftOutlookOAuth2Api", ("Sign in with Microsoft",), oauth),
    System("linear", "Linear", "linearApi", ("API key",), lambda t: {"apiKey": t}),
    System("asana", "Asana", "asanaApi", ("Access token",), lambda t: {"accessToken": t}),
    System("trello", "Trello", "trelloApi", ("API key", "Token"),
           lambda t: {"apiKey": t.replace("-", "k-", 1), "apiToken": t}),
    System("salesforce", "Salesforce", "salesforceOAuth2Api", ("Sign in with Salesforce",), oauth),
    System("datadog", "Datadog", "datadogApi", ("Site", "API key", "Application key"),
           lambda t: {"url": S, "apiKey": t, "appKey": t.replace("-", "a-", 1)}),
    System("sentry", "Sentry", "sentryIoServerApi", ("Address", "Auth token"),
           lambda t: {"url": S, "token": t}, "the self-hosted key, which has an address as the sketch does"),
    System("postgres", "Postgres", "postgres", ("Host", "Database", "User name", "Password"),
           lambda t: {"host": "postgres", "database": "n8n", "user": "p10reader", "password": t, "port": 5432}),
    System("github", "GitHub", "githubApi", ("Access token",), lambda t: {"server": S, "accessToken": t}),
)

BY_KEY = {s.key: s for s in SYSTEMS}

PLATFORM_FIELDS = frozenset({"allowedHttpRequestDomains", "allowedDomains", "oauthTokenData"})
"""Fields n8n adds to keys that the platform would set itself, never a person."""
DRAWN_KINDS = frozenset({"string", "number", "boolean", "options"})
