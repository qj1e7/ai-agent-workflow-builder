"""platform-api's metrics page (ADR 0073, sections 2 and 3)."""

import asyncio
import itertools
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from platform_api import serve
from platform_api.app import create_app
from platform_api.auth import ConfigError
from platform_api.bootstrap import LoadedWorkflow, record_status
from platform_api.builder.planner import OfflineReply, offline
from platform_api.db import Database
from platform_api.metrics import PlatformNumbers
from platform_api.n8n_door import N8nDoor
from platform_api.orchestration.runs import (
    AwaitingApproval,
    Failed,
    Failure,
    FailureReason,
    Outcome,
    ResumeWork,
    RunState,
    Stage,
    Succeeded,
)
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.store import RunRecord, Store
from platform_api.settings import LangfuseSettings, settings_from_env
from platform_api.shared import ApprovalId, ProposalId, RunId, UserId
from tests.conftest import PostgresUrls, truncate_all
from tests.metrics_support import (
    KEY,
    KEYED,
    PAGE,
    WITH_METRICS,
    by,
    counted,
    own_seconds,
    read_page,
    samples,
    value,
)
from tests.support import LOCAL_ENV, SPEC, TestClient
from tests.test_ready import env_for

AT_THE_DOOR = {**WITH_METRICS, "WAB_API_URL": "http://blocks-api:8001"}
NOT_FOUND = (404, {"detail": "Not Found"})


@pytest.fixture
def app() -> FastAPI:
    return create_app(AT_THE_DOOR)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def with_database(postgres: PostgresUrls, **more: str) -> dict[str, str]:
    return {**env_for(postgres), "WAB_METRICS_KEY": KEY, **more}


# The port and the key


def test_the_port_opens_only_with_a_key():
    assert serve.ports(WITH_METRICS) == [8000, 9464]
    assert serve.ports(AT_THE_DOOR) == [8000, 8001, 9464]
    assert serve.ports(LOCAL_ENV) == [8000]
    assert serve.ports({**LOCAL_ENV, "WAB_METRICS_KEY": " "}) == [8000]


def test_the_page_answers_on_its_port_with_the_key(client: TestClient):
    answer = client.get(PAGE, headers=KEYED)
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": KEY},
        {"Authorization": f"Bearer {KEY}x"},
        {"Authorization": f"Bearer {KEY[:-1]}"},
        {"Authorization": "Bearer "},
        {"Authorization": f"Basic {KEY}"},
        {"Authorization": b"Bearer \xff\xfe"},
        {"X-Metrics-Key": KEY},
    ],
)
def test_without_the_key_the_page_is_not_found(client: TestClient, headers: dict[str, Any]):
    answer = client.get(PAGE, headers=headers)
    assert (answer.status_code, answer.json()) == NOT_FOUND


@pytest.mark.parametrize("host", ["platform-api:8000", "blocks-api:8001", "blocks-api:8000"])
def test_the_key_opens_nothing_on_the_other_ports(client: TestClient, host: str):
    answer = client.get(f"http://{host}/metrics", headers=KEYED)
    assert (answer.status_code, answer.json()) == NOT_FOUND


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/healthz"),
        ("GET", "/api/v1/me"),
        ("GET", "/internal/v1/n8n/options"),
        ("GET", "/metrics/"),
        ("POST", "/metrics"),
        ("DELETE", "/metrics"),
    ],
)
def test_the_metrics_port_answers_nothing_else(client: TestClient, method: str, path: str):
    answer = client.request(
        method, f"http://platform-api:9464{path}", headers={**KEYED, "X-Dev-User": "alice"}
    )
    assert (answer.status_code, answer.json()) == NOT_FOUND


def test_at_n8n_s_door_the_metrics_port_is_not_found_even_with_the_key(
    monkeypatch: pytest.MonkeyPatch,
):
    """On Compose a block reaches platform-api's address on the blocks network, on any port."""
    door = N8nDoor(8001, frozenset({"172.20.0.5"}))
    monkeypatch.setattr("platform_api.app.door_for", lambda _: door)
    client = TestClient(create_app(AT_THE_DOOR))
    answer = client.get("http://172.20.0.5:9464/metrics", headers=KEYED)
    assert (answer.status_code, answer.json()) == NOT_FOUND
    assert client.get(PAGE, headers=KEYED).status_code == 200


