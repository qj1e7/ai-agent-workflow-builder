"""A drafted workflow laid out as an n8n workflow, with what every layout adds, then checked as
every layout is (ADR 0051, flow step 3)."""

from typing import Any

from platform_api.builder.layout import (
    ABOUT,
    BUILT_IN_SANDBOX,
    RECORD,
    RETRY,
    START,
    DraftedLayout,
    footprint,
    lay_out_drafted,
    made_words,
    overlaps,
    record_runs,
)
from platform_api.builder.workflow_report import WRITE_TAG_ASKED, WRITE_TAG_UNASKED, block_steps
from platform_api.orchestration import (
    TYPE_OF,
    KnownOptions,
    WorkflowPlan,
    attach_keys,
    grade,
    made_key,
    read_flow,
)
from platform_api.shared import TEAM_TIME_ZONE

ZONE = TEAM_TIME_ZONE.key
ERROR_WORKFLOW = "wfErrorReporter01"
SLACK_KEY = "wab-slack-send"
KNOWN = KnownOptions(
    frozenset(),
    {"jira.create_ticket": frozenset({"MOCK"})},
    {},
    {SLACK_KEY: made_key("slack", "slackApi", True)},
)
PROPOSE = {
    "action": "jira.create_ticket",
    "place": "<<jira_project>>",
    "title": "={{ 'New release ' + $json.tag }}",
    "subject": "={{ $json.tag }}",
}


def block(name: str, node_type: str, version: float, **parameters: Any) -> dict[str, Any]:
    return {"name": name, "type": node_type, "version": version, "parameters": parameters}


def wire(source: str, target: str, exit_name: str = "main", exit_index: int = 0) -> dict[str, Any]:
    return {
        "from_block": source,
        "exit": exit_name,
        "to_block": target,
        "exit_index": exit_index,
        "input_index": 0,
    }


def setting(id_: str, kind: str, value: str | None, block_name: str, path: str) -> dict[str, Any]:
    mark = "needed" if value is None else "filled"
    return {
        "id": id_,
        "kind": kind,
        "label": id_.replace("_", " "),
        "fills": [{"block": block_name, "parameter": path}],
        "value": value,
        "mark": mark,
    }


def release_check(run_time: str | None = "monday 09:00") -> WorkflowPlan:
    """The plan the mock drafter submits, as the runtime checked and marked it."""
    return WorkflowPlan.model_validate(
        {
            "name": "Release check",
            "blocks": [
                block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block(
                    "Read new releases",
                    "CUSTOM.wabRead",
                    1,
                    source="github_releases",
                    place="<<repository>>",
                ),
                block("Propose a ticket", "CUSTOM.wabProposeChange", 1, **PROPOSE),
                block("Ask for a yes", "CUSTOM.wabAskForYes", 1),
                block("Make the ticket", "CUSTOM.wabMakeApprovedChanges", 1),
            ],
            "wires": [
                wire("Every Monday", "Read new releases"),
                wire("Read new releases", "Propose a ticket"),
                wire("Propose a ticket", "Ask for a yes"),
                wire("Ask for a yes", "Make the ticket", "Yes", 1),
            ],
            "settings": [
                setting("run_time", "run_time", run_time, "Every Monday", "rule"),
                setting(
                    "repository",
                    "repository",
                    "langchain-ai/langgraph",
                    "Read new releases",
                    "place",
                ),
                setting("jira_project", "jira_project", "MOCK", "Propose a ticket", "place"),
            ],
        }
    )


def hacker_news() -> WorkflowPlan:
    """n8n's own Hacker News read straight after the schedule, then our Tell."""
    return WorkflowPlan.model_validate(
        {
            "name": "Hacker News digest",
            "blocks": [
                block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block(
                    "Top stories",
                    "n8n-nodes-base.hackerNews",
                    1,
                    resource="all",
                    operation="getAll",
                ),
                block("Tell the team", "CUSTOM.wabTell", 1, where="channel", what="result"),
            ],
            "wires": [wire("Every Monday", "Top stories"), wire("Top stories", "Tell the team")],
            "settings": [setting("run_time", "run_time", "monday 09:00", "Every Monday", "rule")],
        }
    )


