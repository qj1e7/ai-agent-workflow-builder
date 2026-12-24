"""The Planner's front door on Home (ADR 0037): one answer to what a person types or taps.

The runtime reads a typed request and the builder adds what only it knows: a workflow it
already has under that name, software already on the list, and which workflow a name means. An
intent chip never asks the model. When no model is connected, or it is slow or gives an answer
that cannot be used, the person gets the plain offline answer with the starter workflows, never
a guess. Nothing here writes, and the only change it makes is the one asked for alone: an
Operator's pause or resume of the one workflow its words name.
"""

import asyncio
import logging
import re
import secrets
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Final, Literal, Protocol, Self

from pydantic import ConfigDict, Field, StringConstraints, model_validator
from pydantic.config import JsonDict

from platform_api.builder import asks
from platform_api.builder.booking import answer_booking, bare_calendar
from platform_api.builder.discovery_store import DiscoveryConflict
from platform_api.builder.drafted_workflows import (
    KEY_PASTED,
    PASTED_KEY,
    SAME_WORDS_WITHIN,
    DraftedWorkflows,
)
from platform_api.builder.drafted_workflows import Refused as DraftRefused
from platform_api.builder.held_before import HeldBefore
from platform_api.builder.models import (
    CardList,
    ClockTime,
    StarterView,
    UnderstoodRowView,
    UseCaseList,
    UseCaseState,
    UseCaseView,
    Via,
    WatchlistView,
)
from platform_api.builder.n8n_draft import N8nNotReady, NotSafe
from platform_api.builder.names import free_name
from platform_api.builder.open_draft import draft_fact
from platform_api.builder.planning import (
    ASK_AN_ADMIN,
    ASK_AN_ADMIN_WORDS,
    CANT_ANSWER_QUESTIONS,
    CANT_READ_TASK,
    FALLBACK_WORDS,
    READ_FAILED,
    REFUSED_REASONS,
    STARTERS,
    FallbackWhy,
    FixedFallback,
)
from platform_api.builder.task_states import DraftFocus, TaskRead, TaskState, TaskStates, owner_of
from platform_api.builder.templates import SOFTWARE_WATCHLIST
from platform_api.monitoring import (
    NoTraceScores,
    TraceIds,
    TraceScores,
    pseudonym,
    typed_again,
)
from platform_api.orchestration import (
    AbilitiesAnswer,
    Answered,
    AnswerResult,
    ApprovalControl,
    CantAnswer,
    CantRow,
    CapabilityList,
    CapabilitySpec,
    CheckPartResult,
    CheckWorkflowsAnswer,
    ConnectionCheck,
    ConnectionId,
    Constraint,
    CurrentPlan,
    Day,
    DidntFollowAnswer,
    DiscoveryContext,
    DiscoveryReading,
    DraftFact,
    EditAnswer,
    EditCant,
    ExampleSpec,
    ExplainAnswer,
    FactSection,
    FreeReplyAnswer,
    ModelProblem,
    NeedsMeAnswer,
    NoModel,
    PartAnswer,
    PartCantDo,
    PartMark,
    PartReason,
    PauseAnswer,
    PlannerAnswer,
    PlannerFacts,
    PreviousTurn,
    QuestionAnswer,
    RecurringTicket,
    RefusedAnswer,
    RemoveSoftwareAnswer,
    ReplyForm,
    RequestPart,
    ResumeAnswer,
    RowKind,
    RuntimeDown,
    SetupCardAnswer,
    TurnTrace,
    UnderstoodRow,
    WatchlistAnswer,
    WatchlistScheduleFact,
    WatchPart,
    WhichSoftwareAnswer,
    WhyStoppedAnswer,
    calls_failing,
    choice_of,
    no_access_words,
)
from platform_api.shared import Principal, Role, may_change_settings
from platform_api.wire import WireIn, WireModel

if TYPE_CHECKING:
    from platform_api.builder.discovery import Discovery

log = logging.getLogger(__name__)

ANSWER_LIMIT_SECONDS: Final = 35.0
"""The model gets 8 seconds for each of its calls in the runtime: the reading, the answer to a
question about the person's data (ADR 0042), and at a dead end the free reply and its verifier
(ADR 0047). The reading may be asked twice, so the runtime holds all the calls of one turn to its
turn limit of 32 seconds (agent_runtime.turn_time), which leaves 3 for the read of the facts
before it and the trip. This is the platform's own limit around the whole call, past which a
runtime that hangs still gives the person the offline answer."""

type CapabilityState = Literal["ready", "needs_setup", "down", "planned", "unsupported"]
type Intent = Literal[
    "check_workflows", "needs_me", "abilities", "setup_ideas", "why_stopped", "decided"
]
type ReplyReason = PartReason | Literal["operators"]
type TraceId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class PreviousIn(WireIn):
    """The turn before, as the Portal sends it. With PLANNER_TASK_STATE on, the platform builds
    the turn before from the chat's task state it keeps instead, and reads only trace_id here
    (ADR 0083)."""

    request: Annotated[str, StringConstraints(max_length=2000)] = Field(
        description="What the person typed, or the chip's words. When the reply to it carried a "
        "request, the whole request the runtime composed, so the next follow-up changes that "
        "(ADR 0083)."
    )
    software: Annotated[str, StringConstraints(max_length=80)] | None = Field(
        default=None,
        description="The one software the Planner named in its answer to it, or a free reply's "
        "software. A message that only asks to watch it, such as keep track of it, gets the "
        "offer to watch this software.",
    )
    answer: Annotated[str, StringConstraints(max_length=600)] | None = Field(
        default=None, description="The text of the Planner's answer to it, when it had one."
    )
    kind: Annotated[str, StringConstraints(max_length=40)] | None = Field(
        default=None,
        description="The kind of answer it was, such as question or watchlist. It only decides "
        "whether a short follow-up applies.",
    )
    trace_id: TraceId | None = Field(
        default=None,
        description="The trace_id of its answer. When this message came within 60 seconds of it, "
        "the platform flags that trace as typed again (ADR 0050).",
    )
    offered: list[Annotated[str, StringConstraints(min_length=1, max_length=64)]] = Field(
        default_factory=list[str],
        max_length=4,
        description="The offered of its answer: the stable ids of the workflows it listed to pick "
        "from, in the order shown. The Planner looks each up among the person's own workflows, so "
        "the second one binds to the second one shown, never to a list's new order.",
    )


type PlanReference = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
]


class DiscoveryInput(WireIn):
    """A user gesture against the plan the Operator last saw. Text stays on AnswerIn."""

    plan_id: PlanReference | None = None
    revision: int | None = Field(default=None, ge=1)
    action: Literal[
        "message",
        "allow_notice",
        "remove_notice",
        "cancel",
        "refresh",
        "project",
        "repository",
        "schedule",
        "general",
    ] = Field(default_factory=lambda: "message")

    @model_validator(mode="after")
    def _reference(self) -> Self:
        if (self.plan_id is None) != (self.revision is None):
            raise ValueError("Send the plan and its revision together.")
        if self.plan_id is None and self.action not in {"message", "general", "refresh"}:
            raise ValueError("This choice needs an active plan.")
        return self


class EndorsePlan(WireIn):
    """Only references. All draft inputs come from the reviewed plan on the server."""

    chat: PlanReference
    plan_id: PlanReference
    revision: int = Field(ge=1)
    review_id: PlanReference


class AnswerIn(WireIn):
    discovery: DiscoveryInput | None = Field(default=None, exclude_if=lambda value: value is None)
    text: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
        | None
    ) = Field(
        default=None,
        description="What the person typed. The model reads it. Send this or an intent.",
    )
    intent: Intent | None = Field(
        default=None,
        description="A chip the person tapped. It never asks the model. Send this or text.",
    )
    use_case_id: str | None = Field(
        default=None,
        max_length=100,
        description="With the why_stopped intent, the workflow the person asks about.",
    )
    previous: PreviousIn | None = Field(
        default=None,
        description="With text: the turn before it. Context for the question lane, and, with "
        "PLANNER_TASK_STATE on in the agent runtime, the task a follow-up changes. With "
        "PLANNER_TASK_STATE on here too, the platform ignores it, but for trace_id, and follows "
        "the chat's task state it keeps (ADR 0083). Still accepted, so a Portal that sends it "
        "keeps working.",
    )
    chat: (
        Annotated[
            str,
            StringConstraints(
                pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
            ),
        ]
        | None
    ) = Field(
        default=None,
        description="The Portal's chat, a UUID it makes for each new chat. It groups the chat's "
        "turns into one session in the traces (ADR 0050). With PLANNER_TASK_STATE on, the "
        "platform keeps the chat's task state under it, for the person signed in and the person "
        "they act as, for two hours after its last message, so a new chat starts empty. Typed "
        "words sent with no chat then follow on from nothing.",
    )
    release_plan: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Stop referring to the tentative plan after a local card edit, dismissal "
        "or switch. This can forget context, never supply a plan or select a draft.",
    )
    answering: DraftFocus | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The draft question visible when the person replied. A mismatch stops "
        "the follow-up. Only the server can select a question.",
    )
    drafted_id: str | None = Field(
        default=None,
        max_length=100,
        description="With text: the drafted workflow open for a change in the chat, when code "
        "read the words as a question about it, as Who would approve this? The Planner answers "
        "from what the platform holds, that drafted workflow included, and only reads: nothing is "
        "drafted, changed, paused or deployed, and no revision is made (C04).",
    )

    @model_validator(mode="after")
    def _one_of_text_or_intent(self) -> Self:
        if (self.text is None) == (self.intent is None):
            raise ValueError("Send the text the person typed, or the intent they tapped, not both")
        if self.discovery is not None and (
            not self.text or not self.chat or self.answering or self.drafted_id or self.release_plan
        ):
            raise ValueError("Planning needs a message in a chat without an open draft.")
        if self.previous is not None and self.text is None:
            raise ValueError("The previous turn goes with typed text only")
        if self.drafted_id is not None and self.text is None:
            raise ValueError("The drafted workflow goes with typed text only")
        if self.answering is not None and self.text is None:
            raise ValueError("A draft question goes with typed text only")
        return self


class CheckPartIn(WireIn):
    kind: RowKind
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CantRowView(WireModel):
    kind: RowKind
    text: str
    note: str = Field(description="Why the platform can't do it, in plain words.")
    needs: Literal["new_tool", "new_system"] | None = Field(
        description="new_tool: the platform already reaches the system, so the team decides on a "
        "tool. new_system: it names a system or source the platform doesn't reach. Null for a "
        "part the Planner didn't follow, which names nothing to build."
    )
    system: str | None
    instead: str | None = Field(
        description="What the person has instead, in one sentence, when the note is a registry "
        "entry's one-line can't. Null otherwise."
    )
    unsupported: bool = Field(
        description="True when the platform won't do it at all, so there is nothing to ask the "
        "team for."
    )


class PartView(WireModel):
    text: str = Field(
        description="The request's own words: a whole clause, or, in a clause the Planner partly "
        "read, only the words it didn't read."
    )
    mark: PartMark = Field(
        description="will_do for a part the answer does, cant for one it doesn't, and question "
        "for one it asks about."
    )
    reason: ReplyReason | None = Field(
        description="Why, for a cant or a question: not_followed (no rule read it), cant_do (see "
        "note), ask_on_its_own, one_day, one_time or one_frequency (a schedule with two, see "
        "choices), own_time (a time on a watch request), own_work (see note), with_a_yes, "
        "needs_the_rest, how_many_days, only_schedule (a change to a workflow other than when it "
        "runs), how_often (a schedule it can't hold, such as monthly), which_software (a watch of "
        "more than one thing, as 'track them', that names no software), and operators (a change "
        "asked by someone who isn't an Operator). Null for will_do."
    )
    note: str | None = Field(description="For cant_do, why, in the registry's words.")
    choices: list[str] = Field(
        description="For one_day, one_time and one_frequency, each the request named, in its own "
        "words, for the person to choose one."
    )


