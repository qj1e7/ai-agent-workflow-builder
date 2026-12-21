"""The time one Planner turn may spend on model calls, so the whole answer reaches platform-api
inside its own 35 second wait (its ANSWER_LIMIT_SECONDS, ADR 0047).

Each call has its own timeout: the reading 8 seconds or PLANNER_READ_TIMEOUT_SECONDS, the question
lane, the free reply and the verifier 8 each, the AI-led turn 10. In rules mode they run one
after the other, and the reading may be asked twice (`ask_model`'s retry_once), so the sum of the
timeouts can pass 35 seconds. Past it platform-api shows the offline answer while the runtime
goes on calling the model for an answer nobody reads.

So every call of the turn waits at most for what is left of `TURN_LIMIT_SECONDS`, and a call with
less than `LEAST_CALL_SECONDS` left is not made. It fails as a too-slow call does, into the
fallback each part already has: the question lane's fixed answer, the fixed reply in place of the
free reply, and the free reply is never shown without its verifier."""

import logging
import threading
import time
from collections.abc import Callable
from typing import Final

from langchain_core.language_models import BaseChatModel

from agent_runtime.call_failures import TurnTimeout
from agent_runtime.summary import ChatFor

log = logging.getLogger(__name__)

TURN_LIMIT_SECONDS: Final = 32.0
"""platform-api's 35 seconds, less the time around the model calls. On 20 December two typed
turns took 12.76 and 13.21 seconds end to end and ended in a 12 second reading's timeout, so 0.76
and 1.21 seconds went to the rest: the trip, platform-api's read of the person's facts and the
runtime's own work. 3 seconds leave room for twice that."""
LEAST_CALL_SECONDS: Final = 1.0
"""Less than this is too short for any of the Planner's calls to be answered, and the same as
the shortest reading PLANNER_READ_TIMEOUT_SECONDS allows."""


class TurnClock:
    """One turn's time. `bound` gives each model call what is left of it."""

    def __init__(
        self, limit: float = TURN_LIMIT_SECONDS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock = clock
        self._started = clock()
        self._ends_at = self._started + limit
        self._calls = 0
        self._lock = threading.Lock()

    @property
    def calls(self) -> int:
        """The model calls the turn made, as many as `bound` built a model for."""
        return self._calls

    def elapsed(self) -> float:
        return self._clock() - self._started

    def bound(self, chat_for: ChatFor) -> ChatFor:
        def build(timeout: float) -> BaseChatModel:
            left = self._ends_at - self._clock()
            if left < LEAST_CALL_SECONDS:
                log.warning("Planner turn: %.1f s left, too little for another model call", left)
                raise TurnTimeout(f"{left:.1f} s left of the turn")
            if left < timeout:
                log.info("Planner turn: a model call gets %.1f s of its %g s", left, timeout)
            with self._lock:
                self._calls += 1
            return chat_for(min(timeout, left))

        return build
