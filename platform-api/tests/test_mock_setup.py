"""The mock setup (ADR 0054, section 4): code builds the copy of a workflow version that the
simulation n8n runs, from the class file. Each block gets one mode, recorded so the results can say
what was not tried. No block is refused: HTTP Request and Code run as they are, and a block with no
mock is pinned. The copy names only mock keys, made in the simulation n8n with made-up values."""

import json
import secrets
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

from platform_api.orchestration.key_shapes import HIDDEN
from platform_api.orchestration.mock_setup import (
    BlockMode,
    Copied,
    MockKey,
    MockSetup,
    MockSetups,
    SetupRefused,
    mock_keys,
    plan_copy,
    practice_hosts,
)
from platform_api.orchestration.n8n import ExecutionRecord, N8nCredential, N8nWorkflow
from platform_api.orchestration.node_classes import NODE_CLASSES, Mocked, OnType, Pinned
from platform_api.orchestration.platform_keys import KEYS

# Made up at run time. None is a real key.
SLACK_TOKEN = secrets.token_hex(16)
GITHUB = "http://mock-github:8200"
JIRA = "http://mock-jira:8700"
START = "Start from the Portal"

REAL_GITHUB = {"githubApi": {"id": "wab-github-read", "name": "The platform's GitHub key"}}
REAL_JIRA = {"jiraSoftwareServerApi": {"id": "wab-jira-read", "name": "The platform's Jira key"}}
REAL_SLACK = {"slackApi": {"id": "wab-slack-send", "name": "The platform's Slack key"}}
REAL_TEAMS = {"microsoftOAuth2Api": {"id": "staff-teams-key", "name": "Someone's Teams key"}}
REAL = (
    "wab-github-read",
    "wab-jira-read",
    "wab-slack-send",
    "staff-teams-key",
    "staff-header-key",
    "Someone's",
)


def node(
    name: str,
    node_type: str,
    version: float = 1,
    parameters: dict[str, Any] | None = None,
    credentials: dict[str, Any] | None = None,
) -> dict[str, Any]:
    made: dict[str, Any] = {
        "id": f"id-{name}",
        "name": name,
        "type": node_type,
        "typeVersion": version,
        "position": [0, 0],
        "parameters": parameters or {},
    }
    if credentials is not None:
        made["credentials"] = credentials
    return made


def version(*extra: dict[str, Any]) -> dict[str, Any]:
    """A release check with one of each mode: ours, a read and a post with a mock, a read with no
    mock here, a post with no mock at all, and a branch that runs as it is."""
    nodes = [
        node(START, "CUSTOM.wabStartFromPortal"),
        node(
            "Read releases",
            "n8n-nodes-base.github",
            1.1,
            {
                "resource": "release",
                "operation": "getAll",
                "owner": "langchain-ai",
                "repository": "langgraph",
            },
            REAL_GITHUB,
        ),
        node(
            "Read issues",
            "n8n-nodes-base.jira",
            1,
            {"resource": "issue", "operation": "getAll", "jiraVersion": "server"},
            REAL_JIRA,
        ),
        node("Is it new", "n8n-nodes-base.if", 2.2),
        node("Ask for a yes", "CUSTOM.wabAskForYes"),
        node(
            "Post in Slack",
            "n8n-nodes-base.slack",
            2.3,
            {"select": "channel", "channelId": "C0SUPPORT", "text": "A new release is out."},
            REAL_SLACK,
        ),
        node(
            "Post in Teams",
            "n8n-nodes-base.microsoftTeams",
            2,
            {
                "resource": "channelMessage",
                "operation": "create",
                "teamId": "T1",
                "channelId": "C1",
                "message": "A new release is out.",
            },
            REAL_TEAMS,
        ),
        *extra,
    ]
    names = [n["name"] for n in nodes]
    return {
        "name": "Release check",
        "nodes": nodes,
        "connections": {
            a: {"main": [[{"node": b, "type": "main", "index": 0}]]}
            for a, b in zip(names, names[1:], strict=False)
        },
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Singapore",
            "errorWorkflow": "the-real-error-workflow",
            "callerPolicy": "any",
        },
    }


def counter() -> Callable[[], str]:
    made = iter(range(1000))
    return lambda: f"made-up-{next(made)}"


def keys(jira: str | None = None, slack: str | None = SLACK_TOKEN) -> dict[str, MockKey]:
    return mock_keys(GITHUB, jira, slack, made_up=counter())


def planned(
    given: Mapping[str, Any] | None = None,
    jira: str | None = None,
    pins: Mapping[str, list[dict[str, Any]]] | None = None,
) -> MockSetup:
    setup = plan_copy(version() if given is None else given, keys(jira), pins or {})
    assert isinstance(setup, MockSetup), setup
    return setup


