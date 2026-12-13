import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent_runtime.api import (
    HttpCallbacks,
    Runtime,
    Settings,
    SettingsError,
    build_runtime,
    create_app,
)
from agent_runtime.card_runner import CardRunner
from agent_runtime.contract import ModelAccess
from agent_runtime.contracts import (
    CARD_REPORT,
    CARD_TICKET_BODY,
    CARD_TICKET_TITLE,
    EXAMPLE_KEY,
    GATEWAY,
    card_request,
    choose_request,
    draft_request,
)
from agent_runtime.drafting import AgentAnswer, ChoiceAnswer
from agent_runtime.jira import PlatformJiraFor
from agent_runtime.model_calls import MODEL_CALLS_HEADER
from agent_runtime.planner import FixedPlanner
from agent_runtime.summary import ChatFor, TemplateSummarizer
from agent_runtime.version_checker import VersionChecker
from tests.fakes import FakeClock, FakeJira, FakeSource, ScriptedChat, github_from, langgraph_tags
from tests.test_api import BASE_ENV, KEY, ORIGIN, SETTINGS, Posts
from tests.test_card_runner import releases_then_search_then_create
from tests.test_drafting import answer as draft_answer


def make_app(
    chat: ScriptedChat | None, posts: Posts | None = None, clock: FakeClock | None = None
) -> TestClient:
    clock = clock or FakeClock()
    callbacks = HttpCallbacks(transport=httpx.MockTransport(posts or Posts()))
    checker = VersionChecker(
        github_from(FakeSource(langgraph_tags())), TemplateSummarizer(), sleep=clock.sleep
    )
    runner = CardRunner(
        github_from(FakeSource(langgraph_tags()[:8])), lambda _, card: FakeJira(), sleep=clock.sleep
    )

    def chat_source(access: ModelAccess | None) -> ChatFor | None:
        if chat is None or access is None:
            return None
        model = chat
        return lambda timeout: model

    runtime = Runtime(
        checker=checker,
        planner=FixedPlanner(),
        clock=clock,
        callbacks=callbacks,
        cards=runner,
        chat_source=chat_source,
    )
    return TestClient(create_app(SETTINGS, runtime), headers={"X-Agent-Key": KEY})


def card_body(with_model: bool = True) -> dict[str, Any]:
    body = json.loads(card_request("run_01JD1").model_dump_json())
    if with_model:
        body["model"] = {
            "style": "anthropic",
            "base_url": GATEWAY,
            "model": "claude-sonnet-5-5",
            "api_key": EXAMPLE_KEY,
        }
    return body


def test_the_tool_list_needs_the_key_and_is_the_five_tools():
    client = make_app(None)
    assert client.get("/v1/tools", headers={"X-Agent-Key": "wrong"}).status_code == 401
    tools = client.get("/v1/tools").json()["tools"]
    assert [t["id"] for t in tools] == [
        "github.read_releases",
        "jira.search",
        "jira.read_ticket",
        "confluence.read_page",
        "jira.create_ticket",
    ]


def test_a_card_task_runs_and_returns_the_proposed_ticket():
    chat = ScriptedChat(script=releases_then_search_then_create())
    result = make_app(chat).post("/v1/tasks", json=card_body()).json()
    assert result["status"] == "finished"
    assert result["output"]["summary"] == CARD_REPORT
    [intent] = result["output"]["proposed"]
    assert intent["fields"] == {"title": CARD_TICKET_TITLE, "body": CARD_TICKET_BODY}
    assert intent["subject"] == "crd_version_checker"


def test_a_card_task_posts_every_event_to_the_callback():
    posts = Posts()
    chat = ScriptedChat(script=releases_then_search_then_create())
    result = make_app(chat, posts).post("/v1/tasks", json=card_body()).json()
    assert len(posts.requests) == len(result["events"])
    assert posts.requests[0].headers["x-callback-token"] == card_body()["callback"]["token"]


