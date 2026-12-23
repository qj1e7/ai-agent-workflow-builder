"""agent-runtime's metrics page (ADR 0073, sections 2 and 3)."""

import itertools
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from agent_runtime import serve
from agent_runtime.api import Settings, SettingsError, create_app
from agent_runtime.call_failures import CALL_FAILURES
from tests.metrics_support import (
    KEYED,
    METRICS_KEY,
    PAGE,
    counted,
    own_seconds,
    read_page,
    samples,
)
from tests.test_api import BASE_ENV, KEY, SETTINGS, make_runtime

WITH_METRICS = {**BASE_ENV, "WAB_METRICS_KEY": METRICS_KEY}
NOT_FOUND = (404, {"detail": "Not Found"})


@pytest.fixture
def app() -> FastAPI:
    return create_app(replace(SETTINGS, metrics_key=METRICS_KEY), make_runtime())


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False, headers={"X-Agent-Key": KEY})


# The port and the key


def test_the_port_opens_only_with_a_key():
    assert serve.ports(WITH_METRICS) == [8100, 9464]
    assert serve.ports(BASE_ENV) == [8100]
    assert serve.ports({**BASE_ENV, "WAB_METRICS_KEY": " "}) == [8100]


def test_the_page_answers_on_its_port_with_the_key(client: TestClient):
    answer = client.get(PAGE, headers=KEYED)
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": METRICS_KEY},
        {"Authorization": f"Bearer {METRICS_KEY}x"},
        {"Authorization": f"Bearer {METRICS_KEY[:-1]}"},
        {"Authorization": "Bearer "},
        {"Authorization": f"Basic {METRICS_KEY}"},
        {"Authorization": b"Bearer \xff\xfe"},
        {"X-Agent-Key": METRICS_KEY},
    ],
)
def test_without_the_key_the_page_is_not_found(client: TestClient, headers: dict[str, Any]):
    answer = client.get(PAGE, headers=headers)
    assert (answer.status_code, answer.json()) == NOT_FOUND


def test_the_key_opens_nothing_on_the_other_port(client: TestClient):
    answer = client.get("http://agent-runtime:8100/metrics", headers=KEYED)
    assert (answer.status_code, answer.json()) == NOT_FOUND


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/healthz"),
        ("GET", "/v1/agents"),
        ("POST", "/v1/models/test"),
        ("GET", "/metrics/"),
        ("POST", "/metrics"),
        ("DELETE", "/metrics"),
    ],
)
def test_the_metrics_port_answers_nothing_else(client: TestClient, method: str, path: str):
    answer = client.request(method, f"http://agent-runtime:9464{path}", headers=KEYED)
    assert (answer.status_code, answer.json()) == NOT_FOUND


def test_with_no_key_set_the_metrics_port_has_no_page():
    client = TestClient(create_app(SETTINGS, make_runtime()))
    answer = client.get(PAGE, headers={"Authorization": "Bearer "})
    assert (answer.status_code, answer.json()) == NOT_FOUND


def test_a_short_key_stops_the_start():
    with pytest.raises(SettingsError, match="WAB_METRICS_KEY needs at least 32"):
        Settings.from_env({**BASE_ENV, "WAB_METRICS_KEY": METRICS_KEY[:31]})
    with pytest.raises(SettingsError, match="WAB_METRICS_KEY needs at least 32"):
        serve.ports({**BASE_ENV, "WAB_METRICS_KEY": METRICS_KEY[:31]})


def test_the_key_is_in_no_printed_settings():
    settings = Settings.from_env(WITH_METRICS)
    assert settings.metrics_key == METRICS_KEY
    assert METRICS_KEY not in repr(settings)


def test_the_started_service_answers_both_ports_and_each_only_its_own():
    """The image's own command, on two free ports in place of 8100 and 9464."""
    api, page = (_free_port() for _ in range(2))
    start = (
        "import agent_runtime.metrics as metrics, agent_runtime.serve as serve;"
        f"serve.API_PORT = {api}; serve.METRICS_PORT = metrics.METRICS_PORT = {page};"
        "serve.main()"
    )
    env = WITH_METRICS.copy()
    if sys.platform == "win32":
        # Windows needs SystemRoot to initialise Winsock in the isolated child.
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    running = subprocess.Popen([sys.executable, "-c", start], env=env)
    try:
        _until_up(f"http://127.0.0.1:{api}/healthz")
        assert httpx.get(f"http://127.0.0.1:{api}/v1/agents").status_code == 200
        assert httpx.get(f"http://127.0.0.1:{api}/metrics", headers=KEYED).status_code == 404
        assert httpx.get(f"http://127.0.0.1:{page}/metrics").status_code == 404
        assert httpx.get(f"http://127.0.0.1:{page}/healthz", headers=KEYED).status_code == 404
        read = httpx.get(f"http://127.0.0.1:{page}/metrics", headers=KEYED)
        assert counted(read.text)["GET", "/v1/agents", "2xx", "ours"] == 1
    finally:
        running.terminate()
        running.wait(10)


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return listener.getsockname()[1]


def _until_up(address: str) -> None:
    for _ in range(100):
        try:
            httpx.get(address)
            return
        except httpx.TransportError:
            time.sleep(0.1)
    raise AssertionError("the service never answered")


