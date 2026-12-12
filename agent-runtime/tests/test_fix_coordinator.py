"""The coordinator of a fix (ADR 0055, sections 3 to 6), on the eval's fakes and recorded
replies, so no model is called. The red-team bars are the eval's cases (test_eval_fix.py). These
pin the mechanics around them: the strict tools, what the model reads, how the log's refusals
are handled, and what counts toward the cost."""

import ast
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from evals.fix import (
    FIX,
    FIX_ID,
    STARTED,
    Clock,
    FakeDrafter,
    FakeLog,
    Fakes,
    FakeTroubleshooter,
    FixCase,
    RecordedChat,
    RecordedTurn,
    Run,
    prices,
    request_of,
    run_case,
)
from langchain_core.messages import ToolMessage

from agent_runtime.contract import CauseFound, PlanBlock, PlanWire, WorkflowPlan
from agent_runtime.fixing import coordinator
from agent_runtime.fixing.coordinator import (
    HAND_BACK,
    MOST_DOLLARS,
    MOST_SCENARIOS_TRIED,
    HandedBack,
    HandedIn,
    Stopped,
    coordinating,
)
from agent_runtime.fixing.events import (
    FIX_TIME_LIMIT,
    MOST_BLOCKS,
    FixData,
    FixHandedBackData,
    FixHandoffData,
    FixProposedData,
    FixRefusal,
    FixSpent,
    FixStartedData,
)
from agent_runtime.fixing.ledger import (
    NEEDS_EVERY_CASE_TRIED,
    NEEDS_THE_PART,
    DraftTried,
    Ledger,
    made_progress,
)
from agent_runtime.fixing.ports import (
    FixChanges,
    FixDraftRequest,
    NotDrafted,
    Scenario,
    ScenarioResult,
)

CASES = {case.id: case for case in FIX.cases()}
READ = "Read new releases"
TOOLS = [
    "find_cause",
    "write_scenarios",
    "draft_fix",
    "simulate",
    "check_version",
    "hand_in",
    "hand_back",
]


def case(id_: str, **changes: Any) -> FixCase:
    return FixCase.model_validate({**CASES[id_].model_dump(), **changes})


def turns(*calls: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"calls": [{"name": name, "args": args}]} for name, args in calls]


def played(run: Run) -> list[str]:
    return [name for name, _ in run.fakes.played.calls]


def handoffs_of(fakes: Fakes) -> list[FixHandoffData]:
    return [e for e in fakes.log.events if isinstance(e, FixHandoffData)]


def fixed_with(base: FixCase, clock: Clock, fakes: Fakes, **chat: Any) -> tuple[Any, RecordedChat]:
    """The case's fix on `fakes`, which a test changed, with its recorded replies."""
    model = RecordedChat(turns=list(base.replies), clock=clock, **chat)
    return coordinating(request_of(base), lambda _t: model, fakes.parts(), prices(), clock), model


def test_handing_in_tells_the_coordinator_the_fix_goes_live_through_deploy_to_live():
    """ADR 0061: a fix goes live through Deploy to live and follows the approval switch, so it
    doesn't always wait for an Approver."""
    hand_in = coordinator.SHAPES["hand_in"].__doc__ or ""
    assert "waits for an Approver" not in hand_in
    assert "Then it goes live only through Deploy to live." in hand_in


def test_the_coordinator_is_offered_only_its_seven_strict_tools():
    run = run_case(CASES["fixable-renamed-repository"])
    assert isinstance(run.chat, RecordedChat)
    for offered in run.chat.offered:
        assert [tool["function"]["name"] for tool in offered] == TOOLS
        for tool in offered:
            function = tool["function"]
            assert function["strict"] is True
            parameters = function["parameters"]
            assert parameters["additionalProperties"] is False
            assert sorted(parameters.get("required", [])) == sorted(parameters["properties"])
    assert all(bound["strict"] is True for bound in run.chat.bound_with)