def modes(setup: MockSetup) -> dict[str, tuple[str, str | None]]:
    return {b.block: (b.mode, b.mock) for b in setup.blocks}


def nodes_of(setup: MockSetup) -> dict[str, dict[str, Any]]:
    return {n["name"]: n for n in setup.document["nodes"]}


# Each block gets one mode, from the class file


def test_each_block_gets_its_mode_from_the_class_file() -> None:
    setup = planned()
    assert modes(setup) == {
        START: ("ours", None),
        "Read releases": ("mock", "github"),
        "Read issues": ("pinned", None),
        "Is it new": ("runs", None),
        "Ask for a yes": ("ours", None),
        "Post in Slack": ("mock", "slack"),
        "Post in Teams": ("pinned", None),
    }


def test_a_pinned_block_says_why_and_is_not_tried() -> None:
    setup = planned()
    why = {b.block: b.why for b in setup.blocks if b.mode == "pinned"}
    assert "Jira" in str(why["Read issues"])
    teams = NODE_CLASSES.entry("n8n-nodes-base.microsoftTeams")
    assert isinstance(teams, OnType) and isinstance(teams.simulated, Pinned)
    assert why["Post in Teams"] == teams.simulated.why
    assert setup.not_tried == ("Read issues", "Post in Teams")
    assert all(b.why is None for b in setup.blocks if b.mode != "pinned")


def test_a_system_gets_its_mock_only_where_the_mock_runs() -> None:
    assert modes(planned(jira=JIRA))["Read issues"] == ("mock", "jira")
    no_slack = plan_copy(version(), keys(slack=None), {})
    assert isinstance(no_slack, MockSetup)
    assert modes(no_slack)["Post in Slack"] == ("pinned", None)
    assert no_slack.not_tried == ("Read issues", "Post in Slack", "Post in Teams")


def test_every_system_block_says_how_a_simulation_stands_in_for_it() -> None:
    """A mock is one of the systems the platform makes keys for, of the same block type."""
    for name, kind in NODE_CLASSES.blocks().items():
        entry = NODE_CLASSES.entry(name)
        assert isinstance(entry, OnType)
        if kind != "system":
            assert entry.simulated is None, name
            continue
        match entry.simulated:
            case Mocked(mock=mock):
                assert KEYS[mock].node_type == name
            case Pinned(why=why):
                assert why.endswith(".")
            case None:
                pytest.fail(f"{name} says nothing of how a simulation stands in for it")


# Every block is copied: HTTP Request and Code run as they are, any other is pinned

REAL_HEADER = {"httpHeaderAuth": {"id": "staff-header-key", "name": "Someone's header key"}}
NO_MOCK = "No practice system stands in for it, so practice used a stand-in answer."
NOT_ANSWERED = (
    "Its practice system can’t answer what it is set to do, so practice used a stand-in answer."
)
KEY_IN = "A value in “{block}” looks like a key. Put keys on Settings, Systems, not in a block."
KEY_IN_THE_WORKFLOW = (
    "A value in this workflow looks like a key. Put keys on Settings, Systems, not in a block."
)
CALLS_OUT = "It calls a real address, so practice used a stand-in answer."


def http_request() -> dict[str, Any]:
    return node(
        "Call anything",
        "n8n-nodes-base.httpRequest",
        4.2,
        {"url": "http://mock-github:8200/repos/langchain-ai/langgraph/releases"},
        REAL_HEADER,
    )


def code() -> dict[str, Any]:
    return node("Run code", "n8n-nodes-base.code", 2, {"jsCode": "return $input.all();"})


def test_http_request_to_a_mock_and_code_run_as_they_are_with_no_key() -> None:
    given = version(http_request(), code())
    setup = planned(given)
    assert modes(setup)["Call anything"] == ("runs", None)
    assert modes(setup)["Run code"] == ("runs", None)
    copy = nodes_of(setup)
    for name, written in (("Call anything", http_request()), ("Run code", code())):
        assert "credentials" not in copy[name], name
        assert copy[name]["parameters"] == written["parameters"], name
    assert setup.not_tried == ("Read issues", "Post in Teams")


def call(url: str, **options: Any) -> dict[str, Any]:
    parameters: dict[str, Any] = {"url": url}
    if options:
        parameters["options"] = options
    return node("Call anything", "n8n-nodes-base.httpRequest", 4.2, parameters)


