"""Teams posts on Settings, Systems (ADR 0063): the approval requests, the Tell posts and the team
requests, each an address of a Power Automate flow, with the two channel names and the Tell's
email list. They are one setup, kept by orchestration in a table of its own.

Each address is a bearer secret, so it is sealed by the vault port, as a System key and a model
key are, and never shown, logged or echoed, not even to the person who saved it. It is never a
System key row, so it never reaches n8n: only platform-api's senders open it.

Any Operator saves an address, with no approval. It is read as the client reads it
(`teams_flows.read_flow`), judged by DG-NET, and saved only once the flow takes a test post in our
own fixed words. A value saved here wins over the deploy's settings, Disconnect included, and a
sealed value that can't be opened counts as not connected and never falls back to the deploy's.

Only a different Tell flow pauses the workflows that tell (section 5). The builder counts and
pauses them (`TellRecords`), since the deploy records are its own. A change of the approval or the
request address pauses nothing (section 6).
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

import httpx

from platform_api.db import Connection, Database
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.n8n_credentials import Vault
from platform_api.orchestration.platform_addresses import PlatformAddresses
from platform_api.orchestration.service import RolesNow
from platform_api.orchestration.systems_history import (
    LABELS,
    LineKind,
    PostsKind,
    SystemsLine,
    systems_line,
)
from platform_api.orchestration.teams import AdaptiveCard, TextBlock, webhook_message
from platform_api.orchestration.teams_flows import (
    FlowAddress,
    FlowMark,
    NoHostsListed,
    NotAFlow,
    mark_of,
    read_flow,
)
from platform_api.request_cause import outside_call
from platform_api.shared import Principal, UserId, may_change_settings, real_of

log = logging.getLogger(__name__)

KINDS: Final[tuple[PostsKind, ...]] = ("approvals", "tell", "requests")
"""The card's rows, in the order it shows them."""

ONLY_ADMINS: Final = "Only an Admin can change Settings."
CANT_KEEP: Final = (
    "Teams posts can’t be saved yet. Ask whoever runs the platform to set its settings key."
)
PASTE_IT: Final = "Paste the address from your flow’s first step."
NOT_REACHED: Final = (
    "That address leads to one of the platform’s own, or the platform can’t find it. Nothing "
    "changed."
)
TOO_SOON: Final = "Wait a minute before the next test post."
NOT_TAKEN: Final = "The flow didn’t take the test post ({answer}). Nothing changed."
NO_ANSWER: Final = "no answer"
NOT_ONE_EMAIL: Final = "“{email}” isn’t one email."
NOT_A_DOMAIN: Final = "{email} isn’t at a domain the team may email."
LINE_NOT_ONE_EMAIL: Final = "One line isn’t an email."
LINE_NOT_A_DOMAIN: Final = "One line isn’t at a domain the team may email."
QUOTED_UP_TO: Final = 80
"""An entry longer, or with a /, ? or =, may be an address pasted in the wrong box, so the
refusal never says it back (Fable m1)."""
CHANNEL_NAME: Final = "A channel name is 1 to 80 characters."
TEST_POST: Final = "A test post from AI Workflow Builder."
TEST_POST_SAYS: Final = "Teams posts are connected here. No action needed."
TEST_SUBJECT: Final = "A test from AI Workflow Builder"
TEST_EMAIL: Final = (
    "<p>A test from AI Workflow Builder. Tell posts are connected. No action needed.</p>"
)
TEST_EVERY: Final = timedelta(minutes=1)
FLOW_SECONDS: Final = 10.0
CHANNEL_CHARS: Final = 80
LIST_MOST: Final = 50

_history = ConfirmationStore()


class FlowDidNotAnswer(Exception):
    """The post may or may not have gone. Its message names no address, only why. `maybe_sent`
    is False only when the post surely never left, as when the flow's host could not be reached,
    and True once it may have, as when the flow took it and then gave no answer in time."""

    def __init__(self, why: str, maybe_sent: bool = True) -> None:
        super().__init__(why)
        self.maybe_sent = maybe_sent


