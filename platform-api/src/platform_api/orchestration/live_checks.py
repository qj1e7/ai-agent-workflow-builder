"""The live check (ADR 0067, sections 1 to 3 and 5): whether each write line of a version still
fits the real system.

It only reads, calls no AI model and writes nothing to any system. It asks as the account that
makes the write: the writer account for our block's new tickets, and Jira's System key for n8n's
Jira block. Each line gets one of five results: Fits, Doesn't fit, Key refused, No answer, or Not
checked, which passes.

A Jira line fits when its issue type is in the project's list, every field Jira marks required
and has no default for is one the write sends (Jira fills the reporter, and the project and issue
type are always sent), and every field the write sends is on the create screen. A 403 on create
metadata, a missing project and an account that may create no ticket there don't fit.

Systems are asked side by side. Each ask has its own time limit, and one more try after a short
wait when there was no answer. The whole check has one time limit, and a line not answered by
then is No answer. A Fits reading of Jira from the last 10 minutes answers for any line of the same
account, project and issue type, across replicas (live_check_store), but only with Fits: a line
it doesn't fit is asked of Jira again, so a field Jira takes now is never refused from memory.
While another check asks Jira for the same reading, a check waits for it as long as its own time
still leaves room for one ask, then asks Jira itself, and reads the store once more before it says
No answer. A Data Center older than 8.4 is known for a day once its version is read, so its
lines say Not checked without asking."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Collection, Coroutine, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal, Protocol

from platform_api.db import Database
from platform_api.orchestration import live_check_words as words
from platform_api.orchestration.confluence_rest import (
    ConfluenceForbidden,
    ConfluenceGone,
    ConfluenceKeyRefused,
    ConfluenceNoAnswer,
    ConfluenceNotAsked,
    PageAccess,
    PageFound,
    SpaceAccess,
    SpaceFound,
    SpaceNotAsked,
)
from platform_api.orchestration.dispatch import Identity
from platform_api.orchestration.jira import (
    CreateMeta,
    CreateMetaResult,
    MetaAddressRefused,
    MetaForbidden,
    MetaGone,
    MetaNoAnswer,
    MetaNotOffered,
    MetaRefused,
)
from platform_api.orchestration.live_check_lines import (
    ADDS_AND_EDITS_PAGES,
    ANY_CUSTOM_FIELD,
    CANT_NAME_IN_TEAMS,
    CONFLUENCE_SAID,
    POSTS_IN_CHANNELS,
    TEAMS_SAID,
    ConfluencePage,
    ConfluenceSpace,
    JiraNewTicket,
    NotCheckedLine,
    WriteLine,
    needed_by,
)
from platform_api.orchestration.live_check_store import (
    Kept,
    LiveCheckStore,
    Reading,
    ReadingKey,
    Screen,
    screen_of,
)

JIRA_FILLS: Final = frozenset({"reporter", "project", "issuetype"})
"""Fields Jira fills itself, or that every write sends, so a required one is never missing."""
ALWAYS_SENT: Final = frozenset({"project", "issuetype"})
"""Fields every create sends, which a create screen may not list."""


@dataclass(frozen=True)
class Limits:
    ask_seconds: float = 3.0
    """Each try of one system."""
    total_seconds: float = 8.0
    retry_wait_seconds: float = 0.5
    poll_seconds: float = 0.1
    last_read_seconds: float = 0.5
    """Kept at the end of the whole check to read the store once more, so a Fits another check
    kept meanwhile answers before No answer does, and to keep the reading."""
    reuse: timedelta = timedelta(minutes=10)
    old_jira_kept: timedelta = timedelta(days=1)

    @property
    def lease(self) -> timedelta:
        """As long as a replica may take to ask: two tries and the wait between them."""
        return timedelta(seconds=2 * self.ask_seconds + self.retry_wait_seconds + 1)


LIMITS: Final = Limits()
"""ADR 0067's: 3 seconds an ask, 8 seconds the whole check, a Fits reused for 10 minutes."""


