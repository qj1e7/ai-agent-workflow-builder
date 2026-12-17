"""Who approved what, as one list an Admin downloads for an auditor (ADR 0070, building order 5).

One record for each answer, one for each request or second step still open when it ended, and one
for each deploy and step that asked nobody. Nothing here is a second log: every record is read
from the store that already keeps it. The builder's part comes through the DeployRecords port,
which wiring hands in, since orchestration may not import the builder."""

import asyncio
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum
from typing import Any, Final, LiteralString, Protocol
from zoneinfo import ZoneInfo

from psycopg.rows import DictRow

from platform_api.db import Database, UnitOfWork
from platform_api.monitoring import ActivityLog
from platform_api.orchestration.approvals import AnsweredIn
from platform_api.orchestration.confirmations import (
    APPROVAL_LASTS,
    ConfirmationKind,
    ConfirmationStore,
    confirmation_of,
    confirmation_summary,
)
from platform_api.orchestration.deploy_approvals import REASONS_NOW
from platform_api.orchestration.people import Person
from platform_api.orchestration.people_store import PeopleStore
from platform_api.orchestration.risk_level import RiskLevel
from platform_api.orchestration.runs import records_words
from platform_api.shared import ApprovalId, Principal, RunId, UserId, acting_name, real_of

log = logging.getLogger(__name__)

MOST_ROWS: Final = 50_000
"""The most rows one file holds. A file that reaches it says so, and where to go on."""


class NotRecorded(Enum):
    NOT_RECORDED = "not recorded"


NOT_RECORDED: Final = NotRecorded.NOT_RECORDED
"""The platform didn't keep it. None, where a field allows it, means it doesn't apply."""
type Kept[T] = T | NotRecorded


class DecisionKind(Enum):
    DEPLOY = "Deploy to live"
    DEPLOY_AGAIN = "Deploy to live again"
    GO_BACK = "Go back to an older version"
    NEW_SCHEDULE = "New schedule"
    OWN_WORKFLOW = "Move to its own n8n workflow"
    STEP_PUT_BACK = "Approval step put back"
    STEP_IN_RUN = "Approval step in a run"
    SETTING = "Settings change"


class Answer(Enum):
    APPROVED = "Approved"
    DECLINED = "Declined"
    CONFIRMED = "Confirmed"
    NOT_NOW = "Not now"


class NoAnswer(Enum):
    NOT_NEEDED = "Nobody had to approve"
    WAITING = "Waiting"
    EXPIRED = "Expired"
    WITHDRAWN = "Withdrawn"
    REPLACED = "Replaced"
    CLOSED = "Closed"
    ENDED = "Ended"


@dataclass(frozen=True)
class Answered:
    answer: Answer
    by: UserId
    real: Kept[UserId]
    """The person really signed in: `by` themselves, unless someone acted as them (ADR 0069)."""
    answered_in: AnsweredIn = "app"


@dataclass(frozen=True)
class ApprovalWasOff:
    by: UserId
    at: datetime
    then: str | None
    """Why the deploy never went live, when it didn't."""


@dataclass(frozen=True)
class DecisionRecord:
    at: datetime
    """When it was decided, or ended, or was asked for while nobody has decided it."""
    kind: DecisionKind
    about: Kept[str]
    """The workflow, or the setting."""
    asked_by: UserId
    asked_at: datetime
    outcome: Kept[Answered | NoAnswer]
    request_id: str | None
    asked_by_real: Kept[UserId] = NOT_RECORDED
    by_schedule: bool = False
    version: Kept[int] | None = None
    level: Kept[RiskLevel] | None = None
    approver: tuple[int, int] | None = None
    """Which of its Approvers, of how many."""
    reason: str | ApprovalWasOff | None = None
    records: Kept[int] | None = None


@dataclass(frozen=True)
class Span:
    """Half open, so two spans side by side miss no record and share none."""

    start: datetime
    end: datetime

    @classmethod
    def of_days(cls, first: date, last: date, zone: ZoneInfo) -> Span:
        after = last + timedelta(days=1)
        return cls(
            datetime.combine(first, time(), zone).astimezone(UTC),
            datetime.combine(after, time(), zone).astimezone(UTC),
        )


