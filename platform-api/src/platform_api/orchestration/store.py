from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, LiteralString

import psycopg
from psycopg.types.json import Json
from pydantic import TypeAdapter

from platform_api.db import UnitOfWork, json
from platform_api.orchestration.approvals import (
    ApprovalPolicy,
    ApprovalRequest,
    Decision,
    Ended,
    Verdict,
)
from platform_api.orchestration.dispatch import (
    RETRY_POLICY,
    UNCONFIRMED_POST,
    HeldWait,
    Identity,
    MessageRef,
)
from platform_api.orchestration.n8n_calls import Asked, GuardedStep
from platform_api.orchestration.questions import asked_by
from platform_api.orchestration.reminders import REMIND_AFTER_NOW, RemindAfter
from platform_api.orchestration.runs import (
    STATE_NAMES,
    Acting,
    AwaitingApproval,
    Counted,
    Expired,
    Failed,
    Leg,
    Lost,
    Pending,
    Proposed,
    Rejected,
    RunState,
    Skipped,
    Succeeded,
    Working,
)
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.write_actions import Proposal, WriteAction
from platform_api.shared import (
    ApprovalId,
    Digest,
    N8nExecutionId,
    ProposalId,
    RunId,
    UseCaseId,
    UserId,
)
from platform_api.wire import RunState as RunStateName

STATE_TYPES: Mapping[str, type[RunState]] = {
    cls.__name__: cls
    for cls in (
        Pending,
        Working,
        Proposed,
        AwaitingApproval,
        Acting,
        Succeeded,
        Rejected,
        Failed,
        Skipped,
        Expired,
        Lost,
    )
}
_state_adapters: dict[str, TypeAdapter[Any]] = {
    name: TypeAdapter(cls) for name, cls in STATE_TYPES.items()
}
_spec_adapter: TypeAdapter[RunSpec] = TypeAdapter(RunSpec)
_policy_adapter: TypeAdapter[ApprovalPolicy] = TypeAdapter(ApprovalPolicy)
_actions_adapter: TypeAdapter[tuple[WriteAction, ...]] = TypeAdapter(tuple[WriteAction, ...])
_counted_adapter: TypeAdapter[Counted] = TypeAdapter(Counted)
_guards_adapter: TypeAdapter[tuple[GuardedStep, ...]] = TypeAdapter(tuple[GuardedStep, ...])


def dump_state(state: RunState) -> tuple[str, dict[str, Any]]:
    name = type(state).__name__
    return name, _state_adapters[name].dump_python(state, mode="json")


def load_state(name: str, data: dict[str, Any]) -> RunState:
    match name:
        case "Working" if data.get("approved") is not None:
            data = {**data, "passed": {"approval_id": data["approved"]}}
        case "Acting":
            data = _one_proof(data)
        case "Failed":
            data = {**data, "resume": _one_proof(data["resume"])}
        case _:
            pass
    return _state_adapters[name].validate_python(data)


def _one_proof(saved: dict[str, Any]) -> dict[str, Any]:
    """A run saved before it named its one proof kept its request and who deployed its version in
    two fields, one of them empty."""
    if saved.get("approval_id") is not None:
        return {**saved, "proof": {"approval_id": saved["approval_id"]}}
    if saved.get("deployed_by") is not None:
        return {**saved, "proof": {"by": saved["deployed_by"], "under": "deploy"}}
    return saved


@dataclass(frozen=True)
class RunRecord:
    run_id: RunId
    spec: RunSpec
    started_by: UserId
    started_at: datetime
    updated_at: datetime
    version: int
    state: RunState
    retried_by: tuple[UserId, ...]
    carry_forward: str | None
    joined_by: tuple[UserId, ...] = ()
    """People whose work the run also is: the version's publishers, and the owner of the
    schedule that started it."""

    @property
    def parties(self) -> frozenset[UserId]:
        """Whose work the run is, so who can never approve it."""
        return frozenset({self.started_by, self.spec.owner, *self.retried_by, *self.joined_by})


@dataclass(frozen=True)
class DecidedPage:
    decided: tuple[tuple[RunId, Decision], ...]
    total: int


@dataclass(frozen=True)
class HeldUnder:
    """The n8n execution that holds a request's wait, and the deploy record its first call linked
    it to (ADR 0067, section 6)."""

    execution_id: N8nExecutionId
    record: str | None
    """None when the execution has no link, or its link found no record."""


class Stale(Exception): ...


class DecisionConflict(Exception): ...


