import hashlib
import hmac
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, NewType, Protocol
from urllib.parse import urlsplit

import httpx

from platform_api.orchestration.runs import Leg
from platform_api.shared import ApprovalId, N8nExecutionId, RunId


@dataclass(frozen=True)
class RetryPolicy:
    delays: tuple[timedelta, ...] = (
        timedelta(seconds=2),
        timedelta(seconds=5),
        timedelta(seconds=15),
        timedelta(seconds=30),
        timedelta(seconds=60),
    )
    operator_retry_delay: timedelta = timedelta(seconds=3)
    list_check_wait: timedelta = timedelta(seconds=2)
    """How long Home, the Workflows list and the run lists wait for the retry checks of their
    stopped runs, which ask n8n. The run's own page and the press wait for theirs."""
    tick_interval: timedelta = timedelta(seconds=5)
    lease: timedelta = timedelta(minutes=1)
    """How long a tick holds an outbox row, so another replica does not send it too. Each row's
    lease is renewed just before it is sent, and one send takes far less: every client's
    timeout is 10 seconds, and a start's live check ends within 10 seconds too. A start is sent
    in a task of its own, so its check holds no other row. A row a stopped replica held is sent
    once its lease runs out."""
    batch: int = 10
    """The most rows one tick takes, so a tick with a slow Teams does not hold many for long."""

    @property
    def tries(self) -> int:
        return len(self.delays) + 1

    @property
    def dispatch_budget(self) -> timedelta:
        return sum(self.delays, timedelta()) + self.tick_interval * self.tries


RETRY_POLICY = RetryPolicy()


@dataclass(frozen=True)
class WakePolicy:
    """A wake waits for n8n longer than other sends, so an n8n outage never loses a yes
    (ENGINE-PLAN 2.4). After a day the run is lost."""

    delays: tuple[timedelta, ...] = RETRY_POLICY.delays
    then_every: timedelta = timedelta(minutes=5)
    give_up_after: timedelta = timedelta(hours=24)

    def next_try(self, failures: int, first_at: datetime, now: datetime) -> datetime | None:
        """When to try again after this many failed tries, or None to give up."""
        if now - first_at >= self.give_up_after:
            return None
        delay = self.delays[failures - 1] if failures <= len(self.delays) else self.then_every
        return now + delay


WAKE_POLICY = WakePolicy()

type WakeDecision = Literal["yes", "no", "no_answer"]


NO_ITEMS: Final = "[]"


def passed_on(items: Sequence[Mapping[str, Any]]) -> str:
    """The items a wake passes on, as the text its mac covers."""
    return json.dumps(list(items), separators=(",", ":"), ensure_ascii=False)


def wake_mac(
    node_key: str,
    execution: N8nExecutionId,
    request: ApprovalId,
    decision: WakeDecision,
    items: str = NO_ITEMS,
) -> str:
    """The mac Ask an Approver checks: HMAC-SHA256 with WAB_NODE_KEY over the execution id, our
    request id, the decision and the SHA-256 of the items it passes on, one per line
    (n8n-node-pack/README.md). Yes passes on the items the Approvers saw, so the blocks right
    after its Yes exit get exactly those."""
    digest = hashlib.sha256(items.encode()).hexdigest()
    message = "\n".join((execution, request, decision, digest))
    return hmac.new(node_key.encode(), message.encode(), hashlib.sha256).hexdigest()


def resume_path(url: str, execution: N8nExecutionId) -> str | None:
    """The path and query of n8n's resume address for this execution, or None when the address
    is not one. Only these go to n8n, at our own address for it, so no node call can point a
    wake anywhere else."""
    parts = urlsplit(url)
    path = f"/webhook-waiting/{execution}"
    if parts.scheme not in ("http", "https") or not parts.path.endswith(path):
        return None
    return f"{path}?{parts.query}" if parts.query else path


@dataclass(frozen=True)
class HeldWait:
    """A waiting n8n execution, and the resume address it gave, sealed at rest because its
    query holds n8n's signature."""

    execution_id: N8nExecutionId
    sealed_url: str


@dataclass(frozen=True)
class Delivered:
    pass


@dataclass(frozen=True)
class Gone:
    """n8n answered 409, because something else resumed the execution or it has finished."""


type WakeAnswer = Delivered | Gone


