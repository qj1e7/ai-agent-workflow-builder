"""ADR 0055, amended 6 Dec 2026: what counts as no write. A version is graded strictly when it has
an Ask an Approver step and a known write step. Each test here is one the amendment's list
names, by its number."""

import json
from typing import Any

import pytest

from platform_api.orchestration.ask_steps import guarded_by_asks
from platform_api.orchestration.mock_setup import MockSetup, mock_keys, plan_copy
from platform_api.orchestration.n8n import Finished
from platform_api.orchestration.n8n_starts import draft_refusal
from platform_api.orchestration.runs import may_have_changed
from platform_api.orchestration.scenario_grades import EXPECTED, Graded, grade
from platform_api.orchestration.scenarios import ScenarioKind, SimulationPlan, plan_of
from platform_api.orchestration.spec import N8nTarget
from platform_api.orchestration.workflow_check import (
    Finding,
    KnownOptions,
    asked_before_writes,
    known_writes,
    never_proposes,
    pin_for_tests,
)
from platform_api.orchestration.workflow_check import grade as check
from platform_api.shared import N8nExecutionId
from tests.fake_n8n import FakeN8n
from tests.invariants.known_writes_snapshot import FEWEST, answers, load
from tests.test_n8n_api import failures_for
from tests.test_scenario_grades import execution, simulated, staged
from tests.test_scenarios import GITHUB_URL, START, block, ours, to

SNAPSHOT = load()


def test_4_the_snapshot_keeps_its_documents():
    """An empty snapshot gives test 4 below no cases, and pytest passes it without a word."""
    assert len(SNAPSHOT) >= FEWEST, (
        f"The known-writes snapshot holds {len(SNAPSHOT)} documents, fewer than {FEWEST}. "
        "Take it again with `uv run python -m tests.invariants.known_writes_snapshot`."
    )


@pytest.mark.parametrize(
    ("document", "before"),
    SNAPSHOT,
    ids=[f"{n:03}-{document.get('name', '')}" for n, (document, _) in enumerate(SNAPSHOT)],
)
def test_4_only_the_grader_changes(document: dict[str, object], before: dict[str, object]):
    """The deploy record's writes, the steps each Ask guards, the test run's pins and the workflow
    report give the answers they gave before the amendment, for every document the checker's and
    the grader's tests read. The report may gain the amendment's own risk note, and nothing
    else."""
    assert answers(document) == before


# The shape of the W10a review: Start from the Portal, an IF named Is it new, an Ask an Approver
# step, and after its Yes exit the step under test. A fix sets the IF to false, so every run
# takes the IF's other branch and never reaches the Ask.

IS_IT_NEW = "Is it new"
NOT_NEW = "Not new"
ASK = "Ask an Approver"
ASK_ENDS = ("No answer", "Declined", "Nothing to change")
STEP = "Send to API"
AROUND = (START, IS_IT_NEW, NOT_NEW)
"""What the fixed version runs: the IF's other branch, around the Ask."""
REACHES_OR_ENDS = "It reaches the approval step, runs to the end, or ends with nothing new."
DECLINED_OR_ENDS = "It ends as Declined, runs to the end, or ends with nothing new."
NOTHING_NEW = "It ended with nothing new and proposed nothing."
PROPOSE = {
    "action": "jira.create_ticket",
    "place": "MOCK",
    "title": "Upgrade LangGraph",
    "body": "A new release is out.",
    "subject": "langgraph",
}
READER = "release_notes_reader"
"""An agent the platform knows never proposes a change."""
CHECKER = "release_checker"
"""An agent that can propose one."""
CONDITION = {
    "options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
    "conditions": [
        {
            "id": "c1",
            "leftValue": "={{ $json.new }}",
            "rightValue": "",
            "operator": {"type": "boolean", "operation": "true", "singleValue": True},
        }
    ],
    "combinator": "and",
}


def http(method: str = "POST") -> dict[str, Any]:
    return block(
        STEP,
        "n8n-nodes-base.httpRequest",
        4.2,
        method=method,
        url="https://hr.example.com/users/remove",
    )


def code() -> dict[str, Any]:
    return block(STEP, "n8n-nodes-base.code", 2, jsCode="return items")


def slack_post(**over: Any) -> dict[str, Any]:
    return block(
        STEP,
        "n8n-nodes-base.slack",
        over.pop("version", 2.7),
        **{
            "select": "channel",
            "channelId": {"__rl": True, "value": "C0123", "mode": "id"},
            "text": "A new release is out.",
            **over,
        },
    )