def laid(plan: WorkflowPlan) -> dict[str, Any]:
    drafted = DraftedLayout(
        "uc_01JDRAFTED",
        "https://portal.example/workflows/uc_01JDRAFTED",
        plan,
        ERROR_WORKFLOW,
        ZONE,
    )
    values = {s.id: s.value for s in plan.settings if s.value is not None}
    return lay_out_drafted(drafted, values)


def checked(plan: WorkflowPlan) -> dict[str, Any]:
    return attach_keys(laid(plan), KNOWN.keys)


def nodes(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["name"]: node for node in document["nodes"]}


def test_the_drafted_release_check_passes_the_check_with_no_finding():
    document = checked(release_check())

    graded = grade(document, ERROR_WORKFLOW, ZONE, KNOWN)

    assert (graded.grade, graded.findings) == ("can_run", ())


def test_each_value_stands_where_its_placeholder_was():
    by_name = nodes(laid(release_check()))

    assert by_name["Read new releases"]["parameters"]["place"] == "langchain-ai/langgraph"
    assert by_name["Propose a ticket"]["parameters"]["place"] == "MOCK"
    assert by_name["Every Monday"]["parameters"]["rule"] == {
        "interval": [
            {"field": "weeks", "triggerAtDay": [1], "triggerAtHour": 9, "triggerAtMinute": 0}
        ]
    }


def test_it_adds_what_every_layout_adds():
    document = laid(release_check())
    by_name = nodes(document)
    flow = read_flow(document)

    assert document["settings"] == {
        "timezone": ZONE,
        "saveManualExecutions": True,
        "saveExecutionProgress": True,
        "executionOrder": "v1",
        "errorWorkflow": ERROR_WORKFLOW,
    }
    assert ABOUT in by_name
    assert "https://portal.example/workflows/uc_01JDRAFTED" in str(by_name[ABOUT]["parameters"])
    assert [e.target for e in flow.after(START)] == ["Read new releases"]
    assert by_name[START]["webhookId"]
    for ours in ("Read new releases", "Propose a ticket", "Make the ticket"):
        assert {k: by_name[ours][k] for k in RETRY} == RETRY
    assert "retryOnFail" not in by_name["Ask for a yes"]


def test_the_note_names_the_writes_that_wait_for_approval_and_none_where_it_changes_nothing():
    """Walkthrough 2, D-03: the sandbox note on a draft that reads GitHub and tells the team in
    Teams said every change to Jira waits for approval, though it changes nothing in Jira."""
    told = nodes(laid(hacker_news()))[ABOUT]["parameters"]["content"]
    ticket = nodes(laid(release_check()))[ABOUT]["parameters"]["content"]

    assert "Jira" not in told
    assert told.endswith("Safe to change here: when it runs, and the words in a block.")
    assert ticket.endswith(
        "A change to Jira waits for an Approver in the Portal only where an Ask an Approver step "
        "stands before it."
    )


def test_the_run_line_says_a_write_waits_for_approval_only_behind_the_step():
    document = laid(release_check())
    tags = {step.name: step.description for step in block_steps(document)}
    assert tags["Make the ticket"] == WRITE_TAG_ASKED
    nodes_now = [n for n in document["nodes"] if n["name"] != "Ask for a yes"]
    joined = {
        **document,
        "nodes": nodes_now,
        "connections": {
            name: links
            for name, links in document["connections"].items()
            if name != "Ask for a yes"
        }
        | {
            "Propose a ticket": {
                "main": [[{"node": "Make the ticket", "type": "main", "index": 0}]]
            }
        },
    }
    tags = {step.name: step.description for step in block_steps(joined)}
    assert tags["Make the ticket"] == WRITE_TAG_UNASKED