class Waker(Protocol):
    async def wake(
        self,
        held: HeldWait,
        request_id: ApprovalId,
        decision: WakeDecision,
        items: Sequence[Mapping[str, Any]] = (),
    ) -> WakeAnswer:
        """Raises DispatchFailure when n8n did not take it, to be tried again."""
        ...


class WakeLanding(Protocol):
    async def landed(self, execution_id: N8nExecutionId) -> bool:
        """Whether n8n shows the execution running or finished."""
        ...

    async def ended_well(self, execution_id: N8nExecutionId) -> bool:
        """Whether n8n shows the execution finished with success, so it runs no further."""
        ...


class Sealer(Protocol):
    def seal(self, key: str) -> str: ...

    def open(self, sealed: str) -> str | None: ...


class DispatchFailure(Exception): ...


class DispatchRefused(DispatchFailure):
    """n8n can't take it however often it is tried, so the run stops at once and is not offered
    a retry."""


class WorkflowEngine(Protocol):
    async def start_leg(self, workflow: str, leg: Leg, run_id: RunId) -> N8nExecutionId: ...


@dataclass(frozen=True)
class AskedStep:
    """One approval step as the card says it: its label, and the names of who may decide it.
    No names means any Approver who is not a party to the run."""

    label: str
    who: tuple[str, ...] = ()


@dataclass(frozen=True)
class ApprovalNotice:
    """What the approval card shows, and nothing else, so no token or key can reach a channel.

    `actions` are the writes in one phrase each, for a sentence. `lines` are the writes one by
    one, as the approval page lists them, for the card. `link` is the approval page's path, for
    the activity log, and `open_url` the same page as an absolute address, for the card's button.
    `digest` is the proposal's digest: a bot that lets Approvers decide inside Teams sends it
    back with the decision, as the approval page does."""

    run_id: RunId
    approval_id: ApprovalId
    use_case_name: str
    actions: tuple[str, ...]
    link: str
    open_url: str
    summary: str = ""
    lines: tuple[str, ...] = ()
    digest: str = ""
    steps: tuple[AskedStep, ...] = ()
    not_deciding: tuple[str, ...] = ()
    owner_name: str = ""
    guards: tuple[str, ...] = ()
    """The steps an Ask an Approver step guards, one line each (DG-ASK)."""
    read: tuple[str, ...] = ()
    """The first few items the run brought to the step, one line each, as data."""
    read_count: int = 0
    """How many items it brought."""
    counted: str = ""
    """Why a step with a number asked, such as how many records the run holds (ADR 0070)."""


@dataclass(frozen=True)
class SetUpNotice:
    """What the card for a deploy approval shows (ADR 0061, section 3): the workflow's name and
    In short in code's own words, never a model's, who sent it, and who can't decide. No token or
    key."""

    approval_id: ApprovalId
    name: str
    in_short: str
    sent_by: str
    link: str
    open_url: str
    not_deciding: tuple[str, ...] = ()
    approvers: int = 1
    """How many Approvers it asks, one after the other."""
    approved_first: tuple[str, ...] = ()
    """Who approved it already, when it came to need one more."""


@dataclass(frozen=True)
class StopNotice:
    """What the card for a live workflow that stopped shows, in the run page's own words."""

    run_id: RunId
    name: str
    """The workflow's name."""
    what_happened: str
    what_affected: str
    next_step: str
    link: str
    open_url: str


Identity = NewType("Identity", str)
PRACTICE: Final = Identity("practice")


def identity_of(adapter: str, *parts: str) -> Identity:
    fingerprint = hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]
    return Identity(f"{adapter}:{fingerprint}")


@dataclass(frozen=True)
class MessageRef:
    channel: str
    id: str
    identity: Identity


type OutcomeVerdict = Literal[
    "approved", "declined", "cancelled", "closed", "replaced", "expired", "withdrawn", "ended"
]
"""cancelled: the workflow was deleted before an answer (ENGINE-PLAN D7). closed: an update
ended the shared run workflow the run waited in (E11). replaced: a new revision of a drafted
workflow replaced the one sent for its set-up approval. expired: nobody answered a set-up
approval in time (ADR 0024). withdrawn: the drafted workflow was discarded before an answer.
ended: the deploy a set-up approval asked about ended without going live before an answer
(ADR 0061, amended 13 Dec 2026)."""


