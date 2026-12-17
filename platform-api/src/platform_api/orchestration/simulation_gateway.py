"""The simulation gateway (ADR 0054, section 3), a service of its own in the simulation's network:

    uvicorn platform_api.orchestration.simulation_gateway:create_app --factory --port 8600

The simulation n8n's WAB_API_URL points here, so our blocks there call it in place of
platform-api. It mounts platform-api's own router for those calls, so each block gets the same
answers, refusals and checks, and SimulatedCalls answers them from the scenario
(simulated_calls.py).

It is not a mode of platform-api. It runs from the same image as its own process, and reads only
the settings below: the simulation's own node key and start secret, the simulation n8n's address
and owner, whose executions it reads to link each call and where it makes each version's copy,
and the mocks there. It has no database, and no real Jira, Teams, Slack or model key.

The simulation's driver uses five more routes, each signed with the simulation's start secret:

- `POST /simulation/v1/simulations` takes a workflow version, and its scenarios or none, and runs
  each scenario on a copy of its own, grades it and deletes the copy (simulations.py). Without
  scenarios it runs code's templates. With fall_back, scenarios that don't fit are refused and
  code's templates run in their place, as for the scenario writer's. Recorded samples sent with
  it are scrubbed before use.
- `POST /simulation/v1/plans` takes a workflow version and its recorded samples, and answers the
  version as a simulation sees it: each block's role and the plays a simulation can make of it,
  the kinds that apply and the samples, scrubbed. The scenario writer is offered this (PR 6).
  It makes nothing.
- `POST /simulation/v1/copies` takes a workflow version, makes its copy in the simulation n8n with
  only mock keys (mock_setup.py), and answers the copy's id and how each block runs in it. The
  caller deletes the copy.
- `POST /simulation/v1/starts` takes a workflow id and a scenario, and answers the start item for
  n8n's run by hand.
- `GET /simulation/v1/runs/{nonce}` answers that run's record for the grader.

The builder uses ten more, for drafts built in the sandbox n8n (ADR 0058, sandbox.py), each
signed with the sandbox routes' own secret, SANDBOX_ROUTES_SECRET, rather than the start secret.
Each draft route names the copy's owner, an opaque key such as `drafted:<drafted_id>`, and the
revision's digest, and acts only on that owner's copy, as two owners' revisions can share a digest:

- `POST /simulation/v1/drafts/{owner}/{digest}` takes the revision's document, and makes its copy
  for editing, or answers the copy made for that owner and digest already. With the copy's id as
  the builder kept it, it takes that copy back after the gateway restarts. With adopt too, that
  copy, which a person edited, becomes this revision's, changed in place to it.
- `GET /simulation/v1/drafts/{owner}/{digest}` answers the copy as the sandbox n8n holds it now,
  and `GET /simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}` the copy the builder kept,
  by its id.
- `DELETE /simulation/v1/drafts/{owner}/{digest}` removes it, and
  `DELETE /simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}` removes the copy the
  builder kept, by its id, so a gateway that restarted leaves no copy behind.
- `POST /simulation/v1/drafts/{owner}/{digest}/move` moves it into an Operator's own space, only
  the workflow named when the body names one, and
  `POST /simulation/v1/drafts/{owner}/{digest}/copies/{workflow_id}/return` moves that kept copy
  back to the gateway's own space.
- `POST /simulation/v1/accounts` makes an Operator's account by their email, or answers the one
  there, and `POST /simulation/v1/accounts/end` ends it.
- `PUT /simulation/v1/editor-lists` takes what n8n's editor lists for our blocks, the team's
  places, agents and writes by name, as platform-api reads them, in place of the lists it held
  (DG12). So the sandbox editor lists them, and the gateway reaches no real system for them.

The simulation n8n's own environment holds the start secret and the node key, since Start from
the Portal checks a start with one and our blocks send the other. A workflow under simulation can't
read either: n8n blocks expressions from reading its environment (N8N_BLOCK_ENV_ACCESS_IN_NODE), and
Code runs in the external task runner, which holds none of n8n's settings. Code runs in a
simulation, and HTTP Request runs when it is written out to a mock (mock_setup.py). n8n's SSRF
protection refuses a list of address ranges, every private one included, and lets past the host
names it is given, this gateway's among them (spike DG-S2). So any block can call this gateway by
name, and every route here but /healthz refuses a call that is not signed with its routes' secret
or does not send the node key.

People sign in to the sandbox n8n's editor (ADR 0058, decision 3), and can build and run there
whatever n8n loads. So the routes that make drafts' copies and Operators' accounts take a secret
the sandbox n8n and its task runner never hold: SANDBOX_ROUTES_SECRET, which only platform-api
and the gateway hold. A request signed with the start secret, or one that sends the node key, is
refused there. Without that secret those ten routes refuse every request.

A request is signed in X-Wab-Signature: HMAC-SHA256, hex-encoded, with its routes' secret, over
the method, the path, X-Wab-Expires (Unix seconds) and the body, each of the first three followed
by a line break. Expires may be up to a minute past and six minutes ahead, as a start to Start
from the Portal may.
"""

import hashlib
import hmac
import logging
import os
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from typing import Annotated, Literal, Self, cast

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field, JsonValue, ValidationError, model_validator

