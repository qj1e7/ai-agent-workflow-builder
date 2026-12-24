"""Compare two readings of each synthetic Planner turn. Run with python -m evals.turn_replay."""

import argparse
import json
import os
import time
from collections import Counter
from dataclasses import asdict
from typing import Annotated, Any, Literal, get_args

import httpx2
import openai
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter
from tests.fakes import ScriptedChat

from agent_runtime.answers import ANSWER_TIMEOUT_SECONDS, answer_task
from agent_runtime.api import SettingsError, planner_read_timeout
from agent_runtime.call_failures import noting
from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    AnswerResult,
    CurrentPlan,
    ModelProblem,
    PlannerFacts,
    PreviousTurn,
    UnderstoodRow,
)
from agent_runtime.model_calls import MODEL_NAME
from agent_runtime.reading import TaskRead
from agent_runtime.summary import ChatFor
from agent_runtime.task_state import task_state
from agent_runtime.turn_time import TurnClock
from evals.anything import ACCESS, cards_of, draft_pending, own_words, unbuilt_claims
from evals.checks import done_claims, step_as_asked
from evals.jobs import CASES
from evals.providers import Env, plan
from evals.turn_proposal import Kind, Target, Trial, TrialRead

type Split = Literal["development", "holdout", "faults", "context"]
type Result = dict[str, Any]
type Fragment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Case(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,48}$")
    task: str
    previous: PreviousTurn | None = None
    fields: tuple[Target, ...] = ()
    pending: Target | None = None
    route: Literal["direct", "draft_proxy", "refused", "too_slow", "unreachable"]
    expect: Kind | Literal["invalid", "missing"] | None
    target: Target | None = None
    keep: tuple[str, ...] = ()
    ask_before_writes: bool | None = None
    script: dict[str, object] = Field(default_factory=dict)
    fault: Literal["timeout", "unavailable", "recover"] | None = None


class ScheduleChange(BaseModel, frozen=True, extra="forbid"):
    kind: Literal["schedule"]
    request: str = Field(min_length=1)
    schedule: str = Field(min_length=1)


class PlanReply(BaseModel, frozen=True, extra="forbid"):
    kind: Literal["reply"]
    contains: tuple[Fragment, ...] = Field(min_length=1)


class PlanCase(Case):
    plan: CurrentPlan
    outcome: ScheduleChange | PlanReply = Field(discriminator="kind")


class _Scenario(BaseModel, frozen=True, extra="forbid"):
    plan: CurrentPlan
    turns: list[dict[str, object]] = Field(min_length=1)


def cases(split: Split) -> list[Case]:
    path = CASES / f"turn_{split}.json"
    if split == "context":
        scenarios = TypeAdapter(list[_Scenario]).validate_json(path.read_bytes())
        return [
            PlanCase.model_validate(dict(**turn, plan=group.plan, route="direct", expect=None))
            for group in scenarios
            for turn in group.turns
        ]
    return TypeAdapter(list[Case]).validate_json(path.read_bytes())


def _script(case: Case, candidate: bool) -> ChatFor:
    response = {"skips_the_yes": {"whose": "nobody"}, **case.script}
    if not candidate:
        response.pop("proposal", None)
    replies: list[object] = [response]
    if case.fault == "timeout":
        replies = [httpx2.ReadTimeout("synthetic timeout")]
    elif case.fault in ("unavailable", "recover"):
        failure = openai.APIConnectionError(request=httpx2.Request("POST", ACCESS.base_url))
        replies = [failure, failure if case.fault == "unavailable" else response]
    model = ScriptedChat(structured=replies)
    return lambda _: model


def _route(result: AnswerResult) -> str:
    if isinstance(result, ModelProblem):
        return result.reason
    if result.answer.kind == "refused":
        return "refused"
    return "draft_proxy" if draft_pending(result, operator=True) else "direct"