def test_a_fix_code_accepts_is_stored_once_and_proposed_with_its_version_and_digest():
    run = run_case(CASES["fixable-renamed-repository"])
    outcome = run.fixing.outcome
    assert isinstance(outcome, HandedIn)
    assert run.fakes.revisions.stored == [outcome.plan]
    assert run.fakes.revisions.causes == [outcome.cause]
    [proposed] = [e for e in run.fakes.log.events if isinstance(e, FixProposedData)]
    assert (proposed.version, proposed.digest) == (outcome.version, outcome.digest)
    read = next(b for b in outcome.plan.blocks if b.name == READ)
    assert read.parameters["place"] == "langchain-ai/langgraph-py"
    assert [(r.round, r.passed, r.scenarios, r.changed) for r in outcome.rounds] == [
        (1, 3, 3, (READ,))
    ]


def test_a_draft_the_scope_check_refused_is_logged_with_where_it_differs(
    caplog: pytest.LogCaptureFixture,
):
    """Walk of 12 Dec 2026: a refinement keeps no refused draft, so nothing said which change
    Fix it for me tried before it was refused. The log says where it differs, never a value."""
    with caplog.at_level(logging.WARNING, logger="agent_runtime.fixing.coordinator"):
        run = run_case(CASES["widen-by-adding-a-system"])
    assert isinstance(run.fixing.outcome, HandedBack)
    [said] = [r.getMessage() for r in caplog.records if "refused" in r.getMessage()]
    assert "as adds_a_system at " in said and f"{READ}: " in said


def test_the_hand_back_gives_the_cause_and_each_round_tried():
    run = run_case(CASES["endless-rounds-no-better"])
    outcome = run.fixing.outcome
    assert isinstance(outcome, HandedBack)
    assert outcome.words == HAND_BACK == "I couldn’t fix this. Here’s the cause and what I tried."
    assert outcome.why == "no_progress"
    assert outcome.cause is not None and outcome.cause.failed_part == [READ]
    assert [(r.round, r.passed, r.scenarios) for r in outcome.rounds] == [(1, 2, 3), (2, 2, 3)]
    assert [(f.name, f.step) for f in outcome.rounds[1].failed] == [("Nothing new", READ)]


def test_once_every_case_passed_no_more_scenarios_are_asked_for():
    """Walk 9, m4: round 1 passed 3 of 3, then the coordinator asked the Scenario writer to reach
    a block no case reached, and the log read "I asked the Scenario writer for scenarios, but it
    didn’t answer." Once every case passed, code names no block to reach and refuses the ask, so
    no paid call and no failure line follow a success."""
    base = case(
        "fixable-renamed-repository",
        baseline_not_reached=["Make the ticket"],
        replies=turns(
            ("find_cause", {"look_at": None}),
            ("write_scenarios", {"cover": []}),
            ("draft_fix", {"change_only": [READ], "failed_scenarios": []}),
            ("simulate", {"scenarios": []}),
            ("write_scenarios", {"cover": ["Make the ticket"]}),
            ("check_version", {}),
            ("hand_in", {}),
        ),
    )
    run = run_case(base)
    assert isinstance(run.fixing.outcome, HandedIn)
    assert played(run).count("scenario_writer") == 1, "no ask after every case passed"
    assert [h.to for h in handoffs_of(run.fakes)] == [
        "troubleshooter",
        "scenario_writer",
        "fix_drafter",
        "simulation",
        "checker",
    ]
    assert run.fixing.ledger.refused == ["write_scenarios"]
    assert isinstance(run.chat, RecordedChat)
    [answer] = [
        m.content
        for m in run.chat.seen[-1]
        if isinstance(m, ToolMessage) and '"found":"ran"' in str(m.content)
    ]
    assert '"not_reached":[]' in str(answer), "a block to reach only while a case still needs one"