from platform_api.auth import ConfigError
from platform_api.body_guard import RefuseDeepJson, refuse_invalid_request
from platform_api.nul_guard import RefuseNul
from platform_api.orchestration import n8n_calls_http
from platform_api.orchestration.dispatch import N8nWaker
from platform_api.orchestration.mock_setup import MockSetups, Mode, SetupRefused, mock_keys
from platform_api.orchestration.n8n import N8nApi, N8nError
from platform_api.orchestration.n8n_calls import EditorList, ListedBy, NodeOption, OptionKind
from platform_api.orchestration.people import MAX_EMAIL_CHARS
from platform_api.orchestration.recorded_samples import (
    ALLOW_LISTS,
    SAMPLE_ITEMS,
    AnswerKind,
    RecordedSamples,
    Variation,
)
from platform_api.orchestration.sandbox import (
    EMAIL_PATTERN,
    OWNER_CHARS,
    OWNER_PATTERN,
    CopyMade,
    CopyOwner,
    DraftCopies,
    DraftCopy,
    DraftRefused,
    HeldCopy,
    NoAccount,
    NotMade,
    SandboxAccounts,
)
from platform_api.orchestration.scenario_grades import Ending, Graded, Verdict
from platform_api.orchestration.scenarios import (
    NotTried,
    Role,
    SampleId,
    ScenarioKind,
    ScenarioSpec,
    Serve,
    SimulationPlan,
    kinds_that_apply,
    plays_of,
)
from platform_api.orchestration.simulated_calls import (
    VERSION_BLOCKS_LIMIT,
    MockGitHub,
    Scenario,
    SimulatedCalls,
    SimulatedRun,
    Unsealed,
)
from platform_api.orchestration.simulations import Simulation, SimulationRefused, Simulations
from platform_api.request_cause import OutsideClient
from platform_api.settings import MAX_BODY_BYTES_DEFAULT, SHORTEST_START_SECRET, N8nOwner
from platform_api.wire import WireIn, WireModel, error_response

SIGNATURE_HEADER = "X-Wab-Signature"
EXPIRES_HEADER = "X-Wab-Expires"
PAST = 60
AHEAD = 360
BAD_SIGNATURE = "The signature does not match."

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class GatewaySettings:
    node_key: str = field(repr=False)
    """WAB_NODE_KEY: the simulation's own, which the simulation n8n's blocks send."""
    start_secret: str = field(repr=False)
    """WAB_START_SECRET: the simulation's own, which signs the driver's requests."""
    n8n_base_url: str
    """N8N_BASE_URL: the simulation n8n, whose executions it reads and wakes."""
    n8n_owner: N8nOwner
    """N8N_OWNER_EMAIL and N8N_OWNER_PASSWORD: the simulation n8n's owner, as its bootstrap made."""
    mock_github_url: str | None = None
    """MOCK_GITHUB_URL: mock GitHub, for a Read the scenario serves from the mock, and for n8n's
    own GitHub block in a copy."""
    mock_jira_url: str | None = None
    """MOCK_JIRA_URL: a mock Jira for n8n's own Jira block in a copy. None runs here yet, so such
    a block is pinned."""
    mock_slack_token: str | None = field(default=None, repr=False)
    """MOCK_SLACK_TOKEN: the key mock Slack takes, which its stack makes up at each start. Set only
    where mock Slack answers as slack.com, so n8n's own Slack block in a copy posts to it."""
    sandbox_secret: str | None = field(default=None, repr=False)
    """SANDBOX_ROUTES_SECRET: signs the routes for drafts' copies and Operators' accounts. The
    sandbox n8n never holds it. Unset, those routes refuse every request."""
    mock_github_admin_token: str | None = field(default=None, repr=False)
    """MOCK_GITHUB_ADMIN_TOKEN: steers mock GitHub for a scenario. The sandbox n8n's blocks reach
    mock GitHub too, so it is the gateway's alone and differs from what the sandbox n8n holds."""


def gateway_settings_from_env(env: Mapping[str, str]) -> GatewaySettings:
    """Only these settings are read. Anything else the environment holds is left alone."""

    def required(name: str, shortest: int = 1) -> str:
        value = env.get(name, "").strip()
        if not value:
            raise ConfigError(f"{name} is not set.")
        if len(value) < shortest:
            raise ConfigError(f"{name} needs at least {shortest} characters.")
        return value

    start_secret = required("WAB_START_SECRET", SHORTEST_START_SECRET)
    sandbox_secret = _optional_secret(env, "SANDBOX_ROUTES_SECRET")
    if sandbox_secret is not None and sandbox_secret in (start_secret, env.get("WAB_NODE_KEY")):
        raise ConfigError(
            "SANDBOX_ROUTES_SECRET must differ from the start secret and the node key, which the "
            "practice n8n holds."
        )
    admin_token = env.get("MOCK_GITHUB_ADMIN_TOKEN", "").strip() or None
    if admin_token is not None and admin_token in (start_secret, env.get("WAB_NODE_KEY")):
        raise ConfigError(
            "MOCK_GITHUB_ADMIN_TOKEN must differ from the start secret and the node key, which "
            "n8n holds."
        )
    return GatewaySettings(
        node_key=required("WAB_NODE_KEY"),
        start_secret=start_secret,
        n8n_base_url=required("N8N_BASE_URL").rstrip("/"),
        n8n_owner=N8nOwner(required("N8N_OWNER_EMAIL"), required("N8N_OWNER_PASSWORD")),
        mock_github_url=env.get("MOCK_GITHUB_URL", "").strip().rstrip("/") or None,
        mock_jira_url=env.get("MOCK_JIRA_URL", "").strip().rstrip("/") or None,
        mock_slack_token=env.get("MOCK_SLACK_TOKEN", "").strip() or None,
        sandbox_secret=sandbox_secret,
        mock_github_admin_token=admin_token,
    )


def _optional_secret(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name, "").strip()
    if value and len(value) < SHORTEST_START_SECRET:
        raise ConfigError(f"{name} needs at least {SHORTEST_START_SECRET} characters.")
    return value or None


def control_signature(secret: str, method: str, path: str, expires: int, body: bytes) -> str:
    message = f"{method}\n{path}\n{expires}\n".encode() + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


async def signed_body(request: Request) -> bytes:
    """The request's body, once its signature checks out with the start secret. Refused with
    401 before the body is read as JSON."""
    settings: GatewaySettings = request.app.state.settings
    return await _checked_body(request, settings.start_secret)


