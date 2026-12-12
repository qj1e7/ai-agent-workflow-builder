"""Handoff I27: langchain-anthropic warned on every structured call to claude-sonnet-5-5, which
refuses a forced tool call. Its tool route there only offers the tool, so a reply in words fails
to parse. A structured call to Claude now asks for Claude's own structured output. The model is
a recorded reply behind a fake transport, so no call leaves the test."""

import json
import warnings
from collections.abc import Callable
from typing import Any

import httpx2
from pydantic import BaseModel

from agent_runtime.contract import ModelAccess
from agent_runtime.drafting import ask_model
from agent_runtime.guarded import GuardedModels
from tests.test_guarded import POLICY

KEY = "sk-" + "example-" + "not-real-" + "i27"
PICKED = {"name": "Compare", "count": 2}


class Pick(BaseModel):
    name: str
    count: int


def claude_reply(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "made-up"},
                {"type": "text", "text": json.dumps(PICKED)},
            ],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 40, "output_tokens": 20},
        },
    )


def openai_reply(request: httpx2.Request) -> httpx2.Response:
    call = {"id": "call_1", "type": "function", "function": {"name": "Pick"}}
    call["function"]["arguments"] = json.dumps(PICKED)
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    return httpx2.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1,
            "model": "gpt-5-mini",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
        },
    )


def asked(
    style: str, model: str, reply: Callable[[httpx2.Request], httpx2.Response]
) -> tuple[object, list[dict[str, Any]], list[str]]:
    """What `ask_model` answered, each request body it sent, and each warning raised."""
    sent: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return reply(request)

    models = GuardedModels(POLICY, inner=httpx2.MockTransport(handle))
    access = ModelAccess(style=style, base_url="https://api.example", model=model, api_key=KEY)  # type: ignore[arg-type]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        answer = ask_model(
            lambda timeout: models.factory_for(access, timeout)(model), "Pick.", "Go.", Pick
        )
    return answer, sent, [str(w.message) for w in caught]


def test_a_structured_call_to_sonnet_5_5_uses_claude_s_own_structured_output():
    answer, [body], said = asked("anthropic", "claude-sonnet-5-5", claude_reply)
    assert answer == Pick(**PICKED)
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in body and "tool_choice" not in body
    assert not [w for w in said if "forced tool calling" in w], said


def test_a_structured_call_to_an_openai_style_model_still_forces_its_tool():
    answer, [body], _ = asked("openai", "gpt-5-mini", openai_reply)
    assert answer == Pick(**PICKED)
    assert body["tool_choice"]["function"]["name"] == "Pick"
