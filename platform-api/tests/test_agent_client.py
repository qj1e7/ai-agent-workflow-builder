import asyncio
import json
import socket
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import uvicorn

from platform_api.orchestration.agents import (
    AgentRejected,
    AgentUnavailable,
    CallsFailed,
    Connected,
    ConnectRequest,
    DrafterFacts,
    GitHubProblem,
    GitHubWorking,
    HttpAgentRuntime,
    ModelAccess,
    ModelTestPassed,
    WorkflowDraftRequest,
    WorkflowNotDrafted,
)

pytestmark = pytest.mark.anyio

KEY = "sk-example-key-not-real-x7"
ACCESS = ModelAccess(
    style="anthropic", base_url="https://llm-gateway.aisg.sg", model="claude-haiku-5-5", api_key=KEY
)


def runtime(status: int, body: object, seen: list[httpx.Request]) -> HttpAgentRuntime:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return HttpAgentRuntime("http://agent-runtime:8100", "agent-key-not-real", client=client)


async def test_connect_posts_the_address_and_key_with_the_agent_key():
    seen: list[httpx.Request] = []
    answer = {
        "status": "connected",
        "style": "openai",
        "base_url": "https://x.example/v1",
        "models": [],
    }
    result = await runtime(200, answer, seen).connect_model(
        ConnectRequest(base_url="https://x.example", api_key=KEY)
    )
    assert isinstance(result, Connected)
    assert seen[0].url.path == "/v1/models/connect"
    assert seen[0].headers["X-Agent-Key"] == "agent-key-not-real"
    assert json.loads(seen[0].content) == {"base_url": "https://x.example", "api_key": KEY}


async def test_test_returns_the_runtimes_answer():
    seen: list[httpx.Request] = []
    answer = {"status": "passed", "seconds": 1.4, "text": "Two new releases came out."}
    result = await runtime(200, answer, seen).test_model(ACCESS)
    assert result == ModelTestPassed(seconds=1.4, text="Two new releases came out.")
    assert seen[0].url.path == "/v1/models/test"


async def test_a_refusal_that_echoes_the_key_does_not_keep_its_text():
    seen: list[httpx.Request] = []
    echo = {"detail": [{"msg": "bad", "input": {"api_key": KEY}}]}
    result = await runtime(422, echo, seen).test_model(ACCESS)
    assert isinstance(result, AgentRejected)
    assert KEY not in result.detail


async def test_a_runtime_that_is_down_is_unavailable():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(down))
    agents = HttpAgentRuntime("http://agent-runtime:8100", "agent-key-not-real", client=client)
    assert isinstance(
        await agents.connect_model(ConnectRequest(base_url="https://x", api_key=KEY)),
        AgentUnavailable,
    )
    assert isinstance(await runtime(503, {}, []).test_model(ACCESS), AgentUnavailable)


async def test_choose_and_draft_post_with_the_agent_key_and_read_either_answer():
    from platform_api.orchestration.agents import (
        ChooseRequest,
        Chosen,
        Drafted,
        DraftRequest,
        ModelProblem,
    )

    seen: list[httpx.Request] = []
    chosen = {"status": "chosen", "choice": {"decision": "cannot_do", "reason": "No."}}
    result = await runtime(200, chosen, seen).choose(
        ChooseRequest(task="book a room", library=[], model=ACCESS)
    )
    assert isinstance(result, Chosen)
    assert seen[0].url.path == "/v1/planner/choose"
    assert seen[0].headers["X-Agent-Key"] == "agent-key-not-real"

    drafted = {"status": "drafted", "draft": {"can_do": False, "name": "", "purpose": ""}}
    result = await runtime(200, drafted, seen).draft(DraftRequest(task="x", model=ACCESS))
    assert isinstance(result, Drafted) and seen[1].url.path == "/v1/cards/draft"

    problem = {"status": "problem", "reason": "too_slow", "message": "slow"}
    result = await runtime(200, problem, seen).draft(DraftRequest(task="x", model=ACCESS))
    assert isinstance(result, ModelProblem)


