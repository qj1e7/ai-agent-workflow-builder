"""The workflow drafter's turns with the model, and its route (ADR 0051). A scripted model plays
the drafter, so every test runs without a real model. CI mounts contracts/ into the test image,
where it is /contracts."""

import json
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import SecretStr

from agent_runtime.api import Runtime, Settings, create_app
from agent_runtime.catalogue import Catalogue, load
from agent_runtime.contract import (
    COULDNT_DRAFT,
    KEY_PASTED,
    DrafterFacts,
    KeyPasted,
    LibraryCard,
    ModelAccess,
    ModelProblem,
    PlanBlock,
    PlanWire,
    WorkflowDrafted,
    WorkflowDraftRequest,
    WorkflowNotDrafted,
    WorkflowPlan,
    workflow_draft_result_adapter,
)
from agent_runtime.drafting import AGAIN_SECONDS
from agent_runtime.planner import FixedPlanner
from agent_runtime.summary import ChatFor, TemplateSummarizer
from agent_runtime.version_checker import VersionChecker
from agent_runtime.workflow_drafter import (
    BRIEFING,
    DEFAULT_DRAFTER_MODEL,
    KNOWLEDGE_BRIEFING,
    MOST_TURNS,
    _bound,  # pyright: ignore[reportPrivateUsage]
    _system,  # pyright: ignore[reportPrivateUsage]
    draft_workflow,
    drafting,
)
from tests.fakes import FakeClock, FakeSource, ScriptedChat, asks, call, github_from, langgraph_tags
from tests.test_api import BASE_ENV, KEY

CATALOGUE = Path(__file__).resolve().parents[2] / "contracts" / "n8n" / "catalogue.json"
WORDS = "Every Monday at 9am, check langchain-ai/langgraph for new releases and tell the team."
FACTS = DrafterFacts(jira_projects=["MOCK"], repositories=["langchain-ai/langgraph"])
ACCESS = ModelAccess(
    style="anthropic", base_url="https://llm.example", model="claude-haiku-5-5", api_key="unused"
)

type Json = dict[str, Any]


@pytest.fixture(scope="module")
def catalogue() -> Catalogue:
    return load(CATALOGUE)


def request(words: str = WORDS) -> WorkflowDraftRequest:
    return WorkflowDraftRequest(words=words, facts=FACTS, model=ACCESS)


def block(name: str, node_type: str, **parameters: object) -> Json:
    return {"name": name, "type": node_type, "version": 1, "parameters": json.dumps(parameters)}


GOOD: Json = {
    "name": "LangGraph release news",
    "blocks": [
        {
            "name": "Every Monday",
            "type": "n8n-nodes-base.scheduleTrigger",
            "version": 1.4,
            "parameters": '{"rule": "<<run_time>>"}',
        },
        block("Read releases", "CUSTOM.wabRead", source="github_releases", place="<<repo>>"),
        block("Tell the team", "CUSTOM.wabTell", where="channel", what="result"),
    ],
    "wires": [
        {"from_block": "Every Monday", "exit": "main", "to_block": "Read releases"},
        {"from_block": "Read releases", "exit": "main", "to_block": "Tell the team"},
    ],
    "settings": [
        {"id": "run_time", "kind": "run_time", "label": "When it runs", "value": None},
        {"id": "repo", "kind": "repository", "label": "The repository", "value": None},
    ],
}
INVENTED: Json = GOOD | {
    "blocks": [*GOOD["blocks"][:2], block("Tell the team", "CUSTOM.wabTell", channel="ops")]
}


def submit(plan: Json, number: int) -> AIMessage:
    return asks(call("submit_plan", plan, f"call_{number}"))


def scripted(*steps: AIMessage | Exception) -> ScriptedChat:
    return ScriptedChat(script=list(steps))


