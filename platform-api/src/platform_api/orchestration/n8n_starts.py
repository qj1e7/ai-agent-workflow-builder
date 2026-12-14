"""How our API starts a run of a use case's own n8n workflow, and how it asks n8n to retry one
(ENGINE-PLAN 2.3.2, 2.3.3 and 2.3.10).

Each start names a nonce our API issued for exactly one pending run. Run now sends it signed to
the workflow's Start from the Portal trigger, which n8n runs as mode webhook. A test run hands it
to n8n's run of the draft as the trigger's output, so the draft runs without being published. The
first block's call links the execution to the run by that nonce (2.3), never by the start alone,
or, when no block of ours calls, the sweep finds it by that nonce in n8n's own record. Before a
start goes to the trigger, the version n8n runs live gets the check that first call makes, and
none goes again while n8n holds an execution of the run's earlier start. Then the live check
asks the real systems whether the version's writes still fit (ADR 0067, section 5).
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from platform_api.db import Database
from platform_api.monitoring import CannotRetry
from platform_api.orchestration.dispatch import DispatchFailure, DispatchRefused
from platform_api.orchestration.live_check_run_start import RunStartChecks, StartChecked
from platform_api.orchestration.n8n import (
    DRAFT_RUN,
    N8nApi,
    N8nError,
    RetryRefused,
    StillRetrying,
)
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    N8N_BEHIND_AT_MOST,
    RanVersion,
    RanWith,
    SettingsCheck,
    StartKind,
    counted_for,
    start_signature,
    version_problem,
)
from platform_api.orchestration.spec import N8nTarget
from platform_api.orchestration.workflow_check import pins_digest, unpinned_for_tests
from platform_api.shared import (
    DRAFT_CHANGED,
    GONE_FROM_N8N,
    NO_START_BLOCK,
    N8nExecutionId,
    RunId,
    would_run_for_real,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SignedStart:
    """What the Portal's start sends to the trigger: the body, and its X-Wab-Signature."""

    body: Mapping[str, str | int]
    signature: str


async def issue_start(
    db: Database,
    secret: str,
    run_id: RunId,
    kind: StartKind,
    workflow_id: str,
    webhook_id: str,
) -> SignedStart:
    """A start for one pending run of one workflow, signed for that workflow's trigger."""
    async with db.transaction("orchestration") as uow:
        start = await CallBook().issue_start(uow, run_id, kind, workflow_id)
    expires = int(start.expires_at.timestamp())
    signature = start_signature(secret, workflow_id, webhook_id, start.nonce, kind, expires)
    return SignedStart({"nonce": start.nonce, "kind": kind, "expires": expires}, signature)


@dataclass(frozen=True)
class StartRefusal:
    """Why a start would be refused: as the start says it, which stops the run, and as a retry's
    check says it before the press, with the step to take instead."""

    said: str
    retry: CannotRetry


AT_THE_START = "so a retry would stop at the start."
NO_START = StartRefusal(
    NO_START_BLOCK,
    CannotRetry(f"The workflow has no Start from the Portal block, {AT_THE_START}"),
)
DRAFT_MOVED = StartRefusal(
    DRAFT_CHANGED,
    CannotRetry(
        f"The workflow changed in n8n after the platform checked it for this test run, "
        f"{AT_THE_START} Do a test run again, so the platform checks it as n8n holds it now.",
        "test_again",
    ),
)
DRAFT_GONE = StartRefusal(
    GONE_FROM_N8N, CannotRetry(f"n8n no longer has the workflow, {AT_THE_START}")
)


def draft_refusal(draft: Mapping[str, Any] | None, target: N8nTarget) -> StartRefusal | None:
    """Why a test run of this draft would not start: n8n no longer has it, it isn't the draft
    the platform checked, its blocks or its pins, or a block in it would run for real."""
    if draft is None:
        return DRAFT_GONE
    if target.draft_version is not None and draft.get("versionId") != target.draft_version:
        return DRAFT_MOVED
    if target.draft_pins is not None and pins_digest(draft.get("pinData")) != target.draft_pins:
        return DRAFT_MOVED
    if unpinned := unpinned_for_tests(draft):
        names = " and ".join(f"“{name}”" for name in unpinned)
        retry = (
            f"{names} would run for real in a test run, {AT_THE_START} Change it through a "
            "sandbox copy."
        )
        return StartRefusal(would_run_for_real(unpinned), CannotRetry(retry, "change"))
    return None


def _words(error: Exception) -> str:
    """n8n's own words, or only the kind of a transport error, which may name an address."""
    return str(error) if isinstance(error, N8nError) else type(error).__name__


