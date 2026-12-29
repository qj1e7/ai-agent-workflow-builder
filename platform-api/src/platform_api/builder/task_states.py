"""The Planner's task state for one chat (ADR 0083, decisions 1 and 2, proposed), behind
`PLANNER_TASK_STATE`.

With it on, the platform keeps what the next typed turn in a chat follows on from, and builds the
turn before it sends the agent runtime from that, never from what the Portal sends. It holds the
request the last answer was read from, that answer's kind, the software it named, the workflows
it offered to pick from and its words when it asked or answered in words. A separate, bounded
snapshot holds the last tentative plan through side questions. No transcript, prompt, cached
approval policy or record read from a connected system.

A state belongs to one signed-in person, the person they act as (ADR 0069) and one chat, so New
chat, Act as and another person each start empty. It lasts two hours after the message that made
it. Each change raises its version, and an answer kept against a version that is no longer the
newest changes nothing, so a late answer never overwrites a newer state. An answer that isn't
kept, as the offline answer, leaves the state as it was. There is no sweep: a state past its two
hours is read as none and overwritten, and the same person's next kept turn deletes theirs.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from psycopg.types.json import Jsonb
from pydantic import Field

from platform_api.db import Connection, Database, UnitOfWork
from platform_api.orchestration import CurrentPlan
from platform_api.shared import Principal, UserId
from platform_api.wire import WireModel

LASTS: Final = timedelta(hours=2)
"""How long after its last message a chat's task state is followed (ADR 0083, decision 2)."""


@dataclass(frozen=True)
class TaskOwner:
    """Whose task state it is: the person really signed in, the person they act as, the same one
    when they act as nobody, and the Portal's chat."""

    person: UserId
    acting_as: UserId
    chat: str


def owner_of(viewer: Principal, chat: str) -> TaskOwner:
    real = viewer.real.user_id if viewer.real is not None else viewer.user_id
    return TaskOwner(person=real, acting_as=viewer.user_id, chat=chat)


class DraftFocus(WireModel):
    """A saved revision the person saw in this chat. Never holds draft contents or permissions."""

    drafted_id: str = Field(min_length=1, max_length=100)
    revision: int = Field(ge=1)


@dataclass(frozen=True)
class TaskState:
    """What the next turn in the chat follows on from, as the Portal's turn before holds it."""

    request: str
    kind: str
    software: str | None = None
    offered: tuple[str, ...] = ()
    answer: str | None = None
    plan: CurrentPlan | DraftFocus | None = None
    started_here: bool = False


@dataclass(frozen=True)
class BookingQuestion:
    target: DraftFocus
    words: str


async def _pending(
    conn: Connection, owner: TaskOwner, target: DraftFocus
) -> BookingQuestion | DraftFocus | None:
    row = await (
        await conn.execute(
            "SELECT r.words, r.revision, r.state, r.missing FROM builder.drafted_revisions r"
            " JOIN builder.drafted_workflows d USING (drafted_id)"
            " WHERE d.drafted_id = %s AND d.owner = %s AND d.discarded_at IS NULL"
            " ORDER BY r.revision DESC LIMIT 1",
            (target.drafted_id, owner.acting_as),
        )
    ).fetchone()
    if not row or row["revision"] != target.revision:
        return None
    if row["missing"] == "booking_system":
        return BookingQuestion(target, row["words"])
    return target if row["state"] == "drafting" else None


@dataclass(frozen=True)
class TaskRead:
    """The chat's task state as a turn found it when its message came in. `state` is None when
    the chat has none, or only one past its two hours. `version` is the version read, 0 when the
    chat has no row, which an answer must still find to be kept."""

    owner: TaskOwner
    state: TaskState | None
    version: int
    at: datetime
    pending: BookingQuestion | DraftFocus | None = None

    @property
    def question(self) -> BookingQuestion | None:
        return self.pending if isinstance(self.pending, BookingQuestion) else None

    def replay_focus(self, drafted_id: str) -> DraftFocus | None:
        """A lost start can come back before or after its question. Only the original
        chat, still on that start, may show the prompt to answer in place."""
        if self.state is None or self.state.kind != "draft_started":
            return None
        target = self.pending.target if isinstance(self.pending, BookingQuestion) else self.pending
        return target if target and target.drafted_id == drafted_id else None


def _state(row: Mapping[str, Any]) -> TaskState:
    plan = row["current_plan"]
    saved = plan and "drafted_id" in plan
    return TaskState(
        request=row["request"],
        kind=row["kind"],
        software=row["software"],
        offered=tuple(row["offered"]),
        answer=row["answer"],
        started_here=row["draft_origin_version"] == row["version"],
        plan=DraftFocus.model_validate(plan)
        if saved
        else CurrentPlan.model_validate(plan)
        if plan
        else None,
    )