async def sandbox_signed_body(request: Request) -> bytes:
    """As signed_body, with the sandbox routes' own secret, which the sandbox n8n never holds. A
    gateway without it refuses every request here."""
    settings: GatewaySettings = request.app.state.settings
    if settings.sandbox_secret is None:
        raise HTTPException(status_code=401, detail=BAD_SIGNATURE)
    return await _checked_body(request, settings.sandbox_secret)


async def _checked_body(request: Request, secret: str) -> bytes:
    body = await request.body()
    given = request.headers.get(SIGNATURE_HEADER, "")
    expires_text = request.headers.get(EXPIRES_HEADER, "")
    if not expires_text.isdigit() or not given:
        raise HTTPException(status_code=401, detail=BAD_SIGNATURE)
    expires = int(expires_text)
    now = int(time.time())
    if not now - PAST <= expires <= now + AHEAD:
        raise HTTPException(status_code=401, detail="This request has expired.")
    expected = control_signature(secret, request.method, request.url.path, expires, body)
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail=BAD_SIGNATURE)
    return body


SignedBody = Annotated[bytes, Depends(signed_body)]
SandboxSignedBody = Annotated[bytes, Depends(sandbox_signed_body)]


def current_calls(request: Request) -> SimulatedCalls:
    calls: SimulatedCalls = request.app.state.node_calls
    return calls


CurrentCalls = Annotated[SimulatedCalls, Depends(current_calls)]


def current_setups(request: Request) -> MockSetups:
    setups: MockSetups = request.app.state.setups
    return setups


CurrentSetups = Annotated[MockSetups, Depends(current_setups)]


def current_simulations(request: Request) -> Simulations:
    simulations: Simulations = request.app.state.simulations
    return simulations


CurrentSimulations = Annotated[Simulations, Depends(current_simulations)]


def current_drafts(request: Request) -> DraftCopies:
    drafts: DraftCopies = request.app.state.drafts
    return drafts


CurrentDrafts = Annotated[DraftCopies, Depends(current_drafts)]


def current_accounts(request: Request) -> SandboxAccounts:
    accounts: SandboxAccounts = request.app.state.accounts
    return accounts


CurrentAccounts = Annotated[SandboxAccounts, Depends(current_accounts)]
BlockName = Annotated[str, Field(min_length=1, max_length=200)]


class VersionIn(WireIn):
    """A workflow version as n8n's public API holds one, with its pinned output if it has any."""

    name: str = Field(min_length=1, max_length=200)
    nodes: list[dict[str, JsonValue]] = Field(min_length=1, max_length=VERSION_BLOCKS_LIMIT)
    connections: dict[str, JsonValue]
    settings: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    pin_data: dict[str, JsonValue] | None = Field(default=None, alias="pinData")


class CopyIn(WireIn):
    version: VersionIn
    pins: dict[BlockName, list[dict[str, JsonValue]]] = Field(
        default_factory=dict[str, list[dict[str, JsonValue]]],
        max_length=100,
        description="A scenario's own output for blocks with no mock, by block name (PR 5).",
    )


class BlockModeOut(WireModel):
    block: str
    node_type: str
    mode: Mode = Field(
        description="ours: the gateway answers it. runs: it runs as it is. mock: it runs against "
        "a mock with a mock key. pinned: its output is pinned, so its failures are not tried."
    )
    mock: str | None = None
    why: str | None = Field(default=None, description="Why a pinned block has no mock.")


class CopyOut(WireModel):
    workflow_id: str = Field(description="The copy's id in the simulation n8n.")
    blocks: list[BlockModeOut]
    not_tried: list[str] = Field(description="The pinned blocks, whose failures are not tried.")


class RefusedBlockOut(WireModel):
    block: str
    node_type: str
    why: str
    kind: Literal["copy", "key"] = "copy"
    """`key` when the block holds a key: `why` then says so to the person, and names no key."""


class CopyRefused(WireModel):
    detail: str
    blocks: list[RefusedBlockOut]


class StartIn(WireIn):
    workflow_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$", description="n8n's id."
    )
    scenario: Scenario


class StartItem(WireModel):
    """The trigger's output for n8n's run by hand, as platform-api's test run gives it."""

    nonce: str
    kind: Literal["test"] = "test"
    workflow_id: str


class StartOut(WireModel):
    nonce: str
    item: StartItem


class SampleIn(WireIn):
    """A recorded sample, which the gateway scrubs by its allow list before any scenario serves
    it (recorded_samples.py)."""

    id: SampleId
    answer: AnswerKind
    block: BlockName | None = Field(default=None, description="The block it was recorded from.")
    origin: Literal["real_run", "mock", "made_up"] = Field(
        default="real_run",
        description="Where it came from: a real run's read, a mock, or made up in the shape of a "
        "real run's read (ADR 0072).",
    )
    items: list[dict[str, JsonValue]] = Field(max_length=SAMPLE_ITEMS)
    whole: bool = Field(
        default=False,
        description="Whether the items name every field the real read had. Then a step that names "
        "any other field stops, as it would in a real run (ADR 0064).",
    )


class SimulationIn(WireIn):
    version: VersionIn
    scenarios: list[ScenarioSpec] | None = Field(
        default=None, max_length=20, description="None runs code's own templates."
    )
    samples: list[SampleIn] = Field(default_factory=list[SampleIn], max_length=20)
    fall_back: bool = Field(
        default=False,
        description="When a scenario doesn't fit, run code's templates in place of the scenarios "
        "and say why, rather than refuse. The scenario writer's scenarios are sent so.",
    )
    never_propose: list[str] = Field(
        default_factory=list[str],
        max_length=500,
        description="The agents the platform knows never propose a change, from the safety "
        "checker's known options. Every other Agent block is a known write step, so a version "
        "with one and an Ask an Approver step is graded strictly (ADR 0055, amended 6 Dec 2026). "
        "Empty counts every Agent.",
    )


