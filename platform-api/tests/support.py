import asyncio
import json
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from starlette import testclient
from starlette.types import ASGIApp

from platform_api import serve
from platform_api.db import Database
from platform_api.orchestration import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalStep,
    Binding,
    RunSpec,
    SoftwareSource,
    WatchedSoftware,
    WatchlistTask,
)
from platform_api.orchestration.approval_control import ApprovalControl, ControlNow, Lower
from platform_api.orchestration.confirmations import Confirmation
from platform_api.orchestration.dispatch import CardNotice
from platform_api.orchestration.people_store import People
from platform_api.shared import Principal, Role, SeedPerson, SoftwareId, UseCaseId, UserId

EVENT_LOOP = serve.config().get_loop_factory()


class TestClient(testclient.TestClient):
    """starlette's TestClient on the event loop platform-api serves on, which async psycopg can
    use on Windows too (I14). Every test takes TestClient from here."""

    def __init__(self, app: ASGIApp, **kwargs: Any) -> None:
        super().__init__(app, backend_options={"loop_factory": EVENT_LOOP}, **kwargs)


LOCAL_ENV = {
    "AUTH_MODE": "dev",
    "PUBLIC_BASE_URL": "http://localhost:8000",
    "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@localhost/platform",
    "DATABASE_URL_ORCHESTRATION": "postgresql://wab_orchestration:x@localhost/platform",
    "DATABASE_URL_MONITORING": "postgresql://wab_monitoring:x@localhost/platform",
    "AGENT_RUNTIME_URL": "http://agent-runtime:8100",
    "AGENT_API_KEY": "test-agent-key",
    "N8N_BASE_URL": "http://n8n:5678",
    "STEP_KEY": "test-step-key",
    "PLATFORM_INTERNAL_URL": "http://platform-api:8000",
    "CALLBACK_SIGNING_KEY": "test-callback-key",
}

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "contracts"
FIXTURES = Path(os.environ.get("CONTRACT_FIXTURES") or CONTRACTS / "fixtures")
"""The test image has no contracts/ folder, so CI mounts it and names it here."""
MOCK_OIDC_CONFIG = Path(
    os.environ.get("MOCK_OIDC_CONFIG") or REPO / "deploy" / "mock-oidc" / "config.json"
)
COMPOSE = Path(os.environ.get("DEPLOY_COMPOSE") or REPO / "deploy" / "compose.yaml")
"""The test image has no deploy/ folder either, so CI mounts compose.yaml and names it here."""

ALICE = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN}), "Alice")
BOB = Principal(UserId("bob"), frozenset({Role.APPROVER, Role.ADMIN}), "Bob")
CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")
"""The dev seed's people: Alice and Bob are its two Admins (ADR 0069)."""


async def approval_off(
    control: ApprovalControl, asker: Principal = BOB, confirmer: Principal = ALICE
) -> None:
    """Approval off as ADR 0070, section 1, has it: one Admin asks, a second Admin confirms."""
    await lower_choice(control, "off", asker, confirmer)


async def ask_by_risk(
    control: ApprovalControl, asker: Principal = BOB, confirmer: Principal = ALICE
) -> None:
    await lower_choice(control, "ask_by_risk", asker, confirmer)


async def lower_choice(
    control: ApprovalControl, to: Lower, asker: Principal, confirmer: Principal
) -> None:
    asked = await control.ask_for(asker, to, confirmed=True)
    assert isinstance(asked, ControlNow), asked
    if asked.waiting is None:
        return
    waiting = asked.waiting.confirmation
    decided = await control.decide(confirmer, waiting.id, True, waiting.digest)
    assert isinstance(decided, Confirmation), decided


NOW = datetime(2026, 11, 3, 2, 14, tzinfo=UTC)
TEAM_ZONE = "Asia/Singapore"
"""The team time zone the tests run in, unless one names another."""


@dataclass
class MovingClock:
    now: datetime = NOW

    def __call__(self) -> datetime:
        return self.now


LANGGRAPH = SoftwareId("sw_01JC2A3B4C5D6E7F8G9H0J1K2M")
REDIS = SoftwareId("sw_01REDIS")
FASTAPI = SoftwareId("sw_01FASTAPI")
POSTGRES = SoftwareId("sw_01POSTGRES")


def watched(
    software_id: SoftwareId,
    name: str,
    ref: str,
    our_version: str | None,
    open_ticket: str | None = None,
    awaiting_approval: bool = False,
) -> WatchedSoftware:
    return WatchedSoftware(
        software_id, name, SoftwareSource(ref), our_version, open_ticket, awaiting_approval
    )


SUMMARY = "LangGraph has a new release: 1.2.16."
TICKET_TITLE = "Upgrade LangGraph from 1.2.14 to 1.2.16"
INSTRUCTION = (
    "Check the team’s watched software for new releases and raise an upgrade ticket for each "
    "one that is behind."
)

SPEC = RunSpec(
    use_case_id=UseCaseId("uc_01JB7"),
    use_case_version=1,
    use_case_name="Software watchlist",
    owner=UserId("alice"),
    workflow="run",
    instruction=INSTRUCTION,
    task=WatchlistTask(
        tag_pattern=r"^\d+\.\d+\.\d+$",
        software=(watched(LANGGRAPH, "LangGraph", "langchain-ai/langgraph", "1.2.14"),),
    ),
    bindings={"create_ticket": Binding("jira", "create_ticket", {"project": "MOCK"})},
    approval_policy=ApprovalPolicy((ApprovalStep("Team approver", AnyApprover()),)),
)
WATCHLIST_TASK = WatchlistTask(
    tag_pattern=r"^\d+\.\d+\.\d+$",
    software=(
        watched(LANGGRAPH, "LangGraph", "langchain-ai/langgraph", "1.2.14"),
        watched(REDIS, "Redis", "redis/redis", None),
        watched(FASTAPI, "FastAPI", "fastapi/fastapi", "0.115.0"),
        watched(POSTGRES, "PostgreSQL", "postgres/postgres", "17.2.0"),
    ),
)