NEVER_SENT: Final = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
"""Failures that come before any byte of the post leaves, so it surely never reached the flow."""


class FlowPoster:
    """Every post to a Teams flow: the test post, approval cards, team request cards and Tells.

    It sends through the transport alone, so httpx's client never logs the address, and no
    redirect is ever followed. In wiring the transport is DG-NET's vetted one, which looks the name
    up as it connects (ADR 0063, section 3, step 3). The flow's answer is never read: only its
    status leaves here."""

    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self._transport = transport
        self.closed = False

    async def post(self, url: str, body: Mapping[str, Any]) -> int:
        try:
            request = httpx.Request(
                "POST",
                url,
                json=dict(body),
                extensions={"timeout": httpx.Timeout(FLOW_SECONDS).as_dict()},
            )
            with outside_call() as record:
                response = await self._transport.handle_async_request(request)
                record.call_answered(response.status_code)
                await response.aclose()
        except Exception as error:
            maybe_sent = isinstance(error, httpx.TransportError) and not isinstance(
                error, NEVER_SENT
            )
            raise FlowDidNotAnswer(type(error).__name__, maybe_sent) from None
        return response.status_code

    async def close(self) -> None:
        await self._transport.aclose()
        self.closed = True


@dataclass(frozen=True)
class DeployTeams:
    """The deploy's own values, from the platform's settings: a starting value only (section 7)."""

    approvals: str | None = field(repr=False)
    requests: str | None = field(repr=False)
    tell: str | None = field(repr=False)
    channel: str
    email_to: tuple[str, ...]

    def address(self, kind: PostsKind) -> str | None:
        return {"approvals": self.approvals, "tell": self.tell, "requests": self.requests}[kind]


@dataclass(frozen=True)
class Connected:
    url: str = field(repr=False)
    flow: FlowMark
    channel: str | None
    email_to: tuple[str, ...] = ()
    from_settings: bool = False
    """The deploy's value: nobody saved one on Settings."""
    connected_by: UserId | None = None
    connected_by_name: str | None = None
    connected_at: datetime | None = None
    renewed_by_name: str | None = None
    renewed_at: datetime | None = None
    chosen_by: frozenset[UserId] = frozenset()
    """Everyone who chose where its posts go: who saved it since the flow changed and nobody on
    the email list before was left (ADR 0070, section 2)."""


type NotConnectedWhy = Literal["none", "cant_open", "host_not_listed"]


@dataclass(frozen=True)
class NotConnected:
    channel: str | None
    email_to: tuple[str, ...] = ()
    why: NotConnectedWhy = "none"

    @property
    def cant_open(self) -> bool:
        return self.why == "cant_open"


type Posting = Connected | NotConnected


@dataclass(frozen=True)
class TeamsNow:
    approvals: Posting
    tell: Posting
    requests: Posting

    def of(self, kind: PostsKind) -> Posting:
        return {"approvals": self.approvals, "tell": self.tell, "requests": self.requests}[kind]

    def requests_go_to(self) -> Posting:
        """Team requests post at their own address, else, with none saved or set, at the approval
        requests one (ADR 0038). One saved that can't be used sends nowhere else."""
        none = isinstance(self.requests, NotConnected) and self.requests.why == "none"
        return self.approvals if none else self.requests


@dataclass(frozen=True)
class TellFlowConnected:
    """A time the Tell flow became a flow it wasn't. A deploy record that named no flow goes by
    the first one connected after it (section 5)."""

    flow: FlowMark
    by: UserId | None
    by_name: str | None
    at: datetime
    at_upgrade: bool = False


class TellRecords(Protocol):
    """The builder's deploy records, as a Tell save needs them."""

    async def would_pause(self, flow: FlowMark) -> list[str]:
        """How many live workflows that tell go by a flow other than `flow`."""
        ...

    async def note_first(self, flows: Sequence[TellFlowConnected]) -> None:
        """Beside each record that named no flow, the first flow connected after it."""
        ...


@dataclass(frozen=True)
class TeamsGiven:
    address: str | None = field(default=None, repr=False)
    channel: str | None = None
    email_to: tuple[str, ...] | None = None
    confirm: bool = False