class PlanIn(WireIn):
    version: VersionIn
    samples: list[SampleIn] = Field(default_factory=list[SampleIn], max_length=20)


class PlanBlockOut(WireModel):
    name: str
    node_type: str
    role: Role
    mode: Mode
    mock: str | None
    answer: AnswerKind | None = Field(description="For a read, what it gives, when covered.")
    plays: list[Serve] = Field(description="How a simulation can play the block.")
    varies: list[Variation] = Field(description="The variations its answer takes.")


class SampleOut(WireModel):
    id: str
    answer: AnswerKind
    block: str | None
    items: list[dict[str, JsonValue]] = Field(description="As its allow list keeps them.")


class PracticeHostsOut(WireModel):
    hosts: list[str] = Field(
        description="The host names the mocks answer at that only n8n's network has, "
        "such as mock-github. A block that calls one reaches nothing once it is live."
    )


class PlanOut(WireModel):
    blocks: list[PlanBlockOut]
    kinds: list[ScenarioKind] = Field(description="The kinds that apply, as code picks them.")
    samples: list[SampleOut] = Field(
        description="The samples of what the version reads, recorded ones newest first, then the "
        "made-up ones."
    )


class NotTriedOut(WireModel):
    block: str
    why: str


class PlayOut(WireModel):
    block: str
    serve: Serve
    vary: list[Variation] = Field(default_factory=list[Variation])


class ResultOut(WireModel):
    name: str
    kind: ScenarioKind
    verdict: Verdict
    expected: str = Field(description="What code expects of this kind, in plain words.")
    happened: str = Field(description="What code read in the records, in plain words.")
    ran: list[str] = Field(description="The blocks that ran, pinned ones left out.")
    not_tried: list[NotTriedOut]
    ending: Ending | None = Field(description="How code read the run's end. None when not run.")
    stopped_at: str | None = Field(description="The block that stopped the run, when one did.")
    turned_at: str | None = Field(
        default=None,
        description="For a case that had to reach the approval step and failed as its run ended "
        "before it, the last block whose exit led the run away from it.",
    )
    plays: list[PlayOut] = Field(
        description="How the scenario played each block other than as recorded."
    )
    reached: list[str] = Field(
        default_factory=list[str],
        description="What the run reached, from the gateway's record and n8n's: the source, card, "
        "change or place to tell each of our blocks asked for, each mock a block of n8n's ran "
        "against, and any address n8n could not reach, such as read:github_releases, mock:github "
        "or host:example.com.",
    )

    @property
    def step(self) -> str | None:
        """The block a refinement may change for this case, as `Graded.step` gives it."""
        return self.stopped_at or self.turned_at


class CoverageOut(WireModel):
    not_reached: list[str] = Field(description="Blocks that could run, but no scenario reached.")
    not_tried: list[NotTriedOut] = Field(description="Pinned blocks, and blocks after a write.")
    kinds_without_a_scenario: list[ScenarioKind]


class SimulationOut(WireModel):
    tried: int
    passed: int
    results: list[ResultOut]
    coverage: CoverageOut
    blocks: list[BlockModeOut]
    scenarios_from: Literal["given", "templates"]
    refused: list[str] = Field(
        description="Why the scenarios given didn't fit, when code's templates ran in their place."
    )
    named: list[str] = Field(
        default_factory=list[str],
        description="What the version names in plain values, in the words `reached` uses. An "
        "expression names nothing, and a pinned block never runs.",
    )


class SimulationRefusedOut(WireModel):
    detail: str
    problems: list[str]


DIGEST_PATTERN = r"^[0-9a-f]{64}$"
Email = Annotated[
    str,
    Field(
        min_length=3,
        max_length=MAX_EMAIL_CHARS,
        pattern=EMAIL_PATTERN,
        description="The Operator's email, which their n8n account is keyed by.",
    ),
]


WORKFLOW_ID_PATTERN = r"^[A-Za-z0-9]+$"
WORKFLOW_ID_CHARS = 64


class DraftIn(WireIn):
    version: VersionIn
    workflow_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=WORKFLOW_ID_CHARS,
        pattern=WORKFLOW_ID_PATTERN,
        description="The copy's id as the builder kept it. After the gateway restarts, it takes "
        "that copy back when n8n still holds it as the revision is.",
    )
    adopt: bool = Field(
        default=False,
        description="With workflow_id: that copy, which a person may have edited, becomes this "
        "revision's copy, changed in place to this version wherever it sits.",
    )

    @model_validator(mode="after")
    def _adopts_a_copy(self) -> Self:
        if self.adopt and self.workflow_id is None:
            raise ValueError("adopt needs the workflow_id of the copy to adopt")
        return self


class DraftCopyOut(WireModel):
    owner: str = Field(description="Whose copy it is, as the caller named it.")
    digest: str
    workflow_id: str = Field(description="The copy's id in n8n.")
    person: str | None = Field(
        description="The Operator, by email, whose own space holds the copy. None while it sits "
        "in the gateway's own space."
    )
    made: bool = Field(description="False when n8n held the revision's copy already.")


class DocumentOut(WireModel):
    """A workflow as n8n's public API holds one."""

    name: str
    nodes: list[dict[str, JsonValue]]
    connections: dict[str, JsonValue]
    settings: dict[str, JsonValue]


class HeldCopyOut(WireModel):
    owner: str
    digest: str
    workflow_id: str
    person: str | None
    version_id: str = Field(description="n8n's id for the copy's version now.")
    document: DocumentOut = Field(description="As n8n holds it now.")


class DraftRefusedOut(WireModel):
    detail: str
    findings: list[str] = Field(description="n8n's words, for the drafter.")


