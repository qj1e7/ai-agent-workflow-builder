"""The card that tells the team's Teams channel a live workflow stopped (issue #516)."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal

import pytest

from platform_api.db import Database
from platform_api.monitoring import CannotRetry
from platform_api.orchestration.dispatch import RETRY_POLICY, DispatchFailure, StopNotice
from platform_api.orchestration.runs import Failed, Failure, FailureReason
from platform_api.orchestration.service import Orchestrator
from platform_api.orchestration.spec import RunSpec
from platform_api.orchestration.stop_cards import (
    CAN_ASK_FOR_A_FIX,
    CAN_CHANGE,
    CAN_RETRY,
    StopCards,
)
from platform_api.orchestration.teams import OPEN_IN, stop_card
from platform_api.orchestration.write_actions import WriteGateway
from platform_api.shared import N8nExecutionId, RunId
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
        lab.stop_cards.serve_fixes(offers)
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
    lab.channel.down_for = RETRY_POLICY.tries
    run_id = await lab.stop()
    stopped = await lab.h.kinds(run_id)
    for delay in (timedelta(0), *RETRY_POLICY.delays, timedelta(hours=1)):
        lab.h.advance(delay)
        await lab.tick()
    assert (lab.channel.posted, lab.channel.down_for) == ([], 0)
    assert await lab.h.kinds(run_id) == stopped


IN_N8N = {"workflow_id": "wf_1", "webhook_id": None}
"""The run's own n8n workflow, as its record keeps it."""


class StillRunning:
    """n8n hasn't ended the run, so the retry check can't say what ran."""

    async def retry_from(self, *_: object, **__: object) -> CannotRetry:
        return CannotRetry("n8n is still running this run.", "wait")


async def test_a_card_waits_until_n8n_ended_the_run_and_its_last_try_goes_out_anyway(lab: Lab):
    lab.h.orchestrator.serve_retries(StillRunning())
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
    assert notice.next_step == "n8n is still running this run."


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
    run_id = await lab.stop()
    detail = await lab.h.orchestrator.get_run(run_id)
    assert detail is not None
    failure = Failure(FailureReason.LIVE_CHECK, words, True, live_check=found)
    assert isinstance(detail.record.state, Failed)
    await lab.stop_cards.post(detail.record, replace(detail.record.state, failure=failure), None)
    [notice] = lab.channel.posted
    said = stop_card(notice).as_json()["body"][1]
    assert "".join(run["text"] for run in said["inlines"]) == says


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


async def test_with_no_teams_connected_the_practice_copy_shows_the_card(p: Posts):
    await p.approvals.post_stop(NOTICE)
    [message] = await p.stub.messages()
    assert (message.run_id, message.approval_id) == (NOTICE.run_id, None)
    assert message.card == stop_card(NOTICE)
    assert p.flow.posts == []


async def test_the_card_goes_to_the_channel_that_gets_approval_requests(p: Posts):
    await p.connect("approvals", flow(A))
    await p.approvals.post_stop(NOTICE)
    assert cards_at(p.flow, flow(A)) == [f"{NOTICE.name} stopped"]
    assert await p.stub.messages() == []


async def test_a_saved_address_that_cant_be_opened_posts_nowhere(db: Database):
    await (await posts_on(db)).connect("approvals", flow(A))
    after = await posts_on(db, key=f"another-{SECRET}")
    with pytest.raises(DispatchFailure, match=CANT_POST):
        await after.approvals.post_stop(NOTICE)
    assert (after.flow.posts, await after.stub.messages()) == ([], [])


def test_the_card_reads_as_one_short_paragraph():
    title, said = stop_card(NOTICE).as_json()["body"]
    assert "".join(run["text"] for run in title["inlines"]) == "FastAPI release check stopped"
    assert "".join(run["text"] for run in said["inlines"]) == (
        "GitHub didn’t answer, so “Read release” stopped. Nothing was written. "
        "An Operator can retry it."
    )
