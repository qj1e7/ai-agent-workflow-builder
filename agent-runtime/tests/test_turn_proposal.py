"""Only an original uncertain read may propose an interpretation in the paired replay."""

import json
from threading import current_thread

import pytest
from evals.anything import ACCESS
from evals.turn_proposal import Observation, Trial, TrialRead
from langchain_core.messages import AIMessage

from agent_runtime.answers import ANSWER_SYSTEM, answer_task
from agent_runtime.contract import Answered, AnswerRequest, PreviousTurn
from agent_runtime.planner_led import led
from agent_runtime.reading import TaskRead
from agent_runtime.task_state import task_state
from tests.fakes import ScriptedChat, asks, call

TASK = "Every Monday at 9am, list the open tickets in KAN."
CORE = {
    "skips_the_yes": {"whose": "nobody"},
    "schedule": "Every Monday at 9am",
    "search": {"project": "KAN", "status": "open", "said": "open tickets in KAN"},
    "ticket": {"creates": False, "says": "list", "said": "list"},
}
PROPOSAL = {"kind": "recurring", "evidence": "Every Monday"}


def run(trial: Trial | None, response: object, *, ai_led: bool = False):
    model = ScriptedChat(
        structured=[response],
        script=[asks(call("set_up_workflow", {"join_before": False}, "one"))],
    )
    request = AnswerRequest(task=TASK, model=ACCESS)
    with task_state(True):
        if ai_led:
            result = led(request, lambda _: model, trial=trial).result
        else:
            result = answer_task(
                request, lambda _: model, free_reply=False, trial=trial, sleep=lambda _: None
            )
    assert isinstance(result, Answered)
    assert result.answer.kind == "setup_card"
    assert len(model.calls) == (2 if ai_led else 1)
    assert len(model.asked) == 1
    return result, model


@pytest.mark.parametrize("ai_led", [False, True])
def test_same_card_and_calls_with_a_checked_proposal(ai_led: bool):
    baseline, vanilla = run(None, CORE, ai_led=ai_led)
    assert vanilla.asked == [TaskRead]
    assert "proposal" not in TaskRead.model_json_schema()["properties"]
    if not ai_led:
        assert vanilla.calls[0][0] == ("system", ANSWER_SYSTEM)

    trial = Trial()
    candidate, model = run(trial, CORE | {"proposal": PROPOSAL}, ai_led=ai_led)
    assert "proposal" in model.asked[0].model_json_schema()["properties"]
    assert candidate == baseline
    assert "proposal" not in candidate.model_dump_json()
    assert trial.observation and trial.observation.kind == "recurring"
    assert trial.observation.target is None
    assert "Monday" not in repr(trial.observation)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        1,
        "recurring",
        {},
        [PROPOSAL],
        PROPOSAL | {"target": "schedule"},
        PROPOSAL | {"approval": True},
        PROPOSAL | {"kind": "approve"},
        PROPOSAL | {"kind": "edit"},
        PROPOSAL | {"kind": "one_time"},
        PROPOSAL | {"kind": "correction", "target": "schedule"},
        PROPOSAL | {"evidence": "Monday at 9"},
        PROPOSAL | {"evidence": "very Monday"},
        PROPOSAL | {"evidence": "every Monday"},
        PROPOSAL | {"evidence": "Tuesday"},
        PROPOSAL | {"evidence": "Every\u200b Monday"},
        PROPOSAL | {"evidence": ","},
        PROPOSAL | {"evidence": " "},
    ],
)
@pytest.mark.parametrize("ai_led", [False, True])
def test_bad_advice_cannot_restart_or_replace_a_good_reading(bad: object, ai_led: bool):
    trial = Trial()
    expected, _ = run(None, CORE, ai_led=ai_led)
    actual, _ = run(trial, CORE | {"proposal": bad}, ai_led=ai_led)
    assert actual == expected
    assert trial.observation and trial.observation.kind is None


def test_raw_content_fallback_preserves_legacy_behavior():
    trial = Trial()
    result, _ = run(trial, {"raw": AIMessage(json.dumps(CORE | {"proposal": PROPOSAL}))})
    assert run(None, CORE)[0] == result
    assert trial.observation and trial.observation.kind == "recurring"


@pytest.mark.parametrize("ai_led", [True, False])
@pytest.mark.parametrize("task", ["Book me a room Friday", "I'll approve my own work"])
def test_quick_answers_and_refusals_bypass_the_trial(ai_led: bool, task: str):
    trial = Trial()
    model = ScriptedChat()
    request = AnswerRequest(task=task, model=ACCESS)
    with task_state(True):
        if ai_led:
            answer = led(request, lambda _: model, trial=trial).result
        else:
            answer = answer_task(request, lambda _: model, trial=trial, sleep=lambda _: None)
    assert isinstance(answer, Answered)
    assert not model.calls
    assert trial.observation is None