def test_it_finds_describes_and_submits_a_plan_that_passes(catalogue: Catalogue):
    chat = scripted(
        asks(call("find_blocks", {"words": "read jira issues"}, "call_1")),
        asks(
            call(
                "describe_block",
                {"type": "CUSTOM.wabRead", "version": None, "resource": None, "operation": None},
                "call_2",
            )
        ),
        submit(GOOD, 3),
    )

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowDrafted)
    assert (result.turns, result.sent_back, result.catalogue) == (3, [], catalogue.image)
    assert [b.name for b in result.plan.blocks] == [
        "Every Monday",
        "Read releases",
        "Tell the team",
    ]
    assert {s.id: s.mark for s in result.plan.settings} == {"run_time": "filled", "repo": "filled"}
    assert chat.offered == [["find_blocks", "describe_block", "submit_plan"]]
    assert chat.bound_with == [{"strict": True}]
    first, *_ = chat.calls
    assert first[0] == SystemMessage(content=BRIEFING)
    assert "langchain-ai/langgraph" in str(first[1].content)
    found = chat.calls[1][-1]
    assert isinstance(found, ToolMessage) and found.status == "success"
    assert "CUSTOM.wabRead" in [b["type"] for b in json.loads(str(found.content))]


def test_the_fixed_part_comes_first_and_the_person_s_part_after_it(catalogue: Catalogue):
    chat = scripted(submit(GOOD, 1))

    draft_workflow(request("one thing"), lambda _: chat, catalogue)
    draft_workflow(request("another thing"), lambda _: chat, catalogue)

    one, two, *_ = chat.calls
    assert one[0] == two[0]
    assert isinstance(one[1], HumanMessage) and one[1] != two[1]
    assert str(one[1].content).index("facts") < str(one[1].content).index("one thing")


def test_a_failing_plan_goes_back_with_its_reasons_then_the_fixed_one_passes(catalogue: Catalogue):
    chat = scripted(submit(INVENTED, 1), submit(GOOD, 2))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowDrafted)
    assert [[p.code for p in s.problems] for s in result.sent_back] == [["no_parameter"]]
    told = chat.calls[1][-1]
    assert isinstance(told, ToolMessage) and told.status == "error"
    assert "there is no parameter 'channel'" in str(told.content)
    assert "Fix each problem and submit the whole plan again" in str(told.content)


def test_after_three_times_back_the_answer_is_i_couldn_t_draft_that(catalogue: Catalogue):
    chat = scripted(*(submit(INVENTED, n) for n in range(1, 5)), submit(GOOD, 5))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert (result.why, result.message, result.turns) == ("gave_up", COULDNT_DRAFT, 4)
    assert len(result.sent_back) == 4
    assert len(chat.script) == 1  # The fifth plan was never asked for.


@pytest.mark.parametrize(
    "words",
    [
        "Book a meeting room every Monday",
        "Build a manual workflow to book a meeting room for Friday",
        "Every Friday at 9am, find an available desk",
    ],
)
def test_a_reservation_without_a_system_asks_for_it_without_a_model(
    catalogue: Catalogue, words: str
):
    result, draft = drafting(request(words), no_model, catalogue)
    assert isinstance(result, WorkflowNotDrafted)
    assert result.why == "needs_input" and result.turns == 0
    assert result.missing == "booking_system"
    assert "Which booking system" in result.message and result.message.count("?") == 1
    assert result.instead is None and not draft.tools


@pytest.mark.parametrize(
    "words",
    [
        "Book a meeting room every Monday using the office calendar",
        "Book a meeting room every Monday and tell the team",
        "Find a room in the bookings spreadsheet every week",
    ],
)
def test_booking_details_or_another_step_go_to_the_normal_drafter(catalogue: Catalogue, words: str):
    chat = scripted(AIMessage(content="What time should I use?"))
    result = draft_workflow(request(words), lambda _: chat, catalogue)
    assert isinstance(result, WorkflowNotDrafted)
    assert result.why == "no_tool_call" and result.turns == 1
    assert result.missing is None
    assert "What time" in result.message


def test_an_existing_plan_or_a_repair_never_stops_on_a_missing_booking_system(
    catalogue: Catalogue,
):
    original = draft_workflow(request(), lambda _: scripted(submit(GOOD, 1)), catalogue)
    assert isinstance(original, WorkflowDrafted)
    booking = request("Book a meeting room every Monday")
    edit = booking.model_copy(update={"current": original.plan})
    for task, prompt in [(edit, None), (booking, "Repair the current plan.")]:
        result, _ = drafting(
            task, lambda _: scripted(AIMessage(content="Which room?")), catalogue, asked=prompt
        )
        assert isinstance(result, WorkflowNotDrafted) and result.turns == 1
    stopped, _ = drafting(booking, no_model, catalogue, go_on=lambda: False)
    assert isinstance(stopped, WorkflowNotDrafted) and stopped.why == "too_long"


