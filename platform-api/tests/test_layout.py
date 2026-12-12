"""The Planner's layouts, as the drafts the platform saves in n8n (ENGINE-PLAN 2.5).

Each draft must match its golden document in tests/golden/n8n/. After a deliberate change, run
`UPDATE_GOLDEN=1 uv run pytest tests/test_layout.py` and read the diff before committing it."""

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.layout import (
    ABOUT,
    ADDS_START,
    CREATE_TICKET,
    NEWER,
    START,
    LayoutPlan,
    N8nBlock,
    PlannedAgent,
    agent_cards,
    fixed_for_you,
    lay_out,
    release_notice,
    slack_notice,
    watchlist,
)
from platform_api.builder.n8n_draft import (
    CHECKING,
    FIT,
    ApprovalStep,
    Checked,
    DraftRefused,
    approval_steps,
    check_draft,
    not_run_in_tests,
)
from platform_api.builder.workflow_report import (
    WRITE_TAG_ASKED,
    WRITE_TAG_UNASKED,
    block_steps,
    tag_of,
)
from platform_api.orchestration import (
    ASK_EXITS,
    KEYS,
    TYPE_OF,
    KnownOptions,
    Schedule,
    grade,
    read_flow,
    unpinned_for_tests,
)
from platform_api.orchestration.platform_keys import made_key
from tests.support import TEAM_ZONE

GOLDEN = Path(__file__).parent / "golden" / "n8n"
ERROR_WORKFLOW = "wfErrorReporter01"
LINK = "https://portal.example/workflows/uc_01JB8RELEASE"
CHECKER = PlannedAgent(
    VERSION_CHECKER_ID,
    "Version checker",
    (("GitHub repository", "langchain-ai/langgraph"), ("Jira project", "MOCK")),
    writes=True,
)
DIGEST = PlannedAgent(
    "crd_sprint_digest", "Sprint digest", (("Jira project", "MOCK"),), writes=False
)
RELEASE_CHECK = LayoutPlan(
    "uc_01JB8RELEASE",
    "LangGraph release check",
    LINK,
    Schedule("every_day", "08:00", TEAM_ZONE),
    (CHECKER,),
    ERROR_WORKFLOW,
    TEAM_ZONE,
)
AGENT_CARDS = LayoutPlan(
    "uc_01JB9CARDS",
    "Weekly release and sprint check",
    LINK,
    Schedule("monday", "09:00", TEAM_ZONE),
    (DIGEST, CHECKER),
    ERROR_WORKFLOW,
    TEAM_ZONE,
)
WATCHLIST = LayoutPlan(
    "uc_01JC2WATCH",
    "Software watchlist",
    LINK,
    Schedule("monday", "09:00", TEAM_ZONE),
    (),
    ERROR_WORKFLOW,
    TEAM_ZONE,
)


def drafted(laid: dict[str, Any], plan: LayoutPlan) -> Checked:
    checked = check_draft(laid, ERROR_WORKFLOW, plan.time_zone)
    assert isinstance(checked, Checked), checked
    return checked


def matches_golden(name: str, document: dict[str, Any]) -> None:
    path = GOLDEN / f"{name}.json"
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        path.write_text(text)
    assert json.loads(path.read_text()) == document, f"{path.name} differs from the layout"


def edges(document: dict[str, Any]) -> set[tuple[str, int, str]]:
    return {
        (source, index, target["node"])
        for source, outputs in document["connections"].items()
        for index, targets in enumerate(outputs["main"])
        for target in targets
    }


def test_the_release_check_is_the_sketch_s_blocks_with_the_ask_the_planner_laid_out() -> None:
    checked = drafted(lay_out(RELEASE_CHECK), RELEASE_CHECK)
    assert checked.document == lay_out(RELEASE_CHECK), "the checker adds nothing"
    matches_golden("release_check", checked.document)
    names = [node["name"] for node in checked.document["nodes"]]
    assert names == [
        "About this workflow",
        "Daily 8:00",
        "Start from the Portal",
        "Read release",
        "Compare",
        "Newer?",
        "Ask an Approver",
        "Create ticket",
        "Nothing to change",
    ]
    yes = ASK_EXITS.index("Yes")
    quiet = ASK_EXITS.index("Nothing to change")
    assert {
        (NEWER, 0, "Ask an Approver"),
        (NEWER, 1, "Nothing to change"),
        ("Ask an Approver", yes, CREATE_TICKET),
        ("Ask an Approver", quiet, "Nothing to change"),
    } <= edges(checked.document)
    assert checked.graded.grade == "can_run"


