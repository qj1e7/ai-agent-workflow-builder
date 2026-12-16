"""What the model calls of one request found, said in a header on the runtime's answer.

platform-api keeps it as the AI model's state, so Settings and the capability registry say when
the connected model refuses or fails every call, and say it works again once a call is answered.
It sees every call of the request through LangChain's callbacks, whichever part made it, the
summaries of a run that fall back to the built-in sentence included.

Only one of four plain words is said, or `failed` with the provider's status and the model's
name, never the provider's own words, which can quote the key.

It also tells the request's record when a call to the AI provider began, ended and failed, for the
metrics page (ADR 0073)."""

import re
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final, Literal
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult
from langchain_core.tracers.context import register_configure_hook

from agent_runtime.contract import ProblemReason
from agent_runtime.model_access import REFUSALS, problem_for
from agent_runtime.request_cause import this_request

MODEL_CALLS_HEADER: Final = "X-Model-Calls"
type CallsFound = Literal["answered", "key_refused", "out_of_credit", "unreachable"]
NOBODY_ANSWERED: Final[frozenset[ProblemReason]] = frozenset({"unreachable", "too_slow"})
MODEL_NAME: Final = re.compile(r"[A-Za-z0-9._:/@+-]{1,200}")
"""The model names the header may carry, so nothing else ever goes in it."""


@dataclass(frozen=True)
class CallsFailed:
    """A call the provider answered with an error status the runtime has no plain reason for, as
    a 400 for a request it calls invalid (#476), with the model it was made with. The drafter
    calls its own model with the saved key, so platform-api keeps it only for the saved model."""

    status: int
    model: str

    def __str__(self) -> str:
        return f"failed {self.status} {self.model}"


class CallsSeen(BaseCallbackHandler):
    """The model calls of one request: whether one was answered, refused, failed, or reached
    nobody."""

    def __init__(self) -> None:
        self.answered = False
        self.refused: ProblemReason | None = None
        self.failed: CallsFailed | None = None
        self.unreachable = False
        self._models: dict[UUID, str] = {}
        self._request = this_request()

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self._request.call_began()
        name = (metadata or {}).get("ls_model_name")
        if isinstance(name, str) and MODEL_NAME.fullmatch(name):
            self._models[run_id] = name

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        self._request.call_ended()
        self._models.pop(run_id, None)
        self.answered = True

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        self._request.call_ended()
        model = self._models.pop(run_id, None)
        if not isinstance(error, Exception):
            return
        reason = problem_for(error).reason
        status: object = getattr(error, "status_code", None)
        if isinstance(status, int):
            self._request.call_answered(status)
        elif reason in NOBODY_ANSWERED:
            self._request.call_failed()
        if reason in REFUSALS:
            self.refused = reason
        elif reason == "unreachable":
            self.unreachable = True
        elif reason == "failed" and isinstance(status, int) and 400 <= status <= 599 and model:
            self.failed = CallsFailed(status, model)

    def found(self) -> CallsFound | CallsFailed | None:
        """A refusal first, as the provider refuses the key or the account on every call until
        someone fixes it there. Then an answer, then a call the provider failed, then an address
        nobody answered at. None when the request made no model call, or only calls that say
        nothing about the connection, such as one too slow."""
        match self.refused:
            case "key_refused" | "out_of_credit" as reason:
                return reason
            case _:
                pass
        if self.answered:
            return "answered"
        if self.failed is not None:
            return self.failed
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
