"""Jira, as the platform sees it (ADR 0035): one port, and the write connector built on it.

The write gateway's connector, the watchlist's Done check and the agents' reads all go through the
JiraPort. One adapter, JiraRestAdapter, speaks Jira's REST API to a real Jira or to the practice
Jira. Nothing here decides whether a write may happen: only an AuthorizedWrite reaches the
gateway, and the gateway alone calls the connector.
"""

import asyncio
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol
from urllib.parse import urlsplit

from platform_api.db import Database
from platform_api.orchestration.dispatch import PRACTICE, identity_of
from platform_api.orchestration.write_actions import (
    CONNECTOR_TIMEOUT,
    Site,
    WriteAction,
    WriteKey,
    WriteRefused,
    WriteUnconfirmed,
)
from platform_api.shared import TicketStatus

type JiraFlavor = Literal["datacenter", "cloud"]

JIRA_FLAVORS: tuple[JiraFlavor, ...] = ("datacenter", "cloud")
SEARCH_LIMIT = 50


@dataclass(frozen=True)
class JiraIssue:
    key: str
    project: str
    title: str
    body: str
    status: TicketStatus
    created_at: datetime
    done_at: datetime | None
    updated_at: datetime
    labels: tuple[str, ...] = ()
    creator: str | None = None
    """The account that made the ticket: Cloud's accountId, or Data Center's user name."""
    issue_type: str = ""
    assignee: str | None = None
    """The assignee's display name, or None when nobody owns the ticket."""


@dataclass(frozen=True)
class NewIssue:
    project: str
    title: str
    body: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class JiraProject:
    """A project the key can see, by its key and the name people know it by."""

    key: str
    name: str


@dataclass(frozen=True)
class IssueSearch:
    """Tickets in these projects that match any of the words, newest first."""

    projects: tuple[str, ...]
    words: tuple[str, ...] = ()
    status: TicketStatus | None = None
    done_since: datetime | None = None
    created_since: datetime | None = None
    updated_before: datetime | None = None
    """Tickets last updated before this moment."""
    issue_types: tuple[str, ...] = ()
    limit: int = SEARCH_LIMIT


@dataclass(frozen=True)
class SearchResult:
    issues: list[JiraIssue]
    cut_off: bool = False
    """True when Jira had more matching tickets than the limit, so older ones are missing. When
    the Jira account has no time zone, the search asks Jira for a day more on each date, so this
    can be true even when every ticket that matches was returned."""


@dataclass(frozen=True)
class MetaIssueType:
    """An issue type the account may create in a project, as Jira's create metadata lists it."""

    id: str
    name: str


@dataclass(frozen=True)
class MetaField:
    """A field on a project's create screen for one issue type (ADR 0067)."""

    field_id: str
    name: str
    required: bool
    has_default: bool
    """Jira fills the field when a create leaves it out."""
    operations: tuple[str, ...] = ()
    schema_type: str | None = None
    system: str | None = None
    """A system field's own name, such as reporter. None for a custom field."""
    custom: str | None = None
    """A custom field's type, such as com.pyxis.greenhopper.jira:gh-sprint."""


@dataclass(frozen=True)
class CreateMeta:
    """What Jira's create metadata says about new tickets of one issue type in one project.
    `issue_type` is None when the project's list has no issue type by that name or id, and
    `fields` is then empty. An account that may not create there may see an empty list."""

    issue_types: tuple[MetaIssueType, ...]
    issue_type: MetaIssueType | None
    fields: tuple[MetaField, ...]


@dataclass(frozen=True)
class MetaRefused:
    """Jira refused the key (401)."""


@dataclass(frozen=True)
class MetaAddressRefused:
    """The platform sends no key to Jira's address now, so Jira was never asked."""


@dataclass(frozen=True)
class MetaForbidden:
    """Jira answered 403: the account may not ask, or may not create tickets there."""


@dataclass(frozen=True)
class MetaGone:
    """Jira can't find the project or the issue type for this account (400, 404 or 410)."""

    status: int


type MetaNoAnswerWhy = Literal["timeout", "unreachable", "busy", "down", "unreadable"]


@dataclass(frozen=True)
class MetaNoAnswer:
    """No answer that can be read in time: a timeout, no connection, a 429 (busy), a 5xx (down),
    or an answer that isn't create metadata."""

    why: MetaNoAnswerWhy
    status: int | None = None