async def test_a_refused_draft_does_not_keep_the_key():
    from platform_api.orchestration.agents import DraftRequest

    seen: list[httpx.Request] = []
    echo = {"detail": [{"input": {"api_key": KEY}}]}
    result = await runtime(422, echo, seen).draft(DraftRequest(task="x", model=ACCESS))
    assert isinstance(result, AgentRejected) and KEY not in result.detail
    assert isinstance(
        await runtime(503, {}, seen).draft(DraftRequest(task="x", model=ACCESS)), AgentUnavailable
    )


async def test_the_github_check_posts_nothing_but_the_agent_key_and_reads_both_answers():
    seen: list[httpx.Request] = []
    working = await runtime(
        200, {"status": "working", "using_token": True, "expires_at": "2026-11-14T09:00:00Z"}, seen
    ).check_github()
    assert isinstance(working, GitHubWorking) and working.using_token
    assert seen[0].url.path == "/v1/connections/github/check"
    assert seen[0].headers["X-Agent-Key"] == "agent-key-not-real"
    assert seen[0].content == b""

    problem = await runtime(
        200, {"status": "problem", "reason": "token_refused", "message": "m"}, []
    ).check_github()
    assert isinstance(problem, GitHubProblem) and problem.reason == "token_refused"

    assert isinstance(await runtime(502, {}, []).check_github(), AgentUnavailable)
    assert isinstance(await runtime(404, {}, []).check_github(), AgentRejected)
    assert isinstance(await runtime(200, {"status": "odd"}, []).check_github(), AgentRejected)


class Watch:
    """What the client tells about the connected model's calls."""

    def __init__(self, fails: bool = False) -> None:
        self.seen: list[tuple[ModelAccess, str | CallsFailed]] = []
        self.fails = fails

    async def seen_calls(self, access: ModelAccess, found: str | CallsFailed) -> None:
        self.seen.append((access, found))
        if self.fails:
            raise RuntimeError("the store is down")


def answering(
    body: object, calls: str | None, path_seen: list[str] | None = None
) -> HttpAgentRuntime:
    def handle(request: httpx.Request) -> httpx.Response:
        if path_seen is not None:
            path_seen.append(request.url.path)
        headers = {} if calls is None else {"X-Model-Calls": calls}
        return httpx.Response(200, json=body, headers=headers)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return HttpAgentRuntime("http://agent-runtime:8100", "agent-key-not-real", client=client)


TESTED = {"status": "passed", "seconds": 1.4, "text": "Two new releases came out."}
REFUSED = {"status": "problem", "reason": "out_of_credit", "message": "The provider refused."}


async def test_what_the_models_calls_found_is_told_with_the_access_they_used():
    from platform_api.orchestration.agents import ChooseRequest, ModelProblem

    watch = Watch()
    agents = answering(REFUSED, "out_of_credit")
    agents.watch_model_calls(watch)
    result = await agents.choose(ChooseRequest(task="book a room", library=[], model=ACCESS))
    assert isinstance(result, ModelProblem) and result.reason == "out_of_credit"
    tested = answering(TESTED, "answered")
    tested.watch_model_calls(watch)
    await tested.test_model(ACCESS)
    assert watch.seen == [(ACCESS, "out_of_credit"), (ACCESS, "answered")]


async def test_a_call_with_no_model_or_no_word_about_it_tells_nothing():
    watch = Watch()
    for calls in (None, "the provider said: sk" + "-example-key-not-real-x7", "ANSWERED"):
        agents = answering(TESTED, calls)
        agents.watch_model_calls(watch)
        await agents.test_model(ACCESS)
    connect = answering(
        {"status": "connected", "style": "openai", "base_url": "https://x/v1", "models": []},
        "answered",
    )
    connect.watch_model_calls(watch)
    await connect.connect_model(ConnectRequest(base_url="https://x", api_key=KEY))
    assert watch.seen == []