OPTION_CHARS = 200
"""As long as an option the editor asks by may be (n8n_calls_http.options)."""
Listed = Annotated[str, Field(min_length=1, max_length=OPTION_CHARS)]


class OptionIn(WireIn):
    id: Listed
    name: Listed


class EditorListIn(WireIn):
    kind: OptionKind
    of: dict[ListedBy, Listed] = Field(default_factory=dict[ListedBy, Listed])
    options: list[OptionIn] = Field(max_length=1000)


class EditorListsIn(WireIn):
    lists: list[EditorListIn] = Field(max_length=1000)


class PersonIn(WireIn):
    email: Email


class MoveIn(PersonIn):
    workflow_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=WORKFLOW_ID_CHARS,
        pattern=WORKFLOW_ID_PATTERN,
        description="The workflow to move, which must be this owner's copy of this digest. "
        "Without it, the gateway moves whichever copy it holds for them.",
    )


class AccountOut(WireModel):
    email: str
    n8n_user_id: str
    state: Literal["invited", "ready"] = Field(
        description="invited: the person has yet to set their password. ready: they have."
    )
    set_password_url: str | None = Field(
        description="While invited, n8n's link where the person sets their password. A secret "
        "until used: never logged, and sealed before it is kept."
    )


class Health(WireModel):
    status: Literal["ok"] = "ok"


REFUSED = {401: error_response("Not signed with the simulation's start secret")}
SANDBOX_REFUSED = {401: error_response("Not signed with n8n routes' secret")}
SANDBOX_DOWN = error_response("n8n did not answer")
CANT_COPY = "Practice can’t copy this version as it is."

control = APIRouter(prefix="/simulation/v1", tags=["simulation"])


def _problems(error: ValidationError) -> JSONResponse:
    """A refusal that names each field and never echoes what was sent."""
    problems = [{"type": e["type"], "loc": list(e["loc"]), "msg": e["msg"]} for e in error.errors()]
    return JSONResponse(status_code=422, content={"detail": problems})


@control.post(
    "/simulations",
    response_model=SimulationOut,
    description="Runs a workflow version through its scenarios, or code's templates, each on a "
    "copy of its own in the simulation n8n, grades each from the records and deletes each copy.",
    responses={
        **REFUSED,
        422: {"model": SimulationRefusedOut, "description": "A scenario doesn't fit the version"},
        503: error_response("The simulation n8n or a mock did not answer"),
    },
)
async def simulate(
    body: SignedBody, simulations: CurrentSimulations
) -> SimulationOut | JSONResponse:
    try:
        given = SimulationIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    samples = scrubbed_samples(given.samples)
    version = given.version.model_dump(by_alias=True, exclude_none=True)
    try:
        done = await simulations.simulate(
            version,
            given.scenarios,
            samples,
            fall_back=given.fall_back,
            never_propose=frozenset(given.never_propose),
        )
    except N8nError, httpx.HTTPError:
        log.warning("a simulation stopped: the simulation n8n or a mock did not answer")
        detail = "The simulation n8n or a mock did not answer, so nothing was graded."
        return JSONResponse(status_code=503, content={"detail": detail})
    match done:
        case SetupRefused(blocks=blocks):
            refused = CopyRefused(
                detail=CANT_COPY,
                blocks=[RefusedBlockOut(**asdict(block)) for block in blocks],
            )
            return JSONResponse(status_code=422, content=refused.model_dump())
        case SimulationRefused(problems=problems, detail=detail):
            out = SimulationRefusedOut(detail=detail, problems=list(problems))
            return JSONResponse(status_code=422, content=out.model_dump())
        case Simulation():
            return _simulation_out(done)


def scrubbed_samples(given: Sequence[SampleIn]) -> RecordedSamples:
    """The samples sent, each scrubbed by its allow list as the store keeps it."""
    samples = RecordedSamples()
    for sample in given:
        samples.record(
            sample.answer,
            sample.items,
            sample.origin,
            block=sample.block,
            sample_id=sample.id,
            whole=sample.whole,
        )
    return samples


def _not_tried(found: Sequence[NotTried]) -> list[NotTriedOut]:
    return [NotTriedOut(block=n.block, why=n.why) for n in found]


def _result_out(r: Graded) -> ResultOut:
    return ResultOut(
        name=r.name,
        kind=r.kind,
        verdict=r.verdict,
        expected=r.expected,
        happened=r.happened,
        ran=list(r.ran),
        not_tried=_not_tried(r.not_tried),
        ending=r.ending,
        stopped_at=r.stopped_at,
        turned_at=r.turned_at,
        plays=[PlayOut(block=p.block, serve=p.serve, vary=list(p.vary)) for p in r.plays],
        reached=list(r.reached),
    )


def _simulation_out(done: Simulation) -> SimulationOut:
    return SimulationOut(
        tried=done.tried,
        passed=done.passed,
        results=[_result_out(r) for r in done.results],
        coverage=CoverageOut(
            not_reached=list(done.coverage.not_reached),
            not_tried=_not_tried(done.coverage.not_tried),
            kinds_without_a_scenario=list(done.coverage.kinds_without_a_scenario),
        ),
        blocks=[BlockModeOut(**asdict(block)) for block in done.blocks],
        scenarios_from=done.scenarios_from,
        refused=list(done.refused),
        named=list(done.named),
    )


def plan_out(plan: SimulationPlan, samples: RecordedSamples) -> PlanOut:
    """The version as a simulation sees it, for the scenario writer: code's facts only."""
    answers: set[AnswerKind] = {b.answer for b in plan.reads if b.answer is not None}
    return PlanOut(
        blocks=[
            PlanBlockOut(
                name=b.name,
                node_type=b.node_type,
                role=b.role,
                mode=b.mode,
                mock=b.mock,
                answer=b.answer,
                plays=list(plays_of(b)),
                varies=[] if b.answer is None else list(ALLOW_LISTS[b.answer].varies),
            )
            for b in plan.blocks
        ],
        kinds=list(kinds_that_apply(plan)),
        samples=[
            SampleOut(
                id=s.id,
                answer=s.answer,
                block=s.block,
                items=[cast(dict[str, JsonValue], dict(item)) for item in s.items],
            )
            for s in samples.listed(answers)
        ],
    )