@dataclass(frozen=True)
class MetaNotOffered:
    """A Jira Data Center older than 8.4, which has no create metadata call for one issue type,
    so the check can't be made (ADR 0067, section 2)."""

    version: str


type CreateMetaResult = (
    CreateMeta
    | MetaRefused
    | MetaAddressRefused
    | MetaForbidden
    | MetaGone
    | MetaNoAnswer
    | MetaNotOffered
)


PRACTICE_SITE = Site(PRACTICE, "the practice Jira")


def jira_site(base_url: str | None) -> Site:
    """The Jira site tickets go to (ADR 0041). No address is the practice Jira. Otherwise it is a
    fingerprint of the address, with the scheme and the host in lower case, the port kept, and
    the path kept with no trailing slash. The token, the email and the flavor are left out,
    because a new token moves no ticket."""
    if base_url is None:
        return PRACTICE_SITE
    parts = urlsplit(base_url)
    address = f"{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path.rstrip('/')}"
    return Site(identity_of("jira", address), parts.hostname or parts.netloc)


class JiraError(Exception):
    """Jira did not do what was asked. The message is plain words, safe to show a person."""

    retryable: bool = True

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class JiraRefused(JiraError):
    """Jira said the request itself is wrong (400, 403, 404). Trying again changes nothing."""

    retryable = False


class JiraUnavailable(JiraError):
    """Jira was busy, down, unreachable, or refused the token. A later try may work."""

    retryable = True


class JiraUnconfirmed(JiraUnavailable, WriteUnconfirmed):
    """The issue may exist. Only a verified lookup may complete this write."""


class JiraUnreached(JiraUnavailable):
    """No answer came from Jira at all."""


class JiraNotSent(JiraUnreached):
    """The request stopped before it could reach Jira."""


class JiraPort(Protocol):
    async def create_issue(self, issue: NewIssue) -> str: ...

    async def get_issue(self, key: str) -> JiraIssue | None: ...

    async def search(self, query: IssueSearch) -> SearchResult: ...

    async def find_by_label(self, project: str, label: str) -> JiraIssue | None: ...

    async def whoami(self) -> str: ...

    async def done_tickets(self, keys: Collection[str]) -> Mapping[str, datetime]: ...

    async def move_to_done(self, key: str) -> None: ...

    def browse_url(self, key: str) -> str: ...


SUMMARY_LIMIT = 255


def jira_summary(title: str) -> str:
    """A title as Jira's summary: one line of at most 255 characters."""
    return " ".join(title.split())[:SUMMARY_LIMIT]


_WRITE_LABEL = re.compile(
    r"^wab-(?:run_[A-Za-z0-9]+-prp_[A-Za-z0-9]+-[0-9]+|subject-[0-9a-f]{40})$"
)


def write_label(key: WriteKey) -> str:
    """Our write key as a Jira label. It is only a hint for finding a ticket after a crash: anyone
    who can edit tickets in the project can add it, so it never proves a ticket is ours."""
    return "wab-" + key.text.replace("/", "-")


RECOVERY_SKEW = timedelta(minutes=2)
"""How far Jira's clock may run behind ours when a ticket found after a crash is checked."""
CONNECTOR_DEADLINE = timedelta(seconds=20)
"""The longest one connector call may take, recovery and create together, whatever Jira does.
Without it, one search could take 3 tries of 10 seconds and 2 waits of 5, which is 40 seconds."""
CLAIM_LEASE = timedelta(seconds=25)
"""How long a try's claim on a write key holds. It outlives the try's deadline, and ends before
the gateway's in-flight timeout, so a second try starts only after the first has stopped."""
assert CONNECTOR_DEADLINE < CLAIM_LEASE < CONNECTOR_TIMEOUT


@dataclass(frozen=True)
class JiraWrite:
    started_at: datetime
    ticket_key: str | None
    claimed_at: datetime | None = None


@dataclass(frozen=True)
class Claim:
    started_at: datetime
    fresh: bool
    """True when no earlier try of this key began, so there is nothing in Jira to look for."""


@dataclass
class _Creating:
    unanswered: bool = False
    """This try asked Jira to create the ticket and got no answer that says whether it did: a
    5xx, no answer, or the try's deadline while it waited."""


