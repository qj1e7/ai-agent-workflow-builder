import re
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from platform_api.auth import ConfigError
from platform_api.settings import (
    ConfluencePage,
    Context,
    CosmosSettings,
    DatabaseUrls,
    FirstPeople,
    LangfuseSettings,
    SimulationSettings,
    answers_per_minute_from_env,
    blocks_api_from_env,
    bootstrap_settings_from_env,
    confluence_pages_from_env,
    first_admins_from_env,
    first_people_from_env,
    max_body_bytes_from_env,
    n8n_owner_from_env,
    sandbox_editor_off_warning,
    settings_from_env,
)
from tests.support import LOCAL_ENV

COSMOS = {"COSMOS_ENDPOINT": "http://cosmos:8081", "COSMOS_KEY": "a2V5"}


def test_readers_use_postgresql_and_nothing_is_copied_without_cosmos_db():
    settings = settings_from_env(LOCAL_ENV)
    assert (settings.activity_reader, settings.cosmos) == ("postgres", None)


def test_cosmos_db_settings_copy_the_log_while_readers_stay_on_postgresql():
    settings = settings_from_env({**LOCAL_ENV, **COSMOS})
    assert settings.activity_reader == "postgres"
    assert settings.cosmos == CosmosSettings(endpoint="http://cosmos:8081", key="a2V5")


def test_activity_reader_cosmos_moves_the_readers():
    settings = settings_from_env({**LOCAL_ENV, **COSMOS, "ACTIVITY_READER": "cosmos"})
    assert settings.activity_reader == "cosmos"


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        pytest.param({"ACTIVITY_READER": "cosmos"}, "COSMOS_ENDPOINT", id="cosmos without one"),
        pytest.param({"ACTIVITY_READER": "mongo"}, "postgres or cosmos", id="unknown reader"),
        pytest.param({"COSMOS_ENDPOINT": "http://cosmos:8081"}, "COSMOS_KEY", id="no key"),
        pytest.param({"COSMOS_KEY": "a2V5"}, "COSMOS_ENDPOINT", id="key without endpoint"),
    ],
)
def test_bad_activity_settings_refuse_to_start(env: dict[str, str], reason: str):
    with pytest.raises(ConfigError, match=reason):
        settings_from_env({**LOCAL_ENV, **env})


@pytest.mark.parametrize("raw", [None, "", "  ", " , "])
def test_first_admins_unset_or_blank_names_nobody(raw: str | None):
    env = {} if raw is None else {"FIRST_ADMINS": raw}
    assert first_admins_from_env(env) is None
    assert settings_from_env({**LOCAL_ENV, **env}).first_admins is None


def test_first_admins_names_two_people():
    env = {"FIRST_ADMINS": " Jo.Tan@ncs.example , mei@ncs.example "}
    assert first_admins_from_env(env) == ("Jo.Tan@ncs.example", "mei@ncs.example")
    assert settings_from_env({**LOCAL_ENV, **env}).first_admins == (
        "Jo.Tan@ncs.example",
        "mei@ncs.example",
    )


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        pytest.param("jo@ncs.example", "two different people", id="one"),
        pytest.param("a@ncs.example,b@ncs.example,c@ncs.example", "two different", id="three"),
        pytest.param("jo@ncs.example,JO@ncs.example", "two different people", id="same twice"),
        pytest.param("jo@ncs.example,mei", "'mei' in FIRST_ADMINS is not an email", id="no @"),
        pytest.param("jo@ncs.example,mei@ncs", "is not an email", id="no dot"),
    ],
)
def test_first_admins_that_cannot_work_refuse_to_start(raw: str, reason: str):
    with pytest.raises(ConfigError, match=reason):
        settings_from_env({**LOCAL_ENV, "FIRST_ADMINS": raw})


@pytest.mark.parametrize("operator,approvers", [("", ""), ("  ", " , ")])
def test_first_people_unset_or_blank_names_nobody(operator: str, approvers: str):
    env = {"FIRST_OPERATOR": operator, "FIRST_APPROVERS": approvers}
    assert first_people_from_env(env) is None
    assert settings_from_env({**LOCAL_ENV, **env}).first_people is None


def test_first_people_names_an_operator_and_two_approvers():
    env = {
        "FIRST_OPERATOR": " Jo.Tan@ncs.example ",
        "FIRST_APPROVERS": " mei@ncs.example , lee@ncs.example ",
    }
    expected = FirstPeople("Jo.Tan@ncs.example", ("mei@ncs.example", "lee@ncs.example"))
    assert first_people_from_env(env) == expected
    assert settings_from_env({**LOCAL_ENV, **env}).first_people == expected


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"FIRST_OPERATOR": "jo@ncs.example"}, id="operator only"),
        pytest.param({"FIRST_APPROVERS": "mei@ncs.example,lee@ncs.example"}, id="approvers only"),
    ],
)
def test_first_people_requires_operator_and_approvers_together(env: dict[str, str]):
    with pytest.raises(ConfigError, match="FIRST_OPERATOR and FIRST_APPROVERS go together"):
        settings_from_env({**LOCAL_ENV, **env})


