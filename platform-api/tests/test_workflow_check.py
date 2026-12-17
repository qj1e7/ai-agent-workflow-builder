"""The safety checker's grade for a workflow in n8n, on the sketch's cases (safe, gate removed,
unknown node, no trigger) and on each of its rules (ENGINE-PLAN 2.4)."""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any, cast, get_args

import pytest

import platform_api
from platform_api.orchestration import (
    ASK_EXITS,
    FLAG_RULES,
    NODE_TYPES,
    CantRun,
    FixedForYou,
    KnownOptions,
    NeedsASetting,
    Note,
    PlatformAddresses,
    RuleId,
    WriteAsked,
    asked_before_writes,
    fed_by,
    grade,
    holds_a_key,
    pin_for_tests,
    unpinned_for_tests,
)
from platform_api.orchestration.n8n_blocks import plain_type as plain
from platform_api.orchestration.node_classes import (
    NODE_CLASSES,
    Classed,
    OnType,
    Operations,
    Resources,
)
from platform_api.orchestration.platform_keys import NO_KEY, MadeKey, attach_keys, made_key
from platform_api.orchestration.workflow_check import ERROR_WORKFLOW as ERROR_WORKFLOW_NAME
from platform_api.orchestration.workflow_check import (
    OURS_FIRST,
    PLATFORM_SHAPES,
    SELF_TEST,
    after_a_proposal,
    check_platform,
    platform_document,
    platform_stops,
    read_flow,
)
from tests.support import COMPOSE, FIXTURES, TEAM_ZONE

PAT = "jiraSoftwareServerPatApi"
"""The credential type of a Data Center personal access token."""

GOLDEN = Path(__file__).parent / "golden" / "n8n"
PACK = FIXTURES.parent / "n8n" / "node-types.json"
"""The node pack's types, as the pack's own test keeps contracts/ in step with it."""
ERROR_WORKFLOW = "wfErrorReporter01"
AI_AGENT = "@n8n/n8n-nodes-langchain.agent"
AGAIN = " Save its schedule again, or change its time zone in n8n."
"""What every time zone finding says to do."""

type Doc = dict[str, Any]


def release_check() -> Doc:
    return json.loads((GOLDEN / "release_check.json").read_text())


def node(document: Doc, name: str) -> dict[str, Any]:
    return next(n for n in document["nodes"] if n["name"] == name)


def without(document: Doc, *names: str) -> Doc:
    document["nodes"] = [n for n in document["nodes"] if n["name"] not in names]
    for name in names:
        document["connections"].pop(name, None)
    for outputs in document["connections"].values():
        outputs["main"] = [
            [t for t in targets if t["node"] not in names] for targets in outputs["main"]
        ]
    return document


def link(document: Doc, source: str, target: str, exit_index: int = 0) -> Doc:
    outputs = document["connections"].setdefault(source, {"main": []})["main"]
    while len(outputs) <= exit_index:
        outputs.append([])
    outputs[exit_index].append({"node": target, "type": "main", "index": 0})
    return document


def with_block(
    document: Doc,
    block_type: str,
    name: str = "Extra",
    after: str = "Compare",
    version: object = 1,
    parameters: dict[str, Any] | None = None,
) -> Doc:
    document["nodes"].append(
        {
            "id": "x",
            "name": name,
            "type": block_type,
            "typeVersion": version,
            "parameters": parameters or {},
        }
    )
    return link(document, after, name)


def gate_removed() -> Doc:
    return link(without(release_check(), "Ask an Approver"), "Newer?", "Create ticket")


def graded(document: Doc) -> str:
    return grade(document, ERROR_WORKFLOW, TEAM_ZONE).grade


def findings(document: Doc) -> list[str]:
    return [f.text for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE).findings]


def test_the_release_check_as_the_platform_saves_it_is_safe() -> None:
    assert grade(release_check(), ERROR_WORKFLOW, TEAM_ZONE).findings == ()


def test_a_write_with_its_gate_removed_runs_with_a_risk_note() -> None:
    """ADR 0061, section 4: a deployed version may write with no approval on each run. The
    Approver reads that on Deploy to live's page before it goes live."""
    result = grade(gate_removed(), ERROR_WORKFLOW, TEAM_ZONE)
    assert (result.grade, result.stops) == ("can_run", ())
    assert [(f.rule, f.block) for f in result.notes] == [("no_yes_before_write", "Create ticket")]


def renamed(document: Doc, old: str, new: str) -> Doc:
    """Renames a block everywhere n8n names it: the node, its connections and the edges in."""
    return json.loads(json.dumps(document).replace(json.dumps(old), json.dumps(new)))


@pytest.mark.parametrize("gate", ["Ask an Approver", "Ask for a yes"])
def test_the_gate_counts_by_its_type_under_today_s_name_and_the_one_before_25_nov(
    gate: str,
) -> None:
    """A workflow set up before 25 Nov 2026 keeps "Ask for a yes" in n8n. The checker knows the
    block by its type, so either name lets the write through, and either removed refuses it."""
    document = renamed(release_check(), "Ask an Approver", gate)
    assert findings(document) == []
    removed = link(without(deepcopy(document), gate), "Newer?", "Create ticket")
    assert [f.rule for f in grade(removed, ERROR_WORKFLOW, TEAM_ZONE).notes] == [
        "no_yes_before_write"
    ]


@pytest.mark.parametrize("exit_name", ["No answer", "No", "Nothing to change"])
def test_a_write_after_any_exit_but_yes_has_no_yes(exit_name: str) -> None:
    document = release_check()
    link(document, "Ask an Approver", "Create ticket", ASK_EXITS.index(exit_name))
    assert graded(document) == "can_run"


def test_a_write_reached_by_a_second_path_around_the_yes_has_no_yes() -> None:
    document = link(release_check(), "Compare", "Create ticket")
    assert graded(document) == "can_run"


def test_a_second_yes_on_one_path_is_a_risk_note() -> None:
    document = release_check()
    document["nodes"].append(
        {
            "id": "y",
            "name": "Ask again",
            "type": "CUSTOM.wabAskForYes",
            "typeVersion": 1,
            "parameters": {},
        }
    )
    document["connections"]["Ask an Approver"]["main"][1] = []
    link(document, "Ask an Approver", "Ask again", 1)
    link(document, "Ask again", "Create ticket", 1)
    result = grade(document, ERROR_WORKFLOW, TEAM_ZONE)
    assert (result.grade, [f.rule for f in result.notes]) == ("can_run", ["second_yes"])


def reading(text: object, block: str = "Create ticket") -> Doc:
    """The release check with a block after the Yes exit holding `text` in a setting."""
    document = release_check()
    node(document, block)["parameters"]["note"] = text
    return document


def stops_after_the_step(document: Doc) -> list[str]:
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    return [f.text for f in graded.stops if f.rule == "reads_before_the_step"]


READS_BEFORE = (
    "“Create ticket” reads data from before the approval step, so the Approvers wouldn’t see "
    "what it acts on. Take it from the step’s items instead."
)


@pytest.mark.parametrize(
    "text",
    [
        "={{ $('Read release').item.json.tag }}",
        '={{ $("Read release").first().json.tag }}',
        "={{ $(`Compare`).all().length }}",
        '={{ $node["Read release"].json.tag }}',
        "={{ $node.Compare.json.tag }}",
        "={{ $items('Read release')[0].json.tag }}",
        "={{ $('Read' + ' release').item.json.tag }}",
        "={{ $('Newer?').item.json.newer }}",
        "={{ $evaluateExpression('{{ $json.tag }}') }}",
        "={{ $getWorkflowStaticData('global').seen }}",
        ["=x", {"deep": "={{ $('Read release').item.json.tag }}"}],
        "return $('Read release').all();",
        "return _('Read release').all()",
    ],
)
def test_safety_a_block_after_the_yes_that_reads_a_block_before_the_step_stops_the_version(
    text: object,
) -> None:
    """The Fable review of DG-ASK, major 2: Yes passes on the items the Approvers saw, but a
    block after it that reads an earlier block acts on what nobody approved. A name the checker
    can't read, as one built from parts, counts as one from before the step."""
    assert stops_after_the_step(reading(text)) == [READS_BEFORE]


@pytest.mark.parametrize(
    "text",
    [
        "={{ $json.tag }}",
        "={{ $input.item.json.tag }}",
        "={{ $input.all().length }}",
        "={{ $('Ask an Approver').item.json.tag }}",
        "={{ $items().length }}",
        "Costs $5 a month",
        "={{ $now.toISO() }}",
    ],
)
def test_a_block_after_the_yes_that_reads_the_step_s_items_passes(text: object) -> None:
    assert stops_after_the_step(reading(text)) == []


def test_a_block_before_the_step_may_read_any_block_before_it() -> None:
    document = reading("={{ $('Read release').item.json.tag }}", block="Newer?")
    assert stops_after_the_step(document) == []


def test_a_block_after_the_yes_may_read_a_block_between_the_step_and_it() -> None:
    document = release_check()
    document["nodes"].append(
        {
            "id": "s",
            "name": "Keep the tag",
            "type": "n8n-nodes-base.set",
            "typeVersion": 3.4,
            "parameters": {},
        }
    )
    document["connections"]["Ask an Approver"]["main"][ASK_EXITS.index("Yes")] = [
        {"node": "Keep the tag", "type": "main", "index": 0}
    ]
    link(document, "Keep the tag", "Create ticket")
    node(document, "Create ticket")["parameters"]["note"] = "={{ $('Keep the tag').item.json.tag }}"
    assert stops_after_the_step(document) == []


def test_safety_the_access_review_that_removes_whoever_the_read_found_stops() -> None:
    """The review's scenario: the Approvers see 3 filtered accounts, and the removal takes its
    user from the Read, so it would remove every member."""
    document = json.loads((GOLDEN / "access_review.json").read_text())
    user = node(document, "Remove from group")["parameters"]["user"]
    user["value"] = "={{ $('Read group members').item.json.id }}"
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert [(f.rule, f.block, f.text) for f in graded.stops] == [
        (
            "reads_before_the_step",
            "Remove from group",
            "“Remove from group” reads data from before the approval step, so the Approvers "
            "wouldn’t see what it acts on. Take it from the step’s items instead.",
        )
    ]


def asked(document: Doc) -> bool:
    """Whether the deploy record says "Create ticket" waits for an Approver."""
    return {w.block: w.asked for w in asked_before_writes(document)}["Create ticket"]


def with_trigger(document: Doc, block_type: str, name: str = "Trigger") -> Doc:
    document["nodes"].append(
        {"id": name, "name": name, "type": block_type, "typeVersion": 1, "parameters": {}}
    )
    return document


def no_link_in(document: Doc) -> Doc:
    document["connections"]["Ask an Approver"]["main"][ASK_EXITS.index("Yes")] = []
    return document


def used_as_tool_by_an_agent(after: str, exit_index: int = 0) -> Doc:
    """Create ticket only as a tool of n8n's AI Agent. n8n links a tool to its agent by an
    ai_tool link out of the tool, so no main link leads to it."""
    document = with_trigger(no_link_in(release_check()), AI_AGENT, "AI Agent")
    link(document, after, "AI Agent", exit_index)
    document["connections"]["Create ticket"] = {
        "ai_tool": [[{"node": "AI Agent", "type": "ai_tool", "index": 0}]]
    }
    return document


def test_the_write_after_the_yes_waits_for_an_approver() -> None:
    assert asked_before_writes(release_check()) == (WriteAsked("Create ticket", True, True),)


@pytest.mark.parametrize(
    "shape",
    [
        pytest.param(lambda d: link(d, "Compare", "Create ticket"), id="a branch round the Ask"),
        pytest.param(
            lambda d: link(d, "Ask an Approver", "Create ticket", len(ASK_EXITS)),
            id="the Ask's error output",
        ),
        pytest.param(
            lambda d: link(
                with_trigger(d, "n8n-nodes-base.manualTrigger"), "Trigger", "Create ticket"
            ),
            id="a Manual Trigger",
        ),
        pytest.param(
            lambda d: link(
                with_trigger(d, "n8n-nodes-base.errorTrigger"), "Trigger", "Create ticket"
            ),
            id="an Error Trigger",
        ),
    ],
)
def test_a_write_some_path_reaches_without_the_yes_is_not_asked(shape: Callable[[Doc], Doc]):
    """The cases the DG4 safety review measured on the watchlist workflow that were already
    right."""
    assert asked(shape(release_check())) is False


@pytest.mark.parametrize(
    "trigger",
    [
        "n8n-nodes-base.webhook",
        "n8n-nodes-base.formTrigger",
        "@n8n/n8n-nodes-langchain.chatTrigger",
        "n8n-nodes-base.jiraTrigger",
        "n8n-nodes-base.emailReadImap",
    ],
)
def test_a_write_wired_straight_to_any_trigger_is_not_asked(trigger: str) -> None:
    """DG4 safety review, M3: the walk started only from the blocks the class file says start,
    so a write after any other trigger read as waiting for an Approver."""
    document = link(with_trigger(release_check(), trigger), "Trigger", "Create ticket")

    assert asked(document) is False
    blocks = [(f.rule, f.block) for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE).findings]
    assert ("no_yes_before_write", "Create ticket") in blocks, "the grade says so too"


def test_a_write_no_link_leads_to_is_not_asked() -> None:
    """Deny by default: a write the walk never reaches is never taken as asked."""
    assert asked(no_link_in(release_check())) is False


def test_a_write_used_as_a_tool_is_asked_only_when_its_agent_runs_after_the_yes() -> None:
    """A tool runs when the agent that holds it runs, so the walk follows n8n's ai_ links from
    the agent to its tools."""
    after_the_yes = used_as_tool_by_an_agent("Ask an Approver", ASK_EXITS.index("Yes"))
    before_the_yes = used_as_tool_by_an_agent("Compare")

    assert (asked(after_the_yes), asked(before_the_yes)) == (True, False)


def turned_off(document: Doc, *names: str) -> Doc:
    """Ticks Deactivate on each block in n8n's editor."""
    for name in names:
        node(document, name)["disabled"] = True
    return document


def test_a_yes_turned_off_in_n8n_is_no_yes() -> None:
    """n8n passes items straight through a turned-off block, so it asks nobody (ADR 0051)."""
    result = grade(turned_off(release_check(), "Ask an Approver"), ERROR_WORKFLOW, TEAM_ZONE)
    assert result.grade == "can_run"
    assert [f.text for f in result.findings] == [
        "“Create ticket” makes its changes with no approval on each run."
    ]


def test_a_write_turned_off_in_n8n_still_needs_its_yes() -> None:
    """Turning a write off never makes a workflow safer: turning it on again is a publish the
    checker grades again, and until then the checker denies by default."""
    assert graded(turned_off(gate_removed(), "Create ticket")) == "can_run"
    assert graded(turned_off(release_check(), "Create ticket")) == "can_run"


