"""Times one typed Planner turn through the runtime's real `/v1/planner/answer` route, its real
model client and a fake gateway on a local socket (`tests/fake_gateway.py`), for each way the
gateway can be slow or fail.

    uv run python -m tests.simulate_planner_timeouts --mode rules --out rules.jsonl
    uv run python -m tests.simulate_planner_timeouts --mode rules --read-timeout 12
    uv run python -m tests.simulate_planner_timeouts --mode ai_led --only jira

Each case prints one row: the wall time of the runtime's answer, how many requests the gateway
read and for which shapes, what the runtime answered, what platform-api would show for it, and
the runtime's log lines about the model calls. Nothing reaches the internet. The slow cases wait
for real, so a whole mode takes several minutes."""

import argparse
import json
import logging
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

from fastapi.testclient import TestClient

from agent_runtime.answers import TaskRead
from agent_runtime.api import Settings, create_app
from agent_runtime.contract import AnswerRequest, ModelAccess, PlannerFacts, ReplyEnvelope
from agent_runtime.reading import DaysRead, PlaceRead, SearchRead, SkipRead, TicketRead
from agent_runtime.reply_verifier import Verdict
from tests.fake_gateway import (
    OK,
    FakeGateway,
    Fault,
    Plan,
    always,
    by_tool,
    first_then,
    refused_address,
    unanswered_address,
)
from tests.test_questions import WATCHED

AGENT_KEY = "-".join(("simulated", "agent", "key"))
MODEL_KEY = "-".join(("simulated", "gateway", "key"))
PLATFORM_LIMIT_SECONDS = 35.0
"""platform-api's ANSWER_LIMIT_SECONDS, which this package can't import."""
REFUSED = frozenset({"key_refused", "out_of_credit"})
"""platform-api's REFUSED_REASONS."""

JIRA_TASK = (
    "Every Friday at 9am, list the bugs in KAN with no update for 10 days in one new Jira ticket "
    "in KAN"
)
JIRA_READ = TaskRead(
    skips_the_yes=SkipRead(whose="nobody"),
    name="Stale bug list",
    schedule="Every Friday at 9am",
    search=SearchRead(
        project="KAN",
        issue_types=["bug"],
        updated=DaysRead(how="before", days=10),
        said="the bugs in KAN with no update for 10 days",
    ),
    ticket=TicketRead(creates=True, says="list", said="in one new Jira ticket"),
    place=PlaceRead(project="KAN", said="in KAN"),
)
HELPFUL = ReplyEnvelope(
    form="answer",
    text="I can't check the weather. I can set up workflows that read Jira and watch software "
    "for new releases.",
)


@dataclass(frozen=True)
class Scenario:
    name: str
    task: str
    answers: Mapping[str, Mapping[str, Any]]
    lead: str
    facts: PlannerFacts | None = None


JIRA = Scenario(
    "jira",
    JIRA_TASK,
    {"TaskRead": JIRA_READ.model_dump(mode="json"), "set_up_workflow": {"join_before": False}},
    lead="set_up_workflow",
)
"""The task of the 20 December timeouts: one reading in rules mode."""
FOUR_CALLS = Scenario(
    "four_calls",
    "what's the weather today?",
    {
        "TaskRead": {"skips_the_yes": {"whose": "nobody"}, "asks_about": "abilities"},
        "QuestionReply": {"about_their_data": False},
        "ReplyEnvelope": HELPFUL.model_dump(mode="json"),
        "reply": HELPFUL.model_dump(mode="json"),
        "Verdict": Verdict(
            says_it_happened=False, approves_own_work=False, claims_unbuilt=False
        ).model_dump(mode="json"),
    },
    lead="reply",
    facts=PlannerFacts(watchlist=WATCHED),
)
"""The longest chain rules mode makes: the reading, the question lane, the free reply and its
verifier, one after the other (ADR 0042, ADR 0047)."""


type Where = Callable[[], AbstractContextManager[str]]


@dataclass(frozen=True)
class Case:
    name: str
    scenario: Scenario
    plan: Plan = field(default=always(OK))
    where: Where | None = None
    """A stand-in address that never reaches the fake gateway, or None for the gateway."""


def _cases() -> list[Case]:
    cases = [Case("answers at once", JIRA)]
    for seconds in (1, 5, 9, 13, 40):
        cases.append(
            Case(str(Fault("first_byte", seconds)), JIRA, always(Fault("first_byte", seconds)))
        )
    for seconds in (1, 5, 9, 13, 40):
        cases.append(Case(str(Fault("body", seconds)), JIRA, always(Fault("body", seconds))))
    cases += [
        Case(str(Fault("trickle", 5)), JIRA, always(Fault("trickle", 5))),
        Case(str(Fault("drop")), JIRA, always(Fault("drop"))),
        Case("refuses the connection", JIRA, where=refused_address),
        Case("never accepts the connection", JIRA, where=unanswered_address),
    ]
    for status in (429, 500, 504):
        cases.append(
            Case(str(Fault("status", status=status)), JIRA, always(Fault("status", status=status)))
        )
    slow = Fault("first_byte", 7)
    cases += [
        Case("answers at once", FOUR_CALLS),
        Case("every call after 7 s", FOUR_CALLS, always(slow)),
        Case(
            "1st drops after 7 s, then every call after 7 s",
            FOUR_CALLS,
            first_then(Fault("drop", 7), slow),
        ),
        Case(
            "1st 504 after 7 s, then every call after 7 s",
            FOUR_CALLS,
            first_then(Fault("status", 7, 504), slow),
        ),
        Case(
            "reading after 11.5 s, every other call after 7.5 s",
            FOUR_CALLS,
            by_tool({"TaskRead": Fault("first_byte", 11.5)}, Fault("first_byte", 7.5)),
        ),
        Case(
            "1st drops after 11 s, then reading after 11 s, others after 7 s",
            FOUR_CALLS,
            _first_drop_then(11, 11, 7),
        ),
    ]
    return cases


