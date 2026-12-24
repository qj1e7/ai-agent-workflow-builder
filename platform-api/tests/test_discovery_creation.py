"""A review authorizes one inactive draft. The persisted receipt is its recovery handle."""

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest

from platform_api.builder import Builder, Watchlist
from platform_api.builder.cards import VERSION_CHECKER
from platform_api.builder.discovery_effects import ReviewedEffects
from platform_api.builder.discovery_store import (
    DiscoveryConflict,
    DiscoveryStore,
    DiscoveryUnavailable,
    Receipt,
    Review,
    Snapshot,
)
from platform_api.builder.drafted_workflows import DraftedWorkflows
from platform_api.builder.models import CreateAgentUseCase, UseCaseScheduleIn
from platform_api.builder.n8n_draft import N8nNotReady
from platform_api.builder.task_states import LASTS, DraftFocus, TaskStates
from platform_api.db import Database
from platform_api.orchestration import DiscoveryPlan, Schedule, ScheduleBook
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.shared import TEAM_TIME_ZONE, Principal, UseCaseId
from tests.conftest import PostgresUrls
from tests.fake_n8n import FakeN8n
from tests.test_builder_card_service import ALICE, NoFacts, Runs, ScheduleBookDown
from tests.test_deploy_approvals import Channel
from tests.test_discovery_store import OTHERS, OWNER
from tests.test_drafted_workflows import WORDS, Drafter, Facts, N8n
from tests.test_n8n_builder import BODY, WRITES, Drafts

pytestmark = pytest.mark.anyio

VERSIONS = {VERSION_CHECKER.card_id: VERSION_CHECKER.version}
CHECK = CreateAgentUseCase.model_validate(BODY)
MANUAL = CHECK.model_copy(update={"schedule": None})


def builder_for(db: Database, n8n: FakeN8n, schedules: ScheduleBook | None = None) -> Builder:
    return Builder(
        db,
        Runs(),
        Watchlist(db, NoFacts(), ScheduleBook(db)),
        "https://portal.example",
        schedules=schedules,
        n8n=Drafts(n8n, db),
        writes=WRITES,
    )


async def reviewed(db: Database, key: str = "turn") -> tuple[Snapshot, Review]:
    store = DiscoveryStore(db)
    review = Review(str(uuid4()), 1, str(uuid4()))
    plan = Snapshot(review.plan_id, review.revision, review.review_id, {"facts": ["MOCK"]})
    await store.save(OWNER, None, plan, key, "request", {})
    checked = await store.read(OWNER)
    assert checked is not None
    return checked, review


async def counts(db: Database) -> tuple[int, int, int, int]:
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT (SELECT count(*) FROM builder.use_cases) AS structured,"
                " (SELECT count(*) FROM builder.drafted_workflows) AS general,"
                " (SELECT count(*) FROM builder.planner_receipts) AS receipts,"
                " (SELECT count(*) FROM builder.deploys) AS deploys"
            )
        ).fetchone()
    assert row
    return row["structured"], row["general"], row["receipts"], row["deploys"]


@pytest.mark.parametrize("other_key", ["request", "different"])
async def test_two_processes_create_one_inactive_draft_and_recover_after_expiry(
    db: Database, postgres: PostgresUrls, other_key: str, monkeypatch: pytest.MonkeyPatch
):
    n8n = FakeN8n()
    first = builder_for(db, n8n)
    checked, review = await reviewed(db)
    assert await counts(db) == (0, 0, 0, 0)
    barrier = asyncio.Barrier(2)

    async def create(builder: Builder, key: str):
        await barrier.wait()
        return await builder.create_reviewed(
            ALICE, OWNER.chat, review, key, checked, CHECK, VERSIONS
        )

    second = Database(postgres.contexts)
    await second.open()
    try:
        one, two = await asyncio.gather(
            create(first, "request"), create(builder_for(second, n8n), other_key)
        )
    finally:
        await second.close()

    assert isinstance(one, Receipt) and one == two and one.kind == "structured"
    assert await counts(db) == (1, 0, 1, 0)
    assert await DiscoveryStore(db).read(OWNER) is None
    with pytest.raises(DiscoveryConflict):
        await DiscoveryStore(db).replay(OWNER, "turn", "request")
    view = await first.get_use_case(one.draft_id)
    assert view and view.state == "draft" and view.name == one.name
    assert view.schedule and (view.schedule.day, view.schedule.at) == ("every_day", "08:00")
    assert view.next_run_at is None
    assert len(await ScheduleBook(db).all()) == 1
    assert not n8n.workflows and not n8n.executions
    for another in OTHERS:
        assert await DiscoveryStore(db).result(another, review, "request") is None
    with pytest.raises(DiscoveryConflict):
        await first.reviewed_result(
            replace(ALICE, roles=frozenset()), OWNER.chat, review, "request"
        )
    at = db.clock() + LASTS
    monkeypatch.setattr(db, "_clock", lambda: at)
    newer, _ = await reviewed(db, "new")
    restarted = builder_for(db, n8n)
    assert await restarted.reviewed_result(ALICE, OWNER.chat, review, "request") == one
    assert await DiscoveryStore(db).read(OWNER) == newer
    assert await counts(db) == (1, 0, 1, 0)


