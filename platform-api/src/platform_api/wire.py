from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Annotated, Any, Literal, NoReturn, cast

from fastapi import HTTPException
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)
from pydantic_core import PydanticCustomError

from platform_api.shared import UserId


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


NUL_MESSAGE = "This text holds a NUL character (\\u0000), which can’t be saved. Remove it."
BROKEN_TEXT_MESSAGE = (
    "This text holds half of a character pair (a lone \\ud800 to \\udfff escape), "
    "which can’t be saved. Remove it."
)


def holds_text(value: object, bad: Callable[[str], bool]) -> bool:
    """Whether any text in the value, a key included, is bad."""
    match value:
        case str():
            return bad(value)
        case BaseModel():
            return any(holds_text(v, bad) for v in value.__dict__.values())
        case dict():
            entries = cast(dict[object, object], value)
            return any(holds_text(k, bad) or holds_text(v, bad) for k, v in entries.items())
        case list() | tuple():
            return any(holds_text(v, bad) for v in cast(Sequence[object], value))
        case _:
            return False


def _has_nul(text: str) -> bool:
    return "\x00" in text


def _breaks_utf8(text: str) -> bool:
    """A lone surrogate, such as one sent as the escape \\ud800, has no UTF-8 form."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def holds_nul(value: object) -> bool:
    return holds_text(value, _has_nul)


class WireIn(WireModel):
    """A request body. PostgreSQL text cannot hold a NUL byte or a lone surrogate, so any text
    that holds one is refused with a 422 naming its field, before it reaches a store."""

    @field_validator("*")
    @classmethod
    def _savable_text(cls, value: object) -> object:
        if holds_nul(value):
            raise PydanticCustomError("nul_character", NUL_MESSAGE)
        if holds_text(value, _breaks_utf8):
            raise PydanticCustomError("broken_character", BROKEN_TEXT_MESSAGE)
        return value


class ErrorBody(WireModel):
    detail: str


type Responses = dict[int | str, dict[str, Any]]


def error_response(description: str) -> dict[str, Any]:
    return {"model": ErrorBody, "description": description}


def not_implemented() -> NoReturn:
    raise HTTPException(status_code=501, detail="Not implemented yet")


type Leg = Literal["work", "act"]
type StepName = Literal["run_agents", "ask_approval", "write_action"]
type StepOutcome = Literal[
    "proposed",
    "nothing_to_write",
    "approval_opened",
    "written",
    "failed",
    "superseded",
    "refused",
    "replayed",
    "test_passed",
]
type RunState = Literal[
    "pending",
    "working",
    "proposed",
    "awaiting_approval",
    "acting",
    "succeeded",
    "rejected",
    "failed",
    "skipped",
    "expired",
    "lost",
]
type RunOutcome = Literal["written", "nothing_to_write", "test_passed", "may_have_changed"]
type FailureStage = Literal["pending", "working", "proposed", "acting"]
type FailureReason = Literal[
    "AgentError",
    "WorkflowNodeError",
    "TimedOut",
    "DispatchFailed",
    "WriteFailed",
    "WriteUnconfirmed",
    "SafetyDenied",
    "UnboundIntent",
    "OutOfOrderStep",
    "StoppedByUpdate",
    "LiveCheck",
]
type LiveCheckStop = Literal["doesnt_fit", "key_refused", "no_answer"]
"""Why the live check stopped a run at its start (ADR 0067, section 3): a write that doesn't fit,
a key the system refused, or a system that didn't answer. A check that broke on our side says
no_answer, as it ends by itself too."""
type OwnError = Literal["code", "setting"]
"""Where n8n says a failed block's own error is: in its code, or in one of its settings, an
expression in one included."""
type Trigger = Literal["person", "schedule"]
type ApprovalStepStatus = Literal[
    "waiting", "open", "approved", "declined", "expired", "cancelled", "closed"
]


DECLINE_REASON_MAX = 200

type DeclineReason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=DECLINE_REASON_MAX)
]
"""Why an Approver declined, such as "Wrong version". Optional, and only with a decline."""

QUESTION_MAX = 1000

type QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX)
]
"""A question on a request, or its answer. It is a message, and decides nothing."""


type TeamsPost = Literal["waiting", "sent", "failed", "unconfirmed"]


class ApproverRef(WireModel):
    """Someone a request was sent to: who, and their name on the People list. Two people may share
    a name, so only the id tells them apart."""

    id: UserId
    display: str


class ApprovalStepView(WireModel):
    index: int
    label: str
    status: ApprovalStepStatus
    decided_by: UserId | None = None
    decided_at: datetime | None = None
    reason: str | None = Field(
        default=None,
        description="Why the Approver declined this step, when they gave a reason. Null for "
        "any other step.",
    )
    post: TeamsPost = Field(
        default="waiting",
        description="Where the request's post to Teams stands: waiting, sent, unconfirmed, or "
        "failed after every try. Only a sent request names who it went to.",
    )
    sent_to: list[ApproverRef] = Field(
        default_factory=list[ApproverRef],
        description="Who may decide this step once the request is in Teams: the Approvers on "
        "the People list, minus the run's parties and whoever decided an earlier step. Empty "
        "unless the post is sent.",
    )
    sent_at: datetime | None = Field(
        default=None, description="When the request was posted to Teams. Null unless it was."
    )


REPO_PATTERN = r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$"


def _not_a_dot_segment(repo: str) -> str:
    if repo.split("/")[-1] in {".", ".."}:
        raise ValueError("repo must not be . or ..")
    return repo


type RepoName = Annotated[str, Field(pattern=REPO_PATTERN), AfterValidator(_not_a_dot_segment)]


class FixOffer(WireModel):
    """Whether Fix it for me could start on a stopped run now (ADR 0055, section 1), read only."""

    can: bool
    why_not: str | None = Field(
        description="Why a fix can't start now, in the words the start would refuse with. "
        "Null when it can."
    )
    instead: Literal["change"] | None = Field(
        default=None,
        description="The step the run offers in its place when the cause is one a fix can't "
        "change, such as a block's code: change it with Open in n8n, on the workflow's "
        "page. Null when a fix can start, or when nothing a person changes would let one.",
    )


# The package names the registries of ADR 0025 hold, kept the same as the agent runtime's.
MAVEN_COORDINATE_PATTERN = (
    r"^[A-Za-z0-9_-]{1,60}(?:\.[A-Za-z0-9_-]{1,60}){0,10}:[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$"
)
NPM_PACKAGE_PATTERN = r"^(?:@[a-z0-9~-][a-z0-9._~-]{0,100}/)?[a-z0-9~-][a-z0-9._~-]{0,113}$"

type MavenCoordinate = Annotated[str, Field(pattern=MAVEN_COORDINATE_PATTERN)]
type NpmPackage = Annotated[str, Field(pattern=NPM_PACKAGE_PATTERN)]
type SourceKind = Literal["github", "maven", "npm"]
type FoundBy = Literal["reviewed_list", "github_search"]
"""Where the runtime found a software's match: our reviewed list, or GitHub's public repository
search. A search match is only ever a choice for the person (ADR 0025)."""
type PackageKind = Literal["maven", "npm"]
