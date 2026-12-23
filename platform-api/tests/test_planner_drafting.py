"""Starting a draft from the chat (ADR 0051, flow step 1, and ADR 0057): the words "draft an n8n
workflow that ..." start one, read by code before any model. Words the runtime's reading found ask
for a task go to the drafter when the answer can't lay out the whole of it with our blocks, so the
person never picks a path. A set-up card from our blocks, and a can't for words that ask for no
task, offer Build it with any n8n block. Only an Operator may draft."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, cast

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Builder, PlannerFront, Watchlist
from platform_api.builder.drafted_workflows import KEY_PASTED, DraftedWorkflows
from platform_api.builder.planner import (
    AbilitiesReply,
    CantReply,
    CantRowView,
    DidntFollowReply,
    FreeReply,
    PartReply,
    PartView,
    PlannerReply,
    PreviousIn,
    RefusedReply,
    ReplyReason,
    SetupCardReply,
    fixes_the_stopped_run,
    left_out_of,
    only_a_yes,
    to_the_drafter,
)
from platform_api.builder.planner_facts import PlannerFactsReader
from platform_api.db import Database
from platform_api.orchestration import (
    Answered,
    CantAnswer,
    CantRow,
    FreeReplyAnswer,
    PartAnswer,
    PartMark,
    RequestPart,
    ScheduleBook,
    SetupCardAnswer,
    WatchlistAnswer,
)
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.shared import TEAM_TIME_ZONE
from tests.support import LOCAL_ENV
from tests.test_builder_http import (
    ANSWER,
    FOUR_ROWS,
    REGISTRY,
    FakeAnswers,
    FakeHome,
    FakeRegistry,
    FakeStates,
    NothingLearned,
    RunBook,
    SecondCallRepeats,
    a_check,
)
from tests.test_deploy_approvals import Channel
from tests.test_drafted_workflows import WORDS, Drafter, Facts, N8n

pytestmark = pytest.mark.anyio

EMAIL = "Every Monday email the release notes to the team"


@dataclass
class Chat:
    client: httpx.AsyncClient
    answers: FakeAnswers
    drafter: Drafter
    drafted: DraftedWorkflows

    async def say(self, user: str, text: str) -> dict[str, object]:
        r = await self.client.post(ANSWER, json={"text": text}, headers={"X-Dev-User": user})
        assert r.status_code == 200, r.text
        return cast(dict[str, object], r.json())


@pytest.fixture
async def chat(db: Database) -> AsyncIterator[Chat]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app(LOCAL_ENV)
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    builder = Builder(
        db, SecondCallRepeats(), watchlist, "http://localhost:8000", history=RunBook()
    )
    drafter = Drafter()
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db, drafter, approvals, Facts(), N8n(), "https://portal.example", TEAM_TIME_ZONE.key
    )
    answers = FakeAnswers()
    states = FakeStates(a_check("jira"), a_check("github"), a_check("teams"), a_check("model"))
    app.state.people = people
    app.state.builder = builder
    app.state.watchlist = watchlist
    app.state.drafted = drafted
    app.state.planner_front = PlannerFront(
        answers,
        builder,
        watchlist,
        FakeRegistry(REGISTRY),
        states,
        PlannerFactsReader(watchlist, builder, FakeHome()),
        drafted=drafted,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Chat(client, answers, drafter, drafted)
        await drafted.settle()


async def test_an_operator_s_words_start_a_draft_before_any_model_reads_them(chat: Chat):
    reply = await chat.say("carol", WORDS)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started" and reply["refused"] is None
    assert chat.answers.asked == [], "the Planner's model never saw the words"
    [(words, _, _)] = chat.drafter.asked
    assert words == WORDS
    view = await chat.drafted.view(str(reply["drafted_id"]))
    assert view is not None and view.state == "draft"


async def test_an_approver_s_words_start_nothing(chat: Chat):
    reply = await chat.say("bob", WORDS)

    assert reply["answer"] == "operators"
    assert chat.drafter.asked == []


async def test_a_pasted_key_starts_nothing(chat: Chat):
    reply = await chat.say("carol", "Draft an n8n workflow that uses sk-ant-api03-abcdefghijkl")

    assert (reply["answer"], reply["drafted_id"], reply["refused"]) == (
        "draft_started",
        None,
        KEY_PASTED,
    )
    assert chat.drafter.asked == []


async def test_words_that_name_a_yes_go_to_the_planner_first(chat: Chat):
    chat.answers.result = Answered(
        answer=CantAnswer(cant=[CantRow(kind="do", text="skip the yes", note="No.")]),
        parts=[RequestPart(text="x", mark="cant", reason="cant_do")],
    )

    await chat.say("carol", "Draft an n8n workflow that closes tickets and skip the yes")

    assert chat.drafter.asked == []


EMAIL_ROW = CantRow(
    kind="do",
    text="email the release notes",
    note="I can’t send email yet.",
    needs="new_system",
    system="email",
    instead="Run results show here, in the chat.",
)
"""A can't the registry names: with `instead`, the note is that entry's one-line can't."""
NO_ABILITY_ROW = CantRow(
    kind="do",
    text="Write me a poem every Monday",
    note="I can't do this yet. I can only check software for new releases and list Jira tickets.",
    needs="new_tool",
    system="Jira",
)
"""The runtime's can't for an order no ability is close to: no registry entry fits."""
NOT_FOLLOWED_ROW = CantRow(
    kind="look_for", text="only the major releases", note="I didn’t follow this part."
)
REFUSED_ROW = CantRow(
    kind="do",
    text="delete the old tickets",
    note="I don't delete anything in Jira.",
    needs="new_tool",
    system="Jira",
    instead="A Jira admin can do that.",
    unsupported=True,
)
"""A part the platform won't do at all, which the registry names."""
CARD = SetupCardReply(name="Friday summary", rows=[], similar=None)