@dataclass(frozen=True)
class Fits:
    not_checked: tuple[str, ...] = ()
    """Parts that can't be checked first, in words."""

    @property
    def words(self) -> str | None:
        if not self.not_checked:
            return None
        return words.PARTS_NOT_CHECKED.format(parts=words.listed(self.not_checked))


@dataclass(frozen=True)
class DoesntFit:
    words: str
    fields: tuple[str, ...] = ()
    """The required fields the write doesn't send, by the names Jira's create metadata gave them,
    each capped (`field_name`), for the Needs you row. Never a name from anywhere else."""
    issue_type_missing: bool = False
    """The project has no issue type by the line's name or id, so for our block only the platform
    team can fix it (JIRA_ISSUE_TYPE, ADR 0067, section 8)."""


@dataclass(frozen=True)
class KeyRefused:
    words: str


@dataclass(frozen=True)
class NoAnswer:
    words: str


@dataclass(frozen=True)
class NotChecked:
    words: str


type LineResult = Fits | DoesntFit | KeyRefused | NoAnswer | NotChecked
type Outcome = Literal["fits", "doesnt_fit", "key_refused", "no_answer", "not_checked"]
type Stop = DoesntFit | KeyRefused | NoAnswer
STOP_ORDER: Final = (DoesntFit, KeyRefused, NoAnswer)
"""Which result a stopped check gives first: what someone must change, then a key, then an
outage, which ends by itself."""


@dataclass(frozen=True)
class LiveCheck:
    readings: tuple[tuple[WriteLine, LineResult], ...]

    @property
    def passes(self) -> bool:
        """Every line fits or says Not checked."""
        return self.stop is None

    @property
    def stop(self) -> Stop | None:
        """The result that stops a run, a yes or a deploy, or None."""
        for kind in STOP_ORDER:
            for _, result in self.readings:
                if isinstance(result, kind):
                    return result
        return None


def outcome_of(result: LineResult) -> Outcome:
    match result:
        case Fits():
            return "fits"
        case DoesntFit():
            return "doesnt_fit"
        case KeyRefused():
            return "key_refused"
        case NoAnswer():
            return "no_answer"
        case NotChecked():
            return "not_checked"


def said_before_deploy(line: WriteLine, result: LineResult) -> str:
    """A line's result among the checks before deploy (ADR 0067, section 7). Doesn't fit, Key
    refused and Not checked say what a run's line says. A line that fits says what fits, and No
    answer says what it couldn't check, since no run is behind it."""
    match result:
        case Fits(not_checked=()):
            return _fits(line)
        case Fits(not_checked=parts):
            return words.FITS_BUT.format(fits=_fits(line), parts=words.listed(parts))
        case NoAnswer():
            return words.CANT_CHECK.format(system=line.system, what=_what(line))
        case DoesntFit(words=said) | KeyRefused(words=said) | NotChecked(words=said):
            return said


def _fits(line: WriteLine) -> str:
    match line:
        case JiraNewTicket():
            return words.TICKETS_FIT.format(project=line.project)
        case ConfluencePage():
            return words.PAGE_FITS.format(page=line.page_id)
        case ConfluenceSpace():
            return words.SPACE_FOUND.format(space=line.space)
        case NotCheckedLine():
            return line.words


def _what(line: WriteLine) -> str:
    match line:
        case JiraNewTicket():
            return words.NEW_TICKETS.format(project=line.project)
        case ConfluencePage():
            return words.PAGE.format(page=line.page_id)
        case ConfluenceSpace():
            return words.NEW_PAGES.format(space=line.space)
        case NotCheckedLine():
            return line.system


class CreateMetadata(Protocol):
    async def create_metadata(
        self,
        project: str,
        issue_type: str,
        *,
        by: Literal["name", "id"] = "name",
        timeout: float = ...,
    ) -> CreateMetaResult: ...


