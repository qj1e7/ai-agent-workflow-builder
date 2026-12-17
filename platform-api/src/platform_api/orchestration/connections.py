"""Connection health: whether Jira, GitHub, Teams, Confluence and the AI model work, and the last
result.

A check only reads. It never writes to Jira, GitHub, Teams or Confluence, and it changes nothing
the safety checker allows. A result holds plain words chosen here, never a system's own error
text, and never a token, so it is safe to store and to show.

Each result belongs to one identity: the practice copy, or the adapter with a one-way fingerprint
of the address and the key it used. Only results of the identity in use now are read, so a new
address or a new key starts with no history, and no screen shows what another copy found. Jira
and GitHub are checked with the System keys our blocks and the agents read with (DG13), which an
Admin can change on Settings, Systems while the platform runs, so their identity is read at
each check and view.

The AI model is set up or not as its settings say on every view. Once set up, it is known from
its real calls (`ModelUse`), as the agent runtime tells what they found, for the saved model they
were made with. No check calls it, so none spends a paid call.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any, Final, Literal, Protocol, cast
from zoneinfo import ZoneInfo

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.agents import CallsFailed, CallsFound, ModelAccess
from platform_api.orchestration.confluence_rest import ConfluenceReach, access_token
from platform_api.orchestration.dispatch import (
    PRACTICE,
    ApprovalChannel,
    ApprovalNotice,
    ApprovalOutcome,
    Identity,
    MessageRef,
    identity_of,
)
from platform_api.orchestration.jira_rest import JiraReach
from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable
from platform_api.orchestration.model_settings import SettingsOff, SettingsState, StoredModel
from platform_api.orchestration.system_github import GitHubNotRead, GitHubReached, token_of
from platform_api.orchestration.system_jira import secret_of
from platform_api.shared import TEAM_TIME_ZONE

log = logging.getLogger(__name__)

CHECK_EVERY = timedelta(minutes=5)
"""As often as the schedule tick asked before E10."""

type ConnectionId = Literal["jira", "github", "teams", "confluence", "model"]
type Found = Literal["working", "needs_attention", "not_answering", "not_set_up"]
"""What a reading can find, and so the only states a kept result has."""
type ConnectionState = Literal[
    "working", "needs_attention", "not_answering", "not_set_up", "not_checked"
]

CONNECTION_IDS: Final[tuple[ConnectionId, ...]] = ("jira", "github", "teams", "confluence", "model")
RECHECK_AFTER: Final = timedelta(hours=1)
"""A scheduled tick checks a working connection at most this often. One that does not work is
checked on every tick, so its warning ends soon after it is fixed. Neither spends a limit:
GitHub's rate limit call does not count against it, and Jira's check is one read."""
EXPIRY_WARNING: Final = timedelta(days=14)
"""A key that runs out within this long is raised on Home."""
CHECK_DEADLINE_SECONDS: Final = 15.0

TEAMS_NOT_CHECKED: Final = (
    "Not checked yet. Teams is tried when the first approval request is sent."
)
TEAMS_REFUSED: Final = "Teams did not take the last message."
NOT_ANSWERING: Final = "{name} is not answering."
TOKEN_REFUSED: Final = "{name} does not accept the key."
CHECK_FAILED: Final = "The check of {name} did not finish."
KEY_UNUSABLE: Final = (
    "{name}’s key on Settings, Systems can’t be read with now. Add it again there."
)
FOR_APPROVED_CHANGES: Final = "Jira, for approved changes,"
USED_UP: Final = "your credit or quota is used up."
MODEL_USED_UP: Final = "{name} refused the last call: " + USED_UP
TO_THE_LAST_CALL: Final = " to the last call."
MODEL_ANSWERED: Final = "{name} answered {status}" + TO_THE_LAST_CALL
"""The provider's answer to a call it failed, as a 400 (#476): only its status, since its own
words can quote the key."""


@dataclass(frozen=True)
class Reading:
    """What one probe, or one real use, saw."""

    state: Found
    problem: str | None = None
    expires_at: datetime | None = None
    key_ends_in: str | None = None


class Probe(Protocol):
    async def __call__(self) -> Reading: ...


@dataclass(frozen=True)
class Checked:
    """Asked on Check now and by the tick, and the result kept."""

    probe: Probe


@dataclass(frozen=True)
class InUse:
    """Set up or not as `probe` reads it on every view, because another screen owns that fact and
    a kept copy could disagree with it. Once set up, known from real use: what its last calls
    found, kept for the identity now. With no call yet, it reads as `probe` does. Check now and
    the tick call nothing."""

    probe: Probe


@dataclass(frozen=True)
class Observed:
    """Known only from real use, because a check may not post to the channel. Check now and the
    tick try nothing, and `waiting` says so until the first result."""

    waiting: str


@dataclass(frozen=True)
class Unset:
    """Not set up on this platform, which runs without it. Nothing is tried or kept, and Home
    does not raise it, but whatever needs it reads as needing setup."""

    problem: str


type Known = Checked | InUse | Observed | Unset
type IdentityNow = Callable[[], Awaitable[Identity]]
"""The identity in use now, for a connection whose key can change while the platform runs."""
type KeyHint = Callable[[str | None], str | None]


@dataclass(frozen=True)
class Entry:
    id: ConnectionId
    name: str
    identity: Identity | IdentityNow
    known: Known
    known_as: Mapping[Identity, Known] = field(default_factory=dict[Identity, Known])
    """How another identity is known, for a connection Settings may turn into this one while the
    platform runs: Teams from the practice copy (ADR 0063), and Confluence from none (ADR 0078)."""

    async def identity_now(self) -> Identity:
        identity = self.identity
        return await identity() if callable(identity) else identity

    def known_for(self, identity: Identity) -> Known:
        return self.known_as.get(identity, self.known)


@dataclass(frozen=True)
class Shown:
    """The result a person is shown, and the one different result waiting for a second to agree."""

    state: Found
    problem: str | None
    checked_at: datetime
    """When the reading that set the state was made."""
    last_ok_at: datetime | None
    expires_at: datetime | None
    key_ends_in: str | None
    unconfirmed_state: Found | None = None


def settle(shown: Shown | None, reading: Reading, now: datetime, *, at_once: bool) -> Shown:
    """The new result after one reading. Check now shows what it found. A scheduled check, or a
    real use, changes the state only when two readings in a row agree, so one failed call raises
    no alarm."""
    last_ok = reading_ok_at(shown, reading, now)
    if shown is None or at_once or reading.state in (shown.state, shown.unconfirmed_state):
        return Shown(
            reading.state, reading.problem, now, last_ok, reading.expires_at, reading.key_ends_in
        )
    return replace(shown, unconfirmed_state=reading.state)


def reading_ok_at(shown: Shown | None, reading: Reading, now: datetime) -> datetime | None:
    if reading.state == "working":
        return now
    return None if shown is None else shown.last_ok_at


def due(shown: Shown | None, now: datetime) -> bool:
    """A tick checks a connection never checked with what it uses now, one that does not work or
    waits for a second reading, and a working one after an hour."""
    if shown is None or shown.state != "working" or shown.unconfirmed_state is not None:
        return True
    return now - shown.checked_at >= RECHECK_AFTER


@dataclass(frozen=True)
class ConnectionCheck:
    id: ConnectionId
    name: str
    practice: bool
    state: ConnectionState
    checked_at: datetime | None
    """None while nothing has been tried with what it uses now, and for one read fresh, which is
    not checked, so no time implies a test happened."""
    last_ok_at: datetime | None
    problem: str | None
    key_ends_in: str | None
    expires_at: datetime | None
    fix: str | None

    def runs_out_soon(self, now: datetime) -> bool:
        return self.state == "working" and ends_soon(self.expires_at, now)


def ends_soon(expires_at: datetime | None, now: datetime) -> bool:
    return expires_at is not None and expires_at - now <= EXPIRY_WARNING


def calls_failing(check: ConnectionCheck) -> bool:
    """Whether this is the AI model, and its calls are ones the provider failed with a status,
    as Settings shows them (#476): needs attention for a 4xx, not working right now for a 5xx
    or a 429. Its problem then says only the status, never the provider's own words."""
    return (
        check.id == "model"
        and check.state in ("needs_attention", "not_answering")
        and check.problem is not None
        and check.problem.endswith(TO_THE_LAST_CALL)
    )


def fix_for(
    entry: Entry, state: ConnectionState, *, expiring: bool, problem: str | None = None
) -> str | None:
    match entry.id, state:
        case "confluence", "working" if expiring:
            return "An Admin can add a new one under Settings, Systems."
        case _, "working":
            return (
                f"Ask whoever set up {entry.name} for a new key before this one runs out."
                if expiring
                else None
            )
        case "model", "needs_attention" if problem is not None and problem.endswith(USED_UP):
            return "Add credit with the provider, then try again."
        case "model", "needs_attention" if problem is not None and problem.endswith(
            TO_THE_LAST_CALL
        ):
            return "Connect again under Settings, AI model, and save to test it."
        case "model", "needs_attention":
            return "Paste a new key under Settings, AI model."
        case "model", "not_answering":
            return "Nothing to change yet. Try again in a few minutes."
        case "model", _:
            return "Add an AI model under Settings, AI model."
        case "teams", "not_answering":
            return (
                "An Admin can check the flow, or paste its address again under Settings, Systems."
            )
        case _, "needs_attention":
            return f"Ask whoever set up {entry.name} for a new key."
        case _, "not_answering":
            return "Nothing to change yet. Check again in a few minutes."
        case "confluence", "not_set_up":
            return "An Admin can add it under Settings, Systems."
        case _, "not_set_up":
            return f"Ask whoever set up the platform to connect {entry.name}."
        case _, "not_checked":
            return None


class ConnectionStore:
    async def load(
        self, uow: UnitOfWork, identities: Mapping[ConnectionId, Identity]
    ) -> dict[ConnectionId, Shown]:
        """The result kept for each connection's identity now. Other identities' results stay in
        the table, and are read again only if that identity comes back."""
        ids = list(identities)
        rows = await (
            await uow.conn.execute(
                "SELECT c.* FROM orchestration.connection_checks c "
                "JOIN unnest(%s::text[], %s::text[]) AS now (connection, identity) "
                "USING (connection, identity)",
                (ids, [identities[id] for id in ids]),
            )
        ).fetchall()
        return {cast(ConnectionId, row["connection"]): _shown(row) for row in rows}

    async def lock(self, uow: UnitOfWork, id: ConnectionId, identity: Identity) -> Shown | None:
        row = await (
            await uow.conn.execute(
                "SELECT * FROM orchestration.connection_checks "
                "WHERE connection = %s AND identity = %s FOR UPDATE",
                (id, identity),
            )
        ).fetchone()
        return None if row is None else _shown(row)

    async def save(
        self, uow: UnitOfWork, id: ConnectionId, identity: Identity, shown: Shown
    ) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.connection_checks (connection, identity, state, problem, "
            "checked_at, last_ok_at, expires_at, key_ends_in, unconfirmed_state) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (connection, identity) DO UPDATE SET state = EXCLUDED.state, "
            "problem = EXCLUDED.problem, checked_at = EXCLUDED.checked_at, "
            "last_ok_at = EXCLUDED.last_ok_at, expires_at = EXCLUDED.expires_at, "
            "key_ends_in = EXCLUDED.key_ends_in, unconfirmed_state = EXCLUDED.unconfirmed_state",
            (
                id,
                identity,
                shown.state,
                shown.problem,
                shown.checked_at,
                shown.last_ok_at,
                shown.expires_at,
                shown.key_ends_in,
                shown.unconfirmed_state,
            ),
        )


def _shown(row: dict[str, Any]) -> Shown:
    return Shown(
        state=cast(Found, row["state"]),
        problem=row["problem"],
        checked_at=row["checked_at"],
        last_ok_at=row["last_ok_at"],
        expires_at=row["expires_at"],
        key_ends_in=row["key_ends_in"],
        unconfirmed_state=cast(Found | None, row["unconfirmed_state"]),
    )


class Connections:
    def __init__(
        self,
        db: Database,
        entries: Sequence[Entry],
        store: ConnectionStore | None = None,
    ) -> None:
        self._db = db
        self._entries: dict[ConnectionId, Entry] = {entry.id: entry for entry in entries}
        self._store = store or ConnectionStore()

    async def view(self) -> list[ConnectionCheck]:
        """Every connection with its last result. One the platform checks, and never checked with
        what it uses now, is checked now, once. That check only reads Jira or GitHub, but it keeps
        its result in connection_checks, so this read writes our own row for whoever asks."""
        identities, kept = await self._kept()
        shown: dict[ConnectionId, Shown | None] = {}
        fresh: set[ConnectionId] = set()
        for id, entry in self._entries.items():
            match entry.known_for(identities[id]):
                case InUse(probe):
                    shown[id], read_now = await self._in_use(entry, probe, kept.get(id))
                    if read_now:
                        fresh.add(id)
                case Checked(probe) if id not in kept:
                    shown[id] = await self._check(entry, identities[id], probe, at_once=True)
                case _:
                    shown[id] = kept.get(id)
        now = self._db.clock()
        return [
            self._present(entry, identities[id], shown[id], now, fresh=id in fresh)
            for id, entry in self._entries.items()
        ]

    async def check_now(self, id: str) -> ConnectionCheck | None:
        """Checks one connection and shows what was found. One known only from real use is shown
        as it is, because a check may not post. None for a name nobody has."""
        entry = next((e for e in self._entries.values() if e.id == id), None)
        if entry is None:
            return None
        identity = await entry.identity_now()
        fresh = False
        match entry.known_for(identity):
            case Checked(probe):
                shown = await self._check(entry, identity, probe, at_once=True)
            case InUse(probe):
                kept = (await self._kept())[1].get(entry.id)
                shown, fresh = await self._in_use(entry, probe, kept)
            case Observed():
                shown = (await self._kept())[1].get(entry.id)
            case Unset():
                shown = None
        return self._present(entry, identity, shown, self._db.clock(), fresh=fresh)

    async def check_forever(self, stop: asyncio.Event, every: timedelta = CHECK_EVERY) -> None:
        """Checks what is due every few minutes, as the schedule tick did before E10."""
        while not stop.is_set():
            try:
                await self.check_due()
            except Exception as error:
                log.warning("the connection checks did not finish: %s", type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def check_due(self) -> None:
        """Checks what is due, and lets nothing go wrong on the way."""
        identities, kept = await self._kept()
        now = self._db.clock()
        waiting = [
            (entry, known.probe)
            for entry in self._entries.values()
            if isinstance(known := entry.known_for(identities[entry.id]), Checked)
            and due(kept.get(entry.id), now)
        ]
        await asyncio.gather(
            *(self._check(e, identities[e.id], probe, at_once=False) for e, probe in waiting)
        )

    async def needing_attention(self) -> list[ConnectionCheck]:
        """Connections that do not work, and keys that run out soon. A checked connection is read
        from what was stored and asks nobody, so a fresh stack shows none until a check found
        something. The AI model is read from its own settings, as every view reads it, and is
        listed while it is not set up, because nothing that needs it can run."""
        identities, kept = await self._kept()
        now = self._db.clock()
        found: list[ConnectionCheck] = []
        for id, entry in self._entries.items():
            fresh = False
            if isinstance(known := entry.known, InUse):
                shown, fresh = await self._in_use(entry, known.probe, kept.get(id))
            else:
                shown = kept.get(id)
            if shown is not None:
                found.append(self._present(entry, identities[id], shown, now, fresh=fresh))
        trouble = [
            c for c in found if c.state in ("needs_attention", "not_answering", "not_set_up")
        ]
        ending = sorted(
            (c for c in found if c.runs_out_soon(now)),
            key=lambda c: c.expires_at or now,
        )
        order = {id: place for place, id in enumerate(CONNECTION_IDS)}
        return sorted(trouble, key=lambda c: order[c.id]) + ending

    async def observe(
        self, id: ConnectionId, identity: Identity, reading: Reading, *, at_once: bool = False
    ) -> None:
        """What real use found, such as a post to Teams, kept for the identity that made it. As on
        a tick, a state changes only when two results in a row agree, unless `at_once`, for an
        answer that one call settles, as a provider that refuses the account."""
        async with self._db.transaction("orchestration") as uow:
            shown = settle(
                await self._store.lock(uow, id, identity), reading, uow.now, at_once=at_once
            )
            await self._store.save(uow, id, identity, shown)

    async def _kept(self) -> tuple[dict[ConnectionId, Identity], dict[ConnectionId, Shown]]:
        """Each connection's identity now, and the result kept for it."""
        identities: dict[ConnectionId, Identity] = {
            id: await entry.identity_now() for id, entry in self._entries.items()
        }
        async with self._db.transaction("orchestration") as uow:
            return identities, await self._store.load(uow, identities)

    async def _check(
        self, entry: Entry, identity: Identity, probe: Probe, *, at_once: bool
    ) -> Shown:
        reading = await self._read(entry, probe)
        async with self._db.transaction("orchestration") as uow:
            shown = settle(
                await self._store.lock(uow, entry.id, identity),
                reading,
                uow.now,
                at_once=at_once,
            )
            await self._store.save(uow, entry.id, identity, shown)
        return shown

    async def _read_fresh(self, entry: Entry, probe: Probe) -> Shown:
        reading = await self._read(entry, probe)
        now = self._db.clock()
        return Shown(
            reading.state,
            reading.problem,
            now,
            now if reading.state == "working" else None,
            reading.expires_at,
            reading.key_ends_in,
        )

    async def _in_use(self, entry: Entry, probe: Probe, kept: Shown | None) -> tuple[Shown, bool]:
        """What a connection known from real use shows, and whether it is the fresh read alone:
        the fresh read while it isn't set up or nothing was kept, else what its calls found, with
        the key's end the fresh read says."""
        fresh = await self._read_fresh(entry, probe)
        if fresh.state != "working" or kept is None:
            return fresh, True
        return replace(kept, key_ends_in=fresh.key_ends_in), False

    async def _read(self, entry: Entry, probe: Probe) -> Reading:
        try:
            async with asyncio.timeout(CHECK_DEADLINE_SECONDS):
                return await probe()
        except Exception as error:
            # Only the type is logged, because an error can quote the address or a key.
            log.warning("the check of %s did not finish: %s", entry.id, type(error).__name__)
            return Reading("not_answering", CHECK_FAILED.format(name=entry.name))

    def _present(
        self,
        entry: Entry,
        identity: Identity,
        shown: Shown | None,
        now: datetime,
        *,
        fresh: bool = False,
    ) -> ConnectionCheck:
        """`fresh` for a result read just now and never kept, which has no time, so none implies
        a test happened."""
        practice = identity == PRACTICE
        known = entry.known_for(identity)
        if isinstance(known, Unset):
            return ConnectionCheck(
                id=entry.id,
                name=entry.name,
                practice=practice,
                state="not_set_up",
                checked_at=None,
                last_ok_at=None,
                problem=known.problem,
                key_ends_in=None,
                expires_at=None,
                fix=fix_for(entry, "not_set_up", expiring=False),
            )
        if shown is None:
            return ConnectionCheck(
                id=entry.id,
                name=entry.name,
                practice=practice,
                state="not_checked",
                checked_at=None,
                last_ok_at=None,
                problem=known.waiting if isinstance(known, Observed) else None,
                key_ends_in=None,
                expires_at=None,
                fix=None,
            )
        check = ConnectionCheck(
            id=entry.id,
            name=entry.name,
            practice=practice,
            state=shown.state,
            checked_at=None if fresh else shown.checked_at,
            last_ok_at=None if fresh else shown.last_ok_at,
            problem=shown.problem,
            key_ends_in=shown.key_ends_in,
            expires_at=shown.expires_at,
            fix=None,
        )
        soon = check.runs_out_soon(now)
        # Half a day past noon_of, the day itself is over.
        passed = check.expires_at is not None and now - check.expires_at >= timedelta(hours=12)
        ending = "The key’s end date has passed." if passed else "The key runs out soon."
        return replace(
            check,
            problem=check.problem or (ending if soon else None),
            fix=fix_for(entry, shown.state, expiring=soon, problem=shown.problem),
        )


class JiraChecker(Protocol):
    async def check(self) -> JiraReach: ...


class SystemKeyed(Protocol):
    """A system our blocks and the agents read with its System key on Settings, Systems (DG13)."""

    async def key_now(self) -> KeyInUse | KeyUnusable | None: ...


class SystemJiraChecker(SystemKeyed, JiraChecker, Protocol): ...


class ConfluenceChecker(SystemKeyed, Protocol):
    async def check(self) -> ConfluenceReach: ...


class SystemGitHubChecker(SystemKeyed, Protocol):
    async def check(self) -> GitHubReached | GitHubNotRead: ...


class ModelView(Protocol):
    async def view(self) -> SettingsState: ...


class ModelInUse(ModelView, Protocol):
    async def in_use(self, access: ModelAccess) -> StoredModel | None:
        """The saved model, when `access` is exactly the one runs use now."""
        ...


def jira_probe(jira: JiraChecker, name: str, key_ends_in: str | None) -> Probe:
    async def probe() -> Reading:
        match await jira.check():
            case "working":
                return Reading("working", key_ends_in=key_ends_in)
            case "token_refused":
                return Reading(
                    "needs_attention", TOKEN_REFUSED.format(name=name), key_ends_in=key_ends_in
                )
            case "address_refused":
                return Reading(
                    "needs_attention", KEY_UNUSABLE.format(name=name), key_ends_in=key_ends_in
                )
            case "not_answering":
                return Reading("not_answering", NOT_ANSWERING.format(name=name))

    return probe


def noon_of(day: date, zone: ZoneInfo) -> datetime:
    """A moment that reads as this day in the team's zone and in those near it."""
    return datetime.combine(day, time(12), zone)


def confluence_probe(
    confluence: ConfluenceChecker,
    settings_end_in: str | None,
    hint: KeyHint,
    zone: ZoneInfo = TEAM_TIME_ZONE,
) -> Probe:
    """Asks Confluence who the key it has now is, as Jira is asked. It reads no page. Confluence
    doesn't say when a token ends, so an Admin did (ADR 0071, build step 6)."""

    async def probe() -> Reading:
        expires_at = None
        match await confluence.key_now():
            case KeyUnusable(why="refused"):
                return Reading("needs_attention", TOKEN_REFUSED.format(name="Confluence"))
            case KeyUnusable(why="no_answer"):
                return Reading("not_answering", NOT_ANSWERING.format(name="Confluence"))
            case KeyUnusable():
                return Reading("needs_attention", KEY_UNUSABLE.format(name="Confluence"))
            case KeyInUse() as key:
                # A sign-in's token changes within the hour, so its end names no key.
                ends_in = None if key.signs_in else hint(access_token(key))
                expires_at = None if key.ends_on is None else noon_of(key.ends_on, zone)
            case None:
                ends_in = settings_end_in
        found = await jira_probe(confluence, "Confluence", ends_in)()
        return replace(found, expires_at=expires_at) if found.state == "working" else found

    return probe


def system_identity(
    system: ConnectionId, keyed: SystemKeyed, without_key: Identity, practice_at: str | None
) -> IdentityNow:
    """The copy a connection checked with a System key reaches: `without_key` while the system
    has none, the practice copy for a key at the practice Jira's address, else a one-way
    fingerprint of the key's address and fields and of `without_key`, which Jira's check also
    asks. So a new key starts with no history, and a key put back finds its own. A sign-in goes by
    its account, since its token changes within the hour. The day a person said the key ends
    counts too, so a new day ends the warning about the old one."""

    async def now() -> Identity:
        match await keyed.key_now():
            case None:
                return without_key
            case KeyUnusable():
                return identity_of(system, without_key, "unusable")
            case KeyInUse(address=address) if address == practice_at:
                return PRACTICE
            case KeyInUse() as key:
                told = dict(key.data) if key.signs_in is None else {"account": key.account}
                if key.ends_on is not None:
                    told["ends_on"] = key.ends_on.isoformat()
                fields = json.dumps(told, sort_keys=True, default=str)
                return identity_of(system, without_key, key.address, key.kind, fields)

    return now


def system_jira_probe(
    reads: SystemJiraChecker, writer: JiraChecker, writer_ends_in: str | None, hint: KeyHint
) -> Probe:
    """Jira as our blocks and the agents read it, with Jira's System key now, and the write
    connector's account, which makes approved changes (deploys.APPROVED_JIRA), so Home's Jira
    works only when both do. With no System key the reads are the writer's, checked once."""

    async def probe() -> Reading:
        match await reads.key_now():
            case KeyUnusable():
                return Reading("needs_attention", KEY_UNUSABLE.format(name="Jira"))
            case None:
                return await jira_probe(writer, "Jira", writer_ends_in)()
            case KeyInUse() as key:
                read = await jira_probe(reads, "Jira", hint(secret_of(key)))()
        if read.state != "working":
            return read
        written = await jira_probe(writer, FOR_APPROVED_CHANGES, writer_ends_in)()
        return read if written.state == "working" else written

    return probe


def system_github_probe(github: SystemGitHubChecker, hint: KeyHint) -> Probe:
    """GitHub as our blocks and the agents read it: with GitHub's System key now, or GitHub's
    public API with no key."""

    async def probe() -> Reading:
        match await github.key_now():
            case KeyUnusable():
                return Reading("needs_attention", KEY_UNUSABLE.format(name="GitHub"))
            case None:
                token = None
            case KeyInUse() as key:
                token = token_of(key)
        match await github.check():
            case GitHubReached(expires_at=expires_at):
                return Reading("working", expires_at=expires_at, key_ends_in=hint(token))
            case GitHubNotRead(failure="refused") if token is not None:
                return Reading("needs_attention", TOKEN_REFUSED.format(name="GitHub"))
            case GitHubNotRead(failure="no_key"):
                return Reading("needs_attention", KEY_UNUSABLE.format(name="GitHub"))
            case GitHubNotRead(failure="unavailable" | "rate_limited"):
                return Reading("not_answering", NOT_ANSWERING.format(name="GitHub"))
            case GitHubNotRead():
                return Reading(
                    "not_answering", "GitHub answered in a way the platform did not expect."
                )

    return probe


def model_probe(models: ModelView) -> Probe:
    async def probe() -> Reading:
        state = await models.view()
        if not state.available:
            return Reading("not_set_up", SettingsOff().message)
        if state.active is None:
            return Reading("not_set_up", "No AI model is turned on.")
        return Reading("working", key_ends_in=state.active.key_hint)

    return probe


def model_identity(models: ModelView) -> IdentityNow:
    """The saved model now, by a one-way fingerprint of its entry, which never holds the key. A
    model saved again, even with the same key, starts with no history, since its save tested it."""

    async def now() -> Identity:
        active = (await models.view()).active
        return Identity("model") if active is None else identity_of("model", active.digest)

    return now


def model_entry(models: ModelView) -> Entry:
    return Entry("model", "AI model", model_identity(models), InUse(model_probe(models)))


class ModelUse:
    """What the AI model's real calls found, as the agent runtime tells it for each request
    (`X-Model-Calls`), kept as the AI model's result for the saved model they were made with. A
    call made with any other model or key is not the one Settings shows, so it changes nothing.
    A refusal and an answer each settle it at once: a provider that refuses the key or the
    account refuses every call. Nobody answering, or a call the provider failed (#476), needs two
    calls in a row, as a tick does, since one request can fail alone. A 4xx says the request
    as made is wrong, so it needs attention. A 5xx or a 429 is the provider's own trouble."""

    def __init__(self, connections: Connections, models: ModelInUse) -> None:
        self._connections = connections
        self._models = models

    async def seen_calls(self, access: ModelAccess, found: CallsFound | CallsFailed) -> None:
        active = await self._models.in_use(access)
        if active is None:
            return
        name = active.provider
        match found:
            case CallsFailed(model=model) if model != active.model:
                # The drafter calls its own model with the saved key.
                return
            case CallsFailed(status=status):
                busy = status >= 500 or status == 429
                problem = MODEL_ANSWERED.format(name=name, status=status)
                reading = Reading("not_answering" if busy else "needs_attention", problem)
                at_once = False
            case "answered":
                reading, at_once = Reading("working"), True
            case "key_refused":
                reading, at_once = Reading("needs_attention", TOKEN_REFUSED.format(name=name)), True
            case "out_of_credit":
                reading, at_once = Reading("needs_attention", MODEL_USED_UP.format(name=name)), True
            case "unreachable":
                reading, at_once = Reading("not_answering", NOT_ANSWERING.format(name=name)), False
        identity = identity_of("model", active.digest)
        await self._connections.observe("model", identity, reading, at_once=at_once)


async def practice_teams() -> Reading:
    """The practice copy of Teams always takes a message."""
    return Reading("working")


class WatchedChannel:
    """The approval channel, keeping how each post went as the result of the channel that
    posted it. A real Teams channel is judged by its own posts, and a check never posts."""

    def __init__(self, channel: ApprovalChannel, connections: Connections) -> None:
        self._channel = channel
        self._connections = connections

    async def name_now(self) -> str:
        return await self._channel.name_now()

    async def identity_now(self) -> Identity:
        return await self._channel.identity_now()

    async def announce(self, notice: ApprovalNotice) -> MessageRef:
        return await self._watched(self._channel.announce(notice))

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None:
        await self._watched(self._channel.update(ref, outcome))

    async def _watched[T](self, post: Awaitable[T]) -> T:
        identity = await self._channel.identity_now()
        if identity == PRACTICE:
            # The practice copy is checked, never known from use.
            return await post
        try:
            result = await post
        except Exception:
            await self._keep(identity, Reading("not_answering", TEAMS_REFUSED))
            raise
        await self._keep(identity, Reading("working"))
        return result

    async def _keep(self, identity: Identity, reading: Reading) -> None:
        try:
            await self._connections.observe("teams", identity, reading)
        except Exception as error:
            # The post's own result stands either way: a post that went out and then failed its
            # outbox row would be posted again.
            log.warning("the result of a Teams post was not kept: %s", type(error).__name__)