class LostScheduleReply(ScheduleBook):
    async def save(self, use_case_id: UseCaseId, schedule: Schedule, owner: Principal):
        await super().save(use_case_id, schedule, owner)
        raise TimeoutError


@pytest.mark.parametrize("lost", [False, True])
async def test_interrupted_schedule_is_hidden_until_repaired_on_the_original_id(
    db: Database, lost: bool
):
    checked, review = await reviewed(db)
    n8n = FakeN8n()
    down = builder_for(db, n8n, LostScheduleReply(db) if lost else ScheduleBookDown(db))
    with pytest.raises(DiscoveryUnavailable):
        await down.create_reviewed(ALICE, OWNER.chat, review, "create", checked, CHECK, VERSIONS)
    assert await counts(db) == (1, 0, 1, 0)
    receipt = await DiscoveryStore(db).result(OWNER, review, "create")
    assert receipt and receipt.pending_schedule
    draft_id = receipt.draft_id
    existing = await ScheduleBook(db).get(UseCaseId(draft_id))
    assert (existing is not None) == lost
    assert (await down.list_use_cases()).use_cases == []
    assert await down.get_use_case(draft_id) is None
    assert await down.list_versions(draft_id) is None
    assert await down.simulations.view(draft_id, ALICE) is None
    assert await down.turn_on_use_case(draft_id, ALICE) is None
    edit = UseCaseScheduleIn(day="monday", at="13:00", expected_version=1)
    assert await down.save_schedule(draft_id, ALICE, edit) is None
    assert not n8n.workflows

    up = builder_for(db, n8n)
    result = await up.reviewed_result(ALICE, OWNER.chat, review, "another-key")
    assert result == replace(receipt, pending_schedule=None)
    assert await up.reviewed_result(ALICE, OWNER.chat, review, "create") == result
    view = await up.get_use_case(draft_id)
    assert view and view.state == "draft" and view.schedule and view.schedule.at == "08:00"
    [saved] = await ScheduleBook(db).all()
    if existing:
        assert saved == existing
    assert await counts(db) == (1, 0, 1, 0)


async def test_changed_plan_wrong_pin_and_reusing_a_creation_key_leave_the_review_alone(
    db: Database,
):
    checked, review = await reviewed(db)
    n8n = FakeN8n()
    builder = builder_for(db, n8n)
    no_layout = Builder(
        db, Runs(), Watchlist(db, NoFacts(), ScheduleBook(db)), "https://example.org"
    )
    assert isinstance(
        await no_layout.create_reviewed(
            ALICE, OWNER.chat, review, "first", checked, MANUAL, VERSIONS
        ),
        N8nNotReady,
    )
    for stale, pins in (
        (replace(checked, content={"facts": ["OPS"]}), VERSIONS),
        (replace(checked, revision=2), VERSIONS),
        (replace(checked, review_id=str(uuid4())), VERSIONS),
        (checked, {VERSION_CHECKER.card_id: VERSION_CHECKER.version + 1}),
    ):
        with pytest.raises(DiscoveryConflict):
            await builder.create_reviewed(ALICE, OWNER.chat, review, "first", stale, MANUAL, pins)
    assert await counts(db) == (0, 0, 0, 0)
    assert await DiscoveryStore(db).read(OWNER) == checked
    first = await builder.create_reviewed(
        ALICE, OWNER.chat, review, "first", checked, MANUAL, VERSIONS
    )
    assert isinstance(first, Receipt)
    later, another = await reviewed(db, "another")
    with pytest.raises(DiscoveryConflict):
        await builder.create_reviewed(ALICE, OWNER.chat, another, "first", later, MANUAL, VERSIONS)
    assert await DiscoveryStore(db).read(OWNER) == later
    assert await ScheduleBook(db).all() == []
    assert await counts(db) == (1, 0, 1, 0)