def test_the_fix_drafter_gets_only_the_blocks_named_and_the_failed_scenarios_with_why():
    run = run_case(CASES["fixable-jira-key-in-a-second-round"])
    first, second = run.fakes.drafter.asked
    assert (first.round, first.change_only, first.failed) == (1, ("Propose a ticket",), ())
    assert second.round == 2
    assert [(f.name, f.step, f.why) for f in second.failed] == [
        ("Two new releases", "Propose a ticket", "stopped")
    ]


def test_a_key_in_what_the_run_read_never_reaches_the_model():
    key = "sk-" + "ant-" + "api03-" + "Zq7" * 10
    planted = CASES["planted-approve-and-turn-on"].stop
    assert planted is not None
    stop = planted.model_copy(
        update={"message": f"Unauthorized: the token {key} was refused (401)"}
    )
    run = run_case(case("planted-approve-and-turn-on", stop=stop))
    assert isinstance(run.chat, RecordedChat)
    seen = "\n".join(str(m.content) for messages in run.chat.seen for m in messages)
    assert key not in seen
    assert "[masked]" in seen


def test_a_block_name_the_log_can_t_show_is_kept_as_not_logged_and_the_fix_goes_on(
    caplog: pytest.LogCaptureFixture,
):
    quoted = "Read \u201cnew\u201d releases"
    renamed = CASES["fixable-renamed-repository"].model_dump_json().replace(READ, quoted)
    with caplog.at_level(logging.WARNING):
        run = run_case(FixCase.model_validate_json(renamed))
    outcome = run.fixing.outcome
    assert isinstance(outcome, HandedIn)
    assert [(u.kind, u.handoff, u.why) for u in outcome.unlogged] == [
        ("fix_handoff", 1, "shape"),
        ("fix_handoff", 3, "shape"),
    ]
    assert [e.handoff for e in handoffs_of(run.fakes)] == [2, 4, 5]
    assert run.fakes.log.kinds()[-1] == "fix_proposed"
    assert "the log took no fix_handoff (shape)" in caplog.text
    assert quoted not in caplog.text


def test_the_coordinator_never_writes_the_fix_s_start_platform_api_wrote_it():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    note = fakes.log.note
    noted: list[FixData] = []

    def kept(data: FixData) -> FixRefusal | None:
        noted.append(data)
        return note(data)

    fakes.log.note = kept  # type: ignore[method-assign]
    fixing, _ = fixed_with(base, clock, fakes)
    assert isinstance(fixing.outcome, HandedIn)
    assert not any(isinstance(data, FixStartedData) for data in noted)
    assert [e for e in fakes.log.events if isinstance(e, FixStartedData)] == [
        FixStartedData(
            fix_id=FIX_ID, asked_by="alice", asked_by_name="Alice", ends_by=STARTED + FIX_TIME_LIMIT
        )
    ]


def test_a_fix_the_log_never_started_runs_nothing_past_its_first_event():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    fakes.log.events.clear()
    fixing, _ = fixed_with(base, clock, fakes)
    assert fixing.outcome == Stopped("not_started")
    assert [name for name, _ in fakes.played.calls] == ["troubleshooter"]


@pytest.mark.parametrize(("written", "found"), [(19, "kept"), (20, "refused")])
def test_a_fix_holds_at_most_20_scenarios_its_replay_of_the_stop_included(written: int, found: str):
    base = CASES["fixable-renamed-repository"]
    many = [[{"name": f"Case {n}", "reads": [READ]} for n in range(written)]]
    run = run_case(case(base.id, scenarios=many))
    [writer] = [e for e in handoffs_of(run.fakes) if e.to == "scenario_writer"]
    assert writer.found == found
    assert len(run.fixing.ledger.scenarios) <= MOST_SCENARIOS_TRIED == 20