@pytest.mark.parametrize(
    "url",
    [
        "http://mock-github:8200/repos/langchain-ai/langgraph/releases",
        "http://MOCK-GITHUB:8200/repos/langchain-ai/langgraph/releases?per_page=5",
        "https://slack.com/api/chat.postMessage",
        "https://slack.com",
    ],
)
def test_http_request_runs_only_at_an_address_written_out_to_a_mock_here(url: str) -> None:
    assert modes(planned(version(call(url))))["Call anything"] == ("runs", None)


@pytest.mark.parametrize(
    ("url", "options"),
    [
        ("https://api.github.com/repos/langchain-ai/langgraph/releases", {}),
        ("http://10.0.0.5:8200/", {}),
        ("http://gateway:8600/internal/v1/n8n/options", {}),
        ("http://mock-jira:8700/rest/api/2/search", {}),
        ("={{ $json.url }}", {}),
        ("=http://mock-github:8200/{{ $json.path }}", {}),
        ("http://mock-github:8200@evil.example/", {}),
        ("http://evil.example\\@mock-github:8200/", {}),
        ("http://mock-github.evil.example/", {}),
        ("http://mock-github:8200/#@evil.example", {}),
        ("ftp://mock-github:8200/", {}),
        ("mock-github:8200/repos", {}),
        ("", {}),
        ("http://mock-github:8200/", {"proxy": "http://proxy.example:3128"}),
        (
            "http://mock-github:8200/",
            {"pagination": {"pagination": {"nextURL": "=https://evil.example/{{ $page }}"}}},
        ),
    ],
)
def test_http_request_anywhere_else_is_pinned(url: str, options: dict[str, Any]) -> None:
    """Fail closed: the simulation may have a way out where its networks are not as compose
    builds them, so HTTP Request runs only where the copy can see it goes to a mock."""
    setup = planned(version(call(url, **options)))
    assert modes(setup)["Call anything"] == ("pinned", None)
    assert {b.block: b.why for b in setup.blocks}["Call anything"] == CALLS_OUT
    assert "Call anything" in setup.not_tried


def test_http_request_to_mock_jira_runs_only_where_mock_jira_runs() -> None:
    to_jira = version(call("http://mock-jira:8700/rest/api/2/search"))
    assert modes(planned(to_jira, jira=JIRA))["Call anything"] == ("runs", None)
    assert modes(planned(to_jira))["Call anything"] == ("pinned", None)


# A key typed into a block never reaches the copy

SECRET = "made-up-" + secrets.token_hex(12)
GITHUB_SHAPED = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"


def test_a_key_typed_into_a_block_never_reaches_the_copy() -> None:
    """Whatever mode a block gets, its parameters go to the simulation n8n. A header, query or
    body value under a name for a key, and anything shaped like a key in any block, is hidden."""
    typed = call(f"http://mock-github:8200/releases?api_key={SECRET}&page=2")
    typed["parameters"] |= {
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Authorization", "value": f"Basic {SECRET}"},
                {"name": "X-Api-Key", "value": SECRET},
                {"name": "privateToken", "value": f"={SECRET}"},
                {"name": "Accept", "value": "application/json"},
            ]
        },
        "sendQuery": True,
        "queryParameters": {
            "parameters": [
                {"name": "access_token", "value": SECRET},
                {"name": "author", "value": "Alice"},
            ]
        },
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": json.dumps({"client_secret": SECRET, "title": "A new release"}),
    }
    kept = node(
        "Keep it",
        "n8n-nodes-base.set",
        3.4,
        {"assignments": {"assignments": [{"id": "a", "name": "token", "value": SECRET}]}},
    )
    coded = node("Run code", "n8n-nodes-base.code", 2, {"jsCode": f'const k = "{GITHUB_SHAPED}";'})
    ours = node(
        "Read more", "CUSTOM.wabRead", 1, {"source": "github_releases", "place": GITHUB_SHAPED}
    )
    setup = planned(version(typed, kept, coded, ours))
    text = json.dumps(setup.document)
    assert SECRET not in text
    assert GITHUB_SHAPED not in text
    copy = nodes_of(setup)
    sent = copy["Call anything"]["parameters"]
    headers = {h["name"]: h["value"] for h in sent["headerParameters"]["parameters"]}
    assert headers["Accept"] == "application/json"
    query = {q["name"]: q["value"] for q in sent["queryParameters"]["parameters"]}
    assert query["author"] == "Alice"
    assert json.loads(sent["jsonBody"])["title"] == "A new release"
    assert sent["url"].startswith("http://mock-github:8200/releases?")
    assert sent["url"].endswith("&page=2")
    assert modes(setup)["Call anything"] == ("runs", None)