def test_a_turn_with_no_tool_call_ends_the_draft(catalogue: Catalogue):
    chat = scripted(AIMessage(content="Here is my plan: a schedule, then Slack."))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert (result.why, result.turns) == ("no_tool_call", 1)


def test_a_draft_it_can_t_make_says_what_the_drafter_needs_to_know(catalogue: Catalogue):
    """ADR 0057, decision 3: the person sees more than "I couldn't draft that"."""
    needs = "Which tickets count as old, and should I close them or delete them?"
    chat = scripted(AIMessage(content=f"  {needs}\n"))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert result.message == f"{COULDNT_DRAFT} {needs}"


CLEAN_UP = (
    "I couldn't draft this because the only Jira change I can make is creating a ticket. I can't "
    "close, delete or edit old tickets, so I'd need to know whether you want something else, such "
    "as a list or report of old tickets."
)
"""The drafter's own reply to "Clean up old tickets" in the second browser walkthrough (B4-02)."""


def test_a_draft_it_can_t_make_says_it_couldn_t_once(catalogue: Catalogue):
    chat = scripted(AIMessage(content=CLEAN_UP))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert result.message.casefold().count("couldn’t draft") == 1, result.message
    assert result.message == (
        f"{COULDNT_DRAFT} The only Jira change I can make is creating a ticket. I can't close, "
        "delete or edit old tickets, so I'd need to know whether you want something else, such "
        "as a list or report of old tickets."
    )


def test_a_task_the_drafter_could_draft_instead_comes_apart_from_why(catalogue: Catalogue):
    """The card offers it as a chip that sends it, so it is the task alone, on one line."""
    said = (
        "I can't close or delete tickets, only create one after approval.\n"
        "Instead: Every Monday at 9am, list the tickets not updated for 90 days in a new ticket"
    )
    chat = scripted(AIMessage(content=said))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert result.message == (
        f"{COULDNT_DRAFT} I can't close or delete tickets, only create one after approval."
    )
    assert result.instead == (
        "Every Monday at 9am, list the tickets not updated for 90 days in a new ticket"
    )


@pytest.mark.parametrize(
    "offered", ["Close the tickets older than a year", "Post the old tickets in Teams"]
)
def test_a_task_instead_that_asks_for_a_change_no_block_makes_is_never_offered(
    catalogue: Catalogue, offered: str
):
    chat = scripted(AIMessage(content=f"I can't close tickets.\nInstead: {offered}"))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted) and result.instead is None


def test_no_task_instead_when_the_drafter_names_none(catalogue: Catalogue):
    chat = scripted(AIMessage(content="Which tickets count as old?"))

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted) and result.instead is None


def test_a_reason_with_the_shape_of_a_key_is_never_shown(catalogue: Catalogue):
    chat = scripted(
        AIMessage(
            content="I can't use the key sk-" + "ant-api03-abcdefghijklmnopqrstuvwxyz0123456789."
        )
    )

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted) and result.message == COULDNT_DRAFT


def test_it_stops_when_it_runs_out_of_turns(catalogue: Catalogue):
    looking = [asks(call("find_blocks", {"words": "slack"}, f"c{n}")) for n in range(MOST_TURNS)]
    chat = scripted(*looking)

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, WorkflowNotDrafted)
    assert (result.why, result.turns) == ("too_long", MOST_TURNS)


def test_it_stops_when_it_runs_out_of_time(catalogue: Catalogue):
    chat = scripted(asks(call("find_blocks", {"words": "slack"}, "c1")), submit(GOOD, 2))
    ticks = iter([0.0, 0.0, 500.0])

    result = draft_workflow(request(), lambda _: chat, catalogue, clock=lambda: next(ticks))

    assert isinstance(result, WorkflowNotDrafted) and result.why == "too_long"


@pytest.mark.parametrize(
    "words",
    [
        "Use my key sk-ant-example-not-a-key to read Jira every day at 9:00.",
        "Call the API with Bearer abc123def456 every Monday.",
    ],
)
def test_words_with_the_shape_of_a_key_never_reach_a_model(catalogue: Catalogue, words: str):
    result, draft = drafting(request(words), no_model, catalogue)

    assert isinstance(result, KeyPasted)
    assert result.message == KEY_PASTED
    assert draft.turns == 0


def no_model(_timeout: float) -> ScriptedChat:
    raise AssertionError("a model was built")


