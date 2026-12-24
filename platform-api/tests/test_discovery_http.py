"""Exercise the authenticated Planner, real state and both builders with disposable systems."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder import Builder, PlannerFront, Watchlist
from platform_api.builder.discovery import Discovery
from platform_api.builder.discovery_lookup import DiscoveryLookup
from platform_api.builder.discovery_store import DiscoveryStore
from platform_api.builder.drafted_workflows import KEY_PASTED, DraftedWorkflows
from platform_api.builder.models import FoundProjects, ProjectGuess
from platform_api.builder.planner_facts import PlannerFactsReader
from platform_api.builder.task_states import TaskStates
from platform_api.db import Database
from platform_api.orchestration import (
    Answered,
    ApprovalControl,
    DiscoveryPlan,
    DiscoveryReading,
    QuestionAnswer,
    ScheduleBook,
    WatchlistScheduleFact,
)
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.settings import settings_from_env
from platform_api.shared import TEAM_TIME_ZONE
from platform_api.wiring import node_writes
from tests.fake_n8n import FakeN8n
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
)
from tests.test_deploy_approvals import Channel
from tests.test_drafted_workflows import Drafter, Facts, N8n
from tests.test_n8n_builder import Drafts
from tests.test_system_github import GitHub, Row, reader

pytestmark = pytest.mark.anyio
CREATE = "/api/v1/planner/drafts"
CHAT = "03866454-98e6-4fe0-a489-312382000023"
REPO = "kubernetes/kubernetes"
GOAL = DiscoveryPlan(kind="release", request="Check releases", subject=REPO)
READY = GOAL.model_copy(
    update={"outcome": "ticket", "ask": True, "project": "KAN", "day": "monday", "at": "10:05"}
)
PLAIN = QuestionAnswer(text="I’ve recorded that.", looked_at=[])


def event(reply: dict[str, Any], action: str = "message") -> dict[str, Any]:
    return {"plan_id": reply["plan_id"], "revision": reply["revision"], "action": action}


def endorsement(reply: dict[str, Any]) -> dict[str, Any]:
    return {
        "chat": CHAT,
        "plan_id": reply["plan_id"],
        "revision": reply["revision"],
        "review_id": reply["review_id"],
    }


@dataclass
class Home:
    client: httpx.AsyncClient
    front: PlannerFront
    answers: FakeAnswers
    github: GitHub
    n8n: N8n
    builder: Builder
    drafted: DraftedWorkflows
    drafter: Drafter
    projects: dict[str, str]

    def read(self, plan: DiscoveryPlan, *, side: bool = False, uncertain: bool = False) -> None:
        self.answers.result = Answered(
            answer=PLAIN,
            discovery=DiscoveryReading(plan=plan, side=side, uncertain=uncertain),
        )

    async def post(
        self,
        path: str,
        body: dict[str, Any],
        key: str | None = None,
        *,
        status: int = 200,
        who: str = "carol",
    ) -> dict[str, Any]:
        headers = {"X-Dev-User": who, "Idempotency-Key": key or str(uuid4())}
        response = await self.client.post(path, json=body, headers=headers)
        assert response.status_code == status, response.text
        return response.json()

    async def say(
        self,
        text: str,
        current: dict[str, Any] | None = None,
        action: str = "message",
        key: str | None = None,
        status: int = 200,
    ) -> dict[str, Any]:
        gesture = event(current, action) if current else {"action": action}
        body = {"text": text, "chat": CHAT, "discovery": gesture}
        return await self.post(ANSWER, body, key, status=status)


def repository(number: int) -> GitHub:
    return GitHub(answer=lambda _: httpx.Response(200, json={"id": number, "full_name": REPO}))


@pytest.fixture
async def home(db: Database) -> AsyncIterator[Home]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    settings = settings_from_env({**LOCAL_ENV, "WATCHLIST_JIRA_PROJECT": "KAN"})
    gh = repository(42)
    github = reader(Row(None), gh, GitHub())
    n8n = N8n()
    watchlist = Watchlist(db, NothingLearned(), ScheduleBook(db))
    builder = Builder(
        db,
        SecondCallRepeats(),
        watchlist,
        "https://portal.example",
        n8n=Drafts(FakeN8n(), db),
        writes=node_writes(settings),
        history=RunBook(),
        github=github,
    )
    tasks = TaskStates(db)
    drafter = Drafter()
    approvals = DeployApprovals(db, Channel(), people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db,
        drafter,
        approvals,
        Facts(),
        n8n,
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        task_states=tasks,
    )
    answers = FakeAnswers()
    states = FakeStates(*(a_check(c) for c in ("jira", "github", "model", "teams")))
    projects = {"KAN": "Kanban", "OTHER": "Read access only"}

    async def available() -> dict[str, str]:
        return projects

    lookup = DiscoveryLookup(
        builder,
        watchlist,
        github,
        available,
        states,
        ApprovalControl(db, people),
        TEAM_TIME_ZONE.key,
        layout_ready=True,
    )
    discovery = Discovery(DiscoveryStore(db), lookup, drafted, tasks, frozenset({"carol"}))
    front = PlannerFront(
        answers,
        builder,
        watchlist,
        FakeRegistry(REGISTRY),
        states,
        PlannerFactsReader(watchlist, builder, FakeHome()),
        drafted=drafted,
        task_states=tasks,
        discovery=discovery,
    )
    app.state.planner_front = front
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Home(client, front, answers, gh, n8n, builder, drafted, drafter, projects)
    await drafted.settle()
    await github.close()


async def test_an_operator_can_ask_for_the_checked_details_without_changing_the_plan(home: Home):
    partial = READY.model_copy(update={"day": None, "at": None})
    home.read(partial)
    start = await home.say("Use this repository and project")
    home.read(partial, side=True)
    recap = await home.say("What have we got so far?", start)
    assert recap["field"] == "schedule" and recap["revision"] == start["revision"]
    assert REPO in recap["message"] and "KAN" in recap["message"]
    assert "10:05" not in recap["message"]
    home.read(READY)
    review = await home.say("Every Monday at 10:05", recap)
    home.read(READY, side=True)
    explanation = await home.say("Can you explain what this workflow does?", review)
    assert explanation["review_id"] == review["review_id"] and review["review_id"]
    assert REPO in explanation["message"] and "10:05" in explanation["message"]
    assert not await home.builder.names_in_use()


async def test_a_preview_belongs_only_to_its_reply_and_a_pick_is_a_normal_change(home: Home):
    home.read(READY)
    current = await home.say("Watch this repository")
    assert current["review_id"] and "schedule_preview" not in current
    proposed = WatchlistScheduleFact(day="friday", at="09:50")
    home.answers.result = Answered(
        answer=PLAIN,
        discovery=DiscoveryReading(
            plan=READY,
            message="It would run every Friday at 09:50.",
            side=True,
            schedule_preview=proposed,
        ),
    )
    key = str(uuid4())
    preview = await home.say("What if we moved it to Friday at 09:50?", current, key=key)
    assert preview["schedule_preview"] == proposed.model_dump()
    assert endorsement(preview) == endorsement(current)
    assert preview["facts"] == current["facts"]
    home.read(READY, side=True)
    assert await home.say("What if we moved it to Friday at 09:50?", current, key=key) == preview
    recap = await home.say("Remind me what we decided.", preview)
    assert endorsement(recap) == endorsement(current) and "schedule_preview" not in recap
    home.read(READY.model_copy(update=proposed.model_dump()))
    picked = await home.say("Every Friday at 09:50", preview, "schedule")
    assert picked["day"] == "friday" and picked["at"] == "09:50"
    assert "Friday at 09:50" in picked["message"] and "10:05" not in picked["message"]
    assert picked["revision"] == current["revision"] + 1 and "schedule_preview" not in picked
    assert picked["review_id"] and picked["review_id"] != current["review_id"]
    await home.say("Every Monday at 10:05", preview, "schedule", status=409)
    assert not await home.builder.names_in_use()


@pytest.mark.parametrize("reason", ["editing", "different", "uncertain", "same", "missing"])
async def test_only_a_checked_alternative_on_the_unchanged_plan_offers_a_pick(
    home: Home, reason: str
):
    plan = READY.model_copy(update={"at": None}) if reason == "missing" else READY
    home.read(plan)
    current = await home.say("Watch this repository")
    home.answers.result = Answered(
        answer=PLAIN,
        discovery=DiscoveryReading(
            plan=plan.model_copy(update={"ask": False}) if reason == "different" else plan,
            side=reason != "editing",
            uncertain=reason == "uncertain",
            message="A possible time.",
            schedule_preview=WatchlistScheduleFact(
                day="monday", at="10:05" if reason == "same" else "10:30"
            ),
        ),
    )
    changed = await home.say("What if we ran this later?", current)
    assert "schedule_preview" not in changed
    assert endorsement(changed) == endorsement(current)
    assert not await home.builder.names_in_use()


async def test_pausing_one_kind_of_plan_retires_its_review_and_preserves_receipts(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    words = "Draft an n8n workflow to report changes on Monday at 09:00."
    home.read(DiscoveryPlan(kind="general", request=words, day="monday", at="09:00"))
    offered = await home.say(words)
    assert offered["review_id"] and not home.drafter.asked
    discovery = home.front.discovery
    assert discovery
    original = discovery._lookup
    release_only = replace(original, routes=frozenset({"release"}))
    monkeypatch.setattr(discovery, "_lookup", release_only)
    paused = await home.post(CREATE, endorsement(offered))
    assert paused["field"] == "route" and paused["blocked"] and not paused["review_id"]
    assert not home.drafter.asked and not await home.builder.names_in_use()
    monkeypatch.setattr(discovery, "_lookup", original)
    await home.post(CREATE, endorsement(offered), status=409)
    refreshed = await home.say("Check again", paused, "refresh")
    assert refreshed["review_id"] and refreshed["review_id"] != offered["review_id"]
    accepted = await home.post(CREATE, endorsement(refreshed), "draft-once")
    assert accepted["drafted_id"]
    monkeypatch.setattr(discovery, "_lookup", release_only)
    found = await home.post(CREATE, endorsement(refreshed), "draft-once")
    assert found["drafted_id"] == accepted["drafted_id"]
    await home.drafted.settle()
    assert len(home.drafter.asked) == 1


async def test_operator_rollout_is_checked_on_the_server_before_interpretation(home: Home):
    for who in ("alice", "bob", "carol"):
        response = await home.client.get("/api/v1/me", headers={"X-Dev-User": who})
        assert response.status_code == 200
        assert response.json().get("planner_discovery", False) == (who == "carol")
    await home.post(
        ANSWER, {"chat": CHAT, "text": "Plan it", "discovery": {}}, who="alice", status=409
    )
    assert not home.answers.asked


@pytest.mark.parametrize("reviewed", [True, False])
async def test_a_single_search_result_is_still_a_choice(
    home: Home, reviewed: bool, monkeypatch: pytest.MonkeyPatch
):
    async def find(self: Watchlist, name: str) -> FoundProjects:
        assert name == "Kubernetes"
        return FoundProjects(
            matches=[
                ProjectGuess(
                    repo=REPO,
                    what="Container orchestration",
                    why="Matched the name.",
                    releases="published",
                    newest="v1.34.1",
                    already_listed=None,
                    found_by="reviewed_list" if reviewed else "github_search",
                )
            ]
        )

    monkeypatch.setattr(Watchlist, "find", find)
    home.read(GOAL.model_copy(update={"subject": "Kubernetes"}))
    result = await home.say("Check Kubernetes releases")
    if not reviewed:
        assert result["field"] == "source" and not result["review_id"]
        assert result["choices"] == [{"value": REPO, "label": "Container orchestration"}]
        assert not home.github.seen
        result = await home.say(REPO, result, "repository")
        assert len(home.answers.asked) == 1
    assert result["field"] == "outcome"
    assert result["facts"][0]["value"] == REPO
    assert len(home.github.seen) == 1


async def test_one_question_then_a_review_without_allocating_a_draft(home: Home):
    home.read(GOAL)
    first = await home.say("Check Kubernetes releases", key="opening")
    assert first["answer"] == "discovery"
    assert first["field"] == "outcome"
    assert first["review_id"] is None
    assert await home.say("Check Kubernetes releases", key="opening") == first
    assert len(home.answers.asked) == 1
    await home.say("A different request", key="opening", status=409)
    home.read(READY.model_copy(update={"project": None}))
    asked = await home.say("Create a ticket after approval every Monday at 10:05", first)
    prior = home.answers.facts[-1]
    assert prior and prior.discovery and prior.discovery.plan == GOAL
    assert asked["field"] == "project"
    assert asked["choices"] == [{"value": "KAN", "label": "Kanban"}]
    review = await home.say("KAN", asked, "project")
    assert review["review_id"] and review["question"] is None
    assert "10:05" in review["message"] and "KAN" in review["message"]
    assert len(home.answers.asked) == 2
    pasted = "sk-" + "ant-api03-" + "a" * 12
    protected = await home.say(pasted, review)
    assert protected["message"] == KEY_PASTED
    assert endorsement(protected) == endorsement(review)
    assert len(home.answers.asked) == 2
    # Even a misbehaving reader cannot edit an acknowledged side question.
    home.read(GOAL, side=True)
    side = await home.say("Yes, create the draft", review)
    assert endorsement(side) == endorsement(review)
    assert side["facts"] == review["facts"]
    assert not await home.builder.names_in_use()
    assert not home.drafter.asked and not home.n8n.sent


async def test_correction_retires_a_review_and_stale_tab_recovers(home: Home):
    home.read(READY)
    review = await home.say("Monday Jira ticket in KAN")
    home.read(READY.model_copy(update={"day": "friday"}))
    corrected = await home.say("Actually make that Friday", review)
    assert corrected["revision"] == review["revision"] + 1
    assert corrected["review_id"] != review["review_id"]
    await home.say("Monday", review, status=409)
    await home.post(CREATE, endorsement(review), status=409)
    latest = await home.say("Refresh", review, "refresh")
    assert endorsement(latest) == endorsement(corrected)
    await home.post(ANSWER, {"chat": CHAT, "text": "Draft a workflow to send mail"}, status=409)
    closed = await home.say("Cancel", latest, "cancel")
    assert closed["answer"] == "question"
    await home.post(CREATE, endorsement(latest), status=409)
    assert not await home.builder.names_in_use()


async def test_resume_shows_the_actual_plan_before_asking_about_a_notice(home: Home):
    plan = READY.model_copy(update={"no_teams": True})
    home.read(plan)
    first = await home.say("No Teams updates, and ask for approval")
    proposed = WatchlistScheduleFact(day="friday", at="09:50")
    home.answers.result = Answered(
        answer=PLAIN,
        discovery=DiscoveryReading(
            plan=plan, message="Friday at 09:50?", side=True, schedule_preview=proposed
        ),
    )
    preview = await home.say("What if we switched to Friday?", first)
    assert preview["schedule_preview"] == proposed.model_dump()

    resumed = await home.say("Refresh my plan.", action="refresh", key="resume-once")
    assert resumed == await home.say("Refresh my plan.", action="refresh", key="resume-once")
    assert endorsement(resumed) == endorsement(first)
    assert resumed["facts"] == first["facts"] and resumed["question"] == first["question"]
    assert resumed["field"] == "notice" and not resumed["allow_notice"]
    assert "schedule_preview" not in resumed
    for detail in (REPO, "KAN", "Monday at 10:05", "an Approver must agree", "No Teams posts"):
        assert detail in resumed["message"]
    assert resumed["message"].startswith("Every Monday at 10:05")
    assert "09:50" not in resumed["message"]
    assert not await home.builder.names_in_use()

    allowed = await home.say("Allow only that notice", resumed, "allow_notice")
    reviewed = await home.say("Refresh my plan.", action="refresh")
    assert endorsement(reviewed) == endorsement(allowed)
    assert reviewed["allow_notice"] and reviewed["review_id"]
    assert "Only the approval notice" in reviewed["message"]
    assert "No Teams posts" not in reviewed["message"]


async def test_stalls_and_notice_permission_are_scoped_to_the_current_plan(home: Home):
    plan = READY.model_copy(update={"no_teams": True})
    home.read(plan)
    first = await home.say("No Teams updates, and ask for approval", key="both")
    assert first["field"] == "notice" and first["blocked"]
    home.read(plan, uncertain=True)
    once = await home.say("I’m not sure", first)
    twice = await home.say("I don’t know", once)
    assert not once["can_pause"] and twice["can_pause"]
    assert twice["question"] != first["question"]
    home.read(plan, side=True)
    same = await home.say("yes", twice)
    assert not same["allow_notice"] and not same["review_id"]
    allowed = await home.say("Allow only that notice", same, "allow_notice")
    assert allowed["allow_notice"] and allowed["review_id"]
    home.read(plan.model_copy(update={"at": "15:00"}))
    changed = await home.say("at 3 pm instead", allowed)
    assert not changed["allow_notice"] and not changed["review_id"]
    assert changed["field"] == "notice"
    await home.post(CREATE, endorsement(allowed), status=409)


async def test_unverified_projects_and_repository_changes_reopen_review(home: Home):
    home.read(READY.model_copy(update={"project": "OTHER"}))
    other = await home.say("Create it in OTHER")
    assert other["field"] == "project" and not other["review_id"]
    partial = await home.say("Refresh my plan.", action="refresh")
    assert partial["field"] == "project" and not partial["review_id"]
    assert "verify the Jira project OTHER" in partial["message"]
    assert "Monday at 10:05" in partial["message"] and "You chose Every" not in partial["message"]
    picked = await home.say("kan", other, "project")
    assert picked["review_id"]
    home.github.answer = repository(99).answer
    rebound = await home.post(CREATE, endorsement(picked))
    assert rebound["answer"] == "discovery"
    assert rebound["revision"] > picked["revision"]
    assert rebound["field"] == "source" and not rebound["review_id"]
    assert "different repository" in rebound["question"]
    assert rebound["choices"][0]["value"] == REPO
    assert not await home.builder.names_in_use()
    refresh = await home.say("Refresh", rebound, "refresh")
    assert refresh["field"] == "source" and not refresh["review_id"]
    confirmed = await home.say(REPO, refresh, "repository")
    assert confirmed["review_id"] and confirmed["review_id"] != picked["review_id"]
    assert confirmed["day"] == picked["day"]
    home.projects.pop("KAN")
    latest = await home.say("Refresh", confirmed, "refresh")
    assert latest["field"] == "connection"
    assert latest["review_id"] is None


async def test_strict_endorsement_and_role_checks_precede_a_receipt_lookup(home: Home):
    home.read(READY)
    first = await home.say("Release tickets")
    reviewed = endorsement(first)
    await home.post(CREATE, {**reviewed, "project": "OTHER"}, status=422)
    await home.post(CREATE, reviewed, who="bob", status=403)
    await home.post(CREATE, reviewed, who="alice", status=409)
    await home.post(CREATE, {**reviewed, "chat": str(uuid4())}, status=409)
    await home.post(CREATE, {**reviewed, "review_id": str(uuid4())}, status=409)
    assert not await home.builder.names_in_use()
    off = home.front.discovery
    home.front.discovery = None
    await home.post(CREATE, reviewed, status=409)
    await home.say("Draft an n8n workflow for this", first, status=409)
    home.front.discovery = off


async def test_stopping_rollout_blocks_new_work_but_preserves_existing_receipts(
    home: Home, monkeypatch: pytest.MonkeyPatch
):
    home.read(READY)
    active = await home.say("Release tickets")
    assert home.front.discovery
    monkeypatch.setattr(home.front.discovery, "_enabled", False)
    await home.post(CREATE, endorsement(active), "pending", status=409)
    await home.say("Every Sunday instead", active, status=409)
    await home.post(ANSWER, {"chat": CHAT, "text": "Draft a workflow from that plan"}, status=409)
    assert not await home.builder.names_in_use()
    assert not home.drafter.asked
    monkeypatch.setattr(home.front.discovery, "_enabled", True)
    created = await home.post(CREATE, endorsement(active), "accepted")
    monkeypatch.setattr(home.front.discovery, "_enabled", False)
    assert created == await home.post(CREATE, endorsement(active), "accepted")
    await home.post(CREATE, endorsement(active), "accepted", who="alice", status=409)
    assert await home.builder.names_in_use() == [created["name"]]


async def test_create_is_one_inactive_draft_even_on_a_double_click_or_lost_response(home: Home):
    home.read(READY)
    reviewed = endorsement(await home.say("One release check"))
    one, two = await asyncio.gather(
        home.post(CREATE, reviewed, "first"), home.post(CREATE, reviewed, "second")
    )
    assert one == two == await home.post(CREATE, reviewed, "first")
    assert one["answer"] == "discovery_created"
    assert await home.builder.names_in_use() == [one["name"]]
    use_case = await home.builder.get_use_case(one["use_case_id"])
    assert use_case and use_case.state == "draft"
    assert use_case.schedule and use_case.schedule.at == "10:05"
    assert not home.n8n.sent and not home.drafter.asked
    await home.post(CREATE, reviewed, "first", who="bob", status=403)
    await home.post(CREATE, reviewed, "first", who="alice", status=409)


async def test_an_existing_release_check_is_linked_before_creating_a_separate_draft(home: Home):
    home.read(READY)
    initial = await home.say("One release check")
    assert initial.get("similar") is None
    saved = await home.post(CREATE, endorsement(initial))
    new_chat = {"chat": str(uuid4()), "text": "Watch releases in KAN", "discovery": {}}
    other = await home.post(ANSWER, new_chat)
    assert other["similar"] == {"use_case_id": saved["use_case_id"], "name": saved["name"]}
    assert other["review_id"] and other["name"] != saved["name"]
    assert await home.builder.names_in_use() == [saved["name"]]
    assert not await home.builder.release_check_for(REPO, "SOMEWHERE_ELSE")
    assert not await home.builder.release_check_for("other/other", "KAN")


async def test_a_timing_change_names_the_checked_value_and_keeps_the_open_question(home: Home):
    reminder = READY.model_copy(update={"kind": "reminder", "subject": None})
    home.read(reminder)
    original = await home.say("Remind us on Mondays at 10:05")
    assert original["field"] == "title"
    changed = reminder.model_copy(update={"at": "09:50"})
    home.read(changed)
    reply = await home.say("A quarter of an hour earlier.", original)
    assert "Monday at 09:50" in reply["message"] and "10:05" not in reply["message"]
    assert reply["question"] == original["question"] and not reply["review_id"]
    home.read(changed.model_copy(update={"at": None, "ambiguous_time": "9"}))
    unclear = await home.say("Actually at 9.", reply)
    assert "09:50" not in unclear["message"] and "changed" not in unclear["message"]
    assert not home.drafter.asked and not home.n8n.sent


async def test_a_general_plan_acknowledges_the_new_time_instead_of_the_opening(home: Home):
    task = "Summarise the open bugs in KAN."
    general = DiscoveryPlan(kind="general", request=task + " Manual only.", day="manual")
    home.read(general)
    start = await home.say(general.request)
    timed = general.model_copy(
        update={"day": "weekdays", "at": "08:45", "request": task + " Every weekday at 08:45."}
    )
    home.read(timed)
    moved = await home.say("Every weekday at 08:45.", start)
    assert "every weekday at 08:45" in moved["message"] and moved["zone"] in moved["message"]
    assert moved["message"] != start["message"] and moved["review_id"] != start["review_id"]
    home.read(general)
    manual = await home.say("Only when I ask.", moved)
    assert "manual" in manual["message"] and "08:45" not in manual["message"]
    assert manual["review_id"] and not home.drafter.asked and not home.n8n.sent


async def test_a_response_to_another_question_survives_a_checked_time_edit(home: Home):
    home.read(READY)
    first = await home.say("Check this repository on Monday at 10:05")
    home.answers.result = Answered(
        answer=PLAIN,
        discovery=DiscoveryReading(
            plan=READY.model_copy(update={"at": "09:50"}),
            message="An Approver decides in the app.",
        ),
    )
    reply = await home.say("Who approves? Move it fifteen minutes earlier.", first)
    assert "Approver decides" in reply["message"] and "09:50" in reply["message"]
    assert reply["review_id"] != first["review_id"] and not home.n8n.sent


async def test_drafter_starts_only_after_the_operator_reviews_the_full_request(home: Home):
    words = "Draft an n8n workflow to report the week’s changes every Friday at 08:00"
    plan = DiscoveryPlan(kind="general", request=words, day="friday", at="08:00")
    home.read(plan)
    first = await home.say(words)
    assert first["review_id"] and not home.drafter.asked
    home.read(plan, side=True)
    still = await home.say("Yes, go ahead", first)
    assert not home.drafter.asked and still["review_id"] == first["review_id"]
    body = endorsement(still)
    created = await home.post(CREATE, body, "go")
    assert created["answer"] == "draft_started" and created["drafted_id"]
    replayed = await home.post(CREATE, body, "go")
    assert replayed["drafted_id"] == created["drafted_id"]
    await home.drafted.settle()
    assert [call[0] for call in home.drafter.asked] == [words]
    # The fake supplies Monday at 09:00, in conflict with Friday at 08:00.
    # The mismatch can never reach layout, simulation or deployment.
    view = await home.drafted.view(created["drafted_id"])
    assert view and view.state == "not_drafted"
    assert view.said and "schedule" in view.said
    assert not home.n8n.sent


async def test_ordinary_help_still_works_and_keys_never_reach_the_reader(home: Home):
    pasted = "sk-" + "ant-api03-" + "a" * 12
    answer = await home.say(f"Draft a workflow with {pasted}")
    assert answer["text"] == KEY_PASTED
    assert not home.answers.asked
    home.answers.result = Answered(answer=PLAIN)
    ordinary = await home.say("What can you do?")
    assert ordinary["answer"] == "question"
    timing = QuestionAnswer(text="Would you like a recurring schedule?", looked_at=[])
    home.answers.result = Answered(answer=timing)
    clarify = await home.say("Draft a workflow to check Kubernetes releases tomorrow at 9 am.")
    assert clarify["answer"] == "question"
    assert clarify["text"] == timing.text
    assert not home.drafter.asked
    await home.post(
        ANSWER, {"chat": CHAT, "text": "Create", "discovery": {"action": "endorse"}}, status=422
    )
    assert not await home.builder.names_in_use()