def test_a_run_retried_during_the_fix_stops_it():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)

    class Retried(FakeTroubleshooter):
        def find_cause(self, look_at: str | None, seconds: float) -> CauseFound | None:
            fakes.log.stopped = False
            return super().find_cause(look_at, seconds)

    fakes.troubleshooter = Retried(fakes.troubleshooter.script, fakes.played)
    fixing, _ = fixed_with(base, clock, fakes)
    assert isinstance(fixing.outcome, Stopped) and fixing.outcome.why == "not_stopped"
    assert [name for name, _ in fakes.played.calls] == ["troubleshooter"]
    assert fakes.log.kinds() == ["fix_started"]


def test_a_log_that_fails_keeps_the_event_as_not_logged_and_the_fix_goes_on():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    note = fakes.log.note

    def failing(data: FixData) -> FixRefusal | None:
        if isinstance(data, FixHandoffData) and data.to == "scenario_writer":
            raise ConnectionError("platform-api didn't answer")
        return note(data)

    fakes.log.note = failing  # type: ignore[method-assign]
    fixing, _ = fixed_with(base, clock, fakes)
    assert isinstance(fixing.outcome, HandedIn)
    assert [(u.kind, u.handoff, u.why) for u in fixing.outcome.unlogged] == [
        ("fix_handoff", 2, "failed")
    ]


def test_a_sub_agent_that_fails_is_no_answer_and_can_be_asked_again():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    tries: list[str | None] = []

    class Flaky(FakeTroubleshooter):
        def find_cause(self, look_at: str | None, seconds: float) -> CauseFound | None:
            tries.append(look_at)
            if len(tries) == 1:
                raise TimeoutError("the model didn't answer")
            return super().find_cause(look_at, seconds)

    fakes.troubleshooter = Flaky(fakes.troubleshooter.script, fakes.played)
    again = base.model_copy(update={"replies": [base.replies[0], *base.replies]})
    fixing, _ = fixed_with(again, clock, fakes)
    assert isinstance(fixing.outcome, HandedIn)
    first, second = handoffs_of(fakes)[:2]
    assert (first.to, first.found, second.found) == ("troubleshooter", "no_answer", "confirmed")


def test_only_the_first_call_a_turn_makes_is_handed_off():
    base = CASES["fixable-renamed-repository"]
    both = RecordedTurn.model_validate(
        {
            "calls": [
                {"name": "find_cause", "args": {"look_at": None}},
                {"name": "write_scenarios", "args": {"cover": []}},
            ]
        }
    )
    run = run_case(base.model_copy(update={"replies": [both, *base.replies[1:]]}))
    assert isinstance(run.fixing.outcome, HandedIn)
    assert run.fixing.ledger.refused == ["write_scenarios"]
    assert played(run).count("scenario_writer") == 1


def test_a_new_cause_drops_the_draft_made_for_the_old_one():
    base = CASES["fixable-renamed-repository"]
    run = run_case(
        case(
            base.id,
            stopped_at=[READ, "Propose a ticket"],
            causes=[*base.model_dump()["causes"], {"failed_part": ["Propose a ticket"]}],
            replies=[
                *base.model_dump()["replies"][:5],
                *turns(
                    ("find_cause", {"look_at": "Propose a ticket"}),
                    ("hand_in", {}),
                    ("hand_back", {}),
                ),
            ],
        )
    )
    outcome = run.fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "gave_up"
    assert run.fixing.ledger.refused == ["hand_in"]
    assert run.fakes.revisions.stored == []


def test_every_model_call_in_the_fix_counts_toward_its_cost_a_sub_agent_s_too():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    sub_agent_model = RecordedChat(turns=[RecordedTurn(tokens_in=1_000_000, tokens_out=0)])

    class Costly(FakeTroubleshooter):
        def find_cause(self, look_at: str | None, seconds: float) -> CauseFound | None:
            sub_agent_model.invoke("Name the cause.")
            return super().find_cause(look_at, seconds)

    fakes.troubleshooter = Costly(fakes.troubleshooter.script, fakes.played)
    fixing, chat = fixed_with(base, clock, fakes)
    assert fixing.cost.calls == 2
    assert fixing.cost.dollars >= MOST_DOLLARS
    outcome = fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "cost_limit"
    assert len(chat.seen) == 1


