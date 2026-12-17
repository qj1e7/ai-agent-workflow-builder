"""The practice Jira's tickets, in orchestration.mock_jira_tickets (ADR 0035)."""

import hashlib
import hmac
import re
from collections import Counter, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from platform_api.db import Connection, Database
from platform_api.practice_jira.createmeta import Flavor, items, sample
from platform_api.shared import TicketStatus

PRACTICE_EMAIL = "practice@platform.invalid"
"""The account the adapter names when the practice Jira speaks Cloud's API."""
PRACTICE_ZONE = "Asia/Singapore"
"""The practice account's time zone. Jira reads JQL dates in the account's zone, so the practice
Jira does too, and a date sent in the wrong zone shows in the contract suite."""
PRACTICE_ACCOUNT = "wab-platform"
"""The platform's account in the practice Jira: what /myself answers, and who made its tickets."""

_COLUMNS = (
    "key, number, project, title, body, created_at, run_id, proposal_id, status, done_at, "
    "labels, issue_type, creator, updated_at, assignee"
)
_OUR_LABEL = re.compile(r"^wab-(run_[A-Za-z0-9]+)-(prp_[A-Za-z0-9]+)-([0-9]+)$")
_SUBJECT_LABEL = re.compile(r"^wab-subject-([0-9a-f]{40})$")