type RefusedWhy = Literal["not_admin", "cant_keep", "no_hosts", "refused", "too_soon"]
type RefusedCode = Literal[
    "not_admin",
    "cant_keep",
    "no_hosts",
    "not_a_flow",
    "paste_it",
    "channel_name",
    "list_too_long",
    "not_one_email",
    "not_a_domain",
    "not_reached",
    "too_soon",
    "not_taken",
]
"""A fixed reason, the only part of a refusal the log keeps: the words can quote an email."""


@dataclass(frozen=True)
class Refused:
    words: str
    """For the person who tried, and nobody else. Never logged."""
    code: RefusedCode
    why: RefusedWhy = "refused"


@dataclass(frozen=True)
class AskFirst:
    """What the save would do that the person should know first. Nothing was posted."""

    words: str


@dataclass(frozen=True)
class Saved:
    said: str
    paused: int = 0


type Saving = Saved | AskFirst | Refused


@dataclass(frozen=True)
class Disconnected:
    pass


def pauses_words(names: Sequence[str]) -> str:
    if len(names) == 1:
        return f"This pauses {names[0]} until it is deployed again."
    listed = f"{', '.join(names[:-1])} and {names[-1]}"
    return f"This pauses {len(names)} live workflows until each is deployed again: {listed}."


def waiting_words(count: int) -> str:
    cards = (
        "1 approval is waiting. Its card stays"
        if count == 1
        else f"{count} approvals are waiting. Their cards stay"
    )
    return f"{cards} in the old channel, and nobody is nudged in the new one."


def _paused_words(count: int) -> str:
    match count:
        case 0:
            return "Nothing paused."
        case 1:
            return "1 workflow paused."
        case _:
            return f"{count} workflows paused."


def _were_waiting(count: int) -> str:
    return "1 approval was waiting." if count == 1 else f"{count} approvals were waiting."


_FLOW: Final = "flow …"


def _flow_words(flow: FlowMark) -> str:
    return f"{_FLOW}{flow.end}" if flow.end else "the flow in the platform’s settings"


def flow_end(words: str) -> str | None:
    """The end of the flow that `_flow_words` named, or None when it had none."""
    return words.removeprefix(_FLOW) if words.startswith(_FLOW) else None


def _email_problem(email: str, domains: frozenset[str]) -> Refused | None:
    """Why `email` can't be on the list: not one email in its shape as TELL_EMAIL_TO's, or at a
    domain the team may not email (section 3, step 4)."""
    local, at, domain = email.partition("@")
    if (
        not (at and local and "." in domain)
        or any(c.isspace() or c in ";,<>\"'()[]\\" for c in email)
        or "@" in domain
    ):
        words = NOT_ONE_EMAIL.format(email=email) if _sayable(email) else LINE_NOT_ONE_EMAIL
        return Refused(words, "not_one_email")
    if domain.lower() not in domains:
        words = NOT_A_DOMAIN.format(email=email) if _sayable(email) else LINE_NOT_A_DOMAIN
        return Refused(words, "not_a_domain")
    return None


def _sayable(email: str) -> bool:
    return len(email) <= QUOTED_UP_TO and not any(c in email for c in "/?=")


def _test_body(kind: PostsKind, email_to: tuple[str, ...]) -> dict[str, Any]:
    """Our own fixed words, with no run's data. Tell posts email the list too, when it has
    anyone on it."""
    card = AdaptiveCard(
        fallbackText=TEST_POST,
        body=[TextBlock(text=TEST_POST, weight="bolder"), TextBlock(text=TEST_POST_SAYS)],
        actions=[],
    )
    body = webhook_message(card)
    if kind == "tell" and email_to:
        body |= {
            "emailSubject": TEST_SUBJECT,
            "emailHtml": TEST_EMAIL,
            "emailTo": "; ".join(email_to),
        }
    return body


def _sent_words(kind: PostsKind, channel: str | None, emailed: bool) -> str:
    where = channel or "the channel your flow posts in"
    return f"Sent a test post. Check {where}{' and your inbox' if emailed else ''}."


