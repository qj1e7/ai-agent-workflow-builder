"""The Planner's current plan, replay and review claims on PostgreSQL."""

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest

from platform_api.builder.discovery_store import (
    DiscoveryConflict,
    DiscoveryStore,
    Snapshot,
)
from platform_api.builder.task_states import LASTS, TaskOwner
from platform_api.db import Database
from platform_api.shared import UserId

pytestmark = pytest.mark.anyio
OWNER = TaskOwner(UserId("alice"), UserId("alice"), "chat")
OTHERS = (
    replace(OWNER, person=UserId("bob")),
    replace(OWNER, acting_as=UserId("bob")),
    replace(OWNER, chat="another"),
)
ANSWER: dict[str, object] = {"question": "Which board?"}


def plan() -> Snapshot:
    return Snapshot(str(uuid4()), 1, None, {"subject": "kubernetes", "issues": ["board"]})


async def opened(store: DiscoveryStore) -> Snapshot:
    first = plan()
    assert await store.save(OWNER, None, first, "open", "request", ANSWER) == ANSWER
    current = await store.read(OWNER)
    assert current and current == replace(first, cursor=1)
    return current


async def test_lost_turn_and_reused_keys_obey_both_people_and_chat(db: Database):
    store = DiscoveryStore(db)
    current = await opened(store)
    other_process = DiscoveryStore(db)
    assert await other_process.replay(OWNER, "open", "request") == ANSWER
    assert await other_process.save(OWNER, None, plan(), "open", "request", {}) == ANSWER
    with pytest.raises(DiscoveryConflict):
        await store.replay(OWNER, "open", "different")
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, current, plan(), "open", "different", {})
    for other in OTHERS:
        assert await store.read(other) is None
        assert await store.replay(other, "open", "request") is None
        with pytest.raises(DiscoveryConflict):
            await store.save(other, current, plan(), "open", "request", ANSWER)
        assert await store.save(other, None, plan(), "open", "request", {}) == {}
    assert await store.read(OWNER) == current


async def test_two_answers_to_one_revision_cannot_overwrite_each_other(db: Database):
    store = DiscoveryStore(db)
    before = await opened(store)
    ready = asyncio.Barrier(2)

    async def edit(board: str):
        after = replace(before, revision=2, review_id=str(uuid4()), content={"board": board})
        await ready.wait()
        return await store.save(OWNER, before, after, board, board, after.content)

    results = await asyncio.gather(edit("KAN"), edit("OPS"), return_exceptions=True)
    assert sum(isinstance(r, DiscoveryConflict) for r in results) == 1
    saved = await store.read(OWNER)
    assert saved and saved.revision == 2 and saved.content in results
    with pytest.raises(DiscoveryConflict):
        await store.replay(OWNER, "open", "request")
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, None, plan(), "open", "request", ANSWER)
    assert await store.read(OWNER) == saved


async def test_side_question_changes_cursor_and_cancel_retires_the_review(db: Database):
    store = DiscoveryStore(db)
    before = await opened(store)
    ready = replace(before, revision=2, review_id=str(uuid4()))
    await store.save(OWNER, before, ready, "board", "KAN", {})
    review = await store.read(OWNER)
    assert review and review.review_id == ready.review_id
    await store.save(OWNER, review, review, "side", "why", {"message": "An Approver."})
    active = await store.read(OWNER)
    assert active == replace(review, cursor=review.cursor + 1)
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, review, None, "late", "late", {})
    await store.save(OWNER, active, None, "cancel", "cancel", {"cancelled": True})
    assert await store.read(OWNER) is None
    assert await store.replay(OWNER, "cancel", "cancel") == {"cancelled": True}
    next_plan = plan()
    await store.save(OWNER, None, next_plan, "again", "again", {})
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, active, review, "late", "late", {})
    with pytest.raises(DiscoveryConflict):
        await store.replay(OWNER, "cancel", "cancel")
    newest = await store.read(OWNER)
    assert newest and newest.plan_id == next_plan.plan_id


async def test_expiry_is_checked_again_on_write_and_next_save_clears_expired_content(
    db: Database, monkeypatch: pytest.MonkeyPatch
):
    store = DiscoveryStore(db)
    old = await opened(store)
    at = db.clock() + LASTS
    monkeypatch.setattr(db, "_clock", lambda: at)
    assert await store.read(OWNER) is None
    assert await store.replay(OWNER, "open", "request") is None
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, old, old, "late", "late", {})
    await store.save(OTHERS[-1], None, plan(), "fresh", "fresh", {})
    async with db.connection("builder") as conn:
        assert not await (
            await conn.execute("SELECT 1 FROM builder.planner_turns WHERE chat = %s", (OWNER.chat,))
        ).fetchone()
    next_plan = await opened(store)
    assert old.plan_id != next_plan.plan_id
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, old, old, "late", "late", {})


async def test_side_answers_cannot_extend_the_deadline_of_an_existing_review(
    db: Database, monkeypatch: pytest.MonkeyPatch
):
    at = db.clock()
    monkeypatch.setattr(db, "_clock", lambda: at)
    store = DiscoveryStore(db)
    ready = replace(plan(), review_id=str(uuid4()))
    await store.save(OWNER, None, ready, "ready", "ready", {})
    current = await store.read(OWNER)
    assert current
    at += LASTS / 2
    await store.save(OWNER, current, current, "side", "side", {})
    after_side = await store.read(OWNER)
    assert after_side and after_side.review_id == ready.review_id
    at += LASTS / 2
    assert await store.read(OWNER) == replace(after_side, review_id=None)
    with pytest.raises(DiscoveryConflict):
        await store.replay(OWNER, "side", "side")
    with pytest.raises(DiscoveryConflict):
        await store.save(OWNER, after_side, ready, "again", "again", {})