@pytest.mark.parametrize(
    "approvers",
    [
        pytest.param("mei@ncs.example", id="one approver"),
        pytest.param("mei@ncs.example,lee@ncs.example,kim@ncs.example", id="three approvers"),
        pytest.param("mei@ncs.example,MEI@ncs.example", id="same approver twice"),
    ],
)
def test_first_people_requires_two_different_approvers(approvers: str):
    with pytest.raises(ConfigError, match="FIRST_APPROVERS must name two different people"):
        settings_from_env(
            {
                **LOCAL_ENV,
                "FIRST_OPERATOR": "jo@ncs.example",
                "FIRST_APPROVERS": approvers,
            }
        )


@pytest.mark.parametrize(
    "operator,approvers,invalid",
    [
        pytest.param(
            "not-an-email",
            "mei@ncs.example,lee@ncs.example",
            "not-an-email",
            id="bad operator",
        ),
        pytest.param("jo@ncs.example", "mei@ncs,lee@ncs.example", "mei@ncs", id="bad approver"),
    ],
)
def test_first_people_requires_email_shaped_names(operator: str, approvers: str, invalid: str):
    message = f"{invalid!r} in FIRST_OPERATOR or FIRST_APPROVERS is not an email"
    with pytest.raises(ConfigError, match=re.escape(message)):
        settings_from_env(
            {
                **LOCAL_ENV,
                "FIRST_OPERATOR": operator,
                "FIRST_APPROVERS": approvers,
            }
        )


@pytest.mark.parametrize(
    "context,expected",
    [
        ("builder", "postgresql://builder"),
        ("orchestration", "postgresql://orchestration"),
        ("monitoring", "postgresql://monitoring"),
    ],
)
def test_database_urls_pick_the_url_for_each_context(context: Context, expected: str):
    urls = DatabaseUrls(
        "postgresql://builder",
        "postgresql://orchestration",
        "postgresql://monitoring",
    )
    assert urls.for_context(context) == expected


def test_max_body_bytes_uses_the_default_or_a_positive_integer():
    assert max_body_bytes_from_env({}) > 0
    assert max_body_bytes_from_env({"MAX_BODY_BYTES": "2048"}) == 2048


@pytest.mark.parametrize("raw", ["zero", "0", "-1", "1.5"])
def test_max_body_bytes_refuses_non_positive_or_non_integer_values(raw: str):
    with pytest.raises(ConfigError, match="whole number of bytes above 0"):
        max_body_bytes_from_env({"MAX_BODY_BYTES": raw})


def test_confluence_pages_ignore_blank_entries_and_keep_id_and_title():
    assert confluence_pages_from_env(" ; 123456 = Software inventory ; ") == (
        ConfluencePage("123456", "Software inventory"),
    )


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("not-an-entry", id="missing equals"),
        pytest.param("x=Inventory", id="invalid id"),
        pytest.param("123456=", id="empty title"),
        pytest.param("123456=Two\nlines", id="multiline title"),
        pytest.param("123456=" + "x" * 256, id="title too long"),
        pytest.param("123456=Inventory; 123456=Other", id="duplicate id"),
        pytest.param("123456=Inventory; 654321= inventory ", id="duplicate title"),
    ],
)
def test_confluence_pages_refuse_invalid_or_duplicate_entries(raw: str):
    with pytest.raises(ConfigError):
        confluence_pages_from_env(raw)


def test_planner_answer_limit_uses_a_positive_configured_value():
    assert answers_per_minute_from_env({}) > 0
    assert answers_per_minute_from_env({"PLANNER_ANSWERS_PER_MINUTE": "17"}) == 17


@pytest.mark.parametrize("raw", ["0", "-1", "1.5", "many"])
def test_planner_answer_limit_refuses_invalid_values(raw: str):
    with pytest.raises(ConfigError, match="whole number of at least 1"):
        answers_per_minute_from_env({"PLANNER_ANSWERS_PER_MINUTE": raw})


def test_n8n_owner_requires_both_values_or_neither():
    assert n8n_owner_from_env({}) is None
    owner = n8n_owner_from_env(
        {"N8N_OWNER_EMAIL": "owner@example.com", "N8N_OWNER_PASSWORD": "made-up"}
    )
    assert owner is not None
    assert (owner.email, owner.password) == ("owner@example.com", "made-up")
    for env in (
        {"N8N_OWNER_EMAIL": "owner@example.com"},
        {"N8N_OWNER_PASSWORD": "made-up"},
    ):
        with pytest.raises(ConfigError, match="N8N_OWNER_EMAIL and N8N_OWNER_PASSWORD go together"):
            n8n_owner_from_env(env)


def test_blocks_api_needs_its_own_plain_http_port_and_no_extra_url_parts():
    assert blocks_api_from_env({}) is None
    api = blocks_api_from_env(
        {"WAB_API_URL": "http://blocks-api:8001", "WAB_API_OWN_NETWORK": "true"}
    )
    assert api is not None
    assert (api.url, api.host, api.port, api.own_network) == (
        "http://blocks-api:8001",
        "blocks-api",
        8001,
        True,
    )
    for raw in (
        "https://blocks-api:8001",
        "http://blocks-api",
        "http://blocks-api:bad",
        "http://blocks-api:8000",
        "http://blocks-api:9464",
        "http://blocks-api:8001/path",
        "http://blocks-api:8001?query=1",
        "http://user@blocks-api:8001",
    ):
        with pytest.raises(ConfigError, match="WAB_API_URL must be plain http"):
            blocks_api_from_env({"WAB_API_URL": raw})
    with pytest.raises(ConfigError, match="WAB_API_OWN_NETWORK takes true or nothing"):
        blocks_api_from_env(
            {"WAB_API_URL": "http://blocks-api:8001", "WAB_API_OWN_NETWORK": "false"}
        )