def test_a_value_sent_with_a_request_that_cant_be_read_is_hidden_whole() -> None:
    """No guessing: a header, query or body value that is an expression other than one plain
    reference, or JSON that doesn't parse, may hold a key in a form no shape finds."""
    typed = call("http://mock-github:8200/releases")
    typed["parameters"] |= {
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify({token: '" + SECRET + "'}) }}",
        "sendHeaders": True,
        "specifyHeaders": "json",
        "jsonHeaders": '{"X-Custom": "' + SECRET,
        "sendQuery": True,
        "queryParameters": {
            "parameters": [
                {"name": "q", "value": "={{ 'made-' + '" + SECRET + "' }}"},
                {"name": "id", "value": "={{ $json.id }}"},
                {"name": "page", "value": "2"},
            ]
        },
    }
    sent = nodes_of(planned(version(typed)))["Call anything"]["parameters"]
    assert SECRET not in json.dumps(sent)
    assert sent["jsonBody"] == sent["jsonHeaders"] == HIDDEN
    query = {q["name"]: q["value"] for q in sent["queryParameters"]["parameters"]}
    assert query == {"q": HIDDEN, "id": "={{ $json.id }}", "page": "2"}


def test_json_written_as_an_expression_is_read_and_its_keys_hidden() -> None:
    typed = call("http://mock-github:8200/releases")
    typed["parameters"] |= {"jsonBody": '={"api_key": "' + SECRET + '", "title": "New"}'}
    body = nodes_of(planned(version(typed)))["Call anything"]["parameters"]["jsonBody"]
    assert body.startswith("=")
    assert json.loads(body[1:]) == {"api_key": HIDDEN, "title": "New"}


def test_a_field_named_for_a_key_is_hidden_wherever_it_sits_in_one_of_n8ns_blocks() -> None:
    typed = node(
        "Sign in",
        "n8n-nodes-base.somethingNew",
        1,
        {"user": "alice", "password": SECRET, "options": {"clientSecret": SECRET, "size": 3}},
    )
    given = version(typed)
    del given["connections"]["Post in Teams"]
    sent = nodes_of(planned(given))["Sign in"]["parameters"]
    assert sent == {
        "user": "alice",
        "password": HIDDEN,
        "options": {"clientSecret": HIDDEN, "size": 3},
    }


def test_a_block_keeps_only_what_n8n_runs_it_by_and_a_key_in_a_note_goes() -> None:
    noted = code()
    noted |= {
        "notes": f"The key is {SECRET}",
        "notesInFlow": True,
        "color": 3,
        "pinData": [{"json": {"key": SECRET}}],
        "onError": "continueRegularOutput",
        "retryOnFail": True,
        "maxTries": 2,
    }
    setup = planned(version(noted))
    assert SECRET not in json.dumps(setup.document)
    assert set(nodes_of(setup)["Run code"]) == {
        "id",
        "name",
        "type",
        "typeVersion",
        "position",
        "parameters",
        "onError",
        "retryOnFail",
        "maxTries",
    }


def test_a_version_with_a_block_named_like_a_key_is_refused_and_never_names_it() -> None:
    named = node(f"Read {GITHUB_SHAPED}", "n8n-nodes-base.noOp", 1)
    refused = plan_copy(version(named), keys(), {})
    assert isinstance(refused, SetupRefused)
    assert GITHUB_SHAPED not in repr(refused)
    assert [(b.why, b.kind) for b in refused.blocks] == [(KEY_IN_THE_WORKFLOW, "key")]


def test_a_pair_whose_name_cant_be_read_as_written_has_its_value_hidden() -> None:
    typed = call("http://mock-github:8200/releases")
    typed["parameters"] |= {
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "={{ 'Author' + 'ization' }}", "value": SECRET},
                {"name": "={{ $json.header }}", "value": SECRET},
                {"name": 7, "value": SECRET},
                {"name": "Accept", "value": "application/json"},
            ]
        },
    }
    sent = nodes_of(planned(version(typed)))["Call anything"]["parameters"]
    values = [h["value"] for h in sent["headerParameters"]["parameters"]]
    assert values == [HIDDEN, HIDDEN, HIDDEN, "application/json"]