def test_the_run_line_says_a_block_nothing_connects_to_never_runs():
    document = laid(release_check())
    document["nodes"].append(
        {
            "id": "u",
            "name": "Tidy up",
            "type": "n8n-nodes-base.noOp",
            "typeVersion": 1,
            "position": [0, 0],
            "parameters": {},
        }
    )
    tags = {step.name: step.description for step in block_steps(document)}
    assert tags["Tidy up"] == "Not connected, so it never runs"
    assert tags["Make the ticket"] == WRITE_TAG_ASKED


def test_a_setting_still_needed_keeps_its_placeholder_and_the_check_says_so():
    document = checked(release_check(run_time=None))

    assert nodes(document)["Every Monday"]["parameters"]["rule"] == "<<run_time>>"
    assert grade(document, ERROR_WORKFLOW, ZONE, KNOWN).findings


def test_a_run_time_in_words_code_can_t_read_keeps_its_placeholder():
    document = laid(release_check(run_time="the first Monday of each month"))

    assert nodes(document)["Every Monday"]["parameters"]["rule"] == "<<run_time>>"


def test_a_write_with_no_yes_before_it_keeps_no_ask_and_runs_with_a_risk_note():
    plan = release_check().model_dump()
    plan["blocks"] = [b for b in plan["blocks"] if b["name"] != "Ask for a yes"]
    plan["wires"] = [*plan["wires"][:2], wire("Propose a ticket", "Make the ticket")]

    document = checked(WorkflowPlan.model_validate(plan))
    graded = grade(document, ERROR_WORKFLOW, ZONE, KNOWN)

    assert graded.grade == "can_run"
    assert [(f.rule, f.block) for f in graded.notes] == [("no_yes_before_write", "Make the ticket")]
    assert not any(n["type"] == "CUSTOM.wabAskForYes" for n in document["nodes"])


def test_n8n_s_own_block_that_posts_gets_pinned_output_so_a_test_run_sends_nothing():
    plan = release_check().model_dump()
    plan["blocks"].append(
        block(
            "Post in Slack",
            "n8n-nodes-base.slack",
            2.7,
            select="channel",
            channelId={"__rl": True, "value": "C0123", "mode": "id"},
            text="A new release is out.",
            otherOptions={},
        )
    )
    plan["wires"].append(wire("Read new releases", "Post in Slack"))

    document = laid(WorkflowPlan.model_validate(plan))

    assert list(document["pinData"]) == ["Post in Slack"]
    assert "retryOnFail" not in nodes(document)["Post in Slack"]


def test_record_the_run_comes_between_each_trigger_and_n8n_s_own_first_block():
    document = checked(hacker_news())
    flow = read_flow(document)

    assert [e.target for e in flow.after("Every Monday")] == [RECORD]
    assert [e.target for e in flow.after(START)] == [RECORD]
    assert [e.target for e in flow.after(RECORD)] == ["Top stories"]
    assert nodes(document)[RECORD]["type"] == TYPE_OF["record"]
    assert {k: nodes(document)[RECORD][k] for k in RETRY} == RETRY
    assert grade(document, ERROR_WORKFLOW, ZONE, KNOWN).findings == ()


def test_record_the_run_comes_after_a_trigger_a_link_leads_into():
    """The Fable review of DG10, B1: n8n starts runs at a Webhook wherever it sits."""
    plan = hacker_news().model_dump()
    plan["blocks"] += [
        block("Hook", "n8n-nodes-base.webhook", 2, path="in"),
        block("Top again", "n8n-nodes-base.hackerNews", 1, resource="all", operation="getAll"),
    ]
    plan["wires"] += [wire("Tell the team", "Hook"), wire("Hook", "Top again")]

    document = checked(WorkflowPlan.model_validate(plan))

    [after_hook] = [nodes(document)[e.target] for e in read_flow(document).after("Hook")]
    assert after_hook["type"] == TYPE_OF["record"]
    graded = grade(document, ERROR_WORKFLOW, ZONE, KNOWN)
    assert "runs_before_ours" not in {f.rule for f in graded.findings}


