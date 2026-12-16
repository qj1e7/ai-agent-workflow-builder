"""The card that tells the team's Teams channel a live workflow stopped (issue #516).

It only reports, so it needs no approval (the Tell rule, ADR 0026). It says what happened, what
changed and what can be done next, in the words the run page says, and has one button, which opens
that run in the app. Teams doesn't tell the platform who pressed a button in a channel, so nothing
acts from the card: the app signs the person in and checks their role first.

The same stop posts once a day until the workflow works again, so a workflow that runs every few
minutes never fills the channel."""

import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Final, Protocol
from zoneinfo import ZoneInfo

from platform_api.db import UnitOfWork
from platform_api.monitoring import CannotRetry, RetryCheck, answers, explain_failure
from platform_api.orchestration.dispatch import StopNotice
from platform_api.orchestration.runs import Failed, RunState, failed_data
from platform_api.orchestration.store import TELL_STOPPED, RunRecord, Store
from platform_api.shared import TEAM_TIME_ZONE, RunId
from platform_api.wire import FixOffer, LiveCheckStop

log = logging.getLogger(__name__)

CAN_ASK_FOR_A_FIX: Final = "An Operator can ask for a fix."
CAN_CHANGE: Final = "An Operator can change it in the app."
CAN_RETRY: Final = "An Operator can retry it."
LIVE_CHECK_NEXT: Final[Mapping[LiveCheckStop, str]] = {
    "doesnt_fit": "The app says who can fix it.",
    "key_refused": "",
    "no_answer": "An Operator can start it again.",
}
"""What to do after a live check's stop (ADR 0067). A refused key's own words say who checks it."""


class StopChannel(Protocol):
    async def post_stop(self, notice: StopNotice) -> None:
        """Raises DispatchFailure when Teams didn't take it."""
        ...


class FixOffers(Protocol):
    async def offer(self, run_id: RunId) -> FixOffer: ...


class StopCards:
    """Queues a stopped run's card in the transaction that records the stop, and posts it."""

    def __init__(
        self,
        channel: StopChannel,
        public_base_url: str,
        *,
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
    ) -> None:
        self._channel = channel
        self._public_base_url = public_base_url
        self._time_zone = time_zone
        self._store = Store()
        self._fixes: FixOffers | None = None

    def serve_fixes(self, fixes: FixOffers) -> None:
        """Who says whether Fix it for me could start. Until it is served, no card offers one."""
        self._fixes = fixes

    async def run_moved(self, uow: UnitOfWork, record: RunRecord, after: RunState) -> None:
        """A test run's stop isn't the workflow's, and the person who started it is watching."""
        spec = record.spec
        if not isinstance(after, Failed) or spec.test or spec.stops_at_gate or spec.beside:
            return
        worked = await self._store.last_finished_start(uow, spec.use_case_id, record.run_id)
        key = _once_a_day(record, after, worked, uow.now.astimezone(self._time_zone))
        await self._store.enqueue(uow, record.run_id, TELL_STOPPED, {}, uow.now, once_as=key)

    async def post(self, record: RunRecord, stop: Failed, check: RetryCheck | None) -> None:
        await self._channel.post_stop(await self._notice(record, stop, check))

    async def _notice(
        self, record: RunRecord, stop: Failed, check: RetryCheck | None
    ) -> StopNotice:
        what_happened, what_affected, next_step = await self._said(record, stop, check)
        link = f"/runs/{record.run_id}"
        return StopNotice(
            run_id=record.run_id,
            name=record.spec.use_case_name,
            what_happened=what_happened,
            what_affected=what_affected,
            next_step=next_step,
            link=link,
            open_url=f"{self._public_base_url}{link}",
        )

    async def _said(
        self, record: RunRecord, stop: Failed, check: RetryCheck | None
    ) -> tuple[str, str, str]:
        """What happened, what it changed and what to do next, as the run page says them."""
        found = stop.failure.live_check
        if found is not None:
            before = "Stopped before anything ran. " if found == "doesnt_fit" else ""
            return f"{before}{stop.failure.message}", "", LIVE_CHECK_NEXT[found]
        failure = failed_data(stop.stage, stop.failure, stop.resume)
        page = answers(failure, record.updated_at.astimezone(self._time_zone), check)
        offer = await self._offer(record.run_id)
        if offer is not None and offer.can:
            next_step = CAN_ASK_FOR_A_FIX
        elif offer is not None and offer.instead == "change":
            next_step = CAN_CHANGE
        elif page.retry.possible:
            next_step = CAN_RETRY
        else:
            next_step = explain_failure(failure, check).suggestion
        return page.what_happened, page.what_affected, next_step

    async def _offer(self, run_id: RunId) -> FixOffer | None:
        if self._fixes is None:
            return None
        try:
            return await self._fixes.offer(run_id)
        except Exception:
            log.warning("a stopped run's card offers no fix for %s", run_id, exc_info=True)
            return None


def still_running(check: RetryCheck | None) -> bool:
    """n8n hasn't ended the run yet, so nobody can say what ran or what helps."""
    return isinstance(check, CannotRetry) and check.next == "wait"


def _once_a_day(record: RunRecord, stop: Failed, worked: datetime | None, now: datetime) -> str:
    """The same stop: the same version, place and reason, since the workflow last worked."""
    same = [
        record.spec.use_case_id,
        record.spec.use_case_version,
        stop.stage.value,
        stop.failure.reason.value,
        stop.failure.block,
        None if worked is None else worked.isoformat(),
        now.date().isoformat(),
    ]
    return f"{TELL_STOPPED}:{hashlib.sha256(json.dumps(same).encode()).hexdigest()}"


__all__ = [
    "CAN_ASK_FOR_A_FIX",
    "CAN_CHANGE",
    "CAN_RETRY",
    "FixOffers",
    "StopCards",
    "StopChannel",
    "still_running",
]