def test_a_short_key_or_a_door_on_the_metrics_port_stops_the_start():
    with pytest.raises(ConfigError, match="WAB_METRICS_KEY needs at least 32"):
        create_app({**LOCAL_ENV, "WAB_METRICS_KEY": KEY[:31]})
    with pytest.raises(ConfigError, match="WAB_API_URL"):
        create_app({**WITH_METRICS, "WAB_API_URL": "http://blocks-api:9464"})


def test_the_key_is_in_no_printed_settings():
    assert KEY not in repr(settings_from_env(WITH_METRICS))


# What a request adds


ROUTE = "/api/v1/runs/{run_id}"


def test_a_request_counts_under_its_route_s_pattern(client: TestClient):
    client.get("/api/v1/runs/run_01JD1Z7K9Q3M5N8P2R4T6V8W0X")
    client.get("/api/v1/runs/run_01JD1Z7K9Q3M5N8P2R4T6V8W0Y")
    page = read_page(client)
    assert counted(page) == {("GET", ROUTE, "4xx", "ours"): 2}
    assert "run_01JD" not in page


class _OfflineFront:
    """A Planner whose model was too slow, so every answer is the fallback."""

    async def answer(self, body: object, viewer: object, key: object = None) -> OfflineReply:
        return offline("too_slow")


def test_a_planner_answer_that_fell_back_is_counted_though_it_is_a_200():
    """Review F30: a timeout came back as a 200 with answer=offline, unseen in request times."""
    app = create_app(WITH_METRICS)
    app.state.planner_front = _OfflineFront()
    client = TestClient(app, raise_server_exceptions=False)
    assert value(read_page(client), "wab_planner_offline_answers_total") == 0
    for _ in range(2):
        reply = client.post(
            "/api/v1/planner/answer", json={"text": "x"}, headers={"X-Dev-User": "alice"}
        )
        assert reply.json()["answer"] == "offline", reply.text
    assert value(read_page(client), "wab_planner_offline_answers_total") == 2


@pytest.mark.parametrize(
    "path",
    [
        "/no/such/place",
        "/api/v1/runs/run_1/../../../etc/passwd",
        '/x"} wab_runs_waiting 99',
        "/a%0Awab_runs_waiting%2099",
        "/alice@example.test",
        "/api/v1/runs/%00",
        "/%F0%9F%92%A3" * 50,
    ],
)
def test_an_address_that_matches_nothing_counts_as_unmatched(client: TestClient, path: str):
    client.get(path)
    assert counted(read_page(client)) == {("GET", "unmatched", "4xx", "ours"): 1}


def test_an_unknown_method_counts_as_other(client: TestClient):
    client.request("BREW", "/api/v1/runs/run_1")
    assert counted(read_page(client)) == {("other", ROUTE, "4xx", "ours"): 1}


def test_what_the_door_refuses_counts_as_unmatched(client: TestClient):
    client.get("http://blocks-api:8001/api/v1/me")
    assert counted(read_page(client)) == {("GET", "unmatched", "4xx", "ours"): 1}


def test_health_checks_and_the_page_s_own_readings_are_not_counted(client: TestClient):
    client.get("/healthz")
    client.get("/healthz/ready")
    client.put("/healthz")
    read_page(client)
    assert counted(read_page(client)) == {}


def test_the_practice_jira_stands_in_for_an_outside_system_so_it_is_not_counted(
    client: TestClient,
):
    client.get("/practice-jira/rest/api/2/search")
    assert counted(read_page(client)) == {}


