"""Whose fault platform-api's answers are, as its metrics page counts them (ADR 0073, section 3).

`outside` when the request really called another service and that call failed, `not_set_up` where
the code says a person hasn't connected a part yet, and `ours` for everything else, so a new or
unknown case alerts."""

import ast
import asyncio
import socket
import time
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException

import platform_api
from platform_api.app import create_app
from platform_api.db import Database
from platform_api.orchestration.runs import Pending
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.store import RunRecord, Store
from platform_api.request_cause import Cause, OutsideClient
from platform_api.shared import RunId
from tests.conftest import PostgresUrls, truncate_all
from tests.http_client_support import http_uses, platform_sources
from tests.metrics_support import KEY, WITH_METRICS, counted, own_seconds, read_page
from tests.oidc_support import OIDC_ENV, Clock, FakeIssuer, bearer, oidc_app, token
from tests.support import ALICE, TestClient
from tests.test_confluence_reads_http import WIKI, wiki_spec
from tests.test_jira_reads_http import CARD, CARD_RUN, TASK, card_spec, header, token_for
from tests.test_n8n_calls_http import NODE_KEY, READ
from tests.test_oidc import ME
from tests.test_ready import env_for

SOURCE = Path(platform_api.__file__).parent

OURS = frozenset[Cause]({"ours"})
CALLED = OURS | frozenset[Cause]({"outside"})
"""It passes on what a call came to: `outside` when the call failed, and `ours` when none did,
such as a block told to ask again while its first call is still being answered."""
NOT_CONNECTED = frozenset[Cause]({"not_set_up"})
CONNECTED = CALLED | NOT_CONNECTED
"""It also passes on that the platform isn't connected to n8n."""

PLACES: dict[str, frozenset[Cause]] = {
    "builder/change_refine_http.py _here 503": OURS,
    "builder/change_refinements.py store 503": OURS,
    "builder/changes_http.py _here 503": OURS,
    "builder/changes_http.py _answered 503": CALLED,
    "builder/drafted_workflows_http.py _refused 503": CALLED,
    "builder/fix_http.py _here 503": OURS,
    "builder/fix_http.py _not_simulated 503": CALLED,
    "builder/fix_http.py store_fix 503": OURS,
    "builder/fix_http.py keep_refused 503": OURS,
    "builder/fixes.py store 503": OURS,
    "builder/fixes_http.py _here 503": OURS,
    "builder/http.py plan_task 503": CALLED,
    "builder/http.py create_agent_use_case 503": CALLED,
    "builder/lifecycle_http.py refused_in_n8n 503": CONNECTED,
    "builder/planner_http.py answer 503": CALLED,
    "builder/planner_http.py create_reviewed_draft 503": CALLED,
    "builder/planner_http.py check_part 503": CALLED,
    "builder/planner_http.py capabilities 503": CALLED,
    "builder/refine_http.py _here 503": OURS,
    "builder/refine_http.py not_simulated 503": CALLED,
    "oidc.py _unavailable 503": CALLED,
    "orchestration/confluence_reads_http.py read_page 503": CALLED,
    "orchestration/http.py check_jira 503": CALLED,
    "orchestration/http.py run_step 503": CALLED,
    "orchestration/jira_reads_http.py _jira_failed 503": CALLED,
    "orchestration/n8n_calls.py status 503": CALLED,
    "orchestration/n8n_calls_http.py failures 503": CALLED,
    "orchestration/people_http.py _decide_address 503": OURS,
    "orchestration/settings_http.py connect_model 503": OURS,
    "orchestration/settings_http.py connect_model 502": CALLED,
    "orchestration/settings_http.py save_model 503": OURS,
    "orchestration/settings_http.py save_model 502": CALLED,
    "orchestration/settings_http.py turn_model_off 503": OURS,
    "orchestration/settings_http.py decide_address 503": OURS,
    "orchestration/sign_in_http.py _refused 503": CALLED,
    "orchestration/systems_http.py current_system_keys 503": NOT_CONNECTED,
    "orchestration/systems_http.py get_system_form 503": CALLED,
    "orchestration/systems_http.py put_system 503": CALLED,
    "orchestration/systems_http.py check_system 503": CALLED,
    "orchestration/systems_http.py remove_system 503": CALLED,
    "orchestration/teams_http.py module 503": OURS,
    "orchestration/teams_http.py current_teams_setup 503": OURS,
}
"""Every place that picks a 502 or a 503, and the causes it may give. A place that isn't here fails
the test below until someone decides which it is."""