def cant(row: CantRow, alternative: SetupCardReply | None = None) -> CantReply:
    return CantReply(cant=[CantRowView.model_validate(row.model_dump())], alternative=alternative)


def free_reply(form: Literal["answer", "clarify", "cant"]) -> FreeReply:
    choices = ["Weekly bugs", "Daily tickets"] if form == "clarify" else []
    return FreeReply(
        form=form, text="x", choices=choices, offer=None, looked_at=[], about=[], software=None
    )


@pytest.mark.parametrize(
    ("reply", "task", "drafted"),
    [
        (cant(EMAIL_ROW), True, True),
        (cant(NOT_FOLLOWED_ROW), True, True),
        (cant(NO_ABILITY_ROW), True, True),
        (cant(REFUSED_ROW), True, True),
        (cant(EMAIL_ROW, CARD), True, True),
        (PartReply(name="Friday summary", rows=[], cant=[], similar=None), True, True),
        (free_reply("cant"), True, True),
        (CARD, True, False),
        (free_reply("clarify"), True, False),
        (free_reply("answer"), True, False),
        (RefusedReply(reason="own_work", said="I'll approve it", rest=""), True, False),
        (RefusedReply(reason="approval_switch", said="turn approval off", rest=""), True, False),
        (DidntFollowReply(), True, False),
        (cant(EMAIL_ROW), False, False),
        (PartReply(name="Friday summary", rows=[], cant=[], similar=None), False, False),
        (free_reply("cant"), False, False),
        (AbilitiesReply(), False, False),
    ],
    ids=[
        "cant_the_registry_names",
        "cant_not_followed",
        "cant_no_ability_is_close_to",
        "cant_the_platform_refuses",
        "cant_with_a_card_close_to_it",
        "part_card",
        "free_reply_cant",
        "set_up_card_from_our_blocks",
        "clarifying_question",
        "free_reply_answer",
        "refusal_of_own_work",
        "the_approval_switch",
        "didnt_follow",
        "cant_for_no_task",
        "part_card_for_no_task",
        "free_reply_cant_for_no_task",
        "abilities",
    ],
)
async def test_a_task_goes_to_the_drafter_only_where_the_answer_can_t_lay_it_out_whole(
    reply: PlannerReply, task: bool, drafted: bool
):
    assert to_the_drafter(reply, task) is drafted


@pytest.mark.parametrize(
    ("text", "yes"),
    [
        ("yes", True),
        ("Yes please", True),
        ("ok, go ahead", True),
        ("Sure, do it!", True),
        ("yes, every Monday email the open bugs", False),
        ("Yes but skip the approval step", False),
        ("Yesterday's tickets", False),
    ],
)
def test_only_a_yes_is_told_from_a_yes_with_a_task_beside_it(text: str, yes: bool):
    """C08: a yes alone names no task, so it never starts a draft. A task beside it goes on."""
    assert only_a_yes(text) is yes


AFTER_THE_STOPPED_RUN = PreviousIn(request="Why did it stop?", kind="why_stopped")


