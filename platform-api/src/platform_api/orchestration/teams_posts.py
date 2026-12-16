"""The senders that post to Teams, each reading Settings, Teams posts when it posts or draws, so a
save needs no restart (ADR 0063, section 5 and Consequences). Every post goes through
`FlowPoster`, so no address reaches a log, an error or a redirect.

A channel is known by its flow's mark, not its full address, so a renewal of the same flow keeps
outcomes going, and a card posted to another flow gets no outcome in the new one (section 6)."""

import logging
from dataclasses import dataclass
from typing import Final

from platform_api.db import Database
from platform_api.orchestration.dispatch import (
    PRACTICE,
    ApprovalNotice,
    ApprovalOutcome,
    DispatchFailure,
    Identity,
    MessageRef,
    SetUpNotice,
    StopNotice,
    identity_of,
)
from platform_api.orchestration.team_request_card import RequestNotice, TeamsPost, request_card
from platform_api.orchestration.teams import (
    AdaptiveCard,
    TeamsStub,
    approval_card,
    deploy_card,
    outcome_card,
    stop_card,
    webhook_message,
)
from platform_api.orchestration.teams_flows import FlowMark, mark_of
from platform_api.orchestration.teams_setup import (
    Connected,
    FlowDidNotAnswer,
    FlowPoster,
    NotConnected,
    Posting,
    TeamsNow,
    TeamsSetup,
)
from platform_api.orchestration.tell import (
    NotConfirmed,
    TellMessage,
    TellOutlet,
    TellPractice,
    TellSetup,
)
from platform_api.shared import RunId

log = logging.getLogger(__name__)

NOT_OPENED: Final = Identity("teams_workflows:not_opened")
"""A saved address the platform can't open, or on a host no longer listed. Nothing posts there,
and no outcome goes to it."""
CANT_POST: Final = "the saved address can’t be used, so an Operator must paste it again"


def flow_identity(flow: FlowMark) -> Identity:
    return Identity(f"teams_workflows:{flow.mark}")


def in_practice(posting: Posting) -> bool:
    """Nothing connected and nothing saved that can't be used: the practice copy takes it, as
    today. A saved address that can't be opened counts as not connected, and never sends to the
    practice copy or the deploy's value instead (ADR 0063, section 7)."""
    return isinstance(posting, NotConnected) and posting.why == "none"


def tell_in_practice(now: TeamsNow) -> bool:
    """Whether a Tell's Teams post goes to the practice Teams copy, which the Teams panel shows:
    no Tell flow, and the practice copy takes approval cards too."""
    return in_practice(now.tell) and in_practice(now.approvals)


class TeamsApprovals:
    """Approval cards, deploy approval cards and stopped runs' cards: real Teams through the flow
    Settings names for approval requests, the practice copy while none is, and nowhere while a
    saved one can't be used."""

    def __init__(self, setup: TeamsSetup, practice: TeamsStub) -> None:
        self._setup = setup
        self._practice = practice

    async def _now(self) -> Posting:
        return (await self._setup.now()).approvals

    async def name_now(self) -> str:
        posting = await self._now()
        return posting.channel or self._practice.name

    async def identity_now(self) -> Identity:
        posting = await self._now()
        if isinstance(posting, Connected):
            return flow_identity(posting.flow)
        return PRACTICE if in_practice(posting) else NOT_OPENED

    async def announce(self, notice: ApprovalNotice) -> MessageRef:
        posting = await self._now()
        if not isinstance(posting, Connected):
            if in_practice(posting):
                return await self._practice.announce(notice)
            raise DispatchFailure(CANT_POST)
        await self._post(posting, approval_card(notice))
        return MessageRef(
            posting.channel or self._practice.name, notice.approval_id, flow_identity(posting.flow)
        )

    async def announce_set_up(self, notice: SetUpNotice) -> MessageRef:
        posting = await self._now()
        if not isinstance(posting, Connected):
            if in_practice(posting):
                return await self._practice.announce_set_up(notice)
            raise DispatchFailure(CANT_POST)
        await self._post(posting, deploy_card(notice))
        return MessageRef(
            posting.channel or self._practice.name, notice.approval_id, flow_identity(posting.flow)
        )

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None:
        """The outcome, only in the channel that had the request. The caller checks that first,
        and this holds it again, so an outcome never goes to another channel."""
        if ref.identity == PRACTICE:
            await self._practice.update(ref, outcome)
            return
        posting = await self._now()
        if not isinstance(posting, Connected) or flow_identity(posting.flow) != ref.identity:
            raise DispatchFailure("the channel that had the request isn’t the one in use")
        await self._post(posting, outcome_card(outcome))

    async def post_stop(self, notice: StopNotice) -> None:
        posting = await self._now()
        if isinstance(posting, Connected):
            await self._post(posting, stop_card(notice))
        elif in_practice(posting):
            await self._practice.post_stop(notice)
        else:
            raise DispatchFailure(CANT_POST)

    async def _post(self, on: Connected, card: AdaptiveCard) -> None:
        try:
            answer = await self._setup.poster.post(on.url, webhook_message(card))
        except FlowDidNotAnswer as error:
            raise DispatchFailure(f"Teams did not answer ({error})") from None
        if not 200 <= answer < 300:
            raise DispatchFailure(f"Teams answered {answer}")