TELL_SYSTEMS: Final = ("Teams", "email", "Teams and email")
"""The systems a deploy record names for a Tell's place (builder/workflow_report.py)."""


async def renewals_shown(conn: Connection) -> dict[datetime, PostsKind]:
    """Whose address each kind's last renewal was, by when. A renewal's line in the settings
    history names only the flow, which more than one kind may post through."""
    rows = await (
        await conn.execute(
            "SELECT kind, renewed_at FROM orchestration.teams_posts WHERE renewed_at IS NOT NULL"
        )
    ).fetchall()
    return {row["renewed_at"]: row["kind"] for row in rows}


async def tell_renewed(conn: Connection) -> tuple[str, datetime] | None:
    """Who renewed the Tell flow's address last, by name, and when: a renewal pauses nothing, so
    the run log says it (ADR 0063, section 5)."""
    row = await (
        await conn.execute(
            "SELECT r.display, t.renewed_at FROM orchestration.teams_posts t"
            " LEFT JOIN orchestration.people r ON r.id = t.renewed_by"
            " WHERE t.kind = 'tell' AND t.sealed IS NOT NULL AND t.renewed_at IS NOT NULL"
        )
    ).fetchone()
    return None if row is None else (row["display"] or "Someone", row["renewed_at"])


_ROW = """
    SELECT t.kind, t.sealed, t.mark, t.flow_end, t.channel, t.email_to, t.connected_by,
        c.display AS connected_by_name, t.connected_at, t.renewed_by,
        r.display AS renewed_by_name, t.renewed_at,
        coalesce(t.chosen_by, array_remove(ARRAY[t.connected_by, t.renewed_by, t.changed_by], NULL))
            AS chosen_by
    FROM orchestration.teams_posts t
    LEFT JOIN orchestration.people c ON c.id = t.connected_by
    LEFT JOIN orchestration.people r ON r.id = t.renewed_by
"""