def test_record_the_run_is_added_once_and_never_after_one_of_ours_that_records_the_run():
    document = laid(hacker_news())

    assert record_runs(document, "uc_01JDRAFTED") is document
    assert [n["type"] for n in document["nodes"]].count(TYPE_OF["record"]) == 1
    assert RECORD not in nodes(laid(release_check()))


def test_a_trigger_that_leads_to_one_of_ours_turned_off_gets_record_the_run():
    document = laid(release_check())
    nodes(document)["Read new releases"]["disabled"] = True

    again = record_runs(document, "uc_01JDRAFTED")

    assert [e.target for e in read_flow(again).after("Every Monday")] == [RECORD]


def test_record_the_run_is_placed_clear_of_every_block_and_its_label():
    """Walk 9, m9: it sat over the manual trigger's label in the sandbox copy."""
    manual = "n8n-nodes-base.manualTrigger"

    def node(name: str, type_: str, x: int, y: int) -> dict[str, Any]:
        return {"name": name, "type": type_, "typeVersion": 1, "position": [x, y], "parameters": {}}

    trigger_name = "When clicking ‘Execute workflow’"
    edit = "n8n-nodes-base.set"
    document: dict[str, Any] = {
        "nodes": [
            node(trigger_name, manual, 0, 0),
            node(START, TYPE_OF["start"], 0, 200),
            node("Edit Fields", edit, 220, 0),
        ],
        "connections": {START: {"main": [[{"node": "Edit Fields", "type": "main", "index": 0}]]}},
    }

    result = record_runs(document, "uc_01JDRAFTED")

    placed = {str(n["name"]): n for n in result["nodes"]}
    assert RECORD in placed
    mine = footprint(placed[RECORD])
    for name, other in placed.items():
        if name != RECORD:
            assert not overlaps(mine, footprint(other)), name


def by_hand() -> WorkflowPlan:
    """Walk 10, major 2: the drafter's plan for a task a person only runs by hand has no trigger.
    This is the stored draft dw_01M91DB45WVQ2FZQY8G4JDS9W6."""
    return WorkflowPlan.model_validate(
        {
            "name": "Summarise Latest LangGraph Release",
            "blocks": [
                block(
                    "Read latest releases",
                    "CUSTOM.wabRead",
                    1,
                    source="github_releases",
                    place="<<repository>>",
                ),
                block(
                    "Summarise newest release",
                    "@n8n/n8n-nodes-langchain.openAi",
                    2.3,
                    modelId={"mode": "id", "value": "gpt-4o-mini"},
                    options={"maxTokens": 600},
                    resource="text",
                    operation="response",
                    responses={"values": [{"role": "user", "type": "text", "content": "Sum up."}]},
                ),
            ],
            "wires": [wire("Read latest releases", "Summarise newest release")],
            "settings": [
                setting(
                    "repository",
                    "repository",
                    "langchain-ai/langgraph",
                    "Read latest releases",
                    "place",
                )
            ],
        }
    )


def by_hand_from_n8n(*reads: str) -> WorkflowPlan:
    """A plan with no trigger whose first blocks are n8n's own reads, joined by a Merge when there
    is more than one."""
    stories = [
        block(name, "n8n-nodes-base.hackerNews", 1, resource="all", operation="getAll")
        for name in reads
    ]
    tell = block("Tell the team", "CUSTOM.wabTell", 1, where="channel", what="result")
    if len(reads) == 1:
        blocks, wires = [*stories, tell], [wire(reads[0], "Tell the team")]
    else:
        merge = block("Merge", "n8n-nodes-base.merge", 3.2)
        blocks = [*stories, merge, tell]
        wires = [
            *({**wire(name, "Merge"), "input_index": at} for at, name in enumerate(reads)),
            wire("Merge", "Tell the team"),
        ]
    return WorkflowPlan.model_validate(
        {"name": "Stories by hand", "blocks": blocks, "wires": wires, "settings": []}
    )


NEVER_RUNS = {"block_not_connected", "nothing_starts", "runs_before_ours"}