def test_the_build_log_reads_as_the_sketch_s_set_up_card() -> None:
    checked = drafted(lay_out(RELEASE_CHECK), RELEASE_CHECK)
    assert checked.lines == (
        ("check", FIT),
        ("status", CHECKING),
        (
            "note",
            "I added an approval step. Before each ticket is made, "
            "an Approver must approve it in the Portal.",
        ),
    )


def test_agent_cards_run_in_order_and_end_with_the_yes_and_the_write() -> None:
    laid = agent_cards(AGENT_CARDS)
    checked = drafted(laid, AGENT_CARDS)
    matches_golden("agent_cards", checked.document)
    assert ("Sprint digest", 0, "Version checker") in edges(checked.document)
    assert ("Version checker", 0, "Ask an Approver") in edges(checked.document)


def test_agent_cards_that_only_read_have_no_yes_and_no_write() -> None:
    plan = LayoutPlan("uc_reads", "Sprint digest", LINK, None, (DIGEST,), ERROR_WORKFLOW, TEAM_ZONE)
    checked = drafted(lay_out(plan), plan)
    kinds = {node["type"] for node in checked.document["nodes"]}
    assert "CUSTOM.wabAskForYes" not in kinds
    assert "CUSTOM.wabMakeApprovedChanges" not in kinds
    [note] = [n for n in checked.document["nodes"] if n["name"] == ABOUT]
    assert "Jira" not in note["parameters"]["content"], "it changes nothing in Jira"
    assert "n8n-nodes-base.scheduleTrigger" not in kinds, "it runs only by hand"
    assert checked.lines == (("check", FIT),)


def test_the_watchlist_reads_every_watched_software_then_checks_them_at_once() -> None:
    checked = drafted(watchlist(WATCHLIST), WATCHLIST)
    matches_golden("watchlist", checked.document)
    assert checked.graded.grade == "can_run"


