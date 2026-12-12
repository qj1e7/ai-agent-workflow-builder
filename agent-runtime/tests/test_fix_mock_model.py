"""The e2e mock model plays a fix to the end (handoff I16). The real coordinator and the real Fix
drafter ask it over HTTP, as they ask a model, so a change to either one's prompt or tools that
the mock can't follow fails here, not in a walk. The other parts are the eval's fakes, and code's
scope check is the real one. No key, no network beyond the loopback."""

import importlib.util
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from evals.fix import FIX, REFINE, STARTED, Clock, Fakes, prices, request_of
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from agent_runtime.contract import CauseFound, DrafterFacts, WorkflowPlan
from agent_runtime.fixing.coordinator import HandedIn, coordinating
from agent_runtime.fixing.drafter import ModelFixDrafter
from agent_runtime.fixing.ports import FixChange, FixDraftRequest
from tests.test_fix_changes import NEWER, OPERATION, release_check
from tests.test_fix_drafter import NEW_TITLE, PROPOSE, proposed

MOCK = Path(__file__).resolve().parents[2] / "e2e" / "mock_model" / "model_server.py"
MOVED = next(case for case in FIX.cases() if case.id == "fixable-a-field-that-moved")
REFINED = next(case for case in REFINE.cases() if case.id == "refined-in-one-round")


def load_mock() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mock_model_server", MOCK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mock_url() -> Iterator[str]:
    if not MOCK.is_file():
        pytest.skip("the e2e mock model isn't beside agent-runtime here (CI runs this package alone)")
    server = load_mock().build_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def chat_via(url: str) -> Any:
    def chat_for(timeout: float) -> BaseChatModel:
        return ChatAnthropic(  # pyright: ignore[reportCallIssue]
            model_name="claude-sonnet-5-5",
            base_url=url,
            api_key=SecretStr("not-" + "a-key"),
            timeout=timeout,
            max_retries=0,
        )

    return chat_for


def fixed_by_the_mock(
    case: Any, url: str, stopped: WorkflowPlan | None = None, stopped_at: list[str] | None = None
) -> Any:
    """The case's fix with the mock as both the coordinator and the Fix drafter, on a version of
    the test's own where it gives one."""
    clock = Clock(STARTED)
    fakes = Fakes(case, clock)
    request = request_of(case)
    if stopped is not None:
        fakes.simulation.stopped = stopped
        where = {"stopped_at": stopped_at} if stopped_at else {}
        request = request.model_copy(update={"version": stopped, **where})
    chat_for = chat_via(url)
    parts = fakes.parts()
    drafter = ModelFixDrafter(chat_for, DrafterFacts())
    parts = type(parts)(**{**parts.__dict__, "drafter": drafter})
    return coordinating(request, chat_for, parts, prices(), clock), fakes


def test_the_mock_fixes_a_field_that_moved_and_hands_the_fix_in(mock_url: str):
    stopped = flipped_or_moved_plan()
    fixing, fakes = fixed_by_the_mock(MOVED, mock_url, stopped)
    outcome = fixing.outcome
    assert isinstance(outcome, HandedIn), outcome
    title = next(b for b in outcome.plan.blocks if b.name == PROPOSE).parameters["title"]
    assert title == NEW_TITLE
    assert fakes.revisions.stored == [outcome.plan]


def flipped_or_moved_plan() -> WorkflowPlan:
    from agent_runtime.catalogue import load
    from agent_runtime.contract import WorkflowDraftRequest
    from agent_runtime.workflow_drafter import check_plan
    from agent_runtime.workflow_plan import ProposedPlan
    from tests.test_fix_drafter import ACCESS, CATALOGUE, FACTS

    asked = WorkflowDraftRequest(words="Check releases.", facts=FACTS, model=ACCESS)
    plan = check_plan(ProposedPlan.model_validate(proposed()), load(CATALOGUE), asked)
    assert isinstance(plan, WorkflowPlan)
    return plan


def test_the_mock_puts_the_walks_flipped_newer_back(mock_url: str):
    """The Fix drafter alone, on the walk's plan: the fakes' scenarios don't reach this plan."""
    asked = FixDraftRequest(
        stopped=release_check("false"),
        cause=CauseFound(failed_part=[NEWER], system=None, failure_kind="unknown", detail=None),
        change_only=(NEWER,),
        failed=(),
        round=1,
    )
    drafted = ModelFixDrafter(chat_via(mock_url), DrafterFacts()).draft(asked, 30.0, lambda: 1.0)
    assert drafted == (FixChange(NEWER, OPERATION, "true"),)


def test_the_mock_refines_a_draft_whose_case_failed(mock_url: str):
    fixing, _ = fixed_by_the_mock(REFINED, mock_url)
    assert isinstance(fixing.outcome, HandedIn), fixing.outcome