@pytest.mark.parametrize(
    ("text", "previous", "fixes"),
    [
        ("Help me fix that.", AFTER_THE_STOPPED_RUN, True),
        ("How do I fix it?", AFTER_THE_STOPPED_RUN, True),
        ("can you sort that out", AFTER_THE_STOPPED_RUN, True),
        ("Help me fix that and email the team", AFTER_THE_STOPPED_RUN, False),
        ("Fix the Jira summary every Friday", AFTER_THE_STOPPED_RUN, False),
        ("Help me fix that.", PreviousIn(request="Why did it stop?", kind="question"), False),
        ("Help me fix that.", None, False),
    ],
)
def test_only_fix_it_right_after_the_stopped_run_stays_with_that_run(
    text: str, previous: PreviousIn | None, fixes: bool
):
    """C17: words that only ask to fix the run just shown name no task, so they never start a
    draft. Anything more, or the same words after any other answer, goes on as before."""
    assert fixes_the_stopped_run(previous, text) is fixes


def test_a_draft_is_set_up_without_each_part_the_planner_crossed_as_the_set_up_card_keeps_them():
    def part(text: str, mark: PartMark, reason: ReplyReason | None = None) -> PartView:
        return PartView(text=text, mark=mark, reason=reason, note=None, choices=[])

    parts = [
        part("Every Friday at 5pm", "will_do"),
        part("mention VPN", "cant", "cant_do"),
        part("list them", "cant", "needs_the_rest"),
        part("every Thursday at 7am", "cant", "own_time"),
        part("how many days?", "question", "how_many_days"),
        part("Colour them by team", "cant", "not_followed"),
        part("Monday and Friday", "cant", "one_day"),
    ]

    assert left_out_of(parts) == ["mention VPN", "Colour them by team", "Monday and Friday"]


def tasked(answer: CantAnswer | PartAnswer | SetupCardAnswer, words: str) -> Answered:
    """The runtime's answer to words its reading found ask for a task."""
    parts = [RequestPart(text=words, mark="cant", reason="cant_do")]
    return Answered(answer=answer, parts=parts, asks_for_a_task=True)


async def test_a_task_our_blocks_don_t_lay_out_goes_to_the_drafter_for_an_operator(chat: Chat):
    """The Planner picks how to build it: nothing of ours covers email, so the drafter starts on
    the words unchanged, with no button to press first (ADR 0057)."""
    chat.answers.result = tasked(CantAnswer(cant=[EMAIL_ROW]), EMAIL)

    reply = await chat.say("carol", EMAIL)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started" and reply["refused"] is None
    assert [(p["text"], p["mark"], p["reason"]) for p in reply["parts"]] == [  # type: ignore[index, union-attr]
        (EMAIL, "cant", "cant_do")
    ], "the request's parts stay with the drafted card"
    [(words, _, _)] = chat.drafter.asked
    assert words == EMAIL
    view = await chat.drafted.view(str(reply["drafted_id"]))
    assert view is not None and view.state == "draft"


@pytest.mark.parametrize("follow_up", [False, True])
async def test_a_draft_never_lists_its_entire_task_as_something_it_will_leave_out(
    chat: Chat, db: Database, follow_up: bool
):
    words = "Build a workflow to book a room every Friday."
    generic = NO_ABILITY_ROW.model_copy(update={"text": words[:-1], "system": None})
    chat.answers.result = Answered(
        answer=(
            FreeReplyAnswer(form="cant", text="I can’t book a room from chat.")
            if follow_up
            else CantAnswer(cant=[generic])
        ),
        parts=[RequestPart(text=words[:-1], mark="cant", reason="cant_do")],
        request=words if follow_up else None,
        asks_for_a_task=True,
    )
    reply = await chat.say("carol", "Actually, every Friday" if follow_up else words)
    await chat.drafted.settle()
    assert reply["answer"] == "draft_started"
    assert [asked for asked, _, _ in chat.drafter.asked] == [words]
    assert reply["parts"] == []
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT left_out FROM builder.drafted_workflows WHERE drafted_id = %s",
                (reply["drafted_id"],),
            )
        ).fetchone()
    assert row is not None and row["left_out"] == []