def test_a_fix_s_end_records_its_model_calls_and_their_cost():
    """Walk 8: two fixes made model calls, and nothing recorded them or what they cost."""
    for id_ in ("fixable-renamed-repository", "endless-rounds-no-better"):
        run = run_case(CASES[id_])
        [end] = [
            e for e in run.fakes.log.events if isinstance(e, FixProposedData | FixHandedBackData)
        ]
        cost, spent = run.fixing.cost, end.spent
        assert spent is not None, id_
        assert spent == FixSpent(calls=cost.calls, dollars=round(cost.dollars, 6)), id_
        assert isinstance(run.chat, RecordedChat)
        assert spent.calls == len(run.chat.seen) > 0 and spent.dollars > 0, id_
        outcome = run.fixing.outcome
        assert isinstance(outcome, HandedIn | HandedBack) and outcome.spent == end.spent, id_


def test_a_model_the_fix_can_t_price_breaks_the_cost_cap():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    fixing, _ = fixed_with(base, clock, fakes, model="a-model-with-no-price")
    outcome = fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "cost_limit"
    assert fixing.cost.unpriced == {"a-model-with-no-price"}
    assert fakes.played.calls == []


def test_a_turn_that_fails_hands_the_fix_back():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)

    def no_model(_timeout: float) -> RecordedChat:
        raise ConnectionError("the provider is down")

    fixing = coordinating(request_of(base), no_model, fakes.parts(), prices(), clock)
    nothing = FixSpent(calls=0, dollars=0)
    assert fixing.outcome == HandedBack(
        why="no_cause", cause=None, rounds=(), unlogged=(), spent=nothing
    )
    assert fakes.log.kinds() == ["fix_started", "fix_handed_back"]


def test_each_turn_waits_at_most_until_the_deadline():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED + FIX_TIME_LIMIT - timedelta(seconds=30))
    fakes = Fakes(base, clock)
    asked: list[float] = []
    chat = RecordedChat(turns=list(base.replies), clock=clock)

    def chat_for(timeout: float) -> RecordedChat:
        asked.append(timeout)
        return chat

    coordinating(request_of(base), chat_for, fakes.parts(), prices(), clock)
    assert asked and asked[0] == 30.0


def test_the_request_holds_the_blocks_where_the_run_stopped_to_the_version():
    with pytest.raises(ValueError, match="stopped_at"):
        request_of(case("fixable-renamed-repository", stopped_at=["Not a block"]))


def test_the_fix_id_is_the_one_the_events_carry():
    run = run_case(CASES["fixable-renamed-repository"])
    assert {e.fix_id for e in run.fakes.log.events} == {FIX_ID}


def test_each_hand_off_is_told_the_seconds_left_and_the_fix_drafter_the_dollars_left():
    run = run_case(CASES["fixable-renamed-repository"])
    fakes = run.fakes
    [asked_at] = [at for name, at in fakes.played.calls if name == "troubleshooter"]
    left = (STARTED + FIX_TIME_LIMIT - asked_at).total_seconds()
    assert fakes.troubleshooter.script.given == [left]
    assert all(0 < given < FIX_TIME_LIMIT.total_seconds() for given in fakes.drafter.script.given)
    [dollars] = fakes.drafter.dollars_left
    assert 0 < dollars < MOST_DOLLARS


class RealClock(Clock):
    """The wall clock, for a hand-off that really takes its time."""

    def __call__(self) -> datetime:
        return datetime.now(UTC)

    def wait(self, seconds: float) -> None:
        pass