def test_teams_stays_the_practice_copy_until_a_webhook_is_set():
    settings = settings_from_env(LOCAL_ENV)
    assert (settings.teams_channel, settings.teams_webhook_url) == ("CODESparks Ops", None)


def test_a_teams_webhook_and_channel_name_come_from_the_environment():
    hook = "https://prod.example.logic.azure.com/workflows/abc/triggers/manual/run?sig=x"
    settings = settings_from_env(
        {**LOCAL_ENV, "TEAMS_WEBHOOK_URL": hook, "TEAMS_CHANNEL": "CODESparks Support"}
    )
    assert (settings.teams_channel, settings.teams_webhook_url) == ("CODESparks Support", hook)


@pytest.mark.parametrize("hook", ["http://hook.example/run?sig=x", "hook.example", "https://"])
def test_a_teams_webhook_that_is_not_https_refuses_to_start(hook: str):
    with pytest.raises(ConfigError, match="TEAMS_WEBHOOK_URL must be the https:// address"):
        settings_from_env({**LOCAL_ENV, "TEAMS_WEBHOOK_URL": hook})


def test_a_second_webhook_for_team_requests_is_optional_and_must_be_https():
    assert settings_from_env(LOCAL_ENV).teams_requests_webhook_url is None
    hook = "https://prod.example.logic.azure.com/workflows/abc/triggers/manual/run?sig=y"
    settings = settings_from_env({**LOCAL_ENV, "TEAMS_REQUESTS_WEBHOOK_URL": hook})
    assert (settings.teams_webhook_url, settings.teams_requests_webhook_url) == (None, hook)
    with pytest.raises(ConfigError, match="TEAMS_REQUESTS_WEBHOOK_URL must be the https://"):
        settings_from_env({**LOCAL_ENV, "TEAMS_REQUESTS_WEBHOOK_URL": "http://hook.example/run"})


TELL_FLOW = "https://prod.example.logic.azure.com/workflows/tell/triggers/manual/run?sig=z"


def test_the_tell_flow_comes_with_the_teams_email_list():
    settings = settings_from_env(
        {
            **LOCAL_ENV,
            "TEAMS_TELL_WEBHOOK_URL": TELL_FLOW,
            "TELL_EMAIL_TO": " a@x.example, b@x.example",
        }
    )
    assert settings.tell_email_to == ("a@x.example", "b@x.example")
    assert settings_from_env(LOCAL_ENV).tell_email_to == ()
    with pytest.raises(ConfigError, match="TEAMS_TELL_WEBHOOK_URL needs TELL_EMAIL_TO"):
        settings_from_env({**LOCAL_ENV, "TEAMS_TELL_WEBHOOK_URL": TELL_FLOW})


@pytest.mark.parametrize("bad", ["ops", "ops@local", "a@x.example; b@x.example", "a b@x.example"])
def test_an_address_on_the_teams_email_list_must_be_one_email(bad: str):
    with pytest.raises(ConfigError, match="in TELL_EMAIL_TO is not an email"):
        settings_from_env({**LOCAL_ENV, "TELL_EMAIL_TO": bad})


def test_practice_systems_are_on_and_the_watchlist_writes_to_mock_by_default():
    settings = settings_from_env(LOCAL_ENV)
    assert settings.practice_systems is True
    assert settings.watchlist_jira_project == "MOCK"


@pytest.mark.parametrize(
    ("raw", "on"), [("on", True), ("off", False), (" OFF ", False), ("", True)]
)
def test_practice_systems_take_on_or_off(raw: str, on: bool):
    env = {**LOCAL_ENV, **REAL_JIRA, "PRACTICE_SYSTEMS": raw}
    assert settings_from_env(env).practice_systems is on


def test_practice_systems_refuse_any_other_word():
    with pytest.raises(ConfigError, match="PRACTICE_SYSTEMS takes on or off"):
        settings_from_env({**LOCAL_ENV, "PRACTICE_SYSTEMS": "yes"})


@pytest.mark.parametrize("project", ["OPS", "AB_1", "AB", "A" + "B" * 254])
def test_the_watchlist_project_takes_any_jira_project_key(project: str):
    settings = settings_from_env({**LOCAL_ENV, "WATCHLIST_JIRA_PROJECT": project})
    assert settings.watchlist_jira_project == project


@pytest.mark.parametrize("project", ["ops", "1AB", "_AB", "AB-1", "A B", "A", "A" + "B" * 255])
def test_the_watchlist_project_refuses_what_jira_would(project: str):
    with pytest.raises(ConfigError, match="WATCHLIST_JIRA_PROJECT"):
        settings_from_env({**LOCAL_ENV, "WATCHLIST_JIRA_PROJECT": project})


REAL_JIRA = {"JIRA_BASE_URL": "https://jira.example.com/", "JIRA_API_TOKEN": "pat-123"}