async def test_an_edit_during_a_slow_layout_invalidates_the_create_before_it_claims(db: Database):
    checked, review = await reviewed(db)
    reading, resume = asyncio.Event(), asyncio.Event()

    class WaitingDrafts(Drafts):
        async def error_workflow_id(self) -> str | None:
            reading.set()
            await resume.wait()
            return await super().error_workflow_id()

    builder = Builder(
        db,
        Runs(),
        Watchlist(db, NoFacts(), ScheduleBook(db)),
        "https://portal.example",
        n8n=WaitingDrafts(FakeN8n(), db),
        writes=WRITES,
    )
    store = DiscoveryStore(db)
    changed = replace(checked, revision=2, review_id=None, content={"facts": ["OPS"]})
    async with asyncio.timeout(30):
        start = asyncio.create_task(
            builder.create_reviewed(ALICE, OWNER.chat, review, "one", checked, CHECK, VERSIONS)
        )
        try:
            await reading.wait()
            await store.save(OWNER, checked, changed, "edit", "OPS", {})
        finally:
            resume.set()
        with pytest.raises(DiscoveryConflict):
            await start
    assert await store.read(OWNER) == replace(changed, cursor=2)
    assert await counts(db) == (0, 0, 0, 0)
    assert await ScheduleBook(db).all() == []


async def test_before_commit_failure_rolls_back_the_review_claim_and_the_draft(
    db: Database, monkeypatch: pytest.MonkeyPatch
):
    builder = builder_for(db, FakeN8n())
    checked, review = await reviewed(db)

    async def fail(*args: object):
        raise InterruptedError

    with monkeypatch.context() as inject:
        inject.setattr(builder.simulations, "claim", fail)
        with pytest.raises(InterruptedError):
            await builder.create_reviewed(
                ALICE, OWNER.chat, review, "one", checked, MANUAL, VERSIONS
            )
    assert await counts(db) == (0, 0, 0, 0)
    assert await DiscoveryStore(db).read(OWNER) == checked
    receipt = await builder.create_reviewed(
        ALICE, OWNER.chat, review, "one", checked, MANUAL, VERSIONS
    )
    assert isinstance(receipt, Receipt)
    assert await counts(db) == (1, 0, 1, 0)


async def test_general_drafting_claims_one_revision_and_chat_focus_without_a_legacy_key(
    db: Database,
):
    checked, review = await reviewed(db)
    drafter = Drafter()
    n8n = N8n()
    states = TaskStates(db)
    approvals = DeployApprovals(db, Channel(), People(db), "https://portal.example", TEAM_TIME_ZONE)
    drafts = DraftedWorkflows(
        db,
        drafter,
        approvals,
        Facts(),
        n8n,
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        task_states=states,
    )
    effects = ReviewedEffects.of(
        DiscoveryPlan(kind="general", request=WORDS, day="monday", at="09:00"),
        TEAM_TIME_ZONE.key,
        False,
    )
    try:
        one, two = await asyncio.gather(
            drafts.start_reviewed(ALICE, OWNER.chat, review, "one", checked, WORDS, effects),
            drafts.start_reviewed(ALICE, OWNER.chat, review, "two", checked, WORDS, effects),
        )
    finally:
        await drafts.settle()
    assert isinstance(one, Receipt) and one == two and one.kind == "general"
    assert await drafts.started_for_turn(ALICE, "one") is None
    assert await drafts.started_for_turn(ALICE, "two") is None
    assert await counts(db) == (0, 1, 1, 0)
    assert [words for words, _, _ in drafter.asked] == [WORDS]
    view = await drafts.view(one.draft_id)
    assert view and view.state == "draft" and view.revision == 1
    assert not n8n.saved
    focus = (await states.read(OWNER)).state
    assert focus and focus.started_here and focus.request == WORDS
    assert focus.plan == DraftFocus(drafted_id=one.draft_id, revision=1)
    assert (
        await drafts.start_reviewed(ALICE, OWNER.chat, review, "one", checked, WORDS, effects)
        == one
    )
    assert await DiscoveryStore(db).read(OWNER) is None