@pytest.mark.parametrize("zone", [TEAM_ZONE, "Europe/London"])
def test_the_schedule_always_names_its_hour_and_minute_in_the_team_time_zone(zone: str) -> None:
    plan = replace(RELEASE_CHECK, schedule=Schedule("every_day", "08:00", zone), time_zone=zone)
    document = lay_out(plan)
    [when] = [n for n in document["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger"]
    assert when["parameters"] == {
        "rule": {"interval": [{"field": "days", "triggerAtHour": 8, "triggerAtMinute": 0}]}
    }
    assert document["settings"]["timezone"] == zone
    assert drafted(document, plan).graded.grade == "can_run"


def test_the_same_use_case_always_gets_the_same_document() -> None:
    assert lay_out(RELEASE_CHECK) == lay_out(RELEASE_CHECK)
    other = LayoutPlan("uc_other", *list(RELEASE_CHECK.__dict__.values())[1:])
    assert lay_out(other)["nodes"][0]["id"] != lay_out(RELEASE_CHECK)["nodes"][0]["id"]


@pytest.mark.parametrize("plan", [RELEASE_CHECK, AGENT_CARDS])
def test_the_planner_lays_out_an_ask_an_approver_step_before_each_write(plan: LayoutPlan) -> None:
    """The step is the Planner's, kept until the Operator removes it (ADR 0061, section 2). Code
    never adds it: the layout can run as it is, with no risk note for a write nobody asks."""
    laid = lay_out(plan)
    graded = grade(laid, ERROR_WORKFLOW, TEAM_ZONE)
    assert (graded.grade, graded.notes) == ("can_run", ())
    assert approval_steps(laid) == (
        ApprovalStep(
            CREATE_TICKET,
            kept=True,
            words="It waits for an Approver on each run, before each ticket is made.",
        ),
    )


@pytest.mark.parametrize("plan", [RELEASE_CHECK, AGENT_CARDS])
def test_a_layout_with_the_step_removed_runs_the_write_unasked_with_a_risk_note(
    plan: LayoutPlan,
) -> None:
    """The Operator removed the step on the set-up card (ADR 0061, section 6). The write runs
    with no approval on each run, which is a risk note, never a stop."""
    laid = lay_out(replace(plan, ask_before_writes=False))
    graded = grade(laid, ERROR_WORKFLOW, TEAM_ZONE)
    assert graded.grade == "can_run"
    assert [(f.rule, f.block) for f in graded.notes] == [("no_yes_before_write", CREATE_TICKET)]
    assert TYPE_OF["ask"] not in {node["type"] for node in laid["nodes"]}
    assert approval_steps(laid) == (
        ApprovalStep(
            CREATE_TICKET,
            kept=False,
            words="Nothing waits for an Approver on each run before each ticket is made.",
        ),
    )


@pytest.mark.parametrize("plan", [RELEASE_CHECK, AGENT_CARDS])
def test_a_write_with_no_step_never_says_it_waits_for_approval(plan: LayoutPlan) -> None:
    """DG11's leftover: the n8n note, the report's step and the run line said every change waits
    for approval in Teams, though a write with no step before it waits for nobody."""
    for ask, note, tag in (
        (True, "Each change to Jira waits for an Approver in the Portal", WRITE_TAG_ASKED),
        (False, "Changes to Jira are made with no approval on each run.", WRITE_TAG_UNASKED),
    ):
        laid = lay_out(replace(plan, ask_before_writes=ask))
        by_name = {node["name"]: node for node in laid["nodes"]}
        assert note in by_name["About this workflow"]["parameters"]["content"]
        assert tag_of(read_flow(laid).blocks[CREATE_TICKET], unasked=not ask) == tag


def test_the_watchlist_lays_out_its_own_ask_an_approver_step() -> None:
    laid = watchlist(WATCHLIST)
    assert [step.kept for step in approval_steps(laid)] == [True]


def test_a_layout_that_only_reads_has_no_approval_step() -> None:
    plan = LayoutPlan("uc_reads", "Sprint digest", LINK, None, (DIGEST,), ERROR_WORKFLOW, TEAM_ZONE)
    assert approval_steps(lay_out(plan)) == ()


def test_a_write_with_no_ask_before_it_is_a_step_that_is_not_kept() -> None:
    laid = lay_out(RELEASE_CHECK)
    laid["connections"][NEWER]["main"][0] = [{"node": CREATE_TICKET, "type": "main", "index": 0}]
    [step] = approval_steps(laid)
    assert (step.write, step.kept) == (CREATE_TICKET, False)


def test_a_layout_with_a_block_that_is_not_on_is_never_saved() -> None:
    laid = lay_out(RELEASE_CHECK)
    laid["nodes"].append({"id": "h", "name": "Post it", "type": "n8n-nodes-base.executeCommand"})
    refused = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE)
    assert isinstance(refused, DraftRefused)
    assert [f.block for f in refused.findings] == ["Post it"]


def test_a_write_some_path_reaches_with_no_yes_is_saved_with_a_risk_note() -> None:
    """A write after the Ask's No exit reaches the write with no yes. The checker adds none, and
    the version runs with a risk note that says so (ADR 0061, section 5)."""
    laid = drafted(lay_out(RELEASE_CHECK), RELEASE_CHECK).document
    no = ASK_EXITS.index("No")
    laid["connections"]["Ask an Approver"]["main"][no] = [
        {"node": CREATE_TICKET, "type": "main", "index": 0}
    ]
    checked = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE)
    assert isinstance(checked, Checked), checked
    assert [(f.rule, f.block) for f in checked.graded.notes] == [
        ("no_yes_before_write", CREATE_TICKET)
    ]
    assert [(step.write, step.kept) for step in approval_steps(laid)] == [(CREATE_TICKET, False)]


SLACK = slack_notice("Tell Slack", "C0123ABCD", "A newer LangGraph release is out.")
PLATFORM_KEYS = KnownOptions(
    frozenset({VERSION_CHECKER_ID}),
    {},
    {VERSION_CHECKER_ID: {"GitHub repository": None, "Jira project": None}},
    {KEYS["slack"].id: made_key("slack", "slackApi", True)},
)
"""What the editor lists, and the key the platform made for Slack."""