def with_key_in_the_current_plan() -> WorkflowDraftRequest:
    keyed = {"name": "Note", "type": "n8n-nodes-base.set", "version": 3.4}
    current = WorkflowPlan(
        name="A plan",
        blocks=[PlanBlock(**keyed, parameters={"note": "token sk-ant-example-not-a-key"})],
        wires=[],
        settings=[],
    )
    return WorkflowDraftRequest(words="change the note", facts=FACTS, model=ACCESS, current=current)


def with_key_in_the_facts() -> WorkflowDraftRequest:
    card = LibraryCard(
        card_id="crd_keyed", name="Keyed", purpose="Calls with ghp_ABCDEFGHIJKLMNOPQRSTUV"
    )
    facts = FACTS.model_copy(update={"agent_cards": [card]})
    return WorkflowDraftRequest(words="use the keyed agent", facts=facts, model=ACCESS)


@pytest.mark.parametrize("keyed", [with_key_in_the_current_plan, with_key_in_the_facts])
def test_a_key_anywhere_the_drafter_would_read_never_reaches_a_model(
    catalogue: Catalogue, keyed: Any
):
    result, draft = drafting(keyed(), no_model, catalogue)

    assert isinstance(result, KeyPasted)
    assert draft.turns == 0


class BrokenCatalogue(Catalogue):
    def find_blocks(self, words: str, limit: int = 8) -> list[dict[str, Any]]:
        raise RuntimeError("internal detail that must not leak")


def test_an_error_inside_a_tool_is_an_honest_i_couldn_t_draft_that(catalogue: Catalogue):
    broken = BrokenCatalogue(json.loads(CATALOGUE.read_bytes()))
    chat = scripted(asks(call("find_blocks", {"words": "slack"}, "c1")), submit(GOOD, 2))

    result = draft_workflow(request(), lambda _: chat, broken)

    assert isinstance(result, WorkflowNotDrafted)
    assert (result.why, result.message) == ("failed", COULDNT_DRAFT)
    assert "internal detail" not in result.model_dump_json()


def test_the_route_answers_an_error_inside_a_tool_without_a_500(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(Catalogue, "find_blocks", BrokenCatalogue.find_blocks)
    chat = scripted(asks(call("find_blocks", {"words": "slack"}, "c1")))
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE)}, [])

    answer = client.post("/v1/workflows/draft", json=body())

    assert answer.status_code == 200
    assert answer.json()["status"] == "not_drafted"
    assert "internal detail" not in answer.text


def test_a_failed_model_call_is_a_model_problem(catalogue: Catalogue):
    timeout = type("ReadTimeout", (Exception,), {})
    chat = scripted(timeout())

    result = draft_workflow(request(), lambda _: chat, catalogue)

    assert isinstance(result, ModelProblem) and result.reason == "too_slow"


def test_a_dropped_call_is_tried_once_more_after_a_short_wait(catalogue: Catalogue):
    """A self-hosted model behind a gateway drops the odd call, which is no reason to tell the
    person "I couldn't draft that" (ADR 0048)."""
    waits: list[float] = []
    chat = scripted(RuntimeError("boom"), submit(GOOD, 2))

    result = draft_workflow(request(), lambda _: chat, catalogue, sleep=waits.append)

    assert isinstance(result, WorkflowDrafted)
    assert waits == [AGAIN_SECONDS]


def test_a_turn_is_not_tried_again_once_the_draft_is_out_of_time(catalogue: Catalogue):
    waits: list[float] = []
    chat = scripted(RuntimeError("boom"), submit(GOOD, 2))

    result = drafting(
        request(), lambda _: chat, catalogue, sleep=waits.append, most_seconds=AGAIN_SECONDS - 0.5
    )[0]

    assert isinstance(result, ModelProblem) and result.reason == "failed"
    assert waits == []


def test_disconnect_during_a_retry_pause_stops_the_next_call(catalogue: Catalogue):
    chat = scripted(RuntimeError("dropped"), submit(GOOD, 2))
    stopped = Event()
    drafting(
        request(),
        lambda _: chat,
        catalogue,
        go_on=lambda: not stopped.is_set(),
        sleep=lambda _: stopped.set(),
    )
    assert len(chat.calls) == 1