class TeamsRequests:
    """New team request cards: at the team requests flow, else the approval requests one, else
    nowhere, and the request is kept either way (ADR 0038)."""

    def __init__(self, setup: TeamsSetup) -> None:
        self._setup = setup

    async def post(self, notice: RequestNotice) -> TeamsPost:
        posting = (await self._setup.now()).requests_go_to()
        if not isinstance(posting, Connected):
            return "no_channel"
        try:
            answer = await self._setup.poster.post(
                posting.url, webhook_message(request_card(notice))
            )
        except FlowDidNotAnswer as error:
            log.warning("A team request card was not posted (%s)", error)
            return "failed"
        if not 200 <= answer < 300:
            log.warning("A team request card was not posted (Teams answered %s)", answer)
            return "failed"
        return "posted"


class TellFlowPost:
    """The team's Tell flow, which posts the card and sends the email (D1), at the address
    Settings names for Tell posts."""

    def __init__(self, url: str, setup: TellSetup, poster: FlowPoster) -> None:
        self._url = url
        self._setup = setup
        self._poster = poster

    @property
    def setup(self) -> TellSetup:
        return self._setup

    @property
    def practice(self) -> bool:
        return False

    @property
    def in_teams_panel(self) -> bool:
        return False

    async def send(self, run_id: RunId, block: str, message: TellMessage) -> None:
        try:
            answer = await self._poster.post(self._url, message.body())
        except FlowDidNotAnswer as error:
            raise NotConfirmed(f"Teams didn’t answer ({error})") from None
        if not 200 <= answer < 300:
            raise NotConfirmed(f"Teams answered {answer}")


@dataclass(frozen=True)
class TellOutlets:
    """Where a Tell goes, read when it sends (ADR 0063, section 5): the Tell flow Settings names,
    or the practice copy, which the Teams panel shows only while it takes approval cards too. A
    saved flow that can't be used counts as not connected, and the panel never shows its Tells."""

    db: Database
    setup: TeamsSetup
    portal: str
    channel: str
    """The channel's name when nobody named one on Settings: TEAMS_CHANNEL."""

    async def now(self) -> TellOutlet:
        now = await self.setup.now()
        tell = now.tell
        told = TellSetup(tell.channel or self.channel, tell.email_to, self.portal)
        if isinstance(tell, Connected):
            return TellFlowPost(tell.url, told, self.setup.poster)
        return TellPractice(self.db, told, in_teams_panel=tell_in_practice(now))


@dataclass(frozen=True)
class PracticeShows:
    """Whether the practice Teams copy shows the practice Tell copy's notices: only while it takes
    approval cards too. Read when the Teams panel is drawn."""

    setup: TeamsSetup

    async def __call__(self) -> bool:
        return in_practice((await self.setup.now()).approvals)


async def upgrade(setup: TeamsSetup) -> None:
    """The first start after ADR 0063, made once (test 10). A channel was known by its whole
    address, and is known now by its flow's mark, so the approval cards already posted, their
    deploy approvals' and Teams health's results are carried over to it. The Tell flow the
    deploy's settings give is kept as the flow in use at the upgrade, beside each record that
    named its host. Records keep what they named, and nothing pauses."""
    db = setup.db
    async with db.transaction("orchestration") as uow:
        made = await (
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_upgrade (one, done_at) VALUES (true, %s)"
                " ON CONFLICT DO NOTHING RETURNING one",
                (uow.now,),
            )
        ).fetchone()
        if made is None:
            return
        if (approvals := setup.deploy.approvals) is not None:
            old = identity_of("teams_workflows", approvals)
            new = flow_identity(mark_of(approvals))
            await uow.conn.execute(
                "UPDATE orchestration.approval_messages SET identity = %s WHERE identity = %s",
                (new, old),
            )
            await uow.conn.execute(
                "UPDATE orchestration.setup_requests"
                " SET message = jsonb_set(message, '{identity}', to_jsonb(%s::text))"
                " WHERE message ->> 'identity' = %s",
                (new, old),
            )
            await uow.conn.execute(
                "UPDATE orchestration.connection_checks c SET identity = %s"
                " WHERE c.connection = 'teams' AND c.identity = %s AND NOT EXISTS ("
                " SELECT 1 FROM orchestration.connection_checks n"
                " WHERE n.connection = 'teams' AND n.identity = %s)",
                (new, old, new),
            )
        if (tell := setup.deploy.tell) is not None:
            flow = mark_of(tell)
            await uow.conn.execute(
                "INSERT INTO orchestration.tell_flows (mark, flow_end, connected_at, at_upgrade)"
                " VALUES (%s, %s, %s, true)",
                (flow.mark, flow.end, uow.now),
            )
    log.info("Teams posts moved to Settings: the cards posted before keep their outcomes")
    await setup.settle()