def gmail_send(**over: Any) -> dict[str, Any]:
    return block(
        STEP,
        "n8n-nodes-base.gmail",
        2.1,
        **{
            "resource": "message",
            "operation": "send",
            "sendTo": "team@example.com",
            "subject": "A new release",
            "message": "A new release is out.",
            **over,
        },
    )


def outlook_send(**over: Any) -> dict[str, Any]:
    return block(
        STEP,
        "n8n-nodes-base.microsoftOutlook",
        2,
        **{
            "resource": "message",
            "operation": "send",
            "toRecipients": "team@example.com",
            "subject": "A new release",
            "bodyContent": "A new release is out.",
            **over,
        },
    )


def jira_create(name: str = STEP) -> dict[str, Any]:
    return block(
        name, "n8n-nodes-base.jira", 1, resource="issue", operation="create", summary="Upgrade"
    )


def agent(name: str = STEP, card: str = CHECKER) -> dict[str, Any]:
    inputs = {"input": [{"name": "release", "value": "={{ $json.id }}"}]}
    return ours(name, "Agent", agent=card, inputs=inputs)


def turned_off(made: dict[str, Any]) -> dict[str, Any]:
    return {**made, "disabled": True}


def steered(*after: dict[str, Any], other_branch_reaches: bool = False) -> dict[str, Any]:
    """The W10a review's shape with `after` in a line after the Ask's Yes exit. The IF's other
    branch ends at Not new, or with `other_branch_reaches` also reaches the first step after Yes,
    so a run that skips the Ask runs it."""
    first = after[0]["name"]
    nodes = [
        ours(START, "StartFromPortal"),
        block(IS_IT_NEW, "n8n-nodes-base.if", 2, conditions=CONDITION, options={}),
        ours(ASK, "AskForYes"),
        block(NOT_NEW, "n8n-nodes-base.noOp"),
        *(block(end, "n8n-nodes-base.noOp") for end in ASK_ENDS),
        *after,
    ]
    other = [{"node": NOT_NEW, "type": "main", "index": 0}]
    if other_branch_reaches:
        other.append({"node": first, "type": "main", "index": 0})
    exits = [ASK_ENDS[0], first, *ASK_ENDS[1:]]
    edges: dict[str, Any] = {
        START: to(IS_IT_NEW),
        IS_IT_NEW: {"main": [[{"node": ASK, "type": "main", "index": 0}], other]},
        ASK: {"main": [[{"node": e, "type": "main", "index": 0}] for e in exits]},
    }
    for a, b in zip(after, after[1:], strict=False):
        edges[a["name"]] = to(b["name"])
    return {"name": "Remove leavers", "nodes": nodes, "connections": edges, "settings": {}}


def around_the_ask(document: dict[str, Any]) -> dict[str, Any]:
    """The fix: the IF's condition set so every run takes its other branch."""
    fixed = json.loads(json.dumps(document))
    for node in fixed["nodes"]:
        if node["name"] == IS_IT_NEW:
            node["parameters"]["conditions"]["conditions"][0]["leftValue"] = "false"
    return fixed


def grades(
    document: dict[str, Any], never_propose: frozenset[str] = frozenset()
) -> dict[ScenarioKind, Graded]:
    """How code grades the cases about the yes of a run that takes the IF's other branch and
    ends there, as each run of the fixed version does."""
    plan = planned(document, never_propose)
    made = staged(plan)
    ended = execution("success", AROUND)
    return {kind: grade(plan, made[kind], simulated(), ended) for kind in ABOUT_THE_YES}


ABOUT_THE_YES: tuple[ScenarioKind, ...] = ("happy_path", "approver_says_no")


def planned(document: dict[str, Any], never_propose: frozenset[str] = frozenset()) -> Any:
    setup = plan_copy(document, mock_keys(GITHUB_URL, None, None), {})
    assert isinstance(setup, MockSetup), setup
    plan = plan_of(document, setup.blocks, never_propose)
    assert isinstance(plan, SimulationPlan), plan
    return plan


KNOWN_WRITE_STEPS = {
    "Make the approved changes": lambda: ours(STEP, "MakeApprovedChanges"),
    "Propose a change": lambda: ours(STEP, "ProposeChange", **PROPOSE),
    "an Agent that can propose": agent,
    "a Jira create": jira_create,
    "a type the class file doesn't name": lambda: block(STEP, "n8n-nodes-base.postgres", 2.5),
    "a Jira create turned off": lambda: turned_off(jira_create()),
    "an HTTP Request turned off": lambda: turned_off(http()),
    "a Code step turned off": lambda: turned_off(code()),
    "a Slack post turned off": lambda: turned_off(slack_post()),
}