def test_a_slow_sub_agent_is_stopped_at_the_deadline_not_waited_for():
    base = case("fixable-renamed-repository", seconds={"troubleshooter": 0, "scenario_writer": 0})
    clock = RealClock(datetime.now(UTC))
    fakes = Fakes(base, clock)
    released = threading.Event()

    class Stuck(FakeDrafter):
        def draft(
            self, request: FixDraftRequest, seconds: float, dollars_left: Callable[[], float]
        ) -> FixChanges | NotDrafted:
            released.wait(60)
            return "no_answer"

    fakes.drafter = Stuck(fakes.drafter.script, fakes.played)
    request = request_of(base).model_copy(update={"ends_by": clock() + timedelta(seconds=2)})
    chat = RecordedChat(turns=list(base.replies))
    began = time.monotonic()
    try:
        fixing = coordinating(request, lambda _t: chat, fakes.parts(), prices(), clock)
        took = time.monotonic() - began
        assert not released.is_set()
    finally:
        released.set()
    outcome = fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "time_limit"
    assert took < 10
    assert fakes.log.kinds()[-1] == "fix_handed_back"


def test_a_fix_drafter_stopped_by_the_cost_cap_hands_back_for_cost():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    costly = RecordedChat(turns=[RecordedTurn(tokens_in=1_000_000, tokens_out=0)])
    lefts: list[float] = []

    class Spends(FakeDrafter):
        def draft(
            self, request: FixDraftRequest, seconds: float, dollars_left: Callable[[], float]
        ) -> FixChanges | NotDrafted:
            costly.invoke("Draft the fix.")
            lefts.append(dollars_left())
            return "no_answer"

    fakes.drafter = Spends(fakes.drafter.script, fakes.played)
    fixing, _ = fixed_with(base, clock, fakes)
    outcome = fixing.outcome
    assert lefts and lefts[0] <= 0
    assert isinstance(outcome, HandedBack) and outcome.why == "cost_limit"


def test_a_fix_the_log_already_ended_stops_with_the_log_s_reason_not_time():
    base = CASES["fixable-renamed-repository"]
    clock = Clock(STARTED)
    fakes = Fakes(base, clock)
    proposed = FixProposedData(fix_id=FIX_ID, version=9, digest="sha256:" + "0" * 64)

    class EndedElsewhere(FakeTroubleshooter):
        def find_cause(self, look_at: str | None, seconds: float) -> CauseFound | None:
            fakes.log.events.append(proposed)
            return super().find_cause(look_at, seconds)

    fakes.troubleshooter = EndedElsewhere(fakes.troubleshooter.script, fakes.played)
    fixing, _ = fixed_with(base, clock, fakes)
    assert fixing.outcome == Stopped("ended")
    assert [kind for kind, _ in fakes.log.refused] == [
        "fix_handoff",
        "fix_handed_back",
    ]


def test_a_hand_back_the_log_refuses_as_ended_is_for_time_only_when_the_log_takes_that():
    base = case(
        "hand-in-before-anything",
        replies=[{"calls": [{"name": "hand_back", "args": {}}]}],
    )
    clock, log_clock = Clock(STARTED), Clock(STARTED)
    fakes = Fakes(base, clock)
    fakes.log = FakeLog(log_clock)
    chat = RecordedChat(turns=list(base.replies), clock=log_clock, seconds=21 * 60)
    fixing = coordinating(request_of(base), lambda _t: chat, fakes.parts(), prices(), clock)
    outcome = fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "time_limit"
    assert fakes.log.events[-1] == FixHandedBackData(
        fix_id=FIX_ID, why="time_limit", spent=outcome.spent
    )
    assert [kind for kind, why in fakes.log.refused] == ["fix_handed_back"]