def test_without_a_jira_address_the_platform_uses_the_practice_jira():
    jira = settings_from_env(LOCAL_ENV).jira
    assert jira.practice and jira.base_url is None
    assert (jira.flavor, jira.issue_type) == ("datacenter", "Task")
    assert jira.browse_url == "/jira/{key}"


def test_a_data_center_jira_needs_only_its_address_and_a_token():
    jira = settings_from_env({**LOCAL_ENV, **REAL_JIRA}).jira
    assert not jira.practice
    assert (jira.base_url, jira.flavor, jira.token) == (
        "https://jira.example.com",
        "datacenter",
        "pat-123",
    )
    assert jira.browse_url == "https://jira.example.com/browse/{key}"


def test_a_cloud_jira_takes_an_email_an_issue_type_and_a_browse_address():
    env = {
        **LOCAL_ENV,
        **REAL_JIRA,
        "JIRA_API_FLAVOR": "cloud",
        "JIRA_EMAIL": "bot@example.com",
        "JIRA_ISSUE_TYPE": "Story",
        "JIRA_BROWSE_URL": "https://jira.example.com/jira/browse/{key}",
    }
    jira = settings_from_env(env).jira
    assert (jira.flavor, jira.email, jira.issue_type) == ("cloud", "bot@example.com", "Story")
    assert jira.browse_url == "https://jira.example.com/jira/browse/{key}"


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        pytest.param({"JIRA_API_FLAVOR": "server"}, "datacenter or cloud", id="unknown flavor"),
        pytest.param(
            {"JIRA_BASE_URL": "https://jira.example.com"}, "JIRA_API_TOKEN", id="no token"
        ),
        pytest.param({**REAL_JIRA, "JIRA_BASE_URL": "http://jira.example.com"}, "https", id="http"),
        pytest.param(
            {**REAL_JIRA, "JIRA_BASE_URL": "https://jira.example.com/?a=1"}, "query", id="query"
        ),
        pytest.param({**REAL_JIRA, "JIRA_API_FLAVOR": "cloud"}, "JIRA_EMAIL", id="cloud no email"),
        pytest.param(
            {**REAL_JIRA, "JIRA_BROWSE_URL": "https://j.example.com/"}, "{key}", id="no key"
        ),
        pytest.param({**REAL_JIRA, "JIRA_ISSUE_TYPE": " "}, "JIRA_ISSUE_TYPE", id="blank type"),
        pytest.param({"PRACTICE_SYSTEMS": "off"}, "JIRA_BASE_URL", id="no Jira at all"),
        pytest.param({**REAL_JIRA, "JIRA_API_TOKEN": "pat-tökén"}, "JIRA_API_TOKEN", id="accent"),
        pytest.param({**REAL_JIRA, "JIRA_API_TOKEN": "pat 123"}, "JIRA_API_TOKEN", id="space"),
    ],
)
def test_jira_settings_that_cannot_work_refuse_to_start(env: dict[str, str], reason: str):
    with pytest.raises(ConfigError, match=re.escape(reason)):
        settings_from_env({**LOCAL_ENV, **env})


def test_a_real_jira_with_practice_systems_off_starts():
    settings = settings_from_env({**LOCAL_ENV, **REAL_JIRA, "PRACTICE_SYSTEMS": "off"})
    assert not settings.practice_systems and not settings.jira.practice


def test_the_team_works_in_singapore_unless_team_time_zone_says_otherwise():
    assert settings_from_env(LOCAL_ENV).team_time_zone == ZoneInfo("Asia/Singapore")
    london = settings_from_env({**LOCAL_ENV, "TEAM_TIME_ZONE": " Europe/London "})
    assert london.team_time_zone == ZoneInfo("Europe/London")


@pytest.mark.parametrize("zone", ["Singapore Time", "Mars/Olympus", "../etc/passwd", "+08:00"])
def test_a_team_time_zone_that_is_not_a_zone_name_refuses_to_start(zone: str):
    with pytest.raises(ConfigError, match="TEAM_TIME_ZONE"):
        settings_from_env({**LOCAL_ENV, "TEAM_TIME_ZONE": zone})


def test_the_node_key_and_start_secret_are_read_and_no_node_call_is_taken_without_them():
    unset = settings_from_env(LOCAL_ENV)
    assert (unset.node_key, unset.start_secret) == (None, None)
    both = settings_from_env({**LOCAL_ENV, "WAB_NODE_KEY": " nk ", "WAB_START_SECRET": "ss"})
    assert (both.node_key, both.start_secret) == ("nk", "ss")


LANGFUSE = {
    "LANGFUSE_BASE_URL": "http://langfuse-web:3000/",
    "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
    "LANGFUSE_SECRET_KEY": "sk-lf-1",
}


def test_tracing_is_off_and_names_nobody_unless_set():
    settings = settings_from_env(LOCAL_ENV)
    assert (settings.langfuse, settings.trace_pseudonym_key) == (None, None)


def test_the_three_langfuse_settings_turn_the_scores_on():
    settings = settings_from_env(
        {**LOCAL_ENV, **LANGFUSE, "LANGFUSE_TRACING_ENVIRONMENT": "azure-dev"}
    )
    assert settings.langfuse == LangfuseSettings(
        base_url="http://langfuse-web:3000",
        public_key="pk-lf-1",
        secret_key="sk-lf-1",
        environment="azure-dev",
    )


