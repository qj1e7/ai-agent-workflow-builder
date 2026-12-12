"""platform-api's side of a simulation (ADR 0054, PR 7): it sends a workflow version to the
simulation gateway's signed routes and reads back code's grades. Without the model setting, code's
own six templates run and no model is asked, so nothing is paid for. With it, the scenario
writer's scenarios go with fall_back and the explainer explains each failure."""

import json
import logging
import time
import uuid
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from platform_api.orchestration.mock_setup import KEY_IN
from platform_api.orchestration.sandbox import copy_owner
from platform_api.orchestration.scenarios import ScenarioSpec
from platform_api.orchestration.simulation_driver import (
    CANT_RUN,
    DIDNT_ANSWER,
    DONT_FIT,
    NOT_TAKEN,
    NoSandboxAccount,
    NotSimulated,
    SandboxDidntAnswer,
    SandboxRefused,
    Simulated,
    SimulationClient,
    SimulationDriver,
    version_of,
)
from platform_api.orchestration.simulation_gateway import (
    PAST,
    AccountOut,
    CoverageOut,
    PlanOut,
    ResultOut,
    SimulationOut,
    control_signature,
)

pytestmark = pytest.mark.anyio

# Made up at run time, so no key shape sits in the file.
SECRET = "-".join(["sim", "start", uuid.uuid4().hex])
SANDBOX_SECRET = "-".join(["sandbox", "routes", uuid.uuid4().hex])
BASE = "http://gateway:8600"
VERSION: dict[str, Any] = {
    "id": "wfDrafted01",
    "name": "Release check",
    "nodes": [{"name": "Every Monday", "type": "n8n-nodes-base.scheduleTrigger", "parameters": {}}],
    "connections": {},
    "settings": {"executionOrder": "v1"},
    "pinData": {"Every Monday": [{"json": {"real": "run"}}]},
    "active": False,
}


def result(kind: str, verdict: str, happened: str = "It ran to the end.") -> ResultOut:
    return ResultOut(
        name=kind,
        kind=kind,  # type: ignore[arg-type]
        verdict=verdict,  # type: ignore[arg-type]
        expected="It runs to the end.",
        happened=happened,
        ran=["Every Monday"],
        not_tried=[],
        ending=None if verdict == "not_tried" else "finished",
        stopped_at=None,
        plays=[],
    )


DONE = SimulationOut(
    tried=2,
    passed=1,
    results=[
        result("happy_path", "passed"),
        result("source_not_found", "failed", "It failed, and n8n names no block."),
        result("timeout", "not_tried", "No block here can play this case, so it was not tried."),
    ],
    coverage=CoverageOut(not_reached=[], not_tried=[], kinds_without_a_scenario=[]),
    blocks=[],
    scenarios_from="templates",
    refused=[],
)
PLAN = PlanOut(blocks=[], kinds=["happy_path", "source_not_found"], samples=[])