class TeamsSetup:
    def __init__(
        self,
        db: Database,
        vault: Vault | None,
        addresses: PlatformAddresses,
        people: RolesNow,
        deploy: DeployTeams,
        hosts: frozenset[str],
        email_domains: frozenset[str],
        poster: FlowPoster,
        deploys_waiting: Callable[[], Awaitable[int]] | None = None,
    ) -> None:
        self._db = db
        self._vault = vault
        self._addresses = addresses
        self._people = people
        self._deploy = deploy
        self._hosts = hosts
        self._domains = email_domains
        self._poster = poster
        self._deploys_waiting = deploys_waiting
        self._records: TellRecords | None = None

    def serve(self, records: TellRecords) -> None:
        """The builder's side, bound once both are built."""
        self._records = records

    async def settle(self) -> None:
        """Beside each deploy record that named no flow, the first flow connected after it. The
        flow in use counts as connected now, so a record goes by it before a different one is
        compared: the deploy's own flow, or a saved one back from "can't open". One no row keeps
        yet is kept. The save does it before it asks and again under the lock, and the sweep
        before each look, for a record written meanwhile."""
        if self._records is None:
            return
        flows = await self.tell_flows()
        in_use = (await self.now()).tell
        if isinstance(in_use, Connected):
            flows = [*flows, await self._in_use(in_use, flows)]
        await self._records.note_first(flows)

    async def _in_use(
        self, in_use: Connected, flows: Sequence[TellFlowConnected]
    ) -> TellFlowConnected:
        async with self._db.transaction("orchestration") as uow:
            if not flows or flows[-1].flow.mark != in_use.flow.mark:
                await uow.conn.execute(
                    "INSERT INTO orchestration.tell_flows (mark, flow_end, connected_at)"
                    " VALUES (%s, %s, %s)",
                    (in_use.flow.mark, in_use.flow.end, uow.now),
                )
            return TellFlowConnected(
                in_use.flow, in_use.connected_by, in_use.connected_by_name, uow.now
            )

    def counts_deploys(self, waiting: Callable[[], Awaitable[int]]) -> None:
        """The deploy approvals still waiting, bound once they are built."""
        self._deploys_waiting = waiting

    @property
    def hosts_named(self) -> bool:
        return bool(self._hosts)

    @property
    def keeps(self) -> bool:
        return self._vault is not None

    @property
    def poster(self) -> FlowPoster:
        return self._poster

    @property
    def deploy(self) -> DeployTeams:
        return self._deploy

    @property
    def db(self) -> Database:
        return self._db

    async def now(self) -> TeamsNow:
        """Where each kind of post goes now, read when it is asked, so nothing needs a restart."""
        async with self._db.connection("orchestration") as conn:
            rows = {row["kind"]: row for row in await (await conn.execute(_ROW)).fetchall()}
        return TeamsNow(*(self._posting(kind, rows.get(kind)) for kind in KINDS))

    async def tell_flows(self) -> list[TellFlowConnected]:
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT mark, flow_end, connected_by, connected_by_name, connected_at,"
                    " at_upgrade FROM orchestration.tell_flows ORDER BY connected_at, id"
                )
            ).fetchall()
        return [
            TellFlowConnected(
                FlowMark(row["mark"], row["flow_end"]),
                None if row["connected_by"] is None else UserId(row["connected_by"]),
                row["connected_by_name"],
                row["connected_at"],
                row["at_upgrade"],
            )
            for row in rows
        ]

    async def may_change_settings_now(self, person: Principal) -> bool:
        async with self._db.transaction("orchestration") as uow:
            roles = await self._people.roles_now(uow, person.user_id)
        return roles is not None and may_change_settings(roles)

    def _posting(self, kind: PostsKind, row: Mapping[str, Any] | None) -> Posting:
        if row is None:
            channel = None if kind == "requests" else self._deploy.channel
            email_to = self._deploy.email_to if kind == "tell" else ()
            url = self._deploy.address(kind)
            if url is None:
                return NotConnected(channel, email_to)
            return Connected(url, mark_of(url), channel, email_to, from_settings=True)
        channel = None if kind == "requests" else row["channel"]
        email_to = self._still_allowed(tuple(row["email_to"])) if kind == "tell" else ()
        if row["sealed"] is None:
            return NotConnected(channel, email_to)
        url = None if self._vault is None else self._vault.open(row["sealed"])
        if url is None:
            return NotConnected(channel, email_to, "cant_open")
        if not isinstance(read_flow(url, self._hosts), FlowAddress):
            return NotConnected(channel, email_to, "host_not_listed")
        return Connected(
            url,
            FlowMark(row["mark"], row["flow_end"]),
            channel,
            email_to,
            connected_by=None if row["connected_by"] is None else UserId(row["connected_by"]),
            connected_by_name=row["connected_by_name"],
            connected_at=row["connected_at"],
            renewed_by_name=row["renewed_by_name"],
            renewed_at=row["renewed_at"],
            chosen_by=frozenset(UserId(person) for person in row["chosen_by"]),
        )

    def _still_allowed(self, email_to: tuple[str, ...]) -> tuple[str, ...]:
        """A saved list, less anyone at a domain TELL_EMAIL_DOMAINS no longer names, so a
        narrower setting applies at once, as a host no longer listed does (Fable m3)."""
        if not self._domains:
            return email_to
        return tuple(e for e in email_to if e.rpartition("@")[2].lower() in self._domains)

    async def save(self, kind: PostsKind, given: TeamsGiven, person: Principal) -> Saving:
        """The address, its channel's name and, for Tell posts, the email list, once the flow
        takes a test post. A try that changes nothing is logged with who and why, never the
        address (section 8)."""
        saving = await self._save(kind, given, person)
        if isinstance(saving, Refused):
            log.warning(
                "%s's save of %s was refused: why=%s", person.user_id, LABELS[kind], saving.code
            )
        return saving

    async def _save(self, kind: PostsKind, given: TeamsGiven, person: Principal) -> Saving:
        if not await self.may_change_settings_now(person):
            return Refused(ONLY_ADMINS, "not_admin", "not_admin")
        if self._vault is None:
            return Refused(CANT_KEEP, "cant_keep", "cant_keep")
        if not self._hosts:
            return Refused(NoHostsListed().words, "no_hosts", "no_hosts")
        if kind == "tell":
            await self.settle()
        now = (await self.now()).of(kind)
        address = self._address(given.address, now)
        if isinstance(address, Refused):
            return address
        channel = self._channel(kind, given.channel, now)
        if isinstance(channel, Refused):
            return channel
        email_to = await self._email_to(kind, given.email_to, now)
        if isinstance(email_to, Refused):
            return email_to
        moved = not (isinstance(now, Connected) and now.flow == address.mark)
        if moved and not given.confirm:
            ask = await self._ask_first(kind, address.mark)
            if ask is not None:
                return ask
        if self._addresses.named(address.host) or not await self._addresses.vetted(address.host):
            return Refused(NOT_REACHED, "not_reached")
        if not await self._may_test(person):
            return Refused(TOO_SOON, "too_soon", "too_soon")
        try:
            answer = await self._poster.post(address.url, _test_body(kind, email_to))
        except FlowDidNotAnswer:
            return Refused(NOT_TAKEN.format(answer=NO_ANSWER), "not_taken")
        if not 200 <= answer < 300:
            return Refused(NOT_TAKEN.format(answer=answer), "not_taken")
        return await self._keep(kind, address, channel, email_to, person)

    def _address(self, given: str | None, now: Posting) -> FlowAddress | Refused:
        """The pasted address, or with none, the saved one, judged again by today's hosts."""
        if given is not None and given.strip():
            text = given
        elif isinstance(now, Connected) and not now.from_settings:
            text = now.url
        else:
            return Refused(PASTE_IT, "paste_it")
        match read_flow(text, self._hosts):
            case FlowAddress() as address:
                return address
            case NoHostsListed() as none:
                return Refused(none.words, "no_hosts", "no_hosts")
            case NotAFlow() as not_a_flow:
                return Refused(not_a_flow.words, "not_a_flow")

    def _channel(self, kind: PostsKind, given: str | None, now: Posting) -> str | None | Refused:
        if kind == "requests":
            return None
        if given is None:
            return now.channel or self._deploy.channel
        name = given.strip()
        if not 1 <= len(name) <= CHANNEL_CHARS or not name.isprintable():
            return Refused(CHANNEL_NAME, "channel_name")
        return name

    async def _email_to(
        self, kind: PostsKind, given: tuple[str, ...] | None, now: Posting
    ) -> tuple[str, ...] | Refused:
        if kind != "tell":
            return ()
        if given is None:
            given = now.email_to
        listed = tuple(dict.fromkeys(e.strip() for e in given if e.strip()))
        if len(listed) > LIST_MOST:
            return Refused(f"The list holds at most {LIST_MOST} emails.", "list_too_long")
        domains = self._domains or await self._signed_in_domains()
        for email in listed:
            if (problem := _email_problem(email, domains)) is not None:
                return problem
        return listed

    async def _signed_in_domains(self) -> frozenset[str]:
        """The domains of people who signed in through the organisation's sign-in, never of a
        person only added to the People list (the Fable review, M6)."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT lower(split_part(email, '@', 2)) AS domain"
                    " FROM orchestration.people"
                    " WHERE entra_oid IS NOT NULL AND bound_at IS NOT NULL"
                    " AND removed_at IS NULL"
                )
            ).fetchall()
        return frozenset(row["domain"] for row in rows if row["domain"])

    async def _ask_first(self, kind: PostsKind, flow: FlowMark) -> AskFirst | None:
        if kind == "tell" and (names := await self._would_pause(flow)):
            return AskFirst(pauses_words(names))
        if kind == "approvals" and (count := await self.approvals_waiting()):
            return AskFirst(waiting_words(count))
        return None

    async def _would_pause(self, flow: FlowMark) -> Sequence[str]:
        return () if self._records is None else await self._records.would_pause(flow)

    async def approvals_waiting(self) -> int:
        """Run approvals and deploy approvals still waiting for a decision."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT count(*) AS n FROM orchestration.runs WHERE state = 'AwaitingApproval'"
                )
            ).fetchone()
        runs = 0 if row is None else int(row["n"])
        deploys = 0 if self._deploys_waiting is None else await self._deploys_waiting()
        return runs + deploys

    async def _may_test(self, person: Principal) -> bool:
        """One test post a person a minute. The try is kept before the post, so two at once
        can't both post."""
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "INSERT INTO orchestration.teams_test_posts (user_id, at) VALUES (%s, %s)"
                    " ON CONFLICT (user_id) DO UPDATE SET at = EXCLUDED.at"
                    " WHERE orchestration.teams_test_posts.at <= %s"
                    " RETURNING user_id",
                    (person.user_id, uow.now, uow.now - TEST_EVERY),
                )
            ).fetchone()
        return row is not None

    async def _keep(
        self,
        kind: PostsKind,
        address: FlowAddress,
        channel: str | None,
        email_to: tuple[str, ...],
        person: Principal,
    ) -> Saving:
        assert self._vault is not None
        flow = address.mark
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "LOCK TABLE orchestration.teams_posts IN SHARE ROW EXCLUSIVE MODE"
            )
            roles = await self._people.roles_now(uow, person.user_id)
            if roles is None or not may_change_settings(roles):
                return Refused(ONLY_ADMINS, "not_admin", "not_admin")
            row = await (await uow.conn.execute(_ROW + " WHERE t.kind = %s", (kind,))).fetchone()
            was = self._posting(kind, row)
            same = isinstance(was, Connected) and was.flow == flow
            paused = 0
            if kind == "tell" and not same:
                await self.settle()
                paused = len(await self._would_pause(flow))
            waiting = 0 if same or kind != "approvals" else await self.approvals_waiting()
            kept = same and row is not None
            renewed = same and isinstance(was, Connected) and was.url != address.url
            connected = (row["connected_by"], row["connected_at"]) if kept and row else None
            # They start again only when the flow is surely another one and nobody is left on the
            # list it had. A disconnected row has no mark, so the same flow may be coming back.
            listed = {e.lower() for e in (row["email_to"] if row else ())}
            another = row is not None and row["mark"] not in (None, flow.mark)
            stays = not another or not listed.isdisjoint(e.lower() for e in email_to)
            chosen_by = sorted({*(row["chosen_by"] if stays and row else ()), person.user_id})
            renewal = (
                (person.user_id, uow.now)
                if renewed
                else (row["renewed_by"], row["renewed_at"])
                if kept and row
                else (None, None)
            )
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_posts (kind, sealed, mark, flow_end, channel,"
                " email_to, connected_by, connected_at, renewed_by, renewed_at, changed_by,"
                " changed_at, chosen_by)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (kind) DO UPDATE SET sealed = EXCLUDED.sealed, mark = EXCLUDED.mark,"
                " flow_end = EXCLUDED.flow_end, channel = EXCLUDED.channel,"
                " email_to = EXCLUDED.email_to, connected_by = EXCLUDED.connected_by,"
                " connected_at = EXCLUDED.connected_at, renewed_by = EXCLUDED.renewed_by,"
                " renewed_at = EXCLUDED.renewed_at, changed_by = EXCLUDED.changed_by,"
                " changed_at = EXCLUDED.changed_at, chosen_by = EXCLUDED.chosen_by",
                (
                    kind,
                    self._vault.seal(address.url),
                    flow.mark,
                    flow.end,
                    channel,
                    list(email_to),
                    person.user_id if connected is None else connected[0],
                    uow.now if connected is None else connected[1],
                    *renewal,
                    person.user_id,
                    uow.now,
                    chosen_by,
                ),
            )
            if kind == "tell" and not same:
                await uow.conn.execute(
                    "INSERT INTO orchestration.tell_flows (mark, flow_end, connected_by,"
                    " connected_by_name, connected_at) VALUES (%s, %s, %s, %s, %s)",
                    (flow.mark, flow.end, person.user_id, person.display, uow.now),
                )
            for line in _history_lines(
                kind, person.display, was, flow, channel, email_to, renewed, paused, waiting
            ):
                await _history.record_systems_change(
                    uow, person.user_id, line, changed_by_real=real_of(person)
                )
        if kind == "tell" and not same and self._records is not None:
            await self._records.note_first(await self.tell_flows())
        return Saved(_sent_words(kind, channel, kind == "tell" and bool(email_to)), paused)

    async def disconnect(self, kind: PostsKind, person: Principal) -> Disconnected | Refused:
        """An empty value that wins over the deploy's, so a removed address never comes back at
        the next restart. It pauses nothing (section 5), and records stay as they are. The email
        list stays, and so does who chose it."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "LOCK TABLE orchestration.teams_posts IN SHARE ROW EXCLUSIVE MODE"
            )
            roles = await self._people.roles_now(uow, person.user_id)
            if roles is None or not may_change_settings(roles):
                log.warning(
                    "%s's Disconnect of %s was refused: why=not_admin",
                    person.user_id,
                    LABELS[kind],
                )
                return Refused(ONLY_ADMINS, "not_admin", "not_admin")
            row = await (await uow.conn.execute(_ROW + " WHERE t.kind = %s", (kind,))).fetchone()
            was = self._posting(kind, row)
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_posts (kind, sealed, mark, flow_end, channel,"
                " email_to, changed_by, changed_at, chosen_by)"
                " VALUES (%s, NULL, NULL, NULL, %s, %s, %s, %s, %s)"
                " ON CONFLICT (kind) DO UPDATE SET sealed = NULL, mark = NULL, flow_end = NULL,"
                " connected_by = NULL, connected_at = NULL, renewed_by = NULL, renewed_at = NULL,"
                " changed_by = EXCLUDED.changed_by, changed_at = EXCLUDED.changed_at,"
                " chosen_by = EXCLUDED.chosen_by",
                (
                    kind,
                    was.channel,
                    list(was.email_to),
                    person.user_id,
                    uow.now,
                    [] if row is None else row["chosen_by"],
                ),
            )
            await _history.record_systems_change(
                uow,
                person.user_id,
                systems_line(LineKind.FLOW_DISCONNECTED, who=person.display, posts=LABELS[kind]),
                changed_by_real=real_of(person),
            )
        return Disconnected()


def _history_lines(
    kind: PostsKind,
    who: str,
    was: Posting,
    flow: FlowMark,
    channel: str | None,
    email_to: tuple[str, ...],
    renewed: bool,
    paused: int,
    waiting: int,
) -> list[SystemsLine]:
    """The settings history's lines for a save, with who, and never an address (section 8)."""
    said = {"who": who, "posts": LABELS[kind]}
    lines: list[SystemsLine] = []
    same = isinstance(was, Connected) and was.flow == flow
    end = str(flow.end)
    if isinstance(was, Connected) and not same:
        effect = ""
        if kind == "tell":
            effect = f" {_paused_words(paused)}"
        elif kind == "approvals" and waiting:
            effect = f" {_were_waiting(waiting)}"
        before = _flow_words(was.flow)
        lines.append(
            systems_line(LineKind.FLOW_CHANGED, **said, was=before, end=end, effect=effect)
        )
    elif not same:
        where = f", in {channel}" if channel else ""
        lines.append(systems_line(LineKind.FLOW_CONNECTED, **said, end=end, where=where))
    elif renewed:
        lines.append(systems_line(LineKind.FLOW_RENEWED, who=who, end=end))
    if isinstance(was, Connected) and channel and channel != was.channel:
        lines.append(systems_line(LineKind.CHANNEL_RENAMED, **said, channel=channel))
    if kind == "tell":
        added = [e for e in email_to if e not in was.email_to]
        removed = [e for e in was.email_to if e not in email_to]
        if added or removed:
            parts = [
                f"Added: {', '.join(added)}." if added else "",
                f"Removed: {', '.join(removed)}." if removed else "",
            ]
            emails = " ".join(p for p in parts if p)
            lines.append(systems_line(LineKind.EMAILS_CHANGED, who=who, emails=emails))
    return lines
