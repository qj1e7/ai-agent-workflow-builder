"""C05 for a drafted workflow: "Make it 10 am instead." asked of a draft set to Monday at 9 am
moves only the hour it runs at. With `PLANNER_TASK_STATE` on, code makes that change with no
model, and anything more goes to the drafter as before."""

import json
from typing import Any

import pytest

from agent_runtime.catalogue import Catalogue, load
from agent_runtime.contract import (
    ModelAccess,
    PlanBlock,
    WorkflowDrafted,
    WorkflowDraftRequest,
    WorkflowPlan,
    workflow_draft_result_adapter,
)
from agent_runtime.run_time_edit import run_time_edit
from agent_runtime.workflow_drafter import draft_workflow
from tests.test_workflow_drafter import (
    CATALOGUE,
    GOOD,
    STREAM,
    WORDS,
    app,
    request,
    scripted,
    submit,
)

TEN = "Make it 10 am instead."


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return load(CATALOGUE)


@pytest.fixture(scope="module")
def monday_at_9(catalogue: Catalogue) -> WorkflowPlan:
    """The draft as it stands: the drafter's plan for every Monday at 9am."""
    first = draft_workflow(request(WORDS), lambda _: scripted(submit(GOOD, 1)), catalogue)
    assert isinstance(first, WorkflowDrafted)
    run_time = next(s for s in first.plan.settings if s.kind == "run_time")
    assert (run_time.value, run_time.mark) == ("monday 09:00", "filled")
    return first.plan


def asked(words: str, current: WorkflowPlan | None) -> WorkflowDraftRequest:
    return request(words).model_copy(update={"current": current})


def run_time_of(plan: WorkflowPlan) -> tuple[str | None, str]:
    found = next(s for s in plan.settings if s.kind == "run_time")
    return found.value, found.mark


@pytest.mark.parametrize(
    "words",
    [
        TEN,
        "Make it 10am",
        "At 10:00 instead",
        "Run it at 10 am.",
        "No, 10 am. Keep everything else.",
    ],
)
def test_words_that_only_move_the_hour_change_only_the_run_time(
    catalogue: Catalogue, monday_at_9: WorkflowPlan, words: str
):
    edited = run_time_edit(asked(words, monday_at_9), catalogue)

    assert edited is not None
    assert (edited.turns, edited.sent_back, edited.catalogue) == (0, [], catalogue.image)
    assert run_time_of(edited.plan) == ("monday 10:00", "filled")
    others = [s for s in edited.plan.settings if s.kind != "run_time"]
    assert others == [s for s in monday_at_9.settings if s.kind != "run_time"]
    assert (edited.plan.name, edited.plan.blocks, edited.plan.wires) == (
        monday_at_9.name,
        monday_at_9.blocks,
        monday_at_9.wires,
    )


@pytest.mark.parametrize(
    "words",
    [
        # More than the hour, or another day: the drafter renames and rewires what it must.
        "Make it 10 am and only bugs",
        "Make it 10 am and call it Weekly review",
        "Make it Tuesdays at 10 am",
        "Make it 10 am Singapore time",
        "Make it every day at 10 am",
        # A bare hour might be morning or evening, and a day alone moves no hour.
        "Make it 10 instead",
        "Make it Tuesdays",
        # Not a change of when it runs at all.
        "Post to the team in OPS instead",
        "Who would approve this?",
    ],
)
def test_anything_more_or_other_goes_to_the_drafter(
    catalogue: Catalogue, monday_at_9: WorkflowPlan, words: str
):
    assert run_time_edit(asked(words, monday_at_9), catalogue) is None


def test_a_first_draft_or_two_run_times_go_to_the_drafter(
    catalogue: Catalogue, monday_at_9: WorkflowPlan
):
    run_time = next(s for s in monday_at_9.settings if s.kind == "run_time")
    twice = monday_at_9.model_copy(
        update={
            "settings": [
                *monday_at_9.settings,
                run_time.model_copy(update={"id": "run_time_2", "value": "friday 09:00"}),
            ]
        }
    )

    assert run_time_edit(asked(TEN, None), catalogue) is None
    assert run_time_edit(asked(TEN, twice), catalogue) is None


@pytest.mark.parametrize(
    ("value", "mark"),
    [("every other friday", "filled"), (None, "needed")],
    ids=["words_code_couldn_t_read", "not_given"],
)
def test_a_run_time_code_can_t_read_goes_to_the_drafter(
    catalogue: Catalogue, monday_at_9: WorkflowPlan, value: str | None, mark: str
):
    unread = monday_at_9.model_copy(
        update={
            "settings": [
                s.model_copy(update={"value": value, "mark": mark}) if s.kind == "run_time" else s
                for s in monday_at_9.settings
            ]
        }
    )

    assert run_time_edit(asked(TEN, unread), catalogue) is None


