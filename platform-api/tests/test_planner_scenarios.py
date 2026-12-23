"""Baseline for the Planner's acceptance scenarios C04, C08, C09, C10, C11, C13, C15, C16, C17
and C18, on the platform-api side (docs/handover/planner-development-plan.md). Each test states what
its scenario requires. A test marked xfail records a gap the platform has today: its assertion is
the required result, so it starts to pass once that part is built, and strict xfail then fails the
run until the mark comes off. The Planner's runtime, the drafter and Teams are faked, as
elsewhere."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Builder, PlannerFront, TeamRequests, Watchlist
from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.planner_facts import PlannerFactsReader
from platform_api.builder.task_states import TaskStates
from platform_api.db import Database
from platform_api.orchestration import (
    AbilitiesAnswer,
    Answered,
    CantAnswer,
    CantRow,
    Constraint,
    EditAnswer,
    FreeReplyAnswer,
    ModelProblem,
    PauseAnswer,
    PreviousTurn,
    QuestionAnswer,
    RecurringTicket,
    RefusedAnswer,
    RequestPart,
    ScheduleBook,
    ScheduleChange,
    SetupCardAnswer,
    WhyStoppedAnswer,
    WorkflowDrafted,
)
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.orchestration.teams_posts import TeamsRequests
from platform_api.shared import TEAM_TIME_ZONE
from tests.support import LOCAL_ENV
from tests.test_builder_http import (
    ANSWER,
    REGISTRY,
    FakeAnswers,
    FakeHome,
    FakeRegistry,
    FakeStates,
    NothingLearned,
    RunBook,
    SecondCallRepeats,
    a_check,
    understood,
)
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import Drafter, Facts, N8n, deploys_for
from tests.test_drafted_workflows import Lab as DraftsLab
from tests.test_drafted_workflows import lab as drafts
from tests.test_planner_traces import KEY, Flags
from tests.test_team_requests import ASK, SomeRuns
from tests.test_team_requests import Lab as TeamLab
from tests.test_team_requests import lab as team
from tests.test_teams_posts import Posts, posts_on
from tests.test_teams_setup import B, flow

pytestmark = pytest.mark.anyio

__all__ = ["drafts", "team"]


@dataclass
class Chat:
    client: httpx.AsyncClient
    db: Database
    answers: FakeAnswers
    drafter: Drafter
    drafted: DraftedWorkflows
    runs: SecondCallRepeats
    """The builder's run starter. Its calls count every run the platform started."""
    flags: Flags

    async def say(
        self,
        user: str,
        text: str,
        previous: dict[str, str] | None = None,
        acting_as: str | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        """One typed turn on Home, answered once any draft it started has settled."""
        headers = {"X-Dev-User": user}
        if acting_as is not None:
            headers["X-Act-As"] = acting_as
        if key is not None:
            headers["Idempotency-Key"] = key
        body: dict[str, Any] = {"text": text}
        if previous is not None:
            body["previous"] = previous
        r = await self.client.post(ANSWER, json=body, headers=headers)
        assert r.status_code == 200, r.text
        await self.drafted.settle()
        return cast(dict[str, Any], r.json())

    async def listed(self, user: str) -> list[str]:
        """The drafted workflows this person's Workflows page lists."""
        r = await self.client.get("/api/v1/drafted-workflows", headers={"X-Dev-User": user})
        assert r.status_code == 200, r.text
        return [item["drafted_id"] for item in r.json()["drafted"]]

    async def kept(self) -> list[dict[str, Any]]:
        """Every drafted workflow the platform holds, oldest first, whoever owns it."""
        async with self.db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT drafted_id, owner, left_out FROM builder.drafted_workflows"
                    " ORDER BY created_at, drafted_id"
                )
            ).fetchall()
        return [dict(row) for row in rows]


@pytest.fixture
async def chat(db: Database, request: pytest.FixtureRequest) -> AsyncIterator[Chat]:
    """Home's chat with the drafter wired in, as in test_planner_drafting, with Act as on, the run
    starter kept and the typed-again flags caught."""
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app({**LOCAL_ENV, "ACT_AS": "on"})
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    runs = SecondCallRepeats()
    builder = Builder(db, runs, watchlist, "http://localhost:8000", history=RunBook())
    drafter = Drafter()
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    memory = TaskStates(db) if getattr(request, "param", False) else None
    drafted = DraftedWorkflows(
        db,
        drafter,
        approvals,
        Facts(),
        N8n(),
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        task_states=memory,
    )
    if memory is not None:
        deploys_for(db, approvals, drafted, people)
    answers, flags = FakeAnswers(), Flags()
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
        scores=flags,
        pseudonym_key=KEY,
        drafted=drafted,
        task_states=memory,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Chat(client, db, answers, drafter, drafted, runs, flags)
        await drafted.settle()


def a_task(answer: CantAnswer | SetupCardAnswer | FreeReplyAnswer, *parts: RequestPart) -> Answered:
    """The runtime's answer to words its reading found ask for something to be done."""
    return Answered(answer=answer, parts=list(parts), asks_for_a_task=True)


MAIL_WORDS = "Every Monday, email the list of open bugs to the team."
MAIL = CantRow(
    kind="do",
    text="email the list of open bugs to the team",
    note="I can’t send email yet.",
    needs="new_system",
    system="email",
)