class TaskStates:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def read(self, owner: TaskOwner) -> TaskRead:
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT * FROM builder.planner_task_states"
                    " WHERE person = %s AND acting_as = %s AND chat = %s",
                    (owner.person, owner.acting_as, owner.chat),
                )
            ).fetchone()
            if row is None:
                return TaskRead(owner, None, 0, uow.now)
            fresh = uow.now - row["last_message_at"] < LASTS
            state = _state(row) if fresh else None
            pending = None
            if state and state.started_here and isinstance(state.plan, DraftFocus):
                pending = await _pending(uow.conn, owner, state.plan)
            return TaskRead(owner, state, row["version"], uow.now, pending)

    async def advance_draft(self, uow: UnitOfWork, owner: TaskOwner, target: DraftFocus) -> bool:
        """Advance the selected revision in the same transaction as its time-only correction.
        A different chat, expired selection, reset or later switch cannot match."""
        after = target.model_copy(update={"revision": target.revision + 1})
        row = await (
            await uow.conn.execute(
                "UPDATE builder.planner_task_states"
                " SET current_plan = %s, version = version + 1, last_message_at = %s"
                " WHERE person = %s AND acting_as = %s AND chat = %s"
                " AND current_plan = %s AND last_message_at > %s RETURNING version",
                (
                    Jsonb(after.model_dump()),
                    uow.now,
                    owner.person,
                    owner.acting_as,
                    owner.chat,
                    Jsonb(target.model_dump()),
                    uow.now - LASTS,
                ),
            )
        ).fetchone()
        return row is not None

    async def keep(
        self, read: TaskRead, state: TaskState, *, answering: bool = False
    ) -> int | None:
        """Keeps the state a turn's answer left, as the next version after the one the turn read.
        The new version, or None when the chat's state changed since, so the answer was late and
        nothing changed."""
        owner = read.owner
        question = read.question if answering else None
        if answering and question is None:
            return None
        transaction = (
            self._db.holding("builder", f"drafted:{question.target.drafted_id}")
            if question
            else self._db.transaction("builder")
        )
        async with transaction as uow:
            if question:
                if question != await _pending(uow.conn, owner, question.target):
                    return None
                current = await uow.conn.execute(
                    "SELECT 1 FROM builder.planner_task_states WHERE person = %s"
                    " AND acting_as = %s AND chat = %s AND version = %s"
                    " AND draft_origin_version = version AND last_message_at > %s FOR UPDATE",
                    (owner.person, owner.acting_as, owner.chat, read.version, uow.now - LASTS),
                )
                if not await current.fetchone():
                    return None
            return await self.keep_in(uow, read, state)

    async def keep_in(self, uow: UnitOfWork, read: TaskRead, state: TaskState) -> int | None:
        """Keep the turn in its caller's transaction so a draft and its focus commit together."""
        owner = read.owner
        row = await (
            await uow.conn.execute(
                "INSERT INTO builder.planner_task_states AS s (person, acting_as, chat,"
                " request, kind, software, offered, answer, current_plan, version,"
                " last_message_at, draft_origin_version)"
                " VALUES (%(person)s, %(acting_as)s, %(chat)s, %(request)s, %(kind)s,"
                " %(software)s, %(offered)s, %(answer)s, %(plan)s, 1, %(at)s,"
                " CASE WHEN %(started)s THEN 1 END)"
                " ON CONFLICT (person, acting_as, chat) DO UPDATE SET"
                " request = EXCLUDED.request, kind = EXCLUDED.kind,"
                " software = EXCLUDED.software, offered = EXCLUDED.offered,"
                " answer = EXCLUDED.answer, current_plan = EXCLUDED.current_plan,"
                " version = s.version + 1,"
                " draft_origin_version = CASE WHEN %(started)s THEN s.version + 1 END,"
                " last_message_at = EXCLUDED.last_message_at"
                " WHERE s.version = %(read)s"
                " RETURNING version",
                {
                    "person": owner.person,
                    "acting_as": owner.acting_as,
                    "chat": owner.chat,
                    "request": state.request,
                    "kind": state.kind,
                    "software": state.software,
                    "offered": list(state.offered),
                    "answer": state.answer,
                    "plan": Jsonb(state.plan.model_dump(exclude={"approval"}))
                    if state.plan is not None
                    else None,
                    "at": read.at,
                    "read": read.version,
                    "started": state.started_here and isinstance(state.plan, DraftFocus),
                },
            )
        ).fetchone()
        # The person's own states past their two hours are followed no more.
        await uow.conn.execute(
            "DELETE FROM builder.planner_task_states WHERE person = %s AND last_message_at <= %s",
            (owner.person, uow.now - LASTS),
        )
        return None if row is None else int(row["version"])