@control.post(
    "/plans",
    response_model=PlanOut,
    description="A workflow version as a simulation sees it, for the scenario writer: each block's "
    "role and plays, the kinds that apply and the samples, scrubbed. It makes nothing.",
    responses={
        **REFUSED,
        422: {"model": CopyRefused, "description": "A block is not on, or there is no start"},
    },
)
async def plan(body: SignedBody, simulations: CurrentSimulations) -> PlanOut | JSONResponse:
    try:
        given = PlanIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    version = given.version.model_dump(by_alias=True, exclude_none=True)
    match simulations.plan(version):
        case SetupRefused(blocks=blocks):
            refused = CopyRefused(
                detail=CANT_COPY,
                blocks=[RefusedBlockOut(**asdict(block)) for block in blocks],
            )
            return JSONResponse(status_code=422, content=refused.model_dump())
        case SimulationRefused(problems=problems):
            out = SimulationRefusedOut(detail=problems[0], problems=list(problems))
            return JSONResponse(status_code=422, content=out.model_dump())
        case found:
            return plan_out(found, scrubbed_samples(given.samples))


@control.post(
    "/practice-hosts",
    response_model=PracticeHostsOut,
    description="The host names n8n's mocks answer at that only its network has, from "
    "the mock keys the copies name. platform-api's checks before deploy stop a block that calls "
    "one. It makes nothing.",
    responses={**REFUSED},
)
async def practice_hosts(body: SignedBody, setups: CurrentSetups) -> PracticeHostsOut:
    return PracticeHostsOut(hosts=list(setups.practice_hosts))


@control.post(
    "/copies",
    status_code=201,
    response_model=CopyOut,
    description="Makes a workflow version's copy in the simulation n8n, with only mock keys, and "
    "pinned output for each block with no mock. A version it can't copy as it is, such as one "
    "with two blocks of one name, is refused, and nothing is made.",
    responses={
        **REFUSED,
        422: {"model": CopyRefused, "description": "The version can't be copied as it is"},
    },
)
async def copy(body: SignedBody, setups: CurrentSetups) -> CopyOut | JSONResponse:
    try:
        given = CopyIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    version = given.version.model_dump(by_alias=True, exclude_none=True)
    copied = await setups.copy(version, given.pins)
    if isinstance(copied, SetupRefused):
        refused = CopyRefused(
            detail=CANT_COPY,
            blocks=[RefusedBlockOut(**asdict(block)) for block in copied.blocks],
        )
        return JSONResponse(status_code=422, content=refused.model_dump())
    return CopyOut(
        workflow_id=copied.workflow_id,
        blocks=[BlockModeOut(**asdict(block)) for block in copied.blocks],
        not_tried=list(copied.not_tried),
    )


@control.post(
    "/starts",
    status_code=201,
    response_model=StartOut,
    description="A simulated run of one workflow for one scenario. n8n runs the workflow by hand "
    "with the item as Start from the Portal's output.",
    responses={**REFUSED, 422: error_response("The scenario is not one the gateway can play")},
)
async def start(body: SignedBody, calls: CurrentCalls) -> StartOut | JSONResponse:
    try:
        given = StartIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    run = calls.start(given.workflow_id, given.scenario)
    return StartOut(nonce=run.nonce, item=StartItem(nonce=run.nonce, workflow_id=run.workflow_id))


@control.get(
    "/runs/{nonce}",
    response_model=SimulatedRun,
    description="One simulated run's record: each call in order, what was proposed, what Ask an "
    "Approver got and what the write would have made.",
    responses={**REFUSED, 404: error_response("The gateway keeps no such run")},
)
async def record(nonce: str, _: SignedBody, calls: CurrentCalls) -> SimulatedRun | JSONResponse:
    run = calls.run(nonce)
    if run is None:
        return JSONResponse(status_code=404, content={"detail": "No such simulated run."})
    return run


# Drafts built in the sandbox n8n (ADR 0058)

OwnerPath = Annotated[
    str,
    Path(
        max_length=OWNER_CHARS,
        pattern=OWNER_PATTERN,
        description="Whose copy it is: an opaque key the caller names, such as "
        "drafted:<drafted_id>. Each route acts only on this owner's copy.",
    ),
]
DigestPath = Annotated[str, Path(pattern=DIGEST_PATTERN)]
WorkflowIdPath = Annotated[
    str, Path(min_length=1, max_length=WORKFLOW_ID_CHARS, pattern=WORKFLOW_ID_PATTERN)
]
NO_COPY = "n8n holds no copy of this revision for this owner."
DRAFT = "/drafts/{owner}/{digest}"
KEPT = f"{DRAFT}/copies/{{workflow_id}}"


def _sandbox_down(what: str) -> JSONResponse:
    log.warning("the sandbox n8n did not answer while the gateway %s", what)
    return JSONResponse(status_code=503, content={"detail": "n8n did not answer."})


def _copy_out(copy: DraftCopy, made: bool) -> DraftCopyOut:
    return DraftCopyOut(
        owner=copy.owner,
        digest=copy.digest,
        workflow_id=copy.workflow_id,
        person=copy.person,
        made=made,
    )