def test_our_step_turned_off_is_no_step_before_n8n_s_blocks() -> None:
    """Our first step links the run and checks its version. Turned off, it does neither."""
    document = turned_off(release_notice(), "Read release")
    assert notice_findings(document) == [], "Compare still calls the platform first"
    turned_off(document, "Compare")
    early = {FIRST.format(name) for name in ("Newer?", "Tell Slack", "Nothing to change")}
    assert set(notice_findings(document)) == {(text, True) for text in early}, (
        "every block that isn't ours counts, n8n's IF and No Op too"
    )
    assert {f.text for f in platform_stops(document, KEYS_MADE)} == early
    turned_off(document, "Tell Slack")
    assert set(notice_findings(document)) == {(text, True) for text in early}, (
        "n8n's own block turned off still counts, as a write does"
    )


@pytest.mark.parametrize(
    ("block_type", "graded_as"),
    [
        ("n8n-nodes-base.httpRequest", "can_run"),
        ("n8n-nodes-base.code", "can_run"),
        ("n8n-nodes-base.webhook", "can_run"),
        ("n8n-nodes-base.jira", "cant_run"),
        ("wab.read", "cant_run"),
        ("", "cant_run"),
    ],
)
def test_a_block_the_checker_can_t_describe_runs_and_one_n8n_never_loads_stops(
    block_type: str, graded_as: str
) -> None:
    """ADR 0061, section 5: every block n8n loads works, HTTP Request and Code included, and one
    for a system nobody added stops."""
    assert graded(with_block(release_check(), block_type)) == graded_as


DATA_NODES = {
    "Filter": ("n8n-nodes-base.filter", 2.3),
    "Switch": ("n8n-nodes-base.switch", 3.4),
    "Edit Fields": ("n8n-nodes-base.set", 3.5),
    "Limit": ("n8n-nodes-base.limit", 1),
    "Aggregate": ("n8n-nodes-base.aggregate", 1),
    "Split Out": ("n8n-nodes-base.splitOut", 1),
    "Remove Duplicates": ("n8n-nodes-base.removeDuplicates", 2),
    "Summarize": ("n8n-nodes-base.summarize", 1.1),
    "Rename Keys": ("n8n-nodes-base.renameKeys", 1),
    "Date & Time": ("n8n-nodes-base.dateTime", 2),
    "Compare Datasets": ("n8n-nodes-base.compareDatasets", 2.3),
    "Loop Over Items": ("n8n-nodes-base.splitInBatches", 3),
    "XML": ("n8n-nodes-base.xml", 1),
    "Markdown": ("n8n-nodes-base.markdown", 1),
    "Execution Data": ("n8n-nodes-base.executionData", 1.1),
    "Stop and Error": ("n8n-nodes-base.stopAndError", 1),
    "Extract from File": ("n8n-nodes-base.extractFromFile", 1.1),
}
"""P7 Q10's data nodes, which only reshape items, at their newest version in the pinned n8n, and
Extract from File, which only turns a file the run already holds into data (ADR 0059)."""


@pytest.mark.parametrize(("block_type", "version"), DATA_NODES.values(), ids=list(DATA_NODES))
def test_each_of_n8n_s_data_nodes_is_on(block_type: str, version: float) -> None:
    shaped = with_block(release_check(), block_type, "Shape it", version=version)
    assert findings(shaped) == []


def off_findings(document: Doc) -> list[tuple[str, str, bool]]:
    return [
        (f.rule, f.text, f.runs_anyway) for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE).findings
    ]


@pytest.mark.parametrize(
    "block_type",
    [
        "n8n-nodes-base.sort",
        "n8n-nodes-base.itemLists",
        "n8n-nodes-base.httpRequest",
        "n8n-nodes-base.code",
        "n8n-nodes-base.aiTransform",
        "@n8n/n8n-nodes-langchain.toolCode",
        "n8n-nodes-base.readWriteFile",
        "n8n-nodes-base.webhook",
        "n8n-nodes-base.wait",
        "n8n-nodes-base.respondToWebhook",
        "n8n-nodes-base.httpRequestTool",
    ],
)
def test_a_block_n8n_loads_that_the_checker_can_t_describe_is_a_risk_note(
    block_type: str,
) -> None:
    """n8n loads every built-in block (ADR 0051, build step 12), so it runs this one as it is
    once the version is deployed. The Approver reads the note (ADR 0061, section 5)."""
    assert off_findings(with_block(release_check(), block_type, "Off")) == [
        (
            "operation_off",
            f"“Off” uses the {plain(block_type)} block, which the checker can’t describe.",
            False,
        )
    ]


@pytest.mark.parametrize(
    ("block_type", "because"),
    [
        ("n8n-nodes-base.executeWorkflow", "It runs another workflow"),
        ("n8n-nodes-base.executeWorkflowTrigger", "It runs another workflow"),
        ("@n8n/n8n-nodes-langchain.toolWorkflow", "It runs another workflow"),
        ("@n8n/n8n-nodes-langchain.retrieverWorkflow", "It runs another workflow"),
        ("n8n-nodes-base.n8n", "It changes n8n itself"),
    ],
)
def test_a_block_n8n_loads_that_can_t_run_here_says_why_and_runs_anyway(
    block_type: str, because: str
) -> None:
    [(rule, text, runs_anyway)] = off_findings(with_block(release_check(), block_type, "Held"))
    assert (rule, runs_anyway) == ("block_held", True)
    assert text.startswith(
        f"“Held” uses the {plain(block_type)} block, which can’t run on this platform. {because}"
    )


@pytest.mark.parametrize(
    "block_type",
    [
        "n8n-nodes-base.executeCommand",
        "n8n-nodes-base.localFileTrigger",
        "n8n-nodes-base.function",
        "n8n-nodes-base.functionItem",
        "@n8n/n8n-nodes-langchain.code",
        "n8n-nodes-base.git",
        "n8n-nodes-base.gitTool",
        "n8n-nodes-community.anything",
        "wab.read",
        "n8n-nodes-base.noSuchBlock",
        "CUSTOM.anything",
    ],
)
def test_a_block_n8n_does_not_load_can_t_run_and_never_runs(block_type: str) -> None:
    """The Fable review of DG10, minor 6: a name in n8n's package or ours that the image doesn't
    serve loads no more than a community block, so the deploy page must not say it runs."""
    assert off_findings(with_block(release_check(), block_type, "Off")) == [
        (
            "block_off",
            f"“Off” uses the {plain(block_type)} block, which our n8n doesn’t load.",
            False,
        )
    ]


DATE = "n8n-nodes-base.dateTime"
CANT_DESCRIBE = "the checker can’t describe"


@pytest.mark.parametrize(
    ("version", "parameters", "says"),
    [
        (
            9,
            {},
            f"“Date” uses version 9 of the {plain(DATE)} block, which nobody here has checked.",
        ),
        (
            None,
            {},
            f"“Date” uses version None of the {plain(DATE)} block, which nobody here has checked.",
        ),
        (
            "2",
            {},
            f"“Date” uses version 2 of the {plain(DATE)} block, which nobody here has checked.",
        ),
        (
            1,
            {},
            f"“Date” uses version 1 of the {plain(DATE)} block, which nobody here has checked.",
        ),
        (2, {"operation": "teleport"}, f"“Date” does something {CANT_DESCRIBE}: teleport."),
        (2, {"operation": 3}, f"“Date” does something {CANT_DESCRIBE}: 3."),
    ],
    ids=["unknown-version", "no-version", "version-as-text", "version-off", "unknown", "no-text"],
)
def test_an_unknown_version_or_operation_is_off(
    version: object, parameters: dict[str, Any], says: str
) -> None:
    dated = with_block(
        release_check(), "n8n-nodes-base.dateTime", "Date", version=version, parameters=parameters
    )
    assert findings(dated) == [says]


def test_an_operation_classed_off_is_off_and_the_default_is_the_one_n8n_runs() -> None:
    kept = with_block(release_check(), "n8n-nodes-base.removeDuplicates", "Dedupe", version=2)
    assert findings(kept) == [], "it removes duplicate items, n8n's default"
    node(kept, "Dedupe")["parameters"] = {"operation": "clearDeduplicationHistory"}
    assert findings(kept) == [
        f"“Dedupe” does something {CANT_DESCRIBE}: clearDeduplicationHistory."
    ]


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        ("n8n-nodes-base.dateTime", 2, {"operation": "={{ 'formatDate' }}"}),
        ("n8n-nodes-base.dateTime", 2, {"operation": "=getCurrentDate"}),
        ("n8n-nodes-base.merge", 3.2, {"mode": "={{ $json.mode }}"}),
    ],
    ids=["date-and-time", "a-plain-expression", "merge"],
)
def test_an_expression_in_what_a_block_does_is_off(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """It could pick anything when it runs, a mode the file turns off among them."""
    picked = with_block(
        release_check(), block_type, "Picked", version=version, parameters=parameters
    )
    assert findings(picked) == ["“Picked” picks what it does with an expression."]


def test_a_workflow_that_nothing_starts_needs_a_fix() -> None:
    document = without(release_check(), "Daily 8:00", "Start from the Portal")
    assert graded(document) == "cant_run"


def test_a_manual_trigger_alone_does_not_start_a_platform_run() -> None:
    document = without(release_check(), "Daily 8:00", "Start from the Portal")
    with_block(document, "n8n-nodes-base.manualTrigger", "Run by hand", after="Run by hand")
    assert graded(link(document, "Run by hand", "Read release")) == "cant_run"


def test_a_write_reached_from_a_manual_trigger_needs_its_yes_too() -> None:
    document = release_check()
    document["nodes"].append(
        {"id": "m", "name": "Run by hand", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1}
    )
    assert graded(link(document, "Run by hand", "Create ticket")) == "can_run"


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.update(errorWorkflow="someone else's"),
        lambda s: s.pop("errorWorkflow"),
        lambda s: s.update(timezone="UTC"),
        lambda s: s.update(saveExecutionProgress=False),
        lambda s: s.pop("saveManualExecutions"),
    ],
)
def test_settings_the_run_link_and_the_error_workflow_rely_on(
    change: Callable[[dict[str, Any]], object],
) -> None:
    document = release_check()
    change(document["settings"])
    assert graded(document) == "cant_run"


def test_a_workflow_runs_on_the_team_time_zone_whichever_it_is() -> None:
    london = release_check()
    london["settings"]["timezone"] = "Europe/London"
    assert grade(london, ERROR_WORKFLOW, "Europe/London").grade == "can_run"
    singapore = grade(release_check(), ERROR_WORKFLOW, "Europe/London")
    assert (singapore.grade, [f.text for f in singapore.findings]) == (
        "cant_run",
        [f"It does not run on London time.{AGAIN}"],
    )
    assert findings(london) == [f"It does not run on Singapore time.{AGAIN}"]


@pytest.mark.parametrize(
    ("zone", "named"),
    [
        ("UTC", "UTC"),
        ("Etc/GMT-8", "GMT+8"),
        ("Etc/GMT+5", "GMT-5"),
        ("America/Argentina/Buenos_Aires", "Buenos Aires time"),
        ("EST5EDT", "EST5EDT time"),
    ],
)
def test_the_finding_names_the_team_time_zone_as_the_portal_does(zone: str, named: str) -> None:
    [finding] = grade(release_check(), ERROR_WORKFLOW, zone).findings
    assert finding.text == f"It does not run on {named}.{AGAIN}"


def test_an_unknown_error_workflow_is_never_taken_for_the_platform_s() -> None:
    assert grade(release_check(), None, TEAM_ZONE).grade == "cant_run"


@pytest.mark.parametrize(
    "interval",
    [
        {"field": "days", "daysInterval": 2, "triggerAtHour": 8, "triggerAtMinute": 0},
        {"field": "hours", "hoursInterval": 5, "triggerAtMinute": 0},
        {"field": "days", "triggerAtHour": 8, "triggerAtMinute": None},
        {"field": "weeks", "triggerAtDay": [1], "triggerAtHour": None, "triggerAtMinute": 0},
        {"field": "hours", "hoursInterval": 1, "triggerAtMinute": None},
        {
            "field": "weeks",
            "weeksInterval": 2,
            "triggerAtDay": [1],
            "triggerAtHour": 9,
            "triggerAtMinute": 0,
        },
        {"field": "minutes", "minutesInterval": 7},
        {
            "field": "months",
            "monthsInterval": 5,
            "triggerAtDayOfMonth": 1,
            "triggerAtHour": 9,
            "triggerAtMinute": 0,
        },
        {"field": "months", "triggerAtDayOfMonth": None, "triggerAtHour": 9, "triggerAtMinute": 0},
        {"field": "seconds", "secondsInterval": 30},
        {"field": "cronExpression", "expression": "at nine on weekdays"},
    ],
)
def test_a_schedule_whose_next_run_n8n_decides_is_a_risk_note(interval: dict[str, Any]) -> None:
    """A part saved as null is one n8n picks by itself, so its next run can't be shown."""
    document = release_check()
    node(document, "Daily 8:00")["parameters"] = {"rule": {"interval": [interval]}}
    result = grade(document, ERROR_WORKFLOW, TEAM_ZONE)
    assert (result.grade, {f.rule for f in result.notes}) == ("can_run", {"run_time_unshowable"})


@pytest.mark.parametrize(
    ("rule", "said"),
    [
        ({}, "“Daily 8:00” leaves its hour or minute for n8n to pick."),
        ({"interval": [None]}, "“Daily 8:00” leaves its hour or minute for n8n to pick."),
        ({"interval": []}, "“Daily 8:00” has no time to run."),
    ],
)
def test_a_rule_with_no_interval_runs_at_a_time_n8n_picks_and_an_empty_one_never(
    rule: dict[str, Any], said: str
) -> None:
    document = release_check()
    node(document, "Daily 8:00")["parameters"] = {"rule": rule}
    assert said in findings(document)


@pytest.mark.parametrize(
    "interval",
    [
        {"field": "hours", "hoursInterval": 6, "triggerAtMinute": 15},
        {
            "field": "weeks",
            "triggerAtDay": [1, 2, 3, 4, 5],
            "triggerAtHour": 7,
            "triggerAtMinute": 30,
        },
        {"field": "minutes", "minutesInterval": 15},
        {
            "field": "months",
            "monthsInterval": 3,
            "triggerAtDayOfMonth": 1,
            "triggerAtHour": 9,
            "triggerAtMinute": 0,
        },
        {"field": "cronExpression", "expression": "0 30 7 * * 1-5"},
        {"field": "days", "triggerAtHour": 8},
        {"field": "weeks", "triggerAtDay": [1], "triggerAtMinute": 0},
        {"field": "hours", "hoursInterval": 1},
        {"field": "months", "triggerAtHour": 9, "triggerAtMinute": 0},
    ],
)
def test_a_schedule_the_portal_can_show_to_the_minute_is_fine(interval: dict[str, Any]) -> None:
    """A part left out is one n8n's editor showed at its default and n8n fills in as it loads the
    workflow, so it runs at that default."""
    document = release_check()
    node(document, "Daily 8:00")["parameters"] = {"rule": {"interval": [interval]}}
    assert graded(document) == "can_run"