def test_the_pseudonym_key_is_read_on_its_own():
    settings = settings_from_env({**LOCAL_ENV, "TRACE_PSEUDONYM_KEY": "k3y"})
    assert (settings.langfuse, settings.trace_pseudonym_key) == (None, "k3y")


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        pytest.param({"LANGFUSE_BASE_URL": ""}, "go together", id="no address"),
        pytest.param({"LANGFUSE_PUBLIC_KEY": ""}, "go together", id="no public key"),
        pytest.param({"LANGFUSE_SECRET_KEY": ""}, "go together", id="no secret key"),
        pytest.param(
            {"LANGFUSE_BASE_URL": "http://langfuse.example"}, "https", id="plain http outside"
        ),
        pytest.param({"LANGFUSE_SECRET_KEY": "sk lf"}, "Paste it again", id="space in a key"),
        pytest.param(
            {"LANGFUSE_TRACING_ENVIRONMENT": "Prod"}, "lower case", id="capital in environment"
        ),
        pytest.param(
            {"LANGFUSE_TRACING_ENVIRONMENT": "langfuse-dev"}, "langfuse", id="reserved environment"
        ),
    ],
)
def test_langfuse_settings_that_cannot_work_refuse_to_start(env: dict[str, str], reason: str):
    with pytest.raises(ConfigError, match=reason):
        settings_from_env({**LOCAL_ENV, **LANGFUSE, **env})


SECRETS = {
    "DATABASE_URL_BUILDER": "postgresql://wab_builder:db-secret-1@db/platform",
    "DATABASE_URL_ORCHESTRATION": "postgresql://wab_orchestration:db-secret-2@db/platform",
    "DATABASE_URL_MONITORING": "postgresql://wab_monitoring:db-secret-3@db/platform",
    "AGENT_API_KEY": "agent-secret",
    "STEP_KEY": "step-secret",
    "CALLBACK_SIGNING_KEY": "callback-secret",
    "TEAMS_WEBHOOK_URL": "https://teams.example/hook?sig=teams-secret",
    "TEAMS_REQUESTS_WEBHOOK_URL": "https://teams.example/hook?sig=requests-secret",
    "TEAMS_TELL_WEBHOOK_URL": "https://teams.example/hook?sig=tell-secret",
    "TELL_EMAIL_TO": "ops@example.com",
    "SETTINGS_ENCRYPTION_KEY": "encryption-secret",
    "COSMOS_ENDPOINT": "https://cosmos.example:8081",
    "COSMOS_KEY": "cosmos-secret",
    "JIRA_BASE_URL": "https://jira.example",
    "JIRA_API_TOKEN": "jira-secret",
    "WAB_NODE_KEY": "node-secret",
    "WAB_START_SECRET": "start-secret",
    "N8N_OWNER_EMAIL": "owner@example.com",
    "N8N_OWNER_PASSWORD": "n8n-owner-secret",
    "LANGFUSE_BASE_URL": "https://langfuse.example",
    "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
    "LANGFUSE_SECRET_KEY": "langfuse-secret",
    "TRACE_PSEUDONYM_KEY": "pseudonym-secret",
}


def test_no_secret_shows_in_the_settings_repr():
    settings = settings_from_env({**LOCAL_ENV, **SECRETS})
    shown = repr(settings)
    secrets = ["db-secret", "-secret", "sig="]
    leaked = [word for word in secrets if word in shown]
    assert leaked == [], shown
    assert settings.n8n_owner is not None and settings.n8n_owner.password == "n8n-owner-secret"


def test_no_secret_shows_in_the_bootstrap_settings_repr():
    env = {
        "DATABASE_URL_OWNER": "postgresql://wab_owner:db-secret-0@db/platform",
        "N8N_BASE_URL": "http://n8n:5678",
        "N8N_OWNER_EMAIL": "owner@example.com",
        "N8N_OWNER_PASSWORD": "n8n-owner-secret",
        "STEP_KEY": "step-secret",
        "PLATFORM_INTERNAL_URL": "http://platform-api:8000",
    }
    assert "-secret" not in repr(bootstrap_settings_from_env(env))


# Made up at run time, so no key shape sits in the file.
SIM_SECRET = "".join(["sim", "secret", "0123456789abcdef" * 2])
SANDBOX_SECRET = "".join(["sandbox", "routes", "fedcba9876543210" * 2])


def test_with_no_simulation_settings_there_is_no_simulation_n8n_here():
    assert settings_from_env(LOCAL_ENV).simulation is None


def test_the_simulation_gateway_and_its_start_secret_turn_simulation_on_with_no_model():
    env = {
        **LOCAL_ENV,
        "SIMULATION_URL": "http://gateway:8600/",
        "SIMULATION_START_SECRET": SIM_SECRET,
        "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET,
    }
    simulation = settings_from_env(env).simulation
    assert simulation == SimulationSettings(
        "http://gateway:8600", SIM_SECRET, SANDBOX_SECRET, uses_model=False
    )
    assert SIM_SECRET not in repr(simulation)
    assert SANDBOX_SECRET not in repr(simulation)


def test_fix_it_for_me_stays_off_unless_its_setting_is_on():
    assert settings_from_env(LOCAL_ENV).fix_model is False
    assert settings_from_env({**LOCAL_ENV, "FIX_MODEL": "on"}).fix_model is True
    with pytest.raises(ConfigError, match="on or off"):
        settings_from_env({**LOCAL_ENV, "FIX_MODEL": "yes"})