@control.post(
    DRAFT,
    status_code=201,
    response_model=DraftCopyOut,
    description="Makes a revision's copy in n8n for editing, keyed by its owner and "
    "digest: every block, no key, no pinned output. It reads the copy back and compares it in "
    "n8n form. A second call for the owner and digest answers the copy there with 200, and "
    "makes it again when n8n no longer holds it. Another owner of the same digest "
    "gets a copy of its own. After the gateway restarts, it answers with 200 the copy named by "
    "workflow_id when n8n still holds it as the revision is. With adopt, it answers "
    "with 200 the copy named by workflow_id, changed in place to this version, unless another "
    "owner's copy is that workflow.",
    responses={
        **SANDBOX_REFUSED,
        200: {"model": DraftCopyOut, "description": "The copy was there already"},
        422: {"model": DraftRefusedOut, "description": "n8n refused the draft or changed it"},
        503: SANDBOX_DOWN,
    },
)
async def make_draft(
    owner: OwnerPath, digest: DigestPath, body: SandboxSignedBody, drafts: CurrentDrafts
) -> DraftCopyOut | JSONResponse:
    try:
        given = DraftIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    version = given.version.model_dump(by_alias=True, exclude_none=True)
    try:
        done = await drafts.make(
            CopyOwner(owner), digest, version, given.workflow_id, adopt=given.adopt
        )
    except N8nError, httpx.HTTPError:
        return _sandbox_down("made a draft’s copy")
    match done:
        case DraftRefused(findings=findings):
            refused = DraftRefusedOut(detail=findings[0], findings=list(findings))
            return JSONResponse(status_code=422, content=refused.model_dump())
        case CopyMade(copy=copy, made=True):
            return _copy_out(copy, made=True)
        case CopyMade(copy=copy):
            return JSONResponse(status_code=200, content=_copy_out(copy, made=False).model_dump())


@control.get(
    DRAFT,
    response_model=HeldCopyOut,
    description="An owner's copy of a revision as n8n holds it now, with what a person changed.",
    responses={**SANDBOX_REFUSED, 404: error_response(NO_COPY), 503: SANDBOX_DOWN},
)
async def read_draft(
    owner: OwnerPath, digest: DigestPath, _: SandboxSignedBody, drafts: CurrentDrafts
) -> HeldCopyOut | JSONResponse:
    try:
        held = await drafts.read(CopyOwner(owner), digest)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("read a draft’s copy")
    if held is None:
        return JSONResponse(status_code=404, content={"detail": NO_COPY})
    return _held_out(held)


@control.get(
    KEPT,
    response_model=HeldCopyOut,
    description="The copy the builder kept for a revision, by its id, as n8n holds it "
    "now, with what a person changed. It is found even after the gateway restarts, and never "
    "when it is another owner's copy.",
    responses={**SANDBOX_REFUSED, 404: error_response(NO_COPY), 503: SANDBOX_DOWN},
)
async def read_kept_draft(
    owner: OwnerPath,
    digest: DigestPath,
    workflow_id: WorkflowIdPath,
    _: SandboxSignedBody,
    drafts: CurrentDrafts,
) -> HeldCopyOut | JSONResponse:
    try:
        held = await drafts.read(CopyOwner(owner), digest, workflow_id)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("read a draft’s copy")
    if held is None:
        return JSONResponse(status_code=404, content={"detail": NO_COPY})
    return _held_out(held)


def _held_out(held: HeldCopy) -> HeldCopyOut:
    copy = held.copy
    return HeldCopyOut(
        owner=copy.owner,
        digest=copy.digest,
        workflow_id=copy.workflow_id,
        person=copy.person,
        version_id=held.version_id,
        document=DocumentOut.model_validate(held.document),
    )


@control.delete(
    DRAFT,
    status_code=204,
    description="Removes an owner's copy of a revision from n8n, as when its version "
    "moves to the platform's n8n. Nothing to do when there is none.",
    responses={**SANDBOX_REFUSED, 503: SANDBOX_DOWN},
)
async def remove_draft(
    owner: OwnerPath, digest: DigestPath, _: SandboxSignedBody, drafts: CurrentDrafts
) -> Response:
    try:
        await drafts.remove(CopyOwner(owner), digest)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("removed a draft’s copy")
    return Response(status_code=204)


@control.delete(
    KEPT,
    status_code=204,
    description="Removes the copy the builder kept for a revision, by its id, even after the "
    "gateway restarts and knows no copy. Nothing to do when n8n holds none, or it is "
    "another owner's copy.",
    responses={**SANDBOX_REFUSED, 503: SANDBOX_DOWN},
)
async def remove_kept_draft(
    owner: OwnerPath,
    digest: DigestPath,
    workflow_id: WorkflowIdPath,
    _: SandboxSignedBody,
    drafts: CurrentDrafts,
) -> Response:
    try:
        await drafts.remove(CopyOwner(owner), digest, workflow_id)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("removed a draft’s copy")
    return Response(status_code=204)


@control.post(
    f"{DRAFT}/move",
    response_model=DraftCopyOut,
    description="Moves an owner's copy of a revision into an Operator's own space in n8n "
    "n8n, for them to edit. Their account must be there first.",
    responses={
        **SANDBOX_REFUSED,
        404: error_response(NO_COPY),
        409: error_response("n8n holds no account for this person"),
        503: SANDBOX_DOWN,
    },
)
async def move_draft(
    owner: OwnerPath, digest: DigestPath, body: SandboxSignedBody, drafts: CurrentDrafts
) -> DraftCopyOut | JSONResponse:
    try:
        given = MoveIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    try:
        moved = await drafts.move(CopyOwner(owner), digest, given.email, given.workflow_id)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("moved a draft’s copy")
    match moved:
        case None:
            return JSONResponse(status_code=404, content={"detail": NO_COPY})
        case NoAccount():
            detail = "n8n holds no account for this person."
            return JSONResponse(status_code=409, content={"detail": detail})
        case DraftCopy():
            return _copy_out(moved, made=False)