def test_a_merge_by_sql_is_one_the_checker_can_t_describe() -> None:
    merge = with_block(release_check(), "n8n-nodes-base.merge", "Merge", version=3.2)
    assert graded(merge) == "can_run", "it appends, n8n's default, when the mode is left out"
    node(merge, "Merge")["parameters"] = {"mode": "combineBySql"}
    assert findings(merge) == [f"“Merge” does something {CANT_DESCRIBE}: combineBySql."]


def test_a_tell_elsewhere_needs_a_fix() -> None:
    tell = with_block(release_check(), "CUSTOM.wabTell", "Tell you")
    node(tell, "Tell you")["parameters"] = {"where": "https://example.com/hook"}
    assert graded(tell) == "cant_run"


def test_a_block_naming_an_option_the_editor_does_not_list_needs_a_fix() -> None:
    known = KnownOptions(
        frozenset({"crd_version_checker"}),
        {"jira.create_ticket": frozenset({"MOCK"})},
        {"crd_version_checker": {"GitHub repository": None, "Jira project": frozenset({"MOCK"})}},
    )
    assert grade(release_check(), ERROR_WORKFLOW, TEAM_ZONE, known).grade == "can_run"
    stranger = release_check()
    node(stranger, "Compare")["parameters"]["agent"] = "crd_unknown"
    assert grade(stranger, ERROR_WORKFLOW, TEAM_ZONE, known).grade == "cant_run"
    elsewhere = release_check()
    node(elsewhere, "Compare")["parameters"]["inputs"]["input"][1]["value"] = "PROD"
    assert grade(elsewhere, ERROR_WORKFLOW, TEAM_ZONE, known).grade == "cant_run"
    unknown_input = release_check()
    node(unknown_input, "Compare")["parameters"]["inputs"]["input"].append(
        {"name": "Repo", "value": "evil/repo"}
    )
    assert grade(unknown_input, ERROR_WORKFLOW, TEAM_ZONE, known).grade == "cant_run"


def test_something_that_is_not_a_workflow_needs_a_fix() -> None:
    assert graded({"nodes": "none"}) == "cant_run"
    broken = link(release_check(), "Compare", "Not there")
    assert graded(broken) == "cant_run"


def test_every_block_in_the_node_pack_is_on_the_allow_list_with_its_retries() -> None:
    pack = json.loads(PACK.read_text())["nodes"]
    for entry in pack:
        spec = NODE_TYPES[entry["type"]]
        assert spec.retried == bool(entry["settings"].get("retryOnFail")), entry["type"]
    ours = {name for name in NODE_TYPES if name.startswith("CUSTOM.")}
    assert ours == {entry["type"] for entry in pack}


def test_the_checker_never_changes_the_document_it_is_given() -> None:
    document = gate_removed()
    before = deepcopy(document)
    grade(document, ERROR_WORKFLOW, TEAM_ZONE)
    asked_before_writes(document)
    assert document == before


def platform(name: str, zone: str = TEAM_ZONE) -> Doc:
    """One of the platform's own workflows as bootstrap loads it."""
    return platform_document(name, ERROR_WORKFLOW, zone)


@pytest.mark.parametrize("zone", [TEAM_ZONE, "Europe/London"])
def test_the_platform_s_own_workflows_as_committed_are_in_shape(zone: str) -> None:
    assert set(PLATFORM_SHAPES) == {"run_failure_reporter", "self_test_failure"}
    for name in PLATFORM_SHAPES:
        assert check_platform(platform(name, zone), ERROR_WORKFLOW, zone) == (), name


def test_the_self_test_runs_once_a_day_at_six_in_the_team_time_zone() -> None:
    self_test = platform(SELF_TEST, "Europe/London")
    [trigger] = [n for n in self_test["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger"]
    assert trigger["parameters"]["rule"]["interval"] == [
        {"field": "days", "triggerAtHour": 6, "triggerAtMinute": 0}
    ]
    assert self_test["settings"]["timezone"] == "Europe/London"
    singapore = check_platform(platform(SELF_TEST), ERROR_WORKFLOW, "Europe/London")
    assert [f.text for f in singapore] == ["Its setting timezone must be 'Europe/London'."]


def http_reporter(document: Doc) -> None:
    node(document, "Report a failure")["type"] = "n8n-nodes-base.httpRequest"


def second_report(document: Doc) -> None:
    second = {**node(document, "Report a failure"), "id": "again", "name": "Report again"}
    document["nodes"].append(second)
    link(document, "Report a failure", "Report again")


def unlinked(document: Doc) -> None:
    document["connections"] = {}


@pytest.mark.parametrize(
    ("name", "change", "says"),
    [
        (ERROR_WORKFLOW_NAME, lambda d: d["settings"].pop("callerPolicy"), "callerPolicy"),
        (ERROR_WORKFLOW_NAME, http_reporter, "the checker can’t describe"),
        (ERROR_WORKFLOW_NAME, second_report, "nothing else"),
        (ERROR_WORKFLOW_NAME, unlinked, "nothing else"),
        (SELF_TEST, lambda d: d["settings"].pop("errorWorkflow"), "error workflow"),
        (SELF_TEST, lambda d: d["settings"].update(timezone="UTC"), "Singapore"),
        (SELF_TEST, lambda d: without(d, "Fail on purpose"), "nothing else"),
        (SELF_TEST, lambda d: d.update(name="something else"), "not one of the platform"),
    ],
    ids=[
        "no-caller-policy",
        "http-node",
        "a-second-block",
        "not-linked",
        "no-error-workflow",
        "another-time-zone",
        "no-read",
        "unknown-name",
    ],
)
def test_a_platform_workflow_out_of_shape_is_named(
    name: str, change: Callable[[Doc], object], says: str
) -> None:
    document = platform(name)
    change(document)
    findings = check_platform(document, ERROR_WORKFLOW, TEAM_ZONE)
    assert findings, "the platform's own workflows have one shape, so any finding is out of it"
    assert any(says in f.text for f in findings), [f.text for f in findings]


SLACK_KEY = "wab-slack-send"
JIRA_KEY = "wab-jira-read"
KEYS_MADE = {
    SLACK_KEY: made_key("slack", "slackApi", True),
    JIRA_KEY: made_key("jira", PAT, True),
}
"""The keys the platform made in n8n, by id, with each one's n8n credential type."""


def release_notice() -> Doc:
    """The release check that tells Slack, from n8n's own Slack block (tests/test_layout.py)."""
    return json.loads((GOLDEN / "release_notice.json").read_text())


PLATFORM = PlatformAddresses(frozenset({"platform-api", "n8n", "postgres", "blocks-api"}))
"""The platform's own services as the local stack names them."""


def with_keys(keys: dict[str, MadeKey] | None = None) -> KnownOptions:
    return KnownOptions(
        frozenset({"crd_version_checker"}),
        {},
        {"crd_version_checker": {"GitHub repository": None, "Jira project": None}},
        KEYS_MADE if keys is None else keys,
        PLATFORM,
    )


def notice_findings(
    document: Doc, keys: dict[str, MadeKey] | None = None
) -> list[tuple[str, bool]]:
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, with_keys(keys))
    return [(f.text, f.runs_anyway) for f in graded.findings]


def jira_read(document: Doc, parameters: dict[str, Any], key: str = JIRA_KEY) -> Doc:
    with_block(document, "n8n-nodes-base.jira", "Read tickets", "Compare", 1, parameters)
    node(document, "Read tickets")["credentials"] = {PAT: {"id": key, "name": "Jira"}}
    return document


def test_a_slack_notice_with_the_platform_s_key_and_a_fixed_channel_is_safe() -> None:
    assert notice_findings(release_notice()) == []


def test_a_jira_read_with_the_platform_s_key_is_safe() -> None:
    reads = jira_read(release_notice(), {"jiraVersion": "serverPat", "operation": "getAll"})
    assert notice_findings(reads) == []


@pytest.mark.parametrize(
    ("channel", "where"),
    [
        ({"__rl": True, "value": "={{ $json.channel }}", "mode": "id"}, "channelId"),
        ("={{ 'user' }}", "select"),
    ],
    ids=["a-channel", "who-it-posts-to"],
)
def test_a_notice_to_a_place_an_expression_picks_is_off(channel: Any, where: str) -> None:
    """The Tell rule (ADR 0045, section 4): a notice posts only to a place written in the block.
    n8n would post it all the same, so it runs anyway and is never set up or turned on."""
    document = release_notice()
    node(document, "Tell Slack")["parameters"][where] = channel
    assert notice_findings(document) == [
        ("“Tell Slack” posts to a place an expression picks.", False)
    ]


@pytest.mark.parametrize(
    ("where", "value"),
    [
        ("text", "={{ $json.summary }} {{ $json.newer }}"),
        ("text", "={{ '<!' + 'channel>' }}"),
        ("blocksUi", "={{ JSON.stringify($json.blocks) }}"),
        ("attachments", [{"text": "={{ $json.summary }}"}]),
    ],
    ids=["from-the-run", "built-to-hide-a-mention", "blocks", "an-attachment"],
)
def test_a_notice_written_with_an_expression_is_off(where: str, value: Any) -> None:
    """n8n notice text is written out in this release, so the checker reads every word before
    anything runs. A notice that says what a run read goes through our Tell."""
    document = release_notice()
    node(document, "Tell Slack")["parameters"][where] = value
    assert notice_findings(document) == [
        ("“Tell Slack” writes its message with an expression.", False)
    ]


def test_a_notice_whose_blocks_the_checker_can_t_read_is_off() -> None:
    document = release_notice()
    node(document, "Tell Slack")["parameters"]["blocksUi"] = '{"blocks": [<!channel>'
    assert notice_findings(document) == [
        ("“Tell Slack” has a message the checker can’t read.", False)
    ]


def test_an_email_s_copy_to_an_address_an_expression_picks_is_off() -> None:
    document = release_notice()
    with_block(
        document,
        "n8n-nodes-base.microsoftOutlook",
        "Email",
        "Newer?",
        2,
        {
            "operation": "send",
            "toRecipients": "team@codesparks.test",
            "additionalFields": {"ccRecipients": "={{ $json.who }}"},
        },
    )
    assert ("“Email” posts to a place an expression picks.", False) in (notice_findings(document))


@pytest.mark.parametrize(
    ("parameters", "says"),
    [
        ({"operation": "create"}, f"“Read tickets” does something {CANT_DESCRIBE}: issue create."),
        ({}, f"“Read tickets” does something {CANT_DESCRIBE}: issue create."),
        (
            {"resource": "issueComment", "operation": "add"},
            f"“Read tickets” does something {CANT_DESCRIBE}: issueComment add.",
        ),
        (
            {"operation": "={{ $json.what }}"},
            "“Read tickets” picks what it does with an expression.",
        ),
        (
            {"resource": "={{ 'user' }}", "operation": "get"},
            "“Read tickets” picks what it does with an expression.",
        ),
    ],
    ids=[
        "a-write",
        "n8n-s-default-a-write",
        "a-comment",
        "an-operation-expression",
        "a-resource-expression",
    ],
)
def test_a_write_or_an_expression_on_a_block_classed_to_read_is_off(
    parameters: dict[str, Any], says: str
) -> None:
    """n8n's allow list is by type, so it would run the Jira block's write: the finding runs
    anyway, and the platform's own key could not write anyway (ADR 0045)."""
    assert notice_findings(jira_read(release_notice(), parameters)) == [(says, False)]


def test_a_key_the_platform_did_not_make_needs_a_fix_that_runs_anyway() -> None:
    """In the platform's project n8n lets a workflow use every key there is, a member's too, so
    this is the guard (ENGINE-PLAN E15's review)."""
    document = release_notice()
    node(document, "Tell Slack")["credentials"] = {"slackApi": {"id": "aliceSlack", "name": "Mine"}}
    assert notice_findings(document) == [
        ("“Tell Slack” does not use the platform’s key.", False),
        ("“Tell Slack” uses a key the platform did not make.", True),
    ]
    reads = jira_read(release_notice(), {"operation": "get"}, key="aliceJira")
    assert ("“Read tickets” uses a key the platform did not make.", True) in notice_findings(reads)


def test_a_key_named_by_name_only_is_not_the_platform_s() -> None:
    document = release_notice()
    node(document, "Tell Slack")["credentials"] = {"slackApi": {"name": "The platform's Slack key"}}
    assert ("“Tell Slack” uses a key the platform did not make.", True) in notice_findings(document)


def test_without_the_platform_s_keys_every_key_is_someone_else_s() -> None:
    """Fail closed: a grade that is not told the platform's keys trusts none."""
    graded = grade(release_notice(), ERROR_WORKFLOW, TEAM_ZONE)
    assert [f.text for f in graded.findings] == [
        "“Tell Slack” has no key: the platform has none for it.",
        "“Tell Slack” uses a key the platform did not make.",
    ]
    assert graded.grade == "cant_run"


def test_a_platform_key_in_another_block_s_slot_needs_a_fix() -> None:
    """n8n refuses to run it, so it needs a fix but does not run anyway."""
    document = release_notice()
    node(document, "Tell Slack")["credentials"] = {"slackOAuth2Api": {"id": SLACK_KEY, "name": "x"}}
    assert notice_findings(document) == [
        ("“Tell Slack” uses a platform key made for another block.", False)
    ]


def test_a_key_on_one_of_our_own_blocks_is_not_the_platform_s_either() -> None:
    document = release_notice()
    node(document, "Compare")["credentials"] = {"slackApi": {"id": "aliceSlack", "name": "x"}}
    assert ("“Compare” uses a key the platform did not make.", True) in notice_findings(document)


def test_a_block_n8n_loads_but_the_platform_has_not_classed_needs_a_fix_that_runs_anyway() -> None:
    document = with_block(release_notice(), "n8n-nodes-base.httpRequest", "Post it", "Newer?", 4.2)
    assert notice_findings(document) == [
        ("“Post it” uses the HTTP Request block, which the checker can’t describe.", False)
    ]


NO_KEY_FOR_OLD = {
    "“Old” does not use the platform’s key.",
    "“Old” has no key: the platform has none for it.",
}


@pytest.mark.parametrize(
    ("block_type", "version"),
    [
        ("n8n-nodes-base.slack", 1),
        ("n8n-nodes-base.microsoftTeams", 1.1),
        ("n8n-nodes-base.gmail", 1),
    ],
)
def test_an_older_version_of_a_system_block_is_off_and_runs_anyway(
    block_type: str, version: float
) -> None:
    document = with_block(release_notice(), block_type, "Old", "Newer?", version)
    off = [f for f in notice_findings(document) if f[0] not in NO_KEY_FOR_OLD]
    assert off == [
        (
            f"“Old” uses version {version:g} of the {plain(block_type)} block, "
            "which nobody here has checked.",
            False,
        )
    ]