async def test_a_call_the_provider_failed_is_told_with_its_status_and_model():
    """#476: the runtime says the status and the model of a call the provider failed, as a 400
    it called invalid. Anything else after `failed` is never read."""
    watch = Watch()
    for calls in (
        "failed 400 claude-haiku-5-5",
        "failed 400",
        "failed 200 claude-haiku-5-5",
        "failed 400 claude haiku",
        "failed 400 claude-haiku-5-5; the provider said: invalid",
    ):
        agents = answering(TESTED, calls)
        agents.watch_model_calls(watch)
        await agents.test_model(ACCESS)
    assert watch.seen == [(ACCESS, CallsFailed(400, "claude-haiku-5-5"))]


async def test_a_watch_that_fails_never_fails_the_call():
    agents = answering(TESTED, "answered")
    agents.watch_model_calls(Watch(fails=True))
    assert isinstance(await agents.test_model(ACCESS), ModelTestPassed)


DRAFT = WorkflowDraftRequest(words="Book a room every Friday", facts=DrafterFacts(), model=ACCESS)
QUESTION = {
    "status": "not_drafted",
    "why": "needs_input",
    "message": "Which booking system?",
    "catalogue": "checked",
    "sent_back": [],
    "turns": 0,
}
READING = b'{"stage":"reading_request"}\n'
FINAL = (
    json.dumps({"result": {**QUESTION, "missing": "booking_system"}, "calls": None}) + "\n"
).encode()


def stream_client(
    body: bytes | httpx.AsyncByteStream, posted: list[httpx.Request]
) -> HttpAgentRuntime:
    def serve(request: httpx.Request) -> httpx.Response:
        posted.append(request)
        headers = {"Content-Type": "application/x-ndjson"}
        if isinstance(body, bytes):
            return httpx.Response(200, content=body, headers=headers)
        return httpx.Response(200, stream=body, headers=headers)

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    return HttpAgentRuntime("http://agent-runtime:8100", "agent-key-not-real", client=client)


async def test_progress_precedes_the_private_result_on_the_same_authenticated_post():
    posted: list[httpx.Request] = []
    reported: list[str] = []
    watch = Watch()

    async def report(stage: str) -> None:
        reported.append(stage)

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield READING[:7]
            yield READING[7:] + b'{"stage":"searching_catalogue"}\n'
            assert reported == ["reading_request", "searching_catalogue"]
            assert watch.seen == []
            yield b'{"stage":"checking_plan"}\n' + FINAL.replace(b"null", b'"failed 400 model-2"')

    agents = stream_client(Chunks(), posted)
    agents.watch_model_calls(watch)
    result = await agents.draft_workflow(DRAFT, report=report)
    assert isinstance(result, WorkflowNotDrafted) and result.missing == "booking_system"
    assert reported == ["reading_request", "searching_catalogue", "checking_plan"]
    assert watch.seen == [(ACCESS, CallsFailed(400, "model-2"))]
    assert len(posted) == 1
    request = posted[0]
    assert request.method == "POST" and request.url.path == "/v1/workflows/draft"
    assert request.headers["Accept"] == "application/x-ndjson"
    assert request.headers["X-Agent-Key"] == "agent-key-not-real"
    assert json.loads(request.content) == DRAFT.model_dump(mode="json")


async def test_a_json_runtime_can_answer_the_stream_request_without_a_second_post():
    watch = Watch()
    paths: list[str] = []
    agents = answering(QUESTION, "answered", paths)
    agents.watch_model_calls(watch)

    async def unexpected(stage: str) -> None:
        pytest.fail(stage)

    result = await agents.draft_workflow(DRAFT, report=unexpected)
    assert isinstance(result, WorkflowNotDrafted) and result.missing is None
    assert watch.seen == [(ACCESS, "answered")]
    assert paths == ["/v1/workflows/draft"]


