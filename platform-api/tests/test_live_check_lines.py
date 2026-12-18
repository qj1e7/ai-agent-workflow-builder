"""A version's write lines, read from its n8n document (ADR 0067, section 2).

Each write a live workflow makes is one line: our Make the approved changes block's new Jira
ticket, n8n's own Jira block's new ticket, and n8n's Confluence block's page update or new page.
Every other write says Not checked, as does a part set while the run runs."""

import json
from pathlib import Path
from typing import Any

import pytest

from platform_api.orchestration.live_check_lines import (
    ADDS_AND_EDITS_PAGES,
    ANY_CUSTOM_FIELD,
    CANT_NAME_IN_TEAMS,
    HTTP_REQUEST,
    POSTS_IN_CHANNELS,
    TEAMS,
    TEAMS_DEFAULTS,
    TEAMS_EVENTS,
    TEAMS_NEEDS,
    TEAMS_TRIGGER,
    TEAMS_VERSIONS,
    ConfluencePage,
    ConfluenceSpace,
    JiraNewTicket,
    NotCheckedLine,
    access_needed,
    line_of,
    lines_json,
    needed_by,
    write_lines,
)
from platform_api.orchestration.n8n_blocks import SERVED
from platform_api.orchestration.node_classes import NODE_CLASSES, OnType, Operations, Resources
from platform_api.orchestration.platform_keys import attach_keys, made_key
from platform_api.orchestration.system_catalogue import CONFLUENCE_CLOUD, TEAMS_ACCOUNT

JIRA = "n8n-nodes-base.jira"
CONFLUENCE = "n8n-nodes-base.confluence"
PROPOSE = "CUSTOM.wabProposeChange"
MAKE = "CUSTOM.wabMakeApprovedChanges"
AGENT = "CUSTOM.wabAgent"
SERVED_BLOCKS = json.loads(
    (Path(__file__).parents[2] / "contracts/n8n/catalogue.json").read_text(encoding="utf-8")
)["blocks"]
RELEASE_CHECK = Path(__file__).parent / "golden" / "n8n" / "release_check.json"
"""The phase 1 release check as the layout stores it: our Agent, then Make the approved changes."""


def block(name: str, type_: str, version: float = 1, **parameters: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": type_,
        "typeVersion": version,
        "parameters": parameters,
        "position": [0, 0],
    }


