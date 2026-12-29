"""The current discovery plan and its last answer expire together. A receipt survives both."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from json import dumps
from typing import Any, Final, Literal

from platform_api.builder.discovery_effects import ReviewedEffects
from platform_api.builder.task_states import LASTS, TaskOwner, owner_of
from platform_api.db import Connection, Database, UnitOfWork, json
from platform_api.orchestration import Schedule
from platform_api.shared import Principal, Role

RECENT_TURNS: Final = 32


class DiscoveryConflict(Exception):
    """The plan changed, the review expired or the same key named a different request."""


class DiscoveryUnavailable(Exception):
    """A retry can finish a committed draft."""


@dataclass(frozen=True)
class Snapshot:
    plan_id: str
    revision: int
    review_id: str | None
    content: dict[str, object]
    cursor: int = 0


@dataclass(frozen=True)
class Review:
    plan_id: str
    revision: int
    review_id: str


@dataclass(frozen=True)
class Receipt:
    kind: Literal["structured", "general"]
    draft_id: str
    name: str
    pending_schedule: Schedule | None = None


def operator(viewer: Principal, chat: str) -> TaskOwner:
    if Role.OPERATOR not in viewer.roles:
        raise DiscoveryConflict
    return owner_of(viewer, chat)


def _scope(owner: TaskOwner) -> tuple[str, str, str]:
    return owner.person, owner.acting_as, owner.chat


def _lock(owner: TaskOwner) -> str:
    return f"planner.discovery:{owner.person}:{owner.acting_as}:{owner.chat}"


async def _current(
    uow: UnitOfWork, owner: TaskOwner, key: str | None = None
) -> Mapping[str, Any] | None:
    return await (
        await uow.conn.execute(
            "SELECT d.*, t.fingerprint, t.cursor AS answered_at FROM builder.planner_discovery d"
            " LEFT JOIN builder.planner_turns t ON t.person = d.person"
            " AND t.acting_as = d.acting_as AND t.chat = d.chat AND t.turn_key = %s"
            " WHERE d.person = %s AND d.acting_as = %s AND d.chat = %s AND d.expires_at > %s",
            (key, *_scope(owner), uow.now),
        )
    ).fetchone()


def _snapshot(row: Mapping[str, Any] | None, now: datetime) -> Snapshot | None:
    if row is None or row["content"] is None:
        return None
    return Snapshot(
        row["plan_id"],
        row["revision"],
        row["review_id"] if row["review_until"] and row["review_until"] > now else None,
        row["content"],
        row["cursor"],
    )


def _replay(
    row: Mapping[str, Any] | None, fingerprint: str, now: datetime
) -> dict[str, object] | None:
    if row is None or row["answered_at"] is None:
        return None
    if (
        row["fingerprint"] != fingerprint
        or row["answered_at"] != row["cursor"]
        or (row["review_until"] and row["review_until"] <= now)
    ):
        raise DiscoveryConflict
    return row["reply"]


async def _result(uow: UnitOfWork, owner: TaskOwner, review: Review, key: str) -> Receipt | None:
    rows = await (
        await uow.conn.execute(
            "SELECT * FROM builder.planner_receipts WHERE person = %s AND acting_as = %s"
            " AND chat = %s AND (review_id = %s OR request_key = %s)",
            (*_scope(owner), review.review_id, key),
        )
    ).fetchall()
    if not rows:
        return None
    row = rows[0]
    if len(rows) != 1 or Review(row["plan_id"], row["revision"], row["review_id"]) != review:
        raise DiscoveryConflict
    pending = row["pending_schedule"]
    return Receipt(
        row["kind"], row["draft_id"], row["name"], Schedule(**pending) if pending else None
    )


class DiscoveryStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def read(self, owner: TaskOwner) -> Snapshot | None:
        async with self._db.transaction("builder") as uow:
            return _snapshot(await _current(uow, owner), uow.now)

    async def replay(
        self, owner: TaskOwner, key: str, fingerprint: str
    ) -> dict[str, object] | None:
        async with self._db.transaction("builder") as uow:
            return _replay(await _current(uow, owner, key), fingerprint, uow.now)

    async def save(
        self,
        owner: TaskOwner,
        before: Snapshot | None,
        after: Snapshot | None,
        key: str,
        fingerprint: str,
        reply: dict[str, object],
    ) -> dict[str, object]:
        """Serialize even an empty chat. Every accepted turn advances its cursor, including a
        side question which preserves the material revision and the original review deadline."""
        async with self._db.holding("builder", _lock(owner)) as locked:
            uow = UnitOfWork(locked.conn, self._db.clock())
            await uow.conn.execute(
                "DELETE FROM builder.planner_discovery WHERE person = %s AND expires_at <= %s",
                (owner.person, uow.now),
            )
            row = await _current(uow, owner, key)
            replayed = _replay(row, fingerprint, uow.now)
            if replayed is not None:
                return replayed
            plan = after or before
            if plan is None or before != _snapshot(row, uow.now):
                raise DiscoveryConflict
            cursor = 1 if row is None else row["cursor"] + 1
            expires = uow.now + LASTS
            review = after.review_id if after else None
            review_until = expires if review else None
            if row and review and row["review_id"] == review:
                if (
                    row["plan_id"] != plan.plan_id
                    or row["revision"] != plan.revision
                    or row["review_until"] <= uow.now
                ):
                    raise DiscoveryConflict
                review_until = row["review_until"]
            await uow.conn.execute(
                "INSERT INTO builder.planner_discovery (person, acting_as, chat, plan_id, revision,"
                " review_id, review_until, content, cursor, expires_at, reply)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (person, acting_as, chat) DO UPDATE SET plan_id = EXCLUDED.plan_id,"
                " revision = EXCLUDED.revision, review_id = EXCLUDED.review_id,"
                " review_until = EXCLUDED.review_until, content = EXCLUDED.content,"
                " cursor = EXCLUDED.cursor, expires_at = EXCLUDED.expires_at,"
                " reply = EXCLUDED.reply",
                (
                    *_scope(owner),
                    plan.plan_id,
                    plan.revision,
                    review,
                    review_until,
                    json(after.content) if after else None,
                    cursor,
                    expires,
                    json(reply),
                ),
            )
            await uow.conn.execute(
                "INSERT INTO builder.planner_turns"
                " (person, acting_as, chat, turn_key, fingerprint, cursor)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (*_scope(owner), key, fingerprint, cursor),
            )
            if cursor > RECENT_TURNS:
                await uow.conn.execute(
                    "DELETE FROM builder.planner_turns WHERE person = %s AND acting_as = %s"
                    " AND chat = %s AND cursor <= %s",
                    (*_scope(owner), cursor - RECENT_TURNS),
                )
            return reply

    async def result(self, owner: TaskOwner, review: Review, key: str) -> Receipt | None:
        async with self._db.transaction("builder") as uow:
            return await _result(uow, owner, review, key)

    @staticmethod
    async def effects(conn: Connection, draft_id: str) -> ReviewedEffects | None:
        row = await (
            await conn.execute(
                "SELECT reviewed_effects FROM builder.planner_receipts"
                " WHERE draft_id = %s AND kind = 'general'",
                (draft_id,),
            )
        ).fetchone()
        return ReviewedEffects.model_validate(row["reviewed_effects"]) if row else None

    @asynccontextmanager
    async def claim(
        self,
        owner: TaskOwner,
        review: Review,
        key: str,
        checked: Snapshot,
        receipt: Receipt,
        effects: ReviewedEffects | None = None,
    ) -> AsyncGenerator[UnitOfWork | Receipt]:
        """A winner inserts the draft on this transaction. A retry gets its immutable pointer."""
        async with self._db.holding("builder", _lock(owner)) as locked:
            uow = UnitOfWork(locked.conn, self._db.clock())
            prior = await _result(uow, owner, review, key)
            if prior:
                yield prior
                return
            if (
                checked.plan_id != review.plan_id
                or checked.revision != review.revision
                or checked.review_id != review.review_id
                or checked != _snapshot(await _current(uow, owner), uow.now)
            ):
                raise DiscoveryConflict
            canonical = dumps(checked.content, sort_keys=True, separators=(",", ":"))
            await uow.conn.execute(
                "INSERT INTO builder.planner_receipts"
                " (person, acting_as, chat, plan_id, revision, review_id, request_key, fingerprint,"
                " kind, draft_id, name, pending_schedule, reviewed_effects, created_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    *_scope(owner),
                    review.plan_id,
                    review.revision,
                    review.review_id,
                    key,
                    sha256(canonical.encode()).hexdigest(),
                    receipt.kind,
                    receipt.draft_id,
                    receipt.name,
                    json(asdict(receipt.pending_schedule)) if receipt.pending_schedule else None,
                    json(effects.model_dump(mode="json")) if effects else None,
                    uow.now,
                ),
            )
            await uow.conn.execute(
                "UPDATE builder.planner_discovery SET content = NULL, reply = NULL,"
                " review_id = NULL, review_until = NULL, cursor = cursor + 1"
                " WHERE person = %s AND acting_as = %s AND chat = %s",
                _scope(owner),
            )
            yield uow