def test_a_card_task_without_any_model_says_connect_one_and_is_not_remembered():
    client = make_app(ScriptedChat(script=releases_then_search_then_create()))
    first = client.post("/v1/tasks", json=card_body(with_model=False)).json()
    assert first["status"] == "failed"
    assert first["error"] == {
        "type": "ModelNeeded",
        "message": "Connect an AI model in Settings to run agents.",
        "retryable": False,
    }
    assert first["events"] == []
    # The same task id runs once a model is connected, because the failure was not stored.
    again = client.post("/v1/tasks", json=card_body()).json()
    assert again["status"] == "finished"


@pytest.mark.parametrize(
    ("zone", "today"),
    [
        ("Asia/Singapore", "Today is Tuesday 3 November 2026 (2026-11-03)."),
        ("Europe/London", "Today is Monday 2 November 2026 (2026-11-02)."),
    ],
)
def test_the_agents_today_is_the_day_in_the_tasks_time_zone(zone: str, today: str):
    clock = FakeClock()
    clock.now = datetime(2026, 11, 2, 16, 30, tzinfo=UTC)
    chat = ScriptedChat(script=[AIMessage("Nothing to do.")])
    body = card_body() | {"time_zone": zone}
    assert make_app(chat, clock=clock).post("/v1/tasks", json=body).status_code == 200
    assert today in str(chat.calls[0][0].content)


@pytest.mark.parametrize("zone", ["Singapore Time", "Mars/Olympus", "", "+08:00"])
def test_a_task_in_a_zone_that_is_not_a_zone_name_is_refused(zone: str):
    body = card_body() | {"time_zone": zone}
    response = make_app(ScriptedChat(script=[])).post("/v1/tasks", json=body)
    assert response.status_code == 422


def test_a_value_that_does_not_fit_its_input_kind_is_refused_before_anything_runs():
    body = card_body()
    body["inputs"]["agents"][0]["values"]["Jira project"] = "not a key"
    chat = ScriptedChat(script=[])
    response = make_app(chat).post("/v1/tasks", json=body)
    assert response.status_code == 422
    assert "not a key" not in response.text
    assert chat.calls == []


def test_drafting_returns_the_draft_and_needs_the_key():
    answer = {
        "can_do": True,
        "name": "Version checker",
        "purpose": "Checks a repository.",
        "blocks": [{"say": "Read.", "tool": "github.read_releases"}],
    }
    chat = ScriptedChat(structured=[draft_answer(**answer)])
    client = make_app(chat)
    body = json.loads(draft_request().model_dump_json())
    assert (
        client.post("/v1/cards/draft", json=body, headers={"X-Agent-Key": "no"}).status_code == 401
    )
    reply = client.post("/v1/cards/draft", json=body).json()
    assert reply["status"] == "drafted"
    assert reply["draft"]["blocks"] == [{"say": "Read.", "tool": "github.read_releases"}]


def test_choosing_returns_the_choice():
    chat = ScriptedChat(
        structured=[
            ChoiceAnswer(
                decision="use_one",
                reason="It fits.",
                agents=[AgentAnswer(card_id="crd_version_checker", part="Do it.")],
            )
        ]
    )
    body = json.loads(choose_request().model_dump_json())
    reply = make_app(chat).post("/v1/planner/choose", json=body).json()
    assert reply["status"] == "chosen"
    assert reply["choice"]["decision"] == "use_one"


def test_a_model_that_fails_is_a_problem_not_an_http_error():
    chat = ScriptedChat(structured=[RuntimeError(f"bad key {EXAMPLE_KEY}")])
    body = json.loads(draft_request().model_dump_json())
    response = make_app(chat).post("/v1/cards/draft", json=body)
    assert response.status_code == 200
    assert response.json()["status"] == "problem"
    assert EXAMPLE_KEY not in response.text


def test_the_platform_jira_address_comes_from_the_environment():
    assert SETTINGS.platform_jira_url is None
    settings = Settings.from_env({**BASE_ENV, "PLATFORM_JIRA_URL": ORIGIN})
    assert settings.platform_jira_url == ORIGIN
    runtime = build_runtime(settings)
    assert runtime.cards is not None
    reader = PlatformJiraFor(ORIGIN)(card_request("run_01JD1"), "crd_version_checker")
    assert reader is not None


