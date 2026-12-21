"""Why a Planner turn fails or times out, and what the log and the metrics page say when it does.

The model calls here go through the runtime's real HTTP model client, the address guard included,
to the fake gateway in tests/fake_gateway.py on a local socket, so the client's own retries and
timeouts are the real ones."""

import logging
import re
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from agent_runtime.addresses import AddressPolicy
from agent_runtime.answers import TaskRead, answer_task
from agent_runtime.api import Settings, create_app
from agent_runtime.call_failures import CALL_FAILURES, TurnTimeout, described, failure_of
from agent_runtime.contract import (
    AnswerRequest,
    FreeReplyAnswer,
    ModelAccess,
    ModelProblem,
)
from agent_runtime.drafting import structured
from agent_runtime.guarded import GuardedModels
from agent_runtime.model_access import problem_for
from agent_runtime.questions import QuestionReply
from agent_runtime.turn_time import TurnClock
from tests.fake_gateway import (
    ERRORS,
    FakeGateway,
    Fault,
    always,
    refused_address,
    unanswered_address,
)
from tests.fakes import ScriptedChat
from tests.metrics_support import METRICS_KEY, read_page, samples
from tests.simulate_planner_timeouts import AGENT_KEY, JIRA, MODEL_KEY
from tests.test_free_reply import CLEAN, HELPFUL, WEATHER, asked_shapes, request
from tests.test_questions import FACTS, reading

LISTED = AddressPolicy(listed_hosts=frozenset({"127.0.0.1"}))
WAIT = 0.5
"""The timeout of the calls below, so a slow gateway fails them quickly."""


def access(base_url: str) -> ModelAccess:
    return ModelAccess(
        style="openai", base_url=base_url, model="claude-sonnet-5-5", api_key=MODEL_KEY
    )


def failed_call(base_url: str, timeout: float = WAIT) -> Exception:
    """The error the runtime's model client raises for one TaskRead call to `base_url`."""
    model = GuardedModels(LISTED).factory_for(access(base_url), timeout)("claude-sonnet-5-5")
    with pytest.raises(Exception) as raised:
        structured(model, TaskRead).invoke([("human", "Check LangGraph every Monday")])
    assert isinstance(raised.value, Exception)
    return raised.value


# Each kind of failure, as the real client meets it


@pytest.mark.parametrize(
    ("fault", "kind"),
    [
        (Fault("first_byte", 3), "read_timeout"),
        (Fault("body", 3), "read_timeout"),
        (Fault("drop"), "connection_dropped"),
        (Fault("status", status=429), "rate_limited"),
        (Fault("status", status=500), "provider_error"),
        (Fault("status", status=502), "provider_error"),
        (Fault("status", status=504), "gateway_timeout"),
        (Fault("status", status=403), "gateway_refused"),
    ],
    ids=str,
)
def test_a_failed_call_says_its_kind_and_the_client_asks_only_once(fault: Fault, kind: str):
    """The client's own retries are off (max_retries=0), so one call is one request whatever
    the failure: no retry hides inside a timeout."""
    with FakeGateway(JIRA.answers, always(fault)) as gateway:
        error = failed_call(gateway.base_url)
        assert gateway.tools() == ["TaskRead"]
    assert failure_of(error) == kind


def test_a_refused_connection_and_one_never_accepted_are_told_apart():
    with refused_address() as address:
        # Windows retries a refused local connection for about two seconds.
        # Allow the OS to report the refusal before the client gives up.
        assert failure_of(failed_call(address, timeout=5)) == "connect_failed"
    with unanswered_address() as address:
        assert failure_of(failed_call(address)) == "connect_timeout"


def test_both_timeouts_are_too_slow_to_the_platform_but_not_to_the_log():
    with unanswered_address() as address:
        connect = failed_call(address)
    with FakeGateway(JIRA.answers, always(Fault("first_byte", 3))) as gateway:
        read = failed_call(gateway.base_url)
    assert type(connect).__name__ == type(read).__name__ == "OpenAITimeoutError"
    assert problem_for(connect).reason == problem_for(read).reason == "too_slow"
    assert described(connect) == "connect_timeout (OpenAITimeoutError)"
    assert described(read) == "read_timeout (OpenAITimeoutError)"


def test_the_description_says_the_status_and_never_the_provider_s_words():
    with FakeGateway(JIRA.answers, always(Fault("status", status=429))) as gateway:
        error = failed_call(gateway.base_url)
    said = described(error)
    assert said == "rate_limited (OpenAIRateLimitError, status 429)"
    assert ERRORS[429][1] not in said
    assert MODEL_KEY not in said


def test_the_guard_the_turn_limit_and_our_own_code_have_kinds_of_their_own():
    policy = AddressPolicy(resolver=lambda _: ["10.0.0.7"])
    model = GuardedModels(policy).factory_for(access("https://inside.example/v1"), WAIT)("m")
    with pytest.raises(Exception) as guarded:
        model.invoke("hello")
    assert isinstance(guarded.value, Exception)
    assert failure_of(guarded.value) == "address_refused"
    assert failure_of(TurnTimeout("0.4 s left of the turn")) == "turn_limit"
    assert failure_of(ValueError("a bug")) == "ours"
    assert set(CALL_FAILURES) >= {"address_refused", "turn_limit", "ours"}