def test_disconnect_during_a_model_turn_skips_the_requested_tools(catalogue: Catalogue):
    chat = scripted(asks(call("find_blocks", {"words": "private"}, "one")))
    stopped = Event()
    chat.on_call = stopped.set
    stages: list[str] = []
    drafting(
        request(),
        lambda _: chat,
        catalogue,
        go_on=lambda: not stopped.is_set(),
        report=stages.append,
    )
    assert len(chat.calls) == 1 and not stages


def test_a_refused_key_ends_the_draft_without_a_second_try(catalogue: Catalogue):
    refused = type("Refused", (Exception,), {"status_code": 401})
    waits: list[float] = []
    chat = scripted(refused(), submit(GOOD, 2))

    result = draft_workflow(request(), lambda _: chat, catalogue, sleep=waits.append)

    assert isinstance(result, ModelProblem) and result.reason == "key_refused"
    assert waits == [] and len(chat.calls) == 1


def test_a_block_that_can_t_be_used_is_never_described(catalogue: Catalogue):
    chat = scripted(
        asks(
            call(
                "describe_block",
                {
                    "type": "n8n-nodes-base.executeCommand",
                    "version": 1,
                    "resource": None,
                    "operation": None,
                },
                "c1",
            )
        ),
        asks(call("describe_block", {"type": "nope", "version": None}, "c2")),
        submit(GOOD, 3),
    )

    draft_workflow(request(), lambda _: chat, catalogue)

    refused = chat.calls[1][-1]
    assert isinstance(refused, ToolMessage) and refused.status == "error"
    assert "Execute Command never loads" in str(refused.content)
    bad_args = chat.calls[2][-1]
    assert "the arguments don't fit describe_block" in str(bad_args.content)


def test_an_edit_sends_the_current_plan_as_data(catalogue: Catalogue):
    first = draft_workflow(request(), lambda _: scripted(submit(GOOD, 1)), catalogue)
    assert isinstance(first, WorkflowDrafted)
    chat = scripted(submit(GOOD, 1))
    edit = WorkflowDraftRequest(
        words="post at 17:00 instead", facts=FACTS, model=ACCESS, current=first.plan
    )

    result = draft_workflow(edit, lambda _: chat, catalogue)

    assert "The current plan, as data" in str(chat.calls[0][1].content)
    assert isinstance(result, WorkflowDrafted)
    run_time = next(s for s in result.plan.settings if s.id == "run_time")
    assert (run_time.value, run_time.mark) == ("monday 17:00", "filled")


def test_an_edit_keeps_a_wire_a_person_drew_from_the_platform_s_own_start(catalogue: Catalogue):
    """Walk 8, major 3: a person wired Start from the Portal to a block in the sandbox. The
    platform adds that block to every layout, so the plan holds only the wire, from a block the
    plan doesn't hold. The drafter never sees it, and code carries it through any edit, whether
    the model leaves it out or copies it."""
    first = draft_workflow(request(), lambda _: scripted(submit(GOOD, 1)), catalogue)
    assert isinstance(first, WorkflowDrafted)
    drawn = PlanWire(
        from_block="Start from the Portal",
        exit="main",
        to_block="Tell the team",
        exit_index=0,
        input_index=0,
    )
    current = first.plan.model_copy(update={"wires": [*first.plan.wires, drawn]})
    copied = GOOD | {
        "wires": [
            *GOOD["wires"],
            {"from_block": "Start from the Portal", "exit": "main", "to_block": "Tell the team"},
        ]
    }
    for proposed in (GOOD, copied):
        chat = scripted(submit(proposed, 1))
        edit = WorkflowDraftRequest(
            words="post at 17:00 instead", facts=FACTS, model=ACCESS, current=current
        )

        result = draft_workflow(edit, lambda _, chat=chat: chat, catalogue)

        assert "Start from the Portal" not in str(chat.calls[0][1].content)
        assert isinstance(result, WorkflowDrafted), result
        assert result.sent_back == []
        assert result.plan.wires.count(drawn) == 1


def test_a_wire_drawn_from_start_goes_with_the_block_it_led_to(catalogue: Catalogue):
    first = draft_workflow(request(), lambda _: scripted(submit(GOOD, 1)), catalogue)
    assert isinstance(first, WorkflowDrafted)
    drawn = PlanWire(
        from_block="Start from the Portal",
        exit="main",
        to_block="Tell the team",
        exit_index=0,
        input_index=0,
    )
    current = first.plan.model_copy(update={"wires": [*first.plan.wires, drawn]})
    without = GOOD | {"blocks": GOOD["blocks"][:2], "wires": GOOD["wires"][:1]}
    edit = WorkflowDraftRequest(
        words="stop telling the team", facts=FACTS, model=ACCESS, current=current
    )

    result = draft_workflow(edit, lambda _: scripted(submit(without, 1)), catalogue)

    assert isinstance(result, WorkflowDrafted), result
    assert drawn not in result.plan.wires