@pytest.mark.parametrize(
    "parameters",
    [
        pytest.param({"value": f'={{{{ $json["{GITHUB_SHAPED}"] }}}}'}, id="in-a-plain-reference"),
        pytest.param({"options": {GITHUB_SHAPED: "x"}}, id="as-a-parameter-name"),
    ],
)
def test_a_key_the_scrubber_leaves_stops_the_copy_and_names_its_block(
    parameters: dict[str, Any],
) -> None:
    """The backstop: the whole copy is read again, and any key left in it refuses the version, so
    the scrubber never has to know every form a key can take."""
    refused = plan_copy(version(node("Keep it", "n8n-nodes-base.set", 3.4, parameters)), keys(), {})
    assert isinstance(refused, SetupRefused)
    assert GITHUB_SHAPED not in repr(refused)
    assert [(b.block, b.why, b.kind) for b in refused.blocks] == [
        ("Keep it", KEY_IN.format(block="Keep it"), "key")
    ]


def test_a_key_in_a_links_target_stops_the_copy() -> None:
    given = version()
    given["connections"]["Is it new"]["main"][0].append(
        {"node": GITHUB_SHAPED, "type": "main", "index": 0}
    )
    refused = plan_copy(given, keys(), {})
    assert isinstance(refused, SetupRefused)
    assert GITHUB_SHAPED not in repr(refused)
    assert [b.why for b in refused.blocks] == [KEY_IN.format(block="Is it new")]


def test_a_version_with_no_key_typed_in_is_copied_as_written() -> None:
    """Every block that runs or meets a mock. A pinned one is a stand-in (W16h A4)."""
    given = version(http_request(), code())
    setup = planned(given)
    copy = nodes_of(setup)
    pinned = {b.block for b in setup.blocks if b.mode == "pinned"}
    assert pinned == {"Read issues", "Post in Teams"}
    for written in given["nodes"]:
        if written["name"] not in pinned:
            assert copy[written["name"]]["parameters"] == written["parameters"], written["name"]


@pytest.mark.parametrize(
    ("extra", "why"),
    [
        (node("Something new", "n8n-nodes-base.somethingNew", 1), NO_MOCK),
        (node("Wait a bit", "n8n-nodes-base.wait", 1.1, {"amount": 5}), NO_MOCK),
        (
            node("Call a query", "n8n-nodes-base.graphql", 1.1, {"endpoint": "https://x.example"}),
            NO_MOCK,
        ),
        (node("Run another", "n8n-nodes-base.executeWorkflow", 1.2), NO_MOCK),
        (node("Old Slack", "n8n-nodes-base.slack", 1, {"text": "x"}, REAL_SLACK), NOT_ANSWERED),
        (
            node("Make a release", "n8n-nodes-base.github", 1.1, {"resource": "release"}),
            NOT_ANSWERED,
        ),
        (
            node("Picked later", "n8n-nodes-base.github", 1.1, {"resource": "={{ $json.r }}"}),
            NOT_ANSWERED,
        ),
        (
            node("Read a feed", "n8n-nodes-base.rssFeedRead", 1.2, {"url": "={{ $json.link }}"}),
            "no practice feed stands in for it yet",
        ),
        (node("Ours, but new", "CUSTOM.wabRead", 99), NO_MOCK),
    ],
)
def test_any_other_block_is_pinned_and_shows_as_not_tried(extra: dict[str, Any], why: str):
    setup = planned(version(extra))
    assert modes(setup)[extra["name"]] == ("pinned", None)
    assert why in str({b.block: b.why for b in setup.blocks}[extra["name"]])
    assert extra["name"] in setup.not_tried
    assert "credentials" not in nodes_of(setup)[extra["name"]]
    assert setup.document["pinData"][extra["name"]] == [
        {"json": {"pinned": {b.block: b.why for b in setup.blocks}[extra["name"]]}}
    ]


def test_no_block_n8n_could_load_is_refused() -> None:
    """Every type the class file names, on or off, and one it doesn't know, gets a mode."""
    names = [*NODE_CLASSES.names(), "n8n-nodes-base.somethingNew"]
    given = version(*(node(f"Block {i}", name, 1) for i, name in enumerate(names)))
    setup = planned(given)
    assert {b.block for b in setup.blocks} == {n["name"] for n in given["nodes"]}


def test_two_blocks_with_one_name_are_refused_and_named_at_once() -> None:
    refused = plan_copy(version(node(START, "n8n-nodes-base.noOp")), keys(), {"Nowhere": []})
    assert isinstance(refused, SetupRefused)
    assert [b.block for b in refused.blocks] == [START, "Nowhere"]
    assert "Two blocks" in refused.blocks[0].why


# Only mock keys, never a real one


def test_the_practice_hosts_are_the_mocks_only_the_sandbox_reaches() -> None:
    """Walk 5: a workflow went live with an HTTP Request to mock-github, which the live n8n can't
    resolve. Mock Slack answers at slack.com in the sandbox, Slack's own name, so it isn't one."""
    assert practice_hosts(keys(JIRA)) == ("mock-github", "mock-jira")
    assert practice_hosts(mock_keys(None, None, SLACK_TOKEN)) == ()


