"""n8n's two APIs. The owner and API key calls, and five others below, use n8n's internal `/rest`
API with a login cookie, so the pinned n8n version matters. Everything else goes through the
public `/api/v1` API with the key.

N8nClient is bootstrap's, synchronous. N8nApi is the platform's own while it runs.
"""

import asyncio
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Final, Literal, Protocol, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

from platform_api.db import Database
from platform_api.orchestration.block_sources import own_error
from platform_api.orchestration.missing_fields import MissingField, missing_fields
from platform_api.orchestration.n8n_calls import (
    Ended,
    ExecutionFacts,
    FailedExecution,
    Finished,
    PlatformWorkflow,
    Publisher,
    StartedExecution,
    StillRunning,
    TryLater,
)
from platform_api.orchestration.platform_keys import named_as_n8n_holds_them
from platform_api.orchestration.recorded_samples import RecordedSamples, Sample, record_run
from platform_api.orchestration.workflow_check import (
    ERROR_WORKFLOW,
    may_have_read,
    pin_for_tests,
    skipped_in_tests,
)
from platform_api.request_cause import OutsideClient
from platform_api.settings import N8nOwner
from platform_api.shared import N8nExecutionId, UserId

log = logging.getLogger(__name__)

API_KEY_SCOPES = (
    "workflow:create",
    "workflow:read",
    "workflow:update",
    "workflow:delete",
    "workflow:list",
    "workflow:activate",
    "workflow:deactivate",
    "execution:read",
    "execution:list",
    "credential:create",
    "credential:list",
    "credential:read",
    "credential:delete",
)
_OWNER_EXISTS = "Instance owner already setup"
# n8n 2.42.6 limits /rest/login to 5 tries a minute per email and 1000 per 5 minutes per address,
# and answers 429 with Retry-After in seconds. Anyone who can reach n8n can use up those tries,
# so the sign-in waits them out, up to this long in all.
LOGIN_RATE_LIMIT_WAIT = 180.0
_RETRY_AFTER_DEFAULT = 10.0