class Gateway:
    """The gateway's control routes, which check each signature as `signed_body` does."""

    def __init__(self, *answers: httpx.Response) -> None:
        self.answers = list(answers)
        self.seen: list[tuple[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        expires = int(request.headers["X-Wab-Expires"])
        now = int(time.time())
        assert now - PAST <= expires <= now + 360
        sandbox = request.url.path.startswith(("/simulation/v1/drafts", "/simulation/v1/accounts"))
        assert request.headers["X-Wab-Signature"] == control_signature(
            SANDBOX_SECRET if sandbox else SECRET,
            request.method,
            request.url.path,
            expires,
            request.content,
        )
        body = json.loads(request.content) if request.content else None
        self.seen.append((f"{request.method} {request.url.path}", body))
        if self.answers:
            return self.answers.pop(0)
        if request.url.path.endswith("/plans"):
            return httpx.Response(200, json=PLAN.model_dump(mode="json"))
        return httpx.Response(200, json=DONE.model_dump(mode="json"))


def client_of(gateway: Gateway) -> SimulationClient:
    return SimulationClient(
        BASE,
        SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=httpx.MockTransport(gateway)),
    )


class Model:
    def __init__(self, written: list[ScenarioSpec] | None) -> None:
        self.written = written
        self.plans: list[PlanOut] = []
        self.explained: list[Sequence[ResultOut]] = []

    async def write(self, plan: PlanOut) -> list[ScenarioSpec] | None:
        self.plans.append(plan)
        return self.written

    async def explain(self, results: Sequence[ResultOut]) -> dict[str, str]:
        self.explained.append(results)
        return {"source_not_found": "“Read releases” stopped the run with no reason."}


def test_only_the_version_s_name_blocks_links_and_settings_go_never_its_pins():
    assert version_of(VERSION) == {
        "name": "Release check",
        "nodes": VERSION["nodes"],
        "connections": {},
        "settings": {"executionOrder": "v1"},
    }


async def test_without_the_model_setting_code_s_templates_run_and_no_model_is_asked():
    gateway = Gateway()

    done = await SimulationDriver(client_of(gateway)).run(VERSION)

    assert isinstance(done, Simulated)
    assert done.out == DONE
    assert done.notes == {}
    [(path, body)] = gateway.seen
    assert path == "POST /simulation/v1/simulations"
    assert body["scenarios"] is None
    assert body["fall_back"] is False
    assert body["version"] == version_of(VERSION)


async def test_the_agents_the_platform_knows_never_propose_go_with_each_simulation():
    """So the gateway's plan counts the same Agents as known write steps as the safety checker's
    note does (ADR 0055, amended 6 Dec 2026). Sent none, every Agent counts."""
    gateway = Gateway()

    await SimulationDriver(client_of(gateway)).run(VERSION, frozenset({"crd_b", "crd_a"}))
    await SimulationDriver(client_of(gateway)).run(VERSION)

    assert [body["never_propose"] for _, body in gateway.seen] == [["crd_a", "crd_b"], []]


async def test_with_the_model_on_written_scenarios_go_with_fall_back_and_failures_are_explained():
    gateway = Gateway()
    model = Model([ScenarioSpec(kind="happy_path")])

    done = await SimulationDriver(client_of(gateway), model).run(VERSION)

    assert isinstance(done, Simulated)
    assert [path for path, _ in gateway.seen] == [
        "POST /simulation/v1/plans",
        "POST /simulation/v1/simulations",
    ]
    assert model.plans == [PLAN]
    body = gateway.seen[1][1]
    assert body["fall_back"] is True
    assert [s["kind"] for s in body["scenarios"]] == ["happy_path"]
    assert done.notes == {"source_not_found": "“Read releases” stopped the run with no reason."}
    [explained] = model.explained
    assert [r.kind for r in explained] == ["happy_path", "source_not_found", "timeout"]


async def test_a_writer_that_writes_nothing_leaves_code_s_templates_to_run():
    gateway = Gateway()

    done = await SimulationDriver(client_of(gateway), Model(None)).run(VERSION)

    assert isinstance(done, Simulated)
    body = gateway.seen[1][1]
    assert (body["scenarios"], body["fall_back"]) == (None, False)


async def test_a_version_the_mock_setup_refuses_is_not_tried_and_names_each_block():
    refused = {
        "detail": "The simulation can't run every block of this version.",
        "blocks": [
            {"block": "Run code", "node_type": "n8n-nodes-base.code", "why": "Not on the list."}
        ],
    }
    gateway = Gateway(httpx.Response(422, json=refused))

    done = await SimulationDriver(client_of(gateway)).run(VERSION)

    assert done == NotSimulated(CANT_RUN.format(blocks="“Run code”"), again=False)


async def test_a_version_that_holds_a_key_is_not_tried_and_the_person_is_told_why():
    said = KEY_IN.format(block="Call anything")
    refused = {
        "detail": "The simulation can’t copy this version as it is.",
        "blocks": [
            {
                "block": "Call anything",
                "node_type": "n8n-nodes-base.httpRequest",
                "why": said,
                "kind": "key",
            },
            {"block": "Run code", "node_type": "n8n-nodes-base.code", "why": "Two blocks."},
        ],
    }
    gateway = Gateway(httpx.Response(422, json=refused))

    done = await SimulationDriver(client_of(gateway)).run(VERSION)

    assert done == NotSimulated(f"Nothing was tried. {said}", again=False)


async def test_scenarios_that_don_t_fit_are_not_tried_and_trying_again_won_t_help():
    gateway = Gateway(httpx.Response(422, json={"detail": "x", "problems": ["no such block"]}))

    done = await SimulationDriver(client_of(gateway)).run(VERSION)

    assert done == NotSimulated(DONT_FIT, again=False)


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503, json={"detail": "The simulation n8n or a mock did not answer."}),
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"not": "a simulation"}),
    ],
    ids=["503", "500", "unreadable"],
)
async def test_a_gateway_that_doesn_t_answer_as_it_should_can_be_tried_again(
    answer: httpx.Response,
):
    done = await SimulationDriver(client_of(Gateway(answer))).run(VERSION)

    assert done == NotSimulated(DIDNT_ANSWER, again=True)


async def test_a_gateway_that_can_t_be_reached_can_be_tried_again():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    client = SimulationClient(
        BASE,
        SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=httpx.MockTransport(down)),
    )

    assert await SimulationDriver(client).run(VERSION) == NotSimulated(DIDNT_ANSWER, again=True)


# Drafts built in the sandbox n8n (ADR 0058). test_simulation_gateway drives the real gateway.

DIGEST = "a" * 64
OWNER = copy_owner("drafted", "dw_01JZ0000000000000000000001")
DRAFTS = f"/simulation/v1/drafts/{OWNER}/{DIGEST}"
COPY = {"owner": OWNER, "digest": DIGEST, "workflow_id": "wfCopy", "person": None, "made": True}