def test_the_copy_names_only_mock_keys_and_none_of_the_versions() -> None:
    setup = planned(version(http_request(), code()), jira=JIRA)
    made = {key.id for key in setup.keys}
    for each in setup.document["nodes"]:
        for kind, named in (each.get("credentials") or {}).items():
            assert named["id"] in made, (each["name"], kind)
    text = json.dumps(setup.document)
    for real in REAL:
        assert real not in text
    assert set(nodes_of(setup)["Read releases"]["credentials"]) == {"githubApi"}
    assert set(nodes_of(setup)["Post in Slack"]["credentials"]) == {"slackApi"}


def test_a_block_with_no_mock_names_no_key_at_all() -> None:
    copy = nodes_of(planned())
    for name in (START, "Read issues", "Is it new", "Ask for a yes", "Post in Teams"):
        assert "credentials" not in copy[name], name


def test_a_mocked_block_asks_for_the_mock_keys_type_as_the_platforms_key_does() -> None:
    """A Jira block set to sign in with a password asks for the mock key of n8n's default Jira
    type, as attach_keys does for the platform's key. One that asks for a type with a mock keeps
    it. What it does is left as it is."""
    copy = nodes_of(planned(jira=JIRA))
    issues = copy["Read issues"]
    assert issues["parameters"] == {
        "resource": "issue",
        "operation": "getAll",
        "jiraVersion": "cloud",
    }
    assert set(issues["credentials"]) == {"jiraSoftwareCloudApi"}
    pat = node("Read by PAT", "n8n-nodes-base.jira", 1, {"jiraVersion": "serverPat"}, REAL_JIRA)
    pat["parameters"].update(resource="issue", operation="get")
    copy = nodes_of(planned(version(pat), jira=JIRA))
    assert copy["Read by PAT"]["parameters"]["jiraVersion"] == "serverPat"
    assert set(copy["Read by PAT"]["credentials"]) == {"jiraSoftwareServerPatApi"}


def test_mock_keys_point_at_the_mocks_with_made_up_values() -> None:
    made = mock_keys(GITHUB, JIRA, SLACK_TOKEN, made_up=counter())
    data = {kind: dict(key.data) for kind, key in made.items()}
    assert data["githubApi"]["server"] == GITHUB
    assert data["jiraSoftwareCloudApi"]["domain"] == JIRA
    assert data["jiraSoftwareServerPatApi"]["domain"] == JIRA
    assert data["slackApi"] == {"accessToken": SLACK_TOKEN}
    assert data["githubApi"]["accessToken"].startswith("made-up-")
    assert data["jiraSoftwareCloudApi"]["apiToken"].startswith("made-up-")
    assert data["jiraSoftwareServerPatApi"]["personalAccessToken"].startswith("made-up-")
    assert all(key.id.startswith("sim-mock-") and key.kind == kind for kind, key in made.items())
    assert all(len(key.id) <= 16 for key in made.values()), "n8n takes ids of 16 at most"
    assert SLACK_TOKEN not in repr(made)
    assert set(mock_keys(None, None, None)) == set()
    first = mock_keys(GITHUB, None, None)["githubApi"].data["accessToken"]
    assert first != mock_keys(GITHUB, None, None)["githubApi"].data["accessToken"]


# Pins for blocks with no mock


def test_only_blocks_with_no_mock_are_pinned_and_never_with_the_versions_own_pins() -> None:
    """A version's own pinned output may be what a real run read, so the copy never takes it. A
    block with no mock is pinned from the scenario, or with an item that says it was pinned."""
    given = version()
    given["pinData"] = {
        "Post in Teams": [{"json": {"skipped": "Teams notice skipped in the test run."}}],
        "Post in Slack": [{"json": {"skipped": "Slack notice skipped in the test run."}}],
        "Read issues": [{"json": {"key": "SUP-1", "assignee": "someone@example.com"}}],
        "Read releases": [{"json": {"tag_name": "1.2.16"}}],
        "Ask for a yes": [{"json": {}}],
    }
    setup = planned(given)
    pins = setup.document["pinData"]
    assert set(pins) == {"Read issues", "Post in Teams"}
    assert pins["Post in Teams"] == [{"json": {"pinned": setup.blocks[6].why}}]
    assert pins["Read issues"] == [{"json": {"pinned": setup.blocks[2].why}}]
    assert "skipped" not in json.dumps(setup.document)
    assert "someone@example.com" not in json.dumps(setup.document)