@dataclass(frozen=True)
class JiraAccount:
    """An account the check asks Jira as, and its identity."""

    identity: Identity
    jira: CreateMetadata


type SystemKeyJira = Callable[[], Awaitable[JiraAccount | None]]
"""Jira's System key now, as n8n's Jira block writes with it, or None when it can't be used."""


class ConfluenceAccess(Protocol):
    async def page_access(self, page_id: str, *, timeout: float = ...) -> PageAccess: ...

    async def space_access(self, space: str, *, timeout: float = ...) -> SpaceAccess: ...

    async def gives(self) -> frozenset[str] | None:
        """What the sign-in it writes with may do, or None when no sign-in says."""
        ...


type SignInAccess = Callable[[], Awaitable[Mapping[str, frozenset[str]]]]
"""What each system's sign-in may do, by the name the workflow report gives the system, from our
own database (`SystemKeys.access`)."""
type Sleep = Callable[[float], Awaitable[None]]


class LiveChecks:
    def __init__(
        self,
        db: Database,
        writer: JiraAccount,
        system_key: SystemKeyJira,
        confluence: ConfluenceAccess | None,
        *,
        access: SignInAccess | None = None,
        limits: Limits = LIMITS,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._db = db
        self._writer = writer
        self._system_key = system_key
        self._confluence = confluence
        self._access = access
        self._limits = limits
        self._sleep = sleep
        self._store = LiveCheckStore()
        self._old: dict[Identity, datetime] = {}
        """Accounts whose Jira is older than 8.4, with when that was read (ADR 0067, section 2)."""

    async def check(self, lines: Sequence[WriteLine], *, fresh: bool = False) -> LiveCheck:
        """Each line's result. `fresh` reuses no reading made before this check began."""
        groups: dict[Hashable, list[Asked]] = {}
        for line in lines:
            if not isinstance(line, NotCheckedLine):
                groups.setdefault(_key(line), []).append(line)
        ends = time.monotonic() + self._limits.total_seconds
        asks = {
            key: asyncio.create_task(self._asking(group, fresh, ends))
            for key, group in groups.items()
        }
        answers: dict[Hashable, Reading | LineResult] = {}
        needing = {line.system for line in lines if needed_by(line)}
        access = asyncio.create_task(self._gives(needing)) if needing else None
        if asks:
            done, pending = await asyncio.wait(asks.values(), timeout=self._limits.total_seconds)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            answers = {key: task.result() for key, task in asks.items() if task in done}
        gives = dict[str, frozenset[str] | None]() if access is None else await access
        return LiveCheck(
            tuple(
                (
                    line,
                    _unread(line, gives)
                    or _lacks(line, gives.get(line.system))
                    or _result(line, answers),
                )
                for line in lines
            )
        )

    async def _gives(self, systems: Collection[str]) -> Mapping[str, frozenset[str] | None]:
        """What the sign-in of each of these systems may do, by its name in the workflow report.
        Confluence's is the one its own asks are made with. A system whose sign-in can't be read
        in time is None, so a line with no ask of its own never passes (`_unread`)."""
        found: dict[str, frozenset[str] | None] = {}
        try:
            async with asyncio.timeout(self._limits.ask_seconds):
                if self._confluence is not None and CONFLUENCE_SAID in systems:
                    confluence = await self._confluence.gives()
                    if confluence is not None:
                        found[CONFLUENCE_SAID] = confluence
                if self._access is not None and set(systems) - {CONFLUENCE_SAID}:
                    given = await self._access()
                    found |= {s: a for s, a in given.items() if s != CONFLUENCE_SAID}
        except TimeoutError:
            found |= {system: None for system in systems if system not in found}
        return found

    def _asking(
        self, group: Sequence[Asked], fresh: bool, ends: float
    ) -> Coroutine[None, None, Reading | LineResult]:
        """One ask for every line of one key, which are all of one kind, done by `ends`."""
        line = group[0]
        match line:
            case JiraNewTicket():
                tickets = [each for each in group if isinstance(each, JiraNewTicket)]
                return self._jira(line, tickets, fresh, ends)
            case ConfluencePage():
                return self._page(line.page_id)
            case ConfluenceSpace():
                return self._space(line.space)

    async def _jira(
        self, line: JiraNewTicket, judged: Sequence[JiraNewTicket], fresh: bool, ends: float
    ) -> Reading | LineResult:
        """A kept Fits reading answers only while every line of this ask fits it (ADR 0067,
        sections 3 and 5). One that a line doesn't fit is read again, as a fresh check reads.

        While another check holds the lease, this one waits for its reading as long as the whole
        check still has time for one ask of its own, then asks Jira itself: waiting is never No
        answer. Before it says No answer, it reads the store once more, so a Fits the holder kept
        meanwhile answers. No database connection is held while Jira is asked."""
        account = self._writer if line.asks_as == "writer" else await self._system_key()
        if account is None:
            return KeyRefused(words.KEY_REFUSED.format(system="Jira"))
        if self._known_old(account.identity):
            return NotChecked(words.OLD_JIRA)
        key = ReadingKey(line.asks_as, account.identity, line.project, line.issue_type)
        limits = self._limits
        began = self._db.clock()
        since = began if fresh else began - limits.reuse
        asks_end = ends - limits.last_read_seconds
        own_ask_at = asks_end - limits.ask_seconds
        lease = None
        while True:
            async with self._db.transaction("orchestration") as uow:
                kept = await self._store.fits(uow, key, since)
                if kept is not None and (since == began or _fits_all(judged, kept)):
                    return kept
                if kept is not None:
                    since = began
                    continue
                lease = await self._store.claim(uow, key, since, uow.now + limits.lease)
            if lease is not None or time.monotonic() >= own_ask_at:
                break
            await asyncio.sleep(limits.poll_seconds)
        meta = await self._create_metadata(account, line, asks_end)
        if (
            isinstance(meta, MetaNoAnswer)
            and time.monotonic() + limits.retry_wait_seconds < asks_end
        ):
            await self._sleep(limits.retry_wait_seconds)
            meta = await self._create_metadata(account, line, asks_end)
        reading = _reading(line, meta)
        if isinstance(meta, MetaNotOffered):
            self._old[account.identity] = self._db.clock()
        async with self._db.transaction("orchestration") as uow:
            if isinstance(meta, MetaNoAnswer):
                kept = await self._store.fits(uow, key, since, lock=True)
                if kept is not None and (since == began or _fits_all(judged, kept)):
                    await self._store.give_back(uow, key, lease)
                    return kept
            await self._store.save(uow, key, reading, lease)
        return reading

    async def _create_metadata(
        self, account: JiraAccount, line: JiraNewTicket, asks_end: float
    ) -> CreateMetaResult:
        """One try, for up to 3 seconds, and never past `asks_end`."""
        seconds = min(self._limits.ask_seconds, asks_end - time.monotonic())
        if seconds <= 0:
            return MetaNoAnswer("timeout")
        try:
            async with asyncio.timeout(seconds):
                return await account.jira.create_metadata(
                    line.project, line.issue_type, by=line.by, timeout=seconds
                )
        except TimeoutError:
            return MetaNoAnswer("timeout")

    def _known_old(self, identity: Identity) -> bool:
        read_at = self._old.get(identity)
        return read_at is not None and self._db.clock() - read_at < self._limits.old_jira_kept

    async def _page(self, page_id: str) -> LineResult:
        confluence = self._confluence
        if confluence is None:
            return NotChecked(words.NO_CONFLUENCE)
        answer = await self._confluence_try(lambda t: confluence.page_access(page_id, timeout=t))
        if isinstance(answer, ConfluenceNoAnswer):
            await self._sleep(self._limits.retry_wait_seconds)
            answer = await self._confluence_try(
                lambda t: confluence.page_access(page_id, timeout=t)
            )
        match answer:
            case PageFound(may_update=True):
                return Fits()
            case PageFound() | ConfluenceForbidden():
                return DoesntFit(words.MAY_NOT_UPDATE.format(page=page_id))
            case ConfluenceNotAsked(why):
                return NotChecked(words.CONFLUENCE_NOT_ASKED[why])
            case ConfluenceGone():
                return DoesntFit(words.PAGE_GONE.format(page=page_id))
            case _:
                return _confluence_failed(answer)

    async def _space(self, space: str) -> LineResult:
        confluence = self._confluence
        if confluence is None:
            return NotChecked(words.NO_CONFLUENCE)
        answer = await self._confluence_try(lambda t: confluence.space_access(space, timeout=t))
        if isinstance(answer, ConfluenceNoAnswer):
            await self._sleep(self._limits.retry_wait_seconds)
            answer = await self._confluence_try(lambda t: confluence.space_access(space, timeout=t))
        match answer:
            case SpaceFound():
                return Fits((words.ADDING_PAGES,))
            case ConfluenceNotAsked(why):
                return NotChecked(words.CONFLUENCE_NOT_ASKED[why])
            case SpaceNotAsked():
                return NotChecked(words.SPACE_BY_NUMBER.format(space=space))
            case ConfluenceGone() | ConfluenceForbidden():
                return DoesntFit(words.SPACE_GONE.format(space=space))
            case _:
                return _confluence_failed(answer)

    async def _confluence_try[T](
        self, ask: Callable[[float], Awaitable[T]]
    ) -> T | ConfluenceNoAnswer:
        seconds = self._limits.ask_seconds
        try:
            async with asyncio.timeout(seconds):
                return await ask(seconds)
        except TimeoutError:
            return ConfluenceNoAnswer()


type Asked = JiraNewTicket | ConfluencePage | ConfluenceSpace


def _key(line: Asked) -> Hashable:
    """Lines with one key share one ask."""
    match line:
        case JiraNewTicket():
            return ("jira", line.asks_as, line.project, line.issue_type, line.by)
        case ConfluencePage():
            return ("page", line.page_id)
        case ConfluenceSpace():
            return ("space", line.space)


def _unread(line: WriteLine, gives: Mapping[str, frozenset[str] | None]) -> NoAnswer | None:
    """A line with no ask of its own, such as Teams', whose sign-in's access could not be read in
    time. A line with its own ask, such as Confluence's, is answered by that ask, which reads the
    same sign-in."""
    unread = isinstance(line, NotCheckedLine) and bool(needed_by(line))
    unread = unread and line.system in gives and gives[line.system] is None
    return NoAnswer(words.NO_ANSWER.format(system=line.system)) if unread else None


def _lacks(line: WriteLine, gives: frozenset[str] | None) -> DoesntFit | None:
    """A change the system's sign-in has no access for, whatever the system says of the place
    (ADR 0071, section 6)."""
    missing = sorted(needed_by(line) - gives) if gives is not None else []
    if gives is None or not missing:
        return None
    access = words.listed(missing)
    if line.system == TEAMS_SAID:
        # Only a person signs in there, and is never asked for more than posting.
        if CANT_NAME_IN_TEAMS in missing:
            return DoesntFit(words.CANT_TELL_IN_TEAMS.format(block=line.blocks[0]))
        if missing == [POSTS_IN_CHANNELS]:
            return DoesntFit(words.TEAMS_ONLY_READS)
        return DoesntFit(words.NEVER_ASKED_FOR.format(access=access, provider="Microsoft"))
    said = words.LACKS_ACCESS if ADDS_AND_EDITS_PAGES in gives else words.READ_ONLY_SIGN_IN
    return DoesntFit(said.format(access=access, system=line.system))


def _result(line: WriteLine, answers: dict[Hashable, Reading | LineResult]) -> LineResult:
    if isinstance(line, NotCheckedLine):
        return NotChecked(line.words)
    answer = answers.get(_key(line))
    if answer is None:
        return NoAnswer(words.NO_ANSWER.format(system=line.system))
    if isinstance(answer, Screen):
        return _judged(line, answer) if isinstance(line, JiraNewTicket) else Fits()
    if isinstance(answer, Kept):
        return _kept_result(answer)
    return answer


def _confluence_failed(answer: ConfluenceKeyRefused | ConfluenceNoAnswer) -> LineResult:
    if isinstance(answer, ConfluenceKeyRefused):
        by_admin = words.KEY_REFUSED.format(system="Confluence")
        return KeyRefused(by_admin if answer.on_settings else words.CONFLUENCE_KEY_REFUSED)
    return NoAnswer(words.NO_ANSWER.format(system="Confluence"))


def _reading(line: JiraNewTicket, meta: CreateMetaResult) -> Reading:
    """What Jira's answer says for every line of this account, project and issue type."""
    project, issue_type = line.project, line.issue_type
    match meta:
        case CreateMeta(issue_types=()):
            return Kept("doesnt_fit", words.MAY_NOT_CREATE.format(project=project))
        case CreateMeta(issue_type=None):
            said = words.NO_ISSUE_TYPE.format(project=project, issue_type=issue_type)
            return Kept("doesnt_fit", said, issue_type_missing=True)
        case CreateMeta():
            return screen_of(meta)
        case MetaRefused():
            return Kept("key_refused", words.KEY_REFUSED.format(system="Jira"))
        case MetaAddressRefused():
            return Kept("key_refused", words.address_refused("Jira"))
        case MetaForbidden():
            return Kept("doesnt_fit", words.MAY_NOT_CREATE.format(project=project))
        case MetaGone():
            said = words.NOT_FOUND.format(project=project, issue_type=issue_type)
            return Kept("doesnt_fit", said)
        case MetaNoAnswer():
            return Kept("no_answer", words.NO_ANSWER.format(system="Jira"))
        case MetaNotOffered():
            return Kept("not_checked", words.OLD_JIRA)


def _kept_result(kept: Kept) -> LineResult:
    match kept.state:
        case "doesnt_fit":
            return DoesntFit(kept.words, issue_type_missing=kept.issue_type_missing)
        case "key_refused":
            return KeyRefused(kept.words)
        case "no_answer":
            return NoAnswer(kept.words)
        case "not_checked":
            return NotChecked(kept.words)


def _fits_all(lines: Sequence[JiraNewTicket], screen: Screen) -> bool:
    return all(isinstance(_judged(line, screen), Fits) for line in lines)


def _judged(line: JiraNewTicket, screen: Screen) -> LineResult:
    """Whether what this line sends fits the create screen Jira gave."""
    on_screen = {field.field_id for field in screen.fields}
    missing = [
        words.field_name(field.name)
        for field in screen.fields
        if field.required
        and not field.has_default
        and field.field_id not in JIRA_FILLS
        and not _may_send(line, field.field_id)
    ]
    extra = [
        words.field_name(words.SHOWN_NAMES.get(field_id, field_id))
        for field_id in sorted(line.sends - on_screen - ALWAYS_SENT)
    ]
    said: list[str] = []
    if missing:
        said.append(words.NEEDS.format(project=line.project, fields=words.listed(missing)))
    if extra:
        said.append(words.NO_LONGER_TAKES.format(project=line.project, fields=words.listed(extra)))
    if said:
        return DoesntFit(" ".join(said), tuple(missing))
    return Fits(line.not_checked)


def _may_send(line: JiraNewTicket, field_id: str) -> bool:
    if field_id in line.sends or field_id in line.maybe:
        return True
    return field_id.startswith("customfield_") and ANY_CUSTOM_FIELD in line.maybe
