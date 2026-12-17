"""platform-api's side of a simulation (ADR 0054, PR 7). It sends one workflow version to the
simulation gateway's signed routes and reads back code's grades. It never reaches the simulation
n8n itself, and holds only the gateway's address and the simulation's start secret.

Without the model setting, the gateway runs code's six templates and no model is asked, so a
simulation costs nothing. With it, the scenario writer writes the scenarios from the version's
plan and they go with fall_back, so code's templates run in place of any that don't fit, and the
explainer explains each failed scenario in one sentence code writes (simulation_model.py). The
grade stays the verdict.

A simulation is not a run: nothing here writes a run or an activity event.

The same client reaches the gateway's routes for drafts built in the sandbox n8n (ADR 0058): a
revision's copy there, kept by its owner and digest, and each Operator's account there. It signs
those with the sandbox routes' own secret, which the sandbox n8n never holds, as people sign in to
its editor."""

import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Final, Protocol
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from platform_api.orchestration.n8n_calls import EditorList
from platform_api.orchestration.recorded_samples import Sample
from platform_api.orchestration.sandbox import CopyOwner
from platform_api.orchestration.scenario_grades import WAIT_LIMIT_SECONDS
from platform_api.orchestration.scenarios import KINDS, ScenarioSpec
from platform_api.orchestration.simulation_gateway import (
    AHEAD,
    EXPIRES_HEADER,
    SIGNATURE_HEADER,
    AccountOut,
    CopyRefused,
    DraftCopyOut,
    DraftRefusedOut,
    HeldCopyOut,
    PlanOut,
    PracticeHostsOut,
    ResultOut,
    SimulationOut,
    control_signature,
)
from platform_api.request_cause import OutsideClient

log = logging.getLogger(__name__)

SIMULATION_SECONDS: Final = len(KINDS) * WAIT_LIMIT_SECONDS + 120
"""The most a whole simulation takes: each kind's wait for its run to end, and two minutes for
the copies, the plan and the explainer."""
DIDNT_ANSWER: Final = "The practice copies didn’t answer, so nothing was tried."
CANT_RUN: Final = "Nothing was tried. Practice copies can’t run {blocks}."
DONT_FIT: Final = "Nothing was tried. The cases don’t fit this version."
VERSION_FIELDS: Final = ("name", "nodes", "connections", "settings")
"""What a simulation reads of a version. Its pinned output never goes: a copy takes only a
scenario's (ADR 0054, PR 5)."""
DRAFT_SECONDS: Final = 60.0
"""The most a call about a draft's copy or an account takes: a few calls to the sandbox n8n."""
DRAFTS: Final = "/simulation/v1/drafts"
ACCOUNTS: Final = "/simulation/v1/accounts"
EDITOR_LISTS: Final = "/simulation/v1/editor-lists"
PRACTICE_HOSTS: Final = "/simulation/v1/practice-hosts"
NOT_TAKEN: Final = "n8n can’t take this draft as it is."


@dataclass(frozen=True)
class NotSimulated:
    """Why nothing was tried, in words the card shows, and whether trying again may help."""

    words: str
    again: bool


@dataclass(frozen=True)
class Simulated:
    out: SimulationOut
    notes: Mapping[str, str] = field(default_factory=dict[str, str])
    """The explainer's sentence for each failed scenario it explained, by the scenario's name."""


@dataclass(frozen=True)
class SandboxRefused:
    """The sandbox n8n refused a draft, or kept something other than what was sent, so no copy
    is left. The findings are n8n's words, which go back to the drafter (ADR 0058, decision 1)."""

    findings: tuple[str, ...]


@dataclass(frozen=True)
class NoSandboxAccount:
    """The sandbox n8n holds no account for the person, or made none."""


@dataclass(frozen=True)
class SandboxDidntAnswer:
    """The gateway or the sandbox n8n did not answer as it should. Trying again may help."""


class Gateway(Protocol):
    async def plan(self, version: Mapping[str, Any]) -> PlanOut | NotSimulated: ...

    async def simulate(
        self,
        version: Mapping[str, Any],
        scenarios: Sequence[ScenarioSpec] | None = None,
        *,
        fall_back: bool = False,
        never_propose: frozenset[str] = frozenset(),
    ) -> SimulationOut | NotSimulated: ...