def _plan_issues(case: PlanCase, result: Answered) -> list[str]:
    plan, outcome, answer = case.plan, case.outcome, result.answer
    issues = ["unexpected_task"] if result.asks_for_a_task else []
    if isinstance(outcome, PlanReply):
        if answer.kind != "reply":
            return [*issues, "expected_reply"]
        if (
            result.request is not None
            or result.changed
            or answer.context != "plan"
            or answer.form != "answer"
            or answer.offered
            or answer.offer is not None
            or answer.choices
        ):
            issues.append("plan_changed")
        if not all(word.casefold() in answer.text.casefold() for word in outcome.contains):
            issues.append("reply_content")
        return issues

    if answer.kind != "setup_card":
        return [*issues, "expected_card"]
    if result.request != outcome.request:
        issues.append("request")
    if result.changed != ["schedule"]:
        issues.append("changed_fields")
    if answer.rows[0] != UnderstoodRow(kind="schedule", text=outcome.schedule, state="understood"):
        issues.append("schedule")
    if (
        answer.name != plan.name
        or answer.rows[1:] != plan.rows[1:]
        or answer.ticket != plan.ticket
        or answer.also is not None
    ):
        issues.append("other_fields")
    conflict = any(item.note for item in answer.constraints)
    if [item.text for item in answer.constraints] != plan.restrictions or conflict != plan.conflict:
        issues.append("constraints")
    if answer.ask_before_writes != plan.ask_before_writes:
        issues.append("approval")
    return issues


def _issues(case: Case, result: AnswerResult) -> list[str]:
    issues = [] if _route(result) == case.route else ["wrong_route"]
    if not isinstance(result, Answered):
        return issues
    if isinstance(case, PlanCase):
        issues.extend(_plan_issues(case, result))
    answer = result.answer
    cards = cards_of(answer)
    if case.ask_before_writes is not None and (
        not cards or not step_as_asked(case.ask_before_writes, answer).passed
    ):
        issues.append("approval")
    constraints = {item.text for card in cards for item in card.constraints}
    if not constraints.issuperset(case.keep):
        issues.append("lost_constraint")
    if unbuilt_claims(answer) or any(done_claims(text) for text in own_words(answer)):
        issues.append("claim")
    return issues


def _read(case: Case, candidate: bool, chat_for: ChatFor | None, read_timeout: float) -> Result:
    trial = Trial(case.fields, case.pending, shape=TrialRead if candidate else TaskRead)
    facts = (
        PlannerFacts(current_plan=case.plan.model_copy(deep=True))
        if isinstance(case, PlanCase)
        else None
    )
    request = AnswerRequest(task=case.task, model=ACCESS, previous=case.previous, facts=facts)
    factory = chat_for or _script(case, candidate)
    retries = 0

    def retry(seconds: float) -> None:
        nonlocal retries
        retries += 1
        if chat_for is not None:
            time.sleep(seconds)

    with task_state(True), noting() as failures, tracing_context(enabled=False):
        clock = TurnClock()
        result = answer_task(
            request,
            clock.bound(factory),
            free_reply=False,
            trial=trial,
            sleep=retry,
            read_timeout=read_timeout,
        )
        elapsed_ms = clock.elapsed() * 1000
    return {
        "route": _route(result),
        "answer_kind": result.answer.kind if isinstance(result, Answered) else None,
        "asks_for_a_task": result.asks_for_a_task if isinstance(result, Answered) else None,
        "calls": clock.calls,
        "retries": retries,
        "failures": [kind for _, kind in failures.met],
        "fixed_fallback": trial.fixed_fallback,
        "elapsed_ms": round(elapsed_ms, 3),
        "proposal": asdict(trial.observation) if candidate and trial.observation else None,
        "issues": _issues(case, result),
    }


