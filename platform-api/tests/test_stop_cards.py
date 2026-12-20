"""The card that tells the team's Teams channel a live workflow stopped (issue #516)."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal

import pytest

from platform_api.db import Database
from platform_api.monitoring import CannotRetry, CanRetry
from platform_api.orchestration.dispatch import RETRY_POLICY, DispatchFailure, StopNotice
from platform_api.orchestration.n8n_calls import RETRY_UNREAD
from platform_api.orchestration.runs import Failed, Failure, FailureReason, Lost, Stage
from platform_api.orchestration.service import Orchestrator
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.stop_cards import (
    CAN_ASK_FOR_A_FIX,
    CAN_CHANGE,
    CAN_RETRY,
    CHECK_FIRST,
    SEE_THE_APP,
    StopCards,
)
from platform_api.orchestration.teams import OPEN_IN, stop_card
from platform_api.orchestration.write_actions import WriteGateway
from platform_api.shared import ApprovalId, N8nExecutionId, ProposalId, RunId, UseCaseId
from platform_api.wire import FixOffer, LiveCheckStop
from tests.conftest import PostgresUrls
from tests.support import ALICE, SPEC
from tests.test_n8n_failures import reports_for
from tests.test_orchestrator import PUBLIC_BASE_URL, RUN_AGENTS, Harness, mint, open_harness
from tests.test_teams_posts import CANT_POST, SECRET, A, Posts, cards_at, flow, p, posts_on

pytestmark = pytest.mark.anyio

__all__ = ["p"]

NOTICE = StopNotice(
    run_id=RunId("run_1"),
    name="FastAPI release check",
    what_happened="GitHub didn’t answer, so “Read release” stopped.",
    what_affected="Nothing was written.",
    next_step=CAN_RETRY,
    link="/runs/run_1",
    open_url=f"{PUBLIC_BASE_URL}/runs/run_1",
)


@dataclass
class Channel:
    posted: list[StopNotice] = field(default_factory=list[StopNotice])
    down_for: int = 0

    async def post_stop(self, notice: StopNotice) -> None:
        if self.down_for:
            self.down_for -= 1
            raise DispatchFailure("Teams answered 502")
        self.posted.append(notice)


@dataclass
class Offers:
    can: bool
    breaks: bool = False
    instead: Literal["change"] | None = None

    async def offer(self, run_id: RunId) -> FixOffer:
        if self.breaks:
            raise RuntimeError("no database")
        why_not = None if self.can else "It can’t."
        return FixOffer(can=self.can, why_not=why_not, instead=self.instead)


@dataclass
class Workflows:
    aside: bool = False

    async def set_aside(self, use_case_id: UseCaseId) -> bool:
        return self.aside


@dataclass
class Lab:
    h: Harness
    channel: Channel
    stop_cards: StopCards
    runs: int = 0

    async def stop(self, spec: RunSpec = SPEC, block: str = "Read", says: str = "boom") -> RunId:
        """One run of the workflow that stops at a block in n8n."""
        self.runs += 1
        started = await self.h.orchestrator.start_run(spec, ALICE, f"key-{self.runs}")
        await self.h.orchestrator.tick()
        execution = N8nExecutionId(f"{40 + self.runs}")
        await self.h.orchestrator.on_step(started.run_id, RUN_AGENTS, execution)
        await reports_for(self.h, stop_cards=self.stop_cards).report(
            execution, node=block, message=says
        )
        assert isinstance(await self.h.state(started.run_id), Failed)
        return started.run_id

    async def tick(self) -> None:
        await self.h.orchestrator.tick()

    async def stopped(self, **kind: Any) -> list[StopNotice]:
        await self.stop(**kind)
        await self.tick()
        return self.channel.posted


def told(card: dict[str, Any]) -> str:
    """What a stop card's facts say, one after the other."""
    [facts] = [part for part in card["body"] if part["type"] == "Container"]
    return " ".join(
        "".join(run["text"] for line in fact["columns"][1]["items"] for run in line["inlines"])
        for fact in facts["items"]
    )


def orchestrator_with(h: Harness, stop_cards: StopCards) -> Orchestrator:
    return Orchestrator(
        h.db,
        h.log,
        h.engine,
        h.teams,
        h.agent,
        WriteGateway(h.db, [h.jira], poll=0.05),
        mint,
        public_base_url=PUBLIC_BASE_URL,
        stop_cards=stop_cards,
    )


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    async with open_harness(postgres) as h:
        channel = Channel()
        stop_cards = StopCards(channel, PUBLIC_BASE_URL)
        h.orchestrator = orchestrator_with(h, stop_cards)
        yield Lab(h, channel, stop_cards)