def test_anthropic_gets_strict_tools_and_the_prompt_cache():
    model = ChatAnthropic(
        model_name="claude-sonnet-5-5", api_key=SecretStr("unused"), stop=None, timeout=60.0
    )
    bound = _bound(model)
    kwargs: dict[str, Any] = bound.kwargs  # type: ignore[attr-defined]

    payload = model._get_request_payload(  # pyright: ignore[reportPrivateUsage]
        [_system(model), HumanMessage("words")], **kwargs
    )

    assert [t["name"] for t in payload["tools"]] == ["find_blocks", "describe_block", "submit_plan"]
    assert all(t["strict"] is True for t in payload["tools"])
    plan = payload["tools"][2]["input_schema"]
    assert plan["additionalProperties"] is False
    assert set(plan["required"]) == {"name", "blocks", "wires", "settings"}
    wire = plan["$defs"]["ProposedWire"]
    assert set(wire["required"]) == {"from_block", "exit", "to_block", "input"}
    assert "default" not in json.dumps(payload["tools"]), "a strict tool requires every property"
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in payload


# The route.


def app(chat: ScriptedChat, env: dict[str, str], asked: list[ModelAccess]) -> TestClient:
    clock = FakeClock()

    def chat_source(access: ModelAccess | None) -> ChatFor | None:
        if access is None:
            return None
        asked.append(access)
        return lambda _timeout: chat

    runtime = Runtime(
        checker=VersionChecker(
            github_from(FakeSource(langgraph_tags())), TemplateSummarizer(), sleep=clock.sleep
        ),
        planner=FixedPlanner(),
        clock=clock,
        callbacks=None,  # type: ignore[arg-type]
        chat_source=chat_source,
    )
    return TestClient(
        create_app(Settings.from_env({**BASE_ENV, **env}), runtime), headers={"X-Agent-Key": KEY}
    )


def body(words: str = WORDS) -> Json:
    return json.loads(request(words).model_dump_json())


def test_the_route_drafts_on_the_drafter_s_model_through_the_planner_s_connection():
    asked: list[ModelAccess] = []
    client = app(scripted(submit(GOOD, 1)), {"N8N_CATALOGUE": str(CATALOGUE)}, asked)

    answer = client.post("/v1/workflows/draft", json=body())

    assert answer.status_code == 200
    result = workflow_draft_result_adapter.validate_python(answer.json())
    assert isinstance(result, WorkflowDrafted)
    assert [a.model for a in asked] == [DEFAULT_DRAFTER_MODEL]
    assert asked[0].base_url == ACCESS.base_url


STREAM = {"Accept": "application/x-ndjson"}


def test_stream_reports_only_executed_stages_and_one_private_checked_answer():
    chat = scripted(
        asks(call("find_blocks", {"words": "private search"}, "one")),
        asks(call("find_blocks", {"words": "another search"}, "two")),
        submit(INVENTED, 3),
        submit(GOOD, 4),
    )
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE)}, [])
    response = client.post("/v1/workflows/draft", json=body(), headers=STREAM)

    assert response.headers["content-type"] == "application/x-ndjson"
    assert response.content.endswith(b"\n")
    *stages, final = [json.loads(line) for line in response.iter_lines()]
    assert stages == [
        {"stage": "reading_request"},
        {"stage": "searching_catalogue"},
        {"stage": "checking_plan"},
    ]
    assert final.keys() == {"result", "calls"} and final["calls"] == "answered"
    result = workflow_draft_result_adapter.validate_python(final["result"])
    assert isinstance(result, WorkflowDrafted) and result.turns == 4
    assert result.plan.name == GOOD["name"] and len(result.sent_back) == 1