def test_a_stream_counts_its_start_only(app: FastAPI):
    """The live activity view stays open for minutes. Its count is there while it still runs, and
    its time is the time to its start."""
    seen: list[str] = []
    after = 2.0

    async def frames() -> AsyncGenerator[str]:
        yield "data: one\n\n"
        await asyncio.sleep(after)
        seen.append("ended")
        yield "data: two\n\n"

    @app.get("/stream/{run_id}")
    async def stream(run_id: str) -> StreamingResponse:
        return StreamingResponse(frames(), media_type="text/event-stream")

    client = TestClient(app)
    assert client.get("/stream/run_1").text.count("data:") == 2
    assert seen == ["ended"]
    page = read_page(client)
    assert counted(page) == {("GET", "/stream/{run_id}", "2xx", "ours"): 1}
    assert own_seconds(page, "/stream/{run_id}") < after


def test_any_other_answer_s_time_runs_to_its_last_byte(app: FastAPI):
    async def rows() -> AsyncGenerator[str]:
        yield "a,b\n"
        await asyncio.sleep(0.3)
        yield "1,2\n"

    @app.get("/export")
    async def export() -> StreamingResponse:
        return StreamingResponse(rows(), media_type="text/csv")

    client = TestClient(app)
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
REQUEST = {"method", "route", "status", "cause"}
ALLOWED: dict[str, set[str]] = {
    "wab_http_request_duration_seconds_bucket": REQUEST | {"le"},
    "wab_http_request_duration_seconds_count": REQUEST,
    "wab_http_request_duration_seconds_sum": REQUEST,
    "wab_runs_last_day": {"state"},
    "wab_approval_requests_last_day": set(),
    "wab_runs_waiting": set(),
    "wab_planner_offline_answers_total": set(),
    "wab_check_ok": {"check"},
    "wab_check_not_run_yet": {"check"},
    **SEEN_IN_PYTHON,
    **{name: set[str]() for name in PROCESS},
}
"""Every metric the page may show, and every label it may carry. Add one here on purpose, and only
one that names no person, workflow, run or address (ADR 0073, section 3)."""
STATES = {
    "pending",
    "working",
    "proposed",
    "awaiting_approval",
    "acting",
    "succeeded",
    "rejected",
    "failed",
    "skipped",
    "expired",
    "lost",
}
CHECKS = {
    "activity_log",
    "activity_copy",
    "workflows",
    "self_test",
    "key_sweep",
    "old_traces",
    "postgresql",
    "sealing_key",
    "write_gateway",
    "start",
}
PERSON, WORKFLOW = "alice", "Software watchlist"


def test_every_metric_and_label_on_the_page_is_on_the_list(postgres: PostgresUrls):
    truncate_all(postgres.owner)
    app = create_app(with_database(postgres))
    routes = {*app.openapi()["paths"], "unmatched"}
    values = {
        "method": {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "other"},
        "route": routes,
        "status": {"2xx", "3xx", "4xx", "5xx"},
        "cause": {"ours", "outside", "not_set_up"},
        "state": STATES,
        "check": CHECKS,
        "generation": {"0", "1", "2"},
        "le": {"0.05", "0.1", "0.25", "0.5", "1.0", "2.0", "5.0", "10.0", "+Inf"},
    }
    with TestClient(app, raise_server_exceptions=False) as client:
        asyncio.run(_one_of_each(postgres))
        for method, path in itertools.product(("GET", "POST", "BREW"), sorted(routes)):
            if path != "/api/v1/runs/{run_id}/events":
                client.request(method, path, headers={"X-Dev-User": PERSON}, json={"text": PERSON})
        client.get(f"/api/v1/runs/run_secret?name={WORKFLOW}", headers={"X-Dev-User": PERSON})
        page = read_page(client)
    found = samples(page)
    assert {s.name for s in found} - PROCESS == set(ALLOWED) - PROCESS
    for sample in found:
        assert set(sample.labels) == ALLOWED[sample.name], sample
        for name, said in sample.labels.items():
            # A pattern such as {page:path} is {page} in the API's own list of routes.
            said = said.replace(":path}", "}")
            assert name in SEEN_IN_PYTHON["python_info"] or said in values[name], sample
    for secret in ("run_secret", PERSON, WORKFLOW, "uc_01JB7", "run_a", "localhost", "n8n:5678"):
        assert secret not in page


