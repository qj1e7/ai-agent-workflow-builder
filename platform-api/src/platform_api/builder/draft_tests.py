"""A new workflow's draft, test-run again by an Operator after its deploy's test run failed (ADR
0061, amended 6 Dec 2026).

Each press keeps one record, bound to its run by the run's id. The record names the failed
deploy and what it moved into the platform's n8n: the n8n workflow and version, its run digest
and settings, and the pins the press checked. The version check counts the draft's version for
that run only, and only while the draft may still be test-run, which it checks again at each
call. A record ends once, with why, and never counts again. At most one record of a workflow is
open, which the database holds, and a press takes the workflow's deploy lock, the one Deploy to
live takes.

It is still a test run: it writes nothing, posts nothing and asks nobody, and it never makes the
version deployed."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from platform_api.builder.deploys import (
    Control,
    Deploy,
    Passed,
    Stop,
    Systems,
    newest_and_going,
    reached_at,
    runs_with,
    still_in_place,
)
from platform_api.builder.lifecycle import Draft, lifecycle_of
from platform_api.db import Connection, Database, hold_workflow, json
from platform_api.legacy_words import DRAFT_CHECK_PASSED_BEFORE
from platform_api.orchestration import ApprovalOff, AskByRisk, SettingsCheck
from platform_api.shared import UserId, new_id

log = logging.getLogger(__name__)

type DraftTestStep = Literal["pressed", "ended"]
"""What the record logs: who pressed, and why it ended (P3)."""

WINDOW: Final = timedelta(days=7)
"""How long after its deploy's test run failed a draft may be test-run again."""
UNSTARTED: Final = timedelta(minutes=10)
"""A record whose press made no run by then ends, as a press cut off before its run started."""

TESTS_IT_FIRST: Final = "Deploy to live tests this draft first."
TESTS_IT_AGAIN: Final = "Deploy to live tests it again."
CHANGED_SINCE: Final = "It changed since its last test."
SYSTEM_MOVED: Final = "A system it uses changed since."
APPROVAL_ON: Final = "Approval is on now."
APPROVAL_TURNED_ON: Final = "Approval was turned on since."
CHOICE_CHANGED: Final = "An Admin changed how approval works since."
TOO_OLD: Final = "Its last test was over 7 days ago."
TEST_GOING: Final = "A check is already going."
DEPLOY_TESTING: Final = "Deploy to live is testing it now."

PASSED: Final = "Its check passed."
TEST_RUN_PASSED: Final = "Check passed. Deploy to live puts it live."
"""What the draft's page says once its newest test run, after its deploy's test run failed,
passed. A pass puts nothing live (ADR 0061, amended 6 Dec 2026)."""
STOPPED: Final = "Its check stopped."
NOT_STARTED: Final = "Its check didn’t start."
DELETED: Final = "The workflow was deleted."


def no_longer(reason: str) -> str:
    """A draft that may no longer be test-run: the reason first, then what to do."""
    return f"{reason} {TESTS_IT_AGAIN}"


@dataclass(frozen=True)
class DraftTest:
    test_id: str
    use_case_id: str
    deploy_id: str
    n8n_workflow_id: str
    n8n_version_id: str
    run_digest: str
    settings: Mapping[str, Any]
    pins: str | None
    pressed_by: UserId
    pressed_at: datetime
    run_id: str | None


@dataclass(frozen=True)
class Refused:
    words: str


class RunEnds(Protocol):
    """How a test run ended, as the deploy's own test run reads it: None while it still runs."""

    async def outcome(self, run_id: str) -> Passed | Stop | None: ...


class NewestOf(Protocol):
    """Deploys' answer to whether a deploy's new workflow's draft is still what it pressed."""

    async def still_newest(self, deploy: Deploy) -> bool | None: ...