def _part_view(part: RequestPart) -> PartView:
    return PartView(
        text=part.text,
        mark=part.mark,
        reason=part.reason,
        note=part.note,
        choices=list(part.choices),
    )


def as_drafted(part: RequestPart) -> PartView:
    """A part as a draft takes it. A cross the runtime marks as one a draft does with our own
    blocks, as a post in Teams (the registry's drafter_does), is the draft's to do: ticked, so the
    reply never says it can't do what its draft does, and never left out (walk 12 Dec). Any other
    cross stays."""
    if part.mark == "cant" and part.drafter_does:
        return PartView(text=part.text, mark="will_do", reason=None, note=None, choices=[])
    return _part_view(part)


def _may_be_absent(*names: str) -> Callable[[JsonDict], None]:
    """The contract lists these fields as optional, so a Portal built before them reads a reply
    without them."""

    def schema_of(schema: JsonDict) -> None:
        required = schema.get("required")
        if isinstance(required, list):
            for name in names:
                if name in required:
                    required.remove(name)

    return schema_of


class Reply(WireModel):
    """An answer on Home. The contract lists each field as always sent, defaults included, so
    the Portal never reads one as optional, except `request` and a card's `constraints`, which
    the task state adds (ADR 0083) and which are left out while it is off."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_serialization_defaults_required=True,
        json_schema_extra=_may_be_absent("request"),
    )

    parts: list[PartView] = Field(
        default_factory=list[PartView],
        description="Every clause of what the person typed, in order, with what happened to it "
        "(spec 6.5). None is dropped. Empty for a chip they tapped, for an answer inside another "
        "answer, and when no model read the request.",
    )
    trace_id: str | None = Field(
        default=None,
        description="The trace of this turn, when the runtime's answer is shown. The Portal sends "
        "it back as previous.trace_id with the next message (ADR 0050). Null for a chip, an "
        "answer the platform gives alone, the offline answer, and an answer inside another.",
    )
    request: str | None = Field(
        default=None,
        description="The whole request the runtime composed from the task before and this "
        "follow-up, which changes one of its details, as its title or the day it runs (ADR 0083, "
        "with PLANNER_TASK_STATE on). The answer and its parts were read from it, and Build it "
        "with any n8n block drafts from it. The Portal sends it back as previous.request. Left "
        "out when the answer was read from the typed words alone.",
        exclude_if=lambda request: request is None,
    )


class SimilarWorkflow(WireModel):
    use_case_id: str
    name: str


class ListedSoftware(WireModel):
    software_id: str
    name: str


class RemovalMatch(ListedSoftware):
    source: str = Field(
        description="The GitHub repository it is read from, as owner/name, so two with the same "
        "name can be told apart, even after one is removed."
    )


DRAFT_WORDS_FIELD: Final = Field(
    default=None,
    description="The request's words, unchanged, or the whole request the runtime composed for a "
    "follow-up (request), when the Workflow drafter may build it with any "
    "n8n block: for an Operator, on a card from our blocks, or on a can't when a part it can't do "
    "is not one the platform refuses (ADR 0051, ADR 0053). The card shows Build it with any n8n "
    "block, which sends these words. Null otherwise, and on an answer inside another answer.",
)


CONSTRAINTS_FIELD: Final = Field(
    default_factory=list[Constraint],
    description="The constraints the person stated for the task, in their own words, kept on "
    "the card and never crossed, as Never post to Teams (ADR 0083, decision 6). A note says what "
    "on the card needs what one rules out, as the Teams notice of an Ask an Approver step, so "
    "the person decides. Left out when there are none, as always unless PLANNER_TASK_STATE is "
    "on.",
    exclude_if=lambda constraints: not constraints,
)


ASK_BEFORE_WRITES_FIELD: Final = Field(
    default=True,
    description="False when the words ask for no approval on each run, so the set-up card starts "
    "with its Approval step removed and its risk note shown (ADR 0061, section 6). The card sends "
    "it back as the set-up's ask_before_writes.",
)


class SetupCardReply(Reply):
    model_config = ConfigDict(
        json_schema_extra=_may_be_absent("request", "constraints", "chat_editable", "ticket")
    )

    chat_editable: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="This single card was saved as the current plan for corrections in this chat.",
    )

    ticket: RecurringTicket | None = Field(default=None, exclude_if=lambda value: value is None)

    answer: Literal["setup_card"] = "setup_card"
    name: str
    rows: list[UnderstoodRowView]
    similar: SimilarWorkflow | None = Field(
        description="A workflow of the team's with the same name that watches a GitHub "
        "repository, so it is the one asked for. Null when there is none."
    )
    also: SetupCardReply | PartReply | CantReply | None = Field(
        default=None,
        description="The rest of a request that also asks for another workflow, as a ticket "
        "list beside one software's release check, offered after this card.",
    )
    draft_words: str | None = DRAFT_WORDS_FIELD
    ask_before_writes: bool = ASK_BEFORE_WRITES_FIELD
    constraints: list[Constraint] = CONSTRAINTS_FIELD


class PartReply(Reply):
    model_config = ConfigDict(json_schema_extra=_may_be_absent("request", "constraints"))

    answer: Literal["part"] = "part"
    name: str
    rows: list[UnderstoodRowView]
    cant: list[CantRowView]
    similar: SimilarWorkflow | None
    draft_words: str | None = DRAFT_WORDS_FIELD
    ask_before_writes: bool = ASK_BEFORE_WRITES_FIELD
    constraints: list[Constraint] = CONSTRAINTS_FIELD


class WatchlistReply(Reply):
    # A Portal built before `covers` reads a reply without it.
    model_config = ConfigDict(json_schema_extra=_may_be_absent("request", "covers"))

    answer: Literal["watchlist"] = "watchlist"
    word: str
    software: str | None
    already_listed: ListedSoftware | None = Field(
        description="The software on the Software watchlist that has this name, when it is "
        "already there."
    )
    also: SetupCardReply | PartReply | CantReply | None = Field(
        description="The rest of a request that also asks for a workflow."
    )
    covers: list[WatchPart] = Field(
        default_factory=list[WatchPart],
        description="The parts of the request past the software that the Software watchlist does "
        "itself, each a ticked row on the software card: schedule when the request names the day "
        "or time it already runs on, ticket when it asks for the upgrade ticket the watchlist "
        "raises after approval. Empty beside also, whose card holds the rest of the request.",
    )


class CantReply(Reply):
    answer: Literal["cant"] = "cant"
    cant: list[CantRowView]
    alternative: Annotated[SetupCardReply | WatchlistReply, Field(discriminator="answer")] | None
    draft_words: str | None = DRAFT_WORDS_FIELD


class WhichSoftwareReply(Reply):
    answer: Literal["which_software"] = "which_software"
    word: str


class RefusedReply(Reply):
    answer: Literal["refused"] = "refused"
    reason: Literal["own_work", "approval_switch"] = Field(
        description="own_work when the words ask for the person to approve their own work, or "
        "to approve in someone else's place. approval_switch when they ask to turn approval off "
        "and nothing else is left to set up: the Portal says only an Admin can change this in "
        "Settings, People, and nothing changes."
    )
    said: str = Field(description="The words that asked it, as the request wrote them.")
    rest: str = Field(
        description="For own_work, the request without those words, to set up as usual. Empty "
        "when nothing can be offered, and for approval_switch."
    )


class AbilitiesReply(Reply):
    answer: Literal["abilities"] = "abilities"
    how_to_start: bool = Field(
        default=False,
        description='True when the request asks how to start using the app, as "help" or '
        '"list the steps". The Portal then leads with the steps, not the list of what it can do.',
    )


class IdeasReply(Reply):
    answer: Literal["ideas"] = "ideas"


class CheckWorkflowsReply(Reply):
    answer: Literal["check_workflows"] = "check_workflows"
    use_case_id: str | None = Field(
        description="The workflow the request names, when one name matches. Null for all."
    )


class WhyStoppedReply(Reply):
    answer: Literal["why_stopped"] = "why_stopped"
    use_case_id: str | None


class NeedsMeReply(Reply):
    answer: Literal["needs_me"] = "needs_me"


class DraftAwareReply(Reply):
    model_config = ConfigDict(json_schema_extra=_may_be_absent("request", "draft_focus"))
    draft_focus: DraftFocus | None = Field(
        default=None,
        exclude_if=lambda target: target is None,
        description="The specific draft and revision shown in this chat for a follow-up. "
        "It grants no permission to change the draft.",
    )


class QuestionReply(DraftAwareReply):
    answer: Literal["question"] = "question"
    text: str = Field(
        description="The Planner's answer to a question about the person's own data, in its own "
        "words, from the facts read when the question arrived (ADR 0042)."
    )
    looked_at: list[FactSection] = Field(
        description="The sections the answer used: watchlist (the Software page), workflows "
        "(the Workflows page) and needs_you (Home). Empty for the fixed fallback."
    )
    about_software: list[str] = Field(
        default_factory=list,
        description="The watched software the answer is about, named as the Software page names "
        "them. The Portal offers its Software-page actions for these and no others.",
    )


class ReplyOfferView(WireModel):
    capability: str = Field(description="The Ready capability it stands for.")
    request: str = Field(
        description="The registry's example request. The Portal's button sends it as the "
        "person's next message, so the Planner reads it again and nothing is set up or written "
        "from the button alone."
    )


class ReplyAboutView(WireModel):
    section: Literal["watchlist", "workflows"]
    name: str


class FreeReply(Reply):
    """The Planner's own words for a message no other answer fits, checked before they are sent
    (ADR 0047). It changes nothing: a choice and an offer are sent as the next message."""

    model_config = ConfigDict(
        json_schema_extra=_may_be_absent("request", "context", "approver_help")
    )

    answer: Literal["reply"] = "reply"
    approver_help: Literal[True] | None = Field(
        default=None,
        description="Show a review link from the viewer’s current requests. Never a decision.",
        exclude_if=lambda value: value is None,
    )
    context: Literal["plan", "reset", "cancel_choice"] | None = Field(
        default=None,
        description="Keep the plan, dismiss just its pending choices, or start over.",
        exclude_if=lambda context: context is None,
    )
    form: ReplyForm = Field(
        description="answer: a direct answer. clarify: one short question, with choices to tap. "
        "cant: an honest limit, with an alternative or a way to request a feature."
    )
    text: str = Field(description="Plain words only, to draw as text.")
    choices: list[str] = Field(
        description="For clarify only, 2 to 4 replies to tap, each sent as the next message."
    )
    offer: ReplyOfferView | None = Field(
        description="For cant only. A relevant Ready capability, or null to request a feature. "
        "Always null for someone who isn't an Operator."
    )
    looked_at: list[FactSection] = Field(
        description="The sections of the facts the reply used, as a question answer's are."
    )
    about: list[ReplyAboutView] = Field(
        description="The watched software and workflows the reply names, each held by the facts. "
        "The Portal draws each one's state line from its own data, for every role."
    )
    offered: list[str] = Field(
        default_factory=list[str],
        description="The stable ids of the workflows the reply lists to pick from, in the order "
        "it shows them, set only by code when it asks which workflow to change, also when the "
        "Planner's model wrote the question and code found each workflow it lists by exact name. "
        "The Portal sends them back as previous.offered, so the second one means the second one "
        "shown.",
    )
    software: str | None = Field(
        description="The one software the request named, as it wrote it. The Portal sends it "
        "back as previous.software, so a next message such as keep track of it means it. Null "
        "when the request named none."
    )


class DidntFollowReply(Reply):
    """The fixed fallback when the free reply failed or its checks refused it: the sketch's I
    didn't follow that card, with Say it another way. The Portal words it for the person's role."""

    answer: Literal["didnt_follow"] = "didnt_follow"


class EditBefore(WireModel):
    day: Day
    at: ClockTime


class EditAfter(WireModel):
    day: Day | None = Field(
        description="Null when the person picks the day: weekly was asked for, and the saved "
        "schedule isn't one day of the week."
    )
    at: ClockTime | None = Field(
        description="Null when the person picks the time: the request named an hour with no am "
        "or pm (hour), or a time the schedule can't read."
    )


class EditChoice(WireModel):
    """One workflow the request could mean, with what the change would make of its schedule, so
    picking it needs no second reading."""

    use_case_id: str
    name: str
    watchlist: bool = Field(description="True when it is the Software watchlist.")
    before: EditBefore | None = Field(description="When it runs now. Null when it has no schedule.")
    after: EditAfter | None = Field(
        description="When it would run once saved. Null when nothing can be saved: a change the "
        "chat can't make, or a clash."
    )


class EditReply(Reply):
    """A change to a workflow the person has, proposed. Nothing changes until they save it: an
    Operator saves a workflow's schedule with PUT /api/v1/use-cases/{use_case_id}/schedule, with
    via set to chat and the version read, which publishes a version that POST
    .../versions/{version}/undo undoes. The Software watchlist's is saved with PUT
    /api/v1/watchlist/schedule, with the version read, and keeps no versions."""

    answer: Literal["edit"] = "edit"
    use_case_id: str | None = Field(
        description="The workflow to change. Null when the request names none of the person's "
        "workflows, or names several."
    )
    name: str | None = Field(description="Its name. Null with use_case_id.")
    watchlist: bool = Field(description="True when it is the Software watchlist.")
    missing: str | None = Field(
        description="The request's words for a workflow the person doesn't have, as \"morning "
        'check". Null otherwise.'
    )
    software: str | None = Field(
        description='The software those words name, as React in "the React check". With missing '
        "set, it isn't on the Software watchlist."
    )
    choices: list[EditChoice] = Field(
        description="The workflows the request could mean, for the person to pick one: every one "
        'its words match when they match several, or every workflow for "it" and no name. '
        "Empty when one matched, and when the words name none."
    )
    before: EditBefore | None = Field(
        description="When it runs now. Null when no workflow matched, or it has no schedule."
    )
    after: EditAfter | None = Field(
        description="When it would run once saved: the saved schedule with the change. Null "
        "when nothing can be saved: no workflow matched, a change the chat can't make, or a "
        "clash."
    )
    hour: int | None = Field(
        description="An hour the request named with no am or pm, as 9: the person picks 9:00 or "
        "21:00."
    )
    cant: EditCant | None = Field(
        description="only_schedule: a change other than when it runs, which the chat can't make "
        "yet. how_often: a frequency the schedule can't hold, such as monthly."
    )
    holds_save: bool = Field(
        description="True when the request named two days, two times or two frequencies. "
        "Nothing can be saved until the person asks again."
    )
    leaves_out_days: bool = Field(
        default=False,
        description="With how_often: True when the request leaves out a day, or words that look "
        "like a day or time off, as 'skip Fridays' or 'except PH'. The Portal then says it can't "
        "leave days out, whatever words the cross holds.",
    )


class SwitchChoice(WireModel):
    use_case_id: str
    name: str
    state: UseCaseState
    watchlist: bool = Field(
        description="True for the Software watchlist, whose pause stops the checks of every "
        "software on it."
    )


class _SwitchReply(Reply):
    use_case_id: str | None = Field(
        description="The workflow paused or turned back on. Null when the words named none of the "
        "person's workflows, or several, or a watched software's check, so nothing changed."
    )
    name: str | None = Field(description="Its name. Null with use_case_id.")
    already: bool = Field(description="True when it was already that way, so nothing changed.")
    missing: str | None = Field(
        description="The request's words for a workflow the person doesn't have. Null otherwise."
    )
    choices: list[SwitchChoice] = Field(
        description="The workflows the request could mean, for the person to pick one, which the "
        "Portal then pauses or resumes through the workflow's own route: every one its words "
        'match when they match several, the Software watchlist for "the React check", or every '
        'workflow for "it". Empty when one matched or the words name none.'
    )


class PauseReply(_SwitchReply):
    """A pause asked for alone. For an Operator the platform pauses the one workflow the words
    name, as POST /api/v1/use-cases/{use_case_id}/pause does: it starts no runs until it is
    resumed, and a run that has started carries on."""

    answer: Literal["pause"] = "pause"


class ResumeReply(_SwitchReply):
    """A resume asked for alone. For an Operator the platform turns the one workflow the words
    name back on, as POST /api/v1/use-cases/{use_case_id}/resume does."""

    answer: Literal["resume"] = "resume"


class RemoveSoftwareReply(Reply):
    """Software to take off the Software watchlist, matched by name. An Operator removes each match
    with DELETE /api/v1/watchlist/software/{software_id} and undoes it with POST
    /api/v1/watchlist/software/{software_id}/restore, as the Software page does. It is a setting
    of the platform: nothing outside it is written, so no Approver is asked. Someone who isn't an
    Operator gets operators instead."""

    answer: Literal["remove_software"] = "remove_software"
    software: str = Field(description="The name as the request wrote it.")
    matches: list[RemovalMatch] = Field(
        description="The watched software with that name, case, spaces, dots and hyphens aside, "
        "in the watchlist's order. Empty when the watchlist holds none, and more than one for the "
        "person to choose."
    )
    watched: list[str] = Field(
        description="The names the watchlist holds, in its order, so a name it doesn't hold is "
        "answered with what it does hold. Empty when it holds nothing."
    )


class ExplainChoice(WireModel):
    use_case_id: str
    name: str


class ExplainReply(Reply):
    """A workflow to explain, matched by its words. The Portal answers with the sentence the
    workflow's page shows and a way to open that page, built by code with no model call.
    Explaining changes nothing, so anyone signed in may ask."""

    answer: Literal["explain"] = "explain"
    use_case_id: str | None = Field(
        description="The workflow to explain. Null when the words name none of the person's "
        'workflows, name several, or are "it" while they have more than one.'
    )
    name: str | None = Field(description="Its name. Null with use_case_id.")
    missing: str | None = Field(
        description="The words looked for, when they name no workflow the person has. Null "
        "otherwise."
    )
    choices: list[ExplainChoice] = Field(
        description="The workflows the request could mean, for the person to pick one: every "
        'one its words match when they match several, or every workflow for "it", so the '
        'Portal can explain the one in focus. Empty when one matched, when "it" can only '
        "mean their one workflow, or when the words name none."
    )
    in_focus: bool = Field(
        description='True when the words name no workflow, as "explain it": the Portal explains '
        "the workflow in focus when it is one of the choices, and otherwise asks which."
    )


class DraftStartedReply(DraftAwareReply):
    """The Workflow drafter started on an Operator's words, unchanged (ADR 0051): they asked for
    a draft in words, as "draft an n8n workflow that ...", which code read before any model, or
    they ask for a task the Planner's rules can't lay out whole with our blocks (ADR 0057). The
    Portal shows the drafted workflow's card and follows GET
    /api/v1/drafted-workflows/{drafted_id}."""

    answer: Literal["draft_started"] = "draft_started"
    drafted_id: str | None = Field(description="Null when the words were refused.")
    refused: str | None = Field(
        description="Why nothing was drafted, in words to show, such as a pasted key. Null when "
        "it started."
    )


class DiscoveryFact(WireModel):
    field: str
    label: str
    value: str
    note: str | None = None


class DiscoveryChoice(WireModel):
    value: str
    label: str


class DiscoveryReply(Reply):
    """One actionable question, or a new review after the platform checked every input."""

    answer: Literal["discovery"] = "discovery"
    plan_id: str
    revision: int
    review_id: str | None
    name: str
    message: str
    question: str | None
    why: str | None
    field: str | None
    blocked: bool
    allow_notice: bool
    can_pause: bool
    similar: SimilarWorkflow | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="A current release check for this repository and Jira project. The new "
        "draft would be separate and can have different timing or approval.",
    )
    facts: list[DiscoveryFact]
    choices: list[DiscoveryChoice]
    day: str | None
    at: str | None
    zone: str
    schedule_preview: WatchlistScheduleFact | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class DiscoveryCreated(Reply):
    """The built-in builder created one inactive use case from the endorsed plan."""

    answer: Literal["discovery_created"] = "discovery_created"
    use_case_id: str
    name: str


type DiscoveryResult = Annotated[
    DiscoveryCreated | DraftStartedReply | DiscoveryReply, Field(discriminator="answer")
]


class OperatorsReply(Reply):
    """A change asked by someone who isn't an Operator. Only Operators set up and change
    workflows, so nothing is offered that changes anything (ADR 0043)."""

    answer: Literal["operators"] = "operators"


class DecidedReply(Reply):
    """The person's own decisions, which the Portal reads from GET /api/v1/decisions."""

    answer: Literal["decided"] = "decided"
    only: Literal["approve", "decline"] | None = Field(
        description='approve or decline when the question asks for only those, as "Did I '
        'decline anything?". Null for all of them.'
    )