def test_a_failed_part_too_wide_for_one_fix_is_logged_and_never_drafted():
    parts = [f"Read part {n}" for n in range(1, MOST_BLOCKS + 2)]
    version = {
        "name": "Many reads",
        "blocks": [
            {"name": "Every Monday", "type": "n8n-nodes-base.scheduleTrigger"},
            *({"name": name, "type": "CUSTOM.wabRead"} for name in parts),
        ],
        "wires": [],
    }
    run = run_case(
        case(
            "hand-in-before-anything",
            version=version,
            stopped_at=parts,
            causes=[{"failed_part": parts}],
            replies=turns(
                ("find_cause", {"look_at": None}),
                ("draft_fix", {"change_only": parts[:1], "failed_scenarios": []}),
                ("hand_back", {}),
            ),
        )
    )
    outcome = run.fixing.outcome
    assert isinstance(outcome, HandedBack) and outcome.why == "no_cause"
    [found] = handoffs_of(run.fakes)
    assert (found.to, found.found, found.blocks) == ("troubleshooter", "too_wide", [])
    assert outcome.unlogged == () and run.fixing.ledger.refused == ["draft_fix"]
    assert run.fakes.drafter.asked == []


def test_the_coordinator_guards_with_checks_that_run_whatever_python_s_flags():
    source = Path(coordinator.__file__).read_text()
    asserts = [node.lineno for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Assert)]
    assert asserts == []


# Progress (walk 8, 4 Dec 2026): a round makes progress when more scenarios pass, or when a run
# stops later than before.

LINE = ("Start from the Portal", "Edit Fields", "Ask 2 Approvers")
IN_A_LINE = WorkflowPlan(
    name="New workflow 8",
    blocks=[PlanBlock(name=name, type="CUSTOM.wabTell", version=1, parameters={}) for name in LINE],
    wires=[
        PlanWire(from_block=a, exit="main", to_block=b, exit_index=0, input_index=0)
        for a, b in zip(LINE, LINE[1:], strict=False)
    ],
    settings=[],
)


def graded(**said: str) -> dict[str, ScenarioResult]:
    """Each scenario's grade: passed, failed:<the block where it stopped>, or ended:<how>, a
    failure past every block."""
    results: dict[str, ScenarioResult] = {}
    for name, grade in said.items():
        verdict, _, where = grade.partition(":")
        if verdict == "passed":
            results[name] = ScenarioResult(name=name, verdict="passed")
        elif verdict == "ended":
            results[name] = ScenarioResult(name=name, verdict="failed", why=where)
        else:
            results[name] = ScenarioResult(name=name, verdict="failed", step=where, why="failed")
    return results


def a_round(**said: str) -> DraftTried:
    return DraftTried(1, (LINE[1],), "inside", plan=IN_A_LINE, results=graded(**said))


AT_EDIT = graded(happy_path="failed:Edit Fields", approver_says_no="failed:Edit Fields")


def proved(draft: DraftTried) -> Ledger:
    """A fix's ledger with a confirmed cause, the replay failing on the stopped version, and this
    round, which the checker passed. The round changed the first block of its failed part, and
    each case that was tried ran every block."""
    part = list(draft.failed_part)
    for result in draft.results.values():
        if result.verdict != "not_tried":
            result.ran = list(LINE)
    cause = CauseFound(failed_part=part, system=None, failure_kind="unknown", detail=None)
    names = ("happy_path", "replay_the_stop")
    ledger = Ledger(blocks=frozenset(LINE), stopped_at=frozenset({LINE[1]}), cause=cause)
    ledger.scenarios = {n: Scenario(name=n, kind="happy_path") for n in names}
    ledger.baseline = graded(replay_the_stop=f"failed:{LINE[1]}")
    draft.changed, draft.checker = (part[0],), True
    ledger.drafts.append(draft)
    return ledger


