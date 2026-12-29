import asyncio
import uuid
from typing import Any, cast

import pytest

from platform_api.builder.task_states import TaskOwner, TaskState, TaskStates
from platform_api.orchestration import Answered, QuestionAnswer, WorkflowNotDrafted
from platform_api.shared import UserId
from tests.test_builder_http import ANSWER
from tests.test_planner_scenarios import Chat, chat

__all__ = ["chat"]
pytestmark = [pytest.mark.anyio, pytest.mark.parametrize("chat", [True], indirect=True)]

WORDS = "Draft an n8n workflow to reserve a meeting room for 8 people every Monday at 9am"
CHAT = str(uuid.uuid4())


async def say(
    session: Chat,
    text: str,
    *,
    user: str = "alice",
    acting_as: str | None = None,
    chat_id: str = CHAT,
    key: str | None = None,
    **fields: object,
) -> dict[str, Any]:
    headers = {"X-Dev-User": user, "Idempotency-Key": key or str(uuid.uuid4())}
    if acting_as:
        headers["X-Act-As"] = acting_as
    result = await session.client.post(
        ANSWER, json={"text": text, "chat": chat_id, **fields}, headers=headers
    )
    assert result.status_code == 200, result.text
    await session.drafted.settle()
    return cast(dict[str, Any], result.json())


async def ask(session: Chat, **fields: Any) -> dict[str, Any]:
    session.drafter.answers = [
        WorkflowNotDrafted(
            why="needs_input",
            missing="booking_system",
            message="Which booking system should the workflow use?",
            catalogue="test",
            sent_back=[],
            turns=0,
        )
    ]
    result = await say(session, WORDS, **fields)
    assert result["answer"] == "draft_started"
    return cast(dict[str, Any], result["draft_focus"])


async def test_answer_uses_the_room_and_schedule_without_a_model_or_a_new_draft(chat: Chat):
    focus = await ask(chat)
    result = await say(chat, "Outlook")
    assert result["answer"] == "question", result
    assert result["draft_focus"] == focus
    assert "Outlook" in result["text"] and "Microsoft" in result["text"]
    assert "directly" in result["text"] and "Edit request" in result["text"]
    assert WORDS in result["text"]
    assert chat.answers.asked == []
    assert len(chat.drafter.asked) == 1 and not chat.runs.calls
    view = await chat.drafted.view(focus["drafted_id"])
    assert view is not None and view.state == "not_drafted"
    assert view.revision == 1 and not view.can_deploy
    assert view.missing == "booking_system" and view.progress is None


@pytest.mark.parametrize("in_progress", [False, True])
async def test_a_lost_first_reply_recovers_the_same_chat_question_without_renewing_it(
    chat: Chat, monkeypatch: pytest.MonkeyPatch, in_progress: bool
):
    if in_progress:
        monkeypatch.setattr(chat.drafted, "_draft_in_the_background", lambda *_: None)
    key = str(uuid.uuid4())
    focus = await ask(chat, key=key)
    states = TaskStates(chat.db)
    owner = TaskOwner(UserId("alice"), UserId("alice"), CHAT)
    before = await states.read(owner)
    for _ in range(2):
        retry = await say(chat, WORDS, key=key)
        assert retry["drafted_id"] == focus["drafted_id"]
        assert retry.get("draft_focus") == focus
    assert (await states.read(owner)).version == before.version
    if in_progress:
        await chat.drafted.draft(focus["drafted_id"], focus["revision"])
    answer = await say(chat, "Outlook", answering=focus)
    assert WORDS in answer["text"] and "Nothing was booked" in answer["text"]
    await say(chat, "Cancel", answering=focus)
    assert "draft_focus" not in await say(chat, WORDS, key=key)
    assert (await states.read(owner)).question is None
    assert len(chat.drafter.asked) == 1 and not chat.answers.asked and not chat.runs.calls