WATCHLIST_SPEC = RunSpec(
    use_case_id=UseCaseId("uc_01WATCH"),
    use_case_version=3,
    use_case_name="Software watchlist",
    owner=UserId("alice"),
    workflow="run",
    instruction=INSTRUCTION,
    task=WATCHLIST_TASK,
    bindings={"create_ticket": Binding("jira", "create_ticket", {"project": "MOCK"})},
    approval_policy=ApprovalPolicy((ApprovalStep("Team approver", AnyApprover()),)),
)


def fixture(relative: str) -> Any:
    return json.loads((FIXTURES / relative).read_text())


async def schedule_owners_listed(db: Database, *owners: Principal) -> None:
    """Puts each person on the People list as an Operator, as saving a schedule needs. A schedule
    whose owner is not an Operator on the list is held, and its slots start no run."""
    seed = [
        SeedPerson(p.user_id, f"{p.user_id}@example.test", p.display, p.roles | {Role.OPERATOR})
        for p in owners
    ]
    assert await People(db).seed_dev(seed)


async def deploy_requests(db: Database, subject: str) -> list[tuple[str, str | None]]:
    """Every deploy approval made for a drafted workflow, a layout, a change or a fix, with how
    each ended."""
    async with db.connection("orchestration") as conn:
        rows = await (
            await conn.execute(
                "SELECT approval_id, ended FROM orchestration.setup_requests"
                " WHERE drafted_id = %s ORDER BY created_at, approval_id",
                (subject,),
            )
        ).fetchall()
    return [(row["approval_id"], row["ended"]) for row in rows]


async def stopped_before_it_was_kept(db: Database, approval_id: str) -> None:
    """As when the platform stops after a press's request is sent and before its deploy keeps it:
    the request waits, and the deploy still reads pressed and names no request."""
    async with db.transaction("builder") as uow:
        cut = await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'pressed', approval_id = NULL"
            " WHERE approval_id = %s AND state = 'waiting'",
            (approval_id,),
        )
        assert cut.rowcount == 1


RESENT = ("before the resend", "after the resend")
"""When Bob decides a request its press sent and the platform stopped before keeping."""


PRESSES_AT_ONCE = 8
"""More presses of Deploy to live at the same moment than the pool holds connections (I20)."""
FEW_SECONDS = 5.0


async def pressed_at_once(press: Callable[[], Awaitable[httpx.Response]]) -> list[int]:
    """Each press's answer, from presses of Deploy to live at the same moment. Each is answered
    within a few seconds: none waits for a database connection another press holds while it
    waits its turn (I20)."""

    async def answered() -> int | None:
        try:
            return (await asyncio.wait_for(press(), FEW_SECONDS)).status_code
        except TimeoutError:
            return None

    codes = await asyncio.gather(*(answered() for _ in range(PRESSES_AT_ONCE)))
    assert None not in codes, f"each press is answered within {FEW_SECONDS:g} s: {codes}"
    return [code for code in codes if code is not None]


async def deploys_of(db: Database, subject: str) -> int:
    """How many deploys were pressed for a drafted workflow, a layout, a change or a fix."""
    async with db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT count(*) AS n FROM builder.deploys WHERE subject_id = %s", (subject,)
            )
        ).fetchone()
    assert row is not None
    return row["n"]


def card_lines(view: Mapping[str, Any], about: str) -> list[str]:
    """What an approval view's decision card says about one thing, as a reader sees it."""
    rows = [row for row in view["card"]["rows"] if row["about"] == about]
    return [line_text(said) for row in rows for said in row["lines"]]


def line_text(said: Sequence[Mapping[str, str]]) -> str:
    return "".join(piece["text"] for piece in said)


def said_first(card: Mapping[str, Any]) -> str:
    """A Teams card's first line, and the line under it on a short card that says an outcome."""
    lines = [
        part.get("text") or "".join(run["text"] for run in part["inlines"])
        for part in card["body"]
        if part["type"] not in ("Container", "ColumnSet")
    ]
    return "\n".join(lines if len(lines) == 2 and "approve" in lines[0] else lines[:1])


def stood(card: Mapping[str, Any]) -> Mapping[str, Any]:
    """The line under a Teams card's title that says where its request stands."""
    body = card["body"]
    at = next(n for n, part in enumerate(body) if part["type"] == "ColumnSet")
    return body[at + 2]


def teams_lines(card: Mapping[str, Any]) -> list[str]:
    """Every line of a Teams card in reading order, inside its panels and headers too."""

    def flat(part: Mapping[str, Any]) -> list[str]:
        if part["type"] == "Container":
            return [one for item in part["items"] for one in flat(item)]
        if part["type"] == "ColumnSet":
            return [one for c in part["columns"] for item in c["items"] for one in flat(item)]
        return [part.get("text") or "".join(run["text"] for run in part["inlines"])]

    return [one for part in card["body"] for one in flat(part)]


def stands(notice: CardNotice) -> str:
    """Where a card sent to Teams says its request stands."""
    return line_text(notice.card.model_dump()["stands"])


def said_on(notice: CardNotice, about: str) -> list[str]:
    return card_lines({"card": notice.card.model_dump()}, about)
