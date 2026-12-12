"""What the model calls of one request found, said in a header on the runtime's answer.

platform-api keeps it as the AI model's state, so Settings and the capability registry say when
the connected model refuses every call, and say it works again once a call is answered. It sees
every call of the request through LangChain's callbacks, whichever part made it, the summaries
of a run that fall back to the built-in sentence included.

Only one of four plain words is said, never the provider's own words, which can quote the key."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final, Literal
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult
from langchain_core.tracers.context import register_configure_hook

from agent_runtime.contract import ProblemReason
from agent_runtime.model_access import REFUSALS, problem_for

MODEL_CALLS_HEADER: Final = "X-Model-Calls"
type CallsFound = Literal["answered", "key_refused", "out_of_credit", "unreachable"]


class CallsSeen(BaseCallbackHandler):
    """The model calls of one request: whether one was answered, refused, or reached nobody."""

    def __init__(self) -> None:
        self.answered = False
        self.refused: ProblemReason | None = None
        self.unreachable = False

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        self.answered = True

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        if not isinstance(error, Exception):
            return
        reason = problem_for(error).reason
        if reason in REFUSALS:
            self.refused = reason
        elif reason == "unreachable":
            self.unreachable = True

    def found(self) -> CallsFound | None:
        """A refusal first, as the provider refuses the key or the account on every call until
        someone fixes it there. Then an answer, then an address nobody answered at. None when
        the request made no model call, or only calls that say nothing about the connection,
        such as one too slow or one the provider found too long."""
        match self.refused:
            case "key_refused" | "out_of_credit" as reason:
                return reason
            case _:
                pass
        if self.answered:
            return "answered"
        return "unreachable" if self.unreachable else None


_SEEN: ContextVar[CallsSeen | None] = ContextVar("model_calls_seen", default=None)
register_configure_hook(_SEEN, inheritable=True)


@contextmanager
def seen() -> Generator[CallsSeen]:
    """Watches every model call made in this context, and in the threads it hands its context
    to, until it ends."""
    calls = CallsSeen()
    token = _SEEN.set(calls)
    try:
        yield calls
    finally:
        _SEEN.reset(token)