class JiraWriteRecords:
    """The connector's own record of each write key, in our database (ADR 0035)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def get(self, key: str) -> JiraWrite | None:
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT started_at, ticket_key, claimed_at FROM orchestration.jira_writes "
                    "WHERE idempotency_key = %s",
                    (key,),
                )
            ).fetchone()
        if row is None:
            return None
        return JiraWrite(row["started_at"], row["ticket_key"], row["claimed_at"])

    async def claim(self, key: str) -> Claim | None:
        """Claims the key for this try, in one statement. None when another try holds a live
        claim, or the ticket is already noted. An earlier try's start is kept, so a ticket it
        made still counts as made after the write began."""
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "INSERT INTO orchestration.jira_writes "
                    "(idempotency_key, started_at, claimed_at) VALUES (%s, %s, %s) "
                    "ON CONFLICT (idempotency_key) DO UPDATE SET claimed_at = EXCLUDED.claimed_at "
                    "WHERE orchestration.jira_writes.ticket_key IS NULL "
                    "AND (orchestration.jira_writes.claimed_at IS NULL "
                    "OR orchestration.jira_writes.claimed_at <= %s) "
                    "RETURNING started_at, (xmax = 0) AS fresh",
                    (key, uow.now, uow.now, uow.now - CLAIM_LEASE),
                )
            ).fetchone()
        return None if row is None else Claim(row["started_at"], bool(row["fresh"]))

    async def hold(self, key: str) -> None:
        """Starts the claim again from now, for a try whose create got no answer: Jira may have
        made the ticket, and Jira Cloud's search can lag behind a create. So the next try looks
        for the label only once a whole claim has passed since the answer was lost (ADR 0035)."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.jira_writes SET claimed_at = %s "
                "WHERE idempotency_key = %s AND ticket_key IS NULL",
                (uow.now, key),
            )

    async def release(self, key: str) -> None:
        """Ends this try's claim. A noted ticket or a dropped row is left as it is."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.jira_writes SET claimed_at = NULL "
                "WHERE idempotency_key = %s AND ticket_key IS NULL",
                (key,),
            )

    async def recorded_for(self, ticket: str) -> str | None:
        """The write key our record gives this ticket, if any."""
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT idempotency_key FROM orchestration.jira_writes WHERE ticket_key = %s "
                    "LIMIT 1",
                    (ticket,),
                )
            ).fetchone()
        return None if row is None else str(row["idempotency_key"])

    async def made(self, key: str, ticket: str) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.jira_writes SET ticket_key = %s, claimed_at = NULL "
                "WHERE idempotency_key = %s",
                (ticket, key),
            )

    async def forget(self, key: str) -> None:
        """Jira answered that it made nothing, so the next try starts fresh."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "DELETE FROM orchestration.jira_writes "
                "WHERE idempotency_key = %s AND ticket_key IS NULL",
                (key,),
            )