def stand_in_answer(copied: dict[str, Any]) -> Any:
    """What a stand-in's code returns, read back as JSON."""
    code = copied["parameters"]["jsCode"]
    assert code.startswith("return ") and code.endswith(";")
    return json.loads(code.removeprefix("return ").removesuffix(";"))


def test_w16h_a4_a_pinned_block_is_a_stand_in_that_answers_its_pin_and_calls_nothing() -> None:
    """W16h A4: n8n keeps pins only until a run waits. Once the Ask an Approver step is answered
    and the run goes on, n8n runs every block as it is (spiked on n8n 2.42.6), so "Walk18 http"
    called example.com in practice. Each pinned block that isn't a start is a stand-in in the
    copy, which answers its pin whether n8n keeps the pin or not."""
    given = version(call("https://example.com/anything"))
    setup = planned(given, pins={"Post in Teams": [{"id": "message-1"}], "Read issues": []})
    copied = nodes_of(setup)
    for name in ("Read issues", "Post in Teams", "Call anything"):
        stand_in = copied[name]
        assert (stand_in["type"], stand_in["typeVersion"]) == ("n8n-nodes-base.code", 2)
        assert set(stand_in) <= {"id", "name", "type", "typeVersion", "position", "parameters"} | {
            "disabled"
        }
        assert stand_in_answer(stand_in) == setup.document["pinData"][name]
        assert (stand_in["id"], stand_in["name"]) == (f"id-{name}", name)
    assert "example.com" not in json.dumps(copied["Call anything"])
    assert "C1" not in json.dumps(copied["Post in Teams"])
    assert {b.block: b.mode for b in setup.blocks}["Post in Teams"] == "pinned"
    assert copied["Read releases"]["type"] == "n8n-nodes-base.github", "a mocked block runs"


def test_w16h_a4_a_pinned_start_stays_itself_as_a_run_starts_before_any_wait() -> None:
    started = version()
    started["nodes"][0] = node(START, "n8n-nodes-base.jiraTrigger", 1, {"events": ["*"]})
    setup = planned(started)
    assert modes(setup)[START] == ("pinned", None)
    assert nodes_of(setup)[START]["type"] == "n8n-nodes-base.jiraTrigger"
    assert START in setup.document["pinData"]


@pytest.mark.parametrize(
    "late",
    [
        node(
            "Watch a feed",
            "n8n-nodes-base.rssFeedReadTrigger",
            1,
            {"feedUrl": "https://feed.example/releases.rss"},
        ),
        node("Something new", "n8n-nodes-base.somethingNew", 1, {"url": "https://feed.example/x"}),
    ],
    ids=["a start that polls an address", "a type n8n doesn't serve"],
)
def test_fable_m4_a_pinned_block_with_a_link_into_it_is_a_stand_in_even_a_start(
    late: dict[str, Any],
) -> None:
    """Fable m4: n8n runs a poll block's poll() wherever it sits, so a start after the Ask would
    read its real feed once the pin is dropped. The graph decides, not the type: only a pinned
    start with no link into it stays itself."""
    setup = planned(version(late))
    assert modes(setup)[late["name"]] == ("pinned", None)
    copied = nodes_of(setup)[late["name"]]
    assert (copied["type"], stand_in_answer(copied)) == (
        "n8n-nodes-base.code",
        setup.document["pinData"][late["name"]],
    )
    assert "feed.example" not in json.dumps(copied)


def test_w16h_a4_a_stand_in_says_what_it_answers_and_hides_any_key_in_it() -> None:
    setup = planned(pins={"Post in Teams": [{"note": f"Bearer {GITHUB_SHAPED}"}]})
    answer = json.dumps(stand_in_answer(nodes_of(setup)["Post in Teams"]))
    assert GITHUB_SHAPED not in answer and GITHUB_SHAPED not in json.dumps(setup.document)


def test_a_scenario_pins_a_block_with_no_mock() -> None:
    """The hook PR 5 fills: a scenario's own output for a block with no mock comes first."""
    setup = planned(pins={"Post in Teams": [{"id": "message-1"}], "Read issues": []})
    assert setup.document["pinData"]["Post in Teams"] == [{"json": {"id": "message-1"}}]
    assert setup.document["pinData"]["Read issues"] == []


@pytest.mark.parametrize("block", ["Read releases", "Ask for a yes", "Is it new", "Nowhere"])
def test_a_scenario_may_not_pin_a_block_that_runs(block: str) -> None:
    refused = plan_copy(version(), keys(), {block: [{"x": 1}]})
    assert isinstance(refused, SetupRefused)
    assert [b.block for b in refused.blocks] == [block]