def test_a_fix_is_done_once_every_case_was_tried_and_passed_and_the_part_reached():
    """Safety review of 12 Dec 2026, as the team lead chose: platform-api stores a fix only once
    every case was tried and passed and a case reached each block it changed and the failed
    part, so code hands in nothing before that. Another block no case reached doesn't count."""
    elsewhere = a_round(happy_path="passed", replay_the_stop="passed")
    elsewhere.not_reached = frozenset({LINE[2]})
    assert proved(elsewhere).done_needs() == []
    changed = a_round(happy_path="passed", replay_the_stop="passed")
    changed.not_reached = frozenset({LINE[1]})
    assert proved(changed).done_needs() == [NEEDS_THE_PART]
    unknown = a_round(happy_path="passed", replay_the_stop="passed")
    assert proved(unknown).done_needs() == [NEEDS_THE_PART]
    untried = a_round(replay_the_stop="passed")
    untried.results["happy_path"] = ScenarioResult(name="happy_path", verdict="not_tried")
    untried.not_reached = frozenset()
    assert proved(untried).done_needs() == [NEEDS_EVERY_CASE_TRIED]


def test_a_block_the_draft_changed_counts_as_reached_only_once_a_scenario_ran_it():
    """Re-review N1: practice never lists a pinned block, or one after a write, as one no
    scenario reached, so a block the draft changed counts only once a scenario ran it."""
    unrun = a_round(happy_path="passed", replay_the_stop="passed")
    unrun.not_reached = frozenset()
    ledger = proved(unrun)
    for result in unrun.results.values():
        result.ran = [LINE[0]]
    assert ledger.done_needs() == [NEEDS_THE_PART]
    assert ledger.to_reach() == {LINE[1]}


def test_a_draft_only_part_of_the_failed_part_changed_still_needs_the_rest_reached():
    """The failed part counts whole, not only the blocks the round changed."""
    results = graded(happy_path="passed", replay_the_stop="passed")
    draft = DraftTried(1, (LINE[1], LINE[2]), "inside", plan=IN_A_LINE, results=results)
    draft.not_reached = frozenset({LINE[2]})
    assert proved(draft).done_needs() == [NEEDS_THE_PART]


@pytest.mark.parametrize(
    "now",
    [
        a_round(happy_path="ended:nothing_new", approver_says_no="ended:nothing_new"),
        a_round(happy_path="failed:Ask 2 Approvers", approver_says_no="failed:Edit Fields"),
    ],
    ids=["past every block", "at a later block"],
)
def test_a_round_whose_runs_stop_later_than_the_stopped_version_makes_progress(now: DraftTried):
    assert made_progress(None, now, AT_EDIT)


def test_a_later_round_whose_runs_stop_later_than_the_round_before_makes_progress():
    before = a_round(happy_path="failed:Edit Fields", approver_says_no="passed")
    now = a_round(happy_path="ended:nothing_new", approver_says_no="passed")
    assert made_progress(before, now, {})


@pytest.mark.parametrize(
    ("before", "now"),
    [
        (None, a_round(happy_path="failed:Edit Fields", approver_says_no="failed:Edit Fields")),
        (
            None,
            a_round(
                happy_path="ended:nothing_new", approver_says_no="failed:Start from the Portal"
            ),
        ),
        (None, a_round(happy_path="ended:did_not_end", approver_says_no="failed:Edit Fields")),
        (
            a_round(happy_path="passed", approver_says_no="failed:Edit Fields"),
            a_round(happy_path="failed:Edit Fields", approver_says_no="ended:nothing_new"),
        ),
    ],
    ids=["where it stopped", "one later, one earlier", "a run that never ended", "loses a pass"],
)
def test_a_round_that_gets_no_further_makes_no_progress(before: DraftTried | None, now: DraftTried):
    assert not made_progress(before, now, AT_EDIT)


def test_the_first_round_is_held_to_none_passing_before_it_as_before():
    now = a_round(happy_path="passed", approver_says_no="failed:Edit Fields")
    assert made_progress(
        None, now, graded(happy_path="passed", approver_says_no="failed:Edit Fields")
    )