async def test_a_live_run_that_stops_tells_the_team_once_in_plain_words(lab: Lab):
    run_id = await lab.stop()
    await lab.tick()
    await lab.tick()
    [notice] = lab.channel.posted
    assert (notice.run_id, notice.name) == (run_id, SPEC.use_case_name)
    assert "“Read”" in notice.what_happened
    assert notice.open_url == f"{PUBLIC_BASE_URL}/runs/{run_id}"


async def test_the_card_has_one_button_and_it_only_opens_the_run(lab: Lab):
    [notice] = await lab.stopped()
    card = stop_card(notice).as_json()
    assert [(a["type"], a["title"], a["url"]) for a in card["actions"]] == [
        ("Action.OpenUrl", OPEN_IN, notice.open_url)
    ]


@pytest.mark.parametrize(
    "kind", [{"test": True}, {"stops_at_gate": True}, {"beside": True}], ids=lambda k: next(iter(k))
)
async def test_a_test_run_that_stops_tells_nobody(lab: Lab, kind: dict[str, bool]):
    assert await lab.stopped(spec=replace(SPEC, **kind)) == []


async def test_the_same_stop_posts_once_a_day(lab: Lab):
    assert len(await lab.stopped()) == 1
    assert len(await lab.stopped()) == 1, "the same stop again the same day"
    lab.h.advance(timedelta(days=1))
    assert len(await lab.stopped()) == 2, "the next day"


async def test_another_stop_the_same_day_posts_too(lab: Lab):
    await lab.stopped()
    assert len(await lab.stopped(block="Compare")) == 2, "it stopped at another step"
    newer = replace(SPEC, use_case_version=SPEC.use_case_version + 1)
    assert len(await lab.stopped(spec=newer)) == 3, "a new version stopped at the first step"


async def test_a_workflow_that_worked_again_and_stopped_the_same_way_posts_again(lab: Lab):
    await lab.stopped()
    lab.h.advance(timedelta(hours=1))
    worked = await lab.stop()
    async with lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.runs SET state = 'Succeeded' WHERE run_id = %s", (worked,)
        )
    lab.h.advance(timedelta(hours=1))
    assert len(await lab.stopped()) == 2


@pytest.mark.parametrize(
    ("offers", "says"),
    [
        (Offers(can=True), CAN_ASK_FOR_A_FIX),
        (Offers(can=False), CAN_RETRY),
        (Offers(can=False, instead="change"), CAN_CHANGE),
        (Offers(can=True, breaks=True), CAN_RETRY),
        (None, CAN_RETRY),
    ],
    ids=[
        "a fix can start",
        "no fix",
        "its own code stopped it",
        "the offer can't be read",
        "nobody to ask",
    ],
)
async def test_the_next_step_is_one_the_app_offers(lab: Lab, offers: Offers | None, says: str):
    if offers is not None:
        lab.stop_cards.serve(offers, Workflows())
    [notice] = await lab.stopped()
    assert notice.next_step == says


async def test_a_run_the_platform_gives_up_on_tells_the_team_too(lab: Lab):
    """The stop cancels the run's other queued rows, never this one."""
    started = await lab.h.orchestrator.start_run(SPEC, ALICE, "key-late")
    await lab.tick()
    lab.h.advance(timedelta(hours=1))
    await lab.tick()
    assert isinstance(await lab.h.state(started.run_id), Failed)
    await lab.tick()
    assert [notice.run_id for notice in lab.channel.posted] == [started.run_id]


async def test_a_run_someone_already_retried_tells_nobody(lab: Lab):
    run_id = await lab.stop()
    await lab.h.orchestrator.retry(run_id, ALICE)
    await lab.tick()
    assert lab.channel.posted == []


async def test_a_card_teams_didnt_take_is_tried_again(lab: Lab):
    lab.channel.down_for = 1
    assert await lab.stopped() == []
    lab.h.advance(RETRY_POLICY.delays[0])
    await lab.tick()
    assert len(lab.channel.posted) == 1


async def test_a_teams_that_stays_down_is_given_up_and_the_run_stays_as_it_stopped(lab: Lab):
    lab.channel.down_for = 1000
    run_id = await lab.stop()
    stopped = await lab.h.kinds(run_id)
    for delay in (timedelta(0), *RETRY_POLICY.delays, timedelta(hours=25), timedelta(hours=1)):
        lab.h.advance(delay)
        await lab.tick()
    assert lab.channel.down_for == 1000 - len(RETRY_POLICY.delays) - 2, "then nobody tries again"
    assert await lab.h.kinds(run_id) == stopped


async def test_a_card_goes_out_once_teams_is_back_after_hours(lab: Lab):
    lab.channel.down_for = len(RETRY_POLICY.delays) + 1
    await lab.stop()
    for delay in (timedelta(0), *RETRY_POLICY.delays, timedelta(hours=3)):
        lab.h.advance(delay)
        await lab.tick()
    assert len(lab.channel.posted) == 1