@pytest.mark.parametrize(
    "answer",
    [
        CantAnswer(cant=[NOT_FOLLOWED_ROW]),
        CantAnswer(cant=[NO_ABILITY_ROW]),
        CantAnswer(cant=[REFUSED_ROW]),
        CantAnswer(cant=[EMAIL_ROW], alternative=SetupCardAnswer(name="Notes", rows=FOUR_ROWS)),
        PartAnswer(name="Friday summary", rows=FOUR_ROWS, cant=[EMAIL_ROW]),
        FreeReplyAnswer(form="cant", text="I can't post in Slack yet. Tap Ask the team."),
    ],
    ids=["not_followed", "no_ability", "refused_outright", "with_a_card", "part", "free_reply"],
)
async def test_every_answer_that_can_t_lay_out_a_task_starts_a_draft_whatever_its_rows_say(
    chat: Chat, answer: CantAnswer | PartAnswer | FreeReplyAnswer
):
    """Whether the registry names each part no longer matters (ADR 0057): a part the Planner
    didn't follow, an order no ability is close to, a part the platform refuses, a can't with a
    card close to it, a part card and a free reply's can't all go to the drafter, which decides
    what it can't draft."""
    words = "Every Monday post the top stories in Slack and tidy up the board"
    parts = [RequestPart(text=words, mark="cant", reason="cant_do")]
    chat.answers.result = Answered(answer=answer, parts=parts, asks_for_a_task=True)

    reply = await chat.say("carol", words)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started"
    [(asked, _, _)] = chat.drafter.asked
    assert asked == words


async def test_an_approver_s_task_starts_nothing_and_offers_nothing(chat: Chat):
    chat.answers.result = tasked(CantAnswer(cant=[EMAIL_ROW]), EMAIL)

    reply = await chat.say("bob", EMAIL)

    assert reply["answer"] == "operators" and reply.get("draft_words") is None
    assert chat.drafter.asked == []


async def test_a_question_whose_answer_is_a_can_t_starts_nothing_and_offers_no_draft(chat: Chat):
    """ "Can you send emails?" is read as a question about what the Planner can do, though its
    answer is the same can't a task gets, so it stays the Planner's (ADR 0057). The words ask
    for nothing to be built, so no link offers to build them."""
    words = "Can you send emails?"
    chat.answers.result = Answered(
        answer=CantAnswer(cant=[EMAIL_ROW]),
        parts=[RequestPart(text=words, mark="cant", reason="cant_do")],
    )

    reply = await chat.say("carol", words)

    assert reply["answer"] == "cant" and reply["draft_words"] is None
    assert chat.drafter.asked == []


async def test_the_planner_s_crosses_stay_with_the_draft_it_starts_as_its_left_out(
    chat: Chat, db: Database
):
    """The parts the Planner crossed stay above the drafted card and are what its workflow is set up
    without, as Set it up keeps them on a card from our blocks (plan 4.6). A part only our blocks
    couldn't run without, and a watch request's time of its own, are the set-up card's, never
    left out of a draft."""
    words = "Every Friday at 5pm, find tickets that mention VPN and list them. Colour them by team."
    vpn = CantRow(kind="look_for", text="mention VPN", note="I can't search by this yet.")
    parts = [
        RequestPart(text="Every Friday at 5pm", mark="will_do"),
        RequestPart(text="mention VPN", mark="cant", reason="cant_do", note=vpn.note),
        RequestPart(text="list them", mark="cant", reason="needs_the_rest"),
        RequestPart(text="Colour them by team", mark="cant", reason="not_followed"),
    ]
    chat.answers.result = Answered(answer=CantAnswer(cant=[vpn]), parts=parts, asks_for_a_task=True)

    reply = await chat.say("carol", words)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started"
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT left_out FROM builder.drafted_workflows WHERE drafted_id = %s",
                (reply["drafted_id"],),
            )
        ).fetchone()
    assert row is not None and row["left_out"] == ["mention VPN", "Colour them by team"]


async def test_a_part_the_drafter_does_is_ticked_never_crossed_or_left_out(
    chat: Chat, db: Database
):
    """Walk 12 Dec, 03a and 07a: the reply crossed "I can't post in Teams channels yet", with Ask
    the team, above a draft that posts in Teams. A part the runtime marks as the drafter's, from
    the registry, is the draft's to do: ticked, and never left out. A part neither the watchlist
    nor the draft does keeps its cross."""
    words = (
        "every weekday at 9am, post the top 5 Hacker News stories to Teams. Colour them by team."
    )
    teams = CantRow(
        kind="do",
        text="post the top 5 Hacker News stories to Teams",
        note="I can't post in Teams channels yet.",
        needs="new_system",
        system="Teams",
    )
    parts = [
        RequestPart(text="every weekday at 9am", mark="cant", reason="needs_the_rest"),
        RequestPart(
            text=teams.text, mark="cant", reason="cant_do", note=teams.note, drafter_does=True
        ),
        RequestPart(text="Colour them by team", mark="cant", reason="not_followed"),
    ]
    chat.answers.result = Answered(
        answer=CantAnswer(cant=[teams]), parts=parts, asks_for_a_task=True
    )

    reply = await chat.say("carol", words)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started"
    shown = cast(list[dict[str, object]], reply["parts"])
    assert [(p["text"], p["mark"], p["reason"], p["note"]) for p in shown] == [
        ("every weekday at 9am", "cant", "needs_the_rest", None),
        (teams.text, "will_do", None, None),
        ("Colour them by team", "cant", "not_followed", None),
    ]
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT left_out FROM builder.drafted_workflows WHERE drafted_id = %s",
                (reply["drafted_id"],),
            )
        ).fetchone()
    assert row is not None and row["left_out"] == ["Colour them by team"]