@pytest.mark.parametrize(
    "address",
    [
        "https://jira.example.com",
        "http://platform-api:9000",
        "https://platform-api:8000",
        "http://platform-api.evil.test:8000",
        "not a url",
    ],
)
def test_a_platform_jira_address_outside_the_callback_origins_is_refused(address: str):
    # The runtime sends each task's callback token there, so it may only be our platform.
    with pytest.raises(SettingsError, match="PLATFORM_JIRA_URL"):
        Settings.from_env({**BASE_ENV, "PLATFORM_JIRA_URL": address})


def test_a_platform_jira_address_may_carry_a_path_on_an_allowed_origin():
    settings = Settings.from_env({**BASE_ENV, "PLATFORM_JIRA_URL": f"{ORIGIN}/platform"})
    assert settings.platform_jira_url == f"{ORIGIN}/platform"


def test_the_old_practice_jira_setting_is_refused_by_name():
    # A stale setting would otherwise turn the Jira tools off without a word.
    with pytest.raises(SettingsError, match="PRACTICE_JIRA_URL is now PLATFORM_JIRA_URL"):
        Settings.from_env({**BASE_ENV, "PRACTICE_JIRA_URL": ORIGIN})


def test_without_a_platform_jira_address_the_jira_tools_have_no_reader():
    runtime = build_runtime(SETTINGS)
    assert runtime.cards is not None
    assert runtime.cards.jira_for(card_request("run_01JD1"), "crd_version_checker") is None


def test_the_runtime_has_no_model_of_its_own_unless_one_is_set():
    assert build_runtime(SETTINGS).chat_source(None) is None
    configured = Settings.from_env({**BASE_ENV, "AGENT_SUMMARY_MODEL": "claude-haiku-5-5"})
    assert build_runtime(configured).chat_source(None) is not None


class CreditUsedUp(Exception):
    status_code = 400


class NoRoute(Exception):
    """What a client raises when the provider's address can't be reached."""


NoRoute.__name__ = "APIConnectionError"


def test_each_answer_says_what_its_model_calls_found_and_never_the_providers_words():
    answered = make_app(ScriptedChat(script=releases_then_search_then_create()))
    assert answered.post("/v1/tasks", json=card_body()).headers[MODEL_CALLS_HEADER] == "answered"
    words = f"Your credit balance is too low. key {EXAMPLE_KEY}"
    refused = make_app(ScriptedChat(script=[CreditUsedUp(words)])).post(
        "/v1/tasks", json=card_body()
    )
    assert refused.headers[MODEL_CALLS_HEADER] == "out_of_credit"
    assert EXAMPLE_KEY not in str(refused.headers)
    gone = make_app(ScriptedChat(script=[NoRoute("down")])).post("/v1/tasks", json=card_body())
    assert gone.headers[MODEL_CALLS_HEADER] == "unreachable"
    # No model call, no word about the model.
    assert MODEL_CALLS_HEADER not in make_app(None).get("/v1/tools").headers


class InvalidRequest(Exception):
    """What a client raises when the provider calls the request invalid, as a 400."""

    status_code = 400


class NamedChat(ScriptedChat):
    """A scripted chat with a model's name, as every real client has."""

    model: str = "claude-sonnet-5-5"


def test_a_call_the_provider_failed_says_its_status_and_model_and_never_its_words():
    """#476: every call answered 400 and nothing said so. The status and the model are said, so
    platform-api keeps them for the saved model only."""
    words = f"messages: invalid request. key {EXAMPLE_KEY}"
    failed = make_app(NamedChat(script=[InvalidRequest(words)])).post("/v1/tasks", json=card_body())
    assert failed.headers[MODEL_CALLS_HEADER] == "failed 400 claude-sonnet-5-5"
    assert EXAMPLE_KEY not in str(failed.headers) and "invalid" not in str(failed.headers)
    # Without a model's name, nothing says which model failed, so nothing is said.
    unnamed = make_app(ScriptedChat(script=[InvalidRequest(words)])).post(
        "/v1/tasks", json=card_body()
    )
    assert MODEL_CALLS_HEADER not in unnamed.headers