# The turn's time


class Moment:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_each_call_waits_at_most_for_what_is_left_of_the_turn():
    moment = Moment()
    given: list[float] = []
    chat = ScriptedChat()

    def chat_for(timeout: float) -> ScriptedChat:
        given.append(timeout)
        return chat

    clock = TurnClock(limit=32.0, clock=moment)
    bound = clock.bound(chat_for)
    bound(8.0)
    moment.now = 27.0
    bound(8.0)
    moment.now = 31.5
    with pytest.raises(TurnTimeout):
        bound(8.0)
    assert given == [8.0, 5.0]
    assert clock.calls == 2


def test_a_free_reply_with_no_time_left_for_its_verifier_is_never_shown():
    """The longest rules-mode chain, each call taking 10.5 s on the turn's clock: the verifier
    has half a second left, so it isn't asked and the free reply falls back (ADR 0047)."""
    moment = Moment()

    def a_slow_call() -> None:
        moment.now += 10.5

    no = QuestionReply(about_their_data=False)
    chat = ScriptedChat(structured=[reading(), no, HELPFUL, CLEAN], on_call=a_slow_call)

    def plain(timeout: float) -> ScriptedChat:
        return chat

    clock = TurnClock(clock=moment)
    result = answer_task(request(WEATHER, facts=FACTS), clock.bound(plain))
    assert asked_shapes(chat) == ["TaskRead", "QuestionReply", "ReplyEnvelope"]
    assert not isinstance(result, ModelProblem)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.text != HELPFUL.text
    assert result.answer.text.startswith("I didn’t follow that.")


# The answer route, through the real client


@pytest.fixture
def caught(caplog: pytest.LogCaptureFixture) -> Generator[pytest.LogCaptureFixture]:
    with caplog.at_level(logging.INFO, logger="agent_runtime"):
        yield caplog


def app(mode: str = "rules") -> TestClient:
    env = {
        "AGENT_API_KEY": AGENT_KEY,
        "CALLBACK_ALLOWED_ORIGINS": "http://platform-api:8000",
        "AGENT_MODEL_PRIVATE_HOSTS": "127.0.0.1",
        "PLANNER_MODE": mode,
        "PLANNER_READ_TIMEOUT_SECONDS": "1",
        "WAB_METRICS_KEY": METRICS_KEY,
    }
    return TestClient(create_app(Settings.from_env(env)), headers={"X-Agent-Key": AGENT_KEY})


def offline_kinds(client: TestClient) -> dict[str, float]:
    return {
        s.labels["kind"]: s.value
        for s in samples(read_page(client))
        if s.name == "wab_planner_offline_answers_total" and s.value
    }


def ask(client: TestClient, base_url: str) -> dict[str, object]:
    body = AnswerRequest(task=JIRA.task, model=access(base_url))
    return client.post("/v1/planner/answer", json=body.model_dump(mode="json")).json()


def test_a_reading_that_times_out_is_counted_and_logged_by_its_kind(
    caught: pytest.LogCaptureFixture,
):
    client = app()
    with FakeGateway(JIRA.answers, always(Fault("first_byte", 3))) as gateway:
        result = ask(client, gateway.base_url)
        assert gateway.tools() == ["TaskRead"]
    assert result["status"] == "problem" and result["reason"] == "too_slow"
    assert offline_kinds(client) == {"read_timeout": 1.0}
    pattern = r"TaskRead: the model call failed: read_timeout \(OpenAITimeoutError\) after 1\.\d s"
    assert re.search(pattern + r", try 1 of 2", caught.text)
    assert re.search(
        r"Planner turn \(rules\) took 1\.\d s and 1 model calls: the offline", caught.text
    )
    assert MODEL_KEY not in caught.text


def test_a_dropped_reading_is_asked_once_more_and_counted_once(caught: pytest.LogCaptureFixture):
    client = app()
    with FakeGateway(JIRA.answers, always(Fault("drop"))) as gateway:
        result = ask(client, gateway.base_url)
        assert gateway.tools() == ["TaskRead", "TaskRead"]
    assert result["reason"] == "unreachable"
    assert offline_kinds(client) == {"connection_dropped": 1.0}
    assert "try 2 of 2" in caught.text


def test_the_ai_led_reading_is_counted_from_its_own_thread():
    client = app("ai_led")
    with FakeGateway(JIRA.answers, always(Fault("status", status=429))) as gateway:
        result = ask(client, gateway.base_url)
        assert sorted(gateway.tools()) == ["TaskRead", "lead"]
    assert result["reason"] == "failed"
    assert offline_kinds(client) == {"rate_limited": 1.0}


def test_an_answered_turn_counts_nothing(caught: pytest.LogCaptureFixture):
    client = app()
    with FakeGateway(JIRA.answers, lead=JIRA.lead) as gateway:
        result = ask(client, gateway.base_url)
    assert result["status"] == "answered"
    assert offline_kinds(client) == {}
    assert "1 model calls: answered setup_card" in caught.text