START_LEG = "start_leg"
ANNOUNCE = "announce"
SHOW_OUTCOME = "show_outcome"
OLD_ENGINE_RUNS = """
    SELECT run_id, use_case_id, state, started_at FROM orchestration.runs
    WHERE jsonb_typeof(spec -> 'n8n') IS DISTINCT FROM 'object'
      AND state IN ('Pending', 'Working', 'Proposed', 'AwaitingApproval', 'Acting')
    ORDER BY started_at, run_id
"""
"""Runs on the shared run workflow that have not ended. From E11 nothing can carry them on."""
"""Shows a decided request's outcome on its Teams card. The outcome holds however the run ends,
so cancelling a run's outbox leaves these rows."""
TELL_STOPPED = "tell_stopped"
"""The card that tells the team a live run stopped. The stop cancels the run's other rows, not
this one, and the post itself leaves out a run that goes on again."""
REMIND = "remind"
"""A reminder of a request nobody answered (ADR 0076). It is read again just before it goes."""
WAKE = "wake"
"""Tells the n8n execution that waits for a request what the records decided. One per request."""
START = "start"
"""Starts a pending run in the use case's own n8n workflow: Run now through the signed start, a
test run through a run of the draft (ENGINE-PLAN 2.3.2 and 2.3.3)."""
RETRY = "retry"
"""Asks n8n to retry a failed execution. n8n answers only when the retry stops, so it never runs
inside a request (ENGINE-PLAN 2.3.10)."""


SOMEONE = "someone on this run"


@dataclass(frozen=True)
class OutboxRow:
    id: int
    run_id: RunId
    kind: str
    payload: dict[str, Any]
    attempt: int
    leased_until: datetime | None = None
    """The lease this tick holds on the row, which only it can renew."""
    created_at: datetime | None = None


def _deadline_of(state: RunState) -> datetime | None:
    match state:
        case Pending() | Working() | Proposed() | Acting():
            return state.deadline_at
        case (
            AwaitingApproval()
            | Succeeded()
            | Rejected()
            | Failed()
            | Skipped()
            | Expired()
            | Lost()
        ):
            return None


def _record(row: Mapping[str, Any]) -> RunRecord:
    return RunRecord(
        run_id=RunId(row["run_id"]),
        spec=_spec_adapter.validate_python(row["spec"]),
        started_by=UserId(row["started_by"]),
        started_at=row["started_at"],
        updated_at=row["updated_at"],
        version=int(row["version"]),
        state=load_state(row["state"], row["state_data"]),
        retried_by=tuple(UserId(u) for u in row["retried_by"]),
        carry_forward=row["carry_forward"],
        joined_by=tuple(UserId(u) for u in row["joined_by"]),
    )


RUN_COLUMNS = (
    "run_id, spec, started_by, started_at, updated_at, version, state, state_data, "
    "retried_by, carry_forward, joined_by"
)


def _the_workflows(run: LiteralString) -> LiteralString:
    """Holds for a run of the workflow itself: any run but a new version's test run beside the
    one in use, until it passed and so put that version live."""
    return f"({run}.state = 'Succeeded' OR NOT COALESCE(({run}.spec ->> 'beside')::boolean, false))"


def not_a_test(run: LiteralString) -> LiteralString:
    """Holds for a run that isn't a test run: not an Operator's, not Deploy to live's own test run
    of a draft, and not one beside the version in use (I17)."""
    return (
        f"NOT COALESCE(({run}.spec ->> 'test')::boolean, false) "
        f"AND NOT COALESCE(({run}.spec ->> 'stops_at_gate')::boolean, false) "
        f"AND NOT COALESCE(({run}.spec ->> 'beside')::boolean, false)"
    )