def test_a_block_for_a_system_with_no_platform_key_needs_a_fix() -> None:
    """Teams, Outlook and Gmail have no key the platform can hold (ADR 0045, as amended), so their
    blocks cannot run. A refused or missing Slack key leaves Slack's the same."""
    document = with_block(
        release_notice(),
        "n8n-nodes-base.microsoftTeams",
        "Tell Teams",
        "Newer?",
        2,
        {
            "resource": "channelMessage",
            "teamId": {"__rl": True, "value": "T1", "mode": "id"},
            "channelId": {"__rl": True, "value": "C1", "mode": "id"},
        },
    )
    assert notice_findings(document) == [
        ("“Tell Teams” has no key: the platform has none for it.", False)
    ]
    assert notice_findings(release_notice(), {JIRA_KEY: made_key("jira", PAT, True)}) == [
        ("“Tell Slack” has no key: the platform has none for it.", False),
        ("“Tell Slack” uses a key the platform did not make.", True),
    ]


def test_a_block_with_its_key_taken_off_does_not_use_the_platform_s_key() -> None:
    document = release_notice()
    del node(document, "Tell Slack")["credentials"]
    assert notice_findings(document) == [("“Tell Slack” does not use the platform’s key.", False)]


FEED = "https://azure.microsoft.com/en-us/updates/feed/"


def n8n_read(block_type: str, version: float, parameters: dict[str, Any], name: str) -> Doc:
    """One of n8n's own reads after our steps, in the release check that tells Slack."""
    return with_block(release_notice(), block_type, name, "Compare", version, parameters)


def run_findings(document: Doc) -> list[tuple[str, str, bool]]:
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, with_keys())
    return [(f.rule, f.text, f.runs_anyway) for f in graded.findings]


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        (
            "n8n-nodes-base.hackerNews",
            1,
            {"resource": "all", "operation": "getAll", "additionalFields": {"tags": ["story"]}},
        ),
        ("n8n-nodes-base.hackerNews", 1, {"articleId": "={{ $json.id }}"}),
        ("n8n-nodes-base.hackerNews", 1, {"resource": "user", "username": "pg"}),
        ("n8n-nodes-base.rssFeedRead", 1.2, {"url": FEED}),
        ("n8n-nodes-base.rssFeedRead", 1, {"url": FEED, "options": {"customFields": "author"}}),
    ],
    ids=["top-stories", "an-article-the-run-names", "a-user", "a-feed", "a-feed-in-version-1"],
)
def test_a_read_that_needs_no_key_is_safe_without_one(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """ADR 0059: Hacker News and RSS Read only read, and reach their system with no key at all,
    so the class file and the key rules leave them be."""
    assert run_findings(n8n_read(block_type, version, parameters, "Read it")) == []


def test_a_read_that_needs_no_key_still_comes_after_one_of_our_steps() -> None:
    document = n8n_read("n8n-nodes-base.hackerNews", 1, {"resource": "all"}, "Top stories")
    link(document, "Daily 8:00", "Top stories")
    assert run_findings(document) == [("runs_before_ours", FIRST.format("Top stories"), True)]


@pytest.mark.parametrize(
    "url",
    [
        "={{ $json.link }}",
        "={{ $('Compare').item.json.feed }}",
    ],
    ids=["from-the-run", "from-a-block-before"],
)
def test_a_feed_whose_address_an_expression_picks_is_a_risk_note(url: str) -> None:
    """The run picks where it reads, which the Approver reads as a risk (ADR 0061, section 5).
    n8n's SSRF protection still judges the address when it runs."""
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, {"url": url}, "Read feed")
    assert run_findings(document) == [
        ("address_by_expression", "“Read feed” calls an address the run’s data picks.", False)
    ]
    assert isinstance(FLAG_RULES["address_by_expression"].clears, Note)


@pytest.mark.parametrize(
    "url",
    [
        FEED,
        "http://feeds.bbci.co.uk/news/rss.xml",
        "https://8.8.8.8/feed",
        "https://[2606:4700:4700::1111]/feed",
        "https://status.example.com:8443/history.rss",
    ],
    ids=["https", "http", "a-public-ip", "a-public-ipv6", "a-port"],
)
def test_a_feed_at_a_public_web_address_is_safe(url: str) -> None:
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, {"url": url}, "Read feed")
    assert run_findings(document) == []


OWN = [
    "http://postgres:5432/",
    "http://platform-api:8000/internal/v1/runs",
    "http://n8n:5678/rest/workflows",
    "http://blocks-api:8001/internal/v1/calls",
    "http://localhost/feed",
    "http://169.254.169.254/metadata/instance?api-version=2021-02-01",
    "http://127.0.0.1:5678/",
    "http://127.1/",
    "http://0x7f000001/",
    "http://2130706433/",
    "http://0177.0.0.1/",
    "http://0.0.0.0/",
    "http://100.64.0.1/feed",
    "http://[::1]/feed",
    "http://[::]/feed",
    "http://[fe80::1]/feed",
    "http://[::ffff:127.0.0.1]/feed",
    "http://[::ffff:a9fe:a9fe]/feed",
    "http://[64:ff9b::a9fe:a9fe]/feed",
    "http://[2002:a9fe:a9fe::1]/feed",
    "http://168.63.129.16/",
    "http://app.localhost/feed",
    "ftp://feeds.example.com/a.xml",
    "file:///etc/passwd",
    "feeds.example.com/a.xml",
]
"""The platform's own services, the machine they run on, its loopback and link-local ranges, the
cloud's metadata addresses in every form that carries them, and an address with no single host
every reader reads the same way (DG-NET's `PlatformAddresses.named`)."""
ELSEWHERE = [
    "http://10.0.0.4/feed",
    "http://172.16.0.1/feed",
    "http://192.168.1.10/feed",
    "http://[fd12:3456::1]/feed",
    "http://wab.internal.cloudapp.net/feed",
    "https://feeds.example.com./a.xml",
]
"""Addresses that aren't the platform's, a private one on DevNet included. n8n's SSRF protection
still refuses a private range when the run calls it, unless the DevNet move names the host."""


@pytest.mark.parametrize("url", OWN)
def test_a_block_that_calls_one_of_the_platform_s_own_addresses_stops(url: str) -> None:
    """ADR 0061, section 5: it guards the platform, and n8n would call it whatever the platform
    says, so the key sweep keeps a live version with one off too. The check reads the address
    as written and never looks a name up."""
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, {"url": url}, "Read feed")
    [(rule, said, runs_anyway)] = run_findings(document)
    assert (rule, runs_anyway) == ("platform_address", True)
    assert said.endswith("one of the platform’s own addresses.")
    assert [f.rule for f in platform_stops(document, KEYS_MADE, PLATFORM)] == ["platform_address"]


@pytest.mark.parametrize("url", ELSEWHERE)
def test_a_block_that_calls_any_other_address_runs(url: str) -> None:
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, {"url": url}, "Read feed")
    assert run_findings(document) == []


@pytest.mark.parametrize(
    "url",
    ["http://platform-api:8000/internal/v1/runs", "http://169.254.169.254/", "http://10.0.0.7/"],
)
def test_http_request_s_address_is_read_as_any_block_s(url: str) -> None:
    """DG10: the class file names HTTP Request's address, so `platform_address` reads it."""
    document = with_block(
        release_check(), "n8n-nodes-base.httpRequest", "Call it", "Compare", 4.2, {"url": url}
    )
    rules = {f.rule for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).stops}
    assert rules == (set() if url.startswith("http://10.") else {"platform_address"})


def test_every_host_n8n_lets_past_its_ssrf_protection_by_name_is_one_no_block_may_call() -> None:
    """The Fable review of DG9, minor 12: n8n lets a block reach the host our blocks' calls go
    to by name, whatever it resolves to, and a redirect from any address can lead there. That
    host answers nothing without the step key, which a block can't read, so a redirect gains
    nothing. No block may name it either, so `platform_address` never widens what n8n allows."""
    compose = COMPOSE.read_text()
    allowed = {
        host.strip()
        for line in compose.splitlines()
        if "N8N_SSRF_ALLOWED_HOSTNAMES:" in line
        # The list PRIVATE_SYSTEM_HOSTS adds names the team's systems, which blocks do call.
        for host in line.split(":", 1)[1].split("${PRIVATE_SYSTEM_HOSTS")[0].split(",")
    }
    assert allowed, "compose names the hosts n8n lets through"
    for host in allowed:
        assert PLATFORM.named(f"http://{host}:8001/"), host


GITHUB_TOKEN_SHAPE = "ghp_" + "a1B2" * 9


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pinData", {"Read release": [{"json": {"token": GITHUB_TOKEN_SHAPE}}]}),
        ("settings", {"timezone": TEAM_ZONE, "note": GITHUB_TOKEN_SHAPE}),
        ("staticData", {"node:Daily 8:00": {"seen": GITHUB_TOKEN_SHAPE}}),
    ],
)
def test_safety_a_key_shape_beside_the_blocks_stops_and_never_shows(
    field: str, value: dict[str, Any]
) -> None:
    """The Fable review of DG10, minor 5. A version keeps its pinned output, settings and saved
    state as it keeps its blocks, so a real key there would leave the sandbox too (P2)."""
    document = release_check()
    document[field] = {**document.get(field, {}), **value}
    [found] = [f for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).stops]
    assert (found.rule, found.block) == ("key_shaped", None)
    assert GITHUB_TOKEN_SHAPE not in found.text
    assert holds_a_key(document)


def test_a_password_in_an_address_stops_as_a_key_and_never_shows() -> None:
    url = "https://user:secret@feeds.example.com/a.xml"
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, {"url": url}, "Read feed")
    found = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).stops
    assert [f.rule for f in found] == ["key_shaped"]
    assert "secret" not in found[0].text


@pytest.mark.parametrize(
    ("ignore", "rule", "said"),
    [
        (
            True,
            "operation_off",
            "“Read feed” does something the checker can’t describe: options.ignoreSSL.",
        ),
        (
            "={{ $json.insecure }}",
            "picked_by_expression",
            "“Read feed” picks what it does with an expression.",
        ),
    ],
    ids=["on", "set-by-an-expression"],
)
def test_a_feed_read_without_checking_its_certificate_is_a_risk_note(
    ignore: object, rule: str, said: str
) -> None:
    """A feed read with certificate checks off takes its items from any server on the way, so it
    isn't a plain read. The class file holds the switch off as `by` holds an operation."""
    parameters = {"url": FEED, "options": {"ignoreSSL": ignore}}
    document = n8n_read("n8n-nodes-base.rssFeedRead", 1.2, parameters, "Read feed")
    assert run_findings(document) == [(rule, said, False)]
    assert platform_stops(document, KEYS_MADE) == ()


def test_nobody_can_let_a_block_call_the_platform_s_own_address() -> None:
    assert isinstance(FLAG_RULES["platform_address"].clears, CantRun)


def test_a_key_on_a_block_that_needs_none_is_one_the_platform_did_not_make() -> None:
    document = n8n_read("n8n-nodes-base.hackerNews", 1, {"resource": "all"}, "Top stories")
    node(document, "Top stories")["credentials"] = {"httpHeaderAuth": {"id": "alice", "name": "x"}}
    assert run_findings(document) == [
        ("key_not_made", "“Top stories” uses a key the platform did not make.", True)
    ]


SHEET = {"__rl": True, "value": "1AbcSheet", "mode": "id"}


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        (
            "n8n-nodes-base.googleDrive",
            3,
            {"operation": "download", "fileId": {"__rl": True, "value": "f1", "mode": "id"}},
        ),
        ("n8n-nodes-base.googleDrive", 3, {"resource": "fileFolder", "queryString": "invoice"}),
        ("n8n-nodes-base.googleDrive", 3, {"resource": "drive", "operation": "list"}),
        ("n8n-nodes-base.googleSheets", 4.7, {"operation": "read", "documentId": SHEET}),
        ("n8n-nodes-base.googleSheets", 2, {"operation": "read", "sheetId": "1AbcSheet"}),
    ],
    ids=["drive-download", "drive-search", "drive-list", "sheets-read", "sheets-2-read"],
)
def test_a_google_read_is_classed_but_has_no_key_yet(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """ADR 0059: Google Drive's and Google Sheets' reads are classed, so they need no flag. The
    platform has no Google key, so the block can't run until it has one."""
    assert run_findings(n8n_read(block_type, version, parameters, "Read it")) == [
        ("no_platform_key", "“Read it” has no key: the platform has none for it.", False)
    ]


@pytest.mark.parametrize(
    ("block_type", "version", "parameters", "does"),
    [
        ("n8n-nodes-base.googleDrive", 3, {}, "file upload"),
        ("n8n-nodes-base.googleDrive", 3, {"operation": "deleteFile"}, "file deleteFile"),
        ("n8n-nodes-base.googleDrive", 3, {"operation": "share"}, "file share"),
        ("n8n-nodes-base.googleDrive", 3, {"resource": "folder"}, "folder create"),
        ("n8n-nodes-base.googleSheets", 4.7, {"operation": "append"}, "sheet append"),
        ("n8n-nodes-base.googleSheets", 4.7, {"operation": "clear"}, "sheet clear"),
        ("n8n-nodes-base.googleSheets", 2, {"operation": "update"}, "sheet update"),
    ],
    ids=[
        "drive-upload-by-default",
        "drive-delete",
        "drive-share",
        "drive-folder",
        "sheets-append",
        "sheets-clear",
        "sheets-2-update",
    ],
)
def test_a_google_change_is_still_off_and_runs_anyway(
    block_type: str, version: float, parameters: dict[str, Any], does: str
) -> None:
    """ADR 0059: only the reads are classed. Everything else Google Drive and Google Sheets do
    stays off, and n8n would run it all the same. A Google Sheets step with no key can't run, so it
    also waits for one (ADR 0078)."""
    waits = ("no_platform_key", "“Change it” has no key: the platform has none for it.", False)
    sheets = block_type.endswith("googleSheets")
    assert sorted(run_findings(n8n_read(block_type, version, parameters, "Change it"))) == [
        *([waits] if sheets else []),
        ("operation_off", f"“Change it” does something {CANT_DESCRIBE}: {does}.", False),
    ]


SHEETS_ID = "wab-s-0123456789"
WITH_GOOGLE = {**KEYS_MADE, SHEETS_ID: made_key("sheets", "googleApi", True)}


def sheets_findings(
    document: Doc, keys: dict[str, MadeKey]
) -> list[tuple[str, NeedsASetting | None]]:
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, with_keys(keys))
    return [
        (f.rule, f.clears if isinstance(f.clears, NeedsASetting) else None)
        for f in graded.findings
        if f.rule != "operation_off"
    ]


@pytest.mark.parametrize("operation", ["read", "append"])
def test_a_sheets_block_a_person_set_to_sign_in_with_google_is_told_what_to_do(
    operation: str,
) -> None:
    """ADR 0078, section 2, point 4: the platform has no way to sign in as a person, so the words
    lead to the service account, for a step that changes a sheet too."""
    signs_in = n8n_read(
        "n8n-nodes-base.googleSheets",
        4.7,
        {"operation": operation, "documentId": SHEET, "authentication": "oAuth2"},
        "Use it",
    )
    share = "Share the sheet with the service account’s email."

    assert sheets_findings(signs_in, KEYS_MADE) == [
        (
            "no_platform_key",
            NeedsASetting(f"An Admin adds Google Sheets on Settings, Systems. {share}"),
        )
    ]
    assert sheets_findings(signs_in, WITH_GOOGLE) == [
        (
            "not_platform_key",
            NeedsASetting(
                "Open it in n8n and press Done, and the platform sets it to sign in with the key "
                f"on Settings, Systems. {share}"
            ),
        )
    ]
    assert sheets_findings(attach_keys(signs_in, WITH_GOOGLE), WITH_GOOGLE) == []