async def test_replaying_an_earlier_start_cannot_select_the_new_question_or_replace_it(chat: Chat):
    older_key = str(uuid.uuid4())
    newer_key = str(uuid.uuid4())
    older = await ask(chat, key=older_key)
    newer = await ask(chat, key=newer_key)
    assert older != newer
    replay = await say(chat, WORDS, key=older_key)
    assert replay["drafted_id"] == older["drafted_id"] and "draft_focus" not in replay
    assert "draft_focus" not in await say(chat, WORDS, key=newer_key, release_plan=True)
    assert "no longer open" in (await say(chat, "Outlook", answering=older))["text"]
    assert (await say(chat, WORDS, key=newer_key))["draft_focus"] == newer
    assert (await say(chat, "Outlook", answering=newer))["draft_focus"] == newer
    assert len(chat.drafter.asked) == 2 and not chat.runs.calls


@pytest.mark.parametrize("side_question", ["Who approves this?", "Who approves it"])
async def test_side_question_correction_and_cancellation(chat: Chat, side_question: str):
    focus = await ask(chat)
    chat.answers.result = Answered(
        answer=QuestionAnswer(
            text="Nobody has been asked to approve this.", looked_at=["workflows"]
        )
    )
    side = await say(chat, side_question, answering=focus)
    assert side["draft_focus"] == focus and "Nobody" in side["text"]
    assert chat.answers.changes == [False]
    for message in (
        "Not Outlook",
        "No, only this time",
        "Approve it",
        "Can it use Outlook?",
        "Outlook or Google Calendar",
        "Condeco",
    ):
        same = await say(chat, message, answering=focus)
        assert same.get("draft_focus") == focus and "drafted_id" not in same
    reply = await say(chat, "Use Microsoft Outlook instead", answering=focus)
    assert "Outlook" in reply["text"] and WORDS in reply["text"]
    reply = await say(chat, "Google Calendar", answering=focus)
    assert "Google Calendar" in reply["text"] and "Outlook" not in reply["text"]
    cancelled = await say(chat, "Never mind", drafted_id=focus["drafted_id"], answering=focus)
    assert "stop asking" in cancelled["text"] and "draft_focus" not in cancelled
    after = await say(chat, "Outlook")
    assert after["text"] == "What would you like to do with Outlook?"
    assert len(chat.drafter.asked) == 1 and len(chat.answers.asked) == 1
    assert not chat.runs.calls


async def test_asking_for_help_keeps_the_question_and_requires_no_model(chat: Chat):
    focus = await ask(chat)
    replies: list[str] = []
    for words in ("I don’t know", "What is a booking system?", "Where do I find it?"):
        help_reply = await say(chat, words, answering=focus)
        assert help_reply["answer"] == "question" and help_reply["draft_focus"] == focus
        assert "app or website" in help_reply["text"]
        replies.append(help_reply["text"])
    assert len(set(replies)) == 3
    assert "sender" in replies[-1] and "office team" in replies[-1]
    answer = await say(chat, "We use Outlook", answering=focus)
    assert answer["draft_focus"] == focus and WORDS in answer["text"]
    assert "Nothing was booked" in answer["text"]
    assert len(chat.drafter.asked) == 1 and not chat.answers.asked and not chat.runs.calls


async def test_a_calendar_name_can_still_answer_a_different_clarification(chat: Chat):
    states = TaskStates(chat.db)
    owner = TaskOwner(UserId("alice"), UserId("alice"), CHAT)
    first = TaskState(request="Track a new release", kind="reply_clarify", answer="Which software?")
    await states.keep(await states.read(owner), first)
    chat.answers.result = Answered(answer=QuestionAnswer(text="About releases.", looked_at=[]))
    reply = await say(chat, "Outlook")
    assert reply["text"] == "About releases."
    assert len(chat.answers.asked) == 1 and not chat.drafter.asked