async def test_a_draft_asked_for_in_so_many_words_leaves_nothing_out(chat: Chat, db: Database):
    reply = await chat.say("carol", WORDS)
    await chat.drafted.settle()

    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT left_out FROM builder.drafted_workflows WHERE drafted_id = %s",
                (reply["drafted_id"],),
            )
        ).fetchone()
    assert row is not None and row["left_out"] == []


async def test_a_watch_that_asks_for_more_than_the_watchlist_does_goes_to_the_drafter(chat: Chat):
    """The rules can't post in Teams, so the whole request is the drafter's (ADR 0057), not a can't
    card with a release check in its place."""
    words = (
        "Every Monday at 9am, read the latest releases of the langchain-ai/langgraph GitHub repo "
        "and post them in our Teams channel"
    )
    teams = CantRow(
        kind="where",
        text="Teams",
        note="I can't post in Teams channels yet.",
        needs="new_system",
        system="Teams",
    )
    chat.answers.result = tasked(
        CantAnswer(
            cant=[teams], alternative=WatchlistAnswer(word="releases", software="LangGraph")
        ),
        words,
    )

    reply = await chat.say("carol", words)
    await chat.drafted.settle()

    assert reply["answer"] == "draft_started"
    [(asked, _, _)] = chat.drafter.asked
    assert asked == words


async def test_a_card_from_our_blocks_lays_out_the_whole_task_and_offers_any_n8n_block(chat: Chat):
    words = "Every Friday, sum up the tickets we closed this week"
    card = SetupCardAnswer(name="Friday summary", rows=FOUR_ROWS)
    chat.answers.result = Answered(
        answer=card, parts=[RequestPart(text=words, mark="will_do")], asks_for_a_task=True
    )

    reply = await chat.say("carol", words)

    assert reply["answer"] == "setup_card" and reply["draft_words"] == words
    assert chat.drafter.asked == [], "nothing is drafted until the link is pressed"
    assert (await chat.say("bob", words)).get("draft_words") is None


async def test_a_question_the_platform_refuses_outright_offers_no_draft(chat: Chat):
    """A part the platform won't do at all, asked about rather than asked for, starts nothing and
    offers nothing."""
    words = "Can you delete the old tickets?"
    chat.answers.result = Answered(
        answer=CantAnswer(cant=[REFUSED_ROW]),
        parts=[RequestPart(text=words, mark="cant", reason="cant_do")],
    )

    reply = await chat.say("carol", words)

    assert reply["answer"] == "cant" and reply["draft_words"] is None
    assert chat.drafter.asked == []


async def test_the_same_words_sent_twice_in_a_row_start_one_draft(chat: Chat):
    first = await chat.say("carol", WORDS)
    again = await chat.say("carol", WORDS)
    await chat.drafted.settle()

    assert first["drafted_id"] == again["drafted_id"]
    assert len(chat.drafter.asked) == 1


async def test_the_offered_ids_go_to_the_runtime_and_come_back_to_the_portal(chat: Chat):
    """C06: a reply's offered reaches the Portal, and the Portal's previous.offered reaches the
    runtime as it was sent, for the runtime to look up in the facts."""
    which = "Which workflow do you mean? Tap one, then say what to change."
    chat.answers.result = Answered(
        answer=FreeReplyAnswer(
            form="clarify",
            text=which,
            choices=["Weekly KAN bug list", "Weekly OPS bug list"],
            offered=["uc_kan", "uc_ops"],
        )
    )
    reply = await chat.say("carol", "Change the other one.")
    assert (reply["answer"], reply["offered"]) == ("reply", ["uc_kan", "uc_ops"])

    offered = ["uc_kan", "uc_ops"]
    previous = {"request": "Change the other one.", "kind": "reply_clarify", "offered": offered}
    r = await chat.client.post(
        ANSWER,
        json={"text": "The second one.", "previous": previous},
        headers={"X-Dev-User": "carol"},
    )
    assert r.status_code == 200, r.text
    sent = chat.answers.previous[-1]
    assert sent is not None and sent.offered == ["uc_kan", "uc_ops"]