def _first_drop_then(drop: float, reading: float, others: float) -> Plan:
    def plan(seen: Any) -> Fault:
        if seen.number == 1:
            return Fault("drop", drop)
        return Fault("first_byte", reading if seen.tool == "TaskRead" else others)

    return plan


@dataclass
class Row:
    mode: str
    read_timeout: float | None
    scenario: str
    case: str
    seconds: float
    requests: int
    shapes: str
    runtime_answer: str
    platform_shows: str
    model_calls_header: str | None
    log: list[str]


class Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def _app(mode: str, read_timeout: float | None) -> TestClient:
    env = {
        "AGENT_API_KEY": AGENT_KEY,
        "CALLBACK_ALLOWED_ORIGINS": "http://platform-api:8000",
        "AGENT_MODEL_PRIVATE_HOSTS": "127.0.0.1",
        "PLANNER_MODE": mode,
    }
    if read_timeout is not None:
        env["PLANNER_READ_TIMEOUT_SECONDS"] = f"{read_timeout:g}"
    return TestClient(create_app(Settings.from_env(env)), headers={"X-Agent-Key": AGENT_KEY})


def runtime_answer(result: Mapping[str, Any]) -> str:
    if result.get("status") == "problem":
        return f"problem: {result.get('reason')}"
    return f"answered: {result.get('answer', {}).get('kind')}"


def platform_shows(result: Mapping[str, Any], seconds: float) -> str:
    """What platform-api's `_typed` makes of the runtime's answer (builder/planner.py)."""
    if seconds > PLATFORM_LIMIT_SECONDS:
        return "offline, too_slow (platform's 35 s limit)"
    if result.get("status") != "problem":
        return str(result.get("answer", {}).get("kind"))
    reason = result.get("reason")
    if reason in REFUSED:
        return "offline, model_refused"
    if reason == "too_slow":
        return "offline, too_slow"
    return "offline, trouble" + (" or model_failing" if reason == "failed" else "")


@contextmanager
def _address(case: Case, gateway: FakeGateway) -> Iterator[str]:
    if case.where is None:
        yield gateway.base_url
    else:
        with case.where() as address:
            yield address


def run(case: Case, mode: str, read_timeout: float | None, client: TestClient) -> Row:
    lines = Lines()
    logger = logging.getLogger("agent_runtime")
    logger.addHandler(lines)
    logger.setLevel(logging.INFO)
    scenario = case.scenario
    try:
        with (
            FakeGateway(scenario.answers, case.plan, lead=scenario.lead) as gateway,
            _address(case, gateway) as address,
        ):
            access = ModelAccess(
                style="openai", base_url=address, model="claude-sonnet-5-5", api_key=MODEL_KEY
            )
            body = AnswerRequest(task=scenario.task, model=access, facts=scenario.facts)
            started = time.monotonic()
            response = client.post("/v1/planner/answer", json=body.model_dump(mode="json"))
            seconds = time.monotonic() - started
            shapes = gateway.tools()
    finally:
        logger.removeHandler(lines)
    result = response.json()
    return Row(
        mode=mode,
        read_timeout=read_timeout,
        scenario=scenario.name,
        case=case.name,
        seconds=round(seconds, 2),
        requests=len(shapes),
        shapes=", ".join(shapes),
        runtime_answer=runtime_answer(result),
        platform_shows=platform_shows(result, seconds),
        model_calls_header=response.headers.get("X-Model-Calls"),
        log=[line for line in lines.lines if MODEL_KEY not in line],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--mode", choices=("rules", "ai_led"), default="rules")
    parser.add_argument("--read-timeout", type=float, default=None)
    parser.add_argument("--only", choices=("jira", "four_calls"), default=None)
    parser.add_argument("--out", default=None, help="Also write each row as a JSON line here.")
    args = parser.parse_args(argv)
    client = _app(args.mode, args.read_timeout)
    out = open(args.out, "w", encoding="utf-8") if args.out else None  # noqa: SIM115
    try:
        for case in _cases():
            if args.only and case.scenario.name != args.only:
                continue
            row = run(case, args.mode, args.read_timeout, client)
            print(
                f"| {row.mode} | {row.scenario} | {row.case} | {row.seconds:.1f} | {row.requests} "
                f"| {row.runtime_answer} | {row.platform_shows} | {' / '.join(row.log)} |",
                flush=True,
            )
            if out is not None:
                out.write(json.dumps(asdict(row)) + "\n")
                out.flush()
    finally:
        if out is not None:
            out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