def test_plan_review_is_enabled_explicitly_with_an_optional_rollout_list():
    assert not settings_from_env(LOCAL_ENV).planner_discovery
    enabled = {**LOCAL_ENV, "PLANNER_DISCOVERY": "on"}
    settings = settings_from_env(enabled)
    assert settings.planner_discovery and not settings.planner_discovery_operators
    assert settings.planner_discovery_routes == {"release"}
    routes = {**enabled, "PLANNER_DISCOVERY_ROUTES": "release, reminder"}
    assert settings_from_env(routes).planner_discovery_routes == {"release", "reminder"}
    for invalid in ("", "releases", "release,", "general,unknown"):
        with pytest.raises(ConfigError, match="PLANNER_DISCOVERY_ROUTES"):
            settings_from_env({**enabled, "PLANNER_DISCOVERY_ROUTES": invalid})
    scoped = settings_from_env({**enabled, "PLANNER_DISCOVERY_OPERATORS": "alice, carol"})
    assert scoped.planner_discovery_operators == {"alice", "carol"}
    assert not settings_from_env({**LOCAL_ENV, "PLANNER_DISCOVERY": "off"}).planner_discovery
    with pytest.raises(ConfigError, match="PLANNER_DISCOVERY_OPERATORS"):
        settings_from_env({**LOCAL_ENV, "PLANNER_DISCOVERY_OPERATORS": ",,, "})


def test_the_planner_keeps_the_chat_task_by_default_and_can_be_switched_off():
    assert settings_from_env(LOCAL_ENV).planner_task_state is True
    for value in ("", "  ", " On "):
        assert (
            settings_from_env({**LOCAL_ENV, "PLANNER_TASK_STATE": value}).planner_task_state is True
        )
    for value in ("off", " OFF "):
        assert (
            settings_from_env({**LOCAL_ENV, "PLANNER_TASK_STATE": value}).planner_task_state
            is False
        )
    with pytest.raises(ConfigError, match="PLANNER_TASK_STATE takes on or off"):
        settings_from_env({**LOCAL_ENV, "PLANNER_TASK_STATE": "yes"})


def test_a_fix_plays_made_up_data_alone_unless_its_setting_is_on():
    assert settings_from_env(LOCAL_ENV).fix_real_reads is False
    assert settings_from_env({**LOCAL_ENV, "FIX_REAL_READS": "on"}).fix_real_reads is True
    with pytest.raises(ConfigError, match="FIX_REAL_READS takes on or off"):
        settings_from_env({**LOCAL_ENV, "FIX_REAL_READS": "yes"})


AZURE_TEST_PORTAL = "https://portal.grayforest-1e5c8193.eastasia.azurecontainerapps.io"
OIDC = {**LOCAL_ENV, "AUTH_MODE": "oidc", "OIDC_ISSUER": "https://idp.test", "OIDC_AUDIENCE": "a"}


@pytest.mark.parametrize("raw", [None, "", "  ", "off", "OFF"])
def test_act_as_is_off_unless_its_setting_is_on(raw: str | None):
    env = {} if raw is None else {"ACT_AS": raw}
    assert settings_from_env({**LOCAL_ENV, **env}).act_as is False


@pytest.mark.parametrize(
    "env",
    [
        pytest.param(LOCAL_ENV, id="dev on localhost"),
        pytest.param({**LOCAL_ENV, "PUBLIC_BASE_URL": "http://127.0.0.1:8080"}, id="127.0.0.1"),
        pytest.param({**OIDC, "PUBLIC_BASE_URL": "http://localhost:8080"}, id="oidc locally"),
        pytest.param({**OIDC, "PUBLIC_BASE_URL": AZURE_TEST_PORTAL}, id="the Azure test portal"),
        pytest.param({**OIDC, "PUBLIC_BASE_URL": AZURE_TEST_PORTAL + "/"}, id="with a slash"),
    ],
)
def test_act_as_turns_on_where_the_portal_is_a_test_environment(env: dict[str, str]):
    assert settings_from_env({**env, "ACT_AS": "on"}).act_as is True


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("https://portal.example.test", id="another portal"),
        pytest.param(
            "https://platform-api.grayforest-1e5c8193.eastasia.azurecontainerapps.io",
            id="the API's host, not the Portal's",
        ),
        pytest.param(AZURE_TEST_PORTAL.replace("grayforest", "greenfield"), id="a new environment"),
        pytest.param(AZURE_TEST_PORTAL + ".evil.test", id="a longer host"),
        pytest.param("https://evil.test/portal.grayforest-1e5c8193", id="the host in the path"),
    ],
)
def test_act_as_on_refuses_to_start_where_the_portal_is_no_test_environment(url: str):
    with pytest.raises(ConfigError, match="ACT_AS=on only works"):
        settings_from_env({**OIDC, "PUBLIC_BASE_URL": url, "ACT_AS": "on"})


@pytest.mark.parametrize("raw", ["yes", "true", "1", "on please"])
def test_act_as_takes_only_on_or_off(raw: str):
    with pytest.raises(ConfigError, match="ACT_AS takes on or off"):
        settings_from_env({**LOCAL_ENV, "ACT_AS": raw})