# What a request adds


def test_a_request_counts_under_its_route_s_pattern(app: FastAPI, client: TestClient):
    @app.get("/v1/things/{thing_id}")
    def thing(thing_id: str) -> str:
        return thing_id

    client.get("/v1/things/secret_one")
    client.get("/v1/things/secret_two")
    page = read_page(client)
    assert counted(page) == {("GET", "/v1/things/{thing_id}", "2xx", "ours"): 2}
    assert "secret" not in page


@pytest.mark.parametrize(
    "path",
    [
        "/no/such/place",
        '/x"} wab_made_up 99',
        "/a%0Awab_made_up%2099",
        "/alice@example.test",
        "/%F0%9F%92%A3" * 50,
    ],
)
def test_an_address_that_matches_nothing_counts_as_unmatched(client: TestClient, path: str):
    client.get(path)
    assert counted(read_page(client)) == {("GET", "unmatched", "4xx", "ours"): 1}


def test_an_unknown_method_counts_as_other(client: TestClient):
    client.request("BREW", "/v1/agents")
    assert counted(read_page(client)) == {("other", "/v1/agents", "4xx", "ours"): 1}


def test_a_caller_without_the_agent_key_counts_under_the_route_it_asked_for(client: TestClient):
    client.get("/v1/tools", headers={"X-Agent-Key": "wrong"})
    assert counted(read_page(client)) == {("GET", "/v1/tools", "4xx", "ours"): 1}


def test_health_checks_and_the_page_s_own_readings_are_not_counted(client: TestClient):
    client.get("/healthz")
    client.put("/healthz")
    read_page(client)
    assert counted(read_page(client)) == {}


def test_a_stream_counts_its_start_only(app: FastAPI, client: TestClient):
    def frames() -> Iterator[str]:
        yield "data: one\n\n"
        time.sleep(0.3)
        yield "data: two\n\n"

    @app.get("/stream")
    def stream() -> StreamingResponse:
        return StreamingResponse(frames(), media_type="text/event-stream")

    assert client.get("/stream").text.count("data:") == 2
    page = read_page(client)
    assert counted(page) == {("GET", "/stream", "2xx", "ours"): 1}
    assert own_seconds(page, "/stream") < 0.2


def test_any_other_answer_s_time_runs_to_its_last_byte(app: FastAPI, client: TestClient):
    def rows() -> Iterator[str]:
        yield "a,b\n"
        time.sleep(0.3)
        yield "1,2\n"

    @app.get("/export")
    def export() -> StreamingResponse:
        return StreamingResponse(rows(), media_type="text/csv")

    client.get("/export")
    assert own_seconds(read_page(client), "/export") >= 0.3


# The labels


SEEN_IN_PYTHON = {
    "python_gc_objects_collected_total": {"generation"},
    "python_gc_objects_uncollectable_total": {"generation"},
    "python_gc_collections_total": {"generation"},
    "python_info": {"implementation", "major", "minor", "patchlevel", "version"},
}
PROCESS = {
    "process_virtual_memory_bytes",
    "process_resident_memory_bytes",
    "process_start_time_seconds",
    "process_cpu_seconds_total",
    "process_open_fds",
    "process_max_fds",
}
"""Linux shows these and macOS doesn't."""
REQUEST = {"method", "route", "status", "cause"}
ALLOWED: dict[str, set[str]] = {
    "wab_http_request_duration_seconds_bucket": REQUEST | {"le"},
    "wab_http_request_duration_seconds_count": REQUEST,
    "wab_http_request_duration_seconds_sum": REQUEST,
    "wab_planner_offline_answers_total": {"kind"},
    **SEEN_IN_PYTHON,
    **{name: set[str]() for name in PROCESS},
}
"""Every metric the page may show, and every label it may carry. Add one here on purpose, and only
one that names no person, workflow, run or address (ADR 0073, section 3)."""


def test_every_metric_and_label_on_the_page_is_on_the_list(app: FastAPI, client: TestClient):
    routes = {*app.openapi()["paths"], "unmatched"}
    values = {
        "method": {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "other"},
        "route": routes,
        "status": {"2xx", "3xx", "4xx", "5xx"},
        "cause": {"ours", "outside"},
        "kind": set(CALL_FAILURES),
        "generation": {"0", "1", "2"},
        "le": {"0.05", "0.1", "0.25", "0.5", "1.0", "2.0", "5.0", "10.0", "+Inf"},
    }
    reached = sorted(routes - {"/v1/software/find", "/v1/connections/github/check"})
    for method, path in itertools.product(("GET", "POST", "BREW"), reached):
        client.request(method, path, json={"task": "Software watchlist for alice"})
    client.get("/v1/runs/run_secret?name=alice")
    page = read_page(client)
    found = samples(page)
    assert {s.name for s in found} - PROCESS == set(ALLOWED) - PROCESS
    for sample in found:
        assert set(sample.labels) == ALLOWED[sample.name], sample
        for name, said in sample.labels.items():
            assert name in SEEN_IN_PYTHON["python_info"] or said in values[name], sample
    for secret in ("run_secret", "alice", "Software watchlist", KEY, METRICS_KEY):
        assert secret not in page
