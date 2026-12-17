"""Whose fault agent-runtime's answers are, as its metrics page counts them (ADR 0073, section 3).

`outside` when the request really called another service and that call failed, and `ours` for
everything else, so a new or unknown case alerts."""

import ast
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from agent_runtime.api import HttpCallbacks, create_app
from agent_runtime.contracts import draft_request
from agent_runtime.request_cause import OutsideClient
from tests.http_client_support import runtime_sources, unrecorded
from tests.metrics_support import METRICS_KEY, counted, read_page
from tests.test_api import KEY, SETTINGS, Posts, make_runtime, request_body
from tests.test_cards_api import CreditUsedUp, NoRoute
from tests.test_trace_masking import ToolChat
from tests.test_workflow_drafter import body as workflow_request

OURS = "Only code or the deployment can mend it, so it alerts"
PLACES = {
    "api.py post_cards_task 501": OURS,
    "api.py draft_a_workflow 503": OURS,
    "api.py find_software 501": OURS,
}
"""Every place that picks a 5xx itself. Each is `ours` unless a call it made failed. Add one here
on purpose: an answer about a service that is down needs that call recorded."""


def places_that_pick_a_5xx() -> Iterator[str]:
    for module, source in runtime_sources().items():
        for function in ast.walk(ast.parse(source)):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                match node:
                    case ast.keyword(arg="status_code", value=ast.Constant(value=int(status))):
                        pass
                    case ast.Call(
                        func=ast.Name(id="HTTPException"),
                        args=[ast.Constant(value=int(status)), *_],
                    ):
                        pass
                    case _:
                        continue
                if status >= 500 and not _holds_another(function, node):
                    yield f"{module} {function.name} {status}"


def _holds_another(function: ast.AST, node: ast.AST) -> bool:
    """Whether a function inside this one holds the node, which is then its place."""
    return any(
        node in ast.walk(inner)
        for inner in ast.walk(function)
        if inner is not function and isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef)
    )


def test_every_place_that_picks_a_5xx_is_on_the_list():
    assert sorted(places_that_pick_a_5xx()) == sorted(PLACES)


NOT_THE_RECORDED_CLIENT = {
    "request_cause.py module": "OutsideClient itself",
    "guarded.py __init__": "GuardedTransport, which OutsideClient is given, and the AI provider's",
    "guarded.py handle_request": "the two transports that check an address first",
    "guarded.py _client": "the AI provider's, whose calls LangChain tells CallsSeen of",
}


def test_every_call_to_another_service_goes_through_the_recorded_client():
    """A client built any other way would call out unrecorded, and its failures and its waits would
    count as agent-runtime's own."""
    assert unrecorded(runtime_sources()) == NOT_THE_RECORDED_CLIENT.keys()


@pytest.mark.parametrize(
    "source",
    [
        "import httpx\nhttpx.Client()",
        "import httpx\nhttpx.AsyncClient()",
        "import httpx\nhttpx.get(address)",
        "import httpx2\nhttpx2.Client()",
        "import httpx2\nhttpx2.post(address)",
        "import httpx\nclass Raw(httpx.Client): ...\nRaw()",
        "import httpx as hx\nhx.Client()",
        "from httpx import get as fetch\nfetch(address)",
        "from httpx import Client as Http\nHttp()",
        "import httpx\nMake = httpx.Client\nMake()",
        "import httpx\nrun(httpx)",
        "import anthropic\nanthropic.Anthropic()",
        "from openai import OpenAI\nOpenAI()",
        "import requests",
        "from urllib3 import PoolManager",
        "from urllib.request import urlopen",
        "transport.handle_request(request)",
    ],
)
def test_a_call_outside_the_recorded_client_is_seen_in_any_form(source: str):
    assert unrecorded({"new.py": source})


@pytest.mark.parametrize(
    "source",
    [
        "from agent_runtime.request_cause import OutsideClient\nOutsideClient()",
        "import httpx\ndef read(client: httpx.Client | None) -> httpx.Response: ...",
        "import httpx\ntry: ...\nexcept httpx.TransportError: ...",
    ],
)
def test_the_recorded_client_and_httpx_s_types_are_left_alone(source: str):
    assert not unrecorded({"new.py": source})


# What the page says


def app_with(**parts: object) -> FastAPI:
    settings = replace(SETTINGS, metrics_key=METRICS_KEY)
    return create_app(settings, replace(make_runtime(), **parts))  # pyright: ignore[reportArgumentType]


def client_of(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False, headers={"X-Agent-Key": KEY})


@pytest.mark.parametrize(
    ("error", "cause"),
    [(NoRoute("down"), "outside"), (CreditUsedUp("your credit balance is too low"), "ours")],
    ids=["the-provider-is-down", "the-provider-refused"],
)
def test_a_draft_s_cause_is_what_the_call_to_the_ai_provider_came_to(error: Exception, cause: str):
    chat = ToolChat(script=[error])
    client = client_of(app_with(chat_source=lambda access: lambda timeout: chat))
    answer = client.post("/v1/cards/draft", json=draft_request().model_dump(mode="json"))
    assert answer.json()["status"] == "problem"
    assert counted(read_page(client)) == {("POST", "/v1/cards/draft", "2xx", cause): 1}


@pytest.mark.parametrize(("status", "cause"), [(200, "ours"), (401, "ours"), (503, "outside")])
def test_a_task_s_cause_is_what_the_call_to_platform_api_came_to(status: int, cause: str):
    callbacks = HttpCallbacks(transport=httpx.MockTransport(Posts(status=status)))
    client = client_of(app_with(callbacks=callbacks))
    assert client.post("/v1/tasks", json=request_body()).status_code == 200
    assert counted(read_page(client)) == {("POST", "/v1/tasks", "2xx", cause): 1}


def test_a_catalogue_the_image_lost_is_ours(tmp_path: Path):
    settings = replace(SETTINGS, metrics_key=METRICS_KEY, n8n_catalogue=tmp_path / "gone.json")
    client = client_of(create_app(settings, make_runtime()))
    assert client.post("/v1/workflows/draft", json=workflow_request()).status_code == 503
    assert counted(read_page(client)) == {("POST", "/v1/workflows/draft", "5xx", "ours"): 1}


def failing(status: int) -> OutsideClient:
    return OutsideClient(transport=httpx.MockTransport(lambda _: httpx.Response(status)))


def test_a_5xx_the_code_picks_is_outside_only_when_its_call_failed():
    app = app_with()

    @app.get("/asks/{status}")
    def asks(status: int) -> None:
        failing(status).get("http://platform-api:8000/x")
        raise HTTPException(status_code=503)

    client = client_of(app)
    client.get("/asks/503")
    client.get("/asks/404")
    assert counted(read_page(client)) == {
        ("GET", "/asks/{status}", "5xx", "outside"): 1,
        ("GET", "/asks/{status}", "5xx", "ours"): 1,
    }


def test_an_error_nobody_caught_is_ours_whatever_a_call_came_to():
    app = app_with()

    @app.get("/breaks")
    def breaks() -> None:
        failing(503).get("http://platform-api:8000/x")
        raise KeyError("a fault in our own code")

    client = client_of(app)
    assert client.get("/breaks").status_code == 500
    assert counted(read_page(client)) == {("GET", "/breaks", "5xx", "ours"): 1}