class DecideReply(Reply):
    """An approve or decline asked in the chat. Nobody decides there: the Portal offers the
    requests waiting for the person's approval, to open and decide on."""

    answer: Literal["decide"] = "decide"


class OfflineReply(Reply):
    answer: Literal["offline"] = "offline"
    why: FallbackWhy = Field(
        description="no_model: none is connected. model_refused: the provider refused the key or "
        "the account. model_failing: the provider fails the saved model's calls, as Settings, AI "
        "model says (#476). too_slow: it took too long. trouble: it failed or gave an answer the "
        "platform could not use."
    )
    message: str = Field(
        description="For an Operator. Its fix in Settings is for an Admin, and anyone else is "
        "told to ask one (ADR 0069). For model_failing it is for whoever asked, in the words "
        "Settings, AI model shows."
    )
    starters: list[StarterView] = Field(
        description="Pages to start from while the AI model itself is the trouble. Empty for "
        "too_slow and trouble: the way on is the same words again, and the platform has no "
        "reading of the task to match a starter to."
    )


class N8nReply(Reply):
    """Asked to open n8n (ENGINE-PLAN 2.9). Nobody opens the platform's n8n any more (ADR 0058,
    decision 5), so said tells why not, and points to the chat."""

    answer: Literal["n8n"] = "n8n"
    said: str