class N8nError(Exception):
    def __init__(self, message: str = "", status: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        """n8n's HTTP answer, when it gave one. A log names this, never n8n's words, which may
        echo what was sent."""


class NotKeptAsSent(N8nError):
    """n8n created the workflow but holds something other than what was sent, so it was removed
    again. Sending the same document again would end the same way."""


class OwnerOutcome(Enum):
    CREATED = "created"
    SIGNED_IN = "signed in"


@dataclass(frozen=True)
class UpsertedWorkflow:
    id: str
    created: bool


N8N_UNREADABLE = TryLater("n8n cannot be read just now.")
OWNS = "workflow:owner"
"""The role n8n gives the project a workflow belongs to."""


@dataclass(frozen=True)
class WorkflowRecord:
    id: str
    name: str
    active: bool
    document: dict[str, Any]

    @property
    def project(self) -> str | None:
        return home_project(self.document)


def home_project(workflow: Mapping[str, Any]) -> str | None:
    """The project a workflow belongs to, as n8n's public API lists who it is shared with."""
    shared = workflow.get("shared")
    entries = cast(list[object], shared) if isinstance(shared, list) else []
    owners = [
        str(cast(dict[str, Any], e).get("projectId"))
        for e in entries
        if isinstance(e, dict) and cast(dict[str, Any], e).get("role") == OWNS
    ]
    return owners[0] if len(owners) == 1 else None


class N8nClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 30,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._api_key: str | None = None
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def wait_healthy(self, timeout: float = 120) -> None:
        """n8n's /healthz answers 200 before and while its database is unreachable, and its
        /rest routes then answer 503, so readiness is the check that matters."""
        self._until(
            lambda: self._http.get("/healthz/readiness").status_code == 200,
            timeout,
            f"n8n at {self._http.base_url} did not become ready",
        )

    def _until(self, ready: Callable[[], bool], timeout: float, failure: str) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if ready():
                    return
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                raise N8nError(failure)
            self._sleep(1)

    def ensure_owner(self, email: str, password: str, timeout: float = 60) -> OwnerOutcome:
        body = {
            "email": email,
            "firstName": "Platform",
            "lastName": "Bootstrap",
            "password": password,
        }
        response = self._http.post("/rest/owner/setup", json=body)
        if response.status_code == 503:
            self._until(
                lambda: self._http.get("/healthz/readiness").status_code == 200,
                timeout,
                "n8n lost its database and did not get it back",
            )
            response = self._http.post("/rest/owner/setup", json=body)
        if response.status_code == 200:
            outcome = OwnerOutcome.CREATED
        elif response.status_code == 400 and _OWNER_EXISTS in response.text:
            outcome = OwnerOutcome.SIGNED_IN
        else:
            raise N8nError(f"owner setup failed: {_short(response)}")
        self._login(email, password)
        return outcome

    def _login(self, email: str, password: str, wait_limit: float = LOGIN_RATE_LIMIT_WAIT) -> None:
        waited = 0.0
        while True:
            response = self._http.post(
                "/rest/login", json={"emailOrLdapLoginId": email, "password": password}
            )
            if response.status_code != 429 or waited >= wait_limit:
                break
            delay = min(_retry_after(response), wait_limit - waited)
            self._sleep(delay)
            waited += delay
        if response.status_code == 429:
            raise N8nError(
                f"could not sign in as {email}: n8n’s sign-in was still rate limited after "
                f"{waited:.0f}s"
            )
        if response.status_code != 200:
            raise N8nError(f"could not sign in as {email}: HTTP {response.status_code}")

    def node_types(self, tries: int = 10) -> set[str]:
        """The node types n8n loaded, as its /types/nodes.json lists them to the signed-in owner.
        Soon after a start the file can come back cut short (pack smoke), so a body that does not
        parse is read again."""
        for _ in range(tries - 1):
            response = self._http.get("/types/nodes.json")
            if response.status_code != 200:
                raise N8nError(f"GET /types/nodes.json failed: {_short(response)}")
            try:
                return _type_names(response.json())
            except ValueError:
                self._sleep(3)
        return _type_names(self._http.get("/types/nodes.json").raise_for_status().json())

    def settings(self) -> dict[str, Any]:
        """/rest: what n8n's own settings page shows the signed-in owner, such as its version
        and the guards it can show (ADR 0051)."""
        return cast(dict[str, Any], self._rest("GET", "/rest/settings")["data"])

    def run_by_hand(self, body: dict[str, Any], node: str, timeout: float = 120) -> HandRun:
        """/rest: saves this workflow, runs it by hand up to `node` as n8n's editor does, and
        reads the run once a second, `timeout` times at most, until it ends. Whatever n8n saved
        is deleted again."""
        response = self._send("POST", "/workflows", json=body)
        if response.status_code == 400:
            return HandRun(started=False)
        workflow_id = str(_ok(response)["id"])
        try:
            started = self._http.post(
                f"/rest/workflows/{workflow_id}/run",
                json={"destinationNode": {"nodeName": node, "mode": "inclusive"}},
            )
            if started.status_code != 200:
                return HandRun(started=False)
            execution_id = str(started.json()["data"]["executionId"])
            for _ in range(int(timeout)):
                execution = self._public(
                    "GET", f"/executions/{execution_id}", params={"includeData": "true"}
                )
                status = str(execution.get("status") or "")
                if status not in ("new", "running", "waiting", ""):
                    return HandRun(
                        True, status, _first_item(execution, node), _first_error(execution, node)
                    )
                self._sleep(1)
            return HandRun(True)
        finally:
            self.delete_workflow(workflow_id)

    def remove_api_keys(self, label: str) -> int:
        listed = self._rest("GET", "/rest/api-keys")
        stale = [item for item in listed["data"]["items"] if item["label"] == label]
        for item in stale:
            self._rest("DELETE", f"/rest/api-keys/{item['id']}")
        return len(stale)

    def fresh_api_key(self, label: str) -> int:
        removed = self.remove_api_keys(label)
        created = self._rest(
            "POST",
            "/rest/api-keys",
            json={"label": label, "expiresAt": None, "scopes": list(API_KEY_SCOPES)},
        )
        self._api_key = str(created["data"]["rawApiKey"])
        return removed

    def create_header_credential(self, name: str, header: str, value: str) -> str:
        created = self._public(
            "POST",
            "/credentials",
            json={"name": name, "type": "httpHeaderAuth", "data": {"name": header, "value": value}},
        )
        return str(created["id"])

    def credentials_named(self, name: str) -> list[str]:
        listed = self._public("GET", "/credentials")
        return [str(item["id"]) for item in listed["data"] if item["name"] == name]

    def delete_credential(self, credential_id: str) -> None:
        self._public("DELETE", f"/credentials/{credential_id}")

    def platform_project(self) -> str:
        """/rest: the owner's own project, where the platform keeps its workflows. No staff
        account can reach it."""
        return str(self._rest("GET", "/rest/projects/personal")["data"]["id"])

    def workflows_named(self, name: str) -> list[WorkflowRecord]:
        """In every project the owner sees, a member's included."""
        listed = self._public("GET", "/workflows", params={"name": name})
        return [_record(item) for item in listed["data"] if item["name"] == name]

    def workflow(self, workflow_id: str) -> WorkflowRecord | None:
        response = self._send("GET", f"/workflows/{workflow_id}")
        return None if response.status_code == 404 else _record(_ok(response))

    def save_workflow(self, body: dict[str, Any], workflow_id: str | None) -> UpsertedWorkflow:
        """Creates the workflow in the owner's own project when `workflow_id` is None, else
        updates that one. An update never deactivates, because P4 saw webhooks answer 404 during
        a deactivate and activate cycle, while a PUT on an active workflow had no gap."""
        if workflow_id is None:
            created = self._public("POST", "/workflows", json=body)
            workflow_id = str(created["id"])
            self._public("POST", f"/workflows/{workflow_id}/activate")
            return UpsertedWorkflow(workflow_id, created=True)
        self._public("PUT", f"/workflows/{workflow_id}", json=body)
        if not self.read_back(workflow_id).active:
            self._public("POST", f"/workflows/{workflow_id}/activate")
        return UpsertedWorkflow(workflow_id, created=False)

    def holds(self, workflow_id: str) -> bool:
        """Whether n8n has this workflow. An answer that is neither yes nor no raises."""
        response = self._send("GET", f"/workflows/{workflow_id}")
        if response.status_code == 404:
            return False
        _ok(response)
        return True

    def read_back(self, workflow_id: str) -> WorkflowRecord:
        return _record(self._public("GET", f"/workflows/{workflow_id}"))

    def delete_workflow(self, workflow_id: str, timeout: float = 30) -> None:
        """n8n refuses to delete a published workflow, and finishes an unpublish in the
        background, so the delete answers 409 until that is done."""
        self._public("POST", f"/workflows/{workflow_id}/deactivate")
        deadline = time.monotonic() + timeout
        while True:
            response = self._send("DELETE", f"/workflows/{workflow_id}")
            if response.status_code != 409 or time.monotonic() > deadline:
                _ok(response)
                return
            self._sleep(1)

    def _rest(self, method: str, path: str, json: Any | None = None) -> dict[str, Any]:
        response = self._http.request(method, path, json=json)
        if response.status_code != 200:
            raise N8nError(f"{method} {path} failed: {_short(response)}")
        return response.json()

    def _public(
        self,
        method: str,
        path: str,
        json: Any | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return _ok(self._send(method, path, json, params))

    def _send(
        self,
        method: str,
        path: str,
        json: Any | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        if self._api_key is None:
            raise N8nError("no API key yet, call fresh_api_key first")
        return self._http.request(
            method,
            f"/api/v1{path}",
            json=json,
            params=params,
            headers={"X-N8N-API-KEY": self._api_key},
        )


@dataclass(frozen=True)
class HandRun:
    """A run by hand: whether n8n started it, how it ended, or None while it hadn't, the first
    item the block it ran up to gave, and that block's error."""

    started: bool
    status: str | None = None
    output: Mapping[str, Any] | None = None
    error: str | None = None


def _first_item(execution: Mapping[str, Any], node: str) -> Mapping[str, Any] | None:
    try:
        runs = execution["data"]["resultData"]["runData"][node]
        return cast(Mapping[str, Any], runs[0]["data"]["main"][0][0]["json"])
    except KeyError, IndexError, TypeError:
        return None


def _first_error(execution: Mapping[str, Any], node: str) -> str | None:
    """The block's own error, or the run's when the block has none."""
    try:
        result = execution["data"]["resultData"]
    except KeyError, TypeError:
        return None
    for path in (("runData", node, 0, "error", "message"), ("error", "message")):
        found: Any = result
        try:
            for step in path:
                found = found[step]
        except KeyError, IndexError, TypeError:
            continue
        if isinstance(found, str):
            return found
    return None


def _type_names(listed: object) -> set[str]:
    if not isinstance(listed, list):
        raise N8nError("n8n’s /types/nodes.json is not a list of node types")
    return {
        str(cast(dict[str, Any], t).get("name"))
        for t in cast(list[object], listed)
        if isinstance(t, dict)
    }


def _ok(response: httpx.Response) -> dict[str, Any]:
    if response.status_code != 200:
        raise N8nError(
            f"{response.request.method} {response.request.url.path} failed: {_short(response)}"
        )
    return response.json()


def _record(item: dict[str, Any]) -> WorkflowRecord:
    return WorkflowRecord(str(item["id"]), str(item["name"]), bool(item["active"]), item)


def _retry_after(response: httpx.Response) -> float:
    """Seconds from a Retry-After header, at least one. n8n sends whole seconds, so anything
    else, such as an HTTP date, gets the default."""
    value = response.headers.get("Retry-After", "").strip()
    if not value.isdigit():
        return _RETRY_AFTER_DEFAULT
    return max(float(value), 1.0)


def _short(response: httpx.Response) -> str:
    return f"HTTP {response.status_code} {response.text[:200]}"


# The platform's own calls to n8n while it runs (ENGINE-PLAN 2.1), as the owner: the public API
# with a key the platform makes for itself, and n8n's internal /rest API with the owner's
# sign-in for the five things the public API lacks. Each /rest call is one method below and one
# line in docs/evidence/prototypes/p7-n8n-engine-facts, so a version bump has a short checklist.

PLATFORM_API_KEY_LABEL = "platform-api"
"""Each key platform-api makes is labelled with this, a space and an id of its own, since n8n
2.42.6 refuses a second key with a label its user already holds. A key is the platform's only
when the owner account holds it and its label is this alone, as before 25 Nov 2026, or this and
a space."""
NAME_TAKEN = "There is already an entry with this name"
PLATFORM_API_SCOPES = (
    "workflow:create",
    "workflow:read",
    "workflow:update",
    "workflow:delete",
    "workflow:move",
    "workflow:activate",
    "workflow:deactivate",
    "workflow:list",
    "execution:read",
    "execution:list",
    "execution:retry",
    "execution:stop",
    "execution:delete",
    "user:create",
    "user:read",
    "user:delete",
    "credential:create",
    "credential:read",
    "credential:update",
    "credential:delete",
    "credential:list",
)
"""Only what the platform's calls need, as n8n 2.42.6's public controllers check them: read covers
history and versions, activate covers publish, move covers transfer, list covers a project's
workflows (E15), and the retry of an execution has a scope of its own, as its stop has. The
platform stops only an execution it refused, which no block of ours would end, and the simulation
gateway a run still going before its copy is deleted. It deletes only an ended test run's
execution, once it kept n8n's record of it, so n8n has no Retry to press (ADR 0061, amended 6 Dec
2026, B1). The user scopes make and
end people's accounts in the sandbox n8n (ADR 0058, point 7). The credential scopes make the
platform's own keys, test them, and remove every key the platform did not make (ADR 0045). A key
is never changed or moved: one that must change is deleted and made anew. The one exception is a
key that holds only a lent token, which `replace_lent_token` alone changes (ADR 0071). n8n can't
limit credential:update to such keys."""
KEY_LIFETIME = timedelta(days=3)
"""A key that leaks stops working within days. When n8n refuses it, the platform makes another."""
STALE_KEY_AGE = timedelta(days=1)
KEY_RENEW_AGE = STALE_KEY_AGE / 2
"""A process makes a new key once its own is this old, so a key older than STALE_KEY_AGE is no
live process's."""
START_TYPE = "CUSTOM.wabStartFromPortal"
START_NAME = "Start from the Portal"
VOUCHED = frozenset({"running", "waiting"})
"""The only execution statuses whose node calls our API takes: n8n says the execution is live."""
ENDED = frozenset({"success", "error", "crashed", "canceled"})
"""The statuses of an execution n8n will run no further."""
ENDED_KEPT = 1024
"""How many ended executions a process keeps the failure of: the ones it read last."""
LANDED = frozenset({"running", "success", "error"})
"""A wake that met a 409 after an earlier try still landed when n8n shows the execution running
or finished: the earlier try resumed it, and only its answer was lost."""
WAIT_WITHOUT_LIMIT = datetime(3000, 1, 1, tzinfo=UTC)
"""When n8n wakes an execution that waits with no time limit, as our Ask an Approver does
(n8n-node-pack/src/nodes/AskForYes.node.ts)."""
DOCUMENT_KEYS = ("name", "nodes", "connections", "settings")
"""What the public API's PUT takes, and so what the platform keeps of each version."""
PUBLISH_WAIT_SECONDS = 20.0
RETRY_WAIT_SECONDS = 30.0
"""How long the platform waits on n8n's retry, which answers only when the retry stops (P7 Q5).
No answer by then means n8n took the retry and is running it. It stays under the outbox lease."""


@dataclass(frozen=True)
class N8nWorkflow:
    id: str
    version_id: str
    """The draft's version."""
    active_version_id: str | None
    """The published version, or None while nothing is published."""
    document: dict[str, Any]
    pins: dict[str, Any] | None = None
    """The draft's pinned output by block, which n8n uses in place of running a block only in a
    run by hand. Kept apart from the document, as the versions n8n keeps have none."""


@dataclass(frozen=True)
class ListedWorkflow:
    """A workflow as n8n lists the ones a project holds."""

    workflow: N8nWorkflow
    live: dict[str, Any] | None
    """The version n8n runs, as it runs it: its blocks and edges with the workflow's settings.
    None while nothing is published."""


@dataclass(frozen=True)
class TriggerStatus:
    node_id: str
    status: str
    error: str | None


@dataclass(frozen=True)
class PublicationStatus:
    status: str
    live_version_id: str | None
    triggers: tuple[TriggerStatus, ...]

    @property
    def published(self) -> bool:
        """Every trigger is live, Ask for a yes's resume webhook included (P7 Q19)."""
        return self.status == "published" and all(t.status == "activated" for t in self.triggers)


@dataclass(frozen=True)
class PublishEvent:
    version_id: str
    event: str
    """activated or deactivated."""
    user_id: str | None
    """None once n8n deleted the account that published it."""
    at: str


def publisher_of(
    version_id: str,
    published_in: Literal["portal", "n8n"],
    portal_actor: UserId | None,
    timeline: Sequence[PublishEvent],
    people: Mapping[str, UserId],
) -> Publisher | None:
    """Who published a version (D5), never guessed. A Portal publish is the Portal person who
    acted, never the owner account n8n's timeline names. A publish made in n8n is the n8n user
    who last activated that version, matched by the n8n user id stored for each person (`people`),
    never by email or name. Nobody matched is Publisher(None), and a run of that version stops at
    its first call until an Operator matches the person. None when the timeline holds no publish
    of the version yet."""
    if published_in == "portal":
        return None if portal_actor is None else Publisher(portal_actor)
    activated = [e for e in timeline if e.version_id == version_id and e.event == "activated"]
    if not activated:
        return None
    last = max(enumerate(activated), key=lambda pair: (pair[1].at, pair[0]))[1]
    return Publisher(None if last.user_id is None else people.get(last.user_id))


@dataclass(frozen=True)
class HistoryEntry:
    version_id: str
    authors: str
    """A display name such as "Alice Tester", never an id (P7 Q4): a hint, never a party."""
    created_at: str


@dataclass(frozen=True)
class N8nCredential:
    """A key in n8n's credential store, as the owner sees every one. Never its secret."""

    id: str
    name: str
    kind: str
    """n8n's credential type, such as slackApi."""
    created_at: datetime
    updated_at: datetime
    project: str | None
    """The project that owns it."""


@dataclass(frozen=True)
class LentToken:
    """All n8n gets for a system that signs in (ADR 0071, section 1): an access token that ends
    within the hour, the one host it may be sent to, and when it ends. It has no place for a
    refresh token or a secret."""

    access: str = field(repr=False)
    ends_at: datetime
    host: str

    @property
    def data(self) -> dict[str, Any]:
        """The key's whole data. With no refresh token and no sign-in app, n8n can't ask for a
        token of its own. Without `n8n_expires_at`, n8n's Confluence block takes a missing page
        for an ended token."""
        return {
            "oauthTokenData": {
                "access_token": self.access,
                "token_type": "Bearer",
                "n8n_expires_at": str(int(self.ends_at.timestamp() * 1000)),
            },
            "allowedHttpRequestDomains": "domains",
            "allowedDomains": self.host,
        }


@dataclass(frozen=True)
class N8nProject:
    id: str
    type: str
    name: str
    creator_id: str | None = None
    """For a personal project, the n8n user whose own space it is."""


@dataclass(frozen=True)
class Invited:
    """An account n8n made, and the link where its person sets their password. The link is a
    secret until it is used, so it is never logged."""

    user_id: str
    link: str = field(repr=False)


@dataclass(frozen=True)
class N8nUser:
    id: str
    pending: bool
    """Invited, with no password set yet."""
    email: str | None = None
    """The email n8n holds for the account now, which its member can change in their profile."""


@dataclass(frozen=True)
class ExecutionRecord:
    id: str
    workflow_id: str
    status: str
    mode: str
    retry_of: str | None
    version_id: str | None
    start_nonce: str | None
    failed_node: str | None = None
    """The block whose error ended the execution, or the last block n8n ran."""
    error: str | None = None
    """n8n's error text, when the execution ended in an error."""
    ran: Mapping[str, str] = field(default_factory=dict[str, str])
    """Each block n8n ran, with the status of its last try, such as success or error. Read
    only with the execution's data."""
    failed_block: Mapping[str, Any] | None = None
    """The block whose error ended the execution, as the execution ran it: its type, parameters
    and retry settings. Read only with the execution's data."""
    nodes: Mapping[str, NodeRun] = field(default_factory=dict[str, "NodeRun"])
    """Each block's tries, from the run data, also those of a block that went on past its
    failure. Read only with the execution's data."""
    settings: Mapping[str, JsonValue] | None = None
    """The settings it runs with, from its workflowData. Read only with the execution's data."""
    running: str | None = None
    """The block n8n runs now, or for an ended execution would run next, the head of the
    execution stack it saved. Read only with the execution's data."""
    workflow: Mapping[str, JsonValue] | None = None
    """The workflow the execution ran, from its workflowData. Read only with the execution's
    data."""
    wait_till: datetime | None = None
    """When n8n wakes the execution by itself, while it waits."""
    failed_with: Mapping[str, Any] | None = None
    """n8n's error that ended the execution, as its record holds it. Read only with the
    execution's data."""
    started_at: datetime | None = None
    """When n8n started it, by n8n's clock."""
    missing: tuple[MissingField, ...] = ()
    """The fields its blocks named that their data didn't have, the block that runs now
    included. Read only with the execution's data, from n8n's own record, never from the copy
    the platform kept, which holds no data."""


@dataclass(frozen=True)
class NodeError:
    """One error a block's try holds, and the HTTP status it came with, if any: then an answer
    came from where the block called."""

    text: str
    answer: str | None = None


@dataclass(frozen=True)
class NodeRun:
    """One block's tries, as n8n's run data holds them."""

    status: str | None
    """The status of its last try, such as success or error."""
    errors: tuple[NodeError, ...] = ()
    """Every error its tries hold: their own, and each one an item it passed on carries, as a
    block with continueOnFail or onError passes its error on. An item's error came with no
    answer the record keeps."""
    worked: bool = False
    """Whether any of its tries ended well, as a block in a loop may before its last one fails."""


NO_REFRESH_TOKEN: Final = "no refresh token is available"
"""n8n 2.42.6's words when a system answers 401 to a key that holds only a lent token: "OAuth
access token expired and no refresh token is available"."""


def _http_status(code: object) -> str | None:
    """An HTTP status, only when n8n's httpCode is a three-digit number. n8n puts a Node error
    code there too, such as ECONNREFUSED, when nothing answered, and that is no answer."""
    if isinstance(code, bool) or not isinstance(code, str | int):
        return None
    text = str(code)
    return text if len(text) == 3 and text.isascii() and text.isdigit() else None


def node_runs(run_data: object) -> dict[str, NodeRun]:
    """Each block's tries from n8n's `resultData.runData`."""
    runs: dict[str, NodeRun] = {}
    for name, tries in _fields(run_data).items():
        listed = [_fields(t) for t in cast(list[object], tries)] if isinstance(tries, list) else []
        status = listed[-1].get("executionStatus") if listed else None
        errors: list[NodeError] = []
        for given in listed:
            failed = _fields(given.get("error"))
            answer = _http_status(failed.get("httpCode"))
            for key in ("message", "description"):
                if isinstance(said := failed.get(key), str) and said.strip():
                    errors.append(NodeError(said, answer))
            for output in cast(list[object], _at(given, "data", "main") or []):
                for item in cast(list[object], output) if isinstance(output, list) else []:
                    said = _at(item, "json", "error")
                    if not isinstance(said, str):
                        said = _fields(said).get("message")
                    if isinstance(said, str) and said.strip():
                        errors.append(NodeError(said))
        kept = tuple(dict.fromkeys(errors))
        worked = any(given.get("executionStatus") == "success" for given in listed)
        runs[name] = NodeRun(status if isinstance(status, str) else None, kept, worked)
    return runs


@dataclass(frozen=True)
class Written:
    version_id: str
    document: dict[str, Any]


@dataclass(frozen=True)
class StillRetrying:
    """n8n had not answered the retry when the wait ran out: it may be running it, or may yet
    refuse it."""


@dataclass(frozen=True)
class RetryRefused:
    """n8n would not retry the execution, in its own words: it succeeded, a retry of it already
    did, or n8n no longer holds it."""

    detail: str


@dataclass(frozen=True)
class ChangedInN8n:
    """Someone changed the workflow in n8n while the platform wrote it, so the platform's change
    did not land, or was not published. The Portal says "Changed again since, in n8n."."""


@dataclass(frozen=True)
class Expected:
    """What the platform last saw of a workflow in n8n: its draft, and the version live, None
    while nothing is."""

    draft: str
    live: str | None


@dataclass(frozen=True)
class PutBack:
    version_id: str
    """The version that is in use now, live or, for a workflow that is off, ready to publish."""
    document: dict[str, Any]
    draft: str
    """n8n's draft after it. Publishing a version n8n holds leaves the draft where it was."""


class _Data(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _WorkflowOut(_Data):
    id: str
    version_id: str = Field(alias="versionId")
    active_version_id: str | None = Field(default=None, alias="activeVersionId")
    name: str
    nodes: list[dict[str, JsonValue]]
    connections: dict[str, JsonValue]
    settings: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    pin_data: dict[str, JsonValue] | None = Field(default=None, alias="pinData")


class _LiveVersion(_Data):
    version_id: str = Field(alias="versionId")
    nodes: list[dict[str, JsonValue]]
    connections: dict[str, JsonValue]


class _ListedOut(_WorkflowOut):
    is_archived: bool = Field(default=False, alias="isArchived")
    active_version: _LiveVersion | None = Field(default=None, alias="activeVersion")


class _Listing(_Data):
    data: list[_ListedOut]
    next_cursor: str | None = Field(default=None, alias="nextCursor")


class _RestWorkflow(_Data):
    version_id: str = Field(alias="versionId")
    checksum: str


class _Trigger(_Data):
    node_id: str = Field(alias="nodeId")
    status: str
    error_message: str | None = Field(default=None, alias="errorMessage")


class _Publication(_Data):
    status: str
    live_version_id: str | None = Field(default=None, alias="liveVersionId")
    triggers: list[_Trigger] = Field(default_factory=list[_Trigger])


class _User(_Data):
    id: str


class _SignedIn(_Data):
    data: _User | None = None


class _TimelineEntry(_Data):
    version_id: str = Field(alias="versionId")
    event: str
    user: _User | None = None
    created_at: str = Field(default="", alias="createdAt")


class _HistoryOut(_Data):
    version_id: str = Field(alias="versionId")
    authors: str = ""
    created_at: str = Field(default="", alias="createdAt")


class _ProjectOut(_Data):
    id: str
    type: str
    name: str = ""
    creator_id: str | None = Field(default=None, alias="creatorId")


class _InvitedUser(_Data):
    id: str
    invite_accept_url: str | None = Field(default=None, alias="inviteAcceptUrl")


class _Invitation(_Data):
    user: _InvitedUser | None = None
    error: str = ""


class _UserOut(_Data):
    id: str
    is_pending: bool = Field(alias="isPending")
    email: str | None = None


class _ExecutionOut(_Data):
    id: str | int
    workflow_id: str | int = Field(alias="workflowId")
    status: str
    mode: str
    retry_of: str | int | None = Field(default=None, alias="retryOf")
    workflow_version_id: str | None = Field(default=None, alias="workflowVersionId")
    data: dict[str, JsonValue] | None = None
    workflow_data: dict[str, JsonValue] | None = Field(default=None, alias="workflowData")
    wait_till: datetime | None = Field(default=None, alias="waitTill")
    started_at: datetime | None = Field(default=None, alias="startedAt")


class _KeyOwner(_Data):
    email: str


class _ListedKey(_Data):
    id: str
    label: str
    created_at: str = Field(alias="createdAt")
    owner: _KeyOwner


class _KeyList(_Data):
    items: list[_ListedKey]


class _Page[T](_Data):
    data: list[T]


class _Sharing(_Data):
    id: str
    role: str


class _CredentialOut(_Data):
    id: str
    name: str
    type: str
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    shared: list[_Sharing] = Field(default_factory=list[_Sharing])


class _CredentialPage(_Data):
    data: list[_CredentialOut]
    next_cursor: str | None = Field(default=None, alias="nextCursor")


class _CredentialTest(_Data):
    status: str
    message: str = ""


class _Rest[T](_Data):
    data: T


def _parse[T](model: type[T], response: httpx.Response) -> T:
    try:
        return TypeAdapter(model).validate_python(response.json())
    except ValidationError, ValueError:
        raise N8nError(
            f"{response.request.method} {response.request.url.path} answered in a shape the "
            "platform does not know"
        ) from None


def _credential(out: _CredentialOut) -> N8nCredential:
    owners = [s.id for s in out.shared if s.role == "credential:owner"]
    return N8nCredential(
        out.id,
        out.name,
        out.type,
        out.created_at,
        out.updated_at,
        owners[0] if owners else None,
    )


def _name_taken(response: httpx.Response) -> bool:
    return response.status_code != 200 and NAME_TAKEN in response.text


def _expect(response: httpx.Response, *ok: int) -> httpx.Response:
    if response.status_code not in (ok or (200,)):
        raise N8nError(
            f"{response.request.method} {response.request.url.path} failed: {_short(response)}",
            response.status_code,
        )
    return response


def document_of(workflow: Mapping[str, Any]) -> dict[str, Any]:
    return {key: workflow[key] for key in DOCUMENT_KEYS if key in workflow}


def same_as_sent(sent: Mapping[str, Any], saved: Mapping[str, Any]) -> bool:
    """Whether n8n holds what was sent: the same blocks with every field that was sent, the same
    edges and the same settings. Fields n8n adds of its own are not compared."""
    if sent.get("name") != saved.get("name"):
        return False
    if sent.get("connections") != saved.get("connections"):
        return False
    held = _fields(saved.get("settings"))
    if any(held.get(key) != value for key, value in _fields(sent.get("settings")).items()):
        return False
    saved_nodes = {str(node.get("name")): node for node in _nodes(saved)}
    sent_nodes = _nodes(sent)
    if set(saved_nodes) != {str(node.get("name")) for node in sent_nodes}:
        return False
    return all(
        saved_nodes[str(node.get("name"))].get(key) == value
        for node in sent_nodes
        for key, value in node.items()
    )


def _fields(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _nodes(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    nodes = document.get("nodes")
    if not isinstance(nodes, list):
        return []
    return [_fields(node) for node in cast(list[object], nodes)]


def _start_nonce(execution: _ExecutionOut) -> str | None:
    """The nonce in the Start from the Portal item, when the execution has one. n8n saves it
    mid-run because every layout sets saveExecutionProgress (P7 Q15)."""
    starts = [
        str(node.get("name"))
        for node in _nodes(execution.workflow_data or {})
        if node.get("type") == START_TYPE
    ]
    for name in starts or [START_NAME]:
        path = ("resultData", "runData", name, 0, "data", "main", 0, 0, "json", "nonce")
        nonce = _at(execution.data, *path)
        if isinstance(nonce, str):
            return nonce
    return None


def start_nonce_of(held: Mapping[str, Any]) -> str | None:
    """The nonce in the Start from the Portal item of n8n's whole record of an execution, as
    `_start_nonce` reads it from a parsed one."""
    starts = [
        str(node.get("name"))
        for node in _nodes(_fields(held.get("workflowData")))
        if node.get("type") == START_TYPE
    ]
    for name in starts or [START_NAME]:
        path = ("resultData", "runData", name, 0, "data", "main", 0, 0, "json", "nonce")
        nonce = _at(held.get("data"), *path)
        if isinstance(nonce, str):
            return nonce
    return None


def _at(value: object, *path: str | int) -> object:
    for step in path:
        if isinstance(step, str):
            value = _fields(value).get(step)
        else:
            items = cast(list[object], value) if isinstance(value, list) else []
            value = items[step] if step < len(items) else None
    return value


class KeptRecords(Protocol):
    async def kept(self, execution_id: str) -> Mapping[str, Any] | None:
        """n8n's record of an execution the platform deleted, as n8n sent it, or None."""
        ...


KEPT_EXECUTION_KEYS = (
    "id",
    "workflowId",
    "status",
    "mode",
    "retryOf",
    "workflowVersionId",
    "waitTill",
    "startedAt",
    "stoppedAt",
    "data",
    "workflowData",
)
_KEPT_TRY = ("executionStatus", "startTime", "executionTime")
_KEPT_ERROR = ("name", "message", "description", "httpCode")


def kept_form(held: Mapping[str, Any]) -> dict[str, Any]:
    """What the platform keeps of an ended test run's execution before n8n deletes it (ADR 0061,
    amended 6 Dec 2026, B1), in n8n's own shape so `held_record` reads it as n8n's: the
    execution's ids, status, mode, times and version; each block's tries with their status,
    times and error words, and the error words an item carried (a block that goes on past its
    failure passes it on); the Start from the Portal item's nonce only; n8n's error that ended
    the execution, with its block's name and type; the block n8n would run next; and the
    workflow it ran, as its blocks, wires and settings. Never an item a block put out, a pin or
    the workflow's static data: those are what the test run read (the security review of B1)."""
    data = _fields(held.get("data"))
    result = _fields(data.get("resultData"))
    workflow = _fields(held.get("workflowData"))
    starts = {str(n.get("name")) for n in _nodes(workflow) if n.get("type") == START_TYPE}
    run_data: dict[str, Any] = {}
    for name, tries in _fields(result.get("runData")).items():
        listed = [_fields(t) for t in cast(list[object], tries)] if isinstance(tries, list) else []
        run_data[name] = [
            _kept_try(t, name in (starts or {START_NAME}) and i == 0) for i, t in enumerate(listed)
        ]
    kept_result: dict[str, Any] = {"runData": run_data}
    if isinstance(last := result.get("lastNodeExecuted"), str):
        kept_result["lastNodeExecuted"] = last
    if error := _fields(result.get("error")):
        node = _fields(error.get("node"))
        kept_error: dict[str, Any] = {k: error[k] for k in _KEPT_ERROR if k in error}
        if node:
            kept_error["node"] = {k: node[k] for k in ("name", "type") if k in node}
        kept_result["error"] = kept_error
    kept: dict[str, Any] = {k: held[k] for k in KEPT_EXECUTION_KEYS[:-2] if k in held}
    kept["data"] = {"resultData": kept_result}
    if isinstance(
        running := _at(data, "executionData", "nodeExecutionStack", 0, "node", "name"), str
    ):
        kept["data"]["executionData"] = {"nodeExecutionStack": [{"node": {"name": running}}]}
    if workflow:
        kept["workflowData"] = {
            k: workflow[k]
            for k in ("id", "name", "nodes", "connections", "settings")
            if k in workflow
        }
    return kept


def _kept_try(given: Mapping[str, Any], start: bool) -> dict[str, Any]:
    kept: dict[str, Any] = {k: given[k] for k in _KEPT_TRY if k in given}
    if error := _fields(given.get("error")):
        kept["error"] = {k: error[k] for k in _KEPT_ERROR if k in error}
    items: list[dict[str, Any]] = []
    if start and isinstance(nonce := _at(given, "data", "main", 0, 0, "json", "nonce"), str):
        items.append({"json": {"nonce": nonce}})
    for output in cast(list[object], _at(given, "data", "main") or []):
        for item in cast(list[object], output) if isinstance(output, list) else []:
            said = _at(item, "json", "error")
            if not isinstance(said, str):
                said = _fields(said).get("message")
            if isinstance(said, str) and said.strip():
                items.append({"json": {"error": said}})
    if items:
        kept["data"] = {"main": [items]}
    return kept


def held_record(held: Mapping[str, Any]) -> ExecutionRecord:
    """An execution as n8n sent it, read as any execution n8n holds is."""
    try:
        return replace(_record_of(TypeAdapter(_ExecutionOut).validate_python(held)), missing=())
    except ValidationError:
        raise N8nError("a kept execution is in a shape the platform does not know") from None


def _record_of(execution: _ExecutionOut) -> ExecutionRecord:
    result = ("resultData",)
    node = _at(execution.data, *result, "error", "node", "name") or _at(
        execution.data, *result, "lastNodeExecuted"
    )
    error = _at(execution.data, *result, "error", "message")
    return ExecutionRecord(
        str(execution.id),
        str(execution.workflow_id),
        execution.status,
        execution.mode,
        None if execution.retry_of is None else str(execution.retry_of),
        execution.workflow_version_id,
        _start_nonce(execution),
        node if isinstance(node, str) else None,
        error if isinstance(error, str) else None,
        _ran(execution),
        _failed_block(execution),
        node_runs(_at(execution.data, *result, "runData")),
        _settings_ran(execution),
        _running(execution),
        execution.workflow_data,
        execution.wait_till,
        _fields(_at(execution.data, *result, "error")) or None,
        execution.started_at,
        _missing(execution),
    )


def _missing(execution: _ExecutionOut) -> tuple[MissingField, ...]:
    """Every read of an execution comes through here, the sweep's included, which settles all the
    runs. So a record this can't work out finds nothing missing, and holds up no other run."""
    now_at = _running(execution) if execution.status in VOUCHED else None
    try:
        return missing_fields(execution.workflow_data or {}, _fields(execution.data), now_at=now_at)
    except Exception:
        log.exception("could not look for missing fields in n8n execution %s", execution.id)
        return ()


def _running(execution: _ExecutionOut) -> str | None:
    """n8n saves an execution's progress after each block, with the stack of blocks still to run,
    and runs the head of that stack next. So while a block runs, the saved stack's head is it, and
    once an execution was cancelled or crashed, it is where n8n's own retry picks up."""
    name = _at(execution.data, "executionData", "nodeExecutionStack", 0, "node", "name")
    return name if isinstance(name, str) else None


def _settings_ran(execution: _ExecutionOut) -> Mapping[str, JsonValue] | None:
    settings = (execution.workflow_data or {}).get("settings")
    return cast(dict[str, JsonValue], settings) if isinstance(settings, dict) else None


def _failed_block(execution: _ExecutionOut) -> dict[str, Any] | None:
    """The block n8n's error names, from the workflow the execution ran, or as the error itself
    holds it when the record has no workflow."""
    failed = _fields(_at(execution.data, "resultData", "error", "node"))
    name = failed.get("name")
    if not isinstance(name, str):
        return None
    ran = [n for n in _nodes(execution.workflow_data or {}) if n.get("name") == name]
    return dict(ran[0]) if ran else dict(failed)


def _ran(execution: _ExecutionOut) -> dict[str, str]:
    ran: dict[str, str] = {}
    for name, tries in _fields(_at(execution.data, "resultData", "runData")).items():
        listed = cast(list[object], tries) if isinstance(tries, list) else []
        status = _fields(listed[-1]).get("executionStatus") if listed else None
        if isinstance(status, str):
            ran[name] = status
    return ran


@dataclass(frozen=True)
class _HeldKey:
    raw: str
    made: datetime


def _platform_key(key: _ListedKey, owner: str) -> bool:
    label = key.label
    return key.owner.email == owner and (
        label == PLATFORM_API_KEY_LABEL or label.startswith(f"{PLATFORM_API_KEY_LABEL} ")
    )


BY_WEBHOOK: Final = frozenset({"webhook"})
"""The mode of a run n8n started from a start sent to Start from the Portal's webhook."""
DRAFT_RUN: Final = frozenset({"manual"})
"""The mode of a test run's draft run, which n8n runs by hand (P7 Q3)."""
STARTS_KEPT = 2000
"""How many executions' start nonces the platform keeps, the oldest read going first: many more
than the newest hundred n8n lists for each workflow with an unused start."""


class N8nApi:
    """One per process. It signs in once and makes an API key of its own, and a new one when n8n
    refuses it or it is KEY_RENEW_AGE old. It deletes only the platform's keys older than
    STALE_KEY_AGE, so a second process during a deploy, or a second replica, keeps working."""

    def __init__(
        self,
        base_url: str,
        owner: N8nOwner,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(UTC),
        scopes: Sequence[str] = PLATFORM_API_SCOPES,
    ) -> None:
        self._http = client or OutsideClient(base_url=base_url, timeout=30)
        self._owner = owner
        self._scopes = tuple(scopes)
        self._sleep = sleep
        self._clock = clock
        self._wall = wall
        self._signed_in = False
        self._started: dict[tuple[str, str, datetime], str] = {}
        """The nonce of each execution's start item read so far, which never changes, by its
        workflow, id and start time, so an n8n started afresh never reuses one."""
        self._user: str | None = None
        self._kept: KeptRecords | None = None
        self._key: _HeldKey | None = None
        self._keying = asyncio.Lock()
        """One key at a time, so calls that need one at once wait for the same key."""
        self._lock = asyncio.Lock()

    async def close(self) -> None:
        await self._http.aclose()

    async def _sign_in(self) -> None:
        response = await self._http.post(
            "/rest/login",
            json={"emailOrLdapLoginId": self._owner.email, "password": self._owner.password},
        )
        if response.status_code != 200:
            raise N8nError(f"could not sign in to n8n as its owner: HTTP {response.status_code}")
        signed_in = _SignedIn.model_validate(response.json())
        self._user = None if signed_in.data is None else signed_in.data.id
        self._signed_in = True

    async def platform_user(self) -> str:
        """The owner account's n8n user id, which the publish timeline names for every publish
        the platform makes itself."""
        async with self._lock:
            if self._user is None:
                await self._sign_in()
            if self._user is None:
                raise N8nError("n8n’s sign-in did not say who the owner account is")
            return self._user

    async def _rest(
        self,
        method: str,
        path: str,
        json: Any | None = None,
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        async with self._lock:
            if not self._signed_in:
                await self._sign_in()
        response = await self._http.request(method, f"/rest{path}", json=json, params=params)
        if response.status_code == 401:
            async with self._lock:
                await self._sign_in()
            response = await self._http.request(method, f"/rest{path}", json=json, params=params)
        return response

    async def _api_key(self, refused: str | None = None) -> str:
        async with self._keying:
            held = self._key
            if held and held.raw != refused and self._wall() - held.made < KEY_RENEW_AGE:
                return held.raw
            await self._remove_stale_keys()
            made = self._wall()
            response = await self._new_key(made)
            if _name_taken(response):
                response = await self._new_key(made)
                if _name_taken(response):
                    raise N8nError(
                        "n8n refused two new API keys for the platform, each because a key with "
                        "that name already exists"
                    )
            key = _parse(_Rest[dict[str, JsonValue]], _expect(response)).data.get("rawApiKey")
            if not isinstance(key, str):
                raise N8nError("n8n made an API key but did not show it")
            self._key = _HeldKey(key, made)
            return key

    async def _new_key(self, made: datetime) -> httpx.Response:
        body = {
            "label": f"{PLATFORM_API_KEY_LABEL} {secrets.token_hex(4)}",
            "expiresAt": int((made + KEY_LIFETIME).timestamp()),
            "scopes": list(self._scopes),
        }
        return await self._rest("POST", "/api-keys", body)

    async def _remove_stale_keys(self) -> None:
        """The platform's own keys older than a day, which an earlier process or a key that ran
        out left behind. A key of a live process is younger, and any key of someone else's, or
        with a label the platform does not give, is left alone. A key already gone was removed
        by another process."""
        listed = _parse(_Rest[_KeyList], _expect(await self._rest("GET", "/api-keys"))).data
        cutoff = self._wall() - STALE_KEY_AGE
        for key in listed.items:
            if _platform_key(key, self._owner.email) and (
                datetime.fromisoformat(key.created_at) < cutoff
            ):
                _expect(await self._rest("DELETE", f"/api-keys/{key.id}"), 200, 404)

    async def _public(
        self,
        method: str,
        path: str,
        json: Any | None = None,
        params: Mapping[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> httpx.Response:
        async def send(key: str) -> httpx.Response:
            return await self._http.request(
                method,
                f"/api/v1{path}",
                json=json,
                params=params,
                headers={"X-N8N-API-KEY": key},
                timeout=timeout or httpx.USE_CLIENT_DEFAULT,
            )

        key = await self._api_key()
        response = await send(key)
        if response.status_code == 401:
            response = await send(await self._api_key(refused=key))
        return response

    async def create(self, document: Mapping[str, Any]) -> N8nWorkflow:
        """Saves a new workflow as a draft. n8n gives it its id."""
        created = _parse(_WorkflowOut, _expect(await self._public("POST", "/workflows", document)))
        return _workflow(created)

    async def workflow(self, workflow_id: str) -> N8nWorkflow | None:
        response = await self._public("GET", f"/workflows/{workflow_id}")
        if response.status_code == 404:
            return None
        return _workflow(_parse(_WorkflowOut, _expect(response)))

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]:
        """Every workflow the project holds that is not archived, page by page."""
        params = {"projectId": project_id, "excludePinnedData": "true", "limit": "250"}
        found: list[ListedWorkflow] = []
        while True:
            response = _expect(await self._public("GET", "/workflows", params=params))
            page = _parse(_Listing, response)
            found.extend(_listed(item) for item in page.data if not item.is_archived)
            if not page.next_cursor:
                return found
            params = {**params, "cursor": page.next_cursor}

    async def home_project(self, workflow_id: str) -> str | None:
        """None when n8n no longer has the workflow."""
        response = await self._public("GET", f"/workflows/{workflow_id}")
        if response.status_code == 404:
            return None
        return home_project(_expect(response).json())

    async def delete(self, workflow_id: str) -> None:
        """A draft that was never published. n8n refuses a published one (P7 Q8)."""
        _expect(await self._public("DELETE", f"/workflows/{workflow_id}"), 200, 404)

    async def archive(self, workflow_id: str) -> None:
        """Unpublishes and keeps the workflow and its executions. A waiting execution of an
        archived workflow still resumes if woken, so the platform never wakes one (P7 Q17)."""
        _expect(await self._public("POST", f"/workflows/{workflow_id}/archive", {}), 200, 404)

    async def delete_archived(self, workflow_id: str, timeout: float = 30) -> None:
        """Deletes it with its executions. n8n finishes the unpublish of an archive in the
        background and answers 409 until it is done (P7 Q17)."""
        deadline = self._clock() + timeout
        while True:
            response = await self._public("DELETE", f"/workflows/{workflow_id}")
            if response.status_code != 409 or self._clock() > deadline:
                _expect(response, 200, 404)
                return
            await self._sleep(1)

    async def version(self, workflow_id: str, version_id: str) -> dict[str, Any] | None:
        """A version n8n still holds. Community keeps a day of history (P7 Q7)."""
        response = await self._public("GET", f"/workflows/{workflow_id}/versions/{version_id}")
        if response.status_code == 404:
            return None
        return document_of(_parse(dict[str, Any], _expect(response)))

    async def history(self, workflow_id: str) -> list[HistoryEntry]:
        response = _expect(await self._public("GET", f"/workflows/{workflow_id}/history"))
        return [
            HistoryEntry(item.version_id, item.authors, item.created_at)
            for item in _parse(_Page[_HistoryOut], response).data
        ]

    async def publish(self, workflow_id: str, version_id: str) -> None:
        """Puts a version n8n holds live and leaves the draft alone, so no open editor can
        overwrite it (P7 Q7)."""
        body = {"versionId": version_id}
        _expect(await self._public("POST", f"/workflows/{workflow_id}/publish", body))

    async def unpublish(self, workflow_id: str) -> None:
        """Takes the workflow off, so none of its triggers runs it. Nothing to do when nothing is
        published."""
        workflow = await self.workflow(workflow_id)
        if workflow is None or workflow.active_version_id is None:
            return
        _expect(await self._public("POST", f"/workflows/{workflow_id}/unpublish", {}))

    async def draft(self, workflow_id: str) -> dict[str, Any] | None:
        """The workflow as the public API holds it, with its draft's version id. None when n8n no
        longer has it."""
        response = await self._public("GET", f"/workflows/{workflow_id}")
        if response.status_code == 404:
            return None
        found: dict[str, Any] = _expect(response).json()
        return found

    async def run_draft(self, workflow_id: str, item: Mapping[str, Any]) -> str:
        """/rest: runs the draft by hand from Start from the Portal with this item as its output,
        and answers the execution's id at once (P7 Q3, body B). n8n runs the stored draft, with
        the workflow's pinned output in place of each block that has one, so a test run runs
        none of them (`workflow_check.unpinned_for_tests`)."""
        body: dict[str, Any] = {
            "triggerToStartFrom": {
                "name": START_NAME,
                "data": {
                    "startTime": 0,
                    "executionTime": 0,
                    "source": [],
                    "data": {"main": [[{"json": dict(item)}]]},
                },
            }
        }
        response = _expect(await self._rest("POST", f"/workflows/{workflow_id}/run", body))
        execution = _parse(_Rest[dict[str, JsonValue]], response).data.get("executionId")
        if not isinstance(execution, str | int) or isinstance(execution, bool) or not execution:
            raise N8nError(f"n8n did not start a run of {workflow_id}")
        return str(execution)

    async def retry(
        self, execution_id: str, wait: float = RETRY_WAIT_SECONDS
    ) -> RetryRefused | StillRetrying | None:
        """n8n's own retry, from the block that stopped, on the version that ran (P7 Q5). n8n
        answers only once the retry stops, so a wait that runs out says nothing yet. None when
        it took it. Raises when n8n could not be asked."""
        try:
            response = await self._public(
                "POST",
                f"/executions/{execution_id}/retry",
                {"loadWorkflow": False},
                timeout=httpx.Timeout(10.0, read=wait),
            )
        except httpx.ReadTimeout:
            return StillRetrying()
        if response.status_code in (400, 404, 409):
            return RetryRefused(_short(response))
        _expect(response)
        return None

    async def transfer(self, workflow_id: str, project_id: str) -> None:
        body = {"destinationProjectId": project_id}
        _expect(await self._public("PUT", f"/workflows/{workflow_id}/transfer", body), 200, 204)

    async def credentials(self) -> list[N8nCredential]:
        """Every key in n8n, in every project, page by page. Only the owner may list them all."""
        params = {"limit": "250"}
        found: list[N8nCredential] = []
        while True:
            response = _expect(await self._public("GET", "/credentials", params=params))
            page = _parse(_CredentialPage, response)
            found.extend(_credential(item) for item in page.data)
            if not page.next_cursor:
                return found
            params = {**params, "cursor": page.next_cursor}

    async def credential(self, credential_id: str) -> N8nCredential | None:
        response = await self._public("GET", f"/credentials/{credential_id}")
        if response.status_code == 404:
            return None
        return _credential(_parse(_CredentialOut, _expect(response)))

    async def create_credential(
        self,
        credential_id: str,
        name: str,
        kind: str,
        data: Mapping[str, Any],
        project_id: str,
    ) -> N8nCredential:
        """With the id the platform picks, so a key made again keeps every workflow that names
        it. n8n answers 409 when a key with that id is there already."""
        body = {
            "id": credential_id,
            "name": name,
            "type": kind,
            "data": dict(data),
            "projectId": project_id,
        }
        created = _expect(await self._public("POST", "/credentials", body))
        return _credential(_parse(_CredentialOut, created))

    async def replace_lent_token(self, credential_id: str, lent: LentToken) -> N8nCredential:
        """Changes a key in place, which only a key that holds a lent token may have (ADR 0071).
        It sends no type, so n8n refuses it for a key of any other type, whose fields differ. The
        whole data goes: n8n keeps the old token after a partial change, and still answers 200."""
        body = {"data": lent.data, "isPartialData": False}
        changed = _expect(await self._public("PATCH", f"/credentials/{credential_id}", body))
        return _credential(_parse(_CredentialOut, changed))

    async def test_credential(self, credential_id: str) -> tuple[bool, str]:
        """n8n's own connection test of a stored key: whether n8n reached the system with it, and
        what n8n said."""
        response = _expect(await self._public("POST", f"/credentials/{credential_id}/test"))
        tested = _parse(_CredentialTest, response)
        return tested.status == "OK", tested.message

    async def delete_credential(self, credential_id: str) -> None:
        _expect(await self._public("DELETE", f"/credentials/{credential_id}"), 200, 204, 404)

    async def credential_types(self) -> list[dict[str, Any]]:
        """n8n's full description of every credential type, as `/types/credentials.json` serves
        it to the signed-in owner: each field's label, password mark, default and when it shows.
        The public schema route has none of these (spike DG-S1, Q1)."""
        async with self._lock:
            if not self._signed_in:
                await self._sign_in()
        response = await self._http.get("/types/credentials.json")
        if response.status_code == 401:
            async with self._lock:
                await self._sign_in()
            response = await self._http.get("/types/credentials.json")
        listed = _expect(response).json()
        if not isinstance(listed, list):
            raise N8nError("n8n’s /types/credentials.json is not a list of credential types")
        return [cast(dict[str, Any], t) for t in cast(list[object], listed) if isinstance(t, dict)]

    async def credential_fields(self, kind: str) -> frozenset[str]:
        """The fields n8n's public API takes for a credential type, so nothing else is sent."""
        response = _expect(await self._public("GET", f"/credentials/schema/{kind}"))
        schema = cast(Mapping[str, Any], response.json())
        return frozenset(cast(Mapping[str, Any], schema.get("properties") or {}))

    async def execution(self, execution_id: str, data: bool = True) -> ExecutionRecord | None:
        """With data, the start item and a failure's block and words too. Without, its status
        and links only, which is all the sweep reads every few seconds. An ended test run's
        execution the platform deleted is read, with its data, from the copy it kept."""
        params = {"includeData": "true" if data else "false"}
        response = await self._public("GET", f"/executions/{execution_id}", params=params)
        if response.status_code == 404:
            kept = None if self._kept is None else await self._kept.kept(execution_id)
            return None if kept is None else held_record(kept)
        return _record_of(_parse(_ExecutionOut, _expect(response)))

    def read_kept_from(self, kept: KeptRecords) -> None:
        """Where execution() finds n8n's record of an execution the platform deleted."""
        self._kept = kept

    async def execution_as_held(self, execution_id: str) -> Mapping[str, Any] | None:
        """n8n's record of the execution with its data, as n8n sends it, for the platform to
        keep before it deletes the execution. None when n8n no longer holds it."""
        params = {"includeData": "true"}
        response = await self._public("GET", f"/executions/{execution_id}", params=params)
        if response.status_code == 404:
            return None
        held = _expect(response).json()
        if not isinstance(held, dict):
            raise N8nError(
                f"GET /executions/{execution_id} answered in a shape the platform does not know"
            )
        return cast(dict[str, Any], held)

    async def delete_execution(self, execution_id: str) -> bool:
        """Deletes an ended test run's execution, so n8n has no Retry to press (ADR 0061,
        amended 6 Dec 2026, B1). Only that sweep calls it. n8n 2.42.6 answers 200 with what it
        deleted, 404 for one it no longer holds (False), and 400 for one still running, which
        stays (N8nError). Needs execution:delete."""
        response = await self._public("DELETE", f"/executions/{execution_id}")
        return _expect(response, 200, 404).status_code == 200

    async def stop(self, execution_id: str) -> bool:
        """Stops a run that is still going or waiting. n8n answers 409 for one that ended and 404
        for one it no longer holds, and both are left as they are: False. Needs execution:stop."""
        response = await self._public("POST", f"/executions/{execution_id}/stop")
        return _expect(response, 200, 404, 409).status_code == 200

    async def executions(
        self, workflow_id: str, status: str | None = None
    ) -> list[ExecutionRecord]:
        """The newest hundred, without their data."""
        params = {"workflowId": workflow_id, "limit": "100"}
        if status is not None:
            params["status"] = status
        response = _expect(await self._public("GET", "/executions", params=params))
        return [_record_of(item) for item in _parse(_Page[_ExecutionOut], response).data]

    async def started_by(
        self,
        workflow_id: str,
        nonce: str,
        since: datetime,
        modes: frozenset[str] = BY_WEBHOOK,
    ) -> ExecutionRecord | None:
        """The execution of the workflow n8n started, at `since` or later by its own clock, from
        the start with this nonce, read whole. Run now and a start again arrive as mode webhook
        (P7 Q1), and n8n's answer to a start names no execution, so the start item of each one
        since is read. One whose start item was read for another start is not read again (the
        Fable review of W9b, finding 8). One n8n did not hold the start item of yet is. A test
        run's draft runs by hand, so its start is looked for as mode manual (the Fable re-check
        of D5, N1)."""
        found = await self._carrying(workflow_id, nonce, since, modes, every=False)
        return found[0] if found else None

    async def carrying(
        self, workflow_id: str, nonce: str, since: datetime, modes: frozenset[str]
    ) -> list[ExecutionRecord]:
        """Every execution of the workflow in `modes` that n8n started at `since` or later and
        that carries the start item with this nonce, read whole: a test run's draft run and
        n8n's own Retry of it (the Fable re-check of D5, N1)."""
        return await self._carrying(workflow_id, nonce, since, modes, every=True)

    async def _carrying(
        self,
        workflow_id: str,
        nonce: str,
        since: datetime,
        modes: frozenset[str],
        every: bool,
    ) -> list[ExecutionRecord]:
        found: list[ExecutionRecord] = []
        for each in await self.executions(workflow_id):
            if each.mode not in modes or each.started_at is None or each.started_at < since:
                continue
            read = (workflow_id, each.id, each.started_at)
            if self._started.get(read, nonce) != nonce:
                continue
            record = await self.execution(each.id)
            if record is None or record.start_nonce is None:
                continue
            self._started[read] = record.start_nonce
            if len(self._started) > STARTS_KEPT:
                del self._started[next(iter(self._started))]
            if record.start_nonce == nonce:
                found.append(record)
                if not every:
                    break
        return found

    async def publication_status(self, workflow_id: str) -> PublicationStatus:
        """/rest: whether n8n has moved every trigger over (P7 Q19)."""
        response = _expect(await self._rest("GET", f"/workflows/{workflow_id}/publication-status"))
        out = _parse(_Rest[_Publication], response).data
        triggers = tuple(TriggerStatus(t.node_id, t.status, t.error_message) for t in out.triggers)
        return PublicationStatus(out.status, out.live_version_id, triggers)

    async def wait_published(
        self, workflow_id: str, timeout: float = PUBLISH_WAIT_SECONDS
    ) -> PublicationStatus:
        """Until n8n reads published with every trigger activated. It reads in_progress while it
        moves the triggers. Raises N8nError when that takes longer than `timeout`."""
        deadline = self._clock() + timeout
        while True:
            status = await self.publication_status(workflow_id)
            if status.published:
                return status
            if self._clock() > deadline:
                raise N8nError(f"n8n did not finish publishing {workflow_id} in {timeout:g} s")
            await self._sleep(0.5)

    async def publish_timeline(self, workflow_id: str) -> list[PublishEvent]:
        """/rest: who published or unpublished each version, by n8n user id (P7 Q19)."""
        response = _expect(
            await self._rest("GET", f"/workflow-history/workflow/{workflow_id}/publish-timeline")
        )
        return [
            PublishEvent(e.version_id, e.event, None if e.user is None else e.user.id, e.created_at)
            for e in _parse(_Rest[list[_TimelineEntry]], response).data
        ]

    async def projects(self) -> list[N8nProject]:
        """/rest: every project, a member's personal one included, because the public /projects
        is 403 on Community (P7 Q9)."""
        response = _expect(await self._rest("GET", "/projects"))
        return [
            N8nProject(p.id, p.type, p.name, p.creator_id)
            for p in _parse(_Rest[list[_ProjectOut]], response).data
        ]

    async def personal_project(self) -> str:
        """/rest: the signed-in owner's own project, where its API key makes keys and workflows."""
        response = _expect(await self._rest("GET", "/projects/personal"))
        return _parse(_Rest[_ProjectOut], response).data.id

    async def invite(self, email: str) -> Invited | None:
        """A member account with this email, through the public API, which answers its invite
        link on the free edition (P7 Q9). None when n8n made none, as when it already has an
        account with this email: the platform never takes an account it did not make."""
        body = [{"email": email, "role": "global:member"}]
        response = _expect(await self._public("POST", "/users", body), 200, 201)
        made = _parse(list[_Invitation], response)
        users = [m.user for m in made if m.user is not None and not m.error]
        if len(users) != 1 or users[0].invite_accept_url is None:
            return None
        return Invited(users[0].id, users[0].invite_accept_url)

    async def user(self, user_id: str) -> N8nUser | None:
        response = await self._public("GET", f"/users/{user_id}")
        if response.status_code == 404:
            return None
        out = _parse(_UserOut, _expect(response))
        return N8nUser(out.id, out.is_pending, out.email)

    async def delete_user(self, user_id: str, transfer_to: str) -> None:
        """Ends the account. What its own space still holds moves to `transfer_to`, so nothing
        is deleted with it."""
        params = {"transferId": transfer_to}
        _expect(await self._public("DELETE", f"/users/{user_id}", params=params), 200, 204, 404)

    async def write(
        self,
        workflow_id: str,
        expected_version_id: str,
        change: Callable[[dict[str, Any]], Mapping[str, Any]],
        *,
        publish: bool = True,
    ) -> Written | ChangedInN8n:
        """Changes the draft and publishes it, refusing whenever the workflow changed under the
        platform (ENGINE-PLAN 2.5, P7 Q18). The public PUT cannot compare by itself, so: read and
        compare the draft's version, PUT without publishing, read back and compare what n8n
        holds, then publish through /rest with the draft's checksum, which n8n refuses with 409
        when anything saved the draft in between. An open editor tab's autosave never wins.
        With publish False the change stays a draft, for a workflow that is not on."""
        before = await self.workflow(workflow_id)
        if before is None or before.version_id != expected_version_id:
            return ChangedInN8n()
        changed = change(before.document)
        wanted = document_of(changed)
        if "pinData" in changed:
            # Pinned output lives on the workflow, not on a version, and n8n's PUT keeps the
            # workflow's own when the body names none (workflow-entity-mapper.js, 2.42.6).
            wanted["pinData"] = changed["pinData"]
        put = await self._public(
            "PUT", f"/workflows/{workflow_id}", wanted, params={"publishIfActive": "false"}
        )
        ours = _parse(_WorkflowOut, _expect(put)).version_id
        after = await self.workflow(workflow_id)
        if after is None or not same_as_sent(wanted, after.document) or after.version_id != ours:
            return ChangedInN8n()
        if not publish:
            return Written(after.version_id, after.document)
        draft = _parse(
            _Rest[_RestWorkflow], _expect(await self._rest("GET", f"/workflows/{workflow_id}"))
        ).data
        if draft.version_id != ours:
            return ChangedInN8n()
        published = await self._rest(
            "POST",
            f"/workflows/{workflow_id}/activate",
            {"versionId": draft.version_id, "expectedChecksum": draft.checksum},
        )
        if published.status_code == 409:
            return ChangedInN8n()
        _expect(published)
        return Written(after.version_id, after.document)


def _workflow(out: _WorkflowOut) -> N8nWorkflow:
    document = {
        "name": out.name,
        "nodes": out.nodes,
        "connections": out.connections,
        "settings": out.settings,
    }
    return N8nWorkflow(
        out.id, out.version_id, out.active_version_id, document, out.pin_data or None
    )


def _listed(out: _ListedOut) -> ListedWorkflow:
    live = out.active_version
    in_use = (
        None
        if live is None or live.version_id != out.active_version_id
        else {
            "name": out.name,
            "nodes": live.nodes,
            "connections": live.connections,
            "settings": out.settings,
        }
    )
    return ListedWorkflow(_workflow(out), in_use)


def _facts(record: ExecutionRecord) -> ExecutionFacts:
    retry_of = None if record.retry_of is None else N8nExecutionId(record.retry_of)
    return ExecutionFacts(
        record.workflow_id,
        record.mode,
        retry_of,
        record.start_nonce,
        record.version_id,
        record.settings,
        record.running,
        record.started_at,
        record.missing,
        _changed(record, record.ran),
    )


def _changed(record: ExecutionRecord, ran: Collection[str]) -> tuple[str, ...] | None:
    """n8n's own blocks that could change or send something, the ones a test run skips by their
    pins, which the execution ran, in the workflow's order. None when n8n's record holds no
    workflow for it, so nobody can tell. In a test run n8n lists a pinned block as run, with its
    pin as its output, so this says what ran only for a run that isn't one."""
    workflow = record.workflow
    if workflow is None:
        return None
    return tuple(name for name in skipped_in_tests(workflow) if name in ran)


def _failed(execution_id: N8nExecutionId, record: ExecutionRecord) -> FailedExecution:
    """n8n's retry picks up at the first of the blocks still to run in the progress it saved,
    which for an error is the block that failed. A cancelled or crashed execution's error names
    no block, and its last block run may be the one before (n8n 2.42.6, spike 4 Dec 2026). n8n
    saves no run data for the block it was running when it cancelled the execution, which may
    have done its part, so that block counts as run (spike q2-slow-stopped)."""
    end = record.status if record.status in ("canceled", "crashed") else "error"
    ran = set(record.ran)
    if end != "error" and record.running is not None:
        ran.add(record.running)
    changed = _changed(record, ran)
    named = [n for n in _nodes(record.workflow or {}) if n.get("name") == record.running]
    block = record.failed_block or (named[0] if named else None)
    waited = block is not None and record.ran.get(str(block.get("name"))) == "waiting"
    own = None if end != "error" or not record.failed_with else own_error(record.failed_with, block)
    return FailedExecution(
        execution_id,
        _facts(record),
        record.failed_node,
        record.error,
        block,
        changed,
        waited,
        end,
        own,
        _may_have_read(record, end == "error"),
        _refused_keys(record) if end == "error" else (),
    )


def _refused_keys(record: ExecutionRecord) -> tuple[str, ...]:
    """The keys of a block whose system refused its key. n8n 2.42.6 then says the sign-in expired,
    for a missing access too (ADR 0071, What n8n can do), or keeps the 401."""
    error = record.failed_with or {}
    said = (error.get("message"), error.get("description"))
    if _http_status(error.get("httpCode")) != "401" and not any(
        isinstance(words, str) and NO_REFRESH_TOKEN in words for words in said
    ):
        return ()
    keys = _fields((record.failed_block or {}).get("credentials"))
    ids = [_fields(key).get("id") for key in keys.values()]
    return tuple(id_ for id_ in ids if isinstance(id_, str))


def _may_have_read(record: ExecutionRecord, in_error: bool) -> bool:
    """Whether one of n8n's own blocks may have read something. A cancelled or crashed execution
    may have lost what it ran, and the block it was running may have read, so only a record that
    shows every block it ran can say that none did."""
    if record.workflow is None or not (in_error or record.nodes):
        return True
    worked = {name for name, run in record.nodes.items() if run.worked}
    if not in_error and record.running is not None:
        worked.add(record.running)
    return may_have_read(record.workflow, worked)


class N8nExecutions:
    """n8n's records of executions, through its public API (ENGINE-PLAN 2.3)."""

    def __init__(self, api: N8nApi) -> None:
        self._api = api

    async def _record(self, execution_id: str, data: bool = True) -> ExecutionRecord | None:
        try:
            return await self._api.execution(execution_id, data)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read n8n execution %s: %s", execution_id, error)
            return None

    async def execution(self, execution_id: N8nExecutionId) -> ExecutionFacts | None:
        """None unless n8n says the execution is running or waiting, so nothing is stored for an
        execution n8n does not vouch for."""
        record = await self._record(execution_id)
        if record is None or record.status not in VOUCHED:
            return None
        return _facts(record)

    async def landed(self, execution_id: N8nExecutionId) -> bool:
        """Whether n8n shows the execution running or finished, after a wake met a 409."""
        record = await self._record(execution_id, data=False)
        return record is not None and record.status in LANDED

    async def ended_well(self, execution_id: N8nExecutionId) -> bool:
        record = await self._record(execution_id, data=False)
        return record is not None and record.status == "success"

    async def ran(self, execution_id: N8nExecutionId) -> Mapping[str, str] | None:
        """Each block n8n ran in the execution, with its last try's status. None when n8n could
        not say."""
        record = await self._record(execution_id)
        return None if record is None else record.ran

    async def reads(self, execution_id: N8nExecutionId) -> tuple[Sample, ...]:
        """What each read block returned in the execution, with private details removed (ADR
        0072). Nothing when n8n no longer holds it. Raises when n8n didn't answer."""
        held = await self._api.execution_as_held(execution_id)
        if held is None:
            return ()
        run_data = _fields(_at(held.get("data"), "resultData", "runData"))
        return record_run(RecordedSamples(), _fields(held.get("workflowData")), run_data)

    async def as_held(self, execution_id: N8nExecutionId) -> Mapping[str, Any] | None:
        """n8n's whole record of the execution, private details and all, so what reads it keeps
        none of it. None when n8n no longer holds it. Raises when n8n didn't answer."""
        return await self._api.execution_as_held(execution_id)


@dataclass(frozen=True)
class SavedDraft:
    workflow_id: str
    version_id: str
    document: dict[str, Any]
    """What n8n holds, which is what the platform keeps as this version's record."""
    pins: dict[str, Any] | None = None
    """The pinned output n8n holds for it."""


class N8nDrafts(Protocol):
    """Where the builder keeps each use case's own n8n workflow. Every call but remove raises
    N8nError or httpx.HTTPError when n8n did not do what was asked."""

    async def error_workflow_id(self) -> str | None: ...

    async def recorded_error_workflow_id(self) -> str | None:
        """The error workflow the last bootstrap recorded, ready or not."""
        ...

    async def save_draft(self, document: Mapping[str, Any]) -> SavedDraft: ...

    async def remove(self, workflow_id: str) -> None: ...

    async def go_live(self, workflow_id: str, version_id: str) -> None:
        """Publishes exactly this version and returns once n8n has every trigger live."""
        ...

    async def go_off(self, workflow_id: str) -> None: ...

    async def change(
        self, workflow_id: str, expected_version_id: str, document: Mapping[str, Any], live: bool
    ) -> Written | ChangedInN8n:
        """Saves the document over the version the platform last stored, under the version
        compare, and puts it live when `live`."""
        ...

    async def look(self, workflow_id: str) -> N8nWorkflow | None:
        """None when n8n no longer has the workflow."""
        ...

    async def kept(self, workflow_id: str, version_id: str) -> dict[str, Any] | None: ...

    async def as_run(self, workflow: N8nWorkflow, version_id: str) -> dict[str, Any] | None:
        """A version of a workflow already read, as n8n runs it: kept, with no second read."""
        ...

    async def timeline(self, workflow_id: str) -> list[PublishEvent]: ...

    async def platform_user(self) -> str: ...

    async def put_back(
        self,
        workflow_id: str,
        expected: Expected,
        document: Mapping[str, Any],
        live: bool,
        held: str | None = None,
    ) -> PutBack | ChangedInN8n:
        """Puts a version in use under the version compare, live when `live`."""
        ...

    async def remove_for_good(self, workflow_id: str) -> None: ...

    async def platform_project(self) -> str | None:
        """Where the last bootstrap recorded the platform's own workflows, ready or not."""
        ...

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]: ...

    async def own_workflow_ids(self) -> set[str]:
        """Every workflow the platform recorded as its own, ready or not."""
        ...


async def personal_spaces(api: N8nApi) -> dict[str, str]:
    """Each personal project by the n8n user whose own space it is. A user n8n names as the
    creator of two is left out, so no workflow is put down to the wrong person."""
    spaces: dict[str, list[str]] = {}
    for project in await api.projects():
        if project.type == "personal" and project.creator_id is not None:
            spaces.setdefault(project.creator_id, []).append(project.id)
    return {user: ids[0] for user, ids in spaces.items() if len(ids) == 1}


async def platform_project(db: Database) -> str | None:
    """Where the last bootstrap recorded the platform's own workflows, ready or not."""
    async with db.connection("orchestration") as conn:
        row = await (
            await conn.execute("SELECT workflows FROM orchestration.engine_status WHERE id = 1")
        ).fetchone()
    loaded: list[dict[str, Any]] = [] if row is None else row["workflows"]
    project = next((w.get("project") for w in loaded if w["name"] == ERROR_WORKFLOW), None)
    return None if project is None else str(project)


def _to_write(document: Mapping[str, Any]) -> dict[str, Any]:
    """A version as the platform writes it to its n8n: with the pins a test run needs, and each of
    its keys under the name n8n holds it by. n8n writes that name over any other, so an older
    version sent with its old name never came back as it was sent (#560)."""
    return pin_for_tests(named_as_n8n_holds_them(document))


class N8nWorkflows:
    """Where the builder saves the Planner's layouts, as drafts nobody has published, and where
    failure reports and the sweep read n8n's record of failed executions (ENGINE-PLAN 2.8)."""

    def __init__(self, api: N8nApi, db: Database) -> None:
        self._api = api
        self._db = db
        self._ended: OrderedDict[N8nExecutionId, FailedExecution | None] = OrderedDict()
        """How each execution that ended ended, as `failure` answered it. n8n's record of an
        ended execution no longer changes, and every read of a stopped run asks it."""

    async def error_workflow_id(self) -> str | None:
        """The error workflow, as the last bootstrap that was ready loaded it."""
        loaded = (await self.platform_workflows()).get(ERROR_WORKFLOW)
        return None if loaded is None else loaded.id

    async def n8n_version(self) -> str | None:
        """The n8n version the last bootstrap read from n8n itself, or None before any did. The
        workflow drafter's catalogue must name the same (ADR 0051, section 8)."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT n8n_version FROM orchestration.engine_status WHERE id = 1"
                )
            ).fetchone()
        return None if row is None else row["n8n_version"]

    async def recorded_error_workflow_id(self) -> str | None:
        """The error workflow the last bootstrap recorded, whether or not it was ready, as a
        bootstrap that loads nothing keeps what the one before recorded."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute("SELECT workflows FROM orchestration.engine_status WHERE id = 1")
            ).fetchone()
        loaded: list[dict[str, Any]] = [] if row is None else row["workflows"]
        return next((str(w["id"]) for w in loaded if w["name"] == ERROR_WORKFLOW), None)

    async def platform_workflows(self) -> dict[str, PlatformWorkflow]:
        """As the last bootstrap that was ready recorded them."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT workflows FROM orchestration.engine_status WHERE id = 1 AND ready"
                )
            ).fetchone()
        loaded: list[dict[str, Any]] = [] if row is None else row["workflows"]
        return {str(w["name"]): PlatformWorkflow(str(w["id"]), w.get("project")) for w in loaded}

    async def in_place(self, workflow: PlatformWorkflow) -> bool | TryLater:
        if workflow.project is None:
            return False
        try:
            home = await self._api.home_project(workflow.id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read where n8n holds workflow %s: %s", workflow.id, error)
            return N8N_UNREADABLE
        return home == workflow.project

    async def save_draft(
        self,
        document: Mapping[str, Any],
        created: Callable[[str], Awaitable[None]] | None = None,
    ) -> SavedDraft:
        """Creates the workflow, then reads it back and compares, because n8n may keep something
        other than what was sent. A draft that did not land as sent is removed again. `created`
        hears n8n's id as soon as n8n gives it, so a caller can record it before anything else
        can fail. It goes in with the pins a test run needs (`pin_for_tests`), as every version the
        platform writes to its n8n does, since a kept version comes back from n8n with none."""
        document = _to_write(document)
        made = await self._api.create(document)
        try:
            if created is not None:
                await created(made.id)
            held = await self._api.workflow(made.id)
        except Exception:
            # A copy the platform can't read back, or can't record, is one it doesn't track,
            # keys and all.
            await self.remove(made.id)
            raise
        if held is None or not same_as_sent(document, held.document):
            await self.remove(made.id)
            raise NotKeptAsSent("n8n did not keep the draft as the platform sent it")
        return SavedDraft(held.id, held.version_id, held.document, held.pins)

    async def remove(self, workflow_id: str) -> None:
        try:
            await self._api.delete(workflow_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not remove n8n draft %s: %s", workflow_id, error)

    async def go_live(self, workflow_id: str, version_id: str) -> None:
        """The version the platform graded and stored, never whatever the draft holds now, so
        what runs is what was checked (ENGINE-PLAN 2.5). n8n keeps the draft and the published
        versions, so the stored one is there to publish."""
        await self._api.publish(workflow_id, version_id)
        await self._live(workflow_id, version_id)

    async def go_off(self, workflow_id: str) -> None:
        await self._api.unpublish(workflow_id)

    async def change(
        self, workflow_id: str, expected_version_id: str, document: Mapping[str, Any], live: bool
    ) -> Written | ChangedInN8n:
        written = await self._api.write(
            workflow_id, expected_version_id, lambda _: _to_write(document), publish=live
        )
        if live and isinstance(written, Written):
            await self._live(workflow_id, written.version_id)
        return written

    async def look(self, workflow_id: str) -> N8nWorkflow | None:
        return await self._api.workflow(workflow_id)

    async def kept(self, workflow_id: str, version_id: str) -> dict[str, Any] | None:
        """A version n8n holds, as n8n runs it (see as_run)."""
        workflow = await self._api.workflow(workflow_id)
        return None if workflow is None else await self.as_run(workflow, version_id)

    async def as_run(self, workflow: N8nWorkflow, version_id: str) -> dict[str, Any] | None:
        """n8n's history keeps a version's blocks and edges, never its settings: the workflow holds
        those once, and runs every version with them. So a version is graded and compared with the
        workflow's settings now, which are what its runs would have. Its name is the workflow's
        too: the name n8n's history gives a published version is the version's own label, such
        as "Version b2fb48ee"."""
        version = await self._api.version(workflow.id, version_id)
        if version is None:
            return None
        return {
            **version,
            "name": workflow.document["name"],
            "settings": workflow.document["settings"],
        }

    async def timeline(self, workflow_id: str) -> list[PublishEvent]:
        return await self._api.publish_timeline(workflow_id)

    async def platform_user(self) -> str:
        return await self._api.platform_user()

    async def put_back(
        self,
        workflow_id: str,
        expected: Expected,
        document: Mapping[str, Any],
        live: bool,
        held: str | None = None,
    ) -> PutBack | ChangedInN8n:
        """Refuses when n8n's draft or live version is not what the platform last saw. A version
        n8n still holds as the platform kept it is published as it is, which leaves the draft
        alone so no open editor can overwrite it. Otherwise, after the day n8n keeps history
        for, the kept document is written over the draft and published (ENGINE-PLAN 2.5)."""
        now = await self._api.workflow(workflow_id)
        if now is None or (now.version_id, now.active_version_id) != (
            expected.draft,
            expected.live,
        ):
            return ChangedInN8n()
        if live and held is not None:
            in_n8n = await self.as_run(now, held)
            if in_n8n is not None and same_as_sent(document, in_n8n):
                await self._api.publish(workflow_id, held)
                await self._live(workflow_id, held)
                return PutBack(held, in_n8n, now.version_id)
        written = await self.change(workflow_id, expected.draft, document, live)
        if isinstance(written, ChangedInN8n):
            return written
        return PutBack(written.version_id, written.document, written.version_id)

    async def own_workflow_ids(self) -> set[str]:
        """Every workflow the platform recorded as its own, ready or not, so none waits to be set
        up. M4's copy of the self-test in a member's space is to be recorded here too."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute("SELECT workflows FROM orchestration.engine_status WHERE id = 1")
            ).fetchone()
        loaded: list[dict[str, Any]] = [] if row is None else row["workflows"]
        return {str(w["id"]) for w in loaded}

    async def workflows_in(self, project_id: str) -> list[ListedWorkflow]:
        return await self._api.workflows_in(project_id)

    async def platform_project(self) -> str | None:
        return await platform_project(self._db)

    async def remove_for_good(self, workflow_id: str) -> None:
        """Archive first, which unpublishes, then delete, which takes its executions too (D7)."""
        await self._api.archive(workflow_id)
        await self._api.delete_archived(workflow_id)

    async def _live(self, workflow_id: str, version_id: str) -> None:
        status = await self._api.wait_published(workflow_id)
        if status.live_version_id != version_id:
            raise N8nError(f"n8n has another version of {workflow_id} live")

    async def started_by(
        self, workflow_id: str, nonce: str, since: datetime
    ) -> StartedExecution | TryLater | None:
        try:
            record = await self._api.started_by(workflow_id, nonce, since)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read the executions of n8n workflow %s: %s", workflow_id, error)
            return TryLater(f"n8n did not list them: {error}")
        if record is None:
            return None
        return StartedExecution(N8nExecutionId(record.id), _facts(record))

    async def stop(self, execution_id: N8nExecutionId) -> bool | TryLater:
        try:
            return await self._api.stop(execution_id)
        except (N8nError, httpx.HTTPError) as error:
            return TryLater(f"n8n did not stop it: {error}")

    async def ended(self, execution_id: N8nExecutionId) -> Ended | None:
        """Its status alone, and its data only once it ended: for a failure the block and the
        words, and for any end n8n's own blocks that ran and could change or send something."""
        try:
            record = await self._api.execution(execution_id, data=False)
            if record is not None and record.status in ENDED:
                record = await self._api.execution(execution_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read n8n execution %s: %s", execution_id, error)
            return None
        if record is None or record.status not in ENDED:
            return None
        if record.status == "success":
            return Finished(execution_id, _changed(record, record.ran), record.missing)
        return _failed(execution_id, record)

    async def failure(
        self, execution_id: N8nExecutionId
    ) -> FailedExecution | StillRunning | TryLater | None:
        """Where the execution stopped and n8n's words for it, from n8n's own record, for one that
        ended in an error, was cancelled or crashed. StillRunning while n8n runs it or waits in
        it. None when n8n ran it to its end or no longer has it. n8n is asked once for one that
        ended."""
        if execution_id in self._ended:
            return self._ended[execution_id]
        try:
            record = await self._api.execution(execution_id)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("could not read n8n execution %s: %s", execution_id, error)
            return N8N_UNREADABLE
        if record is None:
            return None
        if record.status not in ENDED:
            till = record.wait_till
            for_good = till is None or till >= WAIT_WITHOUT_LIMIT
            return StillRunning(waits_without_limit=record.status == "waiting" and for_good)
        found = None if record.status == "success" else _failed(execution_id, record)
        self._ended[execution_id] = found
        if len(self._ended) > ENDED_KEPT:
            self._ended.popitem(last=False)
        return found