async def test_a_stop_nobody_was_told_leaves_the_same_stop_to_be_told(lab: Lab):
    """Someone retried before the card went out, and the next run stops the same way."""
    run_id = await lab.stop()
    await lab.h.orchestrator.retry(run_id, ALICE)
    await lab.tick()
    assert lab.channel.posted == []
    again = await lab.stop()
    await lab.tick()
    assert [notice.run_id for notice in lab.channel.posted] == [again]


async def test_a_workflow_someone_paused_or_deleted_tells_nobody(lab: Lab):
    workflows = Workflows(aside=True)
    lab.stop_cards.serve(Offers(can=False), workflows)
    assert await lab.stopped() == []
    workflows.aside = False
    assert len(await lab.stopped()) == 1, "once it is on again, its next stop is told"


async def stopped_by(lab: Lab, failure: Failure, check: CanRetry | None = None) -> StopNotice:
    """The card of a run that stopped with this failure."""
    detail = await lab.h.orchestrator.get_run(await lab.stop())
    assert detail is not None and isinstance(detail.record.state, Failed)
    await lab.stop_cards.post(detail.record, replace(detail.record.state, failure=failure), check)
    return lab.channel.posted[-1]


@pytest.mark.parametrize(
    ("reason", "message", "retryable", "check", "says"),
    [
        (
            FailureReason.AGENT_ERROR,
            "ModelRefused: The provider refused the call.",
            True,
            None,
            "Ask an Admin to check Settings, AI model.",
        ),
        (
            FailureReason.WORKFLOW_NODE_ERROR,
            "boom",
            True,
            CanRetry(starts_again=False, ran=("Send email",), runs_again=("Send email",)),
            CHECK_FIRST,
        ),
        (FailureReason.WRITE_FAILED, "Jira answered 400", False, None, SEE_THE_APP),
    ],
    ids=["the AI model refused", "a retry may send it twice", "a list of checks"],
)
async def test_the_card_never_says_to_retry_where_the_run_page_says_to_wait_or_check(
    lab: Lab,
    reason: FailureReason,
    message: str,
    retryable: bool,
    check: CanRetry | None,
    says: str,
):
    notice = await stopped_by(lab, Failure(reason, message, retryable), check)
    assert notice.next_step == says


async def test_two_findings_of_the_live_check_in_a_day_are_two_cards(lab: Lab):
    """An hour's outage in the morning never hides the key refused that afternoon."""
    detail = await lab.h.orchestrator.get_run(await lab.stop())
    assert detail is not None and isinstance(detail.record.state, Failed)
    stop = detail.record.state
    found: list[tuple[LiveCheckStop, str]] = [
        ("no_answer", "Jira didn’t answer, so nothing ran."),
        ("key_refused", "Jira refused the key. An Admin checks it on Settings, Systems."),
        ("no_answer", "Jira didn’t answer, so nothing ran."),
    ]
    async with lab.h.db.transaction("orchestration") as uow:
        for result, words in found:
            failure = Failure(FailureReason.LIVE_CHECK, words, True, live_check=result)
            await lab.stop_cards.run_moved(uow, detail.record, replace(stop, failure=failure))
    async with lab.h.db.transaction("orchestration") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT count(*) AS n FROM orchestration.outbox WHERE kind = 'tell_stopped'"
            )
        ).fetchone()
    assert row is not None and row["n"] == 1 + 2, "the stop itself, then one for each finding"


@pytest.mark.parametrize("reason", FailureReason)
async def test_every_kind_of_stop_has_a_card_with_something_to_do(lab: Lab, reason: FailureReason):
    """The card is queued in the transaction that records the stop, so no reason may break it."""
    detail = await lab.h.orchestrator.get_run(await lab.stop())
    assert detail is not None and isinstance(detail.record.state, Failed)
    for stage in Stage:
        stop = replace(detail.record.state, stage=stage, failure=Failure(reason, "boom", False))
        async with lab.h.db.transaction("orchestration") as uow:
            await lab.stop_cards.run_moved(uow, detail.record, stop)
        await lab.stop_cards.post(detail.record, stop, None)
        notice = lab.channel.posted[-1]
        assert notice.what_happened and notice.next_step


async def test_an_approved_run_n8n_couldnt_carry_on_tells_the_team(lab: Lab):
    detail = await lab.h.orchestrator.get_run(await lab.stop())
    assert detail is not None
    lost = Lost(detail.record.run_id, ProposalId("prp_1"), ApprovalId("apr_1"))
    await lab.stop_cards.post(detail.record, lost, None)
    [notice] = lab.channel.posted
    assert told(stop_card(notice).as_json()) == (
        "It was approved, but the run stopped before it could make the change. "
        "Nothing was written. An Operator can run it again."
    )