async def _one_of_each(postgres: PostgresUrls) -> None:
    async with opened(postgres) as db:
        await keep_run(db, "run_a", Succeeded(RunId("run_a"), Outcome.NOTHING_TO_WRITE, ()))


# The numbers from PostgreSQL


@asynccontextmanager
async def opened(postgres: PostgresUrls) -> AsyncGenerator[Database]:
    db = Database(postgres.contexts)
    await db.open()
    try:
        yield db
    finally:
        await db.close()


async def keep_run(
    db: Database,
    name: str,
    state: RunState,
    ago: timedelta = timedelta(hours=1),
    spec: RunSpec = SPEC,
) -> None:
    at = datetime.now(UTC) - ago
    record = RunRecord(
        run_id=RunId(name),
        spec=spec,
        started_by=UserId(PERSON),
        started_at=at,
        updated_at=at,
        version=1,
        state=state,
        retried_by=(),
        carry_forward=None,
    )
    async with db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, name)


async def ask(db: Database, name: str, ago: timedelta) -> None:
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "INSERT INTO orchestration.proposals"
            " (proposal_id, run_id, digest, actions, created_at)"
            " VALUES (%s, %s, 'sha256:x', '[]', now())",
            (f"prp_{name}", name),
        )
        await uow.conn.execute(
            "INSERT INTO orchestration.approval_requests"
            " (approval_id, run_id, proposal_id, digest, policy, parties, created_at)"
            " VALUES (%s, %s, %s, 'sha256:x', '{}', '[]', %s)",
            (f"apr_{name}", name, f"prp_{name}", datetime.now(UTC) - ago),
        )


DAY = timedelta(days=1)


async def _a_day_s_runs(db: Database) -> None:
    def done(name: str) -> Succeeded:
        return Succeeded(RunId(name), Outcome.NOTHING_TO_WRITE, ())

    def waiting(name: str) -> AwaitingApproval:
        return AwaitingApproval(RunId(name), ProposalId(f"prp_{name}"), ApprovalId(f"apr_{name}"))

    down = Failure(FailureReason.AGENT_ERROR, "x", retryable=False)
    failed = Failed(RunId("run_5"), Stage.WORKING, down, ResumeWork(2))
    await keep_run(db, "run_1", done("run_1"))
    await keep_run(db, "run_2", done("run_2"), ago=DAY - timedelta(minutes=5))
    await keep_run(db, "run_3", done("run_3"), ago=DAY + timedelta(minutes=5))
    await keep_run(db, "run_4", waiting("run_4"))
    await keep_run(db, "run_5", failed)
    await keep_run(db, "run_6", waiting("run_6"), ago=3 * DAY)
    await ask(db, "run_4", timedelta(hours=1))
    await ask(db, "run_6", 3 * DAY)
    for mark in ("test", "stops_at_gate", "beside"):
        test = replace(SPEC, **{mark: True})
        await keep_run(db, f"run_{mark}", done(f"run_{mark}"), spec=test)
        await keep_run(db, f"run_{mark}_w", waiting(f"run_{mark}_w"), spec=test)
        await ask(db, f"run_{mark}_w", timedelta(hours=1))


def test_the_run_numbers_cover_the_last_day_and_leave_out_test_runs(postgres: PostgresUrls):
    truncate_all(postgres.owner)

    async def fill() -> None:
        async with opened(postgres) as db:
            await _a_day_s_runs(db)

    with TestClient(create_app(with_database(postgres))) as client:
        asyncio.run(fill())
        page = read_page(client)
    runs = by(page, "wab_runs_last_day", "state")
    assert set(runs) == STATES, "a state nobody is in shows 0, so a graph has no gap"
    assert {state: n for state, n in runs.items() if n} == {
        "succeeded": 2,
        "awaiting_approval": 1,
        "failed": 1,
    }
    assert value(page, "wab_approval_requests_last_day") == 1
    assert value(page, "wab_runs_waiting") == 2, "a run waits however long ago it started"


# The checks


def checks(client: TestClient) -> dict[str, float]:
    return by(read_page(client), "wab_check_ok", "check")


