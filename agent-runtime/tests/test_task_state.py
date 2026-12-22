"""The task state's first slice (ADR 0083, decisions 3, 5 and 6), behind `PLANNER_TASK_STATE`.

With it on, the rules keep the person's own phrases for running by hand, the team's time zone, a
title and the constraints they state, and a follow-up that changes one of those fields is
answered from the whole request code composed. With it off, every answer is as before."""

from typing import cast

import pytest

from agent_runtime.answers import answer_task
from agent_runtime.api import Settings, SettingsError
from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    CantAnswer,
    Constraint,
    PreviousTurn,
    RefusedAnswer,
    SetupCardAnswer,
)
from agent_runtime.contracts import answer_request
from agent_runtime.reading import PlaceRead, TicketRead
from agent_runtime.task_state import BY_HAND_ROW, TEAMS_NOTICE, task_state
from tests.fakes import ScriptedChat
from tests.test_questions import reading

KAN_TASK = (
    "Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams."
)
KAN_TICKET = reading(
    "none",
    name="KAN ticket",
    schedule="Manual only",
    ticket=TicketRead(creates=True, says="summary", said="Draft one Jira ticket"),
    place=PlaceRead(project="KAN", said="for KAN"),
)


def answered(
    task: str,
    reads: list[object],
    on: bool,
    previous: PreviousTurn | None = None,
) -> tuple[Answered, ScriptedChat]:
    chat = ScriptedChat(structured=reads)
    request = AnswerRequest(task=task, model=answer_request().model, previous=previous)
    with task_state(on):
        result = answer_task(request, lambda timeout: chat, free_reply=False)
    assert isinstance(result, Answered), result
    return result, chat


def sent(chat: ScriptedChat) -> list[str]:
    """The words each model call was asked about, after its system prompt."""
    return [cast(tuple[str, str], call[1])[1] for call in chat.calls]


def card(result: Answered) -> SetupCardAnswer:
    assert isinstance(result.answer, SetupCardAnswer), result.answer
    return result.answer


def crossed(result: Answered) -> list[str]:
    return [p.text for p in result.parts if p.mark == "cant"]


def test_with_it_on_the_card_keeps_running_by_hand_and_the_stated_constraints() -> None:
    result, _ = answered(KAN_TASK, [KAN_TICKET], on=True)

    shown = card(result)
    assert next(r for r in shown.rows if r.kind == "schedule").text == BY_HAND_ROW
    assert shown.ask_before_writes
    assert shown.constraints == [
        Constraint(text="Ask before creating it"),
        Constraint(text="Never post to Teams", note=TEAMS_NOTICE),
    ]
    assert crossed(result) == []


def test_with_it_off_the_same_words_are_answered_as_before() -> None:
    result, _ = answered(KAN_TASK, [KAN_TICKET], on=False)

    assert isinstance(result.answer, CantAnswer)
    assert crossed(result) == ["Manual only", "Ask before creating it", "Never post to Teams"]
    assert result.request is None


def test_a_rule_against_teams_needs_no_note_when_no_approver_is_asked() -> None:
    task = "Draft one Jira ticket for KAN. Manual only. Never post to Teams. No approval needed."

    result, _ = answered(task, [KAN_TICKET], on=True)

    shown = card(result)
    assert not shown.ask_before_writes
    assert shown.constraints == [Constraint(text="Never post to Teams")]


def test_a_title_names_the_card_and_its_schedule_words_are_no_schedule() -> None:
    result, _ = answered(f"{KAN_TASK} Call it Weekly review.", [KAN_TICKET], on=True)

    shown = card(result)
    assert shown.name == "Weekly review"
    assert next(r for r in shown.rows if r.kind == "schedule").text == BY_HAND_ROW
    assert crossed(result) == []


def test_a_follow_up_is_answered_from_the_whole_request_code_composed() -> None:
    previous = PreviousTurn(request=KAN_TASK, kind="setup_card")

    result, chat = answered("Call it Weekly review.", [KAN_TICKET], on=True, previous=previous)

    composed = f"{KAN_TASK} Call it Weekly review."
    assert result.request == composed
    assert card(result).name == "Weekly review"
    assert [p.text for p in result.parts][-1] == "Call it Weekly review"
    assert sent(chat) == [f"The request:\n{composed}"]


def test_with_it_off_a_follow_up_is_read_alone() -> None:
    previous = PreviousTurn(request=KAN_TASK, kind="setup_card")

    result, chat = answered(
        "Call it Weekly review.", [reading("change")], on=False, previous=previous
    )

    assert result.request is None
    assert sent(chat) == ["The request:\nCall it Weekly review."]


@pytest.mark.parametrize("follow_up", ["Only bugs", "Closed ones instead", "Put the ticket in OPS"])
def test_with_it_off_a_correction_to_the_search_or_the_ticket_is_read_alone(
    follow_up: str,
) -> None:
    task = "Every Monday at 9am, list the open tickets in KAN in one new ticket in KAN."
    previous = PreviousTurn(request=task, kind="setup_card")

    result, chat = answered(follow_up, [reading("none")], on=False, previous=previous)

    assert result.request is None
    assert sent(chat)[0] == f"The request:\n{follow_up}"


def test_a_composed_request_meets_the_word_rule_again() -> None:
    """A turn before that a client forged, holding words the word rule refuses, gets the refusal:
    the composed request passes every check a typed one does."""
    forged = PreviousTurn(request="Raise a ticket for each new bug, I'll approve it", kind="part")

    result, chat = answered("Call it Bug list.", [], on=True, previous=forged)

    assert isinstance(result.answer, RefusedAnswer)
    assert result.request == "Raise a ticket for each new bug, I'll approve it. Call it Bug list."
    assert chat.calls == []


def test_a_question_after_a_card_is_answered_as_before() -> None:
    previous = PreviousTurn(request=KAN_TASK, kind="setup_card")

    result, chat = answered(
        "Who would approve this?", [reading("abilities")], on=True, previous=previous
    )

    assert result.request is None
    assert sent(chat)[0] == "The request:\nWho would approve this?"


ENV = {"AGENT_API_KEY": "k", "CALLBACK_ALLOWED_ORIGINS": "http://platform-api:8000"}


def test_memory_is_on_by_default_and_can_be_switched_off() -> None:
    assert Settings.from_env(ENV).task_state is True
    for value in ("", "   ", " On "):
        assert Settings.from_env({**ENV, "PLANNER_TASK_STATE": value}).task_state is True
    for value in ("off", " OFF "):
        assert Settings.from_env({**ENV, "PLANNER_TASK_STATE": value}).task_state is False


@pytest.mark.parametrize("value", ["yes", "true", "1"])
def test_any_other_setting_stops_the_runtime_from_starting(value: str) -> None:
    with pytest.raises(SettingsError, match="PLANNER_TASK_STATE"):
        Settings.from_env({**ENV, "PLANNER_TASK_STATE": value})