class JiraWriteConnector:
    """Creates a ticket for an approved write, at most once for each write key.

    Our own record decides. A retry after a made ticket answers that ticket and asks Jira nothing.
    Only when our record shows a try began and has no key, as after a crash between Jira's 201
    and our note, does the connector look for the write's label. It accepts a ticket it finds only
    when the platform's own Jira account made it after the write began. Any other ticket with that
    label needs a person, and the write is refused for good. A missing label never authorizes
    a second create. An unresolved write keeps its record across retries and restarts."""

    name = "jira"
    operations = frozenset({"create_ticket"})

    def __init__(
        self, jira: JiraPort, db: Database, site: Site, deadline: timedelta = CONNECTOR_DEADLINE
    ) -> None:
        self._jira = jira
        self._deadline = deadline
        self.site = site
        """The site the JiraPort writes to. Wiring builds both from one Jira address."""
        self.records = JiraWriteRecords(db)

    def link(self, reference: str) -> str:
        return self._jira.browse_url(reference)

    async def execute(self, action: WriteAction, key: WriteKey) -> str:
        try:
            return await self._execute(action, key)
        except JiraRefused as refused:
            raise WriteRefused(str(refused)) from refused

    async def _execute(self, action: WriteAction, key: WriteKey) -> str:
        record = await self.records.get(key.text)
        if record is not None and record.ticket_key is not None:
            return record.ticket_key
        claim = await self.records.claim(key.text)
        if claim is None:
            again = await self.records.get(key.text)
            if again is not None and again.ticket_key is not None:
                return again.ticket_key
            raise JiraUnconfirmed(
                f"Another try of this write is in progress. Jira label: {write_label(key)}."
            )
        creating = _Creating()
        try:
            async with asyncio.timeout(self._deadline.total_seconds()):
                return await self._write(action, key, claim, creating)
        except TimeoutError as late:
            seconds = round(self._deadline.total_seconds())
            raise JiraUnconfirmed(
                f"Jira did not finish within {seconds} seconds. Check label {write_label(key)}."
            ) from late
        finally:
            if creating.unanswered:
                await self.records.hold(key.text)
            else:
                await self.records.release(key.text)

    async def check_existing(self, action: WriteAction, key: WriteKey) -> str | None:
        """A status check never claims the write, updates its record or resumes the batch."""
        record = await self.records.get(key.text)
        if record is None:
            return None
        if record.ticket_key is not None:
            return record.ticket_key
        try:
            async with asyncio.timeout(self._deadline.total_seconds()):
                return await self._lookup(action, key, record.started_at)
        except (TimeoutError, JiraError) as error:
            raise JiraUnconfirmed("Jira could not confirm the ticket.") from error

    async def _lookup(self, action: WriteAction, key: WriteKey, started_at: datetime) -> str | None:
        project = str(action.target.get("project", ""))
        label = write_label(key)
        found = await self._jira.find_by_label(project, label)
        if found is None:
            return None
        if found.project != project or label not in found.labels:
            raise WriteRefused("Jira returned a different project or label. Check the ticket.")
        await self._accept(found, key, label, str(action.fields.get("title", "")), started_at)
        return found.key

    async def _write(
        self, action: WriteAction, key: WriteKey, claim: Claim, creating: _Creating
    ) -> str:
        project = str(action.target.get("project", ""))
        label = write_label(key)
        title = str(action.fields.get("title", ""))
        if not claim.fresh:
            # An empty index is not proof the POST failed. Retry only the read, within
            # the connector deadline. Keep the original record even on a search error.
            try:
                found = await self._lookup(action, key, claim.started_at)
                if found is None:
                    await asyncio.sleep(0.5)
                    found = await self._lookup(action, key, claim.started_at)
            except JiraError as error:
                raise JiraUnconfirmed(
                    f"Could not verify the ticket in {project} with label {label}. {error}"
                ) from error
            if found is None:
                raise JiraUnconfirmed(f"No ticket is visible yet in {project} with label {label}.")
            await self.records.made(key.text, found)
            return found
        creating.unanswered = True
        try:
            ticket = await self._jira.create_issue(
                NewIssue(project, title, str(action.fields.get("body", "")), (label,))
            )
        except JiraError as error:
            # Only a definite rejection permits a fresh attempt. A timeout, including an
            # HTTP 408, can come from a proxy after Jira has already created the ticket.
            if isinstance(error, JiraNotSent) or error.status in {
                400,
                401,
                403,
                404,
                405,
                409,
                410,
                422,
                429,
            }:
                creating.unanswered = False
                await self.records.forget(key.text)
                raise
            raise JiraUnconfirmed(
                f"Jira may have created the ticket in {project}. Check label {label}."
            ) from error
        creating.unanswered = False
        await self.records.made(key.text, ticket)
        return ticket

    async def _accept(
        self, found: JiraIssue, key: WriteKey, label: str, title: str, started_at: datetime
    ) -> None:
        """Refuses, for a person to check, a ticket found by this run's label that the
        platform can't prove it made for this write: made by another account, or by no
        account; made before the write began; already recorded for another write; carrying
        another write's label; or with another title."""

        def refuse(why: str) -> WriteRefused:
            return WriteRefused(
                f"Jira already has {found.key} with this run’s label, but {why}. A person "
                "needs to check that ticket."
            )

        if found.creator is None or found.creator != await self._jira.whoami():
            raise refuse("the platform did not make it")
        if found.created_at < started_at - RECOVERY_SKEW:
            raise refuse("it was made before this write began")
        recorded = await self.records.recorded_for(found.key)
        if recorded is not None and recorded != key.text:
            raise refuse("the platform made it for another write")
        if any(_WRITE_LABEL.match(other) and other != label for other in found.labels):
            raise refuse("it also carries another write’s label")
        if found.title != jira_summary(title):
            raise refuse("its title is not this write’s title")