N8N_WORD = re.compile(r"(?<!\w)n8n(?!\w)", re.IGNORECASE)
DRAFT_WORDS: Final = re.compile(
    r"^\W*(?:(?:please|pls|kindly|can|could|would|will|you|u|just)\s+)*draft\s+(?:me\s+|us\s+)?"
    r"(?:an?\s+)?(?:new\s+)?(?:n8n\s+)?workflow\b\W*\w",
    re.IGNORECASE,
)
"""A request for a draft in words, as "draft an n8n workflow that ...", with something to draft
after it (ADR 0051, flow step 1)."""
YES_WORDS: Final = re.compile(
    r"\b(?:approv\w*|yes|sign[- ]?off|review\w*|ask\w*|any(?:one|body)|no(?:one|body)|bypass\w*|"
    r"skip\w*|loop|permission|consent|ok(?:ay)?|go-?ahead|without|auto\w*|myself|own)\b",
    re.IGNORECASE,
)
"""The words a request about approval is made of. A message about n8n with one of them goes to the
runtime first, whose word rule refuses a request to approve one's own work and answers a request
to turn approval off before anything else (ADR 0061, section 6)."""
NOT_IN_N8N: Final = (
    "Workflows don’t open in the platform’s n8n any more. Ask for a change in the chat."
)


WatchlistReply.model_rebuild()
SetupCardReply.model_rebuild()

type PlannerReply = Annotated[
    SetupCardReply
    | PartReply
    | CantReply
    | WatchlistReply
    | WhichSoftwareReply
    | RefusedReply
    | AbilitiesReply
    | IdeasReply
    | CheckWorkflowsReply
    | WhyStoppedReply
    | NeedsMeReply
    | QuestionReply
    | FreeReply
    | DidntFollowReply
    | EditReply
    | PauseReply
    | ResumeReply
    | RemoveSoftwareReply
    | ExplainReply
    | DraftStartedReply
    | DiscoveryReply
    | DiscoveryCreated
    | OperatorsReply
    | DecidedReply
    | DecideReply
    | OfflineReply
    | N8nReply,
    Field(discriminator="answer"),
]


@dataclass(frozen=True)
class TypedAnswer:
    reply: PlannerReply
    task: bool = False
    parts: list[PartView] = field(default_factory=list[PartView])
    discovery: DiscoveryReading | None = None


class PartCheckFits(WireModel):
    state: Literal["fits"] = "fits"


class PartCheckCantDo(WireModel):
    state: Literal["cant_do"] = "cant_do"
    note: str
    needs: Literal["new_tool", "new_system"]
    system: str | None


type PartChecked = Annotated[PartCheckFits | PartCheckCantDo, Field(discriminator="state")]


class CapabilityView(WireModel):
    id: str
    plain: str
    kind: Literal["read", "write", "notify", "none"]
    system: str | None
    state: CapabilityState = Field(
        description="ready: it works now. needs_setup: a connection it uses is not set up. "
        "down: a connection it uses is not working right now. planned: not built yet. "
        "unsupported: the team has decided against it."
    )
    cant: str | None = Field(description="What the platform can't do, when it is not ready.")
    short: str | None = Field(
        description="Its words on the chat's capabilities card: a line when it is ready, a name "
        "in the card's Not yet note when it isn't. Null for one the card leaves out."
    )
    instead: str | None = Field(
        description="For one that isn't ready, what the person has instead, in one sentence."
    )
    drafter_does: bool = Field(
        description="True for one that isn't ready that a draft from the Workflow drafter does "
        "with our own blocks, as a post in Teams or an email (the registry's drafter_does). The "
        "chat's capabilities card never lists it under Not yet."
    )
    why: str | None = Field(
        description="Why it is not ready: the registry's words for a planned or unsupported "
        "entry, the connection's problem for needs_setup and down. Null when ready."
    )
    fix: str | None = Field(
        description="What to do about a connection that needs setup or is down."
    )
    connection: ConnectionId | None
    last_ok_at: datetime | None = Field(
        description="When its connection last worked, or the AI model, when that is what is down."
    )
    needs_model: bool
    platform: bool = Field(description="A duty of the platform itself, with no tool.")
    focus: bool = Field(description="True for what software versioning uses.")
    tools: list[str]
    agents: list[str] = Field(description="The ids of the agent cards that use its tools.")


class ExampleView(WireModel):
    text: str
    kind: Literal["automate", "monitor", "learn"]
    needs: list[str]


class CapabilitiesView(WireModel):
    capabilities: list[CapabilityView]
    examples: list[ExampleView]


class Answering(Protocol):
    async def answer(
        self,
        task: str,
        facts: PlannerFacts | None = None,
        previous: PreviousTurn | None = None,
        changes_workflows: bool = True,
        trace: TurnTrace | None = None,
        not_ready_here: Sequence[str] = (),
    ) -> AnswerResult | NoModel | RuntimeDown: ...

    async def check_part(
        self, kind: RowKind, text: str, not_ready_here: Sequence[str] = ()
    ) -> CheckPartResult | RuntimeDown: ...


class FactsReading(Protocol):
    async def read(self, viewer: Principal, request: str) -> PlannerFacts: ...


class Registry(Protocol):
    async def get(self) -> CapabilityList | RuntimeDown: ...


class ConnectionStates(Protocol):
    async def view(self) -> list[ConnectionCheck]: ...