NOT_COUNTED = {
    "app.py ready 503": "a health check",
    "practice_jira/http.py _gate 503": "the practice Jira, which stands in for a real one",
    "orchestration/sandbox_editor.py _pass 502": "the sandbox gateway, a process of its own",
    "orchestration/simulation_gateway.py _sandbox_down 503": "the sandbox gateway too",
    "orchestration/simulation_gateway.py simulate 503": "the sandbox gateway too",
    "wire.py not_implemented 501": "nothing calls it",
    "metrics.py __call__ 500": "the count of an error nothing caught",
}
NOT_A_STATUS = {
    "builder/drafted_sandbox.py module 500",
    "builder/planning.py module 500",
    "orchestration/n8n_calls.py module 500",
    "orchestration/run_causes.py module 512",
    "orchestration/sign_in_http.py module 500",
    "orchestration/simulated_calls.py module 500",
    "orchestration/simulation_gateway.py module 500",
}
"""Lengths and counts, such as the most characters a message may have."""

NOT_SET_UP = {
    "builder/service.py put_back_approved",
    "builder/service.py _follow_in_n8n",
    "builder/watchlist.py _schedule_in_n8n",
    "builder/watchlist.py move_to_n8n",
    "orchestration/systems_http.py current_system_keys",
}
"""The only places that may say a person hasn't connected a part yet. Errors never counts them, so
add one only where that is the plain truth, and never for a part the platform must have."""


type Found = tuple[str, ast.AST, ast.AST]
"""The file and function a syntax node sits in, the node, and its parent."""


def source_nodes() -> Iterator[Found]:
    for file in sorted(SOURCE.rglob("*.py")):
        parents = {
            child: node
            for node in ast.walk(ast.parse(file.read_text()))
            for child in ast.iter_child_nodes(node)
        }
        for node, parent in parents.items():
            at: ast.AST | None = parent
            while at is not None and not isinstance(at, ast.FunctionDef | ast.AsyncFunctionDef):
                at = parents.get(at)
            place = f"{file.relative_to(SOURCE).as_posix()} {at.name if at else 'module'}"
            yield place, node, parent


def picked_5xx(node: ast.AST, parent: ast.AST) -> int | None:
    """The 5xx the code may answer with here, not one it compares, retries on or documents."""
    match node:
        case ast.Constant(value=int() as number):
            pass
        case ast.Attribute(attr=name) if name in HTTPStatus.__members__:
            number = HTTPStatus[name].value
        case _:
            return None
    if not 500 <= number < 600 or isinstance(
        parent, ast.Compare | ast.Set | ast.Slice | ast.Subscript
    ):
        return None
    return None if isinstance(parent, ast.Dict) and node in parent.keys else number


def test_every_place_that_picks_a_5xx_has_its_cause_decided():
    found = {
        f"{place} {picked}"
        for place, node, parent in source_nodes()
        if (picked := picked_5xx(node, parent)) is not None
    }
    assert found == PLACES.keys() | NOT_COUNTED.keys() | NOT_A_STATUS
    assert len(PLACES) == 42
    assert not [place for place in PLACES if place.endswith(" 500")], "a 500 is never picked"


def test_only_the_places_on_the_list_say_a_part_is_not_set_up():
    found = {
        place
        for place, node, _ in source_nodes()
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "not_set_up"
    }
    assert found == NOT_SET_UP


OUTSIDE_THE_CLIENT = {
    "request_cause.py module": "OutsideClient itself",
    "orchestration/n8n.py __init__": "N8nClient, which only bootstrap uses. It answers nobody",
    "orchestration/platform_addresses.py module": "VettedTransport, which OutsideClient is given",
    "orchestration/platform_addresses.py handle_async_request": "VettedTransport's own sending, "
    "after its address check",
    "orchestration/teams_setup.py post": "records its own call, as it goes by the address it read",
}


def test_every_call_to_another_service_goes_through_the_recorded_client():
    """A client built any other way would call out unrecorded, and its failures and its waits
    would count as platform-api's own."""
    assert _unrecorded(platform_sources()) == OUTSIDE_THE_CLIENT.keys()


def _unrecorded(sources: Mapping[str, str]) -> set[str]:
    return {
        f"{use.module} {use.function}"
        for use in http_uses(sources)
        if use.through != "OutsideClient"
    }