def test_the_release_check_may_tell_slack_with_the_platform_s_key_and_needs_no_yes() -> None:
    """n8n's own Slack block posts to the channel written in it, with the key the platform made,
    and changes no data, so the checker adds no yes and grades it safe (ADR 0045)."""
    laid = release_notice(RELEASE_CHECK, "langchain-ai/langgraph", "MOCK", SLACK)
    checked = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE, PLATFORM_KEYS)
    assert isinstance(checked, Checked), checked
    matches_golden("release_notice", checked.document)
    [note] = [n for n in checked.document["nodes"] if n["name"] == ABOUT]
    assert "Jira" not in note["parameters"]["content"], "it changes nothing in Jira"
    [slack] = [n for n in checked.document["nodes"] if n["name"] == "Tell Slack"]
    assert slack["type"] == "n8n-nodes-base.slack"
    assert slack["credentials"] == {
        "slackApi": {"id": "wab-slack-send", "name": KEYS["slack"].name}
    }
    assert "retryOnFail" not in slack, "a retried post would post twice"
    assert (NEWER, 0, "Tell Slack") in edges(checked.document)
    kinds = {node["type"] for node in checked.document["nodes"]}
    assert "CUSTOM.wabAskForYes" not in kinds
    assert checked.lines == (
        ("check", FIT),
        ("note", not_run_in_tests("Tell Slack")),
    )
    assert checked.document["pinData"] == {
        "Tell Slack": [{"json": {"skipped": "Tell Slack skipped in the test run."}}]
    }, "n8n uses the pinned output in a run by hand, a test run, and ignores it in every other run"
    assert unpinned_for_tests(checked.document) == []
    del checked.document["pinData"]
    assert unpinned_for_tests(checked.document) == ["Tell Slack"]


def test_without_the_platform_s_key_the_slack_notice_is_never_saved() -> None:
    laid = release_notice(RELEASE_CHECK, "langchain-ai/langgraph", "MOCK", SLACK)
    refused = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE)
    assert isinstance(refused, DraftRefused)
    assert [f.text for f in refused.findings] == [
        "“Tell Slack” has no key: the platform has none for it.",
        "“Tell Slack” uses a key the platform did not make.",
    ]


def test_a_layout_never_places_an_n8n_block_that_deletes() -> None:
    off = N8nBlock(
        "Off", "n8n-nodes-base.slack", 2.7, {"operation": "delete"}, KEYS["slack"], "slackApi"
    )
    with pytest.raises(ValueError):
        release_notice(RELEASE_CHECK, "langchain-ai/langgraph", "MOCK", off)


def test_a_post_to_a_channel_an_expression_picks_is_saved_with_a_risk_note() -> None:
    picked = {
        "select": "channel",
        "channelId": {"__rl": True, "value": "={{ $json.to }}", "mode": "id"},
    }
    post = N8nBlock("Post", "n8n-nodes-base.slack", 2.7, picked, KEYS["slack"], "slackApi")
    laid = release_notice(RELEASE_CHECK, "langchain-ai/langgraph", "MOCK", post)
    checked = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE, PLATFORM_KEYS)
    assert isinstance(checked, Checked), checked
    assert [(f.rule, f.block) for f in checked.graded.notes] == [
        ("notice_place_expression", "Post")
    ]


SCHEDULE_TRIGGER = "Schedule Trigger"


def made_in_the_editor(*extra: dict[str, Any], **settings: Any) -> dict[str, Any]:
    """A Schedule Trigger at 3am, then our Read, as n8n's editor saves them."""
    nodes: list[dict[str, Any]] = [
        {
            "id": "s1",
            "name": SCHEDULE_TRIGGER,
            "type": TYPE_OF["schedule"],
            "typeVersion": 1.3,
            "position": [40, 60],
            "parameters": {"rule": {"interval": [{"triggerAtHour": 3}]}},
        },
        {
            "id": "r1",
            "name": "Read",
            "type": TYPE_OF["read"],
            "typeVersion": 1,
            "position": [260, 60],
            "parameters": {"place": "langchain-ai/langgraph"},
        },
        *extra,
    ]
    return {
        "name": "React read",
        "nodes": nodes,
        "connections": {
            SCHEDULE_TRIGGER: {"main": [[{"node": "Read", "type": "main", "index": 0}]]}
        },
        "settings": {"executionOrder": "v1", **settings},
    }


