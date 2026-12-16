"""Every model call is traced (ADR 0050, amended 17 Dec 2026): the Planner's turns and the agents'
runs with their words, and every other job with its model, tokens and time, and no words at all."""

import contextvars
import json
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from evals.fix import FIX, STARTED, Clock, Fakes, RecordedChat, prices, request_of
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from pydantic import BaseModel

from agent_runtime.addresses import AddressPolicy
from agent_runtime.api import HttpCallbacks, Runtime, Settings, create_app
from agent_runtime.card_runner import CardRunner
from agent_runtime.contract import ModelAccess
from agent_runtime.contracts import (
    card_request,
    cause_request,
    choose_request,
    draft_request,
    explain_wording_request,
    fix_start_request,
    refine_start_request,
    scenario_explain_request,
    scenario_write_request,
    traced_answer_request,
    watchlist_request,
)
from agent_runtime.fixing.coordinator import coordinating
from agent_runtime.model_access import ModelProbe
from agent_runtime.monitoring.langfuse_tracing import LangfuseTracing
from agent_runtime.monitoring.masking import Masker
from agent_runtime.monitoring.tracing import NoTracing
from agent_runtime.planner import FixedPlanner
from agent_runtime.summary import ModelSummarizer, TemplateSummarizer
from agent_runtime.version_checker import VersionChecker
from tests.fakes import FakeClock, FakeJira, FakeSource, github_from, langgraph_tags
from tests.test_api import BASE_ENV, KEY, ORIGIN, Posts
from tests.test_trace_masking import (
    ENV,
    IN_ERROR,
    IN_SETTINGS,
    MARKER,
    MODEL_KEY,
    PLANTED,
    ToolChat,
    everything_in,
    langfuse,
)
from tests.test_workflow_drafter import CATALOGUE
from tests.test_workflow_drafter import request as workflow_request

ACCESS = ModelAccess(
    style="anthropic", base_url="https://llm.example", model="claude-sonnet-5-5", api_key=MODEL_KEY
)
KEPT = {
    "langfuse.trace.name",
    "session.id",
    "langfuse.environment",
    "langfuse.release",
    "langfuse.internal.as_root",
    "langfuse.internal.is_app_root",
    "langfuse.observation.type",
    "langfuse.observation.level",
    "langfuse.observation.status_message",
    "langfuse.observation.completion_start_time",
    "langfuse.observation.model.name",
    "langfuse.observation.model.parameters",
    "langfuse.observation.usage_details",
    "langfuse.observation.cost_details",
}
"""Everything a job's trace may say. None of it is a word a person or a model wrote."""


class Chat(ToolChat):
    """Answers every call with the same words, under a model's name, as a real provider does."""

    model: str = "claude-sonnet-5-5"

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        if not self.script:
            self.script.append(
                AIMessage(
                    f"{MARKER} the key was {MODEL_KEY} and the setting {IN_SETTINGS}",
                    usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
                )
            )
        return super()._generate(*args, **kwargs)


@dataclass(frozen=True)
class Job:
    path: str
    request: BaseModel
    name: str
    session: str | None = None
    words: bool = False


ANSWER = traced_answer_request()
assert ANSWER.trace is not None
JOBS = [
    Job("/v1/planner/answer", ANSWER, "planner-turn", ANSWER.trace.chat, words=True),
    Job("/v1/tasks", card_request("run_01CARD"), "agent-run", "run_01CARD", words=True),
    Job("/v1/tasks", watchlist_request("run_01WATCH"), "agent-run", "run_01WATCH", words=True),
    Job("/v1/cards/draft", draft_request(), "agent-draft"),
    Job("/v1/planner/choose", choose_request(), "agent-choice"),
    Job("/v1/workflows/explain", explain_wording_request(), "workflow-explain"),
    Job("/v1/troubleshooter/cause", cause_request(), "stop-cause"),
    Job("/v1/simulation/scenarios", scenario_write_request(), "practice-cases"),
    Job("/v1/simulation/explain", scenario_explain_request(), "practice-explain"),
    Job("/v1/workflows/draft", workflow_request(), "workflow-draft"),
    Job("/v1/models/test", ACCESS, "model-test"),
]
"""Each job a person's request starts and waits for. A fix and a refinement run on afterwards, so
they have tests of their own."""
RUN_ON = {"/v1/fixes", "/v1/refinements"}
job_ids = [f"{job.path} {job.session or ''}".strip() for job in JOBS]


