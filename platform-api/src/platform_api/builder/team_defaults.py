"""Team defaults (DG14): the Jira project and who approves, each a value or "Ask each time", and
the usual number of records above which an Ask an Approver step asks, which always has a value (ADR
0070, section 5). Who approves is any Approver on the team, or 2 Approvers, one after the other,
at each Ask an Approver step (DG15).

A default is copied into a draft's plan when the draft is made, as a guess the card shows with
Change, and nothing reads it at run time. So changing a default changes no live workflow until a
version made after it is deployed. A run time is never filled from a default. Admins change the
defaults (ADR 0069), with no approval, and each change is kept with who made it.

The Teams channel and the time zone are shown beside them but can't be changed here yet: Tell
posts to the one channel its flow names, and the checker holds every version to the platform's
time zone."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from platform_api.builder.ask_words import USE_A_WHOLE_NUMBER, USUAL_AT_FIRST, typed_number
from platform_api.builder.drafted_settings import (
    ANY_APPROVER,
    APPROVERS,
    TWO_APPROVERS,
    Source,
    Sources,
)
from platform_api.builder.place_links import Named, NotAdded, Reach, ours_first
from platform_api.db import Connection, Database
from platform_api.orchestration import TYPE_OF, DrafterFacts, PlanSetting, RolesNow, WorkflowPlan
from platform_api.shared import Principal, acting_name, may_change_settings, real_of

type DefaultKey = Literal["jira_project", "approvers", "ask_above"]

KEYS: Final[tuple[DefaultKey, ...]] = ("jira_project", "approvers", "ask_above")
LABELS: Final[Mapping[DefaultKey, str]] = {
    "jira_project": "Jira project",
    "approvers": "Who approves",
    "ask_above": "Records before an Approver is asked",
}
ONLY_ADMINS: Final = "Only an Admin can change Settings."
NOT_A_CHOICE: Final = "Pick one of the choices, or Ask each time."
SHOWN: Final = 20
"""The newest changes the tab shows."""


@dataclass(frozen=True)
class DefaultChange:
    key: DefaultKey
    value: str | None
    was: str | None
    """The value before. None for Ask each time, and for a change from before it was kept."""
    by_name: str
    """As the list shows who made it: "Alice, acting as Bob" while Alice acted as Bob."""
    summary: str
    at: datetime


@dataclass(frozen=True)
class DefaultsNow:
    values: Mapping[DefaultKey, str | None]
    changes: tuple[DefaultChange, ...]


@dataclass(frozen=True)
class NotAnAdmin:
    words: str = ONLY_ADMINS


@dataclass(frozen=True)
class NotAChoice:
    words: str = NOT_A_CHOICE


SAID: Final[Mapping[DefaultKey, str]] = {
    "jira_project": "the Jira project",
    "approvers": "who approves",
    "ask_above": "the records before an Approver is asked",
}


def change_words(person: str, key: DefaultKey, was: str | None, value: str | None) -> str:
    label = SAID[key]
    if key == "ask_above":
        return f"{person} moved {label} from {was} to {value}."
    if value is None:
        return f"{person} set {label} to Ask each time."
    return f"{person} set {label} to {value}."


def copied_into(
    plan: WorkflowPlan,
    sources: Sources,
    defaults: Mapping[DefaultKey, str | None],
    facts: DrafterFacts,
) -> tuple[WorkflowPlan, dict[str, Source]]:
    """The plan with each Jira project nobody gave filled in from the team's default, as a guess,
    and who approves too, with where each came from. A project goes where Propose a change writes
    only when the change may go there. Any Approver fills the Approvers of a write through our
    blocks, and two Approvers fills them only where an Ask an Approver step can ask two, which
    the layout then sets to two (`counted`). Nothing else changes, and a run time is never
    filled."""
    project = defaults.get("jira_project")
    proposes = {b.name for b in plan.blocks if b.type == TYPE_OF["propose"]}
    added: dict[str, Source] = {}
    settings: list[PlanSetting] = []
    for setting in plan.settings:
        writes = any(f.block in proposes for f in setting.fills)
        fits = project is not None and (not writes or project in facts.jira_writes)
        if setting.kind == "jira_project" and setting.mark == "needed" and fits:
            assert project is not None
            setting = setting.model_copy(update={"value": project, "mark": "guessed"})
            added[setting.id] = Source(project, "default", None)
        settings.append(setting)
    who = defaults.get("approvers")
    fits = {
        ANY_APPROVER: any(b.type == TYPE_OF["write"] for b in plan.blocks),
        TWO_APPROVERS: any(b.type == TYPE_OF["ask"] for b in plan.blocks),
    }
    if who is not None and fits.get(who, False) and APPROVERS not in sources:
        added[APPROVERS] = Source(who, "default", None)
    return plan.model_copy(update={"settings": settings}), added


class TeamDefaults:
    def __init__(
        self,
        db: Database,
        reach: Reach | None,
        writes: Sequence[str],
        time_zone: str,
        people: RolesNow | None = None,
    ) -> None:
        self._db = db
        self._people = people
        """The People list, read again at the moment of writing (ADR 0069)."""
        self.time_zone = time_zone
        """Shown beside the defaults. The checker holds every version to it."""
        self._reach = reach
        self._writes = tuple(writes)
        """The team's own Jira projects, where Propose a change writes."""

    async def seed(self, jira_project: str) -> None:
        """The defaults the platform's settings gave before DG14: the watchlist's Jira project,
        and the Approvers asked each time, then the usual number. Only a missing key is added, so
        it can run twice."""
        async with self._db.transaction("builder") as uow:
            for key, value in (
                ("jira_project", jira_project),
                ("approvers", None),
                ("ask_above", str(USUAL_AT_FIRST)),
            ):
                await uow.conn.execute(
                    "INSERT INTO builder.team_defaults (key, value) VALUES (%(key)s, %(value)s)"
                    " ON CONFLICT (key) DO NOTHING",
                    {"key": key, "value": value},
                )

    async def values(self) -> dict[DefaultKey, str | None]:
        async with self._db.connection("builder") as conn:
            return await self._read(conn)

    @staticmethod
    async def _read(conn: Connection) -> dict[DefaultKey, str | None]:
        rows = await (await conn.execute("SELECT key, value FROM builder.team_defaults")).fetchall()
        found: dict[str, Any] = {row["key"]: row["value"] for row in rows}
        found["ask_above"] = found.get("ask_above") or str(USUAL_AT_FIRST)
        return {key: found.get(key) for key in KEYS}

    async def usual_number(self) -> int:
        """Above how many records a new Ask an Approver step asks."""
        return int((await self.values())["ask_above"] or USUAL_AT_FIRST)

    async def now(self) -> DefaultsNow:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT key, value, was, changed_by_name, summary, changed_at"
                    " FROM builder.team_default_changes ORDER BY id DESC LIMIT %(n)s",
                    {"n": SHOWN},
                )
            ).fetchall()
        changes = tuple(
            DefaultChange(
                r["key"],
                r["value"],
                r["was"],
                r["changed_by_name"],
                r["summary"],
                r["changed_at"],
            )
            for r in rows
        )
        return DefaultsNow(await self.values(), changes)

    async def choices(self, key: DefaultKey) -> tuple[tuple[Named, ...], str | None]:
        """What the default can be set to, and why some may be missing, as when Jira can't list
        its projects just now. The usual number is typed, so it has none."""
        if key == "ask_above":
            return (), None
        if key == "approvers":
            return (Named(ANY_APPROVER, ANY_APPROVER), Named(TWO_APPROVERS, TWO_APPROVERS)), None
        listed = NotAdded() if self._reach is None else await self._reach.listed("jira_project")
        return ours_first((Named(value, value) for value in self._writes), listed)

    async def change(
        self, key: DefaultKey, value: str | None, person: Principal
    ) -> DefaultsNow | NotAnAdmin | NotAChoice:
        if not may_change_settings(person.roles):
            return NotAnAdmin()
        if key == "ask_above":
            number = None if value is None else typed_number(value)
            if number is None:
                return NotAChoice(USE_A_WHOLE_NUMBER)
            value = str(number)
        elif value is not None:
            offered, _ = await self.choices(key)
            if value not in {named.value for named in offered}:
                return NotAChoice()
        # The roles are read again at the moment of writing, not as the request came in. The
        # People list sits in another context's schema, so its transaction stays open, holding
        # the person's row, until the default is written: no role change lands in between.
        async with self._db.transaction("orchestration") as held:
            if self._people is not None:
                roles = await self._people.roles_now(held, person.user_id)
                if roles is None or not may_change_settings(roles):
                    return NotAnAdmin()
            await self._write(key, value, person)
        return await self.now()

    async def _write(self, key: DefaultKey, value: str | None, person: Principal) -> None:
        """One change at a time, so each names the value it replaced."""
        name = acting_name(person.display, None if person.real is None else person.real.display)
        who = name if person.real is None else f"{name},"
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('team-default:' || %s, 0))", (key,)
            )
            was = (await self._read(uow.conn))[key]
            if was == value:
                return
            await uow.conn.execute(
                "INSERT INTO builder.team_defaults (key, value, changed_by, changed_at)"
                " VALUES (%(key)s, %(value)s, %(by)s, %(at)s)"
                " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value,"
                " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at",
                {"key": key, "value": value, "by": person.user_id, "at": uow.now},
            )
            await uow.conn.execute(
                "INSERT INTO builder.team_default_changes"
                " (key, was, value, changed_by, changed_by_real, changed_by_name, summary,"
                " changed_at) VALUES (%(key)s, %(was)s, %(value)s, %(by)s, %(real)s, %(name)s,"
                " %(summary)s, %(at)s)",
                {
                    "key": key,
                    "was": was,
                    "value": value,
                    "by": person.user_id,
                    "real": real_of(person),
                    "name": name,
                    "summary": change_words(who, key, was, value),
                    "at": uow.now,
                },
            )