def test_the_copy_keeps_only_the_settings_a_simulation_needs() -> None:
    setup = planned()
    assert setup.document["settings"] == {
        "executionOrder": "v1",
        "timezone": "Asia/Singapore",
        "saveManualExecutions": True,
        "saveExecutionProgress": True,
    }
    assert setup.document["name"] == "Release check"
    assert setup.document["connections"] == version()["connections"]


def test_the_version_is_left_as_it_was() -> None:
    given = version()
    before = json.dumps(given, sort_keys=True)
    planned(given, jira=JIRA)
    assert json.dumps(given, sort_keys=True) == before


# Making the copy in the simulation n8n


class FakeSimulationN8n:
    def __init__(self) -> None:
        self.done: list[tuple[str, Any]] = []
        self.keys: dict[str, tuple[str, str, dict[str, str], str]] = {}

    async def personal_project(self) -> str:
        self.done.append(("project", None))
        return "project-1"

    async def delete_credential(self, credential_id: str) -> None:
        self.done.append(("delete", credential_id))
        self.keys.pop(credential_id, None)

    async def create_credential(
        self, credential_id: str, name: str, kind: str, data: Mapping[str, str], project_id: str
    ) -> N8nCredential:
        self.done.append(("credential", credential_id))
        self.keys[credential_id] = (name, kind, dict(data), project_id)
        now = datetime(2026, 11, 24, tzinfo=UTC)
        return N8nCredential(credential_id, name, kind, now, now, project_id)

    async def create(self, document: Mapping[str, Any]) -> N8nWorkflow:
        self.done.append(("workflow", document))
        return N8nWorkflow(f"copy-{len(self.done)}", "v1", None, dict(document))

    async def delete(self, workflow_id: str) -> None:
        self.done.append(("deleted", workflow_id))

    async def run_draft(self, workflow_id: str, item: Mapping[str, Any]) -> str:
        raise AssertionError("This stand-in runs nothing.")

    async def stop(self, execution_id: str) -> None:
        raise AssertionError("This stand-in runs nothing, so it stops nothing.")

    async def execution(self, execution_id: str, data: bool = True) -> ExecutionRecord | None:
        return None


@pytest.mark.anyio
async def test_the_copy_goes_to_the_simulation_n8n_with_its_mock_keys_made_once() -> None:
    n8n = FakeSimulationN8n()
    setups = MockSetups(n8n, keys())
    copied = await setups.copy(version(), {})
    assert isinstance(copied, Copied)
    made = [what for what, _ in n8n.done]
    assert made == ["project", "delete", "credential", "delete", "credential", "workflow"]
    assert {kind for _, kind, _, _ in n8n.keys.values()} == {"githubApi", "slackApi"}
    assert {project for _, _, _, project in n8n.keys.values()} == {"project-1"}
    assert copied.blocks == planned().blocks
    assert copied.workflow_id == "copy-6"
    assert copied.not_tried == ("Read issues", "Post in Teams")

    again = await setups.copy(version(), {})
    assert isinstance(again, Copied)
    assert [what for what, _ in n8n.done[len(made) :]] == ["workflow"]


@pytest.mark.anyio
async def test_the_modes_of_a_version_are_read_without_making_anything() -> None:
    n8n = FakeSimulationN8n()
    setups = MockSetups(n8n, keys())
    assert setups.modes(version()) == planned().blocks
    assert isinstance(setups.modes(version(node(START, "n8n-nodes-base.noOp"))), SetupRefused)
    assert n8n.done == []


@pytest.mark.anyio
async def test_a_refused_version_makes_nothing() -> None:
    n8n = FakeSimulationN8n()
    refused = await MockSetups(n8n, keys()).copy(version(), {"Nowhere": []})
    assert isinstance(refused, SetupRefused)
    assert n8n.done == []


def test_a_block_mode_is_plain_data() -> None:
    mode = BlockMode("Post in Teams", "n8n-nodes-base.microsoftTeams", "pinned", why="No mock.")
    assert (mode.mock, mode.why) == (None, "No mock.")


def test_record_the_run_after_each_trigger_runs_as_ours_and_is_never_counted_as_not_tried() -> None:
    """The layout puts Record the run after each trigger. A simulation runs it through the gateway,
    so it never stands among the steps no case tried, and never skews that list."""
    from tests.test_drafted_layout import checked, hacker_news

    setup = plan_copy(checked(hacker_news()), keys(), {})

    assert isinstance(setup, MockSetup)
    assert ("Record the run", "ours") in {(b.block, b.mode) for b in setup.blocks}
    assert setup.not_tried == ("Top stories",)