def runtime_with(chat: BaseChatModel) -> Runtime:
    clock = FakeClock()
    source = FakeSource(langgraph_tags())
    return Runtime(
        checker=VersionChecker(github_from(source), TemplateSummarizer(), sleep=clock.sleep),
        planner=FixedPlanner(),
        clock=clock,
        callbacks=HttpCallbacks(transport=httpx.MockTransport(Posts())),
        cards=CardRunner(github_from(source), lambda _, card: FakeJira(), sleep=clock.sleep),
        chat_source=lambda access: lambda timeout: chat,
        summarizer_for=lambda access: ModelSummarizer(access.model, factory=lambda name: chat),
    )


def client_with(tracing: LangfuseTracing | NoTracing, chat: BaseChatModel) -> TestClient:
    settings = Settings.from_env({**BASE_ENV, "N8N_CATALOGUE": str(CATALOGUE)})
    probe = ModelProbe(
        AddressPolicy(resolver=lambda host: ["8.8.8.8"]),
        factory_for=lambda access: lambda name: chat,
    )
    app = create_app(settings, runtime_with(chat), models=probe, tracing=tracing)
    return TestClient(app, headers={"X-Agent-Key": KEY})


def body_of(job: Job) -> dict[str, Any]:
    body = json.loads(job.request.model_dump_json())
    access = json.loads(ACCESS.model_dump_json())
    return access if isinstance(job.request, ModelAccess) else {**body, "model": access}


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
def tracing(exporter: InMemorySpanExporter) -> Iterator[LangfuseTracing]:
    adapter = langfuse(Masker.from_env(ENV), exporter)
    yield adapter
    adapter.shutdown()


def spans_of(
    tracing: LangfuseTracing, exporter: InMemorySpanExporter, name: str
) -> tuple[ReadableSpan, list[ReadableSpan]]:
    """The one trace sent: its top span, and its model calls."""
    tracing.flush()
    spans = exporter.get_finished_spans()
    [top] = [span for span in spans if span.name == name]
    calls = [span for span in spans if span is not top]
    assert {c.context.trace_id for c in calls if c.context} <= {
        top.context.trace_id if top.context else 0
    }
    return top, calls