async def test_a_drafts_copy_goes_signed_with_only_the_versions_document():
    gateway = Gateway(httpx.Response(201, json=COPY))

    made = await client_of(gateway).make_draft_copy(OWNER, DIGEST, VERSION)

    assert getattr(made, "workflow_id", None) == "wfCopy"
    [(path, body)] = gateway.seen
    assert path == f"POST {DRAFTS}"
    assert body == {"version": version_of(VERSION)}


async def test_a_copy_the_builder_kept_goes_with_its_id():
    gateway = Gateway(httpx.Response(200, json={**COPY, "made": False}))

    made = await client_of(gateway).make_draft_copy(OWNER, DIGEST, VERSION, "wfCopy")

    assert getattr(made, "made", None) is False
    [(_, body)] = gateway.seen
    assert body == {"version": version_of(VERSION), "workflow_id": "wfCopy"}


async def test_each_call_about_a_copy_or_an_account_goes_to_its_route():
    gateway = Gateway(
        httpx.Response(404, json={"detail": "none"}),
        httpx.Response(204),
        httpx.Response(404, json={"detail": "none"}),
        httpx.Response(409, json={"detail": "no account"}),
        httpx.Response(204),
        httpx.Response(409, json={"detail": "not made"}),
        httpx.Response(204),
    )
    client = client_of(gateway)

    assert await client.draft_copy(OWNER, DIGEST) is None
    assert await client.remove_draft_copy(OWNER, DIGEST) is None
    assert await client.move_draft_copy(OWNER, DIGEST, "alice@example.com") is None
    assert await client.move_draft_copy(OWNER, DIGEST, "alice@example.com") == NoSandboxAccount()
    assert await client.return_draft_copy(OWNER, DIGEST, "wfCopy") is None
    assert await client.sandbox_account("alice@example.com") == NoSandboxAccount()
    assert await client.end_sandbox_account("alice@example.com") is None
    assert gateway.seen == [
        (f"GET {DRAFTS}", None),
        (f"DELETE {DRAFTS}", None),
        (f"POST {DRAFTS}/move", {"email": "alice@example.com"}),
        (f"POST {DRAFTS}/move", {"email": "alice@example.com"}),
        (f"POST {DRAFTS}/copies/wfCopy/return", None),
        ("POST /simulation/v1/accounts", {"email": "alice@example.com"}),
        ("POST /simulation/v1/accounts/end", {"email": "alice@example.com"}),
    ]


async def test_a_draft_the_sandbox_refuses_comes_back_with_its_findings():
    refused = {"detail": "n8n says no", "findings": ["n8n says no"]}
    gateway = Gateway(
        httpx.Response(422, json=refused),
        httpx.Response(422, json={"detail": [{"type": "too_long", "loc": ["body"], "msg": "x"}]}),
    )
    client = client_of(gateway)

    assert await client.make_draft_copy(OWNER, DIGEST, VERSION) == SandboxRefused(("n8n says no",))
    assert await client.make_draft_copy(OWNER, DIGEST, VERSION) == SandboxRefused((NOT_TAKEN,))


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503, json={"detail": "The sandbox n8n did not answer."}),
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"not": "a copy"}),
    ],
    ids=["503", "500", "unreadable"],
)
async def test_a_sandbox_that_doesn_t_answer_as_it_should_can_be_tried_again(
    answer: httpx.Response,
):
    for call in (
        lambda c: c.make_draft_copy(OWNER, DIGEST, VERSION),
        lambda c: c.draft_copy(OWNER, DIGEST),
        lambda c: c.remove_draft_copy(OWNER, DIGEST),
        lambda c: c.move_draft_copy(OWNER, DIGEST, "alice@example.com"),
        lambda c: c.return_draft_copy(OWNER, DIGEST, "wfCopy"),
        lambda c: c.sandbox_account("alice@example.com"),
        lambda c: c.end_sandbox_account("alice@example.com"),
    ):
        assert await call(client_of(Gateway(answer))) == SandboxDidntAnswer()


async def test_a_sandbox_that_can_t_be_reached_can_be_tried_again():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    client = SimulationClient(
        BASE,
        SECRET,
        SANDBOX_SECRET,
        client=httpx.AsyncClient(transport=httpx.MockTransport(down)),
    )

    assert await client.make_draft_copy(OWNER, DIGEST, VERSION) == SandboxDidntAnswer()
    assert await client.sandbox_account("alice@example.com") == SandboxDidntAnswer()


async def test_an_accounts_link_is_never_logged(caplog: pytest.LogCaptureFixture):
    link = "http://n8n:5678/signup?token=" + uuid.uuid4().hex
    account = {
        "email": "alice@example.com",
        "n8n_user_id": "u1",
        "state": "invited",
        "set_password_url": link,
    }
    caplog.set_level(logging.DEBUG)
    gateway = Gateway(httpx.Response(200, json=account), httpx.Response(201, json=account))
    client = client_of(gateway)

    first = await client.sandbox_account("alice@example.com")
    assert isinstance(first, AccountOut) and first.set_password_url == link
    assert await client.sandbox_account("alice@example.com") == SandboxDidntAnswer()
    assert link not in caplog.text