async def test_switch_reset_release_replay_and_forged_focus_cannot_answer(chat: Chat):
    key = str(uuid.uuid4())
    focus = await ask(chat, key=key)
    other = str(uuid.uuid4())
    replay = await say(chat, WORDS, chat_id=other, key=key)
    assert replay["drafted_id"] == focus["drafted_id"] and "draft_focus" not in replay
    for fields in (
        {"chat_id": other},
        {"user": "bob"},
        {"user": "carol"},
        {"acting_as": "carol"},
        {"answering": {**focus, "revision": 2}},
    ):
        result = await say(chat, "Outlook", **{"answering": focus, **fields})
        assert "no longer open" in result["text"]
        assert "Monday" not in result["text"]
    assert WORDS in (await say(chat, "Outlook", answering=focus))["text"]
    chat.answers.result = Answered(answer=QuestionAnswer(text="OK.", looked_at=[]))
    await say(chat, "What do you do?", release_plan=True)
    assert "no longer open" in (await say(chat, "Outlook", answering=focus))["text"]
    assert len(chat.drafter.asked) == 1


async def test_reading_someone_elses_card_never_grants_the_question(chat: Chat):
    focus = await ask(chat, user="carol")
    chat.answers.result = Answered(answer=QuestionAnswer(text="It stopped.", looked_at=[]))
    read = await say(chat, "Why did it stop?", drafted_id=focus["drafted_id"])
    assert read["draft_focus"] == focus
    refusal = await say(chat, "Outlook", answering=focus)
    assert "no longer open" in refusal["text"] and WORDS not in refusal["text"]
    assert WORDS in (await say(chat, "Outlook", user="carol"))["text"]


async def test_expiry_dismisses_the_question_even_if_the_client_remembers_it(chat: Chat):
    key = str(uuid.uuid4())
    focus = await ask(chat, key=key)
    async with chat.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.planner_task_states SET last_message_at = %s - interval '2 hours'"
            " WHERE chat = %s",
            (uow.now, CHAT),
        )
    assert "draft_focus" not in await say(chat, WORDS, key=key)
    assert "no longer open" in (await say(chat, "Outlook", answering=focus))["text"]
    assert "Monday" not in (await say(chat, "Outlook"))["text"]


async def test_late_reply_cannot_revive_a_cancelled_question(chat: Chat):
    await ask(chat)
    states = TaskStates(chat.db)
    owner = TaskOwner(UserId("alice"), UserId("alice"), CHAT)
    read = await states.read(owner)
    assert read.question is not None and read.state is not None
    cancelled = TaskState(request="Cancel", kind="reply")
    results = await asyncio.gather(
        states.keep(read, cancelled, answering=True), states.keep(read, cancelled, answering=True)
    )
    assert results.count(None) == 1
    assert await states.keep(read, read.state, answering=True) is None
    assert (await states.read(owner)).question is None


async def test_a_newer_revision_invalidates_an_answer_in_flight(chat: Chat):
    key = str(uuid.uuid4())
    focus = await ask(chat, key=key)
    states = TaskStates(chat.db)
    read = await states.read(TaskOwner(UserId("alice"), UserId("alice"), CHAT))
    assert read.state is not None and read.question is not None
    async with chat.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.drafted_revisions"
            " (drafted_id, revision, asked_by, words, started_at, state)"
            " SELECT drafted_id, 2, asked_by, words, started_at, 'drafting'"
            " FROM builder.drafted_revisions WHERE drafted_id = %s AND revision = 1",
            (focus["drafted_id"],),
        )
    assert await states.keep(read, read.state, answering=True) is None
    assert "draft_focus" not in await say(chat, WORDS, key=key)
    assert "no longer open" in (await say(chat, "Outlook", answering=focus))["text"]


async def test_a_regular_failure_does_not_create_a_question_from_display_copy(chat: Chat):
    chat.drafter.answers = [
        WorkflowNotDrafted(
            why="failed",
            message="Which booking system should the workflow use?",
            catalogue="test",
            sent_back=[],
            turns=0,
        )
    ]
    focus = (await say(chat, WORDS))["draft_focus"]
    assert "no longer open" in (await say(chat, "Outlook", answering=focus))["text"]