def test_set_up_puts_right_each_setting_and_adds_the_start_beside_the_schedule() -> None:
    made = made_in_the_editor()
    fixed = fixed_for_you(made, "wf9", ERROR_WORKFLOW, TEAM_ZONE)
    assert fixed.fixed == (
        "sends its failures to the platform’s error workflow",
        "runs it on Singapore time",
        "keeps its test runs",
        "saves its progress",
        ADDS_START,
    )
    assert fixed.document["settings"] == {
        "executionOrder": "v1",
        "errorWorkflow": ERROR_WORKFLOW,
        "timezone": TEAM_ZONE,
        "saveManualExecutions": True,
        "saveExecutionProgress": True,
    }
    start = fixed.document["nodes"][-1]
    assert (start["name"], start["type"], start["position"]) == (START, TYPE_OF["start"], [40, 260])
    assert (
        start["webhookId"]
        != fixed_for_you(made, "wf10", ERROR_WORKFLOW, TEAM_ZONE).document["nodes"][-1]["webhookId"]
    ), "each workflow has its own start address"
    assert fixed == fixed_for_you(made, "wf9", ERROR_WORKFLOW, TEAM_ZONE), "the same every time"
    assert edges(fixed.document) == {(SCHEDULE_TRIGGER, 0, "Read"), (START, 0, "Read")}
    assert grade(fixed.document, ERROR_WORKFLOW, TEAM_ZONE).findings == ()
    assert made == made_in_the_editor(), "the document it was given is left as it was"


def test_a_layout_needs_nothing_put_right() -> None:
    laid = lay_out(RELEASE_CHECK)
    assert fixed_for_you(laid, "wf9", ERROR_WORKFLOW, TEAM_ZONE).fixed == ()
    assert fixed_for_you(laid, "wf9", ERROR_WORKFLOW, TEAM_ZONE).document == laid


@pytest.mark.parametrize(
    ("setting", "held"),
    [("saveManualExecutions", 1), ("saveExecutionProgress", "true"), ("timezone", "UTC")],
)
def test_a_setting_that_is_not_exactly_the_platform_s_is_put_right(setting: str, held: Any) -> None:
    made = made_in_the_editor(
        errorWorkflow=ERROR_WORKFLOW,
        timezone=TEAM_ZONE,
        saveManualExecutions=True,
        saveExecutionProgress=True,
    )
    made["settings"][setting] = held
    fixed = fixed_for_you(made, "wf9", ERROR_WORKFLOW, TEAM_ZONE)
    assert len(fixed.fixed) == 2 and fixed.fixed[-1] == ADDS_START
    wanted = {"saveManualExecutions": True, "saveExecutionProgress": True, "timezone": TEAM_ZONE}
    got = fixed.document["settings"][setting]
    assert (type(got), got) == (type(wanted[setting]), wanted[setting])


def test_with_no_error_workflow_loaded_its_failures_are_left_to_the_check() -> None:
    fixed = fixed_for_you(made_in_the_editor(), "wf9", None, TEAM_ZONE)
    assert "errorWorkflow" not in fixed.document["settings"]
    assert "sends its failures to the platform’s error workflow" not in fixed.fixed
    own = fixed_for_you(made_in_the_editor(errorWorkflow="wfTheirs"), "wf9", None, TEAM_ZONE)
    assert own.document["settings"]["errorWorkflow"] == "wfTheirs", "never named as nothing"


def test_start_from_the_portal_starts_every_block_each_schedule_starts_once() -> None:
    second = {
        "id": "s2",
        "name": "Weekly",
        "type": TYPE_OF["schedule"],
        "parameters": {"rule": {"interval": [{"field": "weeks"}]}},
    }
    tell = {"id": "t1", "name": "Tell", "type": TYPE_OF["tell"], "parameters": {}}
    made = made_in_the_editor(second, tell)
    made["connections"]["Weekly"] = {
        "main": [
            [
                {"node": "Read", "type": "main", "index": 0},
                {"node": "Tell", "type": "main", "index": 0},
            ]
        ]
    }
    fixed = fixed_for_you(made, "wf9", ERROR_WORKFLOW, TEAM_ZONE)
    assert fixed.document["connections"][START]["main"] == [
        [{"node": "Read", "type": "main", "index": 0}, {"node": "Tell", "type": "main", "index": 0}]
    ]