def test_booking_question_skips_the_catalogue_and_keeps_legacy_json_unchanged():
    chat = scripted()
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE)}, [])
    booking = body("Book a meeting room every Monday")
    legacy = client.post("/v1/workflows/draft", json=booking).json()
    assert legacy["why"] == "needs_input" and "missing" not in legacy
    response = client.post("/v1/workflows/draft", json=booking, headers=STREAM)
    assert [json.loads(line) for line in response.iter_lines()] == [
        {"stage": "reading_request"},
        {"result": {**legacy, "missing": "booking_system"}, "calls": None},
    ]
    assert chat.calls == []


def test_a_models_question_or_invalid_tool_does_not_create_a_pending_question_or_stage():
    chat = scripted(
        asks(call("find_blocks", {}, "one"), call("submit_plan", {}, "two")),
        AIMessage(content="Which booking system should the workflow use?"),
    )
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE)}, [])
    response = client.post("/v1/workflows/draft", json=body(), headers=STREAM)
    *stages, final = [json.loads(line) for line in response.iter_lines()]
    assert stages == [{"stage": "reading_request"}]
    assert final["result"]["why"] == "no_tool_call" and final["result"]["missing"] is None
    assert final["calls"] == "answered"


def test_worker_refusal_says_only_the_connection_state_and_the_safe_problem():
    refused = type("Refused", (Exception,), {"status_code": 401})
    chat = scripted(refused("private provider message"))
    client = app(chat, {"N8N_CATALOGUE": str(CATALOGUE)}, [])
    response = client.post("/v1/workflows/draft", json=body(), headers=STREAM)
    *stages, final = [json.loads(line) for line in response.iter_lines()]
    assert stages == [{"stage": "reading_request"}]
    assert final["result"]["reason"] == final["calls"] == "key_refused"
    assert "private provider message" not in response.text


def test_drafter_model_names_another_model():
    asked: list[ModelAccess] = []
    env = {"N8N_CATALOGUE": str(CATALOGUE), "DRAFTER_MODEL": "claude-opus-5-5"}
    client = app(scripted(submit(GOOD, 1)), env, asked)

    client.post("/v1/workflows/draft", json=body())

    assert [a.model for a in asked] == ["claude-opus-5-5"]


def test_the_route_needs_the_agent_key():
    client = app(scripted(), {"N8N_CATALOGUE": str(CATALOGUE)}, [])

    assert (
        client.post("/v1/workflows/draft", json=body(), headers={"X-Agent-Key": "no"}).status_code
        == 401
    )


def test_the_route_fails_clearly_when_the_catalogue_is_missing(tmp_path: Path):
    client = app(scripted(), {"N8N_CATALOGUE": str(tmp_path / "catalogue.json")}, [])

    answer = client.post("/v1/workflows/draft", json=body())

    assert answer.status_code == 503
    assert "The n8n block catalogue is missing at" in answer.json()["detail"]


@pytest.mark.parametrize(
    "image", ["n8nio/n8n:2.42.6", "n8nio/n8n:2.42.6@sha256:not-a-digest", None]
)
def test_the_route_fails_clearly_when_the_catalogue_s_digest_is_unknown(
    tmp_path: Path, image: str | None
):
    path = tmp_path / "catalogue.json"
    path.write_text(json.dumps({"image": image, "blocks": {}}))
    client = app(scripted(), {"N8N_CATALOGUE": str(path)}, [])

    answer = client.post("/v1/workflows/draft", json=body())

    assert answer.status_code == 503
    assert "by its digest" in answer.json()["detail"]


def test_the_image_s_path_is_the_default():
    assert Settings.from_env(BASE_ENV).n8n_catalogue == Path("/app/contracts/n8n/catalogue.json")


ASK_LINES = (
    "and before each of n8n's own blocks that changes something",
    "A block after the Yes exit reads only $json or $input, never $('a block before the step').",
    "Two steps of 1 in a row are not two different Approvers, so use one step set to 2.",
    "For a change to who has access, such as removing people from a group or changing their "
    "permissions, set approvers to 2 and name the block Ask 2 Approvers.",
)


def test_the_briefing_says_ask_an_approver_guards_n8n_s_own_blocks_and_how_to_ask_two():
    """DG-ASK and the Fable review of it, minor 3: the step now guards n8n's own blocks, a block
    after it must take its data from the step's items, and only one step set to 2 gets two
    different Approvers, as the sponsor's access review needs."""
    for briefing in (BRIEFING, KNOWLEDGE_BRIEFING):
        assert "never guards one of n8n's own blocks" not in briefing
        assert all(line in briefing for line in ASK_LINES)