def test_the_model_writes_and_explains_cases_only_when_its_setting_is_on():
    env = {
        **LOCAL_ENV,
        "SIMULATION_URL": "http://gateway:8600",
        "SIMULATION_START_SECRET": SIM_SECRET,
        "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET,
        "SIMULATION_MODEL": "on",
    }
    simulation = settings_from_env(env).simulation
    assert simulation is not None and simulation.uses_model is True


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        pytest.param({"SIMULATION_URL": "http://gateway:8600"}, "go together", id="no secret"),
        pytest.param({"SIMULATION_START_SECRET": SIM_SECRET}, "go together", id="no address"),
        pytest.param(
            {"SIMULATION_URL": "ftp://gateway", "SIMULATION_START_SECRET": SIM_SECRET},
            "SIMULATION_URL",
            id="not http",
        ),
        pytest.param(
            {
                "SIMULATION_URL": "http://gateway:8600",
                "SIMULATION_START_SECRET": SIM_SECRET,
                "SIMULATION_MODEL": "yes",
            },
            "on or off",
            id="model not on or off",
        ),
        pytest.param({"SIMULATION_MODEL": "on"}, "SIMULATION_URL", id="model without a gateway"),
        pytest.param(
            {
                "SIMULATION_URL": "http://gateway:8600",
                "SIMULATION_START_SECRET": SIM_SECRET[:31],
                "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET,
            },
            "SIMULATION_START_SECRET.*32",
            id="a start secret shorter than 32 characters",
        ),
        pytest.param(
            {"SIMULATION_URL": "http://gateway:8600", "SIMULATION_START_SECRET": SIM_SECRET},
            "SANDBOX_ROUTES_SECRET go together",
            id="no n8n routes secret",
        ),
        pytest.param(
            {"SANDBOX_ROUTES_SECRET": SANDBOX_SECRET},
            "go together",
            id="a n8n routes secret alone",
        ),
        pytest.param(
            {
                "SIMULATION_URL": "http://gateway:8600",
                "SIMULATION_START_SECRET": SIM_SECRET,
                "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET[:31],
            },
            "SANDBOX_ROUTES_SECRET.*32",
            id="a n8n routes secret shorter than 32 characters",
        ),
        pytest.param(
            {
                "SIMULATION_URL": "http://gateway:8600",
                "SIMULATION_START_SECRET": SIM_SECRET,
                "SANDBOX_ROUTES_SECRET": SIM_SECRET,
            },
            "must differ",
            id="the start secret as n8n routes secret",
        ),
    ],
)
def test_simulation_settings_that_cannot_work_refuse_to_start(env: dict[str, str], reason: str):
    with pytest.raises(ConfigError, match=reason):
        settings_from_env({**LOCAL_ENV, **env})


SANDBOX_ENV = {
    "SIMULATION_URL": "http://simulation-gateway:8600",
    "SIMULATION_START_SECRET": SIM_SECRET,
    "SANDBOX_ROUTES_SECRET": SANDBOX_SECRET,
    "SETTINGS_ENCRYPTION_KEY": "test-settings-key",
}


def test_the_sandbox_editor_has_a_host_name_of_its_own():
    """A browser sends a name's cookies whatever the port, so the sandbox editor is never at
    localhost or an IP address, where the real n8n's sign-in lives (ADR 0058, decision 3)."""
    for given in ("http://sandbox.localhost:5690", "http://sandbox.localhost:5690/"):
        simulation = settings_from_env(
            {**LOCAL_ENV, **SANDBOX_ENV, "SANDBOX_EDITOR_URL": given}
        ).simulation
        assert simulation is not None and simulation.editor_url == "http://sandbox.localhost:5690"
    assert settings_from_env({**LOCAL_ENV, **SANDBOX_ENV}).simulation is not None
    unset = settings_from_env({**LOCAL_ENV, **SANDBOX_ENV}).simulation
    assert unset is not None and unset.editor_url is None


def test_a_linked_sandbox_without_an_editor_address_gets_one_plain_warning():
    off = sandbox_editor_off_warning(settings_from_env({**LOCAL_ENV, **SANDBOX_ENV}))
    assert off is not None and "SANDBOX_EDITOR_URL is empty" in off and "off" in off
    for env in (
        {**LOCAL_ENV, **SANDBOX_ENV, "SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690"},
        LOCAL_ENV,
    ):
        assert sandbox_editor_off_warning(settings_from_env(env)) is None