def test_composed_request_does_not_enter_the_trial():
    trial = Trial()
    model = ScriptedChat(structured=[CORE | {"proposal": PROPOSAL}])
    previous = PreviousTurn(kind="setup_card", request=TASK)
    request = AnswerRequest(task="Call it Weekly review.", previous=previous, model=ACCESS)
    with task_state(True):
        result = answer_task(request, lambda _: model, trial=trial, free_reply=False)
    assert isinstance(result, Answered)
    assert result.request == f"{TASK} Call it Weekly review."
    assert model.asked == [TaskRead]
    assert trial.observation is None


@pytest.mark.parametrize(
    ("words", "proposal", "expected"),
    [
        ("Who approves it?", {"kind": "question", "evidence": "Who approves it"}, "question"),
        (
            "Outlook",
            {"kind": "missing_answer", "target": "booking_system", "evidence": "Outlook"},
            "missing_answer",
        ),
        ("Outlook", {"kind": "missing_answer", "target": "project", "evidence": "Outlook"}, None),
        ("Outlook", {"kind": "edit", "target": "booking_system", "evidence": "Outlook"}, None),
        (
            "Not Outlook",
            {"kind": "missing_answer", "target": "booking_system", "evidence": "Outlook"},
            None,
        ),
        ("Never mind", {"kind": "cancellation", "evidence": "Never mind"}, "cancellation"),
        (
            "Never mind",
            {"kind": "cancellation", "target": "schedule", "evidence": "Never mind"},
            None,
        ),
        (
            "Actually Monday at 9:15, not Friday",
            {"kind": "correction", "target": "schedule", "evidence": "Monday at 9:15"},
            "correction",
        ),
        (
            "Actually Monday at 9:15, not Friday",
            {"kind": "correction", "target": "schedule", "evidence": "Monday at 9"},
            None,
        ),
        (
            "Actually Monday at 9:15, not Friday",
            {"kind": "correction", "target": "schedule", "evidence": "Friday"},
            None,
        ),
        (
            "Make that Tuesday",
            {"kind": "edit", "target": "schedule", "evidence": "Tuesday"},
            "edit",
        ),
        ("Make that Tuesday", {"kind": "edit", "target": "approval", "evidence": "Tuesday"}, None),
        (
            "Call a taxi for me just this time",
            {"kind": "recurring", "evidence": "Call a taxi"},
            None,
        ),
    ],
)
def test_only_current_words_and_available_fields_count(
    words: str, proposal: object, expected: str | None
):
    trial = Trial(fields=("schedule",), pending="booking_system")
    reading = TrialRead.model_validate({"skips_the_yes": {"whose": "nobody"}, "proposal": proposal})
    trial.observe(words, reading)
    assert trial.observation and trial.observation.kind == expected


def test_an_answer_without_a_pending_question_does_not_bind():
    trial = Trial(fields=("booking_system",))
    trial.observe(
        "Outlook",
        TrialRead.model_validate(
            CORE
            | {
                "proposal": {
                    "kind": "missing_answer",
                    "target": "booking_system",
                    "evidence": "Outlook",
                }
            }
        ),
    )
    assert trial.observation == Observation("invalid")


@pytest.mark.parametrize(
    ("words", "evidence"),
    [
        ("Not Outlook", "Not Outlook"),
        ("Don't use Outlook", "Outlook"),
        ("I don’t want Outlook", "Outlook"),
        ("Outlook.com", "Outlook"),
        ("Outlook’s add-on", "Outlook"),
        ("non-Outlook", "Outlook"),
        ("Out\u200blook", "Outlook"),
    ],
)
def test_a_missing_answer_does_not_extract_an_affirmative_from_a_negation_or_a_partial_name(
    words: str, evidence: str
):
    trial = Trial(pending="booking_system")
    proposal = {"kind": "missing_answer", "target": "booking_system", "evidence": evidence}
    trial.observe(words, TrialRead.model_validate(CORE | {"proposal": proposal}))
    assert trial.observation == Observation("invalid")


def test_ai_led_observes_once_on_the_owner_thread_and_skips_the_joined_read():
    parent = current_thread()
    observed: list[str] = []

    class Monitor(Trial):
        def observe(self, words: str, reading: TaskRead) -> None:
            assert current_thread() is parent
            observed.append(words)
            super().observe(words, reading)

    trial = Monitor(pending="project")
    proposal = {"kind": "missing_answer", "target": "project", "evidence": "KAN"}
    model = ScriptedChat(
        structured=[{"skips_the_yes": {"whose": "nobody"}, "proposal": proposal}, CORE],
        script=[asks(call("set_up_workflow", {"join_before": True}, "one")), AIMessage("stop")],
    )
    request = AnswerRequest(
        task="KAN",
        previous=PreviousTurn(
            kind="setup_card", request="every monday at 9am list last week's new bugs in one ticket"
        ),
        model=ACCESS,
    )
    with task_state(True):
        led(request, lambda _: model, trial=trial)
    assert model.asked == [TrialRead, TaskRead]
    assert observed == ["KAN"]
    assert trial.observation == Observation("checked", "missing_answer", "project")