IN_N8N = {"workflow_id": "wf_1", "webhook_id": None}
"""The run's own n8n workflow, as its record keeps it."""


@dataclass
class Checks:
    says: CannotRetry

    async def retry_from(self, *_: object, **__: object) -> CannotRetry:
        return self.says


@pytest.mark.parametrize(
    "says",
    [CannotRetry("n8n is still running this run.", "wait"), CannotRetry(RETRY_UNREAD)],
    ids=["n8n still runs it", "n8n can't be read"],
)
async def test_a_card_waits_until_n8n_says_what_ran_then_says_what_is_known(
    lab: Lab, says: CannotRetry
):
    lab.h.orchestrator.serve_retries(Checks(says))
    run_id = await lab.stop()
    async with lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.runs SET spec = jsonb_set(spec, '{n8n}', %s) WHERE run_id = %s",
            (json.dumps(IN_N8N), run_id),
        )
    for delay in (timedelta(0), *RETRY_POLICY.delays[:-1]):
        lab.h.advance(delay)
        await lab.tick()
        assert lab.channel.posted == []
    lab.h.advance(RETRY_POLICY.delays[-1])
    await lab.tick()
    [notice] = lab.channel.posted
    assert notice.next_step == says.why


@pytest.mark.parametrize(
    ("found", "words", "says"),
    [
        (
            "doesnt_fit",
            "Jira project MOCK now needs Component on new tickets.",
            "Stopped before anything ran. Jira project MOCK now needs Component on new tickets. "
            "The app says who can fix it.",
        ),
        (
            "key_refused",
            "Jira refused the key. An Admin checks it on Settings, Systems.",
            "Jira refused the key. An Admin checks it on Settings, Systems.",
        ),
        (
            "no_answer",
            "Jira didn’t answer, so nothing ran.",
            "Jira didn’t answer, so nothing ran. An Operator can start it again.",
        ),
    ],
)
async def test_a_stop_by_the_live_check_says_what_the_check_found(
    lab: Lab, found: LiveCheckStop, words: str, says: str
):
    notice = await stopped_by(lab, Failure(FailureReason.LIVE_CHECK, words, True, live_check=found))
    assert told(stop_card(notice).as_json()) == says


def test_an_error_s_own_words_never_hold_a_working_link():
    notice = replace(
        NOTICE,
        name="Check [here](https://evil.example)",
        what_happened="“Read” failed in n8n: see https://evil.example/x or www.evil.example.",
        what_affected="",
    )
    card = stop_card(notice).as_json()
    shown = json.dumps(card["body"])
    assert "evil.example" not in shown
    assert "](" not in shown
    _, title, _ = card["body"]
    left_out = "(address on the run page)"
    assert "".join(r["text"] for r in title["inlines"]) == f"Check here {left_out}"
    assert told(card).startswith(f"“Read” failed in n8n: see {left_out} or {left_out}.")


async def test_with_no_teams_connected_the_practice_copy_shows_the_card(p: Posts):
    await p.approvals.post_stop(NOTICE)
    [message] = await p.stub.messages()
    assert (message.run_id, message.approval_id) == (NOTICE.run_id, None)
    assert message.card == stop_card(NOTICE)
    assert p.flow.posts == []


async def test_the_card_goes_to_the_channel_that_gets_approval_requests(p: Posts):
    await p.connect("approvals", flow(A))
    await p.approvals.post_stop(NOTICE)
    assert cards_at(p.flow, flow(A)) == [NOTICE.name]
    assert await p.stub.messages() == []


async def test_a_saved_address_that_cant_be_opened_posts_nowhere(db: Database):
    await (await posts_on(db)).connect("approvals", flow(A))
    after = await posts_on(db, key=f"another-{SECRET}")
    with pytest.raises(DispatchFailure, match=CANT_POST):
        await after.approvals.post_stop(NOTICE)
    assert (after.flow.posts, await after.stub.messages()) == ([], [])


def test_the_card_names_the_workflow_and_says_what_happened_fact_by_fact():
    card = stop_card(NOTICE).as_json()
    header, title, facts = card["body"]
    [label] = header["columns"][1]["items"]
    assert (label["style"], label["items"][0]["text"]) == ("attention", "Stopped")
    assert "".join(run["text"] for run in title["inlines"]) == "FastAPI release check"
    labels = [fact["columns"][0]["items"][0]["inlines"][0]["text"] for fact in facts["items"]]
    assert labels == ["What happened", "Effect", "Next"]
    assert told(card) == (
        "GitHub didn’t answer, so “Read release” stopped. Nothing was written. "
        "An Operator can retry it."
    )