class Store:
    async def insert_run(
        self, uow: UnitOfWork, record: RunRecord, idempotency_key: str
    ) -> tuple[RunRecord, bool]:
        name, data = dump_state(record.state)
        inserted = await (
            await uow.conn.execute(
                "INSERT INTO orchestration.runs (run_id, use_case_id, idempotency_key, spec, "
                "started_by, started_at, updated_at, version, state, state_data, deadline_at, "
                "retried_by, carry_forward, joined_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (use_case_id, idempotency_key) DO NOTHING RETURNING run_id",
                (
                    record.run_id,
                    record.spec.use_case_id,
                    idempotency_key,
                    json(_spec_adapter.dump_python(record.spec, mode="json")),
                    record.started_by,
                    record.started_at,
                    record.updated_at,
                    record.version,
                    name,
                    json(data),
                    _deadline_of(record.state),
                    json(list(record.retried_by)),
                    record.carry_forward,
                    json(list(record.joined_by)),
                ),
            )
        ).fetchone()
        if inserted is not None:
            return record, True
        existing = await (
            await uow.conn.execute(
                f"SELECT {RUN_COLUMNS} FROM orchestration.runs "
                "WHERE use_case_id = %s AND idempotency_key = %s",
                (record.spec.use_case_id, idempotency_key),
            )
        ).fetchone()
        assert existing is not None
        return _record(existing), False

    async def load_run(
        self, uow: UnitOfWork, run_id: RunId, lock: bool = False
    ) -> RunRecord | None:
        suffix = " FOR UPDATE" if lock else ""
        row = await (
            await uow.conn.execute(
                f"SELECT {RUN_COLUMNS} FROM orchestration.runs WHERE run_id = %s{suffix}",
                (run_id,),
            )
        ).fetchone()
        return None if row is None else _record(row)

    async def save_run(
        self,
        uow: UnitOfWork,
        record: RunRecord,
        state: RunState,
        *,
        retried_by: UserId | None = None,
        joined: Sequence[UserId] = (),
    ) -> RunRecord:
        name, data = dump_state(state)
        new_retried = record.retried_by + ((retried_by,) if retried_by else ())
        fresh = (person for person in joined if person not in record.joined_by)
        new_joined = record.joined_by + tuple(dict.fromkeys(fresh))
        updated = await (
            await uow.conn.execute(
                "UPDATE orchestration.runs SET state = %s, state_data = %s, deadline_at = %s, "
                "updated_at = %s, version = version + 1, retried_by = %s, carry_forward = %s, "
                "joined_by = %s WHERE run_id = %s AND version = %s RETURNING version",
                (
                    name,
                    json(data),
                    _deadline_of(state),
                    uow.now,
                    json(list(new_retried)),
                    record.carry_forward,
                    json(list(new_joined)),
                    record.run_id,
                    record.version,
                ),
            )
        ).fetchone()
        if updated is None:
            raise Stale(record.run_id)
        return replace(
            record,
            state=state,
            version=int(updated["version"]),
            updated_at=uow.now,
            retried_by=new_retried,
            joined_by=new_joined,
        )

    async def list_runs(
        self,
        uow: UnitOfWork,
        *,
        use_case_id: UseCaseId | None = None,
        states: Collection[RunStateName] = (),
        limit: int | None = None,
        before: tuple[datetime, str] | None = None,
    ) -> list[RunRecord]:
        """Every run, newest first, or only one workflow's, or only those in the named states.
        `limit` keeps the first that many, and `before` starts after the run it names by its
        start and id, so a long history is read a page at a time."""
        where: list[LiteralString] = []
        params: list[object] = []
        if use_case_id is not None:
            where.append("use_case_id = %s")
            params.append(use_case_id)
        if states:
            where.append("state = ANY(%s)")
            params.append([cls.__name__ for cls, name in STATE_NAMES.items() if name in states])
        if before is not None:
            where.append("(started_at, run_id) < (%s, %s)")
            params.extend(before)
        if limit is not None:
            params.append(limit)
        rows = await (
            await uow.conn.execute(
                f"SELECT {RUN_COLUMNS} FROM orchestration.runs "
                f"{'WHERE ' + ' AND '.join(where) if where else ''} "
                "ORDER BY started_at DESC, run_id DESC"
                f"{' LIMIT %s' if limit is not None else ''}",
                params,
            )
        ).fetchall()
        return [_record(row) for row in rows]

    async def newest_runs(
        self, uow: UnitOfWork, use_case_ids: Sequence[UseCaseId]
    ) -> list[RunRecord]:
        """The newest run of each named use case that is the workflow's own, one row each, by
        the index on (use_case_id, started_at DESC)."""
        rows = await (
            await uow.conn.execute(
                f"SELECT DISTINCT ON (use_case_id) {RUN_COLUMNS} FROM orchestration.runs r "
                f"WHERE use_case_id = ANY(%s) AND {_the_workflows('r')} "
                "ORDER BY use_case_id, started_at DESC, run_id DESC",
                (list(use_case_ids),),
            )
        ).fetchall()
        return [_record(row) for row in rows]

    async def scheduled_starts(
        self, uow: UnitOfWork, use_case_ids: Sequence[UseCaseId], since: datetime
    ) -> dict[UseCaseId, list[datetime]]:
        """When each run a schedule started of these use cases began, since `since`."""
        rows = await (
            await uow.conn.execute(
                "SELECT use_case_id, started_at FROM orchestration.runs "
                "WHERE use_case_id = ANY(%s) AND started_at >= %s "
                "AND spec ->> 'trigger' = 'schedule' ORDER BY started_at",
                (list(use_case_ids), since),
            )
        ).fetchall()
        starts: dict[UseCaseId, list[datetime]] = {}
        for row in rows:
            starts.setdefault(UseCaseId(row["use_case_id"]), []).append(row["started_at"])
        return starts

    async def last_finished_start(
        self, uow: UnitOfWork, use_case_id: UseCaseId, before: RunId
    ) -> datetime | None:
        """When the latest earlier run of this use case that finished started."""
        last = await self.last_finished(uow, use_case_id, before)
        return None if last is None else last[1]

    async def last_finished(
        self, uow: UnitOfWork, use_case_id: UseCaseId, before: RunId
    ) -> tuple[RunId, datetime] | None:
        """The latest earlier run of this use case that finished (succeeded), and when it
        started. A test run writes nothing, so it never counts: an Operator's, Deploy to live's own
        test run of a draft, or one beside the version in use (I17). Otherwise the first real run
        after Deploy to live would search only what was created that day."""
        row = await (
            await uow.conn.execute(
                "SELECT run_id, started_at FROM orchestration.runs r "
                "WHERE use_case_id = %s AND state = 'Succeeded' AND run_id <> %s "
                f"AND {not_a_test('r')} "
                "AND started_at < (SELECT started_at FROM orchestration.runs WHERE run_id = %s) "
                "ORDER BY started_at DESC, run_id DESC LIMIT 1",
                (use_case_id, before, before),
            )
        ).fetchone()
        return None if row is None else (RunId(row["run_id"]), row["started_at"])

    async def finished_after(
        self, uow: UnitOfWork, use_case_id: UseCaseId, after: RunId
    ) -> datetime | None:
        """When the first later run of this use case that finished started. A test run doesn't
        count, as in `last_finished`."""
        row = await (
            await uow.conn.execute(
                "SELECT started_at FROM orchestration.runs r "
                "WHERE use_case_id = %s AND state = 'Succeeded' AND run_id <> %s "
                f"AND {not_a_test('r')} "
                "AND started_at > (SELECT started_at FROM orchestration.runs WHERE run_id = %s) "
                "ORDER BY started_at, run_id LIMIT 1",
                (use_case_id, after, after),
            )
        ).fetchone()
        return None if row is None else row["started_at"]

    async def open_runs(self, uow: UnitOfWork, viewer: UserId) -> list[RunRecord]:
        """Runs waiting for a yes, and each workflow's newest run when it stopped, or when it is
        the viewer's own test run and was declined. And each workflow's newest request of the
        viewer's that nobody answered, until they run it again or put the row away. A later run
        its schedule started doesn't take that one away, or it could go before they saw it. All
        but the waiting are the workflow's own runs."""
        rows = await (
            await uow.conn.execute(
                f"SELECT {RUN_COLUMNS} FROM orchestration.runs r "
                "WHERE r.state = 'AwaitingApproval' OR ((r.state = 'Failed' OR (r.state = "
                "'Rejected' AND r.started_by = %s AND COALESCE((r.spec ->> 'test')::boolean, "
                f"false))) AND {_the_workflows('r')} AND NOT EXISTS ("
                "SELECT 1 FROM orchestration.runs newer WHERE newer.use_case_id = r.use_case_id "
                "AND (newer.started_at, newer.run_id) > (r.started_at, r.run_id) "
                f"AND {_the_workflows('newer')})) "
                f"OR (r.state = 'Expired' AND {asked_by('r')} = %s AND {_the_workflows('r')} "
                "AND EXISTS (SELECT 1 FROM orchestration.approval_requests a "
                "WHERE a.run_id = r.run_id AND a.ended = 'expired' AND NOT EXISTS ("
                "SELECT 1 FROM orchestration.put_away p WHERE p.approval_id = a.approval_id)) "
                "AND NOT EXISTS (SELECT 1 FROM orchestration.runs newer "
                "WHERE newer.use_case_id = r.use_case_id "
                "AND (newer.started_at, newer.run_id) > (r.started_at, r.run_id) "
                f"AND {asked_by('newer')} = %s AND {_the_workflows('newer')} "
                "AND (newer.spec ->> 'trigger' <> 'schedule' OR newer.state = 'Expired'))) "
                "ORDER BY r.started_at DESC, r.run_id DESC",
                (viewer, viewer, viewer),
            )
        ).fetchall()
        return [_record(row) for row in rows]

    async def runs_past_deadline(self, uow: UnitOfWork, now: datetime) -> list[RunId]:
        rows = await (
            await uow.conn.execute(
                "SELECT run_id FROM orchestration.runs WHERE deadline_at IS NOT NULL "
                "AND deadline_at <= %s ORDER BY deadline_at",
                (now,),
            )
        ).fetchall()
        return [RunId(row["run_id"]) for row in rows]

    async def record_leg_attempt(
        self,
        uow: UnitOfWork,
        run_id: RunId,
        leg: Leg,
        attempt: int,
        execution: N8nExecutionId | None,
    ) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.leg_attempts (run_id, leg, attempt, n8n_execution_id, "
            "recorded_at) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (run_id, leg, attempt) DO UPDATE SET n8n_execution_id = "
            "coalesce(orchestration.leg_attempts.n8n_execution_id, EXCLUDED.n8n_execution_id)",
            (run_id, leg.value, attempt, execution, uow.now),
        )

    async def run_for_execution(self, uow: UnitOfWork, execution: N8nExecutionId) -> RunId | None:
        row = await (
            await uow.conn.execute(
                "SELECT run_id FROM orchestration.leg_attempts WHERE n8n_execution_id = %s "
                "ORDER BY recorded_at DESC LIMIT 1",
                (execution,),
            )
        ).fetchone()
        return None if row is None else RunId(row["run_id"])

    async def insert_proposal(self, uow: UnitOfWork, proposal: Proposal) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.proposals "
            "(proposal_id, run_id, actions, digest, created_at) VALUES (%s, %s, %s, %s, %s)",
            (
                proposal.id,
                proposal.run_id,
                json(_actions_adapter.dump_python(proposal.actions, mode="json")),
                proposal.digest,
                uow.now,
            ),
        )

    async def load_proposal(self, uow: UnitOfWork, proposal_id: ProposalId) -> Proposal | None:
        return (await self.load_proposals(uow, [proposal_id])).get(proposal_id)

    async def load_proposals(
        self, uow: UnitOfWork, proposal_ids: Collection[ProposalId]
    ) -> dict[ProposalId, Proposal]:
        if not proposal_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT proposal_id, run_id, actions, digest FROM orchestration.proposals "
                "WHERE proposal_id = ANY(%s)",
                (list(proposal_ids),),
            )
        ).fetchall()
        return {
            ProposalId(row["proposal_id"]): Proposal(
                ProposalId(row["proposal_id"]),
                RunId(row["run_id"]),
                _actions_adapter.validate_python(row["actions"]),
                Digest(row["digest"]),
            )
            for row in rows
        }

    async def insert_approval(
        self, uow: UnitOfWork, request: ApprovalRequest, held: HeldWait | None = None
    ) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.approval_requests (approval_id, run_id, proposal_id, "
            "digest, policy, parties, created_at, expires_at, execution_id, resume_url, "
            "remind_after) "
            f"VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {REMIND_AFTER_NOW})",
            (
                request.id,
                request.run_id,
                request.proposal_id,
                request.digest,
                json(_policy_adapter.dump_python(request.policy, mode="json")),
                json(sorted(request.parties)),
                uow.now,
                request.expires_at,
                None if held is None else held.execution_id,
                None if held is None else held.sealed_url,
            ),
        )

    async def insert_asked(self, uow: UnitOfWork, approval_id: ApprovalId, asked: Asked) -> None:
        """What the Ask an Approver step showed beside the proposal, kept once with the request
        it made, so every reader shows the Approvers the same."""
        await uow.conn.execute(
            "UPDATE orchestration.approval_requests SET guards = %s, items = %s, counted = %s "
            "WHERE approval_id = %s",
            (
                json(_guards_adapter.dump_python(asked.guards, mode="json")),
                Json(list(asked.items)),
                None
                if asked.counted is None
                else json(_counted_adapter.dump_python(asked.counted, mode="json")),
                approval_id,
            ),
        )

    async def load_asked(self, uow: UnitOfWork, approval_id: ApprovalId) -> Asked:
        """A request from before DG-ASK, or one that isn't an Ask an Approver step's, has
        nothing beside its proposal."""
        row = await (
            await uow.conn.execute(
                "SELECT guards, items, counted FROM orchestration.approval_requests "
                "WHERE approval_id = %s",
                (approval_id,),
            )
        ).fetchone()
        if row is None:
            return Asked()
        return Asked(
            _guards_adapter.validate_python(row["guards"] or []),
            tuple(row["items"] or []),
            None if row["counted"] is None else _counted_adapter.validate_python(row["counted"]),
        )

    async def held_wait(self, uow: UnitOfWork, approval_id: ApprovalId) -> HeldWait | None:
        """The n8n execution that waits for this request, when n8n holds the wait."""
        row = await (
            await uow.conn.execute(
                "SELECT execution_id, resume_url FROM orchestration.approval_requests "
                "WHERE approval_id = %s AND execution_id IS NOT NULL",
                (approval_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return HeldWait(N8nExecutionId(row["execution_id"]), row["resume_url"])

    async def held_under(self, uow: UnitOfWork, approval_id: ApprovalId) -> HeldUnder | None:
        """The deploy record the run waiting for this request runs under, as the n8n execution
        that holds the wait was linked. None when no n8n execution holds it, as for a run of the
        old engine."""
        row = await (
            await uow.conn.execute(
                "SELECT a.execution_id, e.deploy_record FROM orchestration.approval_requests a "
                "LEFT JOIN orchestration.executions e ON e.execution_id = a.execution_id "
                "WHERE a.approval_id = %s AND a.execution_id IS NOT NULL",
                (approval_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return HeldUnder(N8nExecutionId(row["execution_id"]), row["deploy_record"])

    async def end_request(self, uow: UnitOfWork, approval_id: ApprovalId, ended: Ended) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.approval_requests SET ended = %s, ended_at = %s "
            "WHERE approval_id = %s AND ended IS NULL",
            (ended.value, uow.now, approval_id),
        )

    async def requests_past_expiry(self, uow: UnitOfWork, now: datetime) -> list[RunId]:
        """The runs whose request waits past its expiry. The tick ends each one undecided."""
        rows = await (
            await uow.conn.execute(
                "SELECT a.run_id FROM orchestration.approval_requests a "
                "JOIN orchestration.runs r ON r.run_id = a.run_id "
                "WHERE a.ended IS NULL AND a.expires_at <= %s AND r.state = 'AwaitingApproval' "
                "ORDER BY a.expires_at",
                (now,),
            )
        ).fetchall()
        return [RunId(row["run_id"]) for row in rows]

    async def waiting_requests(
        self, uow: UnitOfWork, now: datetime, only: ApprovalId | None = None
    ) -> dict[ApprovalId, tuple[RunId, datetime, RemindAfter]]:
        """Each request a run waits at now, or only this one, with its run, when it was asked and
        how long it waits before its first reminder."""
        rows = await (
            await uow.conn.execute(
                "SELECT a.approval_id, a.run_id, a.created_at, a.remind_after "
                "FROM orchestration.approval_requests a "
                "JOIN orchestration.runs r ON r.run_id = a.run_id "
                "WHERE a.ended IS NULL AND a.expires_at > %s AND r.state = 'AwaitingApproval' "
                "AND a.approval_id = COALESCE(%s, a.approval_id)",
                (now, only),
            )
        ).fetchall()
        return {
            ApprovalId(row["approval_id"]): (
                RunId(row["run_id"]),
                row["created_at"],
                row["remind_after"],
            )
            for row in rows
        }

    async def load_approval(
        self, uow: UnitOfWork, approval_id: ApprovalId
    ) -> ApprovalRequest | None:
        return (await self.load_approvals(uow, [approval_id])).get(approval_id)

    async def load_approvals(
        self, uow: UnitOfWork, approval_ids: Collection[ApprovalId]
    ) -> dict[ApprovalId, ApprovalRequest]:
        if not approval_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT approval_id, run_id, proposal_id, digest, policy, parties, expires_at, "
                "ended FROM orchestration.approval_requests WHERE approval_id = ANY(%s)",
                (list(approval_ids),),
            )
        ).fetchall()
        return {
            ApprovalId(row["approval_id"]): ApprovalRequest(
                ApprovalId(row["approval_id"]),
                RunId(row["run_id"]),
                ProposalId(row["proposal_id"]),
                Digest(row["digest"]),
                _policy_adapter.validate_python(row["policy"]),
                frozenset(UserId(u) for u in row["parties"]),
                row["expires_at"],
                None if row["ended"] is None else Ended(row["ended"]),
            )
            for row in rows
        }

    async def insert_decision(self, uow: UnitOfWork, decision: Decision) -> None:
        try:
            await uow.conn.execute(
                "INSERT INTO orchestration.approval_decisions (approval_id, step_index, "
                "decided_by, verdict, seen_digest, decided_at, reason, answered_in) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    decision.approval_id,
                    decision.step_index,
                    decision.by,
                    decision.verdict.value,
                    decision.seen_digest,
                    decision.at,
                    decision.reason,
                    decision.answered_in,
                ),
            )
        except psycopg.errors.UniqueViolation as error:
            raise DecisionConflict(decision.approval_id) from error

    async def load_decisions(
        self, uow: UnitOfWork, approval_id: ApprovalId
    ) -> tuple[Decision, ...]:
        return (await self.load_decisions_for(uow, [approval_id])).get(approval_id, ())

    async def load_decisions_for(
        self, uow: UnitOfWork, approval_ids: Collection[ApprovalId]
    ) -> dict[ApprovalId, tuple[Decision, ...]]:
        """Each approval's decisions in step order. An approval with none is left out."""
        if not approval_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT approval_id, step_index, decided_by, verdict, seen_digest, decided_at, "
                "reason, answered_in FROM orchestration.approval_decisions "
                "WHERE approval_id = ANY(%s) "
                "ORDER BY approval_id, step_index",
                (list(approval_ids),),
            )
        ).fetchall()
        decisions: dict[ApprovalId, tuple[Decision, ...]] = {}
        for row in rows:
            decision = Decision(
                ApprovalId(row["approval_id"]),
                int(row["step_index"]),
                UserId(row["decided_by"]),
                Verdict(row["verdict"]),
                Digest(row["seen_digest"]),
                row["decided_at"],
                row["reason"],
                row["answered_in"],
            )
            decisions[decision.approval_id] = (*decisions.get(decision.approval_id, ()), decision)
        return decisions

    async def decided_by(
        self, uow: UnitOfWork, person: UserId, verdict: Verdict | None, limit: int
    ) -> DecidedPage:
        """The person's decisions, newest first, each with the run it decided, and how many
        there are in all."""
        rows = await (
            await uow.conn.execute(
                "SELECT d.approval_id, d.step_index, d.decided_by, d.verdict, d.seen_digest, "
                "d.decided_at, d.reason, d.answered_in, a.run_id, count(*) OVER () AS total "
                "FROM orchestration.approval_decisions d "
                "JOIN orchestration.approval_requests a ON a.approval_id = d.approval_id "
                "WHERE d.decided_by = %s AND (%s::text IS NULL OR d.verdict = %s) "
                "ORDER BY d.decided_at DESC, d.approval_id DESC, d.step_index DESC LIMIT %s",
                (person, *(2 * [None if verdict is None else verdict.value]), limit),
            )
        ).fetchall()
        decided = tuple(
            (
                RunId(row["run_id"]),
                Decision(
                    ApprovalId(row["approval_id"]),
                    int(row["step_index"]),
                    UserId(row["decided_by"]),
                    Verdict(row["verdict"]),
                    Digest(row["seen_digest"]),
                    row["decided_at"],
                    row["reason"],
                    row["answered_in"],
                ),
            )
            for row in rows
        )
        return DecidedPage(decided, int(rows[0]["total"]) if rows else 0)

    async def use_cases_of(
        self, uow: UnitOfWork, run_ids: Collection[RunId]
    ) -> dict[RunId, UseCaseId]:
        rows = await (
            await uow.conn.execute(
                "SELECT run_id, use_case_id FROM orchestration.runs WHERE run_id = ANY(%s)",
                (list(run_ids),),
            )
        ).fetchall()
        return {RunId(row["run_id"]): UseCaseId(row["use_case_id"]) for row in rows}

    async def load_runs(self, uow: UnitOfWork, run_ids: Collection[RunId]) -> list[RunRecord]:
        if not run_ids:
            return []
        rows = await (
            await uow.conn.execute(
                f"SELECT {RUN_COLUMNS} FROM orchestration.runs WHERE run_id = ANY(%s)",
                (list(run_ids),),
            )
        ).fetchall()
        return [_record(row) for row in rows]

    async def enqueue(
        self,
        uow: UnitOfWork,
        run_id: RunId,
        kind: str,
        payload: dict[str, Any],
        next_at: datetime,
        once_as: str | None = None,
    ) -> None:
        """With once_as, a second row under the same key is never made."""
        await uow.conn.execute(
            "INSERT INTO orchestration.outbox (run_id, kind, payload, attempt, next_at, status, "
            "created_at, idempotency_key) VALUES (%s, %s, %s, 0, %s, 'pending', %s, %s) "
            "ON CONFLICT (idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING",
            (run_id, kind, json(payload), next_at, uow.now, once_as),
        )

    async def take_due_outbox(
        self,
        uow: UnitOfWork,
        now: datetime,
        lease: timedelta = RETRY_POLICY.lease,
        limit: int = RETRY_POLICY.batch,
    ) -> list[OutboxRow]:
        """At most `limit` rows due now that no other tick holds, held for `lease`. Two replicas
        ticking at once each take different rows. A row stays held only until it is sent,
        retried or given up, or until the lease runs out, when a stopped replica held it."""
        rows = await (
            await uow.conn.execute(
                "UPDATE orchestration.outbox o SET leased_until = %s "
                "FROM (SELECT id FROM orchestration.outbox WHERE status = 'pending' "
                "AND next_at <= %s AND (leased_until IS NULL OR leased_until <= %s) "
                "ORDER BY next_at, id LIMIT %s FOR UPDATE SKIP LOCKED) due WHERE o.id = due.id "
                "RETURNING o.id, o.run_id, o.kind, o.payload, o.attempt, o.next_at, "
                "o.leased_until, o.created_at",
                (now + lease, now, now, limit),
            )
        ).fetchall()
        rows.sort(key=lambda r: (r["next_at"], r["id"]))
        return [
            OutboxRow(
                int(r["id"]),
                RunId(r["run_id"]),
                r["kind"],
                r["payload"],
                int(r["attempt"]),
                r["leased_until"],
                r["created_at"],
            )
            for r in rows
        ]

    async def renew_lease(
        self, uow: UnitOfWork, row: OutboxRow, until: datetime
    ) -> OutboxRow | None:
        """The row with its lease moved to `until`, or None when the lease is no longer this
        tick's: another replica took the row after the lease ran out, or it was sent."""
        renewed = await (
            await uow.conn.execute(
                "UPDATE orchestration.outbox SET leased_until = %s WHERE id = %s "
                "AND leased_until = %s AND status = 'pending' RETURNING id",
                (until, row.id, row.leased_until),
            )
        ).fetchone()
        return None if renewed is None else replace(row, leased_until=until)

    async def outbox_sent(self, uow: UnitOfWork, row_id: int) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.outbox SET status = 'sent' WHERE id = %s AND status = 'pending'",
            (row_id,),
        )

    async def outbox_retry(
        self, uow: UnitOfWork, row_id: int, next_at: datetime, error: str
    ) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.outbox SET attempt = attempt + 1, next_at = %s, "
            "last_error = %s, leased_until = NULL WHERE id = %s AND status = 'pending'",
            (next_at, error[:500], row_id),
        )

    async def outbox_give_up(self, uow: UnitOfWork, row_id: int, error: str) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.outbox SET status = 'given_up', last_error = %s "
            "WHERE id = %s AND status = 'pending'",
            (error[:500], row_id),
        )

    async def waiting_runs(self, uow: UnitOfWork, use_case_id: str) -> list[RunId]:
        rows = await (
            await uow.conn.execute(
                "SELECT run_id FROM orchestration.runs WHERE use_case_id = %s"
                " AND state = 'AwaitingApproval' ORDER BY started_at",
                (use_case_id,),
            )
        ).fetchall()
        return [RunId(row["run_id"]) for row in rows]

    async def old_engine_runs(self, uow: UnitOfWork) -> list[RunId]:
        """Runs on the shared run workflow that have not ended, oldest first."""
        rows = await (await uow.conn.execute(OLD_ENGINE_RUNS)).fetchall()
        return [RunId(row["run_id"]) for row in rows]

    async def outbox_free_key(self, uow: UnitOfWork, row_id: int) -> None:
        """What the row was to say went nowhere, so the next row under its key is made."""
        await uow.conn.execute(
            "UPDATE orchestration.outbox SET idempotency_key = NULL WHERE id = %s", (row_id,)
        )

    async def cancel_outbox(self, uow: UnitOfWork, run_id: RunId) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.outbox SET status = 'cancelled' "
            "WHERE run_id = %s AND status = 'pending' AND kind <> ALL(%s)",
            (run_id, [SHOW_OUTCOME, TELL_STOPPED]),
        )

    async def retry_asked(
        self, uow: UnitOfWork, run_id: RunId, execution: N8nExecutionId, since: datetime
    ) -> bool:
        """Whether a retry of this execution is on its way, or n8n took one since `since`. A retry
        that joined the run and failed again leaves a newer execution to retry."""
        row = await (
            await uow.conn.execute(
                "SELECT 1 FROM orchestration.outbox WHERE run_id = %s AND kind = %s "
                "AND payload ->> 'execution_id' = %s "
                "AND (status = 'pending' OR (status = 'sent' AND next_at > %s)) LIMIT 1",
                (run_id, RETRY, execution, since),
            )
        ).fetchone()
        return row is not None

    async def executions_of(
        self, uow: UnitOfWork, run_ids: Collection[RunId]
    ) -> dict[RunId, tuple[N8nExecutionId, ...]]:
        """Each run's n8n executions, oldest first, in one query however many runs. The newest
        joined the run last and is the one a retry picks up."""
        if not run_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT run_id, execution_id FROM orchestration.executions "
                "WHERE run_id = ANY(%s) ORDER BY linked_at, execution_id",
                (list(run_ids),),
            )
        ).fetchall()
        executions: dict[RunId, tuple[N8nExecutionId, ...]] = {}
        for row in rows:
            run_id = RunId(row["run_id"])
            executions[run_id] = (*executions.get(run_id, ()), N8nExecutionId(row["execution_id"]))
        return executions

    async def announcement_pending(self, uow: UnitOfWork, approval_id: ApprovalId) -> bool:
        row = await (
            await uow.conn.execute(
                "SELECT 1 FROM orchestration.outbox WHERE kind = %s AND status = 'pending' "
                "AND payload->>'approval_id' = %s LIMIT 1",
                (ANNOUNCE, approval_id),
            )
        ).fetchone()
        return row is not None

    async def save_message_ref(
        self, uow: UnitOfWork, approval_id: ApprovalId, ref: MessageRef
    ) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.approval_messages "
            "(approval_id, channel, message_id, identity, posted_at) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (approval_id) DO UPDATE SET channel = EXCLUDED.channel, "
            "message_id = EXCLUDED.message_id, identity = EXCLUDED.identity, "
            "posted_at = EXCLUDED.posted_at",
            (approval_id, ref.channel, ref.id, ref.identity, uow.now),
        )

    async def message_ref(self, uow: UnitOfWork, approval_id: ApprovalId) -> MessageRef | None:
        row = await (
            await uow.conn.execute(
                "SELECT channel, message_id, identity FROM orchestration.approval_messages "
                "WHERE approval_id = %s",
                (approval_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return MessageRef(row["channel"], row["message_id"], Identity(row["identity"]))

    async def names(self, uow: UnitOfWork, ids: Collection[UserId]) -> dict[UserId, str]:
        """People's names from the People list. Someone not on it is "someone on this run":
        under real sign-in their id is an Entra object id, which nobody can read."""
        rows = await (
            await uow.conn.execute(
                "SELECT id, display FROM orchestration.people WHERE id = ANY(%s)", (list(ids),)
            )
        ).fetchall()
        found = {UserId(row["id"]): str(row["display"]) for row in rows}
        return {user: found.get(user, SOMEONE) for user in ids}

    async def approvers(self, uow: UnitOfWork) -> dict[UserId, str]:
        """Everyone on the People list who holds the Approver role now, by name."""
        rows = await (
            await uow.conn.execute(
                "SELECT id, display FROM orchestration.people "
                "WHERE is_approver AND removed_at IS NULL"
            )
        ).fetchall()
        return {UserId(row["id"]): str(row["display"]) for row in rows}

    async def announce_given_up(
        self, uow: UnitOfWork, approval_ids: Collection[ApprovalId]
    ) -> dict[ApprovalId, bool]:
        """Requests whose post stopped, with whether delivery is still uncertain."""
        if not approval_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT payload->>'approval_id' AS approval_id, "
                "bool_or(last_error = %s) AS unconfirmed FROM orchestration.outbox "
                "WHERE kind = %s AND status = 'given_up' AND payload->>'approval_id' = ANY(%s) "
                "GROUP BY payload->>'approval_id'",
                (UNCONFIRMED_POST, ANNOUNCE, list(approval_ids)),
            )
        ).fetchall()
        return {ApprovalId(row["approval_id"]): bool(row["unconfirmed"]) for row in rows}

    async def posted_at(
        self, uow: UnitOfWork, approval_ids: Collection[ApprovalId]
    ) -> dict[ApprovalId, datetime]:
        """When each request was posted to Teams. One not posted, or whose post failed, has none."""
        if not approval_ids:
            return {}
        rows = await (
            await uow.conn.execute(
                "SELECT approval_id, posted_at FROM orchestration.approval_messages "
                "WHERE approval_id = ANY(%s)",
                (list(approval_ids),),
            )
        ).fetchall()
        return {ApprovalId(row["approval_id"]): row["posted_at"] for row in rows}

    async def pending_outbox(self, uow: UnitOfWork, run_id: RunId) -> int:
        row = await (
            await uow.conn.execute(
                "SELECT count(*) AS n FROM orchestration.outbox "
                "WHERE run_id = %s AND status = 'pending'",
                (run_id,),
            )
        ).fetchone()
        assert row is not None
        return int(row["n"])