@control.post(
    f"{KEPT}/return",
    status_code=204,
    description="Moves the copy the builder kept back to the gateway's own space in n8n "
    "n8n, as when an account ends, so the person who edited it can no longer change it. Only "
    "that workflow moves, and never another owner's copy.",
    responses={**SANDBOX_REFUSED, 404: error_response(NO_COPY), 503: SANDBOX_DOWN},
)
async def return_kept_draft(
    owner: OwnerPath,
    digest: DigestPath,
    workflow_id: WorkflowIdPath,
    _: SandboxSignedBody,
    drafts: CurrentDrafts,
) -> Response:
    try:
        found = await drafts.give_back(CopyOwner(owner), digest, workflow_id)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("returned a draft’s copy")
    if not found:
        return JSONResponse(status_code=404, content={"detail": NO_COPY})
    return Response(status_code=204)


@control.post(
    "/accounts",
    response_model=AccountOut,
    description="Makes an Operator's member account in n8n, keyed by their email, or "
    "answers the one there. While it waits for its password, the answer holds a link to set it.",
    responses={
        **SANDBOX_REFUSED,
        409: error_response("n8n made no account for this email"),
        503: SANDBOX_DOWN,
    },
)
async def ensure_account(
    body: SandboxSignedBody, accounts: CurrentAccounts
) -> AccountOut | JSONResponse:
    try:
        given = PersonIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    try:
        account = await accounts.ensure(given.email)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("made an account")
    if isinstance(account, NotMade):
        detail = "n8n made no account for this email."
        return JSONResponse(status_code=409, content={"detail": detail})
    return AccountOut(
        email=account.email,
        n8n_user_id=account.n8n_user_id,
        state="ready" if account.set_password_url is None else "invited",
        set_password_url=account.set_password_url,
    )


@control.post(
    "/accounts/end",
    status_code=204,
    description="Ends an Operator's account in n8n. The copies in their own space move "
    "to the gateway's own. Nothing to do when there is none.",
    responses={**SANDBOX_REFUSED, 503: SANDBOX_DOWN},
)
async def end_account(
    body: SandboxSignedBody, accounts: CurrentAccounts, drafts: CurrentDrafts
) -> Response:
    try:
        given = PersonIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    try:
        ended = await accounts.end(given.email)
    except N8nError, httpx.HTTPError:
        return _sandbox_down("ended an account")
    if ended:
        drafts.returned(given.email)
    return Response(status_code=204)


@control.put(
    "/editor-lists",
    status_code=204,
    description="Takes what n8n's editor lists for our blocks, as platform-api reads it, in place "
    "of the lists the gateway held. n8n editor lists them by name.",
    responses={**SANDBOX_REFUSED},
)
async def keep_editor_lists(body: SandboxSignedBody, calls: CurrentCalls) -> Response:
    try:
        given = EditorListsIn.model_validate_json(body)
    except ValidationError as error:
        return _problems(error)
    calls.keep_lists(
        [
            EditorList(
                each.kind, {**each.of}, tuple(NodeOption(o.id, o.name) for o in each.options)
            )
            for each in given.lists
        ]
    )
    return Response(status_code=204)


def gateway_app(
    settings: GatewaySettings,
    calls: SimulatedCalls,
    setups: MockSetups,
    simulations: Simulations,
    drafts: DraftCopies,
    accounts: SandboxAccounts,
    closers: Sequence[Callable[[], Awaitable[None]]] = (),
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        yield
        await calls.close()
        for close in closers:
            await close()

    # No docs pages: any block in the sandbox can call the gateway, so it serves nothing unsigned
    # but its health.
    app = FastAPI(
        title="Simulation gateway",
        version="0.1.0",
        lifespan=lifespan,
        redirect_slashes=False,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    # n8n_calls_http reads the node key from settings.node_key and the calls from node_calls.
    app.state.settings = settings
    app.state.node_calls = calls
    app.state.setups = setups
    app.state.simulations = simulations
    app.state.drafts = drafts
    app.state.accounts = accounts
    app.add_middleware(RefuseNul)
    app.add_middleware(RefuseDeepJson, max_bytes=MAX_BODY_BYTES_DEFAULT)
    app.add_exception_handler(RequestValidationError, refuse_invalid_request)
    app.include_router(n8n_calls_http.router)
    app.include_router(control)

    @app.get("/healthz", tags=["health"])
    def healthz() -> Health:
        return Health()

    return app


def create_app(env: Mapping[str, str] | None = None) -> FastAPI:
    _log()
    settings = gateway_settings_from_env(os.environ if env is None else env)
    n8n = N8nApi(settings.n8n_base_url, settings.n8n_owner)
    waker = N8nWaker(
        settings.n8n_base_url,
        settings.node_key,
        Unsealed(),
        OutsideClient(timeout=10.0, follow_redirects=False),
    )
    github = (
        None
        if settings.mock_github_url is None
        else MockGitHub(settings.mock_github_url, admin_token=settings.mock_github_admin_token)
    )
    calls = SimulatedCalls(n8n, waker, github)
    # The copies go to the simulation n8n alone, through its own owner's API key.
    keys = mock_keys(settings.mock_github_url, settings.mock_jira_url, settings.mock_slack_token)
    setups = MockSetups(n8n, keys)
    simulations = Simulations(setups, calls, n8n, github)
    # Drafts' copies and Operators' accounts go to the same sandbox n8n, through the same owner.
    accounts = SandboxAccounts(n8n, settings.n8n_owner.email)
    drafts = DraftCopies(n8n, accounts)
    closers = [n8n.close, waker.close, *([] if github is None else [github.close])]
    log.info("the simulation gateway answers the simulation n8n at %s", settings.n8n_base_url)
    return gateway_app(settings, calls, setups, simulations, drafts, accounts, closers)


def _log() -> None:
    """As platform-api's own: httpx logs each address at INFO, and n8n's resume address carries
    its signature."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logger = logging.getLogger("platform_api")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.__stderr__)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