class Writing(Protocol):
    """The scenario writer and the explainer, as SimulationModel asks them."""

    async def write(self, plan: PlanOut) -> list[ScenarioSpec] | None: ...

    async def explain(self, results: Sequence[ResultOut]) -> dict[str, str]: ...


def version_of(document: Mapping[str, Any]) -> dict[str, Any]:
    return {name: document[name] for name in VERSION_FIELDS if name in document}


def _quoted(names: Sequence[str]) -> str:
    quoted = [f"“{name}”" for name in names]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} or {quoted[-1]}"


class SimulationClient:
    """The gateway's control routes: a simulation's signed with the simulation's start secret,
    and a draft's copy's and an account's with the sandbox routes' secret."""

    def __init__(
        self,
        base_url: str,
        start_secret: str,
        sandbox_secret: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = SIMULATION_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._secret = start_secret
        self._sandbox_secret = sandbox_secret
        self._client = client or OutsideClient(timeout=timeout)
        self._clock = clock
        self._practice: frozenset[str] | None = None

    async def close(self) -> None:
        await self._client.aclose()

    async def practice_hosts(self) -> frozenset[str] | None:
        """The hosts only the sandbox reaches, or None when the gateway didn't answer. Kept once
        read, since they come from the gateway's own settings."""
        if self._practice is None:
            answer = await self._post(PRACTICE_HOSTS, {})
            if isinstance(answer, NotSimulated):
                return None
            try:
                self._practice = frozenset(
                    PracticeHostsOut.model_validate_json(answer.content).hosts
                )
            except ValidationError:
                log.warning(
                    "the simulation gateway answered practice hosts platform-api can't read"
                )
                return None
        return self._practice

    async def plan(self, version: Mapping[str, Any]) -> PlanOut | NotSimulated:
        answer = await self._post("/simulation/v1/plans", {"version": version_of(version)})
        if isinstance(answer, NotSimulated):
            return answer
        try:
            return PlanOut.model_validate_json(answer.content)
        except ValidationError:
            log.warning("the simulation gateway answered a plan platform-api can't read")
            return NotSimulated(DIDNT_ANSWER, again=True)

    async def simulate(
        self,
        version: Mapping[str, Any],
        scenarios: Sequence[ScenarioSpec] | None = None,
        *,
        fall_back: bool = False,
        never_propose: frozenset[str] = frozenset(),
        samples: Sequence[Sample] = (),
    ) -> SimulationOut | NotSimulated:
        """`never_propose` names the agents the platform knows never propose, so the gateway's
        grader counts the same Agents as known write steps as the safety checker does. A read that
        names no sample is served the last of `samples` from its block."""
        body = {
            "version": version_of(version),
            "scenarios": None
            if scenarios is None
            else [s.model_dump(mode="json") for s in scenarios],
            "fall_back": fall_back,
            "never_propose": sorted(never_propose),
            "samples": [asdict(sample) for sample in samples],
        }
        answer = await self._post("/simulation/v1/simulations", body)
        if isinstance(answer, NotSimulated):
            return answer
        try:
            return SimulationOut.model_validate_json(answer.content)
        except ValidationError:
            log.warning("the simulation gateway answered a simulation platform-api can't read")
            return NotSimulated(DIDNT_ANSWER, again=True)

    async def make_draft_copy(
        self,
        owner: CopyOwner,
        digest: str,
        version: Mapping[str, Any],
        workflow_id: str | None = None,
        *,
        adopt: bool = False,
    ) -> DraftCopyOut | SandboxRefused | SandboxDidntAnswer:
        """The owner's copy of the revision in the sandbox n8n, made once for its digest (ADR
        0058). With `workflow_id`, the copy's id as the builder kept it, a gateway that restarted
        takes that copy back rather than make a second one. With `adopt` too, that copy, which a
        person may have edited, becomes this revision's, changed in place to it."""
        body: dict[str, Any] = {"version": version_of(version)}
        if workflow_id is not None:
            body["workflow_id"] = workflow_id
            if adopt:
                body["adopt"] = True
        answer = await self._sandbox("POST", _copy_path(owner, digest), body, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 422:
            try:
                refused = DraftRefusedOut.model_validate_json(answer.content)
            except ValidationError:
                log.warning("the simulation gateway could not take a draft")
                return SandboxRefused((NOT_TAKEN,))
            return SandboxRefused(tuple(refused.findings))
        return _answered(DraftCopyOut, answer, 200, 201)

    async def draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> HeldCopyOut | SandboxDidntAnswer | None:
        """The owner's copy of the revision as the sandbox n8n holds it now. With `workflow_id`,
        the copy the builder kept, found by its id even after the gateway restarts. None when it
        holds none."""
        path = _copy_path(owner, digest, workflow_id)
        answer = await self._sandbox("GET", path, None, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 404:
            return None
        return _answered(HeldCopyOut, answer, 200)

    async def remove_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str | None = None
    ) -> SandboxDidntAnswer | None:
        """With `workflow_id`, the copy the builder kept, removed by its id, so a gateway that
        restarted and knows no copy leaves none behind."""
        path = _copy_path(owner, digest, workflow_id)
        answer = await self._sandbox("DELETE", path, None, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 204:
            return None
        _didnt_answer(answer)
        return SandboxDidntAnswer()

    async def move_draft_copy(
        self, owner: CopyOwner, digest: str, email: str, workflow_id: str | None = None
    ) -> DraftCopyOut | NoSandboxAccount | SandboxDidntAnswer | None:
        """Moves the owner's copy of the revision into the person's own space in the sandbox
        n8n. With `workflow_id`, only that workflow, and only while it is this owner's copy of
        this digest. None when it holds no such copy."""
        path = f"{_copy_path(owner, digest)}/move"
        body = (
            {"email": email}
            if workflow_id is None
            else {"email": email, "workflow_id": workflow_id}
        )
        answer = await self._sandbox("POST", path, body, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 404:
            return None
        if answer is not None and answer.status_code in (409, 422):
            return NoSandboxAccount()
        return _answered(DraftCopyOut, answer, 200)

    async def return_draft_copy(
        self, owner: CopyOwner, digest: str, workflow_id: str
    ) -> SandboxDidntAnswer | None:
        """Moves the copy the builder kept back to the gateway's own space, so its person can't
        keep editing it. Only that workflow, and only the owner's. None when it is there, or the
        sandbox holds none for the owner."""
        path = f"{_copy_path(owner, digest, workflow_id)}/return"
        answer = await self._sandbox("POST", path, None, DRAFT_SECONDS)
        if answer is not None and answer.status_code in (204, 404):
            return None
        _didnt_answer(answer)
        return SandboxDidntAnswer()

    async def sandbox_account(
        self, email: str
    ) -> AccountOut | NoSandboxAccount | SandboxDidntAnswer:
        """The person's account in the sandbox n8n, made when it holds none. While it waits for
        its password, the answer holds n8n's link to set it, which is a secret."""
        answer = await self._sandbox("POST", ACCOUNTS, {"email": email}, DRAFT_SECONDS)
        if answer is not None and answer.status_code in (409, 422):
            return NoSandboxAccount()
        return _answered(AccountOut, answer, 200)

    async def end_sandbox_account(self, email: str) -> SandboxDidntAnswer | None:
        answer = await self._sandbox("POST", f"{ACCOUNTS}/end", {"email": email}, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 204:
            return None
        _didnt_answer(answer)
        return SandboxDidntAnswer()

    async def send_editor_lists(self, lists: Sequence[EditorList]) -> SandboxDidntAnswer | None:
        """What n8n's editor lists for our blocks, by name, so the sandbox editor lists it too
        (DG12). The gateway keeps only the last lists sent."""
        body = {
            "lists": [
                {
                    "kind": each.kind,
                    "of": dict(each.of),
                    "options": [{"id": o.id, "name": o.name} for o in each.options],
                }
                for each in lists
            ]
        }
        answer = await self._sandbox("PUT", EDITOR_LISTS, body, DRAFT_SECONDS)
        if answer is not None and answer.status_code == 204:
            return None
        _didnt_answer(answer)
        return SandboxDidntAnswer()

    async def _post(self, path: str, body: Mapping[str, Any]) -> httpx.Response | NotSimulated:
        answer = await self._send("POST", path, body)
        if answer is None:
            return NotSimulated(DIDNT_ANSWER, again=True)
        if answer.status_code == 422:
            return _refused(answer)
        if answer.status_code != 200:
            log.warning("the simulation gateway answered %d", answer.status_code)
            return NotSimulated(DIDNT_ANSWER, again=True)
        return answer

    async def _sandbox(
        self, method: str, path: str, body: Mapping[str, Any] | None, timeout: float
    ) -> httpx.Response | None:
        """Signed with the sandbox routes' secret."""
        return await self._send(method, path, body, timeout, secret=self._sandbox_secret)

    async def _send(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None,
        timeout: float | None = None,
        *,
        secret: str | None = None,
    ) -> httpx.Response | None:
        """Signed with the start secret unless another is given. None when the gateway could not
        be reached."""
        content = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
        expires = int(self._clock()) + AHEAD // 2
        key = self._secret if secret is None else secret
        headers = {
            EXPIRES_HEADER: str(expires),
            SIGNATURE_HEADER: control_signature(key, method, path, expires, content),
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            return await self._client.request(
                method,
                f"{self._base_url}{path}",
                content=content,
                headers=headers,
                timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
            )
        except httpx.HTTPError as error:
            log.warning("the simulation gateway did not answer: %s", type(error).__name__)
            return None


def _copy_path(owner: CopyOwner, digest: str, workflow_id: str | None = None) -> str:
    """The owner and a kept id each stay one path segment, which the gateway checks."""
    draft = f"{DRAFTS}/{quote(owner, safe=':')}/{quote(digest, safe='')}"
    if workflow_id is None:
        return draft
    return f"{draft}/copies/{quote(workflow_id, safe='')}"


def _didnt_answer(answer: httpx.Response | None) -> None:
    if answer is not None:
        log.warning("the simulation gateway answered %d", answer.status_code)


def _answered[T: BaseModel](
    model: type[T], answer: httpx.Response | None, *ok: int
) -> T | SandboxDidntAnswer:
    """The gateway's answer as `model`. Its content is never logged, as an account's answer
    holds a secret link."""
    if answer is None or answer.status_code not in ok:
        _didnt_answer(answer)
        return SandboxDidntAnswer()
    try:
        return model.model_validate_json(answer.content)
    except ValidationError:
        log.warning("the simulation gateway answered in a shape platform-api can't read")
        return SandboxDidntAnswer()


def _refused(answer: httpx.Response) -> NotSimulated:
    """A version the mock setup refuses names each block it can't run, or says which holds a key.
    Anything else that fits no scenario is the cases'. None changes on a second try."""
    try:
        refused = CopyRefused.model_validate_json(answer.content)
    except ValidationError:
        return NotSimulated(DONT_FIT, again=False)
    keys = [b.why for b in refused.blocks if b.kind == "key"]
    if keys:
        return NotSimulated(f"Nothing was tried. {keys[0]}", again=False)
    names = list(dict.fromkeys(b.block for b in refused.blocks))
    if not names:
        return NotSimulated(DONT_FIT, again=False)
    return NotSimulated(CANT_RUN.format(blocks=_quoted(names)), again=False)


class SimulationDriver:
    def __init__(self, gateway: Gateway, model: Writing | None = None) -> None:
        self._gateway = gateway
        self._model = model

    async def run(
        self, version: Mapping[str, Any], never_propose: frozenset[str] = frozenset()
    ) -> Simulated | NotSimulated:
        scenarios: list[ScenarioSpec] | None = None
        if self._model is not None:
            plan = await self._gateway.plan(version)
            if isinstance(plan, PlanOut):
                scenarios = await self._model.write(plan)
        done = await self._gateway.simulate(
            version, scenarios, fall_back=scenarios is not None, never_propose=never_propose
        )
        if isinstance(done, NotSimulated):
            return done
        if self._model is None:
            return Simulated(done)
        return Simulated(done, await self._model.explain(done.results))
