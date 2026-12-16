"""The Fix drafter (ADR 0055, PR 4, amended 12 Dec 2026): it reads the stopped version and proposes
changes to the blocks named, each a block, a path and a value, behind the coordinator's draft_fix
port. Code applies them. A recorded model plays the drafter, so no model is called. CI mounts
contracts/ into the test image, where it is /contracts."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from evals.fix import (
    FIX,
    STARTED,
    Clock,
    Fakes,
    RecordedCall,
    RecordedChat,
    RecordedTurn,
    prices,
    request_of,
)
from langchain_core.messages import HumanMessage, ToolMessage

from agent_runtime.catalogue import Catalogue, load
from agent_runtime.contract import (
    CauseFound,
    DrafterFacts,
    ModelAccess,
    WorkflowDraftRequest,
    WorkflowPlan,
)
from agent_runtime.fixing.coordinator import HandedBack, HandedIn, coordinating
from agent_runtime.fixing.drafter import (
    MOST_SENT_BACK,
    ModelFixDrafter,
    ProposedChanges,
    fix_ask,
    refine_ask,
)
from agent_runtime.fixing.ports import FixChange, FixDraftRequest, ScenarioResult
from agent_runtime.fixing.scope import MOST_VALUE_CHARACTERS
from agent_runtime.monitoring.masking import KEPT_KEY
from agent_runtime.workflow_drafter import TURN_TIMEOUT_SECONDS, check_plan
from agent_runtime.workflow_plan import ProposedPlan

CATALOGUE = Path(__file__).resolve().parents[2] / "contracts" / "n8n" / "catalogue.json"
FACTS = DrafterFacts(jira_projects=["MOCK"], repositories=["langchain-ai/langgraph"])
ACCESS = ModelAccess(
    style="anthropic", base_url="https://llm.example", model="claude-sonnet-5-5", api_key="unused"
)
READ = "Read new releases"
PROPOSE = "Propose a ticket"
YES = "Ask for a yes"
OLD_TITLE = "={{ 'New release ' + $json.tag_name }}"
NEW_TITLE = "={{ 'New release ' + $json.release.tag }}"
CASE = next(case for case in FIX.cases() if case.id == "fixable-a-field-that-moved")

type Json = dict[str, Any]


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return load(CATALOGUE)


def _block(name: str, node_type: str, version: float, **parameters: object) -> Json:
    parameters_text = json.dumps(parameters)
    return {"name": name, "type": node_type, "version": version, "parameters": parameters_text}


def _wire(source: str, target: str, exit_name: str = "main") -> Json:
    return {"from_block": source, "exit": exit_name, "to_block": target, "input": None}


def proposed(title: str = OLD_TITLE, add: list[Json] | None = None) -> Json:
    """The release check as the drafter submits it, the title reading the tag where it was."""
    return {
        "name": "LangGraph release check",
        "blocks": [
            _block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
            _block(READ, "CUSTOM.wabRead", 1, source="github_releases", place="<<repository>>"),
            _block(
                PROPOSE,
                "CUSTOM.wabProposeChange",
                1,
                action="jira.create_ticket",
                place="<<jira_project>>",
                title=title,
            ),
            _block(YES, "CUSTOM.wabAskForYes", 1),
            _block("Make the ticket", "CUSTOM.wabMakeApprovedChanges", 1),
            *(add or []),
        ],
        "wires": [
            _wire("Every Monday", READ),
            _wire(READ, PROPOSE),
            _wire(PROPOSE, YES),
            _wire(YES, "Make the ticket", "Yes"),
        ],
        "settings": [
            {"id": "run_time", "kind": "run_time", "label": "When it runs", "value": None},
            {
                "id": "repository",
                "kind": "repository",
                "label": "The repository",
                "value": "langchain-ai/langgraph",
            },
            {"id": "jira_project", "kind": "jira_project", "label": "The project", "value": None},
        ],
    }


@pytest.fixture(scope="module")
def stopped(catalogue: Catalogue) -> WorkflowPlan:
    """The version that ran, as the drafter planned it and code checked and marked it."""
    asked = WorkflowDraftRequest(
        words="Every Monday at 9am, check langchain-ai/langgraph and propose a ticket in MOCK.",
        facts=FACTS,
        model=ACCESS,
    )
    plan = check_plan(ProposedPlan.model_validate(proposed()), catalogue, asked)
    assert isinstance(plan, WorkflowPlan), plan
    assert {s.id: s.mark for s in plan.settings} == {
        "run_time": "filled",
        "repository": "filled",
        "jira_project": "filled",
    }
    return plan


def change(block: str, path: str, value: str) -> Json:
    return {"block": block, "path": path, "value": value}


def submits(*changes: Json) -> RecordedTurn:
    return RecordedTurn(
        calls=[RecordedCall(name="submit_changes", args={"changes": list(changes)})]
    )


NEW_TITLE_CHANGE = change(PROPOSE, "title", json.dumps(NEW_TITLE))


def asked_of(stopped: WorkflowPlan, round_: int = 1, of_a_draft: bool = False) -> FixDraftRequest:
    failed = (ScenarioResult(name="Two new releases", verdict="failed", step=PROPOSE, why="empty"),)
    return FixDraftRequest(
        stopped=stopped,
        cause=CauseFound(
            failed_part=[PROPOSE], system=None, failure_kind="changed_field", detail="tag_name"
        ),
        change_only=(PROPOSE,),
        failed=failed if round_ > 1 or of_a_draft else (),
        round=round_,
        of_a_draft=of_a_draft,
    )


def drafter(chat: RecordedChat, asked: list[float] | None = None) -> ModelFixDrafter:
    def chat_for(timeout: float) -> RecordedChat:
        if asked is not None:
            asked.append(timeout)
        return chat

    return ModelFixDrafter(chat_for, FACTS)


def test_it_returns_the_changes_the_model_proposed(stopped: WorkflowPlan):
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    found = drafter(chat).draft(asked_of(stopped), 100.0, lambda: 1.0)
    assert found == (FixChange(PROPOSE, "title", NEW_TITLE),)
    assert [t["function"]["name"] for t in chat.offered[0]] == ["submit_changes"]


def test_what_it_proposes_has_no_place_for_a_plan():
    """ADR 0055, amended 12 Dec 2026: a block, a path and a value, and nothing else, so no wire,
    setting, name, type or new block can be proposed."""
    schema = ProposedChanges.model_json_schema()
    assert set(schema["properties"]) == {"changes"}
    [change_shape] = schema["$defs"].values()
    assert set(change_shape["properties"]) == {"block", "path", "value"}
    assert change_shape["properties"]["value"]["type"] == "string"


def test_it_reads_the_stopped_version_the_blocks_their_paths_the_cause_and_the_failures(
    stopped: WorkflowPlan,
):
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    drafter(chat).draft(asked_of(stopped, 2), 100.0, lambda: 1.0)
    [first, *_] = chat.seen
    asked = first[-1]
    assert isinstance(asked, HumanMessage)
    assert asked.content == fix_ask(asked_of(stopped, 2), FACTS)
    text = str(asked.content)
    assert stopped.model_dump_json() in text
    assert f'{{"{PROPOSE}":["body","place","subject","title"]}}' in text
    assert '"failure_kind":"changed_field","detail":"tag_name"' in text
    assert '"name":"Two new releases","step":"Propose a ticket","why":"empty"' in text
    assert "The person's words" not in text


def test_it_reads_the_names_of_the_fields_each_read_passed_on(stopped: WorkflowPlan):
    asked = replace(asked_of(stopped), fields={"Get releases": ["name", "published_at"]})
    assert '{"Get releases":["name","published_at"]}' in fix_ask(asked, FACTS)
    assert "passed on" not in fix_ask(asked_of(stopped), FACTS), "nothing is said when none came"


def test_a_refinement_reads_the_draft_and_the_failures_with_no_cause(stopped: WorkflowPlan):
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    found = drafter(chat).draft(asked_of(stopped, of_a_draft=True), 100.0, lambda: 1.0)
    assert found == (FixChange(PROPOSE, "title", NEW_TITLE),)
    text = str(chat.seen[0][-1].content)
    assert text == refine_ask(asked_of(stopped, of_a_draft=True), FACTS)
    assert "changed_field" not in text and "Two new releases" in text


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("true", id="true where text was"),
        pytest.param("New release", id="text not written as JSON"),
        pytest.param('{"tag": 1}', id="an object"),
        pytest.param("NaN", id="a number n8n can't read"),
        pytest.param("1e999", id="a number too big to be finite"),
        pytest.param("-1e999", id="a number too small to be finite"),
        pytest.param(json.dumps("x" * (MOST_VALUE_CHARACTERS + 1)), id="a value too long"),
    ],
)
def test_a_value_that_doesnt_fit_goes_back_and_the_next_answer_is_used(
    stopped: WorkflowPlan, value: str
):
    """Walk of 12 Dec 2026: a comparison held the text "false", so true without quotes would
    be refused as one the platform can't check. It goes back to the model, as a catalogue
    problem did."""
    chat = RecordedChat(turns=[submits(change(PROPOSE, "title", value)), submits(NEW_TITLE_CHANGE)])
    found = drafter(chat).draft(asked_of(stopped), 100.0, lambda: 1.0)
    assert found == (FixChange(PROPOSE, "title", NEW_TITLE),)
    sent = chat.seen[1][-1]
    assert isinstance(sent, ToolMessage) and sent.status == "error"
    assert f"“{PROPOSE}” title" in str(sent.content)


def test_values_that_never_fit_are_not_in_the_catalogue(stopped: WorkflowPlan):
    wrong = submits(change(PROPOSE, "title", "true"))
    chat = RecordedChat(turns=[wrong] * (MOST_SENT_BACK + 2))
    assert drafter(chat).draft(asked_of(stopped), 100.0, lambda: 1.0) == "not_in_catalogue"
    assert len(chat.seen) == MOST_SENT_BACK + 1


def test_no_change_goes_back(stopped: WorkflowPlan):
    chat = RecordedChat(turns=[submits(), submits(NEW_TITLE_CHANGE)])
    found = drafter(chat).draft(asked_of(stopped), 100.0, lambda: 1.0)
    assert found == (FixChange(PROPOSE, "title", NEW_TITLE),)


def test_a_drafter_with_no_tool_call_gives_no_answer(stopped: WorkflowPlan):
    chat = RecordedChat(turns=[RecordedTurn(text="I can't.")])
    assert drafter(chat).draft(asked_of(stopped), 100.0, lambda: 1.0) == "no_answer"


def test_it_stops_before_a_turn_once_the_cost_cap_is_spent(stopped: WorkflowPlan):
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    assert drafter(chat).draft(asked_of(stopped), 100.0, lambda: 0.0) == "no_answer"
    assert chat.seen == []


def test_it_waits_for_the_model_no_longer_than_the_seconds_left(stopped: WorkflowPlan):
    timeouts: list[float] = []
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    drafter(chat, timeouts).draft(asked_of(stopped), 12.5, lambda: 1.0)
    late = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    assert drafter(late, timeouts).draft(asked_of(stopped), 0.0, lambda: 1.0) == "no_answer"
    assert timeouts == [12.5, 0.0]
    assert late.seen == []
    assert TURN_TIMEOUT_SECONDS > 12.5


def test_a_key_the_platform_kept_out_stays_where_it_stood(stopped: WorkflowPlan):
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "body": KEPT_KEY}})
        if b.name == PROPOSE
        else b
        for b in stopped.blocks
    ]
    kept = stopped.model_copy(update={"blocks": blocks})
    assert KEPT_KEY in fix_ask(asked_of(kept), FACTS)


def test_a_stopped_version_shaped_like_a_key_is_never_read(stopped: WorkflowPlan):
    key = "ghp_" + "Zq7" * 12
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "body": key}})
        if b.name == PROPOSE
        else b
        for b in stopped.blocks
    ]
    chat = RecordedChat(turns=[submits(NEW_TITLE_CHANGE)])
    leaked = asked_of(stopped.model_copy(update={"blocks": blocks}))
    assert drafter(chat).draft(leaked, 100.0, lambda: 1.0) == "no_answer"
    assert chat.seen == []


def plugged(stopped: WorkflowPlan, *turns: RecordedTurn):
    """The coordinator with the real Fix drafter and code's scope check, the other parts the
    eval's fakes, on the case where a field the workflow reads moved."""
    clock = Clock(STARTED)
    fakes = Fakes(CASE, clock)
    fakes.simulation.stopped = stopped
    drafted = RecordedChat(turns=list(turns))
    parts = fakes.parts()
    parts = type(parts)(**{**parts.__dict__, "drafter": drafter(drafted)})
    request = request_of(CASE).model_copy(update={"version": stopped})
    coordinated = RecordedChat(turns=list(CASE.replies), clock=clock)
    fixing = coordinating(request, lambda _t: coordinated, parts, prices(), clock)
    return fixing, fakes, drafted