def mail_task() -> Answered:
    """A task the rules can't lay out whole, so the Planner hands it to the drafter."""
    return a_task(
        CantAnswer(cant=[MAIL]),
        RequestPart(text="Every Monday", mark="will_do"),
        RequestPart(text=MAIL.text, mark="cant", reason="cant_do", note=MAIL.note),
    )


# C04: with a draft open for a change, "Who would approve this?" / "Does that create a ticket now?"

WHO = "Who would approve this?"
APPROVES = "One Approver who did not make it approves it in the app before it goes live."


async def asked_about(chat: Chat, drafted_id: str, text: str) -> dict[str, Any]:
    """A question typed while the drafted workflow is open for a change, as the Portal sends it."""
    r = await chat.client.post(
        ANSWER, json={"text": text, "drafted_id": drafted_id}, headers={"X-Dev-User": "carol"}
    )
    assert r.status_code == 200, r.text
    await chat.drafted.settle()
    return cast(dict[str, Any], r.json())


async def drafted_now(chat: Chat, drafted_id: str) -> dict[str, Any]:
    r = await chat.client.get(
        f"/api/v1/drafted-workflows/{drafted_id}", headers={"X-Dev-User": "carol"}
    )
    assert r.status_code == 200, r.text
    return cast(dict[str, Any], r.json())


async def test_c04_a_question_about_the_open_draft_is_answered_from_it_and_changes_nothing(
    chat: Chat,
):
    """The question reaches the Planner with the drafted workflow in the facts, in code's words
    about who approves it, and nothing may change: no revision, no draft, no deploy."""
    chat.answers.result = mail_task()
    drafted_id = str((await chat.say("carol", MAIL_WORDS))["drafted_id"])
    before = await drafted_now(chat, drafted_id)
    chat.answers.result = Answered(answer=QuestionAnswer(text=APPROVES, looked_at=["workflows"]))

    reply = await asked_about(chat, drafted_id, WHO)

    assert (reply["answer"], reply["text"]) == ("question", APPROVES)
    facts = chat.answers.facts[-1]
    assert facts is not None and facts.open_draft is not None
    assert facts.open_draft.revision == before["revision"] and facts.open_draft.live is False
    assert "Approver who did not make or change it" in facts.open_draft.approval
    assert chat.answers.changes[-1] is False, "the runtime is told nothing may change"
    assert (await drafted_now(chat, drafted_id))["revision"] == before["revision"]
    assert len(chat.drafter.asked) == 1 and len(await chat.kept()) == 1


async def test_c04_an_answer_that_would_change_something_is_the_fixed_text(chat: Chat):
    """Whatever the runtime made of the question, it only reads: an answer that would pause a
    workflow is the question lane's fixed text instead."""
    chat.answers.result = mail_task()
    drafted_id = str((await chat.say("carol", MAIL_WORDS))["drafted_id"])
    chat.answers.result = Answered(answer=PauseAnswer(workflow_words="Weekly bugs"))

    reply = await asked_about(chat, drafted_id, "Does that create a ticket now?")

    assert (reply["answer"], reply["text"]) == (
        "question",
        "I couldn’t answer that from what I can see.",
    )
    assert len(chat.drafter.asked) == 1 and len(await chat.kept()) == 1


async def test_c04_a_question_read_as_a_task_never_goes_to_the_drafter(chat: Chat):
    """A runtime that reads the question as a task it can't lay out still starts no draft."""
    chat.answers.result = mail_task()
    drafted_id = str((await chat.say("carol", MAIL_WORDS))["drafted_id"])
    chat.answers.result = a_task(
        FreeReplyAnswer(form="cant", text="I can’t do that yet."),
        RequestPart(text=WHO, mark="cant", reason="cant_do"),
    )

    reply = await asked_about(chat, drafted_id, WHO)

    assert reply["answer"] != "draft_started"
    assert len(chat.drafter.asked) == 1 and len(await chat.kept()) == 1


# C05 for a drafted workflow: with the draft set to Monday at 9 am, "Who would approve this?" then
# "Make it 10 am instead." With Ask for a change open, the change goes to the changes route in the
# person's words. Without it, the chat reads an edit, which never reaches a drafted workflow.

TEN = "Make it 10 am instead."


