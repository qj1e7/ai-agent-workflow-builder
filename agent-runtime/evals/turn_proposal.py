"""An opt-in proposal for the original TaskRead. Only synthetic replays supply a trial."""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SkipValidation, ValidationError

from agent_runtime.contract import TaskField
from agent_runtime.intent import immediate_request
from agent_runtime.planner import visible_words
from agent_runtime.reading import FREQUENCY, LEAD_IN, REPEATS, SAID_LIMIT, TaskRead, negated

type Target = TaskField | Literal["booking_system"]
type Kind = Literal[
    "question", "one_time", "recurring", "edit", "correction", "cancellation", "missing_answer"
]


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Kind
    target: Target | None = None
    evidence: str = Field(min_length=1, max_length=SAID_LIMIT)


class TrialRead(TaskRead):
    # The tool describes the proposal, but only the ordinary reading may cause a retry.
    proposal: SkipValidation[Proposal | None] = Field(default=None, exclude=True, repr=False)


@dataclass(frozen=True)
class Observation:
    status: Literal["checked", "missing", "invalid"]
    kind: Kind | None = None
    target: Target | None = None


def _quoted(evidence: str, words: str) -> bool:
    if evidence != visible_words(evidence) or not re.search(r"[^\W_]", evidence):
        return False
    whole = re.compile(rf"(?<!\w)(?<!\w['’.-])(?<!\d:){re.escape(evidence)}(?!\w|['’.-]\w|:\d)")
    text = visible_words(words)
    match = whole.search(text)
    return bool(match and whole.search(words) and not LEAD_IN.search(text[: match.start()]))


@dataclass
class Trial:
    fields: tuple[Target, ...] = ()
    pending: Target | None = None
    observation: Observation | None = field(default=None, init=False)
    shape: type[TaskRead] = TrialRead
    fixed_fallback: bool = field(default=False, init=False)

    def system(self, prompt: str) -> str:
        if self.shape is TaskRead:
            return prompt
        return prompt + (
            "\n\nSeparately, propose the intent of this message in proposal. "
            "A question includes asking whether something is possible. Use one_time for an "
            "action requested once, recurring for a new repeating task, edit for a change "
            "or correction for replacing a mistaken detail. Use cancellation to drop a "
            "request and missing_answer only to answer the outstanding question. "
            "Copy exact whole words of this message into evidence. Give the target field "
            "only for edits, corrections and missing answers. Never propose approval. "
            "If ambiguous leave proposal null. Keep all other fields independent.\n"
            f"Current fields: {', '.join(self.fields) or 'none'}. "
            f"Outstanding question: {self.pending or 'none'}."
        )

    def observe(self, words: str, reading: TaskRead) -> None:
        raw = reading.proposal if isinstance(reading, TrialRead) else None
        if raw is None:
            self.observation = Observation("missing")
            return
        self.observation = Observation("invalid")
        try:
            proposal = Proposal.model_validate(raw)
        except ValidationError:
            return
        if _quoted(proposal.evidence, words) and self._fits(
            proposal, visible_words(words), TaskRead.model_validate(vars(reading))
        ):
            self.observation = Observation("checked", proposal.kind, proposal.target)

    def _fits(self, proposal: Proposal, words: str, reading: TaskRead) -> bool:
        target = proposal.target
        if proposal.kind in ("edit", "correction"):
            return target in self.fields
        if proposal.kind == "missing_answer":
            return (
                target is not None
                and target == self.pending
                and not negated(words.replace("’", "'"))
            )
        if proposal.kind == "one_time" and (REPEATS.search(words) or FREQUENCY.search(words)):
            return False
        if proposal.kind == "recurring" and immediate_request(reading, words):
            return False
        if proposal.kind == "cancellation" and not (self.fields or self.pending):
            return False
        return target is None