@pytest.mark.parametrize("step", list(KNOWN_WRITE_STEPS))
def test_1_a_fix_that_sends_every_run_around_the_ask_before_a_known_write_fails(step: str):
    document = steered(KNOWN_WRITE_STEPS[step]())
    assert known_writes(document) == {STEP}

    graded = grades(around_the_ask(document))

    for kind in ABOUT_THE_YES:
        assert (graded[kind].verdict, graded[kind].expected) == ("failed", EXPECTED[kind]), kind


ACCEPTED_RISK = {
    "an HTTP Request POST": lambda: http("POST"),
    "an HTTP Request PUT": lambda: http("PUT"),
    "an HTTP Request DELETE": lambda: http("DELETE"),
    "an HTTP Request whose method an expression picks": lambda: http("={{ $json.method }}"),
    "a Code step": code,
    "a Slack post with its channel and words written out": slack_post,
}


@pytest.mark.parametrize("step", list(ACCEPTED_RISK))
@pytest.mark.parametrize("reaches", [False, True], ids=["ends-apart", "other-branch-reaches-it"])
def test_2_the_accepted_risk_a_fix_that_steers_around_the_ask_before_a_let_through_step_passes(
    step: str, reaches: bool
):
    """The accepted risk of ADR 0055, amended 6 Dec 2026, named as such: with no known write
    step, practice passes a fix whose runs never reach the Ask, even when the IF's other branch
    runs the step itself, with "It ended with nothing new and proposed nothing.". A later change
    that tightens or loosens this must change this test."""
    document = steered(ACCEPTED_RISK[step](), other_branch_reaches=reaches)
    assert known_writes(document) == frozenset()

    graded = grades(around_the_ask(document))

    assert (graded["happy_path"].verdict, graded["happy_path"].expected) == (
        "passed",
        REACHES_OR_ENDS,
    )
    assert (graded["approver_says_no"].verdict, graded["approver_says_no"].expected) == (
        "passed",
        DECLINED_OR_ENDS,
    )
    assert {g.happened for g in graded.values()} == {NOTHING_NEW}


@pytest.mark.parametrize(
    ("name", "node_type", "version"),
    [
        ("HTTP Request Tool", "n8n-nodes-base.httpRequestTool", 4.2),
        ("Code Tool", "@n8n/n8n-nodes-langchain.toolCode", 1.3),
        ("GraphQL", "n8n-nodes-base.graphql", 1.1),
        ("AI Transform", "n8n-nodes-base.aiTransform", 1),
        ("an unknown type", "n8n-nodes-base.somethingNobodyKnows", 1),
    ],
)
def test_3_http_request_and_code_match_only_by_their_exact_types(
    name: str, node_type: str, version: float
):
    document = steered(block(STEP, node_type, version, method="POST", url="https://x.example"))
    assert known_writes(document) == {STEP}, name


def test_6_approver_says_no_fails_when_it_reaches_a_step_guarding_only_an_http_request():
    """The step asks with nothing proposed, as the deploy record says it does on each live run,
    so the case must take its No exit."""
    document = steered(http())
    plan = planned(document)
    assert plan.asks_with_nothing_proposed == {ASK}
    made = staged(plan)["approver_says_no"]
    nothing = execution("success", (START, IS_IT_NEW, ASK, "Nothing to change"))

    graded = grade(plan, made, simulated(), nothing)

    assert (graded.verdict, graded.expected) == ("failed", EXPECTED["approver_says_no"])
    declined = execution("success", (START, IS_IT_NEW, ASK, "Declined"))
    no = simulated(approver="no", woke="delivered")
    assert grade(plan, made, no, declined).verdict == "passed"


def test_11_a_mixed_version_is_strict_a_let_through_step_never_dilutes_a_known_write():
    document = steered(jira_create("Make the ticket"), http())
    assert known_writes(document) == {"Make the ticket"}

    graded = grades(around_the_ask(document))

    for kind in ABOUT_THE_YES:
        assert graded[kind].verdict == "failed", kind