@dataclass(frozen=True)
class ApprovalOutcome:
    verdict: OutcomeVerdict
    by: tuple[str, ...]
    use_case_name: str
    open_url: str
    approved_first: tuple[str, ...] = ()
    """On a decline, who said yes to the steps before it, in step order."""
    reason: str | None = None
    """On a decline, the reason the Approver gave, if any."""
    nothing: str = "Nothing was written."
    """What a decline left undone, in words to show."""
    after: str | None = None
    """On a yes, what happened after it when that wasn't what the yes asked for, such as a
    deploy whose test run didn't pass, so nothing went live. None otherwise."""


class ApprovalChannel(Protocol):
    """Teams, or its practice copy. An adapter raises DispatchFailure when the post fails. Its
    name and identity are read when asked, since an Admin may change the channel on Settings
    while the platform runs (ADR 0063)."""

    async def name_now(self) -> str: ...

    async def identity_now(self) -> Identity: ...

    async def announce(self, notice: ApprovalNotice) -> MessageRef: ...

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None: ...


class SetUpChannel(Protocol):
    """Where set-up approvals are posted: the same Teams channel as a run's, or its practice
    copy. An adapter raises DispatchFailure when the post fails."""

    async def identity_now(self) -> Identity: ...

    async def announce_set_up(self, notice: SetUpNotice) -> MessageRef: ...

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None: ...


_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")


def without_addresses(text: str) -> str:
    """text with every web address hidden, for a log line. A webhook's address is a secret."""
    return _ADDRESS.sub("<address hidden>", text)


class N8nWebhooks:
    def __init__(
        self,
        base_url: str,
        path_for: Callable[[str, Leg], str],
        client: httpx.AsyncClient,
    ) -> None:
        """`client` reaches the platform's n8n, so only wiring.py builds it."""
        self._base_url = base_url.rstrip("/")
        self._path_for = path_for
        self._client = client

    async def start_leg(self, workflow: str, leg: Leg, run_id: RunId) -> N8nExecutionId:
        url = f"{self._base_url}/webhook/{self._path_for(workflow, leg)}"
        try:
            response = await self._client.post(url, json={"run_id": run_id})
        except httpx.HTTPError as error:
            raise DispatchFailure(f"n8n did not answer at {url}: {error!r}") from error
        if response.status_code != 202:
            raise DispatchFailure(f"n8n answered {response.status_code} at {url}")
        try:
            execution = str(response.json()["n8n_execution_id"])
        except (ValueError, KeyError, TypeError) as error:
            raise DispatchFailure(f"n8n’s 202 carried no execution id: {error!r}") from error
        if not execution:
            raise DispatchFailure("n8n’s 202 carried an empty execution id")
        return N8nExecutionId(execution)

    async def close(self) -> None:
        await self._client.aclose()


class N8nWaker:
    """Sends a decision to the execution that waits for it. Its errors name no address, because
    the resume address carries n8n's signature."""

    def __init__(
        self,
        base_url: str,
        node_key: str,
        box: Sealer,
        client: httpx.AsyncClient,
    ) -> None:
        """`client` reaches an n8n, so only wiring.py and the simulation gateway build it."""
        self._base_url = base_url.rstrip("/")
        self._node_key = node_key
        self._box = box
        self._client = client

    async def wake(
        self,
        held: HeldWait,
        request_id: ApprovalId,
        decision: WakeDecision,
        items: Sequence[Mapping[str, Any]] = (),
    ) -> WakeAnswer:
        url = self._box.open(held.sealed_url)
        path = None if url is None else resume_path(url, held.execution_id)
        if path is None:
            raise DispatchFailure("the resume address could not be opened")
        text = passed_on(items)
        mac = wake_mac(self._node_key, held.execution_id, request_id, decision, text)
        body = {
            "execution_id": held.execution_id,
            "request_id": request_id,
            "decision": decision,
            "items": text,
            "mac": mac,
        }
        try:
            response = await self._client.post(f"{self._base_url}{path}", json=body)
        except httpx.HTTPError as error:
            raise DispatchFailure(f"n8n did not answer the wake ({type(error).__name__})") from None
        if response.status_code == 409:
            return Gone()
        if not 200 <= response.status_code < 300:
            raise DispatchFailure(f"n8n answered the wake with {response.status_code}")
        return Delivered()

    async def close(self) -> None:
        await self._client.aclose()