class RunStarts(Protocol):
    """Where the orchestrator's outbox starts and retries the runs of own n8n workflows."""

    async def start(
        self, run_id: RunId, target: N8nTarget, kind: StartKind
    ) -> N8nExecutionId | None:
        """The execution of a test run, which n8n names at once. None for a start sent to the
        trigger, whose execution the first block's call names, or the sweep finds. Raises
        DispatchFailure when n8n did not take it, to be tried again with a new nonce,
        StoppedByTheCheck, sending nothing, when the version n8n runs live may not run, and
        StoppedByTheLiveCheck, sending nothing, when its writes don't pass the live check."""
        ...

    async def retry(self, execution_id: N8nExecutionId, workflow_id: str) -> RetryRefused | None:
        """None once n8n shows a retry of the execution. Raises DispatchFailure when n8n could
        not be asked, or has not shown one yet, to be tried again."""
        ...

    async def refusal(self, target: N8nTarget, kind: StartKind) -> StartRefusal | None:
        """Why a start of this kind would be refused now, by the start's own check, read before
        a retry is pressed. None when it would go, or when n8n can't be read, which the start
        itself tries again."""
        ...


class StoppedByTheCheck(DispatchRefused):
    """The version n8n runs live may not run, by the check a run's first call makes, so its start
    is never sent and the run stops as that call would stop it."""


class StoppedByTheLiveCheck(DispatchRefused):
    """A write of the version n8n runs live doesn't fit the real system now, its key was refused,
    or the system didn't answer, by the live check a run's first call makes (ADR 0067, section
    5). The start is never sent, and the run stops with the check's words."""

    def __init__(self, checked: StartChecked, live: RunStartChecks) -> None:
        assert checked.stop is not None
        super().__init__(checked.stop.words)
        self.checked = checked
        self._live = live

    async def name_the_run(self, run_id: RunId) -> None:
        """Names the stopped run on its deploy record, once it is stopped."""
        await self._live.stopped(self.checked.record, run_id)


class VersionCheck(Protocol):
    """The use case builder's version check, as a run's first call makes it."""

    async def version(
        self, n8n_workflow_id: str, version_id: str, settings: SettingsCheck
    ) -> RanVersion | None: ...