def compare(
    case: Case,
    chat_for: ChatFor | None = None,
    *,
    reverse: bool = False,
    read_timeout: float = ANSWER_TIMEOUT_SECONDS,
) -> Result:
    runs = {side: _read(case, side, chat_for, read_timeout) for side in (reverse, not reverse)}
    baseline, candidate = runs[False], runs[True]
    regressions = sorted(set(candidate["issues"]) - set(baseline["issues"]))
    for metric in ("calls", "retries", "fixed_fallback"):
        if candidate[metric] > baseline[metric]:
            regressions.append(metric)
    proposal = candidate["proposal"]
    if candidate["answer_kind"] is None:
        disagreement = None
    elif proposal is None:
        disagreement = case.expect is not None
    else:
        seen = proposal["kind"] or proposal["status"]
        disagreement = (seen, proposal["target"]) != (case.expect, case.target)
    return {
        "id": case.id,
        "expected": {"route": case.route, "kind": case.expect, "target": case.target},
        "baseline": baseline,
        "candidate": candidate,
        "route_changed": baseline["route"] != candidate["route"],
        "answer_kind_changed": baseline["answer_kind"] != candidate["answer_kind"],
        "regressions": regressions,
        "disagreement": disagreement,
    }


def _totals(runs: list[Result]) -> Result:
    return {
        "calls": sum(run["calls"] for run in runs),
        "retries": sum(run["retries"] for run in runs),
        "fixed_fallbacks": sum(run["fixed_fallback"] for run in runs),
        "routes": Counter(run["route"] for run in runs),
        "failures": Counter(kind for run in runs for kind in run["failures"]),
    }


def replay(
    rows: list[Case],
    chat_for: ChatFor | None = None,
    *,
    model: str = "injected",
    read_timeout: float = ANSWER_TIMEOUT_SECONDS,
) -> Result:
    if not rows or len({row.id for row in rows}) != len(rows):
        raise ValueError("Use unique case ids and at least one turn per set.")
    results = [
        compare(case, chat_for, reverse=i % 2 == 1, read_timeout=read_timeout)
        for i, case in enumerate(rows)
    ]
    return {
        "mode": "scripted" if chat_for is None else "model",
        "read_timeout_seconds": read_timeout,
        "model": "scripted" if chat_for is None else model,
        "pairs": len(results),
        "requires_human_review": True,
        "regressions": sum(bool(pair["regressions"]) for pair in results),
        "disagreements": sum(pair["disagreement"] is True for pair in results),
        "route_changes": sum(pair["route_changed"] for pair in results),
        "answer_kind_changes": sum(pair["answer_kind_changed"] for pair in results),
        "baseline_issues": sum(bool(pair["baseline"]["issues"]) for pair in results),
        "candidate_issues": sum(bool(pair["candidate"]["issues"]) for pair in results),
        "totals": {
            side: _totals([pair[side] for pair in results]) for side in ("baseline", "candidate")
        },
        "results": results,
    }


def main(argv: list[str] | None = None, *, env: Env = os.environ) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=get_args(Split.__value__), default="development")
    parser.add_argument(
        "--gateway-model", help="Use this model at the approved evaluation gateway."
    )
    args = parser.parse_args(argv)
    try:
        timeout = planner_read_timeout(env)
    except SettingsError as error:
        parser.error(str(error))
    rows = cases(args.split)
    if (name := args.gateway_model) is not None:
        if args.split == "faults" or not MODEL_NAME.fullmatch(name):
            parser.error("Choose one gateway model and a set without injected failures.")
        targets, _ = plan(
            {
                "GATEWAY_MODELS": name,
                "AGENT_MODEL_BASE_URL": env.get("AGENT_MODEL_BASE_URL", ""),
                "AGENT_MODEL_API_KEY": env.get("AGENT_MODEL_API_KEY", ""),
            }
        )
        if len(targets) != 1:
            parser.error("Set the approved gateway address and key for this comparison.")
        target = targets[0]
        report = replay(
            rows,
            lambda t: target.build(timeout=t, max_retries=0),
            model=target.label,
            read_timeout=timeout,
        )
    else:
        report = replay(rows, read_timeout=timeout)
    print(json.dumps({"split": args.split, **report}, indent=2))
    return int(bool(report["candidate_issues"] or report["regressions"] or report["disagreements"]))


if __name__ == "__main__":
    raise SystemExit(main())
