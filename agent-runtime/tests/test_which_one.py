"""Code's answer to "Change the other one." and "The second one." (C06): the workflows to pick
from with their stable ids, and a pick bound by id, never by where the facts list a workflow."""

import re
import time

import pytest

from agent_runtime.answers import which_one_first
from agent_runtime.contract import (
    AnswerRequest,
    FreeReplyAnswer,
    PlannerFacts,
    PreviousTurn,
    WorkflowFact,
)
from agent_runtime.contracts import answer_request
from agent_runtime.which_one import GONE, OTHER_ONE, PICK, TYPE_ITS_NAME, WHICH, which_one


def workflow(id: str | None, name: str) -> WorkflowFact:
    return WorkflowFact(id=id, name=name, state="draft", last_run=None, last_run_at=None)


KAN = workflow("uc_kan", "Weekly KAN bug list")
OPS = workflow("uc_ops", "Weekly OPS bug list")
SHOWN = PreviousTurn(
    request="Change the other one.",
    answer=WHICH,
    kind="reply_clarify",
    offered=["uc_kan", "uc_ops"],
)


def request(
    task: str, workflows: list[WorkflowFact], previous: PreviousTurn | None = None
) -> AnswerRequest:
    return AnswerRequest(
        task=task,
        model=answer_request().model,
        facts=PlannerFacts(workflows=workflows),
        previous=previous,
    )


def reply(
    task: str, workflows: list[WorkflowFact], previous: PreviousTurn | None = None
) -> FreeReplyAnswer:
    answered = which_one(request(task, workflows, previous))
    assert isinstance(answered, FreeReplyAnswer), answered
    return answered


@pytest.mark.parametrize(
    "task",
    ["Change the other one.", "change the other draft", "OK, edit the other one please!"],
)
def test_the_other_one_lists_each_workflow_to_tap_with_its_stable_id(task: str):
    answer = reply(task, [KAN, OPS])
    assert (answer.form, answer.text, answer.choices, answer.offered) == (
        "clarify",
        WHICH,
        [KAN.name, OPS.name],
        ["uc_kan", "uc_ops"],
    )
    assert [a.name for a in answer.about] == [KAN.name, OPS.name]


def test_after_a_clarifying_question_the_names_are_in_the_words_and_nothing_to_tap():
    asked = PreviousTurn(request="Make it 10 am", kind="reply_clarify")
    answer = reply("Change the other one.", [KAN, OPS], asked)
    assert answer.form == "answer" and answer.choices == []
    assert answer.text == (
        f"Which workflow do you mean: {KAN.name} or {OPS.name}? Type its name and what to change."
    )
    assert answer.offered == ["uc_kan", "uc_ops"]


@pytest.mark.parametrize(
    "workflows",
    [
        [KAN],
        [workflow(f"uc_{n}", f"Check {n}") for n in range(5)],
        [KAN, workflow("uc_long", "A weekly list of every bug the KAN board still has open")],
    ],
    ids=["one", "five", "too_long_to_tap"],
)
def test_too_few_or_too_many_to_tap_asks_for_the_name_and_guesses_none(
    workflows: list[WorkflowFact],
):
    answer = reply("Change the other one.", workflows)
    assert (answer.form, answer.text, answer.offered) == ("answer", TYPE_ITS_NAME, [])


def test_workflows_with_no_stable_id_are_left_to_the_reading():
    unnamed = [workflow(None, KAN.name), workflow(None, OPS.name)]
    assert which_one(request("Change the other one.", unnamed)) is None


@pytest.mark.parametrize(
    "task",
    [
        "Change the other one to run at 10",
        "the other one",
        "Pause the other one.",
        "What is the other one?",
    ],
)
def test_more_than_the_reference_is_not_this_rule(task: str):
    assert which_one(request(task, [KAN, OPS])) is None


@pytest.mark.parametrize(
    "task", ["The second one.", "second", "the 2nd one please", "Option 2", "no, the last one"]
)
def test_a_pick_binds_to_the_id_shown_at_that_place_whatever_order_the_facts_have_now(task: str):
    answer = reply(task, [OPS, KAN], SHOWN)
    assert answer.text == f"You mean {OPS.name}. What should change in it?"
    assert [a.name for a in answer.about] == [OPS.name]
    assert KAN.name not in answer.model_dump_json()


def test_a_tapped_choice_binds_by_the_name_of_an_offered_workflow():
    answer = reply("Weekly KAN bug list", [OPS, KAN], SHOWN)
    assert answer.text == f"You mean {KAN.name}. What should change in it?"


def test_a_pick_of_a_workflow_no_longer_in_the_facts_binds_to_nothing():
    assert reply("The second one.", [KAN], SHOWN).text == GONE


def test_a_forged_id_binds_to_nothing():
    forged = SHOWN.model_copy(update={"offered": ["uc_kan", "uc_someone_elses"]})
    assert reply("The second one.", [KAN, OPS], forged).text == GONE


def test_a_place_past_the_list_asks_for_the_name():
    assert reply("The fourth one.", [KAN, OPS], SHOWN).text == TYPE_ITS_NAME


def test_a_pick_with_nothing_offered_before_is_left_to_the_reading():
    plain = SHOWN.model_copy(update={"offered": []})
    assert which_one(request("The second one.", [OPS, KAN], plain)) is None


def test_every_part_is_the_question_and_no_task_is_asked_for():
    answered = which_one_first(request("The second one.", [OPS, KAN], SHOWN))
    assert answered is not None and answered.asks_for_a_task is False
    assert [p.mark for p in answered.parts] == ["question"]


@pytest.mark.parametrize("pattern", [OTHER_ONE, PICK])
def test_a_long_message_is_read_in_linear_time(pattern: re.Pattern[str]):
    started = time.perf_counter()
    assert pattern.fullmatch("ok " * 4000 + "x") is None
    assert time.perf_counter() - started < 0.5