def document(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": list(blocks), "connections": {}}


def locator(value: str, mode: str = "list") -> dict[str, Any]:
    return {"__rl": True, "mode": mode, "value": value}


def propose(name: str = "Propose", **parameters: Any) -> dict[str, Any]:
    given = {"action": "jira.create_ticket", "place": "SUP", "title": "Upgrade", **parameters}
    return block(name, PROPOSE, **given)


def jira_create(name: str = "Create ticket", **parameters: Any) -> dict[str, Any]:
    given = {
        "project": locator("10000"),
        "issueType": locator("10001"),
        "summary": "Upgrade",
        **parameters,
    }
    return block(name, JIRA, **given)


def test_our_block_writes_a_ticket_as_the_writer_with_the_issue_type_by_its_name():
    lines = write_lines(document(propose(body="Release notes."), block("Make", MAKE)), "Task")
    assert lines == (
        JiraNewTicket(
            blocks=("Propose",),
            asks_as="writer",
            project="SUP",
            issue_type="Task",
            by="name",
            sends=frozenset({"project", "issuetype", "summary", "labels", "description"}),
        ),
    )


def test_our_block_sends_a_description_only_when_its_details_are_set():
    (line,) = write_lines(document(propose(body=""), block("Make", MAKE)), "Story")
    assert isinstance(line, JiraNewTicket)
    assert line.issue_type == "Story"
    assert line.sends == frozenset({"project", "issuetype", "summary", "labels"})


def test_our_block_with_details_set_while_the_run_runs_leaves_that_part_not_checked():
    (line,) = write_lines(document(propose(body="={{ $json.notes }}"), block("Make", MAKE)), "Task")
    assert isinstance(line, JiraNewTicket)
    assert "description" not in line.sends
    assert line.maybe == frozenset({"description"})
    assert line.not_checked == ("Description, set while the run runs",)


def test_a_proposal_nobody_makes_and_a_turned_off_block_write_nothing():
    assert write_lines(document(propose()), "Task") == ()
    off = {**propose(), "disabled": True}
    assert write_lines(document(off, block("Make", MAKE)), "Task") == ()
    make_off = {**block("Make", MAKE), "disabled": True}
    assert write_lines(document(propose(), make_off), "Task") == ()


def test_our_block_whose_project_is_set_while_the_run_runs_is_not_checked():
    lines = write_lines(
        document(propose(place="={{ $json.project }}"), block("Make", MAKE)), "Task"
    )
    assert lines == (
        NotCheckedLine(
            blocks=("Propose",),
            system="Jira",
            words="Not checked. “Propose” sets its Jira project while the run runs.",
        ),
    )


def agent(name: str, *inputs: tuple[str, str]) -> dict[str, Any]:
    rows = [{"name": n, "value": v} for n, v in inputs]
    return block(name, AGENT, agent="crd_version_checker", inputs={"input": rows})


def test_the_release_check_s_agent_writes_the_same_ticket_as_propose_a_change():
    """The release check's ticket is made by Make the approved changes from what our Agent
    proposed, in the project its Jira project input names, as the writer. The agent writes the
    details, so the description is set while the run runs."""
    lines = write_lines(json.loads(RELEASE_CHECK.read_text()), "Task")

    assert lines == (
        JiraNewTicket(
            blocks=("Compare",),
            asks_as="writer",
            project="MOCK",
            issue_type="Task",
            by="name",
            sends=frozenset({"project", "issuetype", "summary", "labels"}),
            maybe=frozenset({"description"}),
            not_checked=("Description, set while the run runs",),
        ),
    )
    (ours,) = write_lines(
        document(propose("Compare", place="MOCK", body="={{ $json.notes }}"), block("Make", MAKE)),
        "Task",
    )
    assert lines == (ours,), "the same line as Propose a change with its details set while running"


def test_an_agent_whose_project_cant_be_read_is_not_checked_and_one_nobody_makes_writes_nothing():
    lines = write_lines(
        document(
            agent("Reader", ("GitHub repository", "langchain-ai/langgraph")),
            agent("Picks", ("Jira project", "={{ $json.project }}")),
            block("Make", MAKE),
        ),
        "Task",
    )

    assert lines == (
        NotCheckedLine(
            blocks=("Reader",),
            system="Jira",
            words="Not checked. “Reader” names no Jira project for the tickets it proposes.",
        ),
        NotCheckedLine(
            blocks=("Picks",),
            system="Jira",
            words="Not checked. “Picks” sets its Jira project while the run runs.",
        ),
    )
    assert write_lines(document(agent("Alone", ("Jira project", "MOCK"))), "Task") == ()


def test_two_proposals_of_the_same_ticket_are_one_line():
    lines = write_lines(
        document(propose("One", body="a"), propose("Two", body="b"), block("Make", MAKE)), "Task"
    )
    assert [line.blocks for line in lines] == [("One", "Two")]


def test_n8ns_jira_block_maps_its_settings_to_jiras_field_ids_and_asks_with_the_system_key():
    extra = {
        "assignee": locator("abc"),
        "description": "Notes",
        "componentIds": ["10500"],
        "customFieldsUi": {
            "customFieldsValues": [{"fieldId": locator("customfield_10035"), "fieldValue": "x"}]
        },
        "labels": ["wab"],
        "parentIssueKey": "SUP-1",
        "priority": locator("3"),
        "reporter": locator("abc"),
        "updateHistory": True,
    }
    (line,) = write_lines(document(jira_create(additionalFields=extra)), "Task")
    assert line == JiraNewTicket(
        blocks=("Create ticket",),
        asks_as="system_key",
        project="10000",
        issue_type="10001",
        by="id",
        sends=frozenset(
            {
                "project",
                "issuetype",
                "summary",
                "assignee",
                "description",
                "components",
                "customfield_10035",
                "labels",
                "parent",
                "priority",
                "reporter",
            }
        ),
    )


def test_n8ns_jira_block_left_at_its_defaults_creates_a_ticket():
    plain = block("Create", JIRA, project=locator("10000", "id"), issueType="10001")
    (line,) = write_lines(document(plain), "Task")
    assert isinstance(line, JiraNewTicket)
    assert (line.project, line.issue_type) == ("10000", "10001")
    server = jira_create(additionalFields={"serverLabels": ["wab"]})
    (labelled,) = write_lines(document(server), "Task")
    assert isinstance(labelled, JiraNewTicket) and "labels" in labelled.sends


def test_adr_test_5_a_project_set_while_the_run_runs_and_a_comment_are_not_checked():
    """ADR 0067, test 5, the line half: both lines say Not checked."""
    picked = jira_create("Pick", project=locator("={{ $json.project }}"))
    typed = jira_create("Type", issueType=locator("={{ $json.type }}"))
    comment = block("Comment", JIRA, resource="issueComment", operation="add", issueKey="SUP-1")
    lines = write_lines(document(picked, typed, comment), "Task")
    assert lines == (
        NotCheckedLine(
            ("Pick",), "Jira", "Not checked. “Pick” sets its Jira project while the run runs."
        ),
        NotCheckedLine(
            ("Type",), "Jira", "Not checked. “Type” sets its issue type while the run runs."
        ),
        NotCheckedLine(
            ("Comment",),
            "Jira",
            "Not checked. Only a new Jira ticket is checked, and “Comment” makes another change "
            "in Jira.",
        ),
    )


def test_a_custom_field_picked_while_the_run_runs_leaves_only_that_part_not_checked():
    picked = {"customFieldsValues": [{"fieldId": locator("={{ $json.f }}"), "fieldValue": "x"}]}
    (line,) = write_lines(document(jira_create(additionalFields={"customFieldsUi": picked})), "T")
    assert isinstance(line, JiraNewTicket)
    assert line.maybe == frozenset({ANY_CUSTOM_FIELD})
    assert line.not_checked == ("a custom field, set while the run runs",)


def test_reads_and_notices_make_no_line():
    lines = write_lines(
        document(
            block("Get", JIRA, operation="get", issueKey="SUP-1"),
            block("Read", "CUSTOM.wabRead", source="jira_tickets", place="SUP"),
            block("Tell", "CUSTOM.wabTell"),
            block("Page", CONFLUENCE, operation="get", page=locator("123")),
        ),
        "Task",
    )
    assert lines == ()


def test_confluence_page_updates_name_the_page_and_a_new_page_names_its_space():
    lines = write_lines(
        document(
            block("Update", CONFLUENCE, operation="update", page=locator("123", "id")),
            block("Append", CONFLUENCE, operation="append", page=locator("456")),
            block(
                "By link",
                CONFLUENCE,
                operation="update",
                page=locator("https://x.atlassian.net/wiki/spaces/D/pages/789/Plan", "url"),
            ),
            block("New", CONFLUENCE, space=locator("98432", "id")),
        ),
        "Task",
    )
    assert lines == (
        ConfluencePage(("Update",), "123"),
        ConfluencePage(("Append",), "456"),
        ConfluencePage(("By link",), "789"),
        ConfluenceSpace(("New",), "98432"),
    )


def test_confluence_pages_that_cant_be_named_and_other_changes_are_not_checked():
    lines = write_lines(
        document(
            block("Picked", CONFLUENCE, operation="update", page=locator("={{ $json.id }}")),
            block("Titled", CONFLUENCE, operation="update", page=locator("Plan", "title")),
            block("Gone", CONFLUENCE, operation="delete", page=locator("123")),
        ),
        "Task",
    )
    assert [(line.blocks, line.words) for line in lines if isinstance(line, NotCheckedLine)] == [
        (("Picked",), "Not checked. “Picked” sets its Confluence page while the run runs."),
        (("Titled",), "Not checked. “Titled” names its Confluence page by its title."),
        (
            ("Gone",),
            "Not checked. Only a page update or a new page is checked, and “Gone” makes another "
            "change in Confluence.",
        ),
    ]


@pytest.mark.parametrize("kind", [CONFLUENCE, f"{CONFLUENCE}Tool"])
@pytest.mark.parametrize(
    ("resource", "operation", "needs"),
    [
        ("page", "create", "write:page"),
        ("page", "update", "write:page"),
        ("page", "append", "write:page"),
        ("page", "delete", "delete:page"),
        ("page", "addComment", "write:comment"),
        ("page", "deleteComment", "delete:comment"),
        ("page", "addLabels", "write:label"),
        ("page", "removeLabel", "write:label"),
        ("attachment", "upload", "write:attachment"),
        ("attachment", "delete", "delete:attachment"),
        ("page", "={{ $json.do }}", "write:page"),
        ("={{ $json.on }}", "get", "write:page"),
        ("page", "oneN8nAddedSince", "write:page"),
        ("page", "get", None),
    ],
)
def test_each_change_in_confluence_says_the_access_it_needs(
    kind: str, resource: str, operation: str, needs: str | None
):
    changing = document(block("Do", kind, resource=resource, operation=operation))
    expected = frozenset() if needs is None else frozenset({f"{needs}:confluence"})
    assert access_needed(changing).get("Confluence", frozenset()) == expected
    said = [needed_by(line) for line in write_lines(changing, "Task")]
    assert said == ([] if needs is None else [expected]), "the live check has a line to stop"


def carrying(node_type: str, version: float = 4.2, **parameters: Any) -> Any:
    """A block that names the Confluence sign-in's key, as Deploy to live attaches keys."""
    lent = {"wab-s-0123456789": made_key("confluence", CONFLUENCE_CLOUD.kind, bound=True)}
    named = {CONFLUENCE_CLOUD.kind: {"id": "a-mock", "name": "Confluence"}}
    node = {**block("Call", node_type, version, **parameters), "credentials": named}
    return attach_keys(document(node), lent)


CHANGES_PAGES = frozenset({ADDS_AND_EDITS_PAGES})


@pytest.mark.parametrize("node_type", [HTTP_REQUEST, f"{HTTP_REQUEST}Tool"])
@pytest.mark.parametrize(
    ("version", "parameters", "needs"),
    [
        (4.2, {}, frozenset()),
        (4.2, {"method": "GET"}, frozenset()),
        (4.2, {"method": "head"}, frozenset()),
        (4.2, {"method": "POST"}, CHANGES_PAGES),
        (4.2, {"method": "DELETE"}, CHANGES_PAGES),
        (4.2, {"method": "={{ $json.method }}"}, CHANGES_PAGES),
        (4.2, {"method": "=GET"}, CHANGES_PAGES),
        (4.2, {"method": "ONE WE DONT KNOW"}, CHANGES_PAGES),
        (4.2, {"method": None}, CHANGES_PAGES),
        (4.2, {"requestMethod": "POST"}, frozenset()),
        (1, {"requestMethod": "POST"}, CHANGES_PAGES),
        (2, {"method": "GET", "requestMethod": "PUT"}, CHANGES_PAGES),
    ],
)
def test_a_call_with_the_sign_in_s_key_changes_confluence_unless_it_only_reads(
    node_type: str, version: float, parameters: dict[str, Any], needs: frozenset[str]
):
    calling = carrying(node_type, version, **parameters)
    assert access_needed(calling).get("Confluence", frozenset()) == needs
    said = [line for line in write_lines(calling, "Task") if needed_by(line)]
    assert [(line.system, needed_by(line)) for line in said] == [("Confluence", needs)] * bool(
        needs
    )


@pytest.mark.parametrize("node_type", sorted(SERVED))
def test_every_kind_of_block_that_gets_the_key_has_an_answer(node_type: str):
    """Whatever block `MadeKey.goes_to` hands the key to counts as changing Confluence, until
    code here can show it only reads."""
    calling = carrying(node_type, method="POST")
    [node] = calling["nodes"]
    if CONFLUENCE_CLOUD.kind not in node.get("credentials", {}):
        return
    assert access_needed(calling) == {"Confluence": CHANGES_PAGES}
    assert any(needed_by(line) == CHANGES_PAGES for line in write_lines(calling, "Task"))
    can_read = access_needed(carrying(node_type)) == {}
    assert can_read == (node_type in {HTTP_REQUEST, f"{HTTP_REQUEST}Tool"})


@pytest.mark.parametrize("version", [1, 4.2])
def test_an_older_http_request_is_read_by_its_own_setting_for_the_method(version: float):
    """Before version 3 n8n kept the method in requestMethod."""
    calling = document(block("Call", HTTP_REQUEST, version, requestMethod="POST"))
    assert len(write_lines(calling, "Task")) == (1 if version < 3 else 0)


def test_the_two_answers_agree_on_n8n_s_own_block_with_an_odd_setting():
    odd = document(block("Pages", CONFLUENCE, 1, resource=None))
    assert access_needed(odd) == {"Confluence": CHANGES_PAGES}
    assert [needed_by(line) for line in write_lines(odd, "Task")] == [CHANGES_PAGES]


def test_a_call_without_the_key_or_turned_off_needs_nothing_at_confluence():
    assert access_needed(document(block("Call", HTTP_REQUEST, 4.2, method="POST"))) == {}
    off = carrying(HTTP_REQUEST, method="POST")
    off["nodes"][0]["disabled"] = True
    assert access_needed(off) == {}


TEAMS_SAID = "Microsoft Teams account"


@pytest.mark.parametrize(
    ("parameters", "needs"),
    [
        ({"resource": "channel", "operation": "get"}, None),
        ({"resource": "channel", "operation": "getAll"}, None),
        ({}, "Channel.Create"),
        ({"resource": "channelMessage"}, POSTS_IN_CHANNELS),
        ({"resource": "channelMessage", "operation": "create"}, POSTS_IN_CHANNELS),
        ({"resource": "channelMessage", "operation": "getAll"}, "ChannelMessage.Read.All"),
        ({"resource": "chatMessage", "operation": "sendAndWait"}, "ChatMessage.Send"),
        ({"resource": "channelMessage", "operation": "={{ $json.do }}"}, CANT_NAME_IN_TEAMS),
        ({"resource": "chatMessage", "operation": "={{ 'create' }}"}, CANT_NAME_IN_TEAMS),
        ({"resource": "={{ 'task' }}", "operation": "deleteTask"}, CANT_NAME_IN_TEAMS),
        ({"resource": "=x", "operation": "create"}, CANT_NAME_IN_TEAMS),
        ({"resource": "channelMessage", "operation": "a new one"}, CANT_NAME_IN_TEAMS),
        ({"resource": "a new one", "operation": "create"}, CANT_NAME_IN_TEAMS),
        ({"resource": "__CUSTOM_API_CALL__"}, CANT_NAME_IN_TEAMS),
        ({"resource": "channel", "operation": "__CUSTOM_API_CALL__"}, CANT_NAME_IN_TEAMS),
        ({"resource": "channel", "operation": "delete"}, CANT_NAME_IN_TEAMS),
        ({"resource": 3, "operation": "create"}, CANT_NAME_IN_TEAMS),
    ],
)
def test_n8n_s_teams_block_says_the_access_it_needs(parameters: dict[str, Any], needs: str | None):
    """A post is a notice, so no other line speaks of it, and a sign-in that only reads can't
    make it (ADR 0071, section 6). What the table can't name needs access no sign-in has, since
    the lent token may carry more than the Admin picked (the review of #620)."""
    posting = document(block("Post", TEAMS, 2, **parameters))
    expected = {} if needs is None else {TEAMS_SAID: frozenset({needs})}
    assert access_needed(posting) == expected
    said = write_lines(posting, "Task")
    assert {line.system: needed_by(line) for line in said if needed_by(line)} == expected
    assert [line_of(kept) for kept in lines_json(said)] == list(said)


@pytest.mark.parametrize(
    ("node_type", "version", "parameters"),
    [
        (TEAMS, 1.1, {"resource": "channel", "operation": "delete"}),
        (TEAMS, 1, {"resource": "channelMessage", "operation": "create"}),
        (TEAMS, None, {"resource": "channelMessage", "operation": "create"}),
        (TEAMS, 3, {"resource": "channelMessage", "operation": "create"}),
        (f"{TEAMS}Tool", 1, {"resource": "channelMessage", "operation": "create"}),
        (TEAMS_TRIGGER, 2, {"event": "newChannel"}),
    ],
)
def test_a_version_of_a_teams_block_the_table_doesn_t_map_needs_what_no_sign_in_has(
    node_type: str, version: float | None, parameters: dict[str, Any]
):
    node = block("Do", node_type, 2, **parameters)
    node["typeVersion"] = version
    assert access_needed(document(node)) == {TEAMS_SAID: frozenset({CANT_NAME_IN_TEAMS})}


@pytest.mark.parametrize("node_type", sorted(TEAMS_VERSIONS))
def test_everything_n8n_s_teams_blocks_do_in_a_mapped_version_is_in_the_table(node_type: str):
    """Read from the blocks the pinned n8n serves, so a new operation or event fails here, not
    only by failing closed in a check."""
    served = SERVED_BLOCKS[node_type]
    block = SERVED_BLOCKS[served.get("tool_of", node_type)]
    mapped = [
        version
        for version in block["versions"]
        if set(version.get("versions", [served["default_version"]])) & TEAMS_VERSIONS[node_type]
    ]
    assert mapped, "a mapped version is still served"
    for version in mapped:
        if node_type == TEAMS_TRIGGER:
            (event,) = (p for p in version["parameters"] if p["name"] == "event")
            assert {option["value"] for option in event["options"]} == set(TEAMS_EVENTS)
            continue
        done = {
            f"{op['resource']} {op['value']}"
            for op in version["operations"]
            if not op["value"].startswith("__")
        }
        assert done == set(TEAMS_NEEDS)


def test_every_operation_of_n8n_s_teams_block_has_an_answer():
    entry = NODE_CLASSES.entry(TEAMS)
    assert isinstance(entry, OnType)
    classed = entry.versions["2"]
    assert isinstance(classed, Resources)
    named = {
        f"{resource} {operation}"
        for resource, operations in classed.operations.items()
        if isinstance(operations, Operations)
        for operation in operations.classes
        if not operation.startswith("__")
    }
    assert named == set(TEAMS_NEEDS), "an operation n8n added since is in the table"
    assert set(entry.versions) == {"2", "1", "1.1"}, "a version n8n added since is mapped"
    for resource, operations in classed.operations.items():
        if isinstance(operations, Operations):
            assert TEAMS_DEFAULTS.get(resource, "create") == operations.default


def test_the_teams_key_goes_on_its_block_with_no_site_and_on_no_other_system_s():
    made = {"wab-s-0123456789": made_key("teams", TEAMS_ACCOUNT.kind, True, "a-directory")}
    named = {TEAMS_ACCOUNT.kind: {"id": "a-mock", "name": "x"}}
    other = {**block("Call", HTTP_REQUEST, 4.2, method="POST"), "credentials": named}
    laid = attach_keys(document(block("Post", TEAMS, 2), block("Page", CONFLUENCE), other), made)
    post, page, call = laid["nodes"]
    assert "credentials" not in call, "nor on a block that calls any address"
    assert post["credentials"] == {
        TEAMS_ACCOUNT.kind: {"id": "wab-s-0123456789", "name": "Microsoft Teams"}
    }
    assert "site" not in post["parameters"]
    assert "credentials" not in page


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_call_that_names_the_teams_key_never_counts_as_only_reading(method: str):
    key = {TEAMS_ACCOUNT.kind: {"id": "wab-s-0123456789", "name": "x"}}
    call = {**block("Call", HTTP_REQUEST, 4.2, method=method), "credentials": key}
    assert access_needed({"nodes": [call]}) == {TEAMS_SAID: frozenset({CANT_NAME_IN_TEAMS})}


@pytest.mark.parametrize(
    ("event", "needs"),
    [
        ({"event": "newChannel"}, None),
        ({}, "ChannelMessage.Read.All"),
        ({"event": "newChatMessage"}, "Chat.Read"),
        ({"event": "={{ $json.x }}"}, CANT_NAME_IN_TEAMS),
        ({"event": "a new one"}, CANT_NAME_IN_TEAMS),
    ],
)
def test_n8n_s_teams_trigger_needs_what_it_watches(event: dict[str, Any], needs: str | None):
    watching = document(block("Watch", TEAMS_TRIGGER, 1, **event))
    expected = {} if needs is None else {TEAMS_SAID: frozenset({needs})}
    assert access_needed(watching) == expected


def test_the_access_a_line_needs_is_kept_and_an_older_line_says_none():
    line = NotCheckedLine(("Tidy",), "Confluence", "Not checked.", ("delete:page:confluence",))
    [kept] = lines_json([line])
    assert line_of(kept) == line
    older = {k: v for k, v in kept.items() if k != "needs"}
    assert line_of(older) == NotCheckedLine(("Tidy",), "Confluence", "Not checked.")


def test_every_other_system_says_not_checked():
    lines = write_lines(
        document(
            block("Issue", "n8n-nodes-base.github", operation="create", resource="issue"),
            block("Ticket", "n8n-nodes-base.serviceNow", resource="incident", operation="create"),
            block("Call", "n8n-nodes-base.httpRequest", 4.2, method="POST", url="https://x.io"),
            block("Fetch", "n8n-nodes-base.httpRequest", 4.2, url="https://x.io"),
        ),
        "Task",
    )
    assert [(line.blocks, line.system) for line in lines] == [
        (("Issue",), "GitHub"),
        (("Ticket",), "ServiceNow"),
        (("Call",), "the address it calls"),
    ]
    assert [line.words for line in lines if isinstance(line, NotCheckedLine)][0] == (
        "Not checked. Only Jira and Confluence are checked, and “Issue” may write to GitHub."
    )
    assert all(isinstance(line, NotCheckedLine) for line in lines)


def test_a_deploy_record_keeps_each_line_as_json_and_reads_it_back_the_same():
    """PR 3: the deploy record keeps the lines its version had at the press (`live_lines`), so
    later checks read one fixed set."""
    lines = write_lines(
        document(
            propose(body="={{ $json.notes }}"),
            block("Make", MAKE),
            jira_create(additionalFields={"labels": ["wab"], "componentIds": ["10"]}),
            block("Update", CONFLUENCE, resource="page", operation="update", page="4821"),
            block("New page", CONFLUENCE, resource="page", operation="create", space="DOCS"),
            block("Comment", JIRA, resource="issueComment", operation="add"),
        ),
        "Task",
    )
    kept = lines_json(lines)

    assert tuple(line_of(line) for line in kept) == lines
    assert [line["system"] for line in kept] == ["Jira", "Jira", "Confluence", "Confluence", "Jira"]
    assert kept[0] == {
        "kind": "jira_new_ticket",
        "system": "Jira",
        "blocks": ["Propose"],
        "asks_as": "writer",
        "project": "SUP",
        "issue_type": "Task",
        "by": "name",
        "sends": ["issuetype", "labels", "project", "summary"],
        "maybe": ["description"],
        "not_checked": ["Description, set while the run runs"],
    }
    assert lines_json(tuple(line_of(line) for line in kept)) == kept, "the same JSON again"


def test_a_line_kept_in_a_shape_this_release_doesnt_know_is_refused():
    for kept in ({"kind": "servicenow_incident", "system": "ServiceNow"}, {"system": "Jira"}, {}):
        with pytest.raises(ValueError):
            line_of(kept)