def test_the_app_logs_that_warning_at_start(caplog: pytest.LogCaptureFixture):
    from platform_api.app import create_app

    with caplog.at_level("WARNING", logger="platform_api"):
        create_app({**LOCAL_ENV, **SANDBOX_ENV})
    assert [r.levelname for r in caplog.records if "Editing in n8n" in r.message] == ["WARNING"]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:5690",
        "http://LOCALHOST:5690",
        "http://127.0.0.1:5690",
        "http://[::1]:5690",
        "http://10.0.0.5:5690",
        "http://localhost.localdomain:5690",
    ],
)
def test_a_sandbox_editor_at_localhost_or_an_ip_address_is_refused(url: str):
    with pytest.raises(ConfigError, match="host name of its own"):
        settings_from_env({**LOCAL_ENV, **SANDBOX_ENV, "SANDBOX_EDITOR_URL": url})


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        pytest.param({"SANDBOX_EDITOR_URL": "ftp://sandbox.localhost"}, "http or https", id="ftp"),
        pytest.param(
            {"SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690/n8n"}, "no path", id="a path"
        ),
        pytest.param(
            {
                "SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690",
                "SIMULATION_URL": "",
                "SIMULATION_START_SECRET": "",
                "SANDBOX_ROUTES_SECRET": "",
            },
            "needs SIMULATION_URL",
            id="no n8n",
        ),
        pytest.param(
            {"SANDBOX_EDITOR_URL": "http://sandbox.localhost:5690", "SETTINGS_ENCRYPTION_KEY": ""},
            "SETTINGS_ENCRYPTION_KEY",
            id="nothing to seal links with",
        ),
    ],
)
def test_a_sandbox_editor_that_cannot_work_refuses_to_start(env: dict[str, str], reason: str):
    with pytest.raises(ConfigError, match=reason):
        settings_from_env({**LOCAL_ENV, **SANDBOX_ENV, **env})


def test_the_platform_keeps_an_ended_test_run_s_record_as_long_as_n8n_keeps_its_executions():
    """EXECUTIONS_DATA_MAX_AGE, in hours as n8n reads it, and n8n 2.42.6's 336 when unset (ADR
    0061, amended 6 Dec 2026, B1's security review)."""
    assert settings_from_env(LOCAL_ENV).n8n_execution_age == timedelta(hours=336)
    set_to = settings_from_env({**LOCAL_ENV, "EXECUTIONS_DATA_MAX_AGE": "720"})
    assert set_to.n8n_execution_age == timedelta(days=30)
    for wrong in ("0", "-1", "30d"):
        with pytest.raises(ConfigError):
            settings_from_env({**LOCAL_ENV, "EXECUTIONS_DATA_MAX_AGE": wrong})


ENV_HOST = "0123abcd.01.environment.api.powerplatform.example"


def test_teams_flow_hosts_are_whole_host_names_with_no_default():
    """ADR 0063, section 3, step 2: hosts are matched exactly, so the list names whole hosts,
    and it has no default."""
    assert settings_from_env(LOCAL_ENV).teams_flow_hosts == frozenset()
    settings = settings_from_env(
        {**LOCAL_ENV, "TEAMS_FLOW_HOSTS": f" {ENV_HOST.upper()} , prod-01.example.logic.azure.com"}
    )
    assert settings.teams_flow_hosts == frozenset({ENV_HOST, "prod-01.example.logic.azure.com"})


@pytest.mark.parametrize(
    "bad",
    [
        "environment.api.powerplatform.com",
        ".logic.azure.com",
        "*.logic.azure.com",
        f"{ENV_HOST}.",
        f"https://{ENV_HOST}",
        f"{ENV_HOST}:443",
        f"{ENV_HOST}/x",
        "localhost",
    ],
)
def test_a_teams_flow_host_that_is_an_ending_or_not_a_host_refuses_to_start(bad: str):
    with pytest.raises(ConfigError, match="TEAMS_FLOW_HOSTS"):
        settings_from_env({**LOCAL_ENV, "TEAMS_FLOW_HOSTS": bad})


def test_tell_email_domains_are_lower_case_domains_with_none_by_default():
    assert settings_from_env(LOCAL_ENV).tell_email_domains == frozenset()
    settings = settings_from_env(
        {**LOCAL_ENV, "TELL_EMAIL_DOMAINS": "NCS.example, ops.ncs.example"}
    )
    assert settings.tell_email_domains == frozenset({"ncs.example", "ops.ncs.example"})


@pytest.mark.parametrize(
    "bad", ["@ncs.example", "a@ncs.example", "ncs", "ncs.example.", "n cs.example"]
)
def test_a_tell_email_domain_that_is_not_a_domain_refuses_to_start(bad: str):
    with pytest.raises(ConfigError, match="TELL_EMAIL_DOMAINS"):
        settings_from_env({**LOCAL_ENV, "TELL_EMAIL_DOMAINS": bad})


@pytest.mark.parametrize(
    ("name", "given"),
    [
        ("N8N_KEY_GITHUB_URL", {"N8N_KEY_GITHUB_TOKEN": "a"}),
        ("N8N_KEY_JIRA_URL", {"N8N_KEY_JIRA_TOKEN": "b"}),
        ("SLACK_API_URL", {"N8N_KEY_SLACK_TOKEN": "c"}),
        (
            "CONFLUENCE_BASE_URL",
            {"CONFLUENCE_API_TOKEN": "d", "CONFLUENCE_PAGES": "1=Inventory"},
        ),
    ],
)
def test_a_system_s_key_goes_over_plain_http_only_on_a_test_stack(name: str, given: dict[str, str]):
    """ADR 0078, section 1."""
    env = {**LOCAL_ENV, **given, name: "http://mock-system:8200"}
    assert settings_from_env(env)

    real = {
        **OIDC,
        "PUBLIC_BASE_URL": "https://portal.example.test",
        **given,
        name: "http://mock-system:8200",
    }
    with pytest.raises(ConfigError, match=f"{name} must be an https address"):
        settings_from_env(real)
    assert settings_from_env({**real, name: "https://system.example"})