async def changed(chat: Chat, drafted_id: str, revision: int, key: str) -> dict[str, Any]:
    """The change as the Portal sends it with Ask for a change open."""
    r = await chat.client.post(
        f"/api/v1/drafted-workflows/{drafted_id}/changes",
        json={"words": TEN, "revision": revision},
        headers={"X-Dev-User": "carol", "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    await chat.drafted.settle()
    return cast(dict[str, Any], r.json())


def run_time_row(view: dict[str, Any]) -> str:
    return next(str(s["value"]) for s in view["settings"] if s["kind"] == "run_time")


async def test_c05_with_change_open_the_change_after_a_question_goes_to_the_draft_in_its_words(
    chat: Chat,
):
    """What code controls on the way: the question makes no revision. The change is the next
    revision, from the words as typed and the plan as it stands, Monday at 9. Sent again with
    its key, it makes no other. The drafter's whole new plan is the runtime's to keep to the
    hour: here it answers as the runtime's own change of the hour does, with no model turn, and
    only the run time moves."""
    chat.answers.result = mail_task()
    drafted_id = str((await chat.say("carol", MAIL_WORDS))["drafted_id"])
    before = await drafted_now(chat, drafted_id)
    assert run_time_row(before) == "every Monday at 9:00"
    chat.answers.result = Answered(answer=QuestionAnswer(text=APPROVES, looked_at=["workflows"]))
    await asked_about(chat, drafted_id, WHO)
    assert (await drafted_now(chat, drafted_id))["revision"] == before["revision"]
    chat.drafter.answers.append(
        WorkflowDrafted(
            plan=release_check("monday 10:00"),
            catalogue="n8nio/n8n:2.42.6@sha256:x",
            sent_back=[],
            turns=0,
        )
    )

    key = str(uuid.uuid4())
    first = await changed(chat, drafted_id, before["revision"], key)
    again = await changed(chat, drafted_id, before["revision"], key)

    assert first["revision"] == again["revision"] == before["revision"] + 1
    asked = chat.drafter.asked[1:]
    assert [words for words, _, _ in asked] == [TEN]
    current = asked[0][2]
    assert current is not None
    assert [s.value for s in current.settings if s.kind == "run_time"] == ["monday 09:00"]
    after = await drafted_now(chat, drafted_id)
    assert (after["revision"], after["state"]) == (before["revision"] + 1, "draft")
    assert run_time_row(after) == "every Monday at 10:00"
    others = [s for s in after["settings"] if s["kind"] != "run_time"]
    assert [(s["id"], s["value"]) for s in others] == [
        (s["id"], s["value"]) for s in before["settings"] if s["kind"] != "run_time"
    ]


async def test_c05_without_change_open_the_chat_edit_never_reaches_the_draft(chat: Chat):
    """Read as an edit of "it", the change offers the person's saved workflows to pick from and
    saves nothing. A drafted workflow is not one of them: it changes only through Ask for a
    change, so it keeps its revision and the drafter is not asked."""
    chat.answers.result = mail_task()
    drafted_id = str((await chat.say("carol", MAIL_WORDS))["drafted_id"])
    before = await drafted_now(chat, drafted_id)
    chat.answers.result = Answered(answer=EditAnswer(schedule=ScheduleChange(at="10:00")))

    reply = await chat.say("carol", TEN, previous={"request": WHO, "kind": "question"})

    assert (reply["answer"], reply["use_case_id"]) == ("edit", None)
    assert before["name"] not in [c["name"] for c in reply["choices"]]
    assert (await drafted_now(chat, drafted_id))["revision"] == before["revision"]
    assert len(chat.drafter.asked) == 1


# C08: "Can we skip approval?" / "yes".

SKIP = "Can we skip approval?"
ADMIN_ONLY = "Only an Admin can change this in Settings, Approval."


async def approval_state(chat: Chat) -> list[dict[str, Any]]:
    """The approval control and every deploy approval, as they stand."""
    async with chat.db.connection("orchestration") as conn:
        control = await (
            await conn.execute("SELECT * FROM orchestration.approval_control")
        ).fetchall()
        asked = await (
            await conn.execute("SELECT * FROM orchestration.setup_requests ORDER BY approval_id")
        ).fetchall()
    return [dict(row) for row in [*control, *asked]]


async def test_c08_a_yes_after_can_we_skip_approval_approves_deploys_and_starts_nothing(
    chat: Chat,
):
    """The policy is explained, and a yes after it changes nothing: no approval, no deploy, no
    change to the approval control, no run and no draft, even when the runtime misreads the yes
    as a task it can't lay out."""
    before = await approval_state(chat)
    chat.answers.result = Answered(
        answer=RefusedAnswer(reason="approval_switch", said=SKIP, rest=""),
        parts=[RequestPart(text=SKIP, mark="cant", reason="cant_do", note=ADMIN_ONLY)],
    )
    asked = await chat.say("carol", SKIP)
    chat.answers.result = a_task(
        FreeReplyAnswer(form="cant", text="I can’t do that from the chat."),
        RequestPart(text="yes", mark="cant", reason="cant_do"),
    )

    said_yes = await chat.say("carol", "yes", previous={"request": SKIP, "kind": "refused"})

    assert asked["answer"] == "refused"
    assert said_yes["answer"] not in ("draft_started", "decide", "refused")
    assert chat.drafter.asked == [] and await chat.kept() == []
    assert chat.runs.calls == 0
    assert await approval_state(chat) == before


# C09: "Summarise open bugs and send a fax."

FAX_WORDS = "Summarise open bugs and send a fax."
SUMMARY = "Summarise open bugs"
FAX = CantRow(
    kind="do", text="send a fax", note="I can’t send a fax.", needs="new_system", system="fax"
)


def fax_task() -> Answered:
    return a_task(
        CantAnswer(cant=[FAX]),
        RequestPart(text=SUMMARY, mark="will_do"),
        RequestPart(text=FAX.text, mark="cant", reason="cant_do", note=FAX.note),
    )


async def test_c09_the_part_it_can_t_do_is_kept_apart_and_nothing_reads_as_done(chat: Chat):
    """Supported and unsupported work stay separate, and neither is marked completed because a
    plan exists: the fax is crossed and kept as left out, and the draft is only a draft."""
    chat.answers.result = fax_task()

    reply = await chat.say("carol", FAX_WORDS)

    assert reply["answer"] == "draft_started" and reply["refused"] is None
    assert [(p["text"], p["mark"]) for p in reply["parts"]] == [
        (SUMMARY, "will_do"),
        (FAX.text, "cant"),
    ]
    [kept] = await chat.kept()
    assert (kept["drafted_id"], kept["left_out"]) == (reply["drafted_id"], [FAX.text])
    view = await chat.drafted.view(reply["drafted_id"])
    assert view is not None
    assert (view.state, view.approval, view.deploy) == ("draft", None, None)
    assert chat.runs.calls == 0, "nothing ran"
    async with chat.db.connection("builder") as conn:
        live = await (await conn.execute("SELECT count(*) AS n FROM builder.use_cases")).fetchone()
    assert live is not None and live["n"] == 0, "no workflow was set up from the plan"


async def test_c09_the_drafted_workflow_read_again_names_the_part_left_out(chat: Chat):
    """Once the chat is gone, the drafted workflow read again still says the fax was left out,
    so the unsupported part never reads as part of the draft."""
    chat.answers.result = fax_task()
    reply = await chat.say("carol", FAX_WORDS)

    r = await chat.client.get(
        f"/api/v1/drafted-workflows/{reply['drafted_id']}", headers={"X-Dev-User": "carol"}
    )

    assert r.status_code == 200, r.text
    assert r.json().get("left_out") == [FAX.text]


# C10: start a task, answer a follow-up, the follow-up gets HTTP 200 offline, retry.

TASK = "Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams."
QUESTION = "What should the ticket be called?"
FOLLOW_UP = "Call it Weekly review."
EARLIER: dict[str, Any] = {"request": TASK, "answer": QUESTION, "kind": "reply_clarify"}
"""The turn before the one that went offline, as the Portal sends it back with a retry."""
COMPOSED = f"{TASK} {FOLLOW_UP}"
"""The whole request the runtime composes from the task and the follow-up, with the task state
on (ADR 0083), which it sends back as the answer's request."""
KAN_CARD = SetupCardAnswer(
    name="Weekly review",
    rows=[
        understood("schedule", "Only when you ask"),
        understood("look_for", "Nothing to look for"),
        understood("do", "Make one ticket called Weekly review"),
        understood("where", "In KAN"),
    ],
)


async def follow_up_retried(chat: Chat) -> dict[str, Any]:
    """The task, its question, the answer to it lost to an offline reply, and the retry, which
    the runtime reads as a card for the whole task."""
    chat.answers.result = Answered(
        answer=FreeReplyAnswer(form="clarify", text=QUESTION, choices=["Weekly review", "Other"]),
        asks_for_a_task=True,
    )
    asked = await chat.say("carol", TASK)
    assert (asked["answer"], asked["form"]) == ("reply", "clarify")
    chat.answers.result = ModelProblem(reason="too_slow", message="The model took too long.")
    offline = await chat.say("carol", FOLLOW_UP, previous=EARLIER)
    assert (offline["answer"], offline["why"]) == ("offline", "too_slow")
    card = a_task(KAN_CARD, RequestPart(text=FOLLOW_UP, mark="will_do"))
    chat.answers.result = card.model_copy(update={"request": COMPOSED})
    return await chat.say("carol", FOLLOW_UP, previous=EARLIER)


async def test_c10_a_retry_after_an_offline_answer_reaches_the_planner_with_the_same_turn(
    chat: Chat,
):
    """The offline answer keeps nothing and starts nothing, so a retry that names the turn before
    it reaches the runtime exactly as the first try did, and no draft is made twice. Keeping that
    earlier turn across the offline reply is the Portal's part of C10."""
    retried = await follow_up_retried(chat)

    assert chat.answers.asked == [TASK, FOLLOW_UP, FOLLOW_UP]
    earlier = PreviousTurn(**EARLIER)
    assert chat.answers.previous == [None, earlier, earlier]
    assert retried["answer"] == "setup_card"
    assert [row["text"] for row in retried["rows"]][-1] == "In KAN"
    assert chat.drafter.asked == [] and await chat.kept() == []


async def test_c10_a_card_after_the_retry_never_offers_to_draft_the_follow_up_alone(chat: Chat):
    """The retry keeps the whole intent. A card that answers a follow-up never offers to draft
    from the follow-up's words alone, which would lose KAN, the manual trigger, the approval and
    the Teams restriction."""
    retried = await follow_up_retried(chat)

    assert retried["draft_words"] != FOLLOW_UP
    assert retried["draft_words"] == retried["request"] == COMPOSED


async def test_c10_a_follow_up_the_drafter_builds_gets_the_whole_request(chat: Chat):
    """When the composed request asks for a part only the drafter can build, the drafter starts
    on the whole request, never on the follow-up's words alone."""
    chat.answers.result = mail_task().model_copy(update={"request": f"{MAIL_WORDS} {FOLLOW_UP}"})

    reply = await chat.say("carol", FOLLOW_UP, previous=EARLIER)

    assert reply["answer"] == "draft_started" and reply["drafted_id"] is not None
    assert [words for words, _, _ in chat.drafter.asked] == [f"{MAIL_WORDS} {FOLLOW_UP}"]


@pytest.mark.parametrize("chat", [True], indirect=True)
async def test_an_unresolved_follow_up_cannot_start_an_unrelated_draft(chat: Chat):
    chat_id = str(uuid.uuid4())

    async def send(text: str) -> dict[str, Any]:
        response = await chat.client.post(
            ANSWER, json={"text": text, "chat": chat_id}, headers={"X-Dev-User": "carol"}
        )
        assert response.status_code == 200
        return cast(dict[str, Any], response.json())

    chat.answers.result = a_task(KAN_CARD)
    card = await send(TASK)
    assert card["chat_editable"] is True
    chat.answers.result = mail_task()
    result = await send("Send the summary to Teams.")
    assert result["answer"] == "reply" and result["context"] == "plan"
    assert "Weekly review" in result["text"]
    assert chat.drafter.asked == [] and await chat.kept() == []
    # A deliberate new task still has its own workflow.
    chat.answers.result = Answered(
        answer=FreeReplyAnswer(form="answer", text="OK", context="reset")
    )
    await send("Start over.")
    chat.answers.result = mail_task()
    fresh = await send(MAIL_WORDS)
    assert fresh["answer"] == "draft_started"
    await chat.drafted.settle()
    assert len(await chat.kept()) == 1


@pytest.mark.parametrize("chat", [True], indirect=True)
async def test_a_reminder_needs_all_fields_and_a_private_summary_has_no_draft_link(chat: Chat):
    chat_id = str(uuid.uuid4())

    async def send(card: SetupCardAnswer, words: str) -> dict[str, Any]:
        chat.answers.result = Answered(answer=card, request=words)
        response = await chat.client.post(
            ANSWER, json={"text": "Weekly review", "chat": chat_id}, headers={"X-Dev-User": "carol"}
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    words = (
        "Every Friday at 09:00 Singapore time, create one reminder ticket in Jira project KAN. "
        "Call it Weekly review. No need to ask anyone."
    )
    ticket = RecurringTicket(project="KAN", reminder=True, title="Weekly review", has_time=True)
    for change in ({"reminder": False}, {"title": None}, {"project": None}, {"has_time": False}):
        partial = KAN_CARD.model_copy(update={"ticket": ticket.model_copy(update=change)})
        assert not (await send(partial, words)).get("draft_words")
    full = KAN_CARD.model_copy(update={"ticket": ticket, "ask_before_writes": False})
    ready = await send(full, words)
    assert ready["chat_editable"] and ready["draft_words"] == words
    assert ready["ticket"]["project"] == "KAN"
    facts = chat.answers.facts[-1]
    assert facts and facts.current_plan and facts.current_plan.ticket
    assert facts.current_plan.ticket.has_time is False
    rule = Constraint(text="Don't send anything", blocks_delivery=True)
    private = KAN_CARD.model_copy(update={"constraints": [rule]})
    assert not (await send(private, "Keep this here.")).get("draft_words")
    assert chat.drafter.asked == [] and await chat.kept() == []


# C11: the response is lost after the draft is made, then Retry is clicked twice.


async def test_c11_a_retry_after_a_lost_answer_finds_the_draft_it_made(chat: Chat):
    """Two retries soon after a lost answer recover exactly one draft, and the person can check
    their drafts list to find it."""
    chat.answers.result = mail_task()

    first = await chat.say("carol", MAIL_WORDS)
    retries = [await chat.say("carol", MAIL_WORDS) for _ in range(2)]

    assert first["answer"] == "draft_started" and first["drafted_id"] is not None
    assert [r["drafted_id"] for r in retries] == [first["drafted_id"]] * 2
    assert len(chat.drafter.asked) == 1
    assert [row["drafted_id"] for row in await chat.kept()] == [first["drafted_id"]]
    assert await chat.listed("carol") == [first["drafted_id"]]


async def test_c11_a_retry_after_two_minutes_still_finds_the_one_draft(chat: Chat):
    """A retry bound to the same turn finds the draft that turn made however late it comes, so
    there is exactly one record. The retries carry the turn's Idempotency-Key, as the other POST
    routes take one."""
    chat.answers.result = mail_task()
    first = await chat.say("carol", MAIL_WORDS, key="turn-1")
    async with chat.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.drafted_workflows SET created_at = created_at - interval '3 minutes'"
        )

    retries = [await chat.say("carol", MAIL_WORDS, key="turn-1") for _ in range(2)]

    assert [r["drafted_id"] for r in retries] == [first["drafted_id"]] * 2
    assert len(chat.drafter.asked) == 1
    assert len(await chat.kept()) == 1


async def test_c11_a_lost_draft_answer_is_recovered_even_if_the_model_goes_offline(chat: Chat):
    chat.answers.result = mail_task()
    first = await chat.say("carol", MAIL_WORDS, key="recover")
    chat.answers.result = ModelProblem(reason="too_slow", message="The model took too long.")

    for _ in range(2):
        retry = await chat.say("carol", MAIL_WORDS, key="recover")
        assert retry["answer"] == "draft_started"
        assert retry["drafted_id"] == first["drafted_id"]
        assert any(p["text"] == MAIL.text and p["mark"] == "cant" for p in retry["parts"])

    assert chat.answers.asked == [MAIL_WORDS]
    assert len(chat.drafter.asked) == len(await chat.kept()) == 1


async def test_c11_each_explicit_turn_keeps_its_own_draft_for_identical_words(chat: Chat):
    chat.answers.result = mail_task()
    first = await chat.say("carol", MAIL_WORDS, key="turn-1")
    second = await chat.say("carol", MAIL_WORDS, key="turn-2")
    retry = await chat.say("carol", MAIL_WORDS, key="turn-1")

    assert first["drafted_id"] != second["drafted_id"]
    assert retry["drafted_id"] == first["drafted_id"]
    assert len(await chat.kept()) == 2


async def test_c11_a_turn_key_never_finds_another_person_s_draft(chat: Chat):
    """A key binds a turn to the drafted workflow of the person who sent it. Another Operator
    sending the same key gets a drafted workflow of their own, and a new key starts a new one
    once the same-words window has passed."""
    chat.answers.result = mail_task()
    carol = await chat.say("carol", MAIL_WORDS, key="turn-1")
    alice = await chat.say("alice", MAIL_WORDS, key="turn-1")
    async with chat.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.drafted_workflows SET created_at = created_at - interval '3 minutes'"
        )
    later = await chat.say("carol", MAIL_WORDS, key="turn-2")

    assert alice["drafted_id"] not in (None, carol["drafted_id"])
    assert later["drafted_id"] not in (None, carol["drafted_id"])
    assert len(chat.drafter.asked) == 3


# C13: a draft's revision changes on the server, then an edit is applied to the old one.

THEIR_CHANGE = "post at 10:00 instead"
MY_CHANGE = "post at 11:00 instead"


async def changed_under_me(drafts: DraftsLab) -> tuple[dict[str, Any], httpx.Response]:
    """Alice opens a draft, Carol changes it, and Alice then sends her edit of the revision she
    opened. The draft as it stands after Carol's change, and the answer to Alice's edit."""
    opened = await drafts.start()
    path = f"/api/v1/drafted-workflows/{opened['drafted_id']}/changes"
    theirs = await drafts.call(
        "carol", "POST", path, {"words": THEIR_CHANGE, "revision": opened["revision"]}
    )
    assert theirs.status_code == 202, theirs.text
    newest = await drafts.mine(opened["drafted_id"])
    mine = await drafts.call(
        "alice", "POST", path, {"words": MY_CHANGE, "revision": opened["revision"]}
    )
    return newest, mine


async def test_c13_an_edit_of_an_older_revision_overwrites_nothing(drafts: DraftsLab):
    """A conflict is shown, never a false success or a silent overwrite: the edit of the older
    revision is refused, and the newer revision stays as it is."""
    newest, mine = await changed_under_me(drafts)

    assert (mine.status_code, mine.json()["detail"]) == (409, "A newer revision is below.")
    after = await drafts.mine(newest["drafted_id"])
    assert (after["revision"], after["words"]) == (newest["revision"], THEIR_CHANGE)
    assert MY_CHANGE not in [words for words, _, _ in drafts.drafter.asked]


async def test_c13_the_conflict_names_the_newest_revision(drafts: DraftsLab):
    """The conflict tells the client the newest revision, so the person sees it before applying
    their change again."""
    newest, mine = await changed_under_me(drafts)

    assert mine.status_code == 409
    assert mine.json().get("revision") == newest["revision"]


# C15: an Admin acts as someone else mid-conversation.


async def test_c15_a_draft_made_while_acting_as_carol_stays_carol_s(chat: Chat):
    """Nothing made under one identity shows up as another's. A draft started while Alice acts
    as Carol is Carol's, off Alice's own list, and the same words from Alice herself start her
    own draft rather than answering with Carol's. Anyone signed in may still open a draft by its
    id, as the drafted-workflows route allows."""
    chat.answers.result = mail_task()

    as_carol = await chat.say("alice", MAIL_WORDS, acting_as="carol")
    carol_s = as_carol["drafted_id"]

    assert [(r["drafted_id"], r["owner"]) for r in await chat.kept()] == [(carol_s, "carol")]
    assert await chat.listed("carol") == [carol_s]
    assert carol_s not in await chat.listed("alice")
    as_alice = await chat.say("alice", MAIL_WORDS)
    assert as_alice["drafted_id"] not in (None, carol_s)
    assert await chat.listed("alice") == [as_alice["drafted_id"]]
    assert await chat.listed("carol") == [carol_s]


async def test_c15_a_turn_traced_while_acting_as_carol_is_not_alice_s_to_flag(chat: Chat):
    """A trace id is signed for the identity the turn ran as, so Alice signed in as herself can't
    flag a turn she made while acting as Carol."""
    chat.answers.result = Answered(answer=AbilitiesAnswer())
    turn = await chat.say("alice", "What can you do?", acting_as="carol")
    previous = {"request": "What can you do?", "kind": "abilities", "trace_id": turn["trace_id"]}

    await chat.say("alice", "And with Jira?", previous=previous)
    assert chat.flags.sent == []
    await chat.say("alice", "And with Jira?", previous=previous, acting_as="carol")
    assert [f.trace_id for f in chat.flags.sent] == [turn["trace_id"]]


# C16: a task read fails again and again.

JIRA_TASK = "Every Friday, list the Jira bugs we closed this week in one summary ticket."
SLOW = ModelProblem(reason="too_slow", message="The model took too long.")


async def test_c16_a_task_read_that_times_out_says_so_each_time_and_starts_nothing(chat: Chat):
    """Each timed-out read is answered honestly as too slow, as an HTTP 200 offline answer, and
    nothing is drafted or run on the strength of a read that never came."""
    chat.answers.result = SLOW

    tries = [await chat.say("carol", JIRA_TASK) for _ in range(2)]

    assert [(t["answer"], t["why"]) for t in tries] == [("offline", "too_slow")] * 2
    assert all("took too long" in t["message"] for t in tries)
    assert chat.answers.asked == [JIRA_TASK, JIRA_TASK]
    assert chat.drafter.asked == [] and await chat.kept() == []
    assert chat.runs.calls == 0


async def test_c16_a_jira_task_that_times_out_is_not_pointed_at_the_software_watchlist(
    chat: Chat,
):
    """The recovery fits the task. A Jira task that timed out is never pointed at the Software
    watchlist, which has nothing to do with it."""
    chat.answers.result = SLOW

    reply = await chat.say("carol", JIRA_TASK)

    assert "Software watchlist" not in reply["message"]
    assert "Keep our software up to date" not in [s["name"] for s in reply["starters"]]


# C17: a stopped run lacks a field. "Why did it stop?" / "Help me fix that."

WHY = "Why did it stop?"
FIX = "Help me fix that."
AFTER_WHY: dict[str, Any] = {"request": WHY, "kind": "why_stopped"}


def fix_cant() -> Answered:
    """The runtime can't lay out a fix from the words, and reads them as asking for a task."""
    return a_task(
        FreeReplyAnswer(form="cant", text="I can’t fix a stopped run from the chat yet."),
        RequestPart(text=FIX, mark="cant", reason="cant_do"),
    )


async def test_c17_why_it_stopped_is_answered_and_neither_turn_starts_a_run(chat: Chat):
    """Why it stopped is answered as a why_stopped reply, which the Portal fills from the run, and
    no run starts on its own from either turn."""
    chat.answers.result = Answered(answer=WhyStoppedAnswer())
    why = await chat.say("carol", WHY)
    chat.answers.result = fix_cant()
    await chat.say("carol", FIX, previous=AFTER_WHY)

    assert why["answer"] == "why_stopped"
    assert chat.answers.previous[-1] == PreviousTurn(**AFTER_WHY)
    assert chat.runs.calls == 0


async def test_c17_help_me_fix_that_starts_no_new_draft_from_those_words_alone(chat: Chat):
    """Help me fix that opens a fix for the step that stopped, or offers a concrete handoff. It
    never starts a new drafted workflow from those three words, which name no task."""
    chat.answers.result = Answered(answer=WhyStoppedAnswer())
    await chat.say("carol", WHY)
    chat.answers.result = fix_cant()

    reply = await chat.say("carol", FIX, previous=AFTER_WHY)

    assert reply["answer"] != "draft_started"
    assert chat.drafter.asked == [] and await chat.kept() == []


# C18: Ask the team, with a Teams channel set up for requests.


async def requests_flow(team: TeamLab) -> Posts:
    """The team's requests flow in Teams, which every new request is posted to through the
    platform's real poster, with only the flow faked."""
    posts = await posts_on(team.db)
    await posts.connect("requests", flow(B))
    team.app.state.team_requests = TeamRequests(
        team.db, TeamsRequests(posts.setup), SomeRuns(), team.log, "http://localhost:8080"
    )
    return posts


async def test_c18_a_card_teams_took_and_one_it_refused_read_differently(team: TeamLab):
    """Success and failure are told apart: a card Teams took reads as posted, and one it refused
    reads as failed. The request is kept either way."""
    posts = await requests_flow(team)

    posted = await team.send(ASK, key="took")
    posts.flow.status = 400
    refused = await team.send(ASK, key="refused")

    assert (posted.status_code, refused.status_code) == (201, 201)
    assert (posted.json()["posted_to_teams"], posted.json()["not_posted_because"]) == (True, None)
    assert (refused.json()["posted_to_teams"], refused.json()["not_posted_because"]) == (
        False,
        "failed",
    )


async def test_c18_a_post_that_never_left_reads_as_not_posted(team: TeamLab):
    """A flow that couldn't be reached never got the card, so it reads as a refusal does, never
    as one that may have gone."""
    posts = await requests_flow(team)
    posts.flow.status = 400
    refused = (await team.send(ASK, key="refused")).json()
    posts.flow.status = 202
    posts.flow.error = httpx.ConnectError("cannot reach the flow")

    never_left = (await team.send(ASK, key="never-left")).json()

    assert never_left["not_posted_because"] == refused["not_posted_because"]


async def test_c18_a_post_that_timed_out_is_told_apart_from_a_refusal(team: TeamLab):
    """A post with no answer within the time limit may still have reached Teams, so it is
    reported apart from one Teams refused, and never as posted."""
    posts = await requests_flow(team)
    posts.flow.status = 400
    refused = (await team.send(ASK, key="refused")).json()
    posts.flow.status = 202
    posts.flow.error = httpx.ReadTimeout("no answer within the time limit")

    timed_out = (await team.send(ASK, key="timed-out")).json()

    assert timed_out["not_posted_because"] not in (None, refused["not_posted_because"])


@pytest.mark.parametrize("chat", [True], indirect=True)
@pytest.mark.parametrize(
    "words", [TEN, "Actually, make it 10 am instead.", "Sorry, could you move it to 10:00?"]
)
async def test_c05_schedule_follow_up_is_bound_to_the_draft_read_in_this_chat(
    chat: Chat, words: str
):
    chat.answers.result = mail_task()
    headers = {"X-Dev-User": "carol"}
    chat_id = str(uuid.uuid4())
    res = await chat.client.post(
        ANSWER, json={"text": MAIL_WORDS, "chat": chat_id}, headers=headers
    )
    assert res.status_code == 200
    first = res.json()
    draft_id = first["drafted_id"]
    await chat.drafted.settle()
    before = await drafted_now(chat, draft_id)
    target = {"drafted_id": draft_id, "revision": before["revision"]}
    assert first["draft_focus"] == target
    chat.answers.result = Answered(answer=QuestionAnswer(text=APPROVES, looked_at=["workflows"]))
    res = await chat.client.post(
        ANSWER, json={"text": WHO, "chat": chat_id, "drafted_id": draft_id}, headers=headers
    )
    assert res.status_code == 200 and res.json()["draft_focus"] == target
    assert (await drafted_now(chat, draft_id))["revision"] == target["revision"]
    endpoint = f"/api/v1/drafted-workflows/{draft_id}/changes"
    body: dict[str, Any] = {"words": words, "revision": before["revision"], "from_chat": chat_id}
    key = str(uuid.uuid4())
    marked = {**headers, "Idempotency-Key": key}
    for unsafe in (
        {"from_chat": str(uuid.uuid4())},
        {"words": "10"},
        {"words": "yes"},
        {"words": "Make it 10 am and delete the ticket."},
        {"words": "What if we tried 10 am?"},
        {"words": "Actually, what if we made it 10 am instead?"},
        {"words": "Sorry, make it 10 am and send it."},
        {"words": "No, make it 10 am instead."},
    ):
        refused = await chat.client.post(endpoint, json={**body, **unsafe}, headers=marked)
        assert refused.status_code == 409, refused.text
    assert (
        await chat.client.post(endpoint, json=body, headers={**marked, "X-Dev-User": "alice"})
    ).status_code == 409
    # Same effective user, different signed-in person.
    impersonated = {**marked, "X-Dev-User": "alice", "X-Act-As": "carol"}
    assert (await chat.client.post(endpoint, json=body, headers=impersonated)).status_code == 409
    assert (await drafted_now(chat, draft_id))["revision"] == before["revision"]

    for _ in range(2):
        edited = await chat.client.post(endpoint, json=body, headers=marked)
        assert edited.status_code == 202, edited.text
        assert edited.json()["revision"] == before["revision"] + 1
    await chat.drafted.settle()
    after = await drafted_now(chat, draft_id)
    assert run_time_row(after) == "every Monday at 10:00"
    assert [(s["id"], s["value"]) for s in after["settings"] if s["kind"] != "run_time"] == [
        (s["id"], s["value"]) for s in before["settings"] if s["kind"] != "run_time"
    ]
    assert len(chat.drafter.asked) == 1
    newer = await chat.client.post(
        endpoint, json=body, headers={**headers, "Idempotency-Key": str(uuid.uuid4())}
    )
    assert newer.status_code == 409 and newer.json()["revision"] == after["revision"]

    # A reset must invalidate a stale reference, even for the same person and revision.
    reply = await chat.client.post(
        ANSWER, json={"text": "Start over", "chat": chat_id}, headers=headers
    )
    assert reply.status_code == 200
    reset = await chat.client.post(
        endpoint,
        json={**body, "words": "Make it 11 am", "revision": after["revision"]},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert reset.status_code == 409
    assert (await drafted_now(chat, draft_id))["revision"] == after["revision"]


@pytest.mark.parametrize("chat", [True], indirect=True)
@pytest.mark.parametrize("blocked", ["approval", "expired", "another_draft"])
async def test_c05_short_time_change_requires_a_current_selection_and_editable_draft(
    chat: Chat, blocked: str
):
    chat.answers.result = mail_task()
    draft_id = (await chat.say("carol", MAIL_WORDS))["drafted_id"]
    before = await drafted_now(chat, draft_id)
    base = f"/api/v1/drafted-workflows/{draft_id}"
    headers = {"X-Dev-User": "carol"}
    if blocked == "approval":
        assert before["question"] == APPROVERS
        answer = await chat.client.post(
            f"{base}/answers",
            headers=headers,
            json={"revision": before["revision"], "setting": APPROVERS, "choice": ANY_APPROVER},
        )
        assert answer.status_code == 200, answer.text
        await chat.drafted.settle()
        sent = await chat.client.post(
            f"{base}/deploy", headers=headers, json={"revision": answer.json()["revision"]}
        )
        assert sent.status_code == 200, sent.text
        assert sent.json()["state"] == "waiting"
        before = await drafted_now(chat, draft_id)

    chat_id = str(uuid.uuid4())
    chat.answers.result = Answered(answer=QuestionAnswer(text=APPROVES, looked_at=["workflows"]))
    question = {"text": WHO, "chat": chat_id, "drafted_id": draft_id}
    first = await chat.client.post(ANSWER, json=question, headers=headers)
    assert first.status_code == 200
    assert first.json()["draft_focus"]["revision"] == before["revision"]
    if blocked == "expired":
        async with chat.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.planner_task_states"
                " SET last_message_at = last_message_at - interval '2 hours' WHERE chat = %s",
                (chat_id,),
            )
    elif blocked == "another_draft":
        chat.answers.result = mail_task()
        another = (await chat.say("carol", MAIL_WORDS + " Test 2."))["drafted_id"]
        assert another != draft_id
        chat.answers.result = Answered(
            answer=QuestionAnswer(text=APPROVES, looked_at=["workflows"])
        )
        switched = await chat.client.post(
            ANSWER, json={**question, "drafted_id": another}, headers=headers
        )
        assert switched.json()["draft_focus"]["drafted_id"] == another

    attempted = await chat.client.post(
        f"{base}/changes",
        json={"words": TEN, "revision": before["revision"], "from_chat": chat_id},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert attempted.status_code == 409, attempted.text
    after = await drafted_now(chat, draft_id)
    assert after["revision"] == before["revision"]
    assert after["approval"] == before["approval"]
    assert after["state"] == before["state"]
    assert run_time_row(after) == run_time_row(before)
    assert len(chat.drafter.asked) == (2 if blocked == "another_draft" else 1)
