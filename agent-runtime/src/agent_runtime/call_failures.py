"""Which kind of failure a model call met, said the same way in the log and on the metrics page.

A timeout used to show only as `OpenAITimeoutError`, which the client raises alike for a
connection nobody accepted and for an answer that never came. The kind is worked out from the
error's type, its HTTP status and the errors it was raised from, never from the provider's
words, which can quote the key or the prompt. So the log line and the metric say only these
words, a status number and the error's type.

`noting` keeps the kinds the calls of one Planner turn met, so the answer route can count an
offline answer under the kind that ended it, from whichever thread made the call."""

import ssl
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final, Literal, get_args

import anthropic
import httpx
import httpx2
import openai

from agent_runtime.addresses import AddressRefusedError

type CallFailure = Literal[
    "connect_timeout",
    "read_timeout",
    "other_timeout",
    "connect_failed",
    "connection_dropped",
    "address_refused",
    "gateway_timeout",
    "rate_limited",
    "gateway_refused",
    "provider_error",
    "unusable_answer",
    "turn_limit",
    "ours",
]
"""- connect_timeout: no connection was made in time, as when a proxy or the gateway never
  accepts it.
- read_timeout: connected and asked, but the answer, or its next piece, didn't come in time. A
  model that is still writing a long answer looks like this.
- other_timeout: the request couldn't be sent in time, or no pooled connection came free.
- connect_failed: the connection was refused, or the name or the certificate didn't check out.
- connection_dropped: the other end closed the connection before a whole answer.
- address_refused: our own address guard refused the address (ADR 0022).
- gateway_timeout: the gateway answered 504 or 408, as it does when the model behind it is slow.
- rate_limited: 429.
- gateway_refused: any other 4xx, as a refused key or a model it doesn't offer.
- provider_error: a 5xx other than 504.
- unusable_answer: answered, but not in the shape asked for.
- turn_limit: the Planner's turn had too little time left to make the call (`turn_time`).
- ours: anything else, which is our own code's."""

CALL_FAILURES: Final[tuple[CallFailure, ...]] = get_args(CallFailure.__value__)

CONNECT_TIMEOUTS: Final = (httpx.ConnectTimeout, httpx2.ConnectTimeout)
READ_TIMEOUTS: Final = (httpx.ReadTimeout, httpx2.ReadTimeout)
TIMEOUTS: Final = (httpx.TimeoutException, httpx2.TimeoutException)
CONNECT_ERRORS: Final = (httpx.ConnectError, httpx2.ConnectError, ssl.SSLError)
DROPPED: Final = (
    httpx.RemoteProtocolError,
    httpx2.RemoteProtocolError,
    httpx.ReadError,
    httpx2.ReadError,
    httpx.WriteError,
    httpx2.WriteError,
)
CLIENT_TIMEOUTS: Final = (openai.APITimeoutError, anthropic.APITimeoutError)
CLIENT_CONNECTIONS: Final = (openai.APIConnectionError, anthropic.APIConnectionError)


class TurnTimeout(Exception):
    """The Planner's turn had too little time left for another model call. The name holds
    `Timeout`, so `problem_for` says too_slow, as for any slow call."""


def _chain(error: BaseException) -> Generator[BaseException]:
    """The error and the errors it was raised from, as the clients wrap what the transport
    raised: LangChain's error, the client's own, then httpx's."""
    seen: BaseException | None = error
    for _ in range(10):
        if seen is None:
            return
        yield seen
        seen = seen.__cause__ or seen.__context__


def status_of(error: BaseException) -> int | None:
    status: object = getattr(error, "status_code", None)
    return status if isinstance(status, int) else None


def failure_of(error: BaseException) -> CallFailure:
    """The kind of failure `error` says a model call met."""
    status = status_of(error)
    if status is not None:
        return failure_of_status(status)
    for cause in _chain(error):
        found = _of_cause(cause)
        if found is not None:
            return found
    if isinstance(error, CLIENT_TIMEOUTS):
        return "other_timeout"
    if isinstance(error, CLIENT_CONNECTIONS):
        return "connection_dropped"
    return "ours"


def _of_cause(cause: BaseException) -> CallFailure | None:
    if isinstance(cause, TurnTimeout):
        return "turn_limit"
    if isinstance(cause, AddressRefusedError):
        return "address_refused"
    if isinstance(cause, CONNECT_TIMEOUTS):
        return "connect_timeout"
    if isinstance(cause, READ_TIMEOUTS):
        return "read_timeout"
    if isinstance(cause, TIMEOUTS):
        return "other_timeout"
    if isinstance(cause, CONNECT_ERRORS):
        return "connect_failed"
    if isinstance(cause, DROPPED):
        return "connection_dropped"
    return None


def failure_of_status(status: int) -> CallFailure:
    """The kind of failure an HTTP status from the gateway says."""
    if status in (408, 504):
        return "gateway_timeout"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "provider_error"
    return "gateway_refused"


def described(error: BaseException) -> str:
    """The kind, the error's type and its status, as "read_timeout (OpenAITimeoutError)" or
    "gateway_timeout (OpenAIAPIError, status 504)". Never the error's own words."""
    status = status_of(error)
    said = type(error).__name__ + ("" if status is None else f", status {status}")
    return f"{failure_of(error)} ({said})"


class Failures:
    """The kind of failure each model call of one turn met, with the call's name, in order."""

    def __init__(self) -> None:
        self.met: list[tuple[str, CallFailure]] = []

    def last_of(self, call: str) -> CallFailure | None:
        return next((kind for name, kind in reversed(self.met) if name == call), None)


_NOW: ContextVar[Failures | None] = ContextVar("call_failures", default=None)


@contextmanager
def noting() -> Generator[Failures]:
    """Keeps the failures of every call made in this context, and in the threads it hands its
    context to, as the AI-led Planner's reading does."""
    failures = Failures()
    token = _NOW.set(failures)
    try:
        yield failures
    finally:
        _NOW.reset(token)


def note(call: str, kind: CallFailure) -> None:
    failures = _NOW.get()
    if failures is not None:
        failures.met.append((call, kind))