def test_a_run_time_waiting_for_its_time_gets_the_one_the_words_give(
    catalogue: Catalogue, monday_at_9: WorkflowPlan
):
    """A run time still needed keeps the day the first words named, so "Make it 10 am" fills
    it on that day."""
    waiting = monday_at_9.model_copy(
        update={
            "settings": [
                s.model_copy(update={"value": "monday", "mark": "needed"})
                if s.kind == "run_time"
                else s
                for s in monday_at_9.settings
            ]
        }
    )

    edited = run_time_edit(asked(TEN, waiting), catalogue)

    assert edited is not None and run_time_of(edited.plan) == ("monday 10:00", "filled")


def test_a_plan_the_catalogue_no_longer_passes_goes_to_the_drafter(
    catalogue: Catalogue, monday_at_9: WorkflowPlan
):
    gone = PlanBlock(name="Gone", type="n8n-nodes-base.notInTheCatalogue", version=1, parameters={})
    stale = monday_at_9.model_copy(update={"blocks": [*monday_at_9.blocks, gone]})

    assert run_time_edit(asked(TEN, stale), catalogue) is None


def body_of(words: str, current: WorkflowPlan) -> dict[str, Any]:
    return json.loads(asked(words, current).model_dump_json())


@pytest.mark.parametrize("settings", [{}, {"PLANNER_TASK_STATE": "on"}])
def test_the_route_needs_no_model_by_default_or_with_memory_on(
    monday_at_9: WorkflowPlan, settings: dict[str, str]
):
    models: list[ModelAccess] = []
    client = app(scripted(), {"N8N_CATALOGUE": str(CATALOGUE), **settings}, models)

    answer = client.post("/v1/workflows/draft", json=body_of(TEN, monday_at_9))

    assert answer.status_code == 200
    result = workflow_draft_result_adapter.validate_python(answer.json())
    assert isinstance(result, WorkflowDrafted) and result.turns == 0
    assert run_time_of(result.plan) == ("monday 10:00", "filled")
    assert models == [], "no model was asked"


def test_with_the_task_state_off_the_drafter_answers_as_before(monday_at_9: WorkflowPlan):
    models: list[ModelAccess] = []
    chat = scripted(submit(GOOD, 1))
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE), "PLANNER_TASK_STATE": "off"}, models)

    answer = client.post("/v1/workflows/draft", json=body_of(TEN, monday_at_9))

    result = workflow_draft_result_adapter.validate_python(answer.json())
    assert isinstance(result, WorkflowDrafted) and result.turns == 1
    assert len(models) == 1 and TEN in str(chat.calls[0][1].content)
    # The run time is code's reading of the words on the drafter's way too.
    assert run_time_of(result.plan) == ("monday 10:00", "filled")


def test_a_streamed_time_edit_checks_the_plan_without_model_calls_or_search(
    monday_at_9: WorkflowPlan,
):
    models: list[ModelAccess] = []
    client = app(scripted(), {"N8N_CATALOGUE": str(CATALOGUE)}, models)
    response = client.post("/v1/workflows/draft", json=body_of(TEN, monday_at_9), headers=STREAM)
    *stages, final = [json.loads(line) for line in response.iter_lines()]
    assert stages == [{"stage": "reading_request"}, {"stage": "checking_plan"}]
    assert final["calls"] is None and models == []
    result = workflow_draft_result_adapter.validate_python(final["result"])
    assert isinstance(result, WorkflowDrafted) and result.turns == 0
    assert run_time_of(result.plan) == ("monday 10:00", "filled")


def test_with_the_task_state_on_more_than_the_hour_still_goes_to_the_drafter(
    monday_at_9: WorkflowPlan,
):
    models: list[ModelAccess] = []
    client = app(
        scripted(submit(GOOD, 1)),
        {"N8N_CATALOGUE": str(CATALOGUE), "PLANNER_TASK_STATE": "on"},
        models,
    )

    answer = client.post(
        "/v1/workflows/draft", json=body_of("Make it Tuesdays at 10 am", monday_at_9)
    )

    result = workflow_draft_result_adapter.validate_python(answer.json())
    assert isinstance(result, WorkflowDrafted) and result.turns == 1
    assert len(models) == 1