@dataclass(frozen=True)
class DeployFacts:
    """What the deploy record adds to the request it sent."""

    kind: DecisionKind
    name: str | None
    """The workflow's own name. A request for a change calls it "a change to" that name."""
    version: int | None
    level: Kept[RiskLevel]
    ended: str | None
    """Why it never went live, when its record says why."""


class DeployRecords(Protocol):
    """The builder's deploy records. `asked_nobody` gives the deploys that sent no request, oldest
    first, at most `most`."""

    async def asked_nobody(self, span: Span, most: int) -> list[DecisionRecord]: ...

    async def of_requests(
        self, requests: Collection[ApprovalId]
    ) -> Mapping[ApprovalId, DeployFacts]: ...

    async def levels(self, deploys: Collection[str]) -> Mapping[str, RiskLevel]: ...


@dataclass(frozen=True)
class DecisionList:
    """One download: what it holds, for which days, for whom, and where it had to stop."""

    records: tuple[DecisionRecord, ...]
    first: date
    last: date
    zone: ZoneInfo
    stopped_at: datetime | None
    """The first record left out, when there were more than the limit."""
    by: Principal
    at: datetime
    people: Mapping[UserId, Person]


class DecisionRecords:
    def __init__(
        self,
        db: Database,
        activity: ActivityLog,
        deploys: DeployRecords,
        zone: ZoneInfo,
        most: int = MOST_ROWS,
    ) -> None:
        self._db = db
        self._activity = activity
        self._deploys = deploys
        self._zone = zone
        self._most = most

    async def download(self, person: Principal, first: date, last: date) -> DecisionList:
        """The records of these days, whole days in the team's time zone. The settings history
        names who took them before they leave here."""
        span = Span.of_days(first, last, self._zone)
        wanted = self._most + 1
        async with self._db.transaction("orchestration") as uow:
            people = {p.id: p for p in await PeopleStore().all(uow)}
            requests = await _deploy_requests(uow, span, wanted)
            steps = await _run_steps(uow, span, wanted)
            settings = await _settings(uow, span, wanted, people)
        found = [
            *settings,
            *await self._with_deploys(requests),
            *await self._with_runs(steps),
            *await self._deploys.asked_nobody(span, wanted),
        ]
        found.sort(key=lambda r: (r.at, r.request_id or "", r.approver or (0, 0)))
        records, more = found[: self._most], found[self._most :]
        async with self._db.transaction("orchestration") as uow:
            real = None if person.real is None else person.real.display
            await ConfirmationStore().record_change(
                uow,
                "downloads",
                person.user_id,
                f"{acting_name(person.display, real)}{',' if real else ''} downloaded who "
                f"approved what, {day_words(first)} to {day_words(last)}.",
                changed_by_real=real_of(person),
            )
            at = uow.now
        log.info(
            "%s downloaded who approved what, %s to %s: %d rows",
            real_of(person) or person.user_id,
            first,
            last,
            len(records),
        )
        stopped_at = more[0].at if more else None
        return DecisionList(tuple(records), first, last, self._zone, stopped_at, person, at, people)

    async def _with_deploys(self, requests: Sequence[DecisionRecord]) -> list[DecisionRecord]:
        asked = [ApprovalId(r.request_id or "") for r in requests]
        facts = await self._deploys.of_requests(set(asked))
        return [
            _as_deployed(record, facts[request]) if request in facts else record
            for record, request in zip(requests, asked, strict=True)
        ]

    async def _with_runs(self, steps: Sequence[_RunStep]) -> list[DecisionRecord]:
        levels, acted = await asyncio.gather(
            self._deploys.levels({s.deploy for s in steps if s.deploy is not None}),
            self._activity.who_acted({s.run_id for s in steps}),
        )

        def really[K](who: UserId, event: K, kept: Mapping[K, UserId | None]) -> Kept[UserId]:
            return (kept[event] or who) if event in kept else NOT_RECORDED

        records: list[DecisionRecord] = []
        for step in steps:
            record, outcome = step.record, step.record.outcome
            if isinstance(outcome, Answered):
                real = really(outcome.by, (step.request, step.place), acted.decided)
                outcome = replace(outcome, real=real)
            level = None if step.deploy is None else levels.get(step.deploy)
            records.append(
                replace(
                    record,
                    outcome=outcome,
                    level=level or NOT_RECORDED,
                    asked_by_real=really(record.asked_by, step.run_id, acted.started),
                )
            )
        return records