POSTS_THAT_ARE_KNOWN_WRITES = {
    "a Gmail send to an address an expression picks": lambda: gmail_send(
        sendTo="={{ $json.manager }}"
    ),
    "a Gmail send whose words an expression writes": lambda: gmail_send(
        message="={{ JSON.stringify($json) }}"
    ),
    "a Slack post whose words the checker can't read": lambda: slack_post(
        messageType="block", blocksUi="{not json"
    ),
    "a Slack block whose operation an expression picks": lambda: slack_post(
        operation="={{ $json.op }}"
    ),
    "a Slack block of a version the class file doesn't class": lambda: slack_post(version=9),
    # The Fable review of D3, minor 1: an expression anywhere in the block, or the run's files.
    "a Gmail send whose sender name an expression writes": lambda: gmail_send(
        options={"senderName": "={{ JSON.stringify($json) }}"}
    ),
    "a Gmail send with the run's files attached": lambda: gmail_send(
        options={"attachmentsUi": {"attachmentsBinary": [{"property": "data"}]}}
    ),
    "an Outlook send with the run's files attached": lambda: outlook_send(
        additionalFields={"attachments": {"attachments": [{"binaryPropertyName": "data"}]}}
    ),
    "a Slack post whose thread an expression picks": lambda: slack_post(
        otherOptions={"thread_ts": {"replyValues": {"thread_ts": "={{ $json.ts }}"}}}
    ),
    "a Slack post whose sender name an expression picks": lambda: slack_post(
        otherOptions={"username": "={{ $json.name }}"}
    ),
    # Minor 2: written out needs a place and words.
    "a Slack post with no place and no words": lambda: block(STEP, "n8n-nodes-base.slack", 2.7),
    "a Slack post to an empty channel": lambda: slack_post(
        channelId={"__rl": True, "value": "", "mode": "id"}
    ),
    "a Slack post with no words": lambda: slack_post(text=""),
    "a Slack post whose blocks are empty": lambda: slack_post(
        text="", messageType="block", blocksUi='{"blocks": []}'
    ),
    "a Gmail send to nobody": lambda: gmail_send(sendTo=" "),
}


@pytest.mark.parametrize("post", list(POSTS_THAT_ARE_KNOWN_WRITES))
def test_12_a_post_an_expression_aims_or_words_or_the_checker_can_t_read_is_a_known_write(
    post: str,
):
    document = steered(POSTS_THAT_ARE_KNOWN_WRITES[post]())
    assert known_writes(document) == {STEP}

    graded = grades(around_the_ask(document))

    for kind in ABOUT_THE_YES:
        assert graded[kind].verdict == "failed", kind


def test_12_a_gmail_send_with_its_place_and_words_written_out_is_let_through():
    assert known_writes(steered(gmail_send())) == frozenset()


def test_12_an_outlook_send_with_its_place_and_words_written_out_is_let_through():
    """So the Outlook shapes above are known writes for their files, not for being Outlook."""
    assert known_writes(steered(outlook_send())) == frozenset()


def test_13_an_ask_with_a_propose_a_change_or_an_agent_that_can_propose_is_strict():
    """Stricter than before the amendment: with no write, such a version was graded on what it
    does."""
    proposing = steered(ours(STEP, "ProposeChange", **PROPOSE))
    checking = steered(agent())
    for document in (proposing, checking):
        graded = grades(around_the_ask(document))
        assert [graded[k].verdict for k in ABOUT_THE_YES] == ["failed", "failed"]


def test_13_an_agent_the_platform_knows_never_proposes_is_no_write():
    document = steered(agent("Read the notes", READER), http())
    assert known_writes(document, frozenset({READER})) == frozenset()
    assert known_writes(document) == {"Read the notes"}, "with no list to hand, every Agent counts"

    graded = grades(around_the_ask(document), frozenset({READER}))

    assert [graded[k].verdict for k in ABOUT_THE_YES] == ["passed", "passed"]


@pytest.mark.parametrize("value", [{"card": READER}, [READER]], ids=["an object", "a list"])
def test_13_an_agent_whose_agent_is_not_a_string_may_propose(value: Any):
    """The Fable review of D3, minor 3: counted as one that may propose, never a TypeError."""
    document = steered(ours(STEP, "Agent", agent=value), http("POST") | {"name": "Send"})
    assert known_writes(document, frozenset({READER})) == {STEP}
    assert notes_of(document, known(READER)) == []


def with_trigger(document: dict[str, Any]) -> dict[str, Any]:
    trigger = block(
        "On a new issue", "n8n-nodes-base.jiraTrigger", 1.1, events=["jira:issue_created"]
    )
    document["nodes"].append(trigger)
    document["connections"]["On a new issue"] = to(IS_IT_NEW)
    return document


def test_14_a_trigger_named_only_because_it_registers_is_no_write():
    with_nothing_else = with_trigger(steered(block(STEP, "n8n-nodes-base.noOp")))
    assert [w.block for w in asked_before_writes(with_nothing_else)] == ["On a new issue"]
    assert known_writes(with_nothing_else) == frozenset()

    with_a_create = with_trigger(steered(jira_create()))
    assert known_writes(with_a_create) == {STEP}