@pytest.mark.parametrize("job", JOBS, ids=job_ids)
def test_each_job_is_one_trace_under_its_name_with_every_model_call_it_made(
    job: Job, tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    chat = Chat()
    assert client_with(tracing, chat).post(job.path, json=body_of(job)).status_code == 200
    top, calls = spans_of(tracing, exporter, job.name)
    assert len(calls) == len(chat.calls) >= 1
    assert (top.attributes or {}).get("session.id") == job.session
    for call in calls:
        said = call.attributes or {}
        assert said["langfuse.trace.name"] == job.name
        assert said.get("session.id") == job.session
        assert said["langfuse.observation.type"] == "generation"
        assert said["langfuse.observation.model.name"] == "claude-sonnet-5-5"
        usage = json.loads(str(said["langfuse.observation.usage_details"]))
        assert (usage["input"], usage["output"]) == (120, 30)


@pytest.mark.parametrize("job", JOBS, ids=job_ids)
def test_only_a_turn_and_a_run_are_traced_with_their_words_and_no_job_with_a_key(
    job: Job, tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    chat = Chat(script=[RuntimeError(f"{MARKER} 401 for {IN_ERROR}")])
    client = client_with(tracing, chat)
    body = body_of(job)
    client.post(job.path, json=body)
    # A task runs once for its id.
    client.post(job.path, json=body | ({"task_id": "again"} if "task_id" in body else {}))
    assert len(chat.calls) >= 2, "one call the provider failed, and one it answered"
    tracing.flush()
    spans = exporter.get_finished_spans()
    sent = "\n".join(everything_in(span) for span in spans)
    assert [planted for planted in PLANTED if planted in sent] == []
    assert (MARKER in sent) is job.words
    if not job.words:
        assert {key for span in spans for key in span.attributes or {}} <= KEPT
        failed = [span for span in spans if span.status.status_code is StatusCode.ERROR]
        assert {span.status.description for span in failed} == {"RuntimeError"}


def test_every_route_that_is_handed_a_model_is_on_the_list():
    """A new route that calls a model would cost money nobody can see."""
    app = client_with(NoTracing(), Chat()).app
    assert isinstance(app, FastAPI)
    handed = {route.path for route in app.routes if isinstance(route, APIRoute) and _model(route)}
    assert handed == {job.path for job in JOBS} | RUN_ON


def _model(route: APIRoute) -> bool:
    return any(
        kind is ModelAccess
        or (
            isinstance(kind, type)
            and issubclass(kind, BaseModel)
            and "ModelAccess" in str(getattr(kind.model_fields.get("model"), "annotation", ""))
        )
        for kind in route.endpoint.__annotations__.values()
    )


def test_a_watchlist_run_that_writes_its_sentence_without_a_model_is_not_traced(
    tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    body = json.loads(watchlist_request("run_01WATCH").model_dump_json()) | {"model": None}
    answer = client_with(tracing, Chat()).post("/v1/tasks", json=body)
    assert answer.json()["status"] == "finished"
    tracing.flush()
    assert exporter.get_finished_spans() == ()


# A fix and a refinement


@pytest.mark.parametrize(
    ("path", "request_", "runs", "name", "session"),
    [
        ("/v1/fixes", fix_start_request(), "run_fix", "fix", "run_01JB8FIXSTOP"),
        (
            "/v1/refinements",
            refine_start_request(),
            "run_refinement",
            "refinement",
            "dw_01JB8DRAFTED",
        ),
    ],
)
def test_a_fix_s_calls_are_one_trace_in_its_run_s_session(
    path: str,
    request_: BaseModel,
    runs: str,
    name: str,
    session: str,
    monkeypatch: pytest.MonkeyPatch,
    tracing: LangfuseTracing,
    exporter: InMemorySpanExporter,
):
    ended = threading.Event()

    def run(body: Any, chats: Callable[[ModelAccess], Any], *_: object) -> None:
        for model in ("claude-sonnet-5-5", "claude-haiku-5-5"):
            chats(body.model.model_copy(update={"model": model}))(5).invoke(
                f"{MARKER} {body.token}"
            )

    def ending(*args: Any) -> None:
        try:
            run(*args)
        finally:
            ended.set()

    monkeypatch.setattr(f"agent_runtime.api.{runs}", ending)
    chat = Chat()
    body = json.loads(request_.model_dump_json()) | {"platform_url": ORIGIN}
    assert client_with(tracing, chat).post(path, json=body).status_code == 202
    assert ended.wait(5)
    for thread in threading.enumerate():
        if thread.name == "fix":
            thread.join(5)
    top, calls = spans_of(tracing, exporter, name)
    assert (top.attributes or {})["session.id"] == session
    assert len(calls) == len(chat.calls) == 2
    sent = "\n".join(everything_in(span) for span in (top, *calls))
    assert MARKER not in sent and body["token"] not in sent


def test_tracing_a_fix_changes_nothing_it_does_and_leaves_no_call_out(
    tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    case = next(c for c in FIX.cases() if c.id == "fixable-renamed-repository")

    def fixed(models: Callable[[Any], Any]) -> tuple[object, RecordedChat]:
        clock = Clock(STARTED)
        chat = RecordedChat(turns=list(case.replies), clock=clock)
        fakes = Fakes(case, clock)
        done = coordinating(
            request_of(case), models(lambda _t: chat), fakes.parts(), prices(), clock
        )
        return done.outcome, chat

    plain, _ = fixed(lambda chat_for: chat_for)
    with tracing.job("fix", session="run_01FIX") as traced:
        outcome, chat = fixed(traced.models)
    assert outcome == plain
    _, calls = spans_of(tracing, exporter, "fix")
    assert len(calls) == len(case.replies) - len(chat.turns) >= 2


def test_a_call_in_a_thread_the_job_gave_its_context_is_in_the_job_s_trace(
    tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    chat = Chat()
    with tracing.job("workflow-draft") as traced:
        model = traced.models(lambda timeout: chat)(5)
        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(model.invoke, "hi"))
        thread.start()
        thread.join()
    assert len(spans_of(tracing, exporter, "workflow-draft")[1]) == 1


# Langfuse off, down, slow or full


def test_turned_off_a_job_s_models_are_the_same():
    chat = Chat()
    with NoTracing().job("workflow-draft") as traced:
        assert traced.models(lambda timeout: chat)(5) is chat


class Down(InMemorySpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        raise httpx.ConnectError("Langfuse is down")


class Stuck(InMemorySpanExporter):
    """A Langfuse that takes the spans and doesn't answer until it is let go."""

    def __init__(self) -> None:
        super().__init__()
        self.let_go = threading.Event()
        self.waited_out = False

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.waited_out = not self.let_go.wait(20)
        return super().export(spans)


@pytest.mark.parametrize(
    "job", [j for j in JOBS if j.path != "/v1/models/test"], ids=lambda j: j.name
)
def test_a_job_answers_the_same_whether_langfuse_is_off_down_or_stuck(job: Job):
    stuck = Stuck()
    off: LangfuseTracing | NoTracing = NoTracing()
    adapters = [langfuse(Masker(), Down()), langfuse(Masker(), stuck)]
    answers: list[object] = []
    for tracing in (off, *adapters):
        answer = client_with(tracing, Chat()).post(job.path, json=body_of(job))
        assert answer.status_code == 200
        answers.append(_without_ids(answer.json()))
    assert not stuck.waited_out, "every answer came while Langfuse still held the spans"
    assert answers[0] == answers[1] == answers[2]
    stuck.let_go.set()
    for adapter in adapters:
        adapter.shutdown()


def _without_ids(answer: Any) -> Any:
    """Each proposal gets an id of its own at random."""
    match answer:
        case dict():
            return {k: _without_ids(v) for k, v in answer.items() if not k.endswith("_id")}
        case list():
            return [_without_ids(item) for item in answer]
        case _:
            return answer


def test_a_job_past_the_limit_of_open_traces_goes_on_untraced():
    exporter = InMemorySpanExporter()
    tracing = langfuse(Masker(), exporter, limit=0)
    chat = Chat()
    answer = client_with(tracing, chat).post("/v1/models/test", json=body_of(JOBS[-1]))
    tracing.flush()
    tracing.shutdown()
    assert answer.status_code == 200 and len(chat.calls) == 1
    assert exporter.get_finished_spans() == ()


def test_an_error_in_a_job_is_raised_on_and_only_its_type_is_traced(
    tracing: LangfuseTracing, exporter: InMemorySpanExporter
):
    with pytest.raises(RuntimeError, match=MARKER), tracing.job("workflow-draft", MODEL_KEY):
        raise RuntimeError(f"{MARKER} {MODEL_KEY}")
    top, _ = spans_of(tracing, exporter, "workflow-draft")
    assert (top.attributes or {})["langfuse.observation.status_message"] == "RuntimeError"
    assert MARKER not in everything_in(top)