def _to_ms(at: datetime) -> datetime:
    """Jira keeps times to the millisecond, so the practice Jira does too."""
    return at.replace(microsecond=at.microsecond // 1000 * 1000)


def practice_token(signing_key: str) -> str:
    """The practice Jira's token, made from the callback signing key so it needs no new secret."""
    return hmac.new(signing_key.encode(), b"practice-jira", hashlib.sha256).hexdigest()


def practice_reader_token(signing_key: str) -> str:
    """The token of the practice Jira's second account, which may only browse: the key the
    platform makes in n8n for n8n's own Jira block (ADR 0045, ENGINE-PLAN E16)."""
    return hmac.new(signing_key.encode(), b"practice-jira-reader", hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class PracticeTicket:
    key: str
    number: int
    project: str
    title: str
    body: str
    created_at: datetime
    run_id: str | None
    proposal_id: str | None
    status: TicketStatus
    done_at: datetime | None
    labels: tuple[str, ...]
    issue_type: str
    updated_at: datetime
    creator: str | None = None
    assignee: str | None = None


@dataclass(frozen=True)
class Failure:
    status: int
    retry_after: int | None


def _ticket(row: Mapping[str, Any]) -> PracticeTicket:
    return PracticeTicket(
        key=row["key"],
        number=int(row["number"]),
        project=row["project"],
        title=row["title"],
        body=row["body"],
        created_at=row["created_at"],
        run_id=row["run_id"] or None,
        proposal_id=row["proposal_id"] or None,
        status="Done" if row["status"] == "Done" else "To Do",
        done_at=row["done_at"],
        labels=tuple(row["labels"] or ()),
        issue_type=row["issue_type"],
        updated_at=row["updated_at"],
        creator=row["creator"],
        assignee=row["assignee"],
    )


class PracticeJira:
    """The practice Jira's state: its tickets, its token, and the failures a test asked for."""

    def __init__(
        self,
        db: Database,
        token: str,
        portal_url: str,
        reader_token: str | None = None,
        projects: Sequence[str] = (),
    ) -> None:
        self._db = db
        self._projects = tuple(projects)
        """The projects it lists before any ticket is made in one: the team's."""
        self.token = token
        self.reader_token = reader_token
        """The account that may only browse. Every other call it makes is refused."""
        self.portal_url = portal_url.rstrip("/")
        self._failures: list[Failure] = []
        self.time_zone = PRACTICE_ZONE
        self.answering = True
        """False while the dev toggle has the practice Jira refuse every REST call with a 503,
        as a Jira that is down would."""
        self.calls: deque[str] = deque(maxlen=200)
        """The latest signed-in REST calls, as "GET /rest/api/2/search", so a test can see what
        was asked. Bounded, because the practice Jira may be reached from outside."""
        self.server_version: str | None = None
        """For tests: the Data Center version /serverInfo answers instead of the sample's. Below
        8.4 the create metadata calls are missing, as on an older Jira (ADR 0067)."""
        self.createmeta_page_limit: int | None = None
        """For tests: the most items a create metadata page holds, whatever was asked, as a real
        Jira may send fewer than asked."""
        self.index_lag = 0
        """For tests: how many of Cloud's word searches miss a new ticket before one finds it.
        Cloud's search trails a write by seconds (issue #341)."""
        self._word_searches: Counter[str] = Counter()
        self._screens: dict[tuple[str, str], dict[str, dict[str, bool] | None]] = {}
        """Changes to the samples' create screens, by project and issue type name: a field made
        required, or None for a field taken off the screen. In memory, like fail_next."""
        self._dropped: dict[str, set[str]] = {}
        self.dropped_projects: set[str] = set()
        """Projects a test took away. Every other project whose key Jira would allow exists."""

    def fail_next(self, status: int, times: int = 1, retry_after: int | None = None) -> None:
        """Answers the next calls with this status, as a busy or broken Jira would. For tests."""
        self._failures.extend(Failure(status, retry_after) for _ in range(times))

    def take_failure(self) -> Failure | None:
        return self._failures.pop(0) if self._failures else None

    def require_field(
        self, project: str, issue_type: str, field: str, default: bool = False
    ) -> None:
        """Puts a field on the project's create screen for the issue type and makes it required,
        as a Jira admin may. With a default, Jira fills it when a create leaves it out. For tests
        and the dev route (ADR 0067)."""
        changes = self._screens.setdefault((project, issue_type), {})
        changes[field] = {"required": True, "hasDefaultValue": default}

    def off_screen(self, project: str, issue_type: str, field: str) -> None:
        """Takes a field off the project's create screen for the issue type."""
        self._screens.setdefault((project, issue_type), {})[field] = None

    def drop_issue_type(self, project: str, name: str) -> None:
        """Takes an issue type out of the project's list, as a changed issue type scheme does."""
        self._dropped.setdefault(project, set()).add(name)

    def drop_project(self, project: str) -> None:
        """Takes a project away, as an admin who deletes or archives it does."""
        self.dropped_projects.add(project)

    def reset_fields(self) -> None:
        """Every project, its issue types and its create screens as the samples have them."""
        self._screens.clear()
        self._dropped.clear()
        self.dropped_projects.clear()

    def issue_types(self, flavor: Flavor, project: str) -> list[dict[str, Any]]:
        """The issue types the platform's account may create in the project."""
        dropped = self._dropped.get(project, set())
        listed = items(sample(flavor).issue_types.body)
        return [t for t in listed if t.get("name") not in dropped]

    def fields(
        self, flavor: Flavor, project: str, issue_type: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        """The project's create screen for the issue type, with the changes a test made."""
        listed = items(sample(flavor).fields_of(issue_type).body)
        changes = self._screens.get((project, str(issue_type.get("name"))), {})
        screen: list[dict[str, Any]] = []
        for field in listed:
            change = changes.get(field.get("fieldId", ""), {})
            if change is not None:
                screen.append({**field, **change})
        known = {field.get("fieldId") for field in listed}
        keyed = any("key" in field for field in listed)
        for field_id, change in changes.items():
            if field_id not in known and change is not None:
                added: dict[str, Any] = {"fieldId": field_id, "name": field_id, **change}
                screen.append(
                    added
                    | ({"key": field_id} if keyed else {})
                    | {"operations": ["set"], "schema": {"type": "any"}}
                )
        return screen

    def now(self) -> datetime:
        return self._db.clock()

    async def create(
        self,
        project: str,
        title: str,
        body: str,
        labels: Sequence[str],
        issue_type: str,
        creator: str | None = PRACTICE_ACCOUNT,
        created_at: datetime | None = None,
        assignee: str | None = None,
    ) -> PracticeTicket:
        """A new ticket, numbered after every other. A label in our write-key shape also fills
        the run columns, so the practice Jira's page can link to the run. A write made under its
        subject's key is labelled with the subject, so its run comes from our record of the
        write, made before the ticket."""
        ours = next((m for label in labels if (m := _OUR_LABEL.match(label))), None)
        async with self._db.transaction("orchestration") as uow:
            run = None if ours is None else (ours.group(1), ours.group(2))
            if run is None:
                run = await _made_under_subject(uow.conn, labels)
            await uow.conn.execute("LOCK TABLE orchestration.mock_jira_tickets IN EXCLUSIVE MODE")
            row = await (
                await uow.conn.execute(
                    "SELECT coalesce(max(number), 0) + 1 AS number "
                    "FROM orchestration.mock_jira_tickets"
                )
            ).fetchone()
            assert row is not None
            number = int(row["number"])
            stamp = _to_ms(created_at or uow.now)
            created = await (
                await uow.conn.execute(
                    "INSERT INTO orchestration.mock_jira_tickets "
                    "(key, number, project, title, body, created_at, run_id, proposal_id, "
                    "labels, issue_type, creator, updated_at, assignee) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    f"RETURNING {_COLUMNS}",
                    (
                        f"{project}-{number}",
                        number,
                        project,
                        title,
                        body,
                        stamp,
                        None if run is None else run[0],
                        None if run is None else run[1],
                        list(dict.fromkeys(labels)),
                        issue_type,
                        creator,
                        stamp,
                        assignee,
                    ),
                )
            ).fetchone()
        assert created is not None
        return _ticket(created)

    async def get(self, key: str) -> PracticeTicket | None:
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    f"SELECT {_COLUMNS} FROM orchestration.mock_jira_tickets WHERE key = %s",
                    (key,),
                )
            ).fetchone()
        return None if row is None else _ticket(row)

    async def newest_first(self) -> list[PracticeTicket]:
        """Every ticket, newest first, for a search to filter."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    f"SELECT {_COLUMNS} FROM orchestration.mock_jira_tickets "
                    "ORDER BY created_at DESC, number DESC"
                )
            ).fetchall()
        return [_ticket(row) for row in rows]

    def indexed(self, tickets: Sequence[PracticeTicket]) -> list[PracticeTicket]:
        """The tickets Cloud's word search has caught up with, counting this search."""
        found = [t for t in tickets if self._word_searches[t.key] >= self.index_lag]
        self._word_searches.update(t.key for t in tickets)
        return found

    async def projects(self) -> list[str]:
        """The projects anybody can see here, though it has every project Jira would allow: the
        team's, and each one a ticket was made in."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT DISTINCT project FROM orchestration.mock_jira_tickets"
                )
            ).fetchall()
        return sorted({*self._projects, *(str(row["project"]) for row in rows)})

    async def tickets(self) -> list[PracticeTicket]:
        """Every ticket in the order it was made, for the practice Jira's page."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    f"SELECT {_COLUMNS} FROM orchestration.mock_jira_tickets ORDER BY number"
                )
            ).fetchall()
        return [_ticket(row) for row in rows]

    async def set_labels(self, key: str, labels: Sequence[str]) -> None:
        """Changes a ticket's labels, as a person may in Jira's own screens. For tests."""
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "UPDATE orchestration.mock_jira_tickets SET labels = %s, updated_at = %s "
                "WHERE key = %s",
                (list(labels), _to_ms(uow.now), key),
            )

    async def mark_done(self, key: str) -> PracticeTicket | None:
        """Moves a ticket to Done. A ticket already Done keeps its first done time."""
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "UPDATE orchestration.mock_jira_tickets SET status = 'Done', "
                    "done_at = coalesce(done_at, %s), "
                    "updated_at = CASE WHEN status = 'Done' THEN updated_at ELSE %s END "
                    f"WHERE key = %s RETURNING {_COLUMNS}",
                    (_to_ms(uow.now), _to_ms(uow.now), key),
                )
            ).fetchone()
        return None if row is None else _ticket(row)


async def _made_under_subject(conn: Connection, labels: Sequence[str]) -> tuple[str, str] | None:
    """The run and proposal of the write a subject label names, from our record of the write."""
    subject = next((m for label in labels if (m := _SUBJECT_LABEL.match(label))), None)
    if subject is None:
        return None
    row = await (
        await conn.execute(
            "SELECT run_id, proposal_id FROM orchestration.write_executions"
            " WHERE idempotency_key = %s",
            (f"subject/{subject.group(1)}",),
        )
    ).fetchone()
    return None if row is None else (str(row["run_id"]), str(row["proposal_id"]))