@pytest.mark.parametrize(
    "change",
    ["it has a start", "its schedule starts nothing", "its schedule is off"],
)
def test_no_start_is_added_where_one_is_there_or_nothing_would_start(change: str) -> None:
    made = made_in_the_editor()
    match change:
        case "it has a start":
            made["nodes"].append(
                {"id": "p1", "name": "Run it", "type": TYPE_OF["start"], "parameters": {}}
            )
        case "its schedule starts nothing":
            made["connections"] = {}
        case _:
            made["nodes"][0]["disabled"] = True
    fixed = fixed_for_you(made, "wf9", ERROR_WORKFLOW, TEAM_ZONE)
    assert ADDS_START not in fixed.fixed
    assert [n["name"] for n in fixed.document["nodes"]] == [n["name"] for n in made["nodes"]]


def test_a_disabled_start_is_no_start_and_a_taken_name_gets_a_number() -> None:
    off = {"id": "p1", "name": START, "type": TYPE_OF["start"], "disabled": True, "parameters": {}}
    fixed = fixed_for_you(made_in_the_editor(off), "wf9", ERROR_WORKFLOW, TEAM_ZONE)
    assert fixed.document["nodes"][-1]["name"] == f"{START} 2"
    assert (f"{START} 2", 0, "Read") in edges(fixed.document)


def test_a_document_the_checker_cannot_read_is_left_as_it_is() -> None:
    broken = {"name": "Broken", "nodes": "not a list", "connections": {}}
    assert fixed_for_you(broken, "wf9", ERROR_WORKFLOW, TEAM_ZONE).fixed == ()


def test_a_workflow_with_no_agent_lists_each_block_a_run_meets_by_its_own_name() -> None:
    tell = {"id": "t1", "name": "Tell Teams channel", "type": TYPE_OF["tell"], "parameters": {}}
    record = {"id": "c1", "name": "Record the run", "type": TYPE_OF["record"], "parameters": {}}
    made = made_in_the_editor(record, tell)
    made["connections"][SCHEDULE_TRIGGER] = {
        "main": [[{"node": "Record the run", "type": "main", "index": 0}]]
    }
    made["connections"]["Record the run"] = {
        "main": [[{"node": "Read", "type": "main", "index": 0}]]
    }
    made["connections"]["Read"] = {
        "main": [[{"node": "Tell Teams channel", "type": "main", "index": 0}]]
    }
    steps = block_steps(made)
    assert [(step.name, step.kind) for step in steps] == [
        ("Read", "step"),
        ("Tell Teams channel", "step"),
    ], "the schedule is the line's first step, and Record the run is never one"
    assert [step.description for step in steps] == ["Reads GitHub", "Tells the team"]
    assert block_steps(None) == []


def test_a_workflow_with_no_agent_keeps_its_approval_step_and_its_write_in_run_order() -> None:
    ask = {"id": "a1", "name": "Ask an Approver", "type": TYPE_OF["ask"], "parameters": {}}
    write = {"id": "w1", "name": "Create the ticket", "type": TYPE_OF["write"], "parameters": {}}
    made = made_in_the_editor(ask, write)
    made["connections"]["Read"] = {
        "main": [[{"node": "Ask an Approver", "type": "main", "index": 0}]]
    }
    made["connections"]["Ask an Approver"] = {
        "main": [[], [{"node": "Create the ticket", "type": "main", "index": 0}]]
    }
    assert [(step.name, step.kind) for step in block_steps(made)] == [
        ("Read", "step"),
        ("Ask an Approver", "approval"),
        ("Create the ticket", "write_action"),
    ]


def test_a_workflow_with_an_agent_names_its_steps_after_its_agents() -> None:
    assert block_steps(lay_out(RELEASE_CHECK)) == [], "the Version checker names the step"