@pytest.mark.parametrize(
    "source",
    [
        "import httpx\nhttpx.AsyncClient()",
        "import httpx\nhttpx.get(address)",
        "import httpx\nclass Raw(httpx.AsyncClient): ...",
        "import requests",
        "from urllib3 import PoolManager",
        "transport.handle_async_request(request)",
        "import httpx as hx\nhx.AsyncClient()",
        "import httpx as hx\nhx.get(address)",
        "from httpx import get as fetch\nfetch(address)",
        "from httpx import *",
        "import httpx\nkeep(httpx.AsyncClient)",
        "import httpx\nkeep(httpx.AsyncHTTPTransport)",
        "import httpx\nhx = httpx\nhx.get(address)",
        "import aiohttp.client",
        "from requests.sessions import Session",
        "from urllib import request",
        "import urllib.parse\nurllib.request.urlopen(address)",
        "from http import client",
        "import http\nhttp.client.HTTPSConnection(host)",
    ],
)
def test_a_call_outside_the_recorded_client_is_seen_in_any_form(source: str):
    assert _unrecorded({"new.py": source}) == {"new.py module"}


# What a request counts as, through the whole app


@pytest.fixture(scope="module")
def silent() -> str:
    """An address nobody answers at."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{taken.getsockname()[1]}"


# Each client starts background workers. Close it before the next test clears the same tables.
@pytest.fixture
def alone(postgres: PostgresUrls, silent: str) -> Iterator[TestClient]:
    """platform-api with every real client it has, while every other service is silent."""
    truncate_all(postgres.owner)
    env = {
        **env_for(postgres),
        "WAB_METRICS_KEY": KEY,
        "SETTINGS_ENCRYPTION_KEY": "made-up",
        "AGENT_RUNTIME_URL": silent,
        "PLATFORM_INTERNAL_URL": silent,
        "N8N_BASE_URL": silent,
        "N8N_OWNER_EMAIL": "owner@example.com",
        "N8N_OWNER_PASSWORD": "-".join(("Made", "up", "1")),
        "WAB_NODE_KEY": NODE_KEY["X-Wab-Node-Key"],
        "CONFLUENCE_BASE_URL": silent.replace("http:", "https:"),
        "CONFLUENCE_API_TOKEN": "made-up",
        "CONFLUENCE_PAGES": "123456=Software inventory",
    }
    with TestClient(create_app(env), raise_server_exceptions=False) as client:
        asyncio.run(_runs_that_read(postgres))
        yield client


async def _runs_that_read(postgres: PostgresUrls) -> None:
    db = Database(postgres.contexts)
    await db.open()
    try:
        for run_id, spec in ((CARD_RUN, card_spec()), (WIKI_RUN, wiki_spec())):
            await _keep(db, run_id, spec)
    finally:
        await db.close()


WIKI_RUN = RunId("run_wiki")


async def _keep(db: Database, run_id: RunId, spec: RunSpec) -> None:
    now = datetime.now(UTC)
    state = Pending(run_id, 1, None, now)
    async with db.transaction("orchestration") as uow:
        await Store().insert_run(
            uow, RunRecord(run_id, spec, ALICE.user_id, now, now, 1, state, (), None), run_id
        )


AS_ALICE = {"X-Dev-User": "alice"}
MODEL = {"style": "anthropic", "base_url": "https://api.anthropic.com", "model": "m"}


def causes(client: TestClient, method: str, path: str, **sent: Any) -> set[tuple[str, str]]:
    """The status and cause the page adds for one request."""
    before = counted(read_page(client))
    client.request(method, path, **sent)
    return {(status, cause) for _, _, status, cause in counted(read_page(client)) - before}


@pytest.mark.parametrize(
    ("place", "method", "path", "sent"),
    [
        ("builder/planner_http.py capabilities 503", "GET", "/api/v1/capabilities", {}),
        (
            "builder/planner_http.py check_part 503",
            "POST",
            "/api/v1/planner/check-part",
            {"json": {"kind": "do", "text": "Email the list"}},
        ),
        (
            "orchestration/settings_http.py connect_model 502",
            "POST",
            "/api/v1/settings/model/connect",
            {"json": {"provider_id": "anthropic", "api_key": "made-up"}},
        ),
        (
            "orchestration/settings_http.py save_model 502",
            "PUT",
            "/api/v1/settings/model",
            {"json": {**MODEL, "api_key": "made-up"}},
        ),
        (
            "orchestration/systems_http.py get_system_form 503",
            "GET",
            "/api/v1/settings/systems/zendesk/form",
            {},
        ),
        (
            "orchestration/systems_http.py put_system 503",
            "PUT",
            "/api/v1/settings/systems/zendesk",
            {"json": {"fields": {"subdomain": "x"}}},
        ),
        (
            "orchestration/jira_reads_http.py _jira_failed 503",
            "GET",
            f"/internal/v1/runs/{CARD_RUN}/jira/tickets",
            {"params": {"task": TASK, "card": CARD}, "headers": header()},
        ),
        (
            "orchestration/confluence_reads_http.py read_page 503",
            "GET",
            f"/internal/v1/runs/{WIKI_RUN}/confluence/pages/123456",
            {"params": {"task": TASK, "card": WIKI}, "headers": header(token_for(WIKI_RUN))},
        ),
        (
            "orchestration/n8n_calls.py status 503",
            "POST",
            "/internal/v1/n8n/calls/read",
            {"json": READ, "headers": NODE_KEY},
        ),
    ],
)
def test_an_answer_about_a_service_that_is_silent_is_outside(
    alone: TestClient, place: str, method: str, path: str, sent: dict[str, Any]
):
    assert causes(alone, method, path, **{"headers": AS_ALICE} | sent) == {("5xx", "outside")}
    assert "outside" in PLACES[place]


def test_a_sign_in_provider_that_is_silent_is_outside():
    issuer, clock = FakeIssuer(), Clock()
    issuer.down = True
    client = TestClient(oidc_app(issuer, clock, {**OIDC_ENV, "WAB_METRICS_KEY": KEY}))
    sent = {"headers": bearer(token())}
    assert causes(client, "GET", ME, **sent) == {("5xx", "outside")}
    assert causes(client, "GET", ME, **sent) == {("5xx", "ours")}, "it asked nobody this time"


@pytest.fixture
def unconnected(postgres: PostgresUrls) -> Iterator[TestClient]:
    """platform-api with no n8n and no sealing key."""
    truncate_all(postgres.owner)
    app = create_app({**env_for(postgres), "WAB_METRICS_KEY": KEY})
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/settings/systems/zendesk/form"),
        ("POST", "/api/v1/use-cases/uc_1/put-back"),
    ],
)
def test_an_answer_that_n8n_isn_t_connected_yet_is_not_set_up(
    unconnected: TestClient, method: str, path: str
):
    assert causes(unconnected, method, path, headers=AS_ALICE) == {("5xx", "not_set_up")}


def test_an_answer_that_the_sealing_key_is_missing_is_ours(unconnected: TestClient):
    sent = {"json": {**MODEL, "api_key": "made-up"}, "headers": AS_ALICE}
    assert causes(unconnected, "PUT", "/api/v1/settings/model", **sent) == {("5xx", "ours")}


@pytest.fixture
def app() -> FastAPI:
    return create_app(WITH_METRICS)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_a_part_the_wiring_never_set_up_is_ours(client: TestClient):
    assert causes(client, "GET", "/api/v1/changes/chg_1", headers=AS_ALICE) == {("5xx", "ours")}


@pytest.mark.parametrize("jira_answers", [200, 503])
def test_an_error_nobody_caught_is_ours_whatever_a_call_came_to(
    app: FastAPI, client: TestClient, jira_answers: int
):
    answer = httpx.MockTransport(lambda _: httpx.Response(jira_answers))
    jira = OutsideClient(transport=answer)

    @app.get("/broken")
    async def broken() -> None:
        await jira.get("https://jira.example")
        raise RuntimeError("ours")

    assert causes(client, "GET", "/broken") == {("5xx", "ours")}


def test_a_5xx_we_pick_without_a_call_is_ours_so_a_new_one_alerts(app: FastAPI, client: TestClient):
    @app.get("/new")
    async def new() -> None:
        raise HTTPException(503, "Jira is down, says a place nobody listed")

    assert causes(client, "GET", "/new") == {("5xx", "ours")}


async def _slowly(_: httpx.Request) -> httpx.Response:
    await asyncio.sleep(3)
    return httpx.Response(200)


def test_a_slow_route_of_our_own_is_ours_and_a_slow_jira_adds_nothing_to_ours(
    app: FastAPI, client: TestClient
):
    jira = OutsideClient(transport=httpx.MockTransport(_slowly))

    @app.get("/slow-jira")
    async def slow_jira() -> None:
        await asyncio.gather(*(jira.get("https://jira.example") for _ in range(3)))

    @app.get("/slow")
    def slow() -> None:
        time.sleep(0.3)

    assert causes(client, "GET", "/slow-jira") == {("2xx", "ours")}
    assert causes(client, "GET", "/slow") == {("2xx", "ours")}
    page = read_page(client)
    assert own_seconds(page, "/slow-jira") < 2, "Jira's 3 seconds left out, on a busy machine too"
    assert own_seconds(page, "/slow") >= 0.3