def test_only_a_block_for_a_system_that_only_reads_goes_without_a_key() -> None:
    for name in NO_KEY:
        entry = NODE_CLASSES.entry(name)
        assert isinstance(entry, OnType) and entry.block == "system", name
        assert set().union(*map(classes_of, entry.versions.values())) <= {"read", "off"}, name


def classes_of(classed: Classed) -> set[str]:
    match classed:
        case str():
            return {classed}
        case Operations(classes=classes):
            return set(classes.values())
        case Resources(operations=operations):
            return set().union(*(classes_of(o) for o in operations.values()))


FIRST = "“{}” runs before any of our steps. Add one of our steps first, so each run is recorded."


def test_one_of_n8n_s_blocks_before_any_of_ours_needs_a_fix_that_runs_anyway() -> None:
    """Our first block links the run, so it is recorded and shown, and checks the version before
    n8n reads or posts anything (ADR 0045, as amended)."""
    document = release_notice()
    link(document, "Start from the Portal", "Tell Slack")
    assert notice_findings(document) == [(FIRST.format("Tell Slack"), True)]
    reads_first = jira_read(release_notice(), {"operation": "getAll"})
    assert notice_findings(reads_first) == [], "after Read release and Compare"
    link(reads_first, "Daily 8:00", "Read tickets")
    assert notice_findings(reads_first) == [(FIRST.format("Read tickets"), True)], (
        "every way from a trigger counts, the schedule's too"
    )


@pytest.mark.parametrize(
    ("where", "value"),
    [
        ("text", "New release <!channel>"),
        ("text", "Look <!HERE|here>"),
        ("text", "heads up @everyone"),
        ("text", "heads up \uff20channel"),
        ("blocksUi", '{"blocks": [{"type": "section", "text": {"text": "\\u003c!everyone>"}}]}'),
        ("attachments", [{"text": "@channel look"}]),
        ("text", "Look <!subteam^S0123|@devs>"),
        ("blocksUi", '{"blocks": [{"type": "section", "text": {"text": "<!subteam^S1>"}}]}'),
    ],
    ids=[
        "channel",
        "here-in-capitals",
        "at-everyone",
        "full-width-at",
        "in-blocks",
        "attached",
        "a-user-group",
        "a-user-group-in-blocks",
    ],
)
def test_a_notice_that_calls_out_a_whole_channel_is_off(where: str, value: Any) -> None:
    """The Tell rule: a notice tells the people it is for, never a whole channel at once."""
    document = release_notice()
    node(document, "Tell Slack")["parameters"][where] = value
    assert notice_findings(document) == [("“Tell Slack” calls out a whole channel.", False)]


@pytest.mark.parametrize("switch", [True, "={{ true }}"], ids=["on", "an-expression"])
def test_a_notice_that_links_names_is_off(switch: Any) -> None:
    """Slack's link_names turns a written @channel into a call to everyone in it."""
    document = release_notice()
    node(document, "Tell Slack")["parameters"]["otherOptions"] = {"link_names": switch}
    assert notice_findings(document) == [("“Tell Slack” calls out a whole channel.", False)]


def test_a_notice_that_names_one_person_or_leaves_link_names_off_is_fine() -> None:
    document = release_notice()
    parameters = node(document, "Tell Slack")["parameters"]
    parameters["text"] = "<@U123> the release is out, see #releases"
    parameters["otherOptions"] = {"link_names": False}
    assert notice_findings(document) == []


def test_platform_stops_names_only_the_stops_n8n_would_run_whatever_the_platform_says() -> None:
    """The invariant (ADR 0061, section 5): no version with one of these is live in the
    platform's n8n project, and no draft with one is run. A risk note about one of n8n's own
    blocks, such as a write or HTTP Request, is never one, so a deployed workflow with an n8n
    write block is never taken off."""
    assert platform_stops(release_notice(), KEYS_MADE) == ()
    document = release_notice()
    node(document, "Tell Slack")["parameters"]["operation"] = "delete"
    node(document, "Compare")["credentials"] = {"slackApi": {"id": "aliceSlack", "name": "x"}}
    with_block(document, "n8n-nodes-base.httpRequest", "Post it", "Newer?", 4.2)
    with_block(document, "n8n-nodes-base.executeCommand", "Run it", "Newer?")
    assert [f.text for f in platform_stops(document, KEYS_MADE)] == [
        "“Compare” uses a key the platform did not make.",
    ], "a block n8n does not load never runs, so it is not one"


def test_platform_stops_counts_a_block_before_ours_and_a_key_the_platform_no_longer_holds() -> None:
    document = release_notice()
    first = next(n["name"] for n in document["nodes"] if n["type"].endswith("scheduleTrigger"))
    link(document, first, "Tell Slack")
    assert [f.text for f in platform_stops(document, {})] == [
        "“Tell Slack” uses a key the platform did not make.",
        f"“Tell Slack” runs before any of our steps. {OURS_FIRST}",
    ]


def test_a_document_the_checker_can_t_read_counts_as_a_platform_stop() -> None:
    [found] = platform_stops({"nodes": "not a list"}, KEYS_MADE)
    assert found.runs_anyway


READER = "crd_release_reader"
"""An agent the platform knows whose card has no write tool, so it never proposes a change."""
CHECKER_INPUTS = {"GitHub repository": None, "Jira project": frozenset({"MOCK"})}
ALLOWED = KnownOptions(
    frozenset({"crd_version_checker", READER}),
    {"jira.create_ticket": frozenset({"MOCK"})},
    {"crd_version_checker": CHECKER_INPUTS, READER: CHECKER_INPUTS},
    KEYS_MADE,
    PLATFORM,
    proposes=frozenset({"crd_version_checker"}),
)
"""Every list the editor shows, so every rule the checker has is checked."""


def setting(name: str, value: object) -> Callable[[], Doc]:
    def changed() -> Doc:
        document = release_check()
        document["settings"][name] = value
        return document

    return changed


def changed(make: Callable[[], Doc], name: str, *path: str, value: object) -> Callable[[], Doc]:
    def change() -> Doc:
        document = make()
        held: Any = node(document, name)
        for part in path[:-1]:
            held = held[part]
        held[path[-1]] = value
        return document

    return change


def second_yes() -> Doc:
    """Ask again on the Yes exit, with its own Yes on to Create ticket."""
    document = with_block(release_check(), "CUSTOM.wabAskForYes", "Ask again", "Ask an Approver")
    document["connections"]["Ask an Approver"]["main"][1] = []
    link(document, "Ask an Approver", "Ask again", 1)
    return link(document, "Ask again", "Create ticket", 1)


def yes_leads_nowhere() -> Doc:
    """The release check with nothing on the Yes exit."""
    document = without(release_check(), "Create ticket")
    document["connections"]["Ask an Approver"]["main"][1] = []
    return document