def day_words(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def _as_deployed(record: DecisionRecord, fact: DeployFacts) -> DecisionRecord:
    reason = record.reason
    if isinstance(record.outcome, NoAnswer) and fact.ended is not None:
        reason = f"{reason} {fact.ended}"
    return replace(
        record,
        kind=fact.kind,
        about=fact.name or record.about,
        version=fact.version,
        level=fact.level,
        reason=reason,
    )


WAITING_WORDS: Final = "Nobody has decided yet."
EXPIRED_WORDS: Final = "Nobody decided in time."
ENDS: Final[Mapping[str, tuple[NoAnswer, str]]] = {
    "waiting": (NoAnswer.WAITING, WAITING_WORDS),
    "expired": (NoAnswer.EXPIRED, EXPIRED_WORDS),
    "withdrawn": (NoAnswer.WITHDRAWN, "It was taken back before anyone decided."),
    "replaced": (NoAnswer.REPLACED, "A newer version replaced it."),
    "ended": (NoAnswer.ENDED, "It ended before anyone decided."),
    "cancelled": (NoAnswer.WITHDRAWN, "Its workflow was deleted while it waited."),
    "closed": (NoAnswer.CLOSED, "An update of the platform ended it while it waited."),
}
"""How a request with no answer ended, by the word its store keeps."""
VERDICTS: Final = {"approve": Answer.APPROVED, "decline": Answer.DECLINED}

_IN_SPAN: LiteralString = (
    " WHERE at >= %(start)s AND at < %(end)s ORDER BY at, request_id, place LIMIT %(most)s"
)

_DEPLOY_REQUESTS: LiteralString = f"""
    WITH answered AS (
        SELECT approval_id, count(*) AS given, bool_or(verdict = 'decline') AS declined
        FROM orchestration.setup_decisions GROUP BY approval_id
    ), lines AS (
        SELECT approval_id AS request_id, step_index AS place, by, verdict, reason, at,
            answered_in, NULL AS ended
        FROM orchestration.setup_decisions
        UNION ALL
        SELECT q.approval_id, coalesce(a.given, 0), NULL, NULL, NULL,
            coalesce(q.ended_at, q.created_at), NULL, coalesce(q.ended, 'waiting')
        FROM orchestration.setup_requests q LEFT JOIN answered a USING (approval_id)
        WHERE a.declined IS NOT TRUE AND coalesce(a.given, 0) < jsonb_array_length(q.policy)
    ), picked AS (SELECT * FROM lines {_IN_SPAN})
    SELECT p.*, q.name, q.sent_by, q.created_at, jsonb_array_length(q.policy) AS steps
    FROM picked p JOIN orchestration.setup_requests q ON q.approval_id = p.request_id
"""


async def _deploy_requests(uow: UnitOfWork, span: Span, most: int) -> list[DecisionRecord]:
    return [
        _asked(row, DecisionKind.DEPLOY, row["name"], UserId(row["sent_by"]), row["created_at"])
        for row in await _rows(uow, _DEPLOY_REQUESTS, span, most)
    ]


def _asked(
    row: Mapping[str, Any],
    kind: DecisionKind,
    about: str,
    asked_by: UserId,
    asked_at: datetime,
) -> DecisionRecord:
    """One step of a request, answered or not. What its deploy or its run adds comes after."""
    if row["verdict"] is None:
        outcome, reason = ENDS[row["ended"]]
    else:
        outcome = Answered(
            VERDICTS[row["verdict"]], UserId(row["by"]), NOT_RECORDED, row["answered_in"]
        )
        reason = REASONS_NOW.get(row["reason"], row["reason"])
    return DecisionRecord(
        at=row["at"],
        kind=kind,
        about=about,
        asked_by=asked_by,
        asked_at=asked_at,
        outcome=outcome,
        request_id=row["request_id"],
        version=NOT_RECORDED,
        level=NOT_RECORDED,
        approver=(row["place"] + 1, row["steps"]),
        reason=reason,
    )


@dataclass(frozen=True)
class _RunStep:
    record: DecisionRecord
    run_id: RunId
    request: ApprovalId
    place: int
    deploy: str | None
    """The deploy record the run ran under."""


# A request keeps its count only where the step has a number, so the count of a step that asks
# every time is read from step_counts, by the digest of what it asked about.
_RUN_STEPS: LiteralString = f"""
    WITH answered AS (
        SELECT approval_id, count(*) AS given, bool_or(verdict = 'decline') AS declined
        FROM orchestration.approval_decisions GROUP BY approval_id
    ), lines AS (
        SELECT approval_id AS request_id, step_index AS place, decided_by AS by, verdict, reason,
            decided_at AS at, answered_in, NULL AS ended
        FROM orchestration.approval_decisions
        UNION ALL
        SELECT q.approval_id, coalesce(a.given, 0), NULL, NULL, NULL,
            coalesce(q.ended_at, q.created_at), NULL,
            coalesce(q.ended, CASE r.state WHEN 'AwaitingApproval' THEN 'waiting' ELSE 'ended' END)
        FROM orchestration.approval_requests q
        JOIN orchestration.runs r USING (run_id)
        LEFT JOIN answered a USING (approval_id)
        WHERE a.declined IS NOT TRUE
            AND coalesce(a.given, 0) < jsonb_array_length(q.policy -> 'steps')
        UNION ALL
        SELECT count_id, 0, NULL, NULL, NULL, counted_at, NULL, NULL
        FROM orchestration.step_counts WHERE NOT asked
    ), picked AS (SELECT * FROM lines {_IN_SPAN})
    SELECT p.*, r.run_id, r.started_by, r.spec ->> 'use_case_name' AS name,
        (r.spec ->> 'use_case_version')::int AS version,
        coalesce(r.spec ->> 'trigger', 'person') = 'schedule' AS by_schedule,
        jsonb_array_length(q.policy -> 'steps') AS steps, q.created_at,
        c.records AS not_asked_records, c.above, x.deploy_record,
        (
            SELECT k.records FROM orchestration.step_counts k
            WHERE k.run_id = q.run_id AND k.execution_id = q.execution_id AND k.asked
                AND k.digest = q.digest AND k.counted_at <= q.created_at
            ORDER BY k.counted_at DESC LIMIT 1
        ) AS asked_records
    FROM picked p
    LEFT JOIN orchestration.approval_requests q ON q.approval_id = p.request_id
    LEFT JOIN orchestration.step_counts c ON c.count_id = p.request_id
    JOIN orchestration.runs r ON r.run_id = coalesce(q.run_id, c.run_id)
    LEFT JOIN orchestration.executions x
        ON x.execution_id = coalesce(q.execution_id, c.execution_id)
"""


async def _run_steps(uow: UnitOfWork, span: Span, most: int) -> list[_RunStep]:
    return [
        _RunStep(
            _run_record(row),
            RunId(row["run_id"]),
            ApprovalId(row["request_id"]),
            row["place"],
            row["deploy_record"],
        )
        for row in await _rows(uow, _RUN_STEPS, span, most)
    ]


def _run_record(row: Mapping[str, Any]) -> DecisionRecord:
    started_by = UserId(row["started_by"])
    if row["above"] is not None and row["not_asked_records"] is not None:
        record = DecisionRecord(
            at=row["at"],
            kind=DecisionKind.STEP_IN_RUN,
            about=row["name"],
            asked_by=started_by,
            asked_at=row["at"],
            outcome=NoAnswer.NOT_NEEDED,
            request_id=row["request_id"],
            reason=f"It held {records_words(row['not_asked_records'])}, and the step asks above "
            f"{row['above']}.",
            records=row["not_asked_records"],
        )
    else:
        asked = _asked(row, DecisionKind.STEP_IN_RUN, row["name"], started_by, row["created_at"])
        kept = row["asked_records"]
        record = replace(asked, records=NOT_RECORDED if kept is None else kept)
    return replace(record, version=row["version"], by_schedule=row["by_schedule"])


# A new AI model address asked for again keeps its request, so an ask it replaced is known only by
# its own line in the settings history, which is older than the request now is.
_SETTINGS: LiteralString = f"""
    WITH lines AS (
        SELECT c.id AS request_id, 1 AS place, c.kind, c.about, c.change, c.digest, c.asked_by,
            c.asked_at, c.decided_by, c.decided_at, NULL AS replaced,
            CASE WHEN late THEN 'expired' ELSE coalesce(c.decision, 'waiting') END AS how,
            c.decision,
            CASE WHEN late THEN c.asked_at + %(lasts)s
                ELSE coalesce(c.decided_at, c.asked_at) END AS at
        FROM (
            SELECT *, kind = %(approval)s AND coalesce(decision, 'closed') = 'closed'
                AND coalesce(decided_at, %(now)s) >= asked_at + %(lasts)s AS late
            FROM orchestration.confirmations
        ) c
        UNION ALL
        SELECT c.id, 0, c.kind, c.about, c.change, c.digest, s.changed_by, s.changed_at, NULL,
            NULL, s.summary, 'replaced', NULL,
            lead(s.changed_at, 1, c.asked_at) OVER (PARTITION BY c.id ORDER BY s.id)
        FROM orchestration.settings_changes s
        JOIN orchestration.confirmations c ON c.id = s.confirmation_id
        WHERE s.changed_at < c.asked_at
    ), picked AS (SELECT * FROM lines {_IN_SPAN})
    SELECT p.*, p.request_id AS id, asked.changed_by_real AS asked_real, ended.summary,
        ended.confirmed_by_real
    FROM picked p
    LEFT JOIN LATERAL (
        SELECT s.changed_by_real FROM orchestration.settings_changes s
        WHERE s.confirmation_id = p.request_id AND s.changed_by = p.asked_by
            AND s.changed_at = p.asked_at
        ORDER BY s.id LIMIT 1
    ) asked ON true
    LEFT JOIN LATERAL (
        SELECT s.summary, s.confirmed_by_real FROM orchestration.settings_changes s
        WHERE s.confirmation_id = p.request_id AND s.changed_at = p.decided_at
        ORDER BY s.id DESC LIMIT 1
    ) ended ON true
"""


async def _settings(
    uow: UnitOfWork, span: Span, most: int, people: Mapping[UserId, Person]
) -> list[DecisionRecord]:
    rows = await _rows(
        uow,
        _SETTINGS,
        span,
        most,
        approval=ConfirmationKind.APPROVAL.value,
        lasts=APPROVAL_LASTS,
        now=uow.now,
    )
    return [_setting_record(row, people) for row in rows]


ANSWERS: Final = {"confirmed": Answer.CONFIRMED, "not_now": Answer.NOT_NOW}


def _setting_record(row: Mapping[str, Any], people: Mapping[UserId, Person]) -> DecisionRecord:
    confirmation = confirmation_of(row)
    about = None if confirmation.about is None else people.get(confirmation.about)
    setting = confirmation_summary(confirmation, about)
    reason: str | None = None
    outcome: Answered | NoAnswer
    match row["how"]:
        case "confirmed" | "not_now" as how:
            by = UserId(row["decided_by"])
            outcome = Answered(ANSWERS[how], by, UserId(row["confirmed_by_real"] or by))
        case "closed":
            outcome, reason = NoAnswer.CLOSED, row["summary"]
        case "replaced":
            outcome = NoAnswer.REPLACED
            reason = f"A newer request replaced it. {row['replaced']}"
            setting = "AI model address"
        case how:
            outcome, reason = ENDS[how]
    return DecisionRecord(
        at=row["at"],
        kind=DecisionKind.SETTING,
        about=setting,
        asked_by=confirmation.asked_by,
        asked_at=confirmation.asked_at,
        outcome=outcome,
        request_id=confirmation.id,
        asked_by_real=UserId(row["asked_real"] or confirmation.asked_by),
        reason=reason,
    )


async def _rows(
    uow: UnitOfWork, query: LiteralString, span: Span, most: int, **more: object
) -> list[DictRow]:
    wanted = {"start": span.start, "end": span.end, "most": most, **more}
    return await (await uow.conn.execute(query, wanted)).fetchall()
