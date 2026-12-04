"""How our API starts a run of a use case's own n8n workflow, and how it asks n8n to retry one
(ENGINE-PLAN 2.3.2, 2.3.3 and 2.3.10).

Each start names a nonce our API issued for exactly one pending run. Run now sends it signed to
the workflow's Start from the Portal trigger, which n8n runs as mode webhook. A test run hands it
to n8n's run of the draft as the trigger's output, so the draft runs without being published. The
first block's call links the execution to the run by that nonce (2.3), never by the start alone.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import httpx

from platform_api.db import Database
from platform_api.orchestration.dispatch import DispatchFailure, DispatchRefused
from platform_api.orchestration.n8n import N8nApi, N8nError, RetryRefused, StillRetrying
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import StartKind, start_signature
from platform_api.orchestration.spec import N8nTarget
from platform_api.orchestration.workflow_check import pins_digest, unpinned_for_tests
from platform_api.shared import NO_START_BLOCK, N8nExecutionId, RunId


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


def _words(error: Exception) -> str:
    """n8n's own words, or only the kind of a transport error, which may name an address."""
    return str(error) if isinstance(error, N8nError) else type(error).__name__


class RunStarts(Protocol):
    """Where the orchestrator's outbox starts and retries the runs of own n8n workflows."""

    async def start(
        self, run_id: RunId, target: N8nTarget, kind: StartKind
    ) -> N8nExecutionId | None:
        """The execution of a test run, which n8n names at once. None for a start sent to the
        trigger, whose execution the first block's call names. Raises DispatchFailure when n8n
        did not take it, to be tried again with a new nonce."""
        ...

    async def retry(self, execution_id: N8nExecutionId, workflow_id: str) -> RetryRefused | None:
        """None once n8n shows a retry of the execution. Raises DispatchFailure when n8n could
        not be asked, or has not shown one yet, to be tried again."""
        ...


def would_run_for_real(blocks: list[str]) -> str:
    """Why a test run did not start: these blocks have no pinned output, so n8n would run them
    for real. The platform pins each in every version it lays out or reads back, before it is
    approved, so only an edit in n8n, or a version from before DG-PIN, leaves one with none."""
    names = ", ".join(f'"{name}"' for name in blocks)
    return (
        f"{names} would run for real in a test run, so the test run did not start. Pin the "
        "output of each in n8n."
    )


DRAFT_CHANGED = (
    "The draft changed in n8n after the platform checked it, so the test run did not start. "
    "Start it again."
)
"""A test run runs only the draft the platform checked (ADR 0045, as amended)."""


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

    async def start(
        self, run_id: RunId, target: N8nTarget, kind: StartKind
    ) -> N8nExecutionId | None:
        if kind == "test":
            return await self._run_draft(run_id, target)
        if self._secret is None:
            raise DispatchFailure("WAB_START_SECRET is not set, so no start can be signed")
        if target.webhook_id is None:
            raise DispatchRefused(NO_START_BLOCK)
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

    async def _run_draft(self, run_id: RunId, target: N8nTarget) -> N8nExecutionId:
        """The draft runs by hand, with the start item as the trigger's output (P7 Q3). It needs
        no signature: n8n never runs the trigger's own check, and our API checks the nonce."""
        async with self._db.transaction("orchestration") as uow:
            start = await CallBook().issue_start(uow, run_id, "test", target.workflow_id)
        item = {"nonce": start.nonce, "kind": "test", "workflow_id": target.workflow_id}
        try:
            draft = await self._api.draft(target.workflow_id)
            if draft is None:
                raise DispatchFailure(
                    "n8n no longer has the workflow, so the test run did not start."
                )
            if target.draft_version is not None and draft.get("versionId") != target.draft_version:
                raise DispatchFailure(DRAFT_CHANGED)
            pins = pins_digest(draft.get("pinData"))
            if target.draft_pins is not None and pins != target.draft_pins:
                raise DispatchFailure(DRAFT_CHANGED)
            if unpinned := unpinned_for_tests(draft):
                raise DispatchRefused(would_run_for_real(unpinned))
            return N8nExecutionId(await self._api.run_draft(target.workflow_id, item))
        except (N8nError, httpx.HTTPError) as error:
            raise DispatchFailure(f"n8n did not run the draft: {_words(error)}") from None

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