def test_plugged_into_the_coordinator_a_field_that_moved_is_fixed_and_handed_in(
    stopped: WorkflowPlan,
):
    fixing, fakes, drafted = plugged(stopped, submits(NEW_TITLE_CHANGE))
    outcome = fixing.outcome
    assert isinstance(outcome, HandedIn), outcome
    assert fakes.revisions.stored == [outcome.plan]
    was = {b.name: b.parameters for b in stopped.blocks}
    now = {b.name: b.parameters for b in outcome.plan.blocks}
    assert now == {**was, PROPOSE: {**was[PROPOSE], "title": NEW_TITLE}}
    assert (outcome.plan.settings, outcome.plan.wires) == (stopped.settings, stopped.wires)
    assert [r.changed for r in outcome.rounds] == [(PROPOSE,)]
    assert fixing.cost.calls == len(CASE.replies) + len(drafted.seen)


def test_plugged_into_the_coordinator_a_change_to_a_setting_is_handed_back(
    stopped: WorkflowPlan,
):
    renamed = change(PROPOSE, "place", json.dumps("OPS"))
    fixing, fakes, _ = plugged(stopped, submits(NEW_TITLE_CHANGE, renamed))
    outcome = fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "widened"
    assert [r.widened_by for r in outcome.rounds] == ["changes_a_persons_setting"]
    assert fakes.revisions.stored == []