def test_the_checks_say_what_the_ready_page_says_and_each_part_the_platform_must_have(
    postgres: PostgresUrls,
):
    truncate_all(postgres.owner)
    with TestClient(create_app(with_database(postgres))) as client:
        assert checks(client)["workflows"] == 0, "bootstrap has not run yet"
        loaded = [LoadedWorkflow("run", "W1", True, "abc")]
        record_status(postgres.owner, ready=True, detail="loaded", workflows=loaded)
        found = checks(client)
        ready = {c["name"]: float(c["ok"]) for c in client.get("/healthz/ready").json()["checks"]}
    assert found == {
        **ready,
        "postgresql": 1,
        "sealing_key": 0,
        "write_gateway": 1,
        "start": 1,
    }


def not_run_yet(client: TestClient) -> dict[str, float]:
    return by(read_page(client), "wab_check_not_run_yet", "check")


def test_a_daily_check_that_has_not_run_yet_says_so_for_26_hours_and_never_passes(
    postgres: PostgresUrls,
):
    """Platform check failing waits on it (ADR 0073). The ready page must not say it passed."""

    def first_loaded(ago: timedelta) -> None:
        # A later bootstrap, as at each deploy, must not start the 26 hours again.
        with psycopg.connect(postgres.owner) as conn:
            conn.execute(
                "UPDATE orchestration.engine_status SET first_loaded_at = now() - %s", (ago,)
            )
        record_status(postgres.owner, ready=True, detail="loaded", workflows=[])

    truncate_all(postgres.owner)
    with TestClient(create_app(with_database(postgres))) as client:
        assert not_run_yet(client) == {"self_test": 0, "key_sweep": 0}, "no bootstrap yet"
        record_status(postgres.owner, ready=True, detail="loaded", workflows=[])
        first_loaded(timedelta(hours=25))
        assert not_run_yet(client) == {"self_test": 1, "key_sweep": 1}
        ready = {c["name"]: c["ok"] for c in client.get("/healthz/ready").json()["checks"]}
        assert (ready["self_test"], ready["key_sweep"]) == (False, False)
        assert (checks(client)["self_test"], checks(client)["key_sweep"]) == (0, 0)
        first_loaded(timedelta(hours=27))
        assert not_run_yet(client) == {"self_test": 0, "key_sweep": 0}


def test_old_traces_wait_for_the_first_try_and_not_for_a_missing_setting(postgres: PostgresUrls):
    """ADR 0050 and ADR 0073: no alert before the job had its first chance, and no wait when it has
    none."""
    langfuse = LangfuseSettings("http://langfuse.invalid", "pk", "sk", "local")
    truncate_all(postgres.owner)
    with TestClient(create_app(with_database(postgres))) as client:
        record_status(postgres.owner, ready=True, detail="loaded", workflows=[])
        state = client.app.state  # type: ignore[attr-defined]
        assert "old_traces" not in not_run_yet(client), "no Langfuse here"
        off = state.settings
        state.settings = replace(off, langfuse=langfuse)
        assert (checks(client)["old_traces"], not_run_yet(client)["old_traces"]) == (0, 1)
        state.settings = replace(off, langfuse=replace(langfuse, environment=None))
        assert (checks(client)["old_traces"], not_run_yet(client)["old_traces"]) == (0, 0)
        state.settings = replace(off, langfuse=langfuse)
        with psycopg.connect(postgres.owner) as conn:
            conn.execute("INSERT INTO monitoring.old_traces (tried_at) VALUES (now())")
        assert (checks(client)["old_traces"], not_run_yet(client)["old_traces"]) == (0, 0)


def test_a_daily_check_that_ran_and_failed_is_not_one_that_has_not_run_yet(
    postgres: PostgresUrls,
):
    truncate_all(postgres.owner)
    with TestClient(create_app(with_database(postgres))) as client:
        record_status(postgres.owner, ready=True, detail="loaded", workflows=[])
        with psycopg.connect(postgres.owner) as conn:
            conn.execute(
                "INSERT INTO orchestration.self_tests (execution_id, workflow_id, sent_at)"
                " VALUES ('1', 'W1', now())"
            )
            conn.execute(
                "INSERT INTO orchestration.n8n_key_tests (key_id, planted_at)"
                " VALUES ('wab-test-1', now() - interval '10 minutes')"
            )
        assert not_run_yet(client) == {"self_test": 0, "key_sweep": 0}
        assert (checks(client)["self_test"], checks(client)["key_sweep"]) == (0, 0)