class N8nStarts:
    def __init__(
        self,
        db: Database,
        api: N8nApi,
        base_url: str,
        start_secret: str | None,
        client: httpx.AsyncClient,
    ) -> None:
        """`client` reaches the platform's n8n, so only wiring.py builds it."""
        self._db = db
        self._api = api
        self._base_url = base_url.rstrip("/")
        self._secret = start_secret
        self._client = client
        self._versions: VersionCheck | None = None
        self._live: RunStartChecks | None = None

    def check_versions_with(self, versions: VersionCheck) -> None:
        """The use case builder's side, bound once it is built (wiring.py)."""
        self._versions = versions

    def check_writes_with(self, live: RunStartChecks) -> None:
        """The live check (ADR 0067, section 5), bound once the deploy records are built
        (wiring.py). Without it, no start asks."""
        self._live = live

    async def start(
        self, run_id: RunId, target: N8nTarget, kind: StartKind
    ) -> N8nExecutionId | None:
        if kind == "test":
            return await self._run_draft(run_id, target)
        if self._secret is None:
            raise DispatchFailure("WAB_START_SECRET is not set, so no start can be signed")
        if target.webhook_id is None:
            raise DispatchRefused(NO_START.said)
        if await self._taken_before(run_id):
            return None
        await self._check_live(target.workflow_id)
        signed = await issue_start(
            self._db, self._secret, run_id, kind, target.workflow_id, target.webhook_id
        )
        url = f"{self._base_url}/webhook/{target.webhook_id}/start"
        try:
            response = await self._client.post(
                url, json=dict(signed.body), headers={"X-Wab-Signature": signed.signature}
            )
        except httpx.HTTPError as error:
            raise DispatchFailure(f"n8n did not answer the start: {_words(error)}") from None
        if response.status_code != 200:
            raise DispatchFailure(f"n8n answered the start with {response.status_code}")
        return None

    async def _taken_before(self, run_id: RunId) -> bool:
        """Whether n8n holds an execution of a start sent for the run before, whose answer was
        lost, as a retry looks for one n8n made before it asks again: a workflow whose start leads
        to no block of ours would run in full twice. The sweep links one it holds. While n8n
        cannot say, no start goes."""
        async with self._db.transaction("orchestration") as uow:
            earlier = await CallBook().unused_starts(uow, run_id)
        for start in earlier:
            since = start.issued_at - N8N_BEHIND_AT_MOST
            try:
                found = await self._api.started_by(start.workflow_id, start.nonce, since)
            except (N8nError, httpx.HTTPError) as error:
                raise DispatchFailure(
                    f"n8n did not say whether it took the earlier start: {_words(error)}"
                ) from None
            if found is not None:
                log.info(
                    "n8n took the earlier start of run %s as execution %s, so none is sent again",
                    run_id,
                    found.id,
                )
                return True
        return False

    async def _check_live(self, workflow_id: str) -> None:
        """The checks a run's first call makes, on the version n8n runs live and the settings it
        runs it with, made before the start is sent. Start from the Portal calls nothing, so a
        version whose start leads to no block of ours would otherwise run unchecked (P1). The
        version check first, then the live check of the writes of the record that makes it
        deployed, asked with no database connection held."""
        if self._versions is None:
            raise DispatchFailure("the platform can’t check yet which version n8n runs")
        try:
            live = await self._api.workflow(workflow_id)
        except (N8nError, httpx.HTTPError) as error:
            raise DispatchFailure(
                f"n8n did not say which version it runs: {_words(error)}"
            ) from None
        if live is None:
            raise DispatchRefused(GONE_FROM_N8N)
        if live.active_version_id is None:
            return  # Nothing runs live, and n8n answers the start so.
        ran_with = RanWith(live.document.get("settings"))
        version = await self._versions.version(workflow_id, live.active_version_id, ran_with)
        if (problem := version_problem(counted_for(version, test=False))) is not None:
            raise StoppedByTheCheck(problem.detail)
        deployed = None if version is None else version.deployed
        if self._live is not None and deployed is not None:
            checked = await self._live.check(deployed.record)
            if checked.stop is not None:
                raise StoppedByTheLiveCheck(checked, self._live)

    async def _run_draft(self, run_id: RunId, target: N8nTarget) -> N8nExecutionId:
        """The draft runs by hand, with the start item as the trigger's output (P7 Q3). It needs
        no signature: n8n never runs the trigger's own check, and our API checks the nonce.
        Once per test run: an execution n8n ran from an earlier start of the run, whose answer
        was lost, is the run's, and nothing is sent again."""
        if (earlier := await self._ran_before(run_id)) is not None:
            return earlier
        async with self._db.transaction("orchestration") as uow:
            start = await CallBook().issue_start(uow, run_id, "test", target.workflow_id)
        item = {"nonce": start.nonce, "kind": "test", "workflow_id": target.workflow_id}
        try:
            refused = draft_refusal(await self._api.draft(target.workflow_id), target)
            if refused is not None:
                raise DispatchRefused(refused.said)
            return N8nExecutionId(await self._api.run_draft(target.workflow_id, item))
        except (N8nError, httpx.HTTPError) as error:
            raise DispatchFailure(f"n8n did not run the draft: {_words(error)}") from None

    async def _ran_before(self, run_id: RunId) -> N8nExecutionId | None:
        """The execution n8n ran by hand from an earlier start of the run's draft run, whose
        answer was lost, so the run claims it and the draft never runs twice. It is named as
        the run's, so the ended test runs' sweep deletes it (the Fable re-check of D5, N1).
        While n8n cannot say, no start goes."""
        async with self._db.transaction("orchestration") as uow:
            earlier = await CallBook().unused_test_starts(uow, run_id)
        for start in earlier:
            since = start.issued_at - N8N_BEHIND_AT_MOST
            try:
                found = await self._api.started_by(start.workflow_id, start.nonce, since, DRAFT_RUN)
            except (N8nError, httpx.HTTPError) as error:
                raise DispatchFailure(
                    f"n8n did not say whether it ran the draft before: {_words(error)}"
                ) from None
            if found is not None:
                log.info(
                    "n8n ran the draft of run %s as execution %s from an earlier start,"
                    " so it doesn't run again",
                    run_id,
                    found.id,
                )
                return N8nExecutionId(found.id)
        return None

    async def refusal(self, target: N8nTarget, kind: StartKind) -> StartRefusal | None:
        if kind != "test":
            return NO_START if target.webhook_id is None else None
        try:
            draft = await self._api.draft(target.workflow_id)
        except N8nError, httpx.HTTPError:
            return None
        return draft_refusal(draft, target)

    async def retry(self, execution_id: N8nExecutionId, workflow_id: str) -> RetryRefused | None:
        """A retry n8n did not answer in time counts only once n8n lists it, so a refusal n8n
        gave slowly never reads as taken. A try that finds one listed already asks n8n nothing,
        so a slow retry is never sent twice."""
        try:
            if await self._retried(execution_id, workflow_id):
                return None
            answer = await self._api.retry(execution_id)
            if not isinstance(answer, StillRetrying):
                return answer
            if await self._retried(execution_id, workflow_id):
                return None
        except (N8nError, httpx.HTTPError) as error:
            raise DispatchFailure(f"n8n did not answer the retry: {_words(error)}") from None
        raise DispatchFailure("n8n did not answer the retry in time and lists no retry of it")

    async def _retried(self, execution_id: N8nExecutionId, workflow_id: str) -> bool:
        listed = await self._api.executions(workflow_id)
        return any(record.retry_of == execution_id for record in listed)

    async def close(self) -> None:
        await self._client.aclose()