async def test_a_failed_progress_write_never_loses_the_draft_or_logs_private_text(
    caplog: pytest.LogCaptureFixture,
):
    posted: list[httpx.Request] = []
    agents = stream_client(READING + FINAL, posted)

    async def unavailable(stage: str) -> None:
        raise RuntimeError("private database detail")

    result = await agents.draft_workflow(DRAFT, report=unavailable)
    assert isinstance(result, WorkflowNotDrafted) and result.missing == "booking_system"
    assert "private database detail" not in caplog.text and len(posted) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"",
        READING,
        b'{"stage":"injected"}\n' + FINAL,
        b'{"stage":"reading_request","words":"private"}\n' + FINAL,
        FINAL[:-1],
        FINAL + READING,
        FINAL + FINAL,
        FINAL.replace(b"booking_system", b"untrusted"),
        FINAL.replace(b"needs_input", b"failed"),
        FINAL.replace(b"null", b'"private"'),
        b'{"result":{},"calls":"answered"}\n',
        b" " * (4 * 1024 * 1024) + FINAL,
    ],
    ids=[
        "empty",
        "no-result",
        "unknown-stage",
        "extra-words",
        "truncated",
        "stage-after-result",
        "two-results",
        "unknown-field",
        "question-on-a-failure",
        "bad-health",
        "bad-result",
        "oversize",
    ],
)
async def test_bad_streams_do_not_resubmit_or_expose_the_body(body: bytes):
    posted: list[httpx.Request] = []
    watch = Watch()
    reported: list[str] = []

    async def report(stage: str) -> None:
        reported.append(stage)

    agents = stream_client(body, posted)
    agents.watch_model_calls(watch)
    result = await agents.draft_workflow(DRAFT, report=report)
    assert isinstance(result, AgentRejected) and "private" not in result.detail
    assert len(posted) == 1 and not watch.seen
    assert reported == (["reading_request"] if body == READING else [])


@pytest.mark.parametrize("cancel", [True, False], ids=["cancelled", "deadline"])
async def test_stopping_a_draft_closes_the_stream_and_never_starts_another(
    monkeypatch: pytest.MonkeyPatch, cancel: bool
):
    from platform_api.orchestration import agents

    posted: list[httpx.Request] = []
    reading = asyncio.Event()
    closed = asyncio.Event()

    class Paused(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield READING
            await asyncio.Event().wait()

        async def aclose(self) -> None:
            closed.set()

    async def report(stage: str) -> None:
        reading.set()

    if not cancel:
        monkeypatch.setattr(agents, "DRAFT_WAIT_SECONDS", 0.05)
    client = stream_client(Paused(), posted)
    pending = asyncio.create_task(client.draft_workflow(DRAFT, report=report))
    await asyncio.wait_for(reading.wait(), timeout=2)
    if cancel:
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
    else:
        assert isinstance(await asyncio.wait_for(pending, timeout=2), AgentUnavailable)
    assert closed.is_set() and len(posted) == 1


async def test_an_idle_connection_is_let_go_well_before_the_runtime_closes_it():
    """#494: uvicorn in the agent runtime closes a connection after 5 idle seconds, its default,
    and this client kept one for 5 too. A call sent on it just as the runtime closed it got no
    answer, and saving the AI model answered 502. The client now lets an idle connection go
    while the runtime still holds it open, so it never sends on one the runtime is closing."""
    clients: list[object] = []

    async def runtime_app(scope: Any, receive: Any, send: Any) -> None:
        assert scope["type"] == "http"
        clients.append(scope["client"])
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": json.dumps(TESTED).encode()})

    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    config = uvicorn.Config(runtime_app, lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    agents = HttpAgentRuntime(f"http://127.0.0.1:{port}", "agent-key-not-real")
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        assert isinstance(await agents.test_model(ACCESS), ModelTestPassed)
        # Idle for 2 seconds less than the runtime keeps a connection, so it is still open there.
        await asyncio.sleep(config.timeout_keep_alive - 2)
        assert isinstance(await agents.test_model(ACCESS), ModelTestPassed)
    finally:
        await agents.close()
        server.should_exit = True
        await serving
    assert clients[0] != clients[1], "the call went on a connection the runtime was soon to close"