def test_a_plan_with_no_trigger_runs_from_start_from_the_portal_into_its_first_block():
    """Walk 10, major 2: Start from the Portal was wired to nothing, and Record the run stood
    between Read and Summarise, so the draft could never run. Read is one of ours that links the
    run, as in the scheduled release check, so it needs no Record the run before it."""
    document = checked(by_hand())
    flow = read_flow(document)

    assert [e.target for e in flow.after(START)] == ["Read latest releases"]
    assert [e.target for e in flow.after("Read latest releases")] == ["Summarise newest release"]
    assert RECORD not in nodes(document)
    rules = {f.rule for f in grade(document, ERROR_WORKFLOW, ZONE, KNOWN).findings}
    assert not rules & NEVER_RUNS


def test_a_plan_with_no_trigger_records_the_run_right_after_start_from_the_portal():
    document = checked(by_hand_from_n8n("Top stories"))
    flow = read_flow(document)

    assert [e.target for e in flow.after(START)] == [RECORD]
    assert [e.target for e in flow.after(RECORD)] == ["Top stories"]
    assert [e.target for e in flow.after("Top stories")] == ["Tell the team"]
    assert grade(document, ERROR_WORKFLOW, ZONE, KNOWN).findings == ()


def test_a_plan_with_no_trigger_and_two_first_blocks_runs_both_after_record_the_run():
    document = checked(by_hand_from_n8n("Top stories", "More stories"))
    flow = read_flow(document)

    assert [e.target for e in flow.after(START)] == [RECORD]
    assert sorted(e.target for e in flow.after(RECORD)) == ["More stories", "Top stories"]
    [[into_merge]] = document["connections"]["More stories"]["main"]
    assert (into_merge["node"], into_merge["index"]) == ("Merge", 1)
    rules = {f.rule for f in grade(document, ERROR_WORKFLOW, ZONE, KNOWN).findings}
    assert not rules & NEVER_RUNS


def test_a_plan_with_no_trigger_stands_start_before_its_first_block_and_records_clear_of_all():
    assert {n["name"]: n["position"] for n in laid(by_hand())["nodes"]} == {
        ABOUT: [0, -400],
        "Read latest releases": [220, 0],
        "Summarise newest release": [440, 0],
        START: [0, 0],
    }
    by_name = nodes(laid(by_hand_from_n8n("Top stories", "More stories")))
    mine = footprint(by_name[RECORD])
    for name, other in by_name.items():
        if name != RECORD:
            assert not overlaps(mine, footprint(other)), name


def test_a_plan_with_a_schedule_lays_out_as_before():
    """The layout of a scheduled plan as it stood before walk 10's fix, so the fix for a plan
    with no trigger changes none of it."""
    document = laid(release_check())

    assert {n["name"]: n["position"] for n in document["nodes"]} == {
        ABOUT: [0, -400],
        "Every Monday": [0, 0],
        "Read new releases": [220, 0],
        "Propose a ticket": [440, 0],
        "Ask for a yes": [660, 0],
        "Make the ticket": [880, 0],
        START: [0, 200],
    }
    assert {
        source: [[(t["node"], t["index"]) for t in out] for out in links["main"]]
        for source, links in document["connections"].items()
    } == {
        "Every Monday": [[("Read new releases", 0)]],
        "Read new releases": [[("Propose a ticket", 0)]],
        "Propose a ticket": [[("Ask for a yes", 0)]],
        "Ask for a yes": [[], [("Make the ticket", 0)]],
        START: [[("Read new releases", 0)]],
    }


def test_the_portal_says_who_built_it_in_the_words_of_its_note():
    """Walk 10, minor 5: the note and the Portal say who made a workflow from one source."""
    drafted = DraftedLayout(
        "uc_01JDRAFTED", "https://portal.example/w", hacker_news(), ERROR_WORKFLOW, ZONE, "person"
    )
    note = nodes(lay_out_drafted(drafted, {}))[ABOUT]["parameters"]["content"]

    assert made_words(BUILT_IN_SANDBOX) == note.split("\n")[1]
    assert made_words("Tell me when LangGraph has a new release.") is None
