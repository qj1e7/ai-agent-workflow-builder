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

from platform_api.db import Database, UnitOfWork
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


@dataclass(frozen=True)
class TaskRead:
    """The chat's task state as a turn found it when its message came in. `state` is None when
    the chat has none, or only one past its two hours. `version` is the version read, 0 when the
    chat has no row, which an answer must still find to be kept."""

    owner: TaskOwner
    state: TaskState | None
    version: int
    at: datetime


def _state(row: Mapping[str, Any]) -> TaskState:
    plan = row["current_plan"]
    saved = plan and "drafted_id" in plan
    return TaskState(
        request=row["request"],
        kind=row["kind"],
        software=row["software"],
        offered=tuple(row["offered"]),
        answer=row["answer"],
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
        return TaskRead(owner, _state(row) if fresh else None, row["version"], uow.now)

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

    async def keep(self, read: TaskRead, state: TaskState) -> int | None:
        """Keeps the state a turn's answer left, as the next version after the one the turn read.
        The new version, or None when the chat's state changed since, so the answer was late and
        nothing changed."""
        owner = read.owner
        async with self._db.transaction("builder") as uow:
            row = await (
                await uow.conn.execute(
                    "INSERT INTO builder.planner_task_states AS s (person, acting_as, chat,"
                    " request, kind, software, offered, answer, current_plan, version,"
                    " last_message_at)"
                    " VALUES (%(person)s, %(acting_as)s, %(chat)s, %(request)s, %(kind)s,"
                    " %(software)s, %(offered)s, %(answer)s, %(plan)s, 1, %(at)s)"
                    " ON CONFLICT (person, acting_as, chat) DO UPDATE SET"
                    " request = EXCLUDED.request, kind = EXCLUDED.kind,"
                    " software = EXCLUDED.software, offered = EXCLUDED.offered,"
                    " answer = EXCLUDED.answer, current_plan = EXCLUDED.current_plan,"
                    " version = s.version + 1,"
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
                    },
                )
            ).fetchone()
            # The person's own states past their two hours are followed no more.
            await uow.conn.execute(
                "DELETE FROM builder.planner_task_states"
                " WHERE person = %s AND last_message_at <= %s",
                (owner.person, uow.now - LASTS),
            )
        return None if row is None else int(row["version"])