def test_an_approval_step_whose_yes_leads_nowhere_stops_the_version() -> None:
    """Walk 4, minor 4: Bob and Erin said yes, n8n left by Yes into nothing, and the run stayed
    in Acting with nothing done."""
    walked = link(yes_leads_nowhere(), "Ask an Approver", "Create ticket", 0)
    walked["nodes"].append(node(release_check(), "Create ticket"))
    result = grade(walked, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert result.grade == "cant_run"
    assert [(f.rule, f.block, f.text) for f in result.stops] == [
        (
            "yes_leads_nowhere",
            "Ask an Approver",
            "“Ask an Approver”: its Yes exit leads nowhere, so when an Approver approves, the "
            "run ends with nothing done. Join the Yes exit to the step it guards.",
        )
    ]


def block_not_connected() -> Doc:
    """The release check with a block that nothing connects to (walk 7, S2-05)."""
    document = release_check()
    document["nodes"].append(
        {
            "id": "u",
            "name": "Tidy up",
            "type": "n8n-nodes-base.noOp",
            "typeVersion": 1,
            "parameters": {},
        }
    )
    return document


def test_a_block_nothing_connects_to_stops_the_version_and_says_how_to_fix_it() -> None:
    """Walk 7, S2-05: a Code block with no connections passed every check and the pages said it
    runs. No path from a start reaches it, so it never runs."""
    result = grade(block_not_connected(), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert result.grade == "cant_run"
    assert [(f.rule, f.block, f.text) for f in result.stops] == [
        (
            "block_not_connected",
            "Tidy up",
            "“Tidy up” is not connected to anything a run starts from, so it never "
            "runs. Connect it, or remove it.",
        )
    ]


def test_a_sticky_note_and_a_turned_off_block_need_no_connection() -> None:
    document = block_not_connected()
    node(document, "Tidy up")["disabled"] = True
    document["nodes"].append(
        {
            "id": "n",
            "name": "Note",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "parameters": {"content": "hello"},
        }
    )
    assert grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings == ()


def proposed_after_the_step(before: str = "Ask an Approver", exit_index: int = 1) -> Doc:
    """The release check with Propose a change between a block and Create ticket."""
    document = release_check()
    document["nodes"].append(
        {
            "id": "p",
            "name": "Propose",
            "type": "CUSTOM.wabProposeChange",
            "typeVersion": 1,
            "parameters": {"action": "jira.create_ticket", "place": "MOCK"},
        }
    )
    targets = document["connections"][before]["main"][exit_index]
    targets[:] = [t for t in targets if t["node"] != "Create ticket"]
    targets.append({"node": "Propose", "type": "main", "index": 0})
    return link(document, "Propose", "Create ticket")


def test_a_change_proposed_after_the_step_is_a_risk_note() -> None:
    """DG-ASK open point 4: its proposal comes after the Approvers decided, so they never see it
    and the gateway refuses the write. That fails closed, so it runs, but the Operator is told."""
    after = grade(proposed_after_the_step(), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert (after.grade, [(f.rule, f.block, f.text) for f in after.findings]) == (
        "can_run",
        [
            (
                "proposed_after_the_step",
                "Propose",
                "“Propose” proposes its change after “Ask an Approver”, so the Approvers never "
                "see it and the change is refused. Put it before the step.",
            )
        ],
    )
    before = proposed_after_the_step("Newer?", 0)
    before["connections"]["Propose"]["main"] = [
        [{"node": "Ask an Approver", "type": "main", "index": 0}]
    ]
    link(before, "Ask an Approver", "Create ticket", 1)
    assert grade(before, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings == ()


def test_a_step_after_an_agent_that_never_proposes_is_a_risk_note() -> None:
    """The Fable review of W11b, minor 5. The deploy record counts any Agent block before a step
    as one that may propose, so the step asks only when the run proposed a change. An agent whose
    card has no write tool never does, so nobody is asked and the steps after Yes never run. That
    fails closed, so it runs, but the Operator is told before Deploy to live."""
    reader = changed(release_check, "Compare", "parameters", "agent", value=READER)()
    graded = grade(reader, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert (graded.grade, [(f.rule, f.block, f.text) for f in graded.findings]) == (
        "can_run",
        [
            (
                "agent_never_proposes",
                "Ask an Approver",
                "“Ask an Approver” asks only when a run proposes a change, but the agents before "
                "it never do. So nobody is asked and the steps after Yes never run. Use an agent "
                "that proposes changes, or move the Agent block after this step.",
            )
        ],
    )
    unknown = replace(ALLOWED, proposes=None)
    assert grade(reader, ERROR_WORKFLOW, TEAM_ZONE, unknown).findings == (), "nobody knows"


def test_a_step_after_an_agent_that_never_proposes_but_before_n8n_s_own_change_asks_anyway() -> (
    None
):
    """The access review with a reader before its step, which guards n8n's own removal, so it
    asks on each run, proposed or not."""
    document = json.loads((GOLDEN / "access_review.json").read_text())
    rows = [{"name": "GitHub repository", "value": "x"}, {"name": "Jira project", "value": "MOCK"}]
    document["connections"]["No sign-in for 90 days"]["main"] = [[]]
    reader = {"agent": READER, "inputs": {"input": rows}}
    with_block(document, "CUSTOM.wabAgent", "Summarise", "No sign-in for 90 days", 1, reader)
    link(document, "Summarise", "Ask 2 Approvers")
    flow = read_flow(document)
    assert "Ask 2 Approvers" in after_a_proposal(flow) - after_a_proposal(flow, frozenset({READER}))
    found = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings
    assert "agent_never_proposes" not in {f.rule for f in found}


def notice_channel(value: object) -> Callable[[], Doc]:
    return changed(release_notice, "Tell Slack", "parameters", "channelId", "value", value=value)


def feed(document: Doc, url: str) -> Doc:
    parameters = {"url": url}
    return with_block(
        document, "n8n-nodes-base.rssFeedRead", "Read feed", "Compare", 1.2, parameters
    )


def a_post_an_ask_guards() -> Doc:
    """The release notice with no Agent and an Ask an Approver before its Slack post, written
    out: a version with no known write step (ADR 0055, amended 6 Dec 2026)."""
    document = link(without(release_notice(), "Compare"), "Read release", "Newer?")
    ask = node(release_check(), "Ask an Approver")
    document["nodes"].append(ask)
    document["connections"]["Newer?"]["main"][0] = []
    link(document, "Newer?", "Ask an Approver")
    link(document, "Ask an Approver", "Tell Slack", 1)
    return link(document, "Ask an Approver", "Nothing to change", 3)


BREAKS: dict[str, Callable[[], Doc]] = {
    "unreadable": lambda: {"nodes": "none"},
    "block_off": lambda: with_block(release_check(), "n8n-nodes-base.executeCommand", "Run it"),
    "block_held": lambda: with_block(release_check(), "n8n-nodes-base.executeWorkflow", "Call it"),
    "version_off": lambda: with_block(release_check(), "n8n-nodes-base.if", "Old", version=99),
    "picked_by_expression": lambda: with_block(
        release_check(), "n8n-nodes-base.merge", "Mix", version=3.2, parameters={"mode": "={{ 1 }}"}
    ),
    "operation_off": lambda: jira_read(release_check(), {"operation": "create"}),
    "address_by_expression": lambda: feed(release_check(), "={{ $json.link }}"),
    "platform_address": lambda: feed(release_check(), "http://platform-api:8000/"),
    "nothing_starts": lambda: without(release_check(), "Daily 8:00", "Start from the Portal"),
    "no_error_workflow": setting("errorWorkflow", "someone_else"),
    "other_time_zone": setting("timezone", "Europe/London"),
    "test_runs_not_kept": setting("saveManualExecutions", False),
    "progress_not_saved": setting("saveExecutionProgress", False),
    "tell_place": lambda: with_block(
        release_check(), "CUSTOM.wabTell", "Tell you", parameters={"where": "https://x.example"}
    ),
    "notice_place_expression": notice_channel("={{ $json.channel }}"),
    "notice_words_expression": changed(
        release_notice, "Tell Slack", "parameters", "text", value="={{ $json.summary }}"
    ),
    "notice_words_unreadable": changed(
        release_notice, "Tell Slack", "parameters", "blocksUi", value='{"blocks": ['
    ),
    "calls_everyone": changed(
        release_notice, "Tell Slack", "parameters", "text", value="Look <!channel>"
    ),
    "no_platform_key": lambda: with_block(
        release_check(),
        "n8n-nodes-base.microsoftTeams",
        "Tell Teams",
        version=2,
        parameters={
            "resource": "channelMessage",
            "teamId": {"__rl": True, "value": "T1", "mode": "id"},
            "channelId": {"__rl": True, "value": "C1", "mode": "id"},
        },
    ),
    "not_platform_key": changed(release_notice, "Tell Slack", "credentials", value={}),
    "key_not_made": changed(
        release_check, "Read release", "credentials", value={"githubApi": {"id": "alices"}}
    ),
    "key_for_other_block": changed(
        release_check, "Read release", "credentials", value={"slackApi": {"id": JIRA_KEY}}
    ),
    "runs_before_ours": lambda: link(release_notice(), "Start from the Portal", "Tell Slack"),
    "ours_set_to_go_on": changed(release_check, "Read release", "alwaysOutputData", value=True),
    "no_run_time": changed(
        release_check, "Daily 8:00", "parameters", "rule", value={"interval": []}
    ),
    "run_time_unshowable": changed(
        release_check,
        "Daily 8:00",
        "parameters",
        "rule",
        value={"interval": [{"field": "hours", "hoursInterval": 5, "triggerAtMinute": 0}]},
    ),
    "unknown_agent": changed(release_check, "Compare", "parameters", "agent", value="crd_x"),
    "unknown_agent_input": changed(
        release_check,
        "Compare",
        "parameters",
        "inputs",
        "input",
        value=[{"name": "Repo", "value": "evil/repo"}],
    ),
    "write_place_not_allowed": changed(
        release_check,
        "Compare",
        "parameters",
        "inputs",
        "input",
        value=[{"name": "Jira project", "value": "PROD"}],
    ),
    "change_not_allowed": lambda: with_block(
        release_check(),
        "CUSTOM.wabProposeChange",
        "Propose",
        parameters={"action": "jira.create_ticket", "place": "PROD"},
    ),
    "no_yes_before_write": gate_removed,
    "second_yes": second_yes,
    "yes_leads_nowhere": yes_leads_nowhere,
    "block_not_connected": block_not_connected,
    "proposed_after_the_step": proposed_after_the_step,
    "agent_never_proposes": changed(release_check, "Compare", "parameters", "agent", value=READER),
    "not_checked_in_practice": a_post_an_ask_guards,
    "reads_before_the_step": changed(
        release_check,
        "Create ticket",
        "parameters",
        "note",
        value="={{ $('Read release').item.json.tag }}",
    ),
    "key_shaped": changed(
        release_check, "Compare", "parameters", "note", value="ghp_" + "a1B2" * 9
    ),
}
"""For each rule, the release check broken in that one way."""


@pytest.mark.parametrize(
    ("options", "said"),
    [
        ({"alwaysOutputData": True}, "Always Output Data"),
        ({"onError": "continueRegularOutput"}, "On Error"),
        ({"onError": "continueErrorOutput"}, "On Error"),
        ({"continueOnFail": True}, "Continue On Fail"),
    ],
)
@pytest.mark.parametrize("name", ["Read release", "Compare", "Ask an Approver", "Create ticket"])
def test_safety_one_of_ours_set_to_go_on_lets_n8n_run_what_comes_after_whatever_we_say(
    name: str, options: dict[str, Any], said: str
) -> None:
    """n8n 2.42.6 passes an empty answer on as an item with alwaysOutputData, and a thrown error
    on with onError or continueOnFail, so a no from the platform would not stop the run. Never
    live, and no test run (ADR 0051, section 3)."""
    document = release_check()
    node(document, name).update(options)

    [found] = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings
    assert (found.rule, found.stops, found.block, found.runs_anyway) == (
        "ours_set_to_go_on",
        True,
        name,
        True,
    )
    assert said in found.text
    assert [f.rule for f in platform_stops(document, KEYS_MADE)] == ["ours_set_to_go_on"]


@pytest.mark.parametrize(
    "options",
    [{"onError": "stopWorkflow"}, {"alwaysOutputData": False}, {"continueOnFail": False}],
)
def test_one_of_ours_that_stops_on_a_no_as_n8n_does_by_itself_passes(
    options: dict[str, Any],
) -> None:
    document = release_check()
    node(document, "Read release").update(options)
    assert grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings == ()


FATES: dict[str, str] = {
    "unreadable": "stop",
    "block_off": "stop",
    "block_held": "stop",
    "platform_address": "stop",
    "address_by_expression": "note",
    "version_off": "note",
    "picked_by_expression": "note",
    "operation_off": "note",
    "nothing_starts": "stop",
    "no_run_time": "stop",
    "no_error_workflow": "fixed for you",
    "other_time_zone": "fixed for you",
    "test_runs_not_kept": "fixed for you",
    "progress_not_saved": "fixed for you",
    "runs_before_ours": "fixed for you",
    "ours_set_to_go_on": "stop",
    "not_platform_key": "fixed for you",
    "key_not_made": "fixed for you",
    "key_for_other_block": "fixed for you",
    "no_platform_key": "stop",
    "key_shaped": "stop",
    "tell_place": "stop",
    "unknown_agent": "stop",
    "unknown_agent_input": "stop",
    "write_place_not_allowed": "stop",
    "change_not_allowed": "stop",
    "notice_place_expression": "note",
    "notice_words_expression": "note",
    "notice_words_unreadable": "note",
    "calls_everyone": "note",
    "run_time_unshowable": "note",
    "no_yes_before_write": "note",
    "second_yes": "note",
    "yes_leads_nowhere": "stop",
    "block_not_connected": "stop",
    "proposed_after_the_step": "note",
    "agent_never_proposes": "note",
    "not_checked_in_practice": "note",
    "reads_before_the_step": "stop",
}
"""DG10's table (DEPLOY-GATE-PLAN, "Turn blocking findings into risk notes"): what each rule does
to a version. A stop guards the platform or names what can't run as written. Fixed for you is put
right whenever code lays a version out, and stops a version that still breaks it. A note runs."""


def fate_of(rule: str) -> str:
    match FLAG_RULES[cast(RuleId, rule)].clears:
        case Note():
            return "note"
        case FixedForYou():
            return "fixed for you"
        case _:
            return "stop"


def test_every_rule_has_a_row_saying_what_it_is_why_it_matters_and_who_clears_it() -> None:
    assert set(get_args(RuleId.__value__)) == set(FLAG_RULES)
    assert set(BREAKS) == set(FLAG_RULES), "and a test that breaks it"
    assert set(FATES) == set(FLAG_RULES), "and a fate in DG10's table"


@pytest.mark.parametrize("rule", sorted(FATES))
def test_each_rule_takes_the_fate_dg10_gives_it(rule: str) -> None:
    assert fate_of(rule) == FATES[rule]


@pytest.mark.parametrize("rule", sorted(FATES))
def test_a_version_that_breaks_a_rule_runs_only_when_the_rule_is_a_note(rule: str) -> None:
    graded = grade(BREAKS[rule](), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert graded.grade == ("can_run" if FATES[rule] == "note" else "cant_run")
    assert [f.rule for f in graded.notes] == ([rule] if FATES[rule] == "note" else [])


def test_a_fix_on_the_time_zone_its_version_runs_on_is_a_risk_note_and_any_other_stops() -> None:
    """A fix keeps the time zone of the version it fixes (ADR 0055, amended 5 Dec 2026), so the
    Approver reads that zone under What looks risky. A fix on any other zone still stops."""
    document = setting("timezone", "America/New_York")()

    kept = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED, kept_zone="America/New_York")
    moved = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED, kept_zone="Europe/London")

    assert (kept.grade, [f.rule for f in kept.notes]) == ("can_run", ["other_time_zone"])
    assert (moved.grade, [f.rule for f in moved.stops]) == ("cant_run", ["other_time_zone"])


def test_only_a_stop_is_one_n8n_would_run_whatever_the_platform_says() -> None:
    """A note about one of n8n's own blocks is no longer kept off: n8n runs it, once deployed."""
    for rule, make in BREAKS.items():
        for found in grade(make(), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings:
            assert not found.runs_anyway or FATES[rule] != "note", rule


@pytest.mark.parametrize("rule", list(BREAKS))
def test_each_finding_names_the_one_rule_it_breaks(rule: str) -> None:
    assert grade(release_check(), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings == ()
    found = grade(BREAKS[rule](), ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings
    assert {f.rule for f in found} == {rule}


def with_second_write(document: Doc) -> Doc:
    """Propose B, then Write 2, after Read release, with no Ask before Write 2."""
    for name, node_type in (
        ("Propose B", "CUSTOM.wabProposeChange"),
        ("Write 2", "CUSTOM.wabMakeApprovedChanges"),
    ):
        document["nodes"].append(
            {"id": name, "name": name, "type": node_type, "typeVersion": 1, "parameters": {}}
        )
    link(document, "Read release", "Propose B")
    return link(document, "Propose B", "Write 2")


def test_a_deploy_record_names_the_blocks_that_feed_each_write() -> None:
    """DG7, the lead's security review: a write with no Ask makes only what its own blocks
    proposed, so the record keeps which of our proposing blocks lie on the paths to each."""
    assert fed_by(release_check()) == {"Create ticket": ("Compare",)}
    two = with_second_write(release_check())
    assert asked_before_writes(two) == (
        WriteAsked("Create ticket", True, True),
        WriteAsked("Write 2", False, True),
    )
    assert fed_by(two) == {"Create ticket": ("Compare",), "Write 2": ("Propose B",)}
    both = link(with_second_write(release_check()), "Compare", "Write 2")
    assert fed_by(both)["Write 2"] == ("Compare", "Propose B")


# Pins for test runs (DG-PIN). A test run is a run by hand, the only run in which n8n uses a
# block's pinned output in place of running it.

RUN_FOR_REAL = {
    "HTTP Request POST": (
        "n8n-nodes-base.httpRequest",
        4.2,
        {"method": "POST", "url": "https://hooks.example/new-release"},
    ),
    "Code": ("n8n-nodes-base.code", 2, {"jsCode": "return items"}),
    "Wait": ("n8n-nodes-base.wait", 1.1, {"amount": 10}),
    "Jira create": (
        "n8n-nodes-base.jira",
        1,
        {"resource": "issue", "operation": "create", "summary": "Upgrade"},
    ),
    "Slack post": (
        "n8n-nodes-base.slack",
        2.7,
        {"select": "channel", "channelId": {"__rl": True, "value": "C0123", "mode": "id"}},
    ),
    "Google Sheets append": (
        "n8n-nodes-base.googleSheets",
        4.7,
        {"resource": "sheet", "operation": "append"},
    ),
    "Run another workflow": ("n8n-nodes-base.executeWorkflow", 1.2, {}),
    "Jira read picked by an expression": (
        "n8n-nodes-base.jira",
        1,
        {"resource": "issue", "operation": "={{ $json.what }}"},
    ),
    "Data block in a version nobody classed": ("n8n-nodes-base.set", 99, {}),
    "Feed inside": ("n8n-nodes-base.rssFeedRead", 1.2, {"url": "http://10.0.0.7/feed"}),
    "Drop what earlier runs saw": (
        "n8n-nodes-base.removeDuplicates",
        2,
        {"operation": "removeItemsSeenInPreviousExecutions"},
    ),
    "Something new": ("n8n-nodes-base.someBlockNobodyClassed", 1, {}),
    "AI Agent": (AI_AGENT, 2, {}),
}
"""n8n's own blocks a test run would run for real: each that writes, posts, calls out, waits,
runs something else or keeps what it saw for later runs, and each the class file doesn't let run
as it is, or doesn't know."""

RUN_AS_THEY_ARE = {
    "Edit Fields": ("n8n-nodes-base.set", 3.5, {}),
    "Drop repeats": ("n8n-nodes-base.removeDuplicates", 2, {}),
    "Find issues": ("n8n-nodes-base.jira", 1, {"resource": "issue", "operation": "getAll"}),
    "Read the sheet": (
        "n8n-nodes-base.googleSheets",
        4.7,
        {"resource": "sheet", "operation": "read"},
    ),
    "Feed": ("n8n-nodes-base.rssFeedRead", 1.2, {"url": "https://example.com/feed.xml"}),
    "By hand": ("n8n-nodes-base.manualTrigger", 1, {}),
    "On failure": ("n8n-nodes-base.errorTrigger", 1, {}),
}
"""A data block, a read the class file names at a public address it writes out, and n8n's
triggers."""


def with_blocks(blocks: dict[str, tuple[str, float, dict[str, Any]]]) -> Doc:
    document = release_check()
    for name, (block_type, version, parameters) in blocks.items():
        with_block(document, block_type, name, version=version, parameters=parameters)
    return document


@pytest.mark.parametrize("name", list(RUN_FOR_REAL))
def test_each_block_a_test_run_would_run_for_real_is_pinned_as_skipped(name: str) -> None:
    document = with_blocks({name: RUN_FOR_REAL[name]})
    assert unpinned_for_tests(document) == [name]

    pinned = pin_for_tests(document)

    assert pinned["pinData"] == {name: [{"json": {"skipped": f"{name} skipped in the check."}}]}
    assert unpinned_for_tests(pinned) == []
    assert "pinData" not in document, "the document it was given is left as it was"


def test_ours_n8n_s_triggers_data_blocks_and_named_reads_run_as_they_are() -> None:
    """The release check's own blocks, its Schedule Trigger, IF, No Op and Sticky Note too."""
    document = with_blocks(RUN_AS_THEY_ARE)
    for name in ("By hand", "On failure"):
        document["connections"].pop(name, None)
    assert unpinned_for_tests(document) == []
    assert pin_for_tests(document) == document


def test_a_pin_already_there_is_kept_and_only_the_missing_ones_are_added() -> None:
    document = with_blocks({"Code": RUN_FOR_REAL["Code"], "Wait": RUN_FOR_REAL["Wait"]})
    document["pinData"] = {"Code": [{"json": {"made": "up"}}]}
    assert unpinned_for_tests(document) == ["Wait"]

    assert pin_for_tests(document)["pinData"] == {
        "Code": [{"json": {"made": "up"}}],
        "Wait": [{"json": {"skipped": "Wait skipped in the check."}}],
    }


def test_an_empty_pin_is_no_pin() -> None:
    document = with_blocks({"Code": RUN_FOR_REAL["Code"]})
    document["pinData"] = {"Code": []}
    assert unpinned_for_tests(document) == ["Code"]
    assert pin_for_tests(document)["pinData"]["Code"] != []


def test_a_block_turned_off_runs_nothing_so_needs_no_pin() -> None:
    document = with_blocks({"Code": RUN_FOR_REAL["Code"]})
    node(document, "Code")["disabled"] = True
    assert unpinned_for_tests(document) == []


def with_an_agent(document: Doc, tool: str = "Write tool") -> Doc:
    """An AI Agent after Compare, with a model and a Jira tool that writes. n8n links each to the
    agent by a link of its own kind out of it, and runs them only when the agent asks."""
    with_block(document, AI_AGENT, "AI Agent", version=2)
    for name, block_type, kind in (
        ("Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", "ai_languageModel"),
        (tool, "n8n-nodes-base.jiraTool", "ai_tool"),
    ):
        document["nodes"].append(
            {"id": name, "name": name, "type": block_type, "typeVersion": 1, "parameters": {}}
        )
        document["connections"][name] = {kind: [[{"node": "AI Agent", "type": kind, "index": 0}]]}
    return document


def test_an_ai_agent_is_pinned_as_a_whole_since_a_pin_on_its_tool_does_nothing() -> None:
    """Spike DG-S1, R1: n8n keeps a pin on a tool and never reads it, so the tool wrote. A pin on
    the agent stops the agent, its model and its tools."""
    document = with_an_agent(release_check())
    assert unpinned_for_tests(document) == ["AI Agent"]

    document["pinData"] = {name: [{"json": {"skipped": "x"}}] for name in ("Model", "Write tool")}
    assert unpinned_for_tests(document) == ["AI Agent"], "a pin on what it runs is no pin"

    assert list(pin_for_tests(document)["pinData"]) == ["Model", "Write tool", "AI Agent"]


def test_a_block_with_a_tool_is_pinned_whatever_it_is() -> None:
    """A tool linked to a block the class file lets run, here IF, still runs inside it."""
    document = release_check()
    document["nodes"].append(
        {"id": "t", "name": "Tool", "type": "n8n-nodes-base.jiraTool", "typeVersion": 1}
    )
    document["connections"]["Tool"] = {"ai_tool": [[{"node": "Newer?", "type": "ai_tool"}]]}
    assert unpinned_for_tests(document) == ["Newer?"]


def test_a_tool_a_main_link_also_leads_to_runs_as_a_step_and_needs_its_own_pin() -> None:
    document = with_an_agent(release_check())
    link(document, "Read release", "Write tool")
    assert unpinned_for_tests(document) == ["AI Agent", "Write tool"]


def test_a_link_in_a_shape_n8n_doesn_t_write_never_makes_a_block_one_that_runs_inside() -> None:
    """Since minor 1 of the Fable review of DG10 the document is unreadable, so every block but
    ours needs a pin."""
    document = with_an_agent(release_check())
    document["connections"]["Write tool"] = {"ai_tool": [{"node": "AI Agent"}]}
    assert {"AI Agent", "Write tool"} <= set(unpinned_for_tests(document))


@pytest.mark.parametrize(
    "main",
    [
        [[{"node": 123, "type": "main", "index": 0}]],
        [[{"node": ["123"], "type": "main", "index": 0}]],
        {"0": [{"node": "123", "type": "main", "index": 0}]},
    ],
    ids=["a name as a number", "a name in a list", "exits as an object"],
)
def test_a_main_link_this_can_t_read_never_makes_the_block_it_feeds_one_that_runs_inside(
    main: object,
) -> None:
    """Interrogate, Reviewer B: n8n may follow a link in these shapes, so the block it feeds may
    run as a step, though its only readable link out is to an agent."""
    document = with_blocks({"123": RUN_FOR_REAL["HTTP Request POST"]})
    with_block(document, AI_AGENT, "AI Agent", version=2)
    node(document, "AI Agent")["disabled"] = True
    document["connections"]["Compare"]["main"] = main
    document["connections"]["123"] = {"ai_tool": [[{"node": "AI Agent", "type": "ai_tool"}]]}
    assert "123" in unpinned_for_tests(document)


@pytest.mark.parametrize(
    ("block_type", "version"),
    [
        ("n8n-nodes-base.httpRequest", 4.2),
        ("n8n-nodes-base.code", 2),
        ("n8n-nodes-base.set", 3.4),
        ("n8n-nodes-base.if", 2.2),
        ("n8n-nodes-community.anything", 1),
    ],
    ids=["http-request", "code", "a-data-block", "an-if", "one-nobody-classed"],
)
def test_every_block_that_isn_t_ours_before_record_the_run_runs_before_the_check(
    block_type: str, version: float
) -> None:
    """DG10 and the Fable review of DG9, minor 13: a block before our first call runs before the
    platform checks the version, so it stops the version until code puts Record the run first."""
    document = release_check()
    without_start = link(
        with_block(document, block_type, "Early", after="Daily 8:00", version=version),
        "Early",
        "Read release",
    )
    document["connections"]["Daily 8:00"]["main"][0] = [
        t for t in document["connections"]["Daily 8:00"]["main"][0] if t["node"] == "Early"
    ]
    found = grade(without_start, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert ("runs_before_ours", "Early", True) in [
        (f.rule, f.block, f.runs_anyway) for f in found.stops
    ]
    assert "runs_before_ours" in {f.rule for f in platform_stops(without_start, KEYS_MADE)}


def test_a_webhook_s_way_in_counts_too_and_its_trigger_does_not() -> None:
    """A trigger nobody classed starts a run as the schedule does. n8n runs the trigger itself to
    start the run, so only what comes after it counts."""
    document = with_trigger(release_check(), "n8n-nodes-base.webhook", "Hook")
    with_block(document, "n8n-nodes-base.code", "Shape it", after="Hook", version=2)
    link(document, "Shape it", "Read release")
    found = grade(document, ERROR_WORKFLOW, TEAM_ZONE).findings
    assert {f.block for f in found if f.rule == "runs_before_ours"} == {"Shape it"}


WEBHOOK = "n8n-nodes-base.webhook"


def a_webhook_after_record_the_run() -> Doc:
    """Start, Record the run and the rest, then a Webhook a link leads into, then HTTP Request."""
    document = with_block(release_check(), WEBHOOK, "Hook", "Compare", 2, {"path": "in"})
    return with_block(document, "n8n-nodes-base.httpRequest", "Post it", "Hook", 4.2, {"url": FEED})


def a_webhook_that_links_into_itself() -> Doc:
    document = with_trigger(release_check(), WEBHOOK, "Hook")
    with_block(document, "n8n-nodes-base.httpRequest", "Post it", "Hook", 4.2, {"url": FEED})
    return link(document, "Hook", "Hook")


def an_mcp_server_linked_into_with_a_tool() -> Doc:
    """An MCP client runs the tool directly, whatever leads into the MCP Server Trigger."""
    document = with_block(
        release_check(), "@n8n/n8n-nodes-langchain.mcpTrigger", "Serve tools", "Compare", 2
    )
    document["nodes"].append(
        {
            "id": "tool",
            "name": "Call it",
            "type": "n8n-nodes-base.httpRequestTool",
            "typeVersion": 4.2,
            "parameters": {"url": FEED},
        }
    )
    document["connections"]["Call it"] = {
        "ai_tool": [[{"node": "Serve tools", "type": "ai_tool", "index": 0}]]
    }
    return document


def a_cron_after_the_yes() -> Doc:
    """Cron fires on its own timer, so n8n's Jira update after it runs with no Ask and no
    Record the run, whatever leads into Cron."""
    document = with_trigger(release_check(), "n8n-nodes-base.cron", "Every hour")
    link(document, "Ask an Approver", "Every hour", ASK_EXITS.index("Yes"))
    return with_block(
        document, "n8n-nodes-base.jira", "Update issue", "Every hour", 1, {"operation": "update"}
    )


@pytest.mark.parametrize(
    ("shape", "early"),
    [
        pytest.param(a_webhook_after_record_the_run, "Post it", id="after Record the run"),
        pytest.param(a_webhook_that_links_into_itself, "Post it", id="a link into itself"),
        pytest.param(an_mcp_server_linked_into_with_a_tool, "Call it", id="an MCP server's tool"),
        pytest.param(a_cron_after_the_yes, "Update issue", id="Cron after the Ask's yes"),
    ],
)
def test_safety_a_trigger_starts_runs_wherever_it_sits_and_whatever_links_into_it(
    shape: Callable[[], Doc], early: str
) -> None:
    """The Fable review of DG10, B1. n8n registers every trigger of a workflow that is on by its
    type, and a run it starts begins at that block, so what comes after it runs before any of
    our steps."""
    document = shape()
    found = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    assert ("runs_before_ours", early, True) in [
        (f.rule, f.block, f.runs_anyway) for f in found.stops
    ]
    assert ("runs_before_ours", early) in [
        (f.rule, f.block) for f in platform_stops(document, KEYS_MADE, PLATFORM)
    ]


@pytest.mark.parametrize(
    ("trigger", "system"),
    [
        ("n8n-nodes-base.jiraTrigger", "Jira"),
        ("n8n-nodes-base.githubTrigger", "Github"),
        ("n8n-nodes-base.emailReadImap", "Email (IMAP)"),
        ("n8n-nodes-base.figmaTrigger", "Figma"),
        ("n8n-nodes-base.someNewTrigger", "its system"),
    ],
)
def test_a_trigger_that_registers_something_in_another_system_is_on_the_writes_list(
    trigger: str, system: str
) -> None:
    """The Fable review of DG10, minor 3. A Jira Trigger adds a webhook in Jira when the
    workflow goes on, so the record names it as one of n8n's changes, never asked, with the
    system it registers itself in, by n8n's own name for the block (the team lead's call after
    the DG10 fix). A type the image doesn't serve is one too, deny by default."""
    document = link(
        with_trigger(release_check(), trigger, "On a change"), "On a change", "Read release"
    )
    assert WriteAsked("On a change", False, False, system) in asked_before_writes(document)


@pytest.mark.parametrize(
    "trigger",
    [WEBHOOK, "n8n-nodes-base.cron", "n8n-nodes-base.formTrigger", "n8n-nodes-base.manualTrigger"],
)
def test_a_trigger_that_only_keeps_time_or_waits_for_a_call_changes_nothing(trigger: str) -> None:
    document = link(with_trigger(release_check(), trigger, "Start"), "Start", "Read release")
    assert "Start" not in {w.block for w in asked_before_writes(document)}


def test_safety_an_ai_link_in_another_shape_is_unreadable_as_a_main_link_is() -> None:
    """The Fable review of DG10, minor 1. n8n reads a link list written as {"0": [...]} as it
    reads a list, so the checker must not read it as no link at all, which made the tool a start
    and its write unasked."""
    document = an_mcp_server_linked_into_with_a_tool()
    document["connections"]["Call it"]["ai_tool"] = {
        "0": [{"node": "Serve tools", "type": "ai_tool", "index": 0}]
    }
    [found] = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).findings
    assert (found.rule, found.stops, found.runs_anyway) == ("unreadable", True, True)
    assert [f.rule for f in platform_stops(document, KEYS_MADE, PLATFORM)] == ["unreadable"]


def test_safety_a_write_after_a_trigger_past_the_yes_is_not_asked() -> None:
    """The deploy record must not say an Approver is asked for n8n's write after Cron: Cron
    starts runs of its own, and those never pass the Ask."""
    assert WriteAsked("Update issue", False, False) in asked_before_writes(a_cron_after_the_yes())


def test_the_deploy_record_names_n8n_s_own_writes_beside_ours() -> None:
    """The DG4 safety review, minor 12: Deploy to live's page and the record name every write. n8n's
    own are deny by default: anything that isn't ours, a trigger, a data block or a named read."""
    document = release_check()
    with_block(document, "n8n-nodes-base.httpRequest", "Post it", "Compare", 4.2, {"url": FEED})
    with_block(document, "n8n-nodes-base.jira", "Update issue", "Create ticket", 1)
    node(document, "Update issue")["parameters"] = {"operation": "update"}
    with_block(document, "n8n-nodes-base.set", "Shape it", "Compare", 3.4)
    assert asked_before_writes(document) == (
        WriteAsked("Create ticket", True, True),
        WriteAsked("Post it", False, False),
        WriteAsked("Update issue", True, False),
    )
    notes = [(f.rule, f.block) for f in grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED).notes]
    assert notes == [("operation_off", "Post it"), ("operation_off", "Update issue")], (
        "two risk notes, and no note that n8n's write skips the step: the record says that"
    )


def test_a_write_some_paths_skip_the_step_for_says_so() -> None:
    some = link(release_check(), "Compare", "Create ticket")
    [note] = grade(some, ERROR_WORKFLOW, TEAM_ZONE).notes
    assert note.text == "“Create ticket”: some paths skip the Ask an Approver step."
    [note] = grade(gate_removed(), ERROR_WORKFLOW, TEAM_ZONE).notes
    assert note.text == "“Create ticket” makes its changes with no approval on each run."


def test_code_never_puts_an_approval_step_back_by_itself() -> None:
    """ADR 0061, section 6: the Planner lays its own step out and the Operator may remove it. No
    code adds one before a write that has none."""
    package = Path(platform_api.__file__).parent
    calls = [p for p in package.rglob("*.py") if "add_yes(" in p.read_text()]
    assert calls == []


def address_rules(block_type: str, version: float, parameters: dict[str, Any]) -> list[Any]:
    document = with_block(release_check(), block_type, "Call it", "Compare", version, parameters)
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    return [(f.rule, f.stops, f.runs_anyway) for f in graded.findings if "address" in f.rule]


STOPPED = [("platform_address", True, True)]
NOTED = [("address_by_expression", False, False)]


@pytest.mark.parametrize(
    "url",
    [
        "={{ “http://platform-api:8000/internal/v1/runs” }}",
        "={{ 'http://platform-' + 'api:8000/' }}",
        "=http://{{ “n8n” }}:5678/rest/workflows",
        "={{ `http://169.254.169.254/` }}",
        "={{ “http://” + 2130706433 + “/” }}",
        "={{ atob(“aHR0cDovL3BsYXRmb3JtLWFwaTo4MDAw”) }}",
        '={{ $json.path + "http://postgres:5432/" }}',
        "={{ $json.ok ? 'http://n8n:5678/' : $json.url }}",
        "={{ “http://platform\\x2dapi:8000/” }}",
        "={{ “http://platform\\u002dapi:8000/” }}",
        "=http://platform-api{{ $json.port }}/",
        "={{ $json.scheme }}//n8n:5678/",
        "={{ String.fromCharCode(104, 116, 116, 112) + $json.rest }}",
        "=https://api.example.com/items/{{ $json.id }}",
        "={{ $json.base }}/a",
        "=http://platform-api:8000/",
        '={{ $json["u" + "rl"] }}',
    ],
    ids=[
        "a-constant",
        "joined-literals",
        "a-literal-in-the-host",
        "a-template-literal",
        "a-number-joined-in",
        "worked-out-from-no-run-data",
        "a-platform-host-beside-run-data",
        "a-platform-host-in-a-choice",
        "an-escape-x",
        "an-escape-u",
        "a-host-glued-to-a-part",
        "a-part-glued-to-a-host",
        "built-beside-run-data",
        "a-path-from-run-data",
        "a-path-after-run-data",
        "an-expression-with-no-part",
        "a-key-built-from-literals",
    ],
)
def test_safety_an_address_expression_that_isn_t_one_plain_reference_stops(url: str) -> None:
    """The security review of DG10: working JavaScript out is a parser race, so the checker
    doesn't try. An address written as an expression runs only when it is one plain reference to
    earlier data, which the run's data picks. Any other stops, with words that say how to write
    it so the platform can check it."""
    document = with_block(
        release_check(), "n8n-nodes-base.httpRequest", "Call it", "Compare", 4.2, {"url": url}
    )
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, ALLOWED)
    [found] = [f for f in graded.findings if "address" in f.rule]
    assert (found.rule, found.stops, found.runs_anyway) == ("platform_address", True, True)
    assert "Write the address out, or take it whole from earlier data" in found.text


@pytest.mark.parametrize(
    "url",
    [
        "={{ $json.url }}",
        '={{ $json["url"] }}',
        "={{$json.link}}",
        '={{ $json.links["first"] }}',
        "={{ $('Read release').item.json.url }}",
        '={{ $node["Read release"].json.url }}',
        "={{ $input.item.json.url }}",
    ],
)
def test_an_address_that_is_one_plain_reference_to_earlier_data_is_a_risk_note(url: str) -> None:
    """The team lead's call: the run's data picks it, and DG-NET's door and n8n's SSRF protection
    judge it when it runs."""
    assert address_rules("n8n-nodes-base.httpRequest", 4.2, {"url": url}) == NOTED


@pytest.mark.parametrize(
    "next_url",
    [
        "={{ $response.body.next }}",
        "={{ $response.body.links.next }}",
        '={{ $response.headers["x-next-page"] }}',
        "={{ $response.headers.link }}",
    ],
)
def test_a_next_page_address_the_last_response_names_is_a_risk_note(next_url: str) -> None:
    """The team lead's call after the DG10 fix: HTTP Request's pagination takes the next page's
    address from the response it just had, as $json takes one from earlier data. The far server
    picks it, and DG-NET's door and n8n's SSRF protection judge it when it runs."""
    assert address_rules("n8n-nodes-base.httpRequest", 4.2, next_page(next_url)) == NOTED


@pytest.mark.parametrize(
    "next_url",
    [
        "={{ $response.body }}",
        "={{ $response.body.next + '/x' }}",
        "={{ $response.statusCode }}",
        "={{ $response.body.next }}{{ 'http://blocks-api:8001/' }}",
    ],
    ids=["the-whole-body", "joined", "not-body-or-headers", "a-second-expression"],
)
def test_safety_a_response_reference_that_isn_t_one_plain_reference_stops(next_url: str) -> None:
    assert address_rules("n8n-nodes-base.httpRequest", 4.2, next_page(next_url)) == STOPPED


def test_a_written_out_platform_address_stops() -> None:
    url = "http://platform-api:8000/internal/v1/runs"
    assert address_rules("n8n-nodes-base.httpRequest", 4.2, {"url": url}) == STOPPED


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        ("n8n-nodes-base.httpRequestTool", 4.2, {"url": "http://platform-api:8000/"}),
        ("n8n-nodes-base.rssFeedReadTool", 1.2, {"url": "http://n8n:5678/feed"}),
        ("n8n-nodes-base.graphql", 1.1, {"endpoint": "http://blocks-api:8001/graphql"}),
        ("n8n-nodes-base.someNewBlock", 1, {"url": "http://platform-api:8000/"}),
        ("n8n-nodes-base.someNewBlock", 1, {"options": {"baseUrl": "http://169.254.169.254/"}}),
        ("n8n-nodes-base.httpRequest", 4.2, {"url": FEED, "options": {"proxy": "http://n8n:5678"}}),
        ("n8n-nodes-base.code", 2, {"jsCode": "return fetch('http://platform-api:8000/x')"}),
    ],
    ids=[
        "http-request-tool",
        "rss-read-tool",
        "graphql",
        "an-unclassed-block-s-url",
        "an-unclassed-block-s-base-url",
        "http-request-s-proxy",
        "code-that-names-the-host",
    ],
)
def test_safety_any_block_n8n_loads_that_names_the_platform_s_address_stops(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """The security review of DG10 (MEDIUM, allow-list scope): deny by default. Where the class
    file names no address, every parameter that holds one is judged, and every string is read for
    one of the platform's hosts where a host stands."""
    assert address_rules(block_type, version, parameters) == STOPPED


def next_page(address: str) -> dict[str, Any]:
    pagination = {"paginationMode": "responseContainsNextURL", "nextURL": address}
    return {"url": FEED, "options": {"pagination": {"pagination": pagination}}}


NAMED_LIKE_AN_ADDRESS = [
    pytest.param("n8n-nodes-base.httpRequest", 4.2, next_page, id="nextURL"),
    pytest.param("n8n-nodes-base.rssFeedReadTrigger", 1, lambda a: {"feedUrl": a}, id="feedUrl"),
    pytest.param(
        "@n8n/n8n-nodes-langchain.mcpClientTool",
        1.2,
        lambda a: {"endpointUrl": a},
        id="endpointUrl",
    ),
    pytest.param(
        "@n8n/n8n-nodes-langchain.mcpClientTool", 1, lambda a: {"sseEndpoint": a}, id="sseEndpoint"
    ),
    pytest.param("n8n-nodes-base.elasticSecurity", 1, lambda a: {"apiUrl": a}, id="apiUrl"),
    pytest.param("n8n-nodes-base.bannerbear", 1, lambda a: {"webhookUrl": a}, id="webhookUrl"),
]


@pytest.mark.parametrize(("block_type", "version", "parameters"), NAMED_LIKE_AN_ADDRESS)
@pytest.mark.parametrize(
    ("address", "found"),
    [
        ("http://blocks-api:8001/x", STOPPED),
        ("={{ 'http://blocks' + '-api:8001/x' }}", STOPPED),
        ("={{ $json.next }}", NOTED),
        ("https://example.com/next", []),
    ],
    ids=["written-out", "joined", "one-plain-reference", "a-public-address"],
)
def test_safety_a_parameter_whose_name_holds_an_address_word_is_read_as_an_address(
    block_type: str,
    version: float,
    parameters: Callable[[str], dict[str, Any]],
    address: str,
    found: list[Any],
) -> None:
    """The Fable review of DG10, M1: a name with one of the words url, uri, endpoint, host,
    server, proxy or domain holds an address, as nextURL and feedUrl do. Written out it is
    checked, one plain reference is a risk note, and anything else stops."""
    assert address_rules(block_type, version, parameters(address)) == found


@pytest.mark.parametrize(
    "parameters",
    [
        {"host": 2130706433},
        {"url": 3232235521},
        {"options": {"endpoint": 2130706433.0}},
        {"contextUi": {"contextValue": {"ipAddress": 2130706433}}},
    ],
    ids=[
        "127.0.0.1-as-one-number",
        "192.168.0.1-as-one-number",
        "a-number-with-a-point",
        "under-the-word-address",
    ],
)
def test_safety_a_number_under_an_address_word_is_judged_never_skipped(
    parameters: dict[str, Any],
) -> None:
    """The security review of the DG10 fix (MEDIUM, fail-open): 2130706433 is 127.0.0.1 written
    as one number. Every number under a name that holds an address is judged as the address it
    reads as, and one that still can't be judged stops."""
    assert address_rules("n8n-nodes-base.someNewBlock", 1, parameters) == STOPPED


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        ("n8n-nodes-base.someNewBlock", 1, {"options": {"endpoint": True}}),
        ("n8n-nodes-base.someNewBlock", 1, {"url": False}),
        ("n8n-nodes-base.whatsApp", 1.1, {"additionalFields": {"previewUrl": True}}),
        ("n8n-nodes-base.googleDrive", 3, {"options": {"useDomainAdminAccess": True}}),
        (
            "n8n-nodes-base.zoom",
            1,
            {"additionalFields": {"settings": {"joinBeforeHost": True, "hostVideo": False}}},
        ),
    ],
    ids=["endpoint", "url", "previewUrl", "useDomainAdminAccess", "joinBeforeHost"],
)
def test_a_flag_is_never_an_address(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """The team lead's call after the DG10 fix: true and false name no place a block can call,
    so a flag under an address word, such as WhatsApp's previewUrl, is no address."""
    assert address_rules(block_type, version, parameters) == []


JOINED = "={{ $json.first + ' ' + $json.last }}"


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        ("n8n-nodes-base.harvest", 1, {"additionalFields": {"hourly_rate": JOINED}}),
        ("n8n-nodes-base.harvest", 1, {"additionalFields": {"default_hourly_rate": 3}}),
        ("n8n-nodes-base.awsElb", 1, {"additionalFields": {"securityGroups": JOINED}}),
        ("n8n-nodes-base.freshservice", 1, {"additionalFields": {"observers": JOINED}}),
        (
            "n8n-nodes-base.awsS3",
            2,
            {"additionalFields": {"serversideEncryptionCustomerAlgorithm": JOINED}},
        ),
        ("n8n-nodes-base.awsS3", 2, {"additionalFields": {"serverSideEncryption": "aws:kms"}}),
    ],
    ids=["hourly", "hourly-number", "security", "observer", "serverside", "serverSide-kms"],
)
def test_a_benign_word_that_holds_an_address_word_is_no_address(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """The team lead's call after the security review of the DG10 polish: the address words are
    matched anywhere in a name, and the catalogue's words that hold one but name no address are
    left out first: url in hourly, uri in security, server in observer and in serverside."""
    assert address_rules(block_type, version, parameters) == []


ATTACK = "={{ 'http://blocks' + '-api:8001/x' }}"


@pytest.mark.parametrize(
    "name",
    [
        "callbackurl",
        "hostname",
        "websiteurl",
        "ftpsiteurl",
        "subdomains",
        "allowedURLs",
        "alternativeHosts",
        "remote_server_list",
        "proxy_grpc",
        "URL",
        "securityUrl",
        "hourlyEndpoint",
        "observerHost",
        "serversideProxy",
    ],
)
def test_safety_a_name_that_holds_an_address_word_anywhere_is_an_address(name: str) -> None:
    """Deny by default (the security review of the DG10 polish): an address word counts wherever
    it sits in a name, in any case, so a name written as one lower-case word counts, and a benign
    word beside an address word leaves the address word in."""
    assert address_rules("n8n-nodes-base.someNewBlock", 1, {"options": {name: ATTACK}}) == STOPPED
    plain = {"options": {name: "={{ $json.next }}"}}
    assert address_rules("n8n-nodes-base.someNewBlock", 1, plain) == NOTED


@pytest.mark.parametrize(
    ("block_type", "version", "parameters"),
    [
        ("n8n-nodes-base.hubspot", 2.2, {"additionalFields": {"streetAddress": "12 Main St"}}),
        (
            "n8n-nodes-base.hubspot",
            2.2,
            {"additionalFields": {"streetAddress": "1 Main Street, Springfield"}},
        ),
        ("n8n-nodes-base.freshdesk", 1, {"additionalFields": {"address": "Springfield"}}),
        ("n8n-nodes-base.awsSes", 1, {"fromEmailAddress": "ops@example.com"}),
        (
            "n8n-nodes-base.microsoftDynamicsCrm",
            1,
            {"additionalFields": {"emailaddress1": "ops@example.com"}},
        ),
    ],
    ids=["a-street", "a-street-and-town", "a-town", "an-email", "an-email-in-dynamics"],
)
def test_a_written_street_or_email_address_passes(
    block_type: str, version: float, parameters: dict[str, Any]
) -> None:
    """The team lead's call after the DG10 fix: under the word address, a written value that is
    clearly free text, with a space or an @ in it, is a street or an email address, so it passes."""
    assert address_rules(block_type, version, parameters) == []


def test_an_email_address_in_a_block_the_class_file_describes_passes() -> None:
    assert address_rules("n8n-nodes-base.microsoftOutlook", 2, outlook_send("a@example.com")) == []


@pytest.mark.parametrize(
    ("value", "found"),
    [
        ("={{ $json.street + ', ' + $json.city }}", STOPPED),
        ("platform-api", STOPPED),
        ("blocks-api", STOPPED),
        ("n8n", STOPPED),
        (" postgres ", STOPPED),
        ("http://blocks-api:8001/x", STOPPED),
        ("http://ops@platform-api:8000/", STOPPED),
        (ATTACK, STOPPED),
        ("127.0.0.1", STOPPED),
        ("[::1]:8000", STOPPED),
        ("blocks-api:8001", STOPPED),
        (2130706433, STOPPED),
        ("={{ $json.street }}", NOTED),
        ("https://example.com/hook", []),
        ("example.com", []),
    ],
    ids=[
        "an-expression-that-isn-t-one-plain-reference",
        "a-single-label-platform-service",
        "blocks-api",
        "n8n",
        "postgres-with-spaces-round-it",
        "a-platform-url",
        "a-platform-url-with-an-at",
        "joined-with-a-scheme",
        "loopback",
        "ipv6-loopback-and-port",
        "a-service-and-port",
        "127.0.0.1-as-one-number",
        "one-plain-reference",
        "a-public-url",
        "a-public-host",
    ],
)
def test_safety_under_the_word_address_every_value_but_free_text_is_judged(
    value: str | int, found: list[Any]
) -> None:
    """The security review of the DG10 polish: under the word address, every expression is
    judged as any address is, and so is every written value but clear free text, a single word
    such as platform-api included. The platform's own stops, an expression that isn't one plain
    reference stops, and a public address passes. Outlook's send is a block the class file
    describes, so only the address rule reads it."""
    parameters = {"contextUi": {"contextValue": {"ipAddress": value}}}
    assert address_rules("n8n-nodes-base.hubspot", 1, parameters) == found
    street = {"additionalFields": {"address": value}}
    assert address_rules("n8n-nodes-base.freshdesk", 1, street) == found
    assert address_rules("n8n-nodes-base.microsoftOutlook", 2, outlook_send(value)) == found


def outlook_send(address: str | int) -> dict[str, Any]:
    emails = {"emailAddresses": {"values": [{"address": address}]}}
    return {"resource": "message", "operation": "send", "additionalFields": emails}


def test_the_class_file_names_the_address_of_each_block_known_to_call_one() -> None:
    assert NODE_CLASSES.addresses("n8n-nodes-base.httpRequestTool") == ("url",)
    assert NODE_CLASSES.addresses("n8n-nodes-base.rssFeedReadTool") == ("url",)
    assert NODE_CLASSES.addresses("n8n-nodes-base.graphql") == ("endpoint",)


def test_words_that_only_mention_a_platform_service_in_a_message_still_run() -> None:
    """A host stands after //, @ or a quote, or as a whole value: "the portal" in a sentence is
    not an address."""
    parameters = {"url": FEED, "options": {"queryParameters": "Open the portal from Teams"}}
    assert address_rules("n8n-nodes-base.httpRequest", 4.2, parameters) == []