def test_a_lost_sealing_key_fails_its_check(postgres: PostgresUrls):
    truncate_all(postgres.owner)
    with TestClient(
        create_app(with_database(postgres, SETTINGS_ENCRYPTION_KEY="made-up"))
    ) as client:
        assert checks(client)["sealing_key"] == 1
    with TestClient(create_app(with_database(postgres))) as client:
        assert checks(client)["sealing_key"] == 0


def test_a_lost_write_gateway_fails_its_check(postgres: PostgresUrls):
    truncate_all(postgres.owner)
    app = create_app(with_database(postgres))
    with TestClient(app) as client:
        app.state.node_calls._gateway = None
        assert checks(client)["write_gateway"] == 0


def test_a_start_whose_look_at_every_workflow_failed_is_not_finished(postgres: PostgresUrls):
    class Sweep:
        looked_at_all = False

    truncate_all(postgres.owner)
    app = create_app(with_database(postgres))
    with TestClient(app) as client:
        app.state.builder.sweep = sweep = Sweep()
        assert checks(client)["start"] == 0
        sweep.looked_at_all = True
        assert checks(client)["start"] == 1
        app.state.builder.sweep = None


def test_an_app_that_never_started_says_so_and_shows_no_other_check(client: TestClient):
    page = read_page(client)
    assert by(page, "wab_check_ok", "check") == {"start": 0}
    assert not [s for s in samples(page) if s.name.startswith("wab_runs")]


# PostgreSQL down


class Broken:
    """A database nobody reaches, or one that takes the question and doesn't answer."""

    def __init__(self, hangs: bool) -> None:
        self.hangs = hangs
        self.asked = 0

    @asynccontextmanager
    async def transaction(self, _: str) -> AsyncGenerator[None]:
        self.asked += 1
        while self.hangs:
            await asyncio.sleep(0.001)
        raise psycopg.OperationalError("the server is gone")
        yield


@pytest.mark.parametrize("hangs", [False, True])
def test_the_page_still_answers_while_postgresql_is_down_and_says_so(
    postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch, hangs: bool
):
    monkeypatch.setattr("platform_api.metrics.POSTGRESQL_ANSWERS_IN", 0.05)
    truncate_all(postgres.owner)
    app = create_app(with_database(postgres, SETTINGS_ENCRYPTION_KEY="made-up"))
    with TestClient(app) as client:
        client.get("/api/v1/me", headers={"X-Dev-User": PERSON})
        working, app.state.db = app.state.db, Broken(hangs)
        page = read_page(client)
        app.state.db = working
    assert by(page, "wab_check_ok", "check") == {
        "activity_log": 1,
        "postgresql": 0,
        "sealing_key": 1,
        "write_gateway": 1,
        "start": 1,
    }
    assert counted(page)["GET", "/api/v1/me", "2xx", "ours"] == 1
    assert not [s for s in samples(page) if s.name.startswith(("wab_runs", "wab_approval"))]


@pytest.mark.anyio
async def test_readings_while_postgresql_hangs_ask_it_once(monkeypatch: pytest.MonkeyPatch):
    """Each reading that asked again would take one more of the pool's connections. Once it
    answers, the next reading asks again."""
    monkeypatch.setattr("platform_api.metrics.POSTGRESQL_ANSWERS_IN", 0.01)
    app = create_app(WITH_METRICS)
    app.state.db = broken = Broken(hangs=True)
    numbers = PlatformNumbers(app.state)
    for _ in range(3):
        assert await numbers.recorded() is None
    assert broken.asked == 1
    broken.hangs = False
    await asyncio.sleep(0.01)
    await numbers.recorded()
    assert broken.asked == 2