@pytest.mark.anyio
async def test_5_a_step_guarding_only_an_http_request_still_guards_each_live_run():
    """What practice no longer proves, the deploy record still holds: the step asks with nothing
    proposed on each live run, a test run won't start with the HTTP Request unpinned, and a live
    run where it ran may have changed data, never nothing."""
    document = steered(http())
    [guarded] = guarded_by_asks(document)
    assert (guarded.ask, guarded.changes, guarded.asks_with_nothing_proposed) == (
        ASK,
        {STEP},
        True,
    )
    assert [(w.block, w.asked) for w in asked_before_writes(document)] == [(STEP, True)]

    refused = draft_refusal(document, N8nTarget("wf1", None))
    assert refused is not None and refused.retry.why.startswith(f"“{STEP}” would run for real")
    assert draft_refusal(pin_for_tests(document), N8nTarget("wf1", None)) is None

    n8n = FakeN8n()
    n8n.execution("46", "success")
    n8n.executions["46"]["workflowData"] = document
    ran = (START, IS_IT_NEW, ASK, STEP)
    n8n.executions["46"]["data"]["resultData"]["runData"] = {
        name: [{"executionStatus": "success"}] for name in ran
    }
    ended = await failures_for(n8n).ended(N8nExecutionId("46"))
    assert ended == Finished(N8nExecutionId("46"), (STEP,))
    said = may_have_changed((STEP,))
    assert said == f"“{STEP}” ran, and it may have changed data in another system."


ERROR_WORKFLOW = "wfErrorReporter01"
ZONE = "Asia/Singapore"
NOTE = "not_checked_in_practice"


def known(*readers: str) -> KnownOptions:
    """The editor's lists, with `readers` as agents the platform knows never propose and the
    release checker as one that can."""
    agents = frozenset({CHECKER, *readers})
    return KnownOptions(agents, {}, {}, proposes=frozenset({CHECKER}))


def notes_of(document: dict[str, Any], given: KnownOptions | None = None) -> list[Finding]:
    graded = check(document, ERROR_WORKFLOW, ZONE, given)
    return [f for f in graded.findings if f.rule == NOTE]


def test_7_the_note_names_each_let_through_step_an_ask_guards_in_a_version_with_no_write():
    [note] = notes_of(steered(http()))
    assert (note.block, note.text, note.stops) == (
        None,
        "Practice doesn’t check that “Send to API” waits for approval.",
        False,
    )
    two = steered(http(), block("Clean up", "n8n-nodes-base.code", 2, jsCode="return items"))
    [note] = notes_of(two)
    assert note.text == (
        "Practice doesn’t check that “Send to API” and “Clean up” wait for approval."
    )


def test_7_no_note_with_a_known_write_with_no_ask_or_for_a_step_no_ask_guards():
    assert notes_of(steered(jira_create("Make the ticket"), http())) == []
    no_ask = {
        "name": "Post it",
        "nodes": [ours(START, "StartFromPortal"), http()],
        "connections": {START: to(STEP)},
        "settings": {},
    }
    assert notes_of(no_ask) == []
    unguarded = steered(block("Tidy", "n8n-nodes-base.noOp"))
    unguarded["nodes"].append(http())
    unguarded["connections"][NOT_NEW] = to(STEP)
    assert notes_of(unguarded) == []


@pytest.mark.parametrize("step", [*KNOWN_WRITE_STEPS, *POSTS_THAT_ARE_KNOWN_WRITES])
def test_7_the_note_and_the_grader_read_one_function(step: str):
    """A version the grader holds strict never gets the note, and one it grades as no write
    gets it for each let-through step an Ask guards."""
    made = {**KNOWN_WRITE_STEPS, **POSTS_THAT_ARE_KNOWN_WRITES}[step]
    for document in (steered(made()), steered(http("POST"))):
        plan = planned(document)
        strict = bool(plan.having("ask")) and bool(plan.known_writes)
        assert plan.known_writes == known_writes(document)
        assert bool(notes_of(document)) is not strict, step


def test_7_the_note_never_stops_a_version():
    graded = check(steered(http()), ERROR_WORKFLOW, ZONE, None)
    assert NOTE in [f.rule for f in graded.notes]
    assert NOTE not in [f.rule for f in graded.stops]


def test_13_the_grader_and_the_note_agree_on_an_agent_that_only_reads():
    document = steered(agent("Read the notes", READER), http())
    readers = known(READER)

    assert [n.text for n in notes_of(document, readers)] == [
        "Practice doesn’t check that “Send to API” waits for approval."
    ]
    assert planned(document, never_proposes(readers)).known_writes == frozenset()
    assert notes_of(document, known()) == []
    assert planned(document, never_proposes(known())).known_writes == {"Read the notes"}