class Workflows(Protocol):
    async def list_use_cases(self) -> UseCaseList: ...

    async def names_in_use(self) -> list[str]: ...

    async def get_use_case(self, use_case_id: str) -> UseCaseView | None: ...

    async def list_cards(self) -> CardList: ...

    async def pause_use_case(
        self, use_case_id: str, principal: Principal, via: Via
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | None: ...

    async def resume_use_case(
        self, use_case_id: str, principal: Principal, via: Via
    ) -> UseCaseView | N8nNotReady | NotSafe | HeldBefore | None: ...


class Listed(Protocol):
    async def view(self) -> WatchlistView | None: ...


class NoSuchWorkflow:
    """The workflow an intent names does not exist."""


class RegistryUnavailable:
    """The runtime did not answer and no earlier registry is kept."""


def offline(why: FixedFallback, admin: bool = True) -> OfflineReply:
    """The fallback in place of the Planner. Its fix in Settings goes to an Admin, who changes
    Settings (ADR 0069); anyone else is told to ask one. A slow or failed read offers no starter
    (`READ_FAILED`)."""
    if not admin and why in ("no_model", "model_refused"):
        message = ASK_AN_ADMIN_WORDS[why]
    else:
        message = FALLBACK_WORDS[why]
    starters = [] if why in READ_FAILED else list(STARTERS)
    return OfflineReply(why=why, message=message, starters=starters)


def model_failing(model: ConnectionCheck, operator: bool, admin: bool = False) -> OfflineReply:
    """The fallback while the provider fails the saved model's calls (#476), in what Settings, AI
    model says of them, word for word, so the two never disagree (principle 7). That says only
    the provider's status, never its own words. Its fix goes to an Admin, who changes Settings
    (ADR 0069), and to anyone when it changes nothing, as for a 5xx. Anyone else asks an
    Admin."""
    fix = model.fix if admin or model.state == "not_answering" else ASK_AN_ADMIN
    lead = CANT_READ_TASK if operator else CANT_ANSWER_QUESTIONS
    message = " ".join(words for words in (lead, model.problem, fix) if words)
    return OfflineReply(why="model_failing", message=message, starters=list(STARTERS))


def _cant_row(row: CantRow) -> CantRowView:
    return CantRowView(
        kind=row.kind,
        text=row.text,
        note=row.note,
        needs=row.needs,
        system=row.system,
        instead=row.instead,
        unsupported=row.unsupported,
    )


def _held_in(cases: Sequence[UseCaseView], wanted: str) -> list[UseCaseView]:
    """Each workflow whose whole name the normalized words hold."""
    return [u for u in cases if re.search(rf"(?<!\w){re.escape(_norm(u.name))}(?!\w)", wanted)]


def _norm(name: str) -> str:
    return " ".join(name.casefold().split())


LITTLE_WORDS: Final = frozenset(
    {"the", "a", "an", "my", "our", "this", "that", "it", "its", "one", "workflow", "check"}
    | {"checks", "workflows"}
)
"""Words that name no workflow on their own, as in "the weekly one" or "the React check"."""
WATCHLIST_WORDS: Final = frozenset({"software", "watchlist", "version", "versions"})
ONE_DAY: Final[frozenset[Day]] = frozenset(
    {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
)


def _own_words(text: str, keep_check: bool = False) -> frozenset[str]:
    """The words that name a workflow, little words aside, each as one of a kind, so "tickets"
    is "ticket". With `keep_check`, "check" stays, so a name that holds it wins first."""
    little = LITTLE_WORDS - {"check"} if keep_check else LITTLE_WORDS
    return frozenset(_one(w) for w in re.findall(r"[^\W_]+", text.casefold()) if w not in little)


def _one(word: str) -> str:
    """The word as one of a kind: "summaries" is "summary", "statuses" is "status" and
    "tickets" is "ticket", while "status", "news" and "this" stay as they are."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith(("sses", "shes", "ches", "xes", "uses")):
        return word[:-2]
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _after(before: EditBefore | None, edit: EditAnswer) -> EditAfter | None:
    """The saved schedule with the change made. A part the change leaves out stays as saved. A
    weekly change keeps the saved day when it is one day of the week, and an hour with no am or
    pm, or a time it can't read, leaves the time to pick. None when there is nothing to save."""
    change = edit.schedule
    if change is None:
        return None
    day = change.day or (before.day if before is not None else None)
    if change.weekly:
        day = before.day if before is not None and before.day in ONE_DAY else None
    asked = change.hour is not None or change.time_unclear
    at = change.at or (before.at if before is not None and not asked else None)
    return EditAfter(day=day, at=at)


def _choice(use_case: UseCaseView, edit: EditAnswer) -> EditChoice:
    saved = use_case.schedule
    before = None if saved is None else EditBefore(day=saved.day, at=saved.at)
    return EditChoice(
        use_case_id=use_case.use_case_id,
        name=use_case.name,
        watchlist=use_case.template == SOFTWARE_WATCHLIST.key,
        before=before,
        after=_after(before, edit),
    )


def _rows(rows: Sequence[UnderstoodRow]) -> list[UnderstoodRowView]:
    return [UnderstoodRowView(kind=r.kind, text=r.text, state=r.state, note=r.note) for r in rows]


QUESTIONS: Final = frozenset(
    {
        "needs_me",
        "check_workflows",
        "why_stopped",
        "question",
        "abilities",
        "decided",
        "reply",
        "didnt_follow",
    }
)
"""The answers that change nothing, for someone who isn't an Operator (plan 3.2)."""
STAND_WHATEVER_THE_WORDS: Final = frozenset({"offline", "refused", "explain"})


def _cross(text: str, reason: ReplyReason) -> PartView:
    return PartView(text=text, mark="cant", reason=reason, note=None, choices=[])


def _done(text: str) -> PartView:
    return PartView(text=text, mark="will_do", reason=None, note=None, choices=[])


CROSS_FOR: Final[dict[asks.Ask, ReplyReason]] = {
    "change": "operators",
    "decide": "operators",
    "question": "ask_on_its_own",
    "decided": "ask_on_its_own",
    "other": "not_followed",
}
"""Why a clause an answer doesn't answer has a cross: a change and an approve or decline are an
Operator's or the request's, a question is asked on its own, and anything else wasn't followed."""


def _parts(clauses: list[asks.Clause], answered: asks.Ask | None) -> list[PartView]:
    return [
        _done(c.text) if c.ask == answered else _cross(c.text, CROSS_FOR[c.ask]) for c in clauses
    ]


def _remark(part: PartView) -> PartView:
    """A clause that asks for a change is never ticked, whatever the reading made of it, and
    only a question is: anything else ticked gets its cross."""
    ask = asks.ask_of(part.text)
    if ask == "change" or (part.mark == "will_do" and ask not in ("question", "decided")):
        return _cross(part.text, CROSS_FOR[ask])
    return part


SHOWED_THE_STOPPED_RUN: Final = "why_stopped"
"""The kind the Portal sends after the answer that showed why a run stopped."""
FIX_THAT: Final = re.compile(
    r"^\W*(?:(?:ok|okay|so|right|then|now)\b\W*)?"
    r"(?:(?:please|pls|kindly|can|could|would|will|you|u|help|me|us|how|do|does|should|i|we|"
    r"to|what|now|then|just)\s+)*"
    r"(?:fix|sort\s+out|sort|solve|resolve|repair|mend|deal\s+with)\s+"
    r"(?:it|that|this|the\s+(?:problem|issue|error|run|step|stop))"
    r"(?:\s+(?:out|up|please|now|then|for\s+me|for\s+us))*\W*$",
    re.IGNORECASE,
)
"""A message that only asks to fix what was just shown, as "Help me fix that.", the same allow-list
the runtime reads it by (C17)."""


def fixes_the_stopped_run(previous: PreviousIn | None, text: str) -> bool:
    """Whether the words only ask to fix the run the turn before showed, as "Help me fix that."
    They name no task, so they never start a draft, whatever the runtime made of them: the stopped
    run's card shows the step that failed and offers the ways to fix it, each a button the person
    presses (C17). The previous turn is client input, and only decides that the words follow it."""
    shown = previous is not None and previous.kind == SHOWED_THE_STOPPED_RUN
    return shown and FIX_THAT.match(text) is not None


ONLY_A_YES: Final = re.compile(
    r"^\W*(?:(?:yes|yeah|yep|yup|sure|ok|okay|fine|right|agreed|confirm|confirmed|approve|approved|"
    r"go\s+ahead|do\s+it|please|thanks|thank\s+you|of\s+course|definitely|absolutely)\b\W*)+$",
    re.IGNORECASE,
)
"""A message that is only a yes, as "yes", "ok, go ahead" or "Yes please"."""


def only_a_yes(text: str) -> bool:
    """Whether the words are only a yes. A yes in the chat never approves, deploys, changes the
    approval control or starts anything (C08): it names no task, so it never goes to the drafter,
    whatever the runtime made of it. Approvals are decided on the request, and the approval
    control in Settings, Approval."""
    return ONLY_A_YES.match(text) is not None


READS_ONLY: Final = (
    QuestionAnswer,
    FreeReplyAnswer,
    DidntFollowAnswer,
    RefusedAnswer,
    ExplainAnswer,
    CheckWorkflowsAnswer,
    WhyStoppedAnswer,
    NeedsMeAnswer,
    AbilitiesAnswer,
)
"""The runtime's answers that change nothing and offer nothing to set up."""
COULD_NOT_ANSWER: Final = "I couldn’t answer that from what I can see."


def only_reads(answer: PlannerAnswer) -> PlannerAnswer:
    """The answer to a question about the draft open for a change, which only reads (C04): one
    that would pause, resume, edit, set up or remove anything is the question lane's fixed text
    instead, whatever the runtime made of the words."""
    if isinstance(answer, READS_ONLY):
        return answer
    return QuestionAnswer(text=COULD_NOT_ANSWER, looked_at=[])


def to_the_drafter(reply: PlannerReply, asks_for_a_task: bool) -> bool:
    """The Planner picks how to build it (ADR 0057): words the runtime's reading found ask for
    something to be done (`asks_for_a_task`) go to the Workflow drafter, which may use any n8n
    block, when the answer can't lay out the whole task with our blocks: a part card, a can't
    or a free reply's can't. Whether the registry names each part doesn't matter. Everything
    else stays with the Planner: a set-up card from our blocks, which keeps its quiet link, a
    refusal of own work or the approval control's answer, a clarifying question, and every answer
    to words that ask for no task, as help, a question about what the Planner can do or about
    the person's own workflows, small talk, off-topic words and nonsense."""
    if not asks_for_a_task:
        return False
    match reply:
        case PartReply() | CantReply() | FreeReply(form="cant"):
            return True
        case _:
            return False


CARD_ONLY: Final[frozenset[ReplyReason]] = frozenset({"needs_the_rest", "own_time"})
"""Crosses only a card from our blocks has: a part it can't run without the part it can't do, and
a watch request's time of its own, which the Software watchlist can't give one software."""


def _draft_parts(reply: PlannerReply, words: str, parts: list[PartView]) -> list[PartView]:
    if not parts or any(p.mark != "cant" or p.reason != "cant_do" for p in parts):
        return parts
    if isinstance(reply, FreeReply) and reply.form == "cant" and not any(p.note for p in parts):
        return []
    if (
        isinstance(reply, CantReply)
        and reply.alternative is None
        and len(reply.cant) == len(parts) == 1
        and not reply.cant[0].unsupported
        and not reply.cant[0].instead
        and not reply.cant[0].system
        and " ".join(words.split()).rstrip(".!?") == parts[0].text.rstrip(".!?")
    ):
        return []
    return parts


def left_out_of(parts: Sequence[PartView]) -> list[str]:
    """What a draft the Planner starts is set up without: each part it crossed, in the person's own
    words, as Set it up keeps them for a card from our blocks (plan 4.6). The Portal draws the same
    crosses above the drafted card."""
    return [p.text for p in parts if p.mark == "cant" and p.reason not in CARD_ONLY]


def past_decisions(text: str) -> DecidedReply | None:
    """A question about the person's own decisions, answered from platform state with no model:
    there is nothing in it for the runtime to refuse. None when the request holds an approve or
    decline, which the runtime reads first, or no question about decisions at all."""
    clauses = asks.clauses_of(text)
    kinds = {c.ask for c in clauses}
    if "decided" not in kinds or "decide" in kinds:
        return None
    return DecidedReply(only=asks.only_of(clauses), parts=_parts(clauses, "decided"))


def questions_only(reply: PlannerReply, text: str | None) -> PlannerReply:
    """The answer for someone who can't change workflows (ADR 0043, spec 5.3). Their own
    decisions and an approve or decline are read from their words here, clause by clause; any
    other question keeps the runtime's answer. A change gets "operators", alone or beside an
    approve or decline. Beside a question, it is a cross that says the same. The runtime's
    refusal stands, whatever the words, and so does the offline answer. Questions about past
    decisions are answered before the runtime is asked (`past_decisions`)."""
    if reply.answer in STAND_WHATEVER_THE_WORDS:
        return reply
    decided = past_decisions(text or "")
    if decided is not None:
        return decided
    clauses = asks.clauses_of(text or "")
    kinds = {c.ask for c in clauses}
    if "decide" in kinds:
        if "change" in kinds:
            return OperatorsReply(parts=_parts(clauses, None))
        return DecideReply(parts=_parts(clauses, "decide"))
    if reply.answer not in QUESTIONS or ("change" in kinds and "question" not in kinds):
        return OperatorsReply(parts=_parts(clauses, None))
    return reply.model_copy(update={"parts": [_remark(p) for p in reply.parts]})


CLARIFYING: Final = "reply_clarify"
"""The kind of the turn before for a free reply that asked a clarifying question, as the Portal
tells it apart. The runtime never asks a second one in a row."""
SOFTWARE_HELD: Final = 80
ANSWER_HELD: Final = 600
"""As long as the Portal's turn before may hold them (`PreviousIn`)."""


def software_named(reply: PlannerReply) -> str | None:
    """The one software an answer named, so a next message such as keep track of it means it, as
    the Portal's `softwareNamed` reads it (threadState.ts)."""
    match reply:
        case WatchlistReply() | FreeReply():
            return reply.software
        case CantReply(alternative=WatchlistReply() as watch):
            return watch.software
        case QuestionReply(about_software=[only]):
            return only
        case RemoveSoftwareReply(matches=[only]):
            return only.name
        case RemoveSoftwareReply(matches=[]):
            return reply.software
        case _:
            return None


def current_plan(
    reply: PlannerReply, typed: str, previous: CurrentPlan | None
) -> CurrentPlan | None:
    """Only one tentative plan may be in focus. Never bind to one of two cards by position.
    A fresh task or a switch of target ends the reference. A side answer leaves it alone."""
    if isinstance(reply, SetupCardReply | PartReply):
        if isinstance(reply, SetupCardReply) and reply.also is not None:
            return None
        return CurrentPlan(
            request=reply.request or typed,
            name=reply.name,
            rows=[UnderstoodRow(**row.model_dump()) for row in reply.rows],
            restrictions=[c.text for c in reply.constraints],
            conflict=any(c.note for c in reply.constraints),
            ask_before_writes=reply.ask_before_writes,
            ticket=reply.ticket if isinstance(reply, SetupCardReply) else None,
            partial=isinstance(reply, PartReply) or any(p.mark != "will_do" for p in reply.parts),
        )
    # An unrelated list, a refusal or a declined choice must not leave a stale ordinal
    # available. Only a side answer explicitly about this plan carries its choices forward.
    without_choices = (
        previous.model_copy(update={"schedule_choices": []})
        if previous and previous.schedule_choices
        else previous
    )
    if isinstance(reply, FreeReply):
        if reply.context == "plan":
            if previous and reply.form == "clarify":
                return previous.model_copy(update={"schedule_choices": list(reply.choices)})
            return previous
        if reply.context == "cancel_choice" or (
            reply.context is None
            and reply.form == "answer"
            and not reply.about
            and not reply.software
            and not reply.offer
            and not reply.offered
        ):
            return without_choices
        return None
    if isinstance(
        reply, QuestionReply | NeedsMeReply | AbilitiesReply | RefusedReply | DidntFollowReply
    ):
        return without_choices
    return None


def task_state_of(
    reply: PlannerReply, typed: str, plan: CurrentPlan | None = None
) -> TaskState | None:
    """The chat's task state after the answer to the typed words (ADR 0083), as the Portal's
    `previousOf` and `offeredOf` read the turn before from it: the request the answer was read
    from, the runtime's composed one or the typed words, its kind, the software it named, its
    words when it asked or answered in words, and the workflows a reply offered to pick from.
    None for the offline answer, which read nothing, so the state stays as it was (C10)."""
    if isinstance(reply, OfflineReply):
        return None
    target = reply.draft_focus if isinstance(reply, DraftAwareReply) else None
    words = reply.text if isinstance(reply, QuestionReply | FreeReply) and not target else None
    clarifies = isinstance(reply, FreeReply) and reply.form == "clarify"
    software = software_named(reply)
    return TaskState(
        request=reply.request or typed,
        kind=CLARIFYING if clarifies else reply.answer,
        software=software if software and len(software) <= SOFTWARE_HELD else None,
        offered=tuple(reply.offered) if isinstance(reply, FreeReply) else (),
        answer=words[:ANSWER_HELD] if words else None,
        plan=target or current_plan(reply, typed, plan),
        started_here=target is not None and isinstance(reply, DraftStartedReply),
    )


def previous_of(read: TaskRead | None) -> PreviousIn | None:
    """The turn before, built from the chat's task state, or None when the chat has none to
    follow, as a new chat, or one past its two hours."""
    if read is None or read.state is None:
        return None
    state = read.state
    return PreviousIn(
        request=state.request,
        software=state.software,
        answer=state.answer,
        kind=state.kind,
        offered=list(state.offered),
    )


def _plain_answer(text: str) -> FreeReply:
    return FreeReply(
        form="answer", text=text, choices=[], offer=None, looked_at=[], about=[], software=None
    )


def _stale_question() -> FreeReply:
    return _plain_answer(
        "That question is no longer open in this chat. Check the latest draft or tell me "
        "what you’d like to do. Nothing was changed."
    )


class PlannerFront:
    def __init__(
        self,
        answers: Answering,
        workflows: Workflows,
        watchlist: Listed,
        registry: Registry,
        connections: ConnectionStates,
        facts: FactsReading,
        scores: TraceScores | None = None,
        pseudonym_key: str | None = None,
        drafted: DraftedWorkflows | None = None,
        ready_here: Collection[str] = (),
        task_states: TaskStates | None = None,
        approval_control: ApprovalControl | None = None,
        discovery: Discovery | None = None,
    ) -> None:
        self.discovery = discovery
        self._drafted = drafted
        self._task_states = task_states
        """The chats' task states, with PLANNER_TASK_STATE on (ADR 0083). None while it is off,
        when nothing is kept or read and the turn before is the Portal's."""
        self._approval_control = approval_control
        self._ready_here = frozenset(ready_here)
        """The planned capabilities the platform turned on here, which read as Ready, by the same
        rule the Planner's prompts follow."""
        self._scores = scores or NoTraceScores()
        self._pseudonym_key = pseudonym_key
        # Without the key, ids are signed with one this process makes, so a typed-again flag needs
        # the same process to have made the earlier id. A missed flag is the worst that happens.
        self._trace_ids = TraceIds(
            pseudonym_key.encode() if pseudonym_key else secrets.token_bytes(32)
        )
        self._facts = facts
        self._answers = answers
        self._workflows = workflows
        self._watchlist = watchlist
        self._registry = registry
        self._connections = connections

    async def answer(
        self, body: AnswerIn, viewer: Principal, key: str | None = None
    ) -> PlannerReply | NoSuchWorkflow:
        """`key` is the turn's Idempotency-Key. A drafted workflow the turn starts is bound to it,
        so a retry of the turn after a lost answer finds that one, however late it comes (C11).

        With the task state on (ADR 0083), the turn before is the chat's task state the platform
        keeps, never the one the Portal sends, and the answer to typed words becomes the chat's
        next state. An offline answer leaves it as it was, so Try again still follows the task
        (C10). The Portal's trace_id is still read for the typed-again flag, which is signed for
        the person, so it can flag only their own turn."""
        if body.discovery is not None:
            if self.discovery is None or self._task_states is None or not key:
                raise DiscoveryConflict
            if Role.OPERATOR not in viewer.roles:
                return OperatorsReply()
            if not self.discovery.offered_to(viewer):
                raise DiscoveryConflict
            if body.text and PASTED_KEY.search(body.text) and not body.discovery.plan_id:
                # A correction with a pasted key stays on its previous plan. An
                # opening with a key never reaches the interpreter or task state.
                return _plain_answer(KEY_PASTED)
        elif self.discovery and body.chat and body.text and Role.OPERATOR in viewer.roles:
            await self.discovery.require_reference(viewer, body.chat)
        if (
            key is not None
            and body.text is not None
            and body.discovery is None
            and body.drafted_id is None
            and Role.OPERATOR in viewer.roles
            and self._drafted is not None
        ):
            saved = await self._drafted.started_for_turn(viewer, key)
            if saved is not None:
                # Replaying an earlier turn must not replace the chat's newer task state.
                drafted_id, left_out = saved
                target = None
                if self._task_states is not None and not body.release_plan and not body.answering:
                    original = await self._task_read(self._task_states, body, viewer)
                    if original is not None:
                        target = original.replay_focus(drafted_id)
                return DraftStartedReply(
                    drafted_id=drafted_id,
                    refused=None,
                    draft_focus=target,
                    parts=[_cross(part, "not_followed") for part in left_out],
                )
        if body.previous is not None and body.previous.trace_id is not None:
            flag = typed_again(
                body.previous.trace_id, datetime.now(UTC), self._trace_ids, viewer.user_id
            )
            if flag is not None:
                self._scores.send(flag)
        if body.answering and (not body.chat or body.release_plan or self._task_states is None):
            return _stale_question()
        if self._task_states is None:
            return await self._answer(body, viewer, body.previous, key)
        read = await self._task_read(self._task_states, body, viewer)
        focus = read.state.plan if read is not None and read.state is not None else None
        # A local edit, a closed card or a resumed card no longer matches the server's
        # tentative version. Neither the old plan nor its last clarification can apply.
        released = body.release_plan and focus is not None
        plan = (
            focus
            if isinstance(focus, CurrentPlan) and body.drafted_id is None and not released
            else None
        )
        previous = None if released else previous_of(read)
        following_plan = body.discovery and (
            body.discovery.plan_id or body.discovery.action != "message"
        )
        if read is not None and body.text and not released and not following_plan:
            handled = await self._follow_up(body, viewer, read, body.text, self._task_states)
            if handled is not None:
                return handled
            if (
                read.question
                and not body.drafted_id
                and (body.text.rstrip().endswith("?") or asks.asks_to_be_told(body.text))
            ):
                body = body.model_copy(update={"drafted_id": read.question.target.drafted_id})
        reply = await self._answer(body, viewer, previous, key, plan)
        if isinstance(reply, DiscoveryReply):
            # Discovery already saved the answer atomically with its own scoped state.
            return reply
        if read is not None and body.text is not None and not isinstance(reply, NoSuchWorkflow):
            state = task_state_of(reply, body.text, plan)
            if state is not None:
                side = (
                    read.question is not None
                    and not released
                    and _operates(viewer)
                    and isinstance(reply, QuestionReply)
                    and reply.draft_focus == read.question.target
                )
                if side:
                    state = replace(state, started_here=True)
                saved = await self._task_states.keep(read, state, answering=side)
                if side and saved is None:
                    return _stale_question()
                if saved is None:
                    log.info("A late Planner answer left the chat's newer task state as it was")
                if isinstance(reply, SetupCardReply):
                    editable = (
                        saved is not None
                        and isinstance(state.plan, CurrentPlan)
                        and not state.plan.partial
                        and _operates(viewer)
                    )
                    return reply.model_copy(update={"chat_editable": editable})
        return reply

    async def _follow_up(
        self, body: AnswerIn, viewer: Principal, read: TaskRead, text: str, states: TaskStates
    ) -> PlannerReply | None:
        question = read.question
        if body.answering is not None and (
            not _operates(viewer)
            or question is None
            or body.answering != question.target
            or (body.drafted_id is not None and body.drafted_id != question.target.drafted_id)
        ):
            return _stale_question()
        if question is None or not _operates(viewer):
            if (
                not body.drafted_id
                and (
                    read.state is None
                    or (
                        read.state.kind == "reply"
                        and read.state.plan is None
                        and not read.state.answer
                    )
                )
                and (name := bare_calendar(text))
            ):
                return _plain_answer(f"What would you like to do with {name}?")
            return None
        if body.drafted_id and body.drafted_id != question.target.drafted_id:
            return None
        answer = answer_booking(text, question.words)
        if answer is None:
            return None
        if answer.action == "close":
            state = TaskState(request=text, kind="reply")
            reply: PlannerReply = _plain_answer(answer.text)
        else:
            state = TaskState(
                request=question.words, kind="question", plan=question.target, started_here=True
            )
            reply = QuestionReply(text=answer.text, looked_at=[], draft_focus=question.target)
        if await states.keep(read, state, answering=True) is None:
            return _stale_question()
        return reply

    @staticmethod
    async def _task_read(states: TaskStates, body: AnswerIn, viewer: Principal) -> TaskRead | None:
        """The chat's task state, for typed words in a chat. A chip and a message without a chat
        follow on from nothing, and keep nothing."""
        if body.text is None or body.chat is None:
            return None
        return await states.read(owner_of(viewer, body.chat))

    async def _answer(
        self,
        body: AnswerIn,
        viewer: Principal,
        previous: PreviousIn | None,
        key: str | None,
        plan: CurrentPlan | None = None,
    ) -> PlannerReply | NoSuchWorkflow:
        """The answer, with `previous` as the turn before."""
        if body.text is not None and body.drafted_id is not None:
            return await self._about_the_draft(
                body.text, body.drafted_id, viewer, previous, body.chat
            )
        if body.discovery is not None:
            assert self.discovery and key and body.chat and body.text
            text = body.text

            async def interpret(context: DiscoveryContext) -> TypedAnswer:
                return await self._typed(
                    text, viewer, None if context.plan else previous, body.chat, discovery=context
                )

            return await self.discovery.turn(
                viewer, body.chat, body.discovery, text, key, previous, interpret
            )
        if (
            body.text is not None
            and DRAFT_WORDS.search(body.text)
            and not YES_WORDS.search(body.text)
            and self._drafted is not None
        ):
            return await self._draft(body.text, viewer, self._drafted, key=key)
        if body.text is not None and N8N_WORD.search(body.text) and not YES_WORDS.search(body.text):
            return self._n8n(viewer)
        operator = Role.OPERATOR in viewer.roles
        decided = None if operator or body.text is None else past_decisions(body.text)
        if decided is not None:
            return decided
        drafted: list[PartView] = []
        if body.text is not None:
            typed = await self._typed(body.text, viewer, previous, body.chat, plan=plan)
            reply, task, drafted = typed.reply, typed.task, typed.parts
        else:
            assert body.intent is not None
            reply, task = await self._intent(body.intent, body.use_case_id), False
        if isinstance(reply, NoSuchWorkflow):
            return reply
        if operator:
            # A follow-up the runtime composed into the whole request is drafted from that,
            # never from the follow-up's words alone (ADR 0083).
            words = reply.request or body.text
            correcting = plan is not None and reply.request is not None
            if (
                not correcting
                and self._drafted is not None
                and words is not None
                and to_the_drafter(reply, task)
            ):
                text = body.text or words
                if fixes_the_stopped_run(previous, text):
                    return WhyStoppedReply(
                        use_case_id=None, parts=[_done(text)], trace_id=reply.trace_id
                    )
                if plan is not None and not reply.request:
                    # The general reader sees the latest sentence alone. While a card is
                    # active, that sentence cannot safely define another draft.
                    return FreeReply(
                        text=(
                            f"I’m still working on “{plan.name}”. Which part of that plan "
                            "should change? For a separate task, choose New chat."
                        ),
                        form="answer",
                        context="plan",
                        choices=[],
                        offer=None,
                        looked_at=[],
                        about=[],
                        software=None,
                        trace_id=reply.trace_id,
                    )
                if not only_a_yes(text):
                    drafted = _draft_parts(reply, words, drafted)
                    left_out = left_out_of(drafted)
                    started = await self._draft(words, viewer, self._drafted, left_out, key)
                    return started.model_copy(update={"trace_id": reply.trace_id, "parts": drafted})
            return self._offer_draft(reply, words)
        return questions_only(reply, body.text).model_copy(update={"trace_id": reply.trace_id})

    async def _about_the_draft(
        self,
        text: str,
        drafted_id: str,
        viewer: Principal,
        previous: PreviousIn | None,
        chat: str | None,
    ) -> PlannerReply:
        """A question about the drafted workflow open for a change (C04), which code in the
        Portal told from a change. The Planner reads it with that drafted workflow in the facts,
        as anyone may read one, and only reads: the runtime is told nothing may change, and an
        answer that would do anything is the fixed text instead, so nothing is drafted, edited,
        paused or deployed. A drafted workflow that isn't there leaves the facts as they are."""
        view = None if self._drafted is None else await self._drafted.view(drafted_id, viewer)
        if view is None:
            return QuestionReply(
                text="I can’t find that draft. Open it again from Workflows.", looked_at=[]
            )
        typed = await self._typed(text, viewer, previous, chat, open_draft=draft_fact(view))
        reply = typed.reply
        if isinstance(reply, QuestionReply) and self._task_states is not None and chat:
            target = DraftFocus(drafted_id=view.drafted_id, revision=view.revision)
            return reply.model_copy(update={"draft_focus": target})
        return reply

    async def _draft(
        self,
        text: str,
        viewer: Principal,
        drafted: DraftedWorkflows,
        left_out: Sequence[str] = (),
        key: str | None = None,
    ) -> PlannerReply:
        """Answered by the platform, never a model: only an Operator may draft, and the drafter
        starts on the words unchanged (ADR 0051, flow step 1). A request that names approval goes
        to the runtime first, which refuses only own work and answers a request to turn approval
        off (ADR 0061, section 6). `left_out` is what the Planner crossed, kept with the draft."""
        if Role.OPERATOR not in viewer.roles:
            return OperatorsReply(parts=[_cross(text, "operators")])
        outcome, created = await drafted.start_once(
            viewer, text, key, same_words_within=SAME_WORDS_WITHIN, left_out=left_out
        )
        match outcome:
            case DraftRefused(words=words):
                return DraftStartedReply(drafted_id=None, refused=words)
            case started:
                target = (
                    DraftFocus(drafted_id=started.drafted_id, revision=started.revision)
                    if created and self._task_states is not None
                    else None
                )
                return DraftStartedReply(
                    drafted_id=started.drafted_id, refused=None, draft_focus=target
                )

    def _offer_draft(self, reply: PlannerReply, text: str | None) -> PlannerReply:
        """A card from our blocks gains Build it with any n8n block (ADR 0057, item 4). A can't
        here answers words that ask for nothing to be built, as "Can you send emails?", because
        a task's can't went to the drafter, so it offers nothing to build."""
        if self._drafted is None or text is None or not isinstance(reply, SetupCardReply):
            return reply
        # A preview stays in this chat. A reminder is offered only after the person
        # chose its contents and when it runs. No partial turn reaches the drafter.
        if any(c.blocks_delivery for c in reply.constraints):
            return reply
        ticket = reply.ticket
        if ticket and not (
            ticket.reminder
            and ticket.project
            and ticket.title
            and ticket.has_time
            and reply.request
        ):
            return reply
        return reply.model_copy(update={"draft_words": text})

    async def _intent(
        self, intent: Intent, use_case_id: str | None
    ) -> PlannerReply | NoSuchWorkflow:
        match intent:
            case "abilities":
                return AbilitiesReply()
            case "setup_ideas":
                return IdeasReply()
            case "needs_me":
                return NeedsMeReply()
            case "decided":
                return DecidedReply(only=None)
            case "check_workflows":
                return CheckWorkflowsReply(use_case_id=None)
            case "why_stopped":
                if (
                    use_case_id is not None
                    and await self._workflows.get_use_case(use_case_id) is None
                ):
                    return NoSuchWorkflow()
                return WhyStoppedReply(use_case_id=use_case_id)

    async def _typed(
        self,
        text: str,
        viewer: Principal,
        previous: PreviousIn | None,
        chat: str | None,
        open_draft: DraftFact | None = None,
        plan: CurrentPlan | None = None,
        discovery: DiscoveryContext | None = None,
    ) -> TypedAnswer:
        """The answer to typed words, whether the runtime's reading found they ask for a task
        (ADR 0057), and its parts as a draft would take them (`as_drafted`). An offline answer
        found none. With an open draft, the words are a question about it, and the answer only
        reads (`only_reads`)."""
        reads_only = open_draft is not None
        earlier = (
            None if previous is None else PreviousTurn(**previous.model_dump(exclude={"trace_id"}))
        )
        key = self._pseudonym_key
        person = None if key is None else pseudonym(key, viewer.user_id)
        trace = TurnTrace(id=self._trace_ids.new(viewer.user_id), chat=chat, person=person)
        not_ready = await self._not_ready_here()
        try:
            async with asyncio.timeout(ANSWER_LIMIT_SECONDS):
                facts = await self._facts.read(viewer, text)
                if reads_only:
                    facts = facts.model_copy(update={"open_draft": open_draft})
                elif discovery is not None:
                    facts = facts.model_copy(update={"discovery": discovery})
                elif plan is not None:
                    if self._approval_control is not None:
                        mode = choice_of(await self._approval_control.state())
                        plan = plan.model_copy(update={"approval": mode})
                    facts = facts.model_copy(update={"current_plan": plan})
                result = await self._answers.answer(
                    text,
                    facts,
                    earlier,
                    changes_workflows=Role.OPERATOR in viewer.roles and not reads_only,
                    trace=trace,
                    not_ready_here=not_ready,
                )
        except TimeoutError:
            log.warning("The Planner's answer took longer than %g seconds", ANSWER_LIMIT_SECONDS)
            return TypedAnswer(offline("too_slow"))
        match result:
            case NoModel():
                return TypedAnswer(offline("no_model", may_change_settings(viewer.roles)))
            case RuntimeDown(detail=detail):
                log.warning("The Planner's answer fell back to the offline answer: %s", detail)
                return TypedAnswer(offline("trouble"))
            case ModelProblem(reason=reason):
                log.warning("The Planner's answer fell back to the offline answer: %s", reason)
                failing = await self._model_failing() if reason == "failed" else None
                if failing is not None:
                    return TypedAnswer(
                        model_failing(
                            failing,
                            Role.OPERATOR in viewer.roles,
                            may_change_settings(viewer.roles),
                        ),
                    )
                why: FixedFallback = (
                    "model_refused"
                    if reason in REFUSED_REASONS
                    else "too_slow"
                    if reason == "too_slow"
                    else "trouble"
                )
                return TypedAnswer(offline(why, may_change_settings(viewer.roles)))
            case Answered(answer=answer, parts=parts, asks_for_a_task=task, request=composed):
                if discovery and discovery.plan and not result.discovery:
                    # An older or unavailable interpreter cannot turn a correction
                    # into an operation on a different workflow.
                    answer, task = only_reads(answer), False
                if reads_only:
                    answer, task = only_reads(answer), False
                reply = await self._finish(answer, viewer)
                parts_seen = [_part_view(p) for p in parts]
                seen = reply.model_copy(
                    update={"parts": parts_seen, "trace_id": trace.id, "request": composed}
                )
                return TypedAnswer(seen, task, [as_drafted(p) for p in parts], result.discovery)

    async def _finish(self, answer: PlannerAnswer, viewer: Principal) -> PlannerReply:
        match answer:
            case SetupCardAnswer(name=name, rows=rows, also=also, ask_before_writes=ask):
                return SetupCardReply(
                    name=await self._free(name),
                    rows=_rows(rows),
                    similar=await self._similar(name, ask),
                    also=await self._rest(also, viewer),
                    ask_before_writes=ask,
                    constraints=list(answer.constraints),
                    ticket=answer.ticket,
                )
            case PartAnswer(name=name, rows=rows, cant=cant, ask_before_writes=ask):
                return PartReply(
                    name=await self._free(name),
                    rows=_rows(rows),
                    cant=[_cant_row(c) for c in cant],
                    similar=await self._similar(name, ask),
                    ask_before_writes=ask,
                    constraints=list(answer.constraints),
                )
            case CantAnswer(cant=cant, alternative=alternative):
                return CantReply(
                    cant=[_cant_row(c) for c in cant],
                    alternative=await self._alternative(alternative, viewer),
                )
            case WatchlistAnswer() as watch:
                return await self._watch(watch, viewer)
            case WhichSoftwareAnswer(word=word):
                return WhichSoftwareReply(word=word)
            case RefusedAnswer(reason=reason, said=said, rest=rest):
                return RefusedReply(reason=reason, said=said, rest=rest)
            case CheckWorkflowsAnswer(workflow_words=words):
                return CheckWorkflowsReply(use_case_id=await self._which(words))
            case WhyStoppedAnswer(workflow_words=words):
                return WhyStoppedReply(use_case_id=await self._which(words))
            case NeedsMeAnswer():
                return NeedsMeReply()
            case AbilitiesAnswer(how_to_start=how_to_start):
                return AbilitiesReply(how_to_start=how_to_start)
            case QuestionAnswer(text=text, looked_at=looked_at, about_software=software):
                return QuestionReply(text=text, looked_at=looked_at, about_software=software)
            case FreeReplyAnswer(form=form, text=text, choices=choices, offer=offer):
                operator = Role.OPERATOR in viewer.roles
                return FreeReply(
                    context=answer.context,
                    approver_help=answer.approver_help
                    if form == "answer" and not operator and Role.APPROVER in viewer.roles
                    else None,
                    form=form,
                    text=text,
                    choices=list(choices),
                    offer=ReplyOfferView(capability=offer.capability, request=offer.request)
                    if offer is not None and operator
                    else None,
                    looked_at=list(answer.looked_at),
                    about=[ReplyAboutView(section=a.section, name=a.name) for a in answer.about],
                    offered=list(answer.offered),
                    software=answer.software,
                )
            case DidntFollowAnswer():
                return DidntFollowReply()
            case EditAnswer() as edit:
                return await self._edit(edit)
            case PauseAnswer() | ResumeAnswer():
                return await self._switch(answer, viewer)
            case RemoveSoftwareAnswer() as removal:
                return await self._removal(removal)
            case ExplainAnswer(workflow_words=words):
                return await self._explain(words)

    @staticmethod
    def _n8n(viewer: Principal) -> N8nReply:
        """Answered by the platform, never the model: who may open n8n is a rule, not a guess."""
        approver = Role.APPROVER in viewer.roles
        return N8nReply(said=NOT_IN_N8N if viewer.n8n_access else no_access_words(approver))

    async def _alternative(
        self, alternative: SetupCardAnswer | WatchlistAnswer | None, viewer: Principal
    ) -> SetupCardReply | WatchlistReply | None:
        match alternative:
            case None:
                return None
            case SetupCardAnswer(name=name, rows=rows, ask_before_writes=ask, constraints=kept):
                return SetupCardReply(
                    name=await self._free(name),
                    rows=_rows(rows),
                    similar=await self._similar(name, ask),
                    ask_before_writes=ask,
                    constraints=list(kept),
                )
            case WatchlistAnswer() as watch:
                return await self._watch(watch, viewer)

    async def _watch(self, watch: WatchlistAnswer, viewer: Principal) -> WatchlistReply:
        return WatchlistReply(
            word=watch.word,
            software=watch.software,
            already_listed=await self._listed(watch.software),
            also=await self._rest(watch.also, viewer),
            covers=watch.covers,
        )

    async def _rest(
        self, also: SetupCardAnswer | PartAnswer | CantAnswer | None, viewer: Principal
    ) -> SetupCardReply | PartReply | CantReply | None:
        """The card for the rest of a request, offered after the answer's own."""
        if also is None:
            return None
        rest = await self._finish(also, viewer)
        return rest if isinstance(rest, SetupCardReply | PartReply | CantReply) else None

    async def _listed(self, software: str | None) -> ListedSoftware | None:
        if software is None:
            return None
        view = await self._watchlist.view()
        if view is None:
            return None
        wanted = _norm(software)
        return next(
            (
                ListedSoftware(software_id=s.id, name=s.name)
                for s in view.software
                if _norm(s.name) == wanted
            ),
            None,
        )

    async def _removal(self, removal: RemoveSoftwareAnswer) -> RemoveSoftwareReply:
        """The runtime names the matches as the watchlist spells them, so each is found by its exact
        name."""
        view = await self._watchlist.view()
        held = view.software if view is not None else []
        return RemoveSoftwareReply(
            software=removal.software,
            matches=[
                RemovalMatch(software_id=s.id, name=s.name, source=s.source.ref)
                for s in held
                if s.name in removal.watched_as
            ],
            watched=[s.name for s in held],
        )

    async def _explain(self, words: str | None) -> ExplainReply | CheckWorkflowsReply:
        """Words that name no workflow, as "what does my workflow do?", explain the only one
        when there is one. Explaining changes nothing, so there is nothing to pick. With no
        workflow at all, the answer is that they have none, never an empty choice."""
        named = await self._named(words, None)
        if named.one is None and named.missing is None and not named.several:
            return CheckWorkflowsReply(use_case_id=None)
        only = named.several[0] if named.missing is None and len(named.several) == 1 else None
        one = named.one or only
        several = [] if one is not None else named.several
        return ExplainReply(
            use_case_id=None if one is None else one.use_case_id,
            name=None if one is None else one.name,
            missing=named.missing,
            choices=[ExplainChoice(use_case_id=u.use_case_id, name=u.name) for u in several],
            in_focus=words is None or not _own_words(words, keep_check=True),
        )

    async def _use_cases(self) -> list[UseCaseView]:
        return (await self._workflows.list_use_cases()).use_cases

    async def _free(self, name: str) -> str:
        """The name a card sets its workflow up under: the one asked for, or the next free number
        after it, as the set-up names it, so the card and the workflow it sets up say the same."""
        return free_name(name, await self._workflows.names_in_use())

    async def _similar(self, name: str, ask_before_writes: bool) -> SimilarWorkflow | None:
        """The workflow they already have that is the one they ask for: the same name, and it
        watches a GitHub repository, as a release check does. A same-named workflow that watches
        none may do something else, and one that asks an Approver on each run is not one asked
        for without approval, so their request is set up as they asked."""
        wanted = _norm(name)
        named = [
            u
            for u in await self._use_cases()
            if u.template != SOFTWARE_WATCHLIST.key
            and _norm(u.name) == wanted
            and (ask_before_writes or not any(b.kind == "approval" for b in u.plan))
        ]
        if not named:
            return None
        repos = {
            card.card_id: [i.name for i in card.inputs if i.kind == "github_repo"]
            for card in (await self._workflows.list_cards()).cards
        }
        return next(
            (
                SimilarWorkflow(use_case_id=u.use_case_id, name=u.name)
                for u in named
                if any(a.values.get(i) for a in u.agents for i in repos.get(a.card_id, []))
            ),
            None,
        )

    async def _which(self, words: str | None) -> str | None:
        """The workflow a name means, when exactly one matches. Null when none or several do."""
        if words is None:
            return None
        matched = await self._matching(words, None)
        return matched[0].use_case_id if len(matched) == 1 else None

    async def _matching(self, words: str, software: str | None) -> list[UseCaseView]:
        """The workflows the words name, by whole words: the one called that, else the Software
        watchlist for the check of a software on it, as "the React check", else each whose whole
        name the words hold, else each that has every one of the words, little words and "check"
        aside. The watchlist's own words name it too."""
        cases = await self._use_cases()
        wanted = _norm(words)
        exact = [u for u in cases if _norm(u.name) == wanted]
        held = _held_in(cases, wanted)
        own = _own_words(words)
        watchlist = [u for u in cases if u.template == SOFTWARE_WATCHLIST.key]
        watched = await self._listed(software) if software is not None else None
        if not exact and watched is not None and own <= _own_words(software or ""):
            return watchlist
        every = _own_words(words, keep_check=True)
        found = (
            exact
            or held
            or [u for u in cases if every and every <= _own_words(u.name, keep_check=True)]
            or [u for u in cases if own and own <= _own_words(u.name)]
        )
        if found:
            return found
        if (own and own <= WATCHLIST_WORDS) or watched is not None:
            return watchlist
        return []

    async def _named(self, words: str | None, software: str | None) -> _Named:
        """The workflows the request's words name, by whole words."""
        named = words if words is not None and _own_words(words, keep_check=True) else None
        matched = [] if named is None else await self._matching(named, software)
        missing = named if named is not None and not matched and _own_words(named) else None
        # "it", or "the check" that fits none, names no workflow: they pick from every one.
        several = matched if matched else [] if missing is not None else await self._use_cases()
        one = matched[0] if len(matched) == 1 else None
        return _Named(one=one, missing=missing, several=[] if one is not None else several)

    async def _edit(self, edit: EditAnswer) -> EditReply:
        """The change proposed, for the workflow its words name. The after is the saved schedule
        with the change made. Nothing is saved here."""
        named = await self._named(edit.workflow_words, edit.software)
        one = None if named.one is None else _choice(named.one, edit)
        return EditReply(
            use_case_id=None if one is None else one.use_case_id,
            name=None if one is None else one.name,
            watchlist=one is not None and one.watchlist,
            missing=named.missing,
            software=edit.software,
            choices=[_choice(u, edit) for u in named.several],
            before=None if one is None else one.before,
            after=None if one is None else one.after,
            hour=None if edit.schedule is None else edit.schedule.hour,
            cant=edit.cant,
            holds_save=edit.holds_save,
            leaves_out_days=edit.leaves_out_days,
        )

    async def _switch(
        self, answer: PauseAnswer | ResumeAnswer, viewer: Principal
    ) -> PauseReply | ResumeReply:
        """Pauses or resumes the one workflow the words name, for an Operator. The words are
        matched to workflow names first. A watched software's check is also the Software
        watchlist's, which checks every software on it, so when it fits it is offered beside the
        workflow, never paused for them. Several matches, or "it", change nothing either: they
        picks one."""
        pausing = isinstance(answer, PauseAnswer)
        reply = PauseReply if pausing else ResumeReply
        named = await self._named(answer.workflow_words, None)
        listed = await self._watchlist_of(answer.software)
        one = named.one
        if one is not None and listed is None and _operates(viewer):
            move = self._workflows.pause_use_case if pausing else self._workflows.resume_use_case
            moved = await move(one.use_case_id, viewer, "chat")
            # When n8n could not take the change, nothing changed, and they are offered the
            # workflow again to try once more.
            if isinstance(moved, UseCaseView):
                return reply(
                    use_case_id=moved.use_case_id,
                    name=moved.name,
                    already=one.state == ("paused" if pausing else "on"),
                    missing=None,
                    choices=[],
                )
        several = [one] if one is not None else named.several
        offered = [u for u in several if listed is None or u.use_case_id != listed.use_case_id]
        offered += [] if listed is None else [listed]
        return reply(
            use_case_id=None,
            name=None,
            already=False,
            missing=named.missing if listed is None else None,
            choices=[_switch_choice(u) for u in offered],
        )

    async def _watchlist_of(self, software: str | None) -> UseCaseView | None:
        """The Software watchlist, when the software is on it."""
        if software is None or await self._listed(software) is None:
            return None
        cases = await self._use_cases()
        return next((u for u in cases if u.template == SOFTWARE_WATCHLIST.key), None)

    async def check_part(self, body: CheckPartIn) -> PartChecked | RegistryUnavailable:
        checked = await self._answers.check_part(body.kind, body.text, await self._not_ready_here())
        match checked:
            case RuntimeDown():
                return RegistryUnavailable()
            case PartCantDo(note=note, needs=needs, system=system):
                return PartCheckCantDo(note=note, needs=needs, system=system)
            case _:
                return PartCheckFits()

    async def capabilities(self) -> CapabilitiesView | RegistryUnavailable:
        registry = await self._registry.get()
        if isinstance(registry, RuntimeDown):
            return RegistryUnavailable()
        checks: dict[ConnectionId, ConnectionCheck] = {
            c.id: c for c in await self._connections.view()
        }
        uses = await self._cards_by_tool()
        return CapabilitiesView(
            capabilities=[
                _capability(spec, checks, uses, self._ready_here) for spec in registry.capabilities
            ],
            examples=[_example(e) for e in registry.examples],
        )

    async def _model_failing(self) -> ConnectionCheck | None:
        """The AI model as Settings shows it, when the provider fails its calls. Read after the
        runtime's answer, which told it what this request's calls found, so a call that failed
        alone says nothing here, as it says nothing on Settings."""
        return next((c for c in await self._connections.view() if calls_failing(c)), None)

    async def _not_ready_here(self) -> list[str]:
        """The registry's Ready lines that aren't ready here, by the rule What it can do and What I
        can do read, so the Planner never says it can do one. Nothing when the registry can't be
        read, as the Planner's answer then can't be either."""
        view = await self.capabilities()
        if isinstance(view, RegistryUnavailable):
            return []
        return [c.id for c in view.capabilities if c.state in ("needs_setup", "down")]

    async def _cards_by_tool(self) -> dict[str, list[str]]:
        uses: dict[str, list[str]] = {}
        for card in (await self._workflows.list_cards()).cards:
            for tool in card.tools:
                if card.card_id not in uses.setdefault(tool, []):
                    uses[tool].append(card.card_id)
        return uses


@dataclass(frozen=True)
class _Named:
    """What a request's words name: the one workflow they match, the words when they name a
    workflow the person doesn't have, or the workflows to pick from when not exactly one matched."""

    one: UseCaseView | None
    missing: str | None
    several: list[UseCaseView]


def _operates(viewer: Principal) -> bool:
    return Role.OPERATOR in viewer.roles


def _switch_choice(use_case: UseCaseView) -> SwitchChoice:
    return SwitchChoice(
        use_case_id=use_case.use_case_id,
        name=use_case.name,
        state=use_case.state,
        watchlist=use_case.template == SOFTWARE_WATCHLIST.key,
    )


def _example(example: ExampleSpec) -> ExampleView:
    return ExampleView(text=example.text, kind=example.kind, needs=list(example.needs))


def _capability(
    spec: CapabilitySpec,
    checks: dict[ConnectionId, ConnectionCheck],
    uses: dict[str, list[str]],
    ready_here: frozenset[str] = frozenset(),
) -> CapabilityView:
    own = checks.get(spec.connection) if spec.connection else None
    agents = list(dict.fromkeys(card for tool in spec.tools for card in uses.get(tool, [])))
    state: CapabilityState = spec.state
    why, cant, platform = spec.why, spec.cant, spec.platform
    fix = None
    last_ok_at = own.last_ok_at if own else None
    if spec.state == "planned" and spec.id in ready_here:
        state, why, cant, platform = "ready", None, None, True
    if state == "ready":
        needed = [c for c in (own, checks.get("model") if spec.needs_model else None) if c]
        broken = next((c for c in needed if c.state not in ("working", "not_checked")), None)
        if broken is not None:
            state = "needs_setup" if broken.state == "not_set_up" else "down"
            why, fix, last_ok_at = broken.problem, broken.fix, broken.last_ok_at
    return CapabilityView(
        id=spec.id,
        plain=spec.plain,
        kind=spec.kind,
        system=spec.system,
        state=state,
        cant=cant,
        short=spec.short,
        instead=spec.instead,
        drafter_does=spec.drafter_does,
        why=why,
        fix=fix,
        connection=spec.connection,
        last_ok_at=last_ok_at,
        needs_model=spec.needs_model,
        platform=platform,
        focus=spec.focus,
        tools=list(spec.tools),
        agents=agents,
    )