class DraftTests:
    def __init__(
        self, db: Database, deploys: NewestOf, control: Control, systems: Systems, runs: RunEnds
    ) -> None:
        self._db = db
        self._deploys = deploys
        self._control = control
        self._systems = systems
        self._runs = runs

    async def refused(self, use_case_id: str) -> str | None:
        """Why a press of Test run on the draft would make no run, in words to show, or None
        when it would go. A record whose run ended meanwhile ends first."""
        await self._end_ended(use_case_id)
        async with self._db.connection("builder") as conn:
            failed = await self._may_test(conn, use_case_id)
            if isinstance(failed, Refused):
                return failed.words
            if await _open(conn, use_case_id) is not None:
                return TEST_GOING
        return None

    async def passed(self, use_case_id: str) -> str | None:
        """`TEST_RUN_PASSED` when the draft's newest test run by an Operator passed, after the
        test run of its newest deploy failed. Null otherwise, and once a new deploy is pressed."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT t.ended_why FROM builder.draft_tests t"
                    " JOIN builder.deploys d ON d.deploy_id = t.deploy_id"
                    " WHERE t.use_case_id = %(use_case)s AND d.state = 'test_failed'"
                    " AND d.deploy_id = (SELECT deploy_id FROM builder.deploys"
                    "   WHERE use_case_id = %(use_case)s"
                    "   ORDER BY pressed_at DESC, deploy_id DESC LIMIT 1)"
                    " ORDER BY t.pressed_at DESC, t.test_id DESC LIMIT 1",
                    {"use_case": use_case_id},
                )
            ).fetchone()
        return (
            TEST_RUN_PASSED
            if row is not None and row["ended_why"] in (PASSED, DRAFT_CHECK_PASSED_BEFORE)
            else None
        )

    async def press(
        self, use_case_id: str, by: UserId, n8n_version_id: str | None, pins: str | None
    ) -> DraftTest | Refused:
        """One record for one new run, under the workflow's deploy lock, while the draft may
        still be test-run and n8n still holds the version its deploy moved. The run is bound to
        it once it starts (`bind`)."""
        await self._end_ended(use_case_id)
        test_id = new_id("dtest")
        async with self._db.transaction("builder") as uow:
            await hold_workflow(uow.conn, f"deploy:{use_case_id}", alone=True)
            failed = await self._may_test(uow.conn, use_case_id)
            if isinstance(failed, Refused):
                return failed
            if await _open(uow.conn, use_case_id) is not None:
                return Refused(TEST_GOING)
            if n8n_version_id != failed.n8n_version_id:
                return Refused(no_longer(CHANGED_SINCE))
            assert failed.n8n_workflow_id is not None and failed.run_digest is not None
            assert failed.settings is not None and failed.n8n_version_id is not None
            await uow.conn.execute(
                "INSERT INTO builder.draft_tests (test_id, use_case_id, deploy_id,"
                " n8n_workflow_id, n8n_version_id, run_digest, settings, pins, pressed_by,"
                " pressed_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    test_id,
                    use_case_id,
                    failed.deploy_id,
                    failed.n8n_workflow_id,
                    failed.n8n_version_id,
                    failed.run_digest,
                    json(dict(failed.settings)),
                    pins,
                    by,
                    uow.now,
                ),
            )
            test = DraftTest(
                test_id,
                use_case_id,
                failed.deploy_id,
                failed.n8n_workflow_id,
                failed.n8n_version_id,
                failed.run_digest,
                failed.settings,
                pins,
                by,
                uow.now,
                None,
            )
        log.info("%s pressed Test run on the draft %s (%s)", by, use_case_id, test_id)
        return test

    async def bind(self, test: DraftTest, run_id: str) -> None:
        async with self._db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.draft_tests SET run_id = %s WHERE test_id = %s AND run_id IS NULL"
                " AND ended_at IS NULL",
                (run_id, test.test_id),
            )

    async def end(self, test_id: str, why: str) -> None:
        """Ends the record once, with why. It never counts again."""
        async with self._db.transaction("builder") as uow:
            done = await uow.conn.execute(
                "UPDATE builder.draft_tests SET ended_at = %s, ended_why = %s"
                " WHERE test_id = %s AND ended_at IS NULL",
                (uow.now, why, test_id),
            )
        if done.rowcount == 1:
            log.info("draft test %s ended: %s", test_id, why)

    async def counts(
        self, n8n_workflow_id: str, n8n_version_id: str, check: SettingsCheck
    ) -> Deploy | None:
        """The failed deploy whose record binds this call's test run, when the record is open,
        the call runs the record's n8n version with its settings, and the draft may still be
        test-run, checked again at each call. None for anything else."""
        if check.test_run is None:
            return None
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT * FROM builder.draft_tests WHERE run_id = %s AND ended_at IS NULL"
                    " AND n8n_workflow_id = %s AND n8n_version_id = %s",
                    (check.test_run, n8n_workflow_id, n8n_version_id),
                )
            ).fetchone()
            if row is None or not runs_with(check, row["settings"]):
                return None
            failed = await self._may_test(conn, row["use_case_id"])
        if isinstance(failed, Refused) or failed.deploy_id != row["deploy_id"]:
            return None
        return failed

    async def starting(self, n8n_workflow_id: str) -> bool:
        """A press made a record whose run isn't bound yet, so a first call is told to try
        again shortly, never counted."""
        async with self._db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM builder.draft_tests WHERE n8n_workflow_id = %s"
                    " AND ended_at IS NULL AND run_id IS NULL",
                    (n8n_workflow_id,),
                )
            ).fetchone()
        return row is not None

    async def work_once(self) -> None:
        """Ends each open record whose run ended, whose press made no run, or whose draft may
        no longer be test-run, each with why."""
        await self._end_ended(None)

    async def _end_ended(self, use_case_id: str | None) -> None:
        async with self._db.connection("builder") as conn:
            rows = await (
                await conn.execute(
                    "SELECT test_id, use_case_id, run_id, pressed_at FROM builder.draft_tests"
                    " WHERE ended_at IS NULL AND (%(use_case)s::text IS NULL"
                    " OR use_case_id = %(use_case)s)",
                    {"use_case": use_case_id},
                )
            ).fetchall()
        now = self._db.clock()
        for row in rows:
            why = await self._why_it_ends(row, now)
            if why is not None:
                await self.end(row["test_id"], why)

    async def _why_it_ends(self, row: Mapping[str, Any], now: datetime) -> str | None:
        if row["run_id"] is None:
            return NOT_STARTED if now - row["pressed_at"] > UNSTARTED else None
        match await self._runs.outcome(row["run_id"]):
            case Passed():
                return PASSED
            case Stop():
                return STOPPED
            case None:
                pass
        async with self._db.connection("builder") as conn:
            failed = await self._may_test(conn, row["use_case_id"])
        return failed.words if isinstance(failed, Refused) else None

    async def _may_test(self, conn: Connection, use_case_id: str) -> Deploy | Refused:
        """The failed deploy, while its new workflow's draft may still be test-run (ADR 0061,
        amended 6 Dec 2026, "How long a draft may be test-run"), or why not."""
        use_case = await (
            await conn.execute(
                "SELECT paused_at, paused_by, deleted_at, deleted_by, draft, changed_outside_at,"
                " changed_outside, n8n_workflow_id FROM builder.use_cases"
                " WHERE use_case_id = %s AND engine = 'own'",
                (use_case_id,),
            )
        ).fetchone()
        if use_case is None or use_case["deleted_at"] is not None:
            return Refused(DELETED)
        if not isinstance(lifecycle_of(use_case), Draft):
            return Refused(TESTS_IT_FIRST)
        newest, going = await newest_and_going(conn, use_case_id)
        if going:
            return Refused(DEPLOY_TESTING)
        if (
            newest is None
            or newest.state != "test_failed"
            or newest.test_run_id is None
            or newest.approval not in ("asked", "off", "not_needed")
            or newest.n8n_workflow_id is None
            or newest.n8n_workflow_id != use_case["n8n_workflow_id"]
            or newest.n8n_version_id is None
            or newest.run_digest is None
            or newest.settings is None
        ):
            return Refused(TESTS_IT_FIRST)
        match await self._deploys.still_newest(newest):
            case None:
                return Refused(TESTS_IT_FIRST)
            case False:
                return Refused(no_longer(CHANGED_SINCE))
            case True:
                pass
        stored = await (
            await conn.execute(
                "SELECT 1 FROM builder.use_case_versions WHERE use_case_id = %s"
                " AND n8n_version_id = %s AND digest = %s",
                (use_case_id, newest.n8n_version_id, newest.run_digest),
            )
        ).fetchone()
        if stored is None:
            return Refused(no_longer(CHANGED_SINCE))
        if not still_in_place(newest.described, await self._systems.held()):
            return Refused(no_longer(SYSTEM_MOVED))
        if newest.approval == "off":
            # Off at the deploy's press, so no Approver saw it. Any flip since means an Approver
            # turned it on, even if it is off again now.
            state = await self._control.state()
            if not isinstance(state, ApprovalOff):
                return Refused(no_longer(APPROVAL_ON))
            if state.last.at != newest.approval_off_at:
                return Refused(no_longer(APPROVAL_TURNED_ON))
        if newest.approval == "not_needed":
            # Nobody saw it, as it only reads and reports. Any other choice since means an Admin
            # wanted another look, or none at all, even if it is Ask by risk again now.
            state = await self._control.state()
            if not isinstance(state, AskByRisk) or state.last.at > newest.pressed_at:
                return Refused(no_longer(CHOICE_CHANGED))
        failed_at = await reached_at(conn, newest.deploy_id, "test_failed")
        if failed_at is None or self._db.clock() - failed_at > WINDOW:
            return Refused(no_longer(TOO_OLD))
        return newest


async def _open(conn: Connection, use_case_id: str) -> str | None:
    row = await (
        await conn.execute(
            "SELECT test_id FROM builder.draft_tests WHERE use_case_id = %s AND ended_at IS NULL",
            (use_case_id,),
        )
    ).fetchone()
    return None if row is None else str(row["test_id"])
