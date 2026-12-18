import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

from platform_api.builder.templates import VERSION_PATTERN
from platform_api.orchestration import (
    AT_PATTERN,
    PACKAGE_VERSION_PATTERN,
    ApprovalChoice,
    CardToolId,
    Day,
    Grade,
    InputKind,
    LiveCheckFixBy,
    RiskBecause,
    RiskLevel,
    RowKind,
    RowState,
    ScheduleHold,
    Status,
    ToolId,
    ToolKind,
)
from platform_api.shared import ApprovalId, RunId, SoftwareId, UseCaseId, UserId
from platform_api.wire import (
    MAVEN_COORDINATE_PATTERN,
    NPM_PACKAGE_PATTERN,
    FoundBy,
    PackageKind,
    RepoName,
    SourceKind,
    WireIn,
    WireModel,
)
from platform_api.wire import FailureReason as FailureReasonName
from platform_api.wire import RunOutcome as RunOutcomeName
from platform_api.wire import RunState as RunStateName

type BlockKind = Literal["agent", "approval", "write_action", "step"]
"""What a step of a run's line is: an agent, the approval step, a write, or step, any other
block of a workflow drawn from its n8n blocks, such as our Read and Tell or one of n8n's own."""


class BlockView(WireModel):
    key: str
    name: str
    description: str
    kind: BlockKind
    approvers: int | None = Field(
        default=None,
        description="On a workflow's Ask an Approver step: how many Approvers decide, "
        "one after the other. Null on every other step, and in a template's list.",
    )
    only_when_proposed: bool | None = Field(
        default=None,
        description="On an Ask an Approver step drawn from the workflow's own blocks: true when "
        "it asks only on a run that proposes a change, as every path to it passes a block that "
        "proposes. A run that proposes nothing leaves it by Nothing to change, and nobody is "
        "asked. Null on every other step.",
    )
    asks_above: int | None = Field(
        default=None,
        description="On an Ask an Approver step drawn from the workflow's own blocks: it asks "
        "only when a run holds more than this many records. Null when it asks on each run (ADR "
        "0070, section 5).",
    )
    number_unused: str | None = Field(
        default=None,
        description="Why an Ask an Approver step with a number asks on each run all the same, "
        "naming the block that is why, in words to show. Null on every other step.",
    )


class ParamSpec(WireModel):
    name: str
    description: str
    example: str


class TemplateView(WireModel):
    key: str
    name: str
    description: str
    blocks: list[BlockView]
    params: list[ParamSpec]


class TemplateList(WireModel):
    templates: list[TemplateView]


class CreateUseCase(WireIn):
    template: str
    name: str
    instruction: str
    params: dict[str, str]


type N8nBlockKind = Literal[
    "schedule",
    "start",
    "manual",
    "error",
    "record",
    "read",
    "agent",
    "propose",
    "ask",
    "write",
    "tell",
    "report",
    "branch",
    "merge",
    "end",
    "other",
    "off",
]


class N8nExitView(WireModel):
    exit: str | None = Field(
        description="Which way out: true or false for an IF, the name of an Ask an Approver exit "
        "(No answer, Yes, No, Nothing to change), or null for a block with one way out."
    )
    to: str = Field(description="The block it leads to, by name.")


type N8nBadge = Literal["ours", "n8n"]


class N8nBlockView(WireModel):
    name: str = Field(description="The block's name, as n8n, the canvas and the run line show it.")
    kind: N8nBlockKind = Field(
        description="What the block does: schedule, start (Start from the Portal), manual and "
        "error start a run; record (Record the run), read, agent, propose, ask (Ask an Approver), "
        "write (Make the approved changes), tell and report are our blocks; branch (IF), merge "
        "and end (No Op) are n8n's; other is one of n8n's own blocks that shapes the data, reads a "
        "system, posts a notice or does something the checker can't describe, which runs once "
        "deployed, as its tag says; off is a block that can't run on this platform, as n8n never "
        "loads it or the platform holds it (ADR 0061)."
    )
    badge: N8nBadge = Field(
        default="ours",
        description="ours for a block of our node pack, which the sketch badges Our block; n8n "
        "for one of n8n's own, badged n8n block (ADR 0045, section 3).",
    )
    tag: str | None = Field(
        default=None,
        description="What one of n8n's own blocks does, by its class: Reads Jira, Posts in Slack, "
        "Shapes the data. Null for our blocks and n8n's flow blocks, and for a block that is off.",
    )
    next: list[N8nExitView] = Field(description="Where each of its exits leads.")


type BuildLineKind = Literal["status", "check", "note"]


class BuildLineView(WireModel):
    at: AwareDatetime = Field(
        description="When it happened, for replaying the lines with their real gaps."
    )
    kind: BuildLineKind = Field(
        description="status: what the builder was doing. check: a check that passed. note: what "
        "the safety checker changed."
    )
    text: str


class ApprovalStepView(WireModel):
    """The Ask an Approver step the Planner laid out before one write, as the set-up card's
    Approval step row shows it (ADR 0061, section 2)."""

    write: str = Field(description="The write block it stands before.")
    kept: bool = Field(
        description="It stands before the write on every path. The Planner lays it out and the "
        "Operator may remove it. Code never adds it back."
    )
    words: str
    from_words: bool = Field(
        default=False,
        description="The person's words asked for an approval, so the card marks the step From "
        "your words.",
    )


class UseCaseCreated(WireModel):
    """A Planner layout, kept as a Draft. The platform's n8n holds nothing of it until Deploy to
    live moves it there (ADR 0061)."""

    use_case_id: str
    version: int
    grade: Grade | None = Field(
        default=None,
        description="The safety checker's grade of the layout. Only a layout that can run is "
        "kept, so it is can_run whenever there is one.",
    )
    build_log: list[BuildLineView] = Field(
        default_factory=list[BuildLineView],
        description="What happened while it was laid out, in order, in the set-up card's words. "
        "Empty where the platform lays nothing out in n8n.",
    )
    blocks: list[N8nBlockView] = Field(
        default_factory=list[N8nBlockView],
        description="The layout's blocks in the order a run meets them. Empty where the platform "
        "lays nothing out in n8n.",
    )
    approval_steps: list[ApprovalStepView] = Field(
        default_factory=list[ApprovalStepView],
        description="One for each write, in the layout's order, with whether an Ask an Approver "
        "step stands before it. Empty when it writes nothing.",
    )


class UseCaseAgentView(WireModel):
    card_id: str
    card_version: int
    name: str
    values: dict[str, str]


type UseCaseState = Literal["draft", "on", "paused", "changed_outside"]
type OffBecause = Literal["system_moved", "changed_in_n8n"]
OFF: frozenset[UseCaseState] = frozenset({"paused", "changed_outside"})
"""The states that start no run until a person acts."""

type ClockTime = Annotated[str, Field(pattern=AT_PATTERN, examples=["09:00"])]


class UseCaseSchedule(WireModel):
    day: Day
    at: ClockTime
    time_zone: str
    owner_name: str | None = Field(
        description="The name of the schedule owner, who last saved it in the Portal or changed "
        "its time in n8n. Every scheduled run is their work too, so they can never "
        "approve one. Null for a schedule nobody saved in the Portal, such as one set in n8n's "
        "editor."
    )
    starts_as: UserId | None = Field(
        default=None,
        description="Who a scheduled run starts as: whoever put the version in use live (D5). "
        "Null for a draft, which starts none until someone deploys it, and for a version whose "
        "publisher the platform doesn't know, whose runs are refused.",
    )
    held: ScheduleHold | None = Field(
        default=None,
        description="Why the schedule starts no run: owner_removed when the owner has left the "
        "People list, owner_not_an_operator when they are no longer an Operator. An Operator "
        "takes it over by saving it again. Null while the owner can run it.",
    )
    held_words: str | None = Field(
        default=None,
        description="Why a held schedule starts no run, and how it runs again, in the words to "
        "show. Null while the owner can run it.",
    )


class RunStopView(WireModel):
    at: AwareDatetime = Field(
        description="When it last stopped: after a retry, the second stop. Needs you gives the "
        "same time."
    )
    what_happened: str = Field(
        description="Why it stopped, in the AI troubleshooter's one sentence, without the time."
    )


class LastRunView(WireModel):
    run_id: RunId
    state: RunStateName
    at: AwareDatetime = Field(description="When the run started.")
    test: bool = Field(
        description="True when a person started it with Do a check. False for Run now, a "
        "check of the watchlist and a run its schedule started."
    )
    declined_by: UserId | None = Field(
        description="Who declined it. Null unless the run was declined."
    )
    decline_reason: str | None = Field(
        description="Why it was declined, when the Approver gave a reason. Null otherwise."
    )
    approved_by: list[UserId] = Field(
        description="Who approved its request, in step order. On a declined run, those who "
        "approved before it was declined. Empty when nobody did."
    )
    proposed: int = Field(
        description="How many writes the run asked approval for. Counted only while the run waits "
        "for approval or after it was declined. 0 for a run that finished or stopped."
    )
    written: int = Field(description="How many writes the run made. 0 if none.")
    tickets: bool = Field(
        description="True when each of those writes is a ticket, so the Portal can say tickets "
        "rather than changes."
    )
    you_can_decide: bool = Field(
        description="True when the person asking may decide the approval this run waits for. False "
        "for any other run, and in an answer that is not for a person."
    )
    you_can_open: bool = Field(
        description="True when the run stopped and is in the Needs you of the person asking: an "
        "Operator whose work it is. False for any other run."
    )
    retryable: bool = Field(description="True when the run stopped and a retry may start it again.")
    reason: FailureReasonName | None = Field(
        description="Why a stopped run stopped. Null for any other run."
    )
    outcome: RunOutcomeName | None = Field(
        default=None,
        description="How a finished run ended: written, nothing_to_write, test_passed for a "
        "check that stopped before the approval step and wrote nothing, or may_have_changed "
        "when n8n's own blocks that could change data in another system ran, or the platform "
        "can't tell which ran, and the platform wrote nothing itself. Null until it succeeded.",
    )
    stop: RunStopView | None = Field(
        description="When and why a stopped run stopped, the words every place that names the "
        "stop says. Null for any other run."
    )


class KeyRenewedView(WireModel):
    system: str = Field(description="As the deploy record names it.")
    by: str = Field(description="Who renewed the key last, by name.")
    at: datetime


class WentLiveView(WireModel):
    """How a workflow's version in use went live, from its deploy record (ADR 0061)."""

    approval: Literal["approved", "off", "not_needed"] = Field(
        description="approved: an Approver approved its deploy. off: approval was off when "
        "Deploy to live was pressed, so no Approver was asked. not_needed: it only reads and "
        "reports, and the team chose Ask by risk, so it went live without one."
    )
    by: UserId = Field(
        description="approved: the Approver, or the last of two. off: who had turned approval off. "
        "not_needed: who pressed Deploy to live."
    )
    approvers: list[UserId] = Field(
        default_factory=list[UserId],
        description="approved: each Approver, in the order they said yes.",
    )
    off_since: AwareDatetime | None = Field(
        description="off: when approval was turned off. Null when approved."
    )


class LiveCheckView(WireModel):
    """A live workflow's write that no longer fits the real system, which a second reading a few
    minutes after the first confirmed (ADR 0067, section 4)."""

    words: str = Field(
        description="What no longer fits, in the words a run the check stops says: "
        '"Jira project SUP now needs Component on new tickets."'
    )
    fields: list[str] = Field(
        description="The required fields the write doesn't send, by the names Jira's answer gave "
        "them, each on one line and at most 60 characters. Text from Jira, for people to read. "
        "Empty when the problem isn't a field."
    )
    fix_by: LiveCheckFixBy = Field(
        description="Who can fix it (ADR 0067, section 8, as ADR 0066's 13 Dec amendment changed "
        "it). jira_admin: our own block, whose fields are set in code, so no change to the "
        "workflow can fix it; a Jira admin gives the field a default, takes it off the create "
        "screen, or lets the account create tickets there. platform_team: our own block, and "
        "Jira has no issue type by the name the platform's settings give. n8n_copy: one of n8n's "
        "own blocks, changed in the workflow's copy in n8n by someone the platform lets open it."
    )
    first_seen_at: AwareDatetime = Field(description="When a reading first found it.")
    confirmed_at: AwareDatetime = Field(
        description="When a second reading agreed, which put the row on Needs you."
    )
    checked_at: AwareDatetime = Field(description="When the reading these words are from was made.")
    stopped_run_id: RunId | None = Field(
        description="The run the live check stopped at its start, before anything ran. Home shows "
        "it as part of this row while it is in the person's stopped runs. Null when it stopped "
        "none since the last reading that fit."
    )


class RepositoryMoveView(WireModel):
    repository: str = Field(description="The name the version in use reads, in lower case.")
    moved_to: str = Field(description="Its name on GitHub now, as a run read it.")


class RenamingView(WireModel):
    """The open change Use react/react made (ADR 0065, amended 18 Dec 2026), in its own words."""

    change_id: str
    renames: list[RepositoryMoveView] = Field(
        description="Each repository the change reads by a new name, as the change holds it."
    )
    stage: Literal["to_deploy", "waiting", "deploying"] = Field(
        description="to_deploy: nobody pressed Deploy to live yet, or it has to be pressed again. "
        "waiting: it waits for an Approver. deploying: it is on its way to live."
    )
    moved_again: bool = Field(
        description="The repository moved again since the change was made, so it can't go live. "
        "It is discarded and made again."
    )


class Segment(WireModel):
    text: str
    quoted: bool = Field(
        description="A string from the plan or the document, such as a block's name or a "
        "notice's words. Show it in quotes, apart from code's own words."
    )


class MissedRunsView(WireModel):
    count: int = Field(
        description="How many times its schedule should have started a run and none started, "
        "since it was last turned on and within the last week. A run up to 15 minutes late "
        "counts, and a time less than 15 minutes ago isn't missed yet."
    )
    first_at: AwareDatetime = Field(description="The first of those times.")
    last_at: AwareDatetime = Field(description="The last of those times.")


class UseCaseView(WireModel):
    use_case_id: str
    version: int
    template: str
    name: str
    instruction: str
    params: dict[str, str]
    owner: UserId
    created_at: datetime
    state: UseCaseState = Field(
        description="on, paused until an Operator resumes it, draft until an Operator turns "
        "it on (ADR 0044), or changed_outside: someone changed it in the platform's n8n outside "
        "the platform, so the platform turned it off (ADR 0058, decision 5). A paused workflow "
        "starts no run, on its schedule or by hand. A draft never runs on its schedule, and by "
        "hand only a check, which stops before the approval step and writes nothing. One "
        "changed outside starts no run, and Resume does not turn it on: only a change through "
        "a copy in n8n, once an Approver says yes, does. A deleted workflow is not shown."
    )
    next_run_at: datetime | None = Field(
        description="When the workflow next runs on its own. Null while it is a draft, while it "
        "is paused, while its schedule is held because the owner can no longer run it, and for a "
        "workflow with no schedule."
    )
    schedule: UseCaseSchedule | None = Field(
        description="When it runs on its own, and who owns the schedule. Kept while it is a "
        "draft, paused or held. Null for a workflow with no schedule."
    )
    plan: list[BlockView] = Field(
        description="The blocks a run of this use case draws, in order. A template use case "
        "has its template's blocks. An agent use case has one agent block for each agent, "
        "then the approval gate and one write action for each kind of write."
    )
    agents: list[UseCaseAgentView] = Field(
        description="The agents of an agent use case, with the values they run with. "
        "Empty for a template use case."
    )
    last_run: LastRunView | None = Field(
        description="The newest run of this workflow, whatever its state. Null when it has "
        "never run."
    )
    needs_you: (
        Literal["approval", "stopped", "declined", "question", "unanswered", "fix"] | None
    ) = Field(
        default=None,
        description="Why this workflow is in the Needs you of the person asking, or null when it "
        "is not: an approval they may give, a run of theirs that stopped, a check an Approver "
        "declined, a question to answer, a request of theirs nobody answered, or a workflow that "
        "can't run and needs a fix. It holds exactly when their Home has a row for the workflow.",
    )
    left_out: list[str] = Field(
        description="The parts of the request it was set up without, in the person's own words "
        "(plan 4.6). Text for people to read: nothing runs from it."
    )
    blocks: list[N8nBlockView] = Field(
        default_factory=list[N8nBlockView],
        description="The blocks of this version's own workflow in n8n, in the order a run meets "
        "them, read from the workflow the platform keeps for the version. Empty for a workflow "
        "that runs on the shared n8n workflow.",
    )
    grade: Grade | None = Field(
        default=None,
        description="The safety checker's grade of the version in use, for a workflow n8n "
        "carries (ADR 0061, section 5). cant_run: it has a stop, such as a block that can't run "
        "on this platform or one at the platform's own address, so each run stops at its first "
        "block. can_run: it has none, risk notes or not. Null for a workflow on the shared n8n "
        "workflow.",
    )
    findings: list[str] = Field(
        default_factory=list[str],
        description="What the safety checker found in the version in use, in its words, one per "
        "stop or risk note. Empty when it found nothing.",
    )
    deleted_in_n8n_at: AwareDatetime | None = Field(
        default=None,
        description="When the platform found its workflow deleted in n8n. It runs no more, and "
        "its runs and versions are kept (ENGINE-PLAN D7). Null while n8n has it.",
    )
    moving_to_n8n: bool = Field(
        default=False,
        description="True while it still runs on the shared n8n workflow only because a run of "
        "it has not ended. It moves to an n8n workflow of its own once that run ends "
        "(ENGINE-PLAN 2.6).",
    )
    move_refused: str | None = Field(
        default=None,
        description="Why it is still on the shared n8n workflow and so starts no scheduled run, "
        "in plain words with what to do: a step the safety checker refused, or n8n not taking "
        "it yet. Null once it moved, and while it only waits for a run to end.",
    )
    start_refused: str | None = Field(
        default=None,
        description="Why neither Run now nor a check can start it, in words to show: the "
        "version in use has no Start from the Portal block. Null when they can.",
    )
    test_run_refused: str | None = Field(
        default=None,
        description="For a draft, why check would make no run, in words to show, as the press "
        "would answer: the reason first, then what to do. A draft is test-run by Deploy to live, "
        "and again by an Operator for 7 days after that deploy's check failed (ADR 0061, "
        "amended 6 Dec 2026). Null when check would start, and for a workflow that isn't a "
        "draft. The Portal offers check only when this is null, and Deploy to live otherwise.",
    )
    test_run_passed: str | None = Field(
        default=None,
        description="For a draft whose newest check by an Operator passed, after its "
        "deploy's check failed, what to show in place of the failed deploy's words: a pass "
        "puts nothing live (ADR 0061, amended 6 Dec 2026). Null otherwise.",
    )
    made_in_n8n_by: UserId | None = Field(
        default=None,
        description="Who made it in n8n, for a workflow made in n8n and then set up from "
        "Workflows (ENGINE-PLAN E15). Change it in n8n: its runs are their work, so they never "
        "approve them. Null for a workflow the Planner laid out.",
    )
    made_words: str | None = Field(
        default=None,
        description="Who made it, in the words the line under its note's heading in n8n says it "
        "with, for a workflow a person built in n8n's editor, where nobody asked for "
        "anything. Null for one made from someone's words, whose page shows those words.",
    )
    changed_outside: list[str] = Field(
        default_factory=list[str],
        description="While state is changed_outside, what n8n ran differs in from the version an "
        "Approver approved, in plain words, one per line. Its versions are as the platform kept "
        "them: the change made in n8n is never kept as a version. For a system that moved "
        "(turned_off system_moved), what moved, with no step: the deploy-again answer names it. "
        "Empty otherwise.",
    )
    drafted_id: str | None = Field(
        default=None,
        description="While it is a draft that a drafted workflow set up, as one whose deploy's "
        "check failed: that drafted workflow, whose Deploy to live "
        "(POST /api/v1/drafted-workflows/{drafted_id}/deploy) puts it live. Null otherwise, as "
        "for a Planner layout, whose Deploy to live is "
        "POST /api/v1/use-cases/{use_case_id}/deploy.",
    )
    digest: str | None = Field(
        default=None,
        description="The digest of the version it draws (ADR 0051, section 3). Deploy to live on "
        "its page sends it back, and the press is refused unless that is the version it would put "
        "live. Null for a workflow with no version in n8n's form.",
    )
    repositories_moved: list[str] = Field(
        default_factory=list[str],
        description="While it is on, one line for each GitHub repository its version in use reads "
        'that moved since it was approved, as a run read it: "facebook/react moved to '
        "react/react.\" It still reads the same repository, by GitHub's id (ADR 0065). Empty "
        "otherwise.",
    )
    repository_moves: list[RepositoryMoveView] = Field(
        default_factory=list["RepositoryMoveView"],
        description="The same moves as repositories_moved, by name, for Use react/react on Needs "
        "you (ADR 0065, amended 18 Dec 2026). Empty otherwise.",
    )
    renaming: RenamingView | None = Field(
        default=None,
        description="While it is on, the open change that reads each moved repository by its new "
        "name, on its way to live. Null otherwise.",
    )
    live_check: LiveCheckView | None = Field(
        default=None,
        description="While it is on, a write of its version in use that the daily live check "
        "found no longer fits, confirmed by a second reading (ADR 0067, section 4), with who can "
        "fix it. A reading that fits clears it. Null otherwise.",
    )
    turned_off: OffBecause | None = Field(
        default=None,
        description="While state is changed_outside, why the platform turned it off: "
        "system_moved, a system its deploy record names has another address or account now, so "
        "GET /api/v1/use-cases/{use_case_id}/deploy-again names the way back, Deploy to live "
        "again or a change with Open in n8n; or changed_in_n8n, someone changed it in n8n, "
        "so Put back does. Either way it needs an Operator (needs_you). Null otherwise.",
    )
    deployed_without_approver: bool = Field(
        default=False,
        description="While state is changed_outside: no Approver approved the version Put back "
        "writes, as approval was off or it only reads and reports (ADR 0061, ADR 0070). False "
        "otherwise.",
    )
    went_live: WentLiveView | None = Field(
        default=None,
        description="How its version in use went live, from its deploy record: approved by an "
        "Approver, with approval off and who had turned it off, or with nobody asked as it only "
        "reads and reports. Null for a draft, for one the "
        "platform turned off (changed_outside), and for a version no record counts for or with "
        "no Approver on record.",
    )
    keys_renewed: list[KeyRenewedView] = Field(
        default_factory=list[KeyRenewedView],
        description="Each system its deploy record names whose key an Operator renewed after "
        "Deploy to live was pressed on that version, with the last renewal. A renewal pauses "
        "nothing (ADR 0061, section 4), so the workflow says it. Empty otherwise.",
    )
    not_deployed: str | None = Field(
        default=None,
        description="Why every run of it is refused although it is on or paused, in words with "
        "the next step: no deploy record counts for its version in use, as for one kept from "
        "n8n's editor, or saved while paused, before Deploy to live. While it is on it needs a "
        "fix (needs_you). Null when a record counts, and for a draft.",
    )
    deploy_waiting: bool = Field(
        default=False,
        description="For a draft, its Deploy to live waits for an Approver's decision, so it "
        "reads Waiting for approval, as a drafted workflow's card does. False otherwise.",
    )
    in_short: list[Segment] = Field(
        default_factory=list[Segment],
        description="Its version in use in one or two sentences in code's own words, built from "
        "its own blocks as a drafted workflow's card says it: when it runs, what it reads, what "
        "it changes or posts. Never a model's words. Given only by GET "
        "/api/v1/use-cases/{use_case_id} and the views a change answers with, so empty in the "
        "list, for one on the shared n8n workflow, and for one whose blocks code can't read.",
    )
    missed_runs: MissedRunsView | None = Field(
        default=None,
        description="While it is on with a next run: the times in the last week, since it was "
        "last turned on, that its schedule should have started a run and none started, as when "
        "n8n was down. Nothing runs late on its own. Null when there are none, and in a read "
        "made to work something else out.",
    )


class UseCaseList(WireModel):
    use_cases: list[UseCaseView] = Field(description="Every workflow that is not deleted.")


class UseCaseDeleted(WireModel):
    use_case_id: str
    deleted_at: datetime
    restore_until: datetime = Field(
        description="Until then, POST /api/v1/use-cases/{use_case_id}/restore puts the workflow "
        "back as it was. Its past runs stay readable either way."
    )


class StartRunIn(WireIn):
    test: bool = Field(
        default=False,
        description="True for Do a check, which tries a workflow once. Run now and a check "
        "of the watchlist send nothing.",
    )


class SuggestIn(WireIn):
    text: str


class SuggestOut(WireModel):
    template: TemplateView | None
    matched_terms: list[str]


class RunStarted(WireModel):
    run_id: RunId
    state: Literal["pending"] = "pending"
    events_url: str


type SoftwareName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
type Version = Annotated[
    str, Field(pattern=f"{VERSION_PATTERN}|{PACKAGE_VERSION_PATTERN}", max_length=40)
]
"""A GitHub software's version as VERSION_PATTERN, or a package's as PACKAGE_VERSION_PATTERN.
AddSoftware holds each to its own source."""


class PackageIn(WireIn):
    """A package on a registry the team installs from (ADR 0025)."""

    kind: PackageKind = Field(description="maven for Maven Central, npm for the npm registry.")
    ref: str = Field(
        description="groupId:artifactId for Maven Central, such as "
        "org.apache.logging.log4j:log4j-core, or the package name for npm, such as express or "
        "@angular/core."
    )

    @model_validator(mode="after")
    def _named_as_its_registry_names_it(self) -> PackageIn:
        pattern = MAVEN_COORDINATE_PATTERN if self.kind == "maven" else NPM_PACKAGE_PATTERN
        if not re.fullmatch(pattern, self.ref):
            raise ValueError(
                "ref must be groupId:artifactId"
                if self.kind == "maven"
                else "ref must be an npm package name, such as express or @angular/core"
            )
        return self


class AddSoftware(WireIn):
    name: SoftwareName
    repo: RepoName | None = Field(
        default=None,
        description="The GitHub repository whose releases are read, as owner/name. Give this "
        "or package, not both.",
    )
    package: PackageIn | None = Field(
        default=None,
        description="The package whose versions are read from its registry. Give this or "
        "repo, not both. Known vulnerabilities are looked up only for a package.",
    )
    our_version: Version | None = Field(
        default=None,
        description="The version the team runs now, such as 1.2.14, or for a package also "
        "4.1.115.Final or 33.3.1-jre. Leave it out when nobody "
        "knows it: the list then says Not known, and the check tells about releases newer than "
        "the newest one it first reads.",
    )

    @model_validator(mode="after")
    def _one_source(self) -> AddSoftware:
        if (self.repo is None) == (self.package is None):
            raise ValueError("give repo or package, not both and not neither")
        pattern = VERSION_PATTERN if self.package is None else PACKAGE_VERSION_PATTERN
        if self.our_version is not None and not re.fullmatch(pattern, self.our_version):
            raise ValueError(
                "our_version must be three numbers, such as 1.2.14"
                if self.package is None
                else "our_version must be three numbers, with at most .Final, .RELEASE, .GA, "
                "-jre or -android after them, such as 33.3.1-jre"
            )
        return self

    @property
    def source_kind(self) -> SourceKind:
        return "github" if self.package is None else self.package.kind

    @property
    def source_ref(self) -> str:
        if self.package is not None:
            return self.package.ref
        assert self.repo is not None
        return self.repo


class FindIn(WireIn):
    name: SoftwareName


class ProjectGuess(WireModel):
    kind: SourceKind = Field(
        default="github",
        description="Where it is published: github for a GitHub project, maven or npm for a "
        "package on that registry (ADR 0025). The add sends a package as package, not repo.",
    )
    repo: str = Field(
        description="The software at its source, checked just now: a GitHub project as "
        "owner/name at the address GitHub gives it now, a Maven package as groupId:artifactId, "
        "or an npm package name."
    )
    what: str = Field(description="What the project is, so the person can tell matches apart.")
    why: str = Field(description="Where the guess came from, in plain words.")
    releases: Literal["published", "none"] = Field(
        description="none when the project has no release the watchlist counts, so a watch "
        "would have nothing to compare."
    )
    newest: str | None = Field(description="The newest release the watchlist counts, if any.")
    already_listed: str | None = Field(
        description="The name this project already has on the watchlist, or null."
    )
    found_by: FoundBy = Field(
        default="reviewed_list",
        description="reviewed_list when the name is on our reviewed list of known software. "
        "github_search when the list has no such name and GitHub's public repository search "
        "found this project. A search match is only ever a choice: never pick it for the "
        "person, even when it is the only match.",
    )
    stars: int | None = Field(
        default=None,
        ge=0,
        description="How many stars the repository has on GitHub, for a search match. Null for "
        "a match from the reviewed list.",
    )


class FoundProjects(WireModel):
    status: Literal["found"] = "found"
    matches: list[ProjectGuess] = Field(
        min_length=1,
        description="Every project the name could mean, each checked just now. Only one match "
        "from the reviewed list may be confirmed as it is. More than one, or any match found by "
        "searching GitHub (at most 3), means the person chooses. Each is a guess, never a "
        "certainty.",
    )


class NoProjectKnown(WireModel):
    status: Literal["not_known"] = "not_known"
    message: str


class NoProjectChecked(WireModel):
    status: Literal["not_checked"] = "not_checked"
    message: str = Field(
        description="What went wrong, in plain words. No project is offered, because nothing "
        "unchecked is shown."
    )


type FindOut = Annotated[
    FoundProjects | NoProjectKnown | NoProjectChecked, Field(discriminator="status")
]


class SourceView(WireModel):
    kind: SourceKind = Field(
        description="github for GitHub releases, maven for Maven Central, npm for the npm "
        "registry (ADR 0025)."
    )
    ref: str
    url: str = Field(description="The page a person opens to see the versions.")


type VersionSourceKind = Literal["given", "first_check", "ticket_done"]


class VersionSourceView(WireModel):
    kind: VersionSourceKind
    at: datetime
    ticket: str | None


class AddressChangeView(WireModel):
    kind: Literal["use", "undo"] = Field(
        description="use: the saved repository was switched to the one GitHub reported. undo: it "
        "was put back."
    )
    from_repo: RepoName
    to_repo: RepoName
    by: UserId
    at: datetime


class WatchedSoftwareView(WireModel):
    id: SoftwareId
    name: str
    source: SourceView
    our_version: str | None = Field(
        description="The version the team runs, when somebody said so or a ticket marked Done "
        "moved it. Null means Not known. It is never filled from the newest release."
    )
    our_version_source: VersionSourceView | None
    compared_from: str | None = Field(
        description="With no version known, the newest release the first check read. Later "
        "checks tell about releases newer than this. It is not the version the team runs."
    )
    newest_version: str | None = Field(
        description="The newest release read from the source. A check that cannot read the "
        "source keeps the version an earlier check read."
    )
    newest_read_at: datetime | None = Field(
        description="When newest_version was read. Earlier than checked_at when the latest "
        "check could not read the source."
    )
    checked_at: datetime | None
    status: Status
    problem: str | None
    open_ticket: str | None
    approval_id: ApprovalId | None
    moved_to: RepoName | None = Field(
        default=None,
        description="The repository GitHub answered for the saved one at the latest check, when "
        "it is a different one: GitHub renamed the repository and redirects the old name. Null "
        "when the names agree, or when no check has read it. The Operator may switch the saved "
        "repository to it with POST /watchlist/software/{software_id}/address.",
    )
    not_found: bool = Field(
        default=False,
        description="True when the latest check was told by GitHub that the saved repository "
        "does not exist. GitHub does not say where it went, so nothing is offered: remove the "
        "software and add it again at its new address.",
    )
    address_changes: list[AddressChangeView] = Field(
        description="Each time the saved repository was switched or put back, the newest first, "
        "with who did it. At most 10.",
    )
    added_by: UserId
    added_at: datetime


class AddressIn(WireIn):
    repo: RepoName = Field(
        description="The owner/name the person confirmed. For use, it must be the one GitHub "
        "reported for the software. For undo, it must be an address the software had before."
    )


class LastCheckView(WireModel):
    run_id: RunId
    state: RunStateName
    started_at: datetime


class ScheduleIn(WireIn):
    day: Day
    at: ClockTime = Field(
        description="Time of day in the team time zone, HH:MM on a 5-minute step."
    )


EXPECTED_VERSION = (
    "The version the person read before making this change. When another version is in use by "
    "now, nothing is saved or published and the answer is 409, so a teammate's later change is "
    "never overwritten."
)


class ScheduleSaveIn(ScheduleIn):
    expected_version: int = Field(description=EXPECTED_VERSION)


type Via = Literal["page", "chat"]

VIA_WORDS = (
    "Where the change was made: page, the workflow's page, or chat, the Planner's chat. The "
    "version keeps it."
)


class UseCaseScheduleIn(ScheduleSaveIn):
    via: Via = Field(default="page", description=VIA_WORDS)
    expected_schedule: ScheduleIn | None = Field(
        default=None,
        description="The schedule the person read before making this change, or null when there "
        "was none. A draft keeps its version while its schedule changes, so its version alone "
        "can't say that a teammate changed it. When the workflow has another schedule by now, "
        "nothing is saved and the answer is 409, as for expected_version. Left out, only "
        "expected_version is checked.",
    )


class UndoIn(WireIn):
    via: Via = Field(default="page", description=VIA_WORDS)


class RepublishIn(WireIn):
    via: Via = Field(default="page", description=VIA_WORDS)
    in_use: int | None = Field(
        default=None,
        description="The version the person saw in use, as the Changed in n8n card names it. "
        "When another version is in use by now, nothing changes and the answer is 409, so a "
        "change made since is never thrown away.",
    )


class VersionSchedule(WireModel):
    day: Day
    at: ClockTime
    time_zone: str


class ScheduleChangeView(WireModel):
    before: VersionSchedule | None = Field(description="Null when it had no schedule.")
    after: VersionSchedule | None = Field(
        description="Null when an Undo took the schedule away again."
    )


class VersionChange(WireModel):
    schedule: ScheduleChangeView


type VersionMade = Literal[
    "published_in_n8n",
    "settings_changed_in_n8n",
    "rolled_back",
    "yes_put_back",
    "moved_to_n8n",
    "fixed",
    "changed",
    "repository_renamed",
]


class RiskReasonView(WireModel):
    """Why a version is more than one that only reads and reports (ADR 0070, section 2)."""

    about: str | None = Field(
        description="The block it is about, or the system for connected_by_a_party. Null for "
        "tell_not_connected, which is about the Teams posts flow."
    )
    because: RiskBecause
    words: str = Field(
        description="What it does, to show after the quoted name, or alone when about is null."
    )


class DeployNeedsView(WireModel):
    """How many Approvers Deploy to live asks for a version (ADR 0070, section 3)."""

    approvers: int = Field(
        description="How many different Approvers must say yes, one after the other. 0 while "
        "approval is off, and under ask_by_risk for a version that only reads and reports."
    )
    choice: ApprovalChoice | None = Field(
        description="What the approval control says now, or for a request already sent, what it "
        "said at the press. Null for a request from before it had three choices."
    )
    level: RiskLevel | None = Field(
        description="The version's risk level, which code works out and no model does. Null for a "
        "request from before every press kept it."
    )
    reasons: list[RiskReasonView] = Field(
        description="Why it has that level: each block that deletes something or changes who has "
        "access for high, and whatever isn't a read for normal. Empty for reads_and_reports."
    )
    too_few: bool = Field(
        default=False,
        description="Fewer people could approve it than it needs, so it can't be sent, and "
        "why_not_deploy says so.",
    )


class VersionView(WireModel):
    version: int
    at: AwareDatetime = Field(
        description="When it was published. For version 1, when the workflow was set up."
    )
    by: UserId | None = Field(
        description="Who changed it: the person who saved the schedule, rolled back or put the "
        "approval step back in the Portal, or who published it in n8n. Null for version 1, for a "
        "version the Software watchlist published, and for a version published in n8n by someone "
        "the People list can't match."
    )
    via: Via | None = Field(
        description="Where in the Portal it was changed. Null for a version made in n8n, and "
        "when by is null."
    )
    change: VersionChange | None = Field(
        description="The change of when it runs. Null for version 1, for a version the Software "
        "watchlist published when its software changed, and for a version made otherwise."
    )
    undid: int | None = Field(
        description="The version this one undid, publishing the schedule from before it again."
    )
    running: bool = Field(description="True for the version running now, which is the newest.")
    made: VersionMade | None = Field(
        default=None,
        description="How a version that is not a change of when it runs came about: "
        "published_in_n8n by a person in n8n's editor; settings_changed_in_n8n, the same version "
        "in n8n with its settings saved there and nothing published, which n8n runs with the new "
        "settings at once (both only on versions kept before the drift check, which never keeps "
        "a change made in n8n, ADR 0058); rolled_back to an earlier version; yes_put_back, "
        "which put Ask an Approver back before each write; moved_to_n8n, the version that "
        "moved it from the shared n8n workflow to its own; fixed, a fix an Approver approved "
        "that passed its check (ADR 0055); changed, a change made in n8n that "
        "an Approver approved and that passed its check (ADR 0058); or repository_renamed, Use "
        "react/react, the version in use reading a moved repository by its new name, deployed to "
        "live (ADR 0065, amended 18 Dec 2026). Null otherwise.",
    )
    grade: Grade | None = Field(
        default=None,
        description="The safety checker's grade of this version, for a workflow n8n carries. "
        "Null for a workflow on the shared n8n workflow.",
    )
    changes: list[str] = Field(
        default_factory=list[str],
        description="For a version published in n8n, or whose settings changed there, or one a "
        "fix or a change put live, what changed from the version before, in plain words, as the "
        "Changed in n8n card and a change's approval list them. Empty otherwise.",
    )
    rolled_back_to: int | None = Field(
        default=None, description="The version a roll back put back in use. Null otherwise."
    )
    needs: DeployNeedsView | None = Field(
        default=None,
        description="Set when going back to this version goes through Deploy to live: approval is "
        "on, it deletes something or changes who has access, and two people never approved it "
        "(ADR 0070). Roll back then opens a change that holds it, with its own call. Null when "
        "Roll back puts it back at once.",
    )
    publisher_unknown: bool = Field(
        default=False,
        description="True for a version published in n8n by someone the People list can't "
        "match. Its runs stop at their first block until an Operator matches the person.",
    )


class SweepOut(WireModel):
    found: int = Field(
        description="How many workflows this look found changed outside the platform, and turned "
        "off. A change made in n8n is never kept as a version."
    )


class VersionList(WireModel):
    versions: list[VersionView] = Field(
        description="Newest first. A draft's too, such as one kept from its copy in n8n, with "
        "none running: a draft runs nothing until Deploy to live puts it live."
    )


class ScheduleView(WireModel):
    day: Day
    at: ClockTime
    time_zone: str
    owner: UserId = Field(description="The schedule owner. Only another Approver can approve.")
    owner_name: str
    saved_at: datetime
    next_at: datetime | None = Field(
        description="The next time a check starts. Null while the watchlist is paused, and "
        "while the schedule is held."
    )
    held: ScheduleHold | None = Field(
        default=None,
        description="Why the schedule starts no check: owner_removed when the owner has left the "
        "People list, owner_not_an_operator when they are no longer an Operator. An Operator "
        "takes it over by saving it again. Null while the owner can run it.",
    )
    held_words: str | None = Field(
        default=None,
        description="Why a held schedule starts no run, and how it runs again, in the words to "
        "show. Null while the owner can run it.",
    )


class WatchlistView(WireModel):
    use_case_id: str
    version: int
    ticket_project: str
    state: Literal["on", "paused"] = Field(
        description="on, or paused until an Operator resumes it, as on its use case view. A "
        "paused watchlist starts no check, on its schedule or by hand."
    )
    software: list[WatchedSoftwareView] = Field(
        description="Rows that need a person first: cannot check, behind, awaiting approval, "
        "ticket open, not checked; then up to date. Rows with one status sort by name."
    )
    last_check: LastCheckView | None
    schedule: ScheduleView | None = Field(description="Null when the schedule is turned off.")
    moving_to_n8n: bool = Field(
        default=False,
        description="The watchlist still runs on the shared run workflow because a check has "
        "not ended. It moves to its own n8n workflow the next time it is asked once that check "
        "ends: at the next Check now, or when the platform next starts.",
    )


class WatchlistOut(WireModel):
    watchlist: WatchlistView | None


class ToolView(WireModel):
    id: ToolId
    kind: ToolKind
    name: str
    description: str
    system: str = Field(description='What it reaches, in words, such as "Maven Central and npm".')
    in_cards: bool = Field(
        description="Whether an agent card can use it. False for a tool only the Software "
        "watchlist check runs."
    )
    target_input: InputKind | None = Field(
        description="For a write, the kind of the agent's one input that says where it writes."
    )
    min_approvers: int | None = Field(description="For a write, the fewest Approvers it needs.")


class ToolList(WireModel):
    tools: list[ToolView]
    jira_projects: list[str] = Field(
        description="The Jira projects the platform may write in, as the Planner reads them, "
        'sorted. The set-up card shows them as buttons for "Which Jira project should the '
        'ticket go in?". Empty when the platform names none.',
    )


class CardInput(WireIn):
    name: str
    kind: str = Field(description="github_repo, jira_project or text.")
    what: str = ""
    example: str = ""


class CardBlock(WireIn):
    say: str
    tool: str | None = Field(default=None, description="A tool id from GET /tools, or null.")


class CardApprovalView(WireIn):
    tool: str
    approvers: int


class CardDefinition(WireIn):
    """What an Operator or the Planner writes. Nothing here is trusted until it is checked."""

    name: str
    purpose: str
    good_for: list[str] = Field(default_factory=list[str])
    inputs: list[CardInput] = Field(default_factory=list[CardInput])
    blocks: list[CardBlock] = Field(default_factory=list[CardBlock])
    approvals: list[CardApprovalView] = Field(
        default_factory=list[CardApprovalView],
        description="Approvers asked for each write tool. The platform raises them to the "
        "tool's minimum and drops tools the blocks do not use.",
    )


class CardProblem(WireModel):
    field: str | None = Field(description='For example "blocks.2.tool" or "inputs".')
    message: str


class CardChecked(WireModel):
    card: CardDefinition = Field(description="The definition cleaned up, as it would be saved.")
    approvals: list[CardApprovalView] = Field(
        description="The approvals that apply: one for each write tool the blocks use."
    )
    problems: list[CardProblem]


class CardRefused(WireModel):
    problems: list[CardProblem]


class CardInputView(WireModel):
    name: str
    kind: InputKind
    what: str
    example: str


class CardBlockView(WireModel):
    say: str
    tool: CardToolId | None


class CardView(WireModel):
    card_id: str
    version: int
    starter: bool
    owner: UserId
    created_at: datetime
    name: str
    purpose: str
    good_for: list[str]
    inputs: list[CardInputView]
    blocks: list[CardBlockView]
    approvals: list[CardApprovalView]
    tools: list[CardToolId] = Field(description="The tools the blocks use, each once, in order.")


class CardList(WireModel):
    cards: list[CardView]


class PlanIn(WireIn):
    task: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class PlannedAgent(WireModel):
    card: CardView
    part: str
    values: dict[str, str] = Field(description="Values the Planner took from the task.")
    missing: list[str] = Field(description="Names of inputs that still need a value.")


class MissingTool(WireModel):
    need: str
    why: str


class UseSaved(WireModel):
    decision: Literal["use_one", "use_several"]
    agents: list[PlannedAgent]
    reason: str
    questions: list[str]


class NewAgent(WireModel):
    decision: Literal["new_agent"] = "new_agent"
    draft: CardDefinition
    approvals: list[CardApprovalView]
    problems: list[CardProblem]
    reason: str
    missing_tools: list[MissingTool]
    questions: list[str]
    project: str | None = Field(
        default=None,
        description="The one Jira project the task's words name, read by code, which the "
        "Portal fills the agent's Jira project input with. Null when the words name none, or "
        "the agent uses no Jira tool.",
    )


class CannotDo(WireModel):
    decision: Literal["cannot_do"] = "cannot_do"
    reason: str
    missing_tools: list[MissingTool]


class ModelTrouble(WireModel):
    decision: Literal["model_problem"] = "model_problem"
    message: str


type PlanOut = Annotated[
    UseSaved | NewAgent | CannotDo | ModelTrouble, Field(discriminator="decision")
]


class AgentChoice(WireIn):
    card_id: str
    values: dict[str, str]


class CreateAgentUseCase(WireIn):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    instruction: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    agents: Annotated[list[AgentChoice], Field(min_length=1, max_length=3)]
    schedule: ScheduleIn | None = Field(
        default=None,
        description="When it runs on its own, in the team time zone. The person who sets it up "
        "owns the schedule, so its scheduled runs are their work. Leave it out to run it only "
        "by hand.",
    )
    left_out: Annotated[
        list[
            Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        ],
        Field(max_length=10),
    ] = Field(
        default_factory=list,
        description="The parts of the request the Planner marked with a cross, in the person's "
        "own words, so the workflow keeps what it was set up without (plan 4.6). Nothing runs "
        "from them.",
    )
    ask_before_writes: bool = Field(
        default=True,
        description="Whether an Ask an Approver step stands before each write, as the Planner "
        "lays it out. False when the Operator pressed Remove the step on the set-up card: each "
        "ticket is then made with no approval on each run, which the deploy page lists as a risk "
        "note (ADR 0061, section 6).",
    )


class UnderstoodRowView(WireModel):
    kind: RowKind = Field(
        description="schedule: when it runs. look_for: what to look for. do: what to do with "
        "it. where: where the result goes."
    )
    text: str = Field(
        description="What the Planner read, in plain words. Empty when missing, and can be empty "
        "when cant_do."
    )
    state: RowState = Field(
        description="understood: from the task's words. changed: the Planner read something "
        "into the words, and the note says what the task said. missing: the task does not say. "
        "cant_do: no tool does it yet, and the note says why."
    )
    note: str | None


class StarterView(WireModel):
    name: str
    what: str
    opens: Literal["software_watchlist"] = Field(
        description="The page this starter opens. A starter always opens a page: a task needs "
        "the Planner, which the fallback is shown for because it couldn't read one."
    )


DRAFT_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
DRAFT_STEPS = 4
DRAFT_LIMIT_BYTES = 32 * 1024


class DraftTimes(WireIn):
    created_at: AwareDatetime
    saved_at: AwareDatetime


class DraftIn(WireIn):
    step: Annotated[int, Field(ge=1, le=DRAFT_STEPS)] | None = Field(
        default=None,
        description="The step of the old four-step screen the draft was saved at, from 1 to 4. "
        "A draft saved from a Planner card has no step.",
    )
    content: dict[str, JsonValue] = Field(
        description="The set-up card's form as the Portal keeps it, at most 32 KB as JSON. "
        "The platform stores it as it is. It reads only a top-level `name`, which Home shows."
    )
    put_back: DraftTimes | None = Field(
        default=None,
        description="Set when Undo puts back a draft that was just discarded: the times it had. "
        "They are used only if no draft with this id exists, and never later than now, so "
        "`Last saved` stays true. An ordinary save leaves it out.",
    )

    @field_validator("content")
    @classmethod
    def _fits(cls, content: dict[str, JsonValue]) -> dict[str, JsonValue]:
        size = len(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode())
        if size > DRAFT_LIMIT_BYTES:
            raise ValueError("The draft is too big to save. Keep it under 32 KB.")
        return content


class DraftView(WireModel):
    draft_id: str
    step: int | None
    content: dict[str, JsonValue]
    created_at: datetime
    saved_at: datetime


class DraftList(WireModel):
    drafts: list[DraftView] = Field(
        description="The signed-in person's own drafts, the last saved first."
    )


FixReason = Literal["cant_run", "not_deployed", "system_moved", "changed_in_n8n"]


def stops_wait_in(views: Iterable[UseCaseView]) -> set[UseCaseId]:
    """The workflows whose stopped run waits out of Needs you, since the workflow's own state says
    what comes next: one that starts no run until a person acts, and a draft whose Deploy to live
    waits for an Approver, which tests it again before it goes live (walk, 12 Dec 2026)."""
    return {
        UseCaseId(view.use_case_id) for view in views if view.state in OFF or view.deploy_waiting
    }


def fix_of(view: UseCaseView, operator: bool) -> FixReason | None:
    """Why a workflow needs someone before it can run. One the platform turned off needs an
    Operator, whose one next step is Deploy to live again or Put back, so it is never for an
    Approver. One that is on can't run when no deploy record counts for its version in use, or
    it has a stop, which its page says how to fix to both roles. A risk note never is one. A
    workflow that could not move to n8n has no button, so it is not here. One rule for the pill
    and for Home's Needs you row, so a workflow whose every run is refused never reads On."""
    if view.turned_off is not None:
        return view.turned_off if operator else None
    if view.state != "on":
        return None
    if view.not_deployed is not None:
        return "not_deployed"
    return "cant_run" if view.grade == "cant_run" else None


type DeployKind = Literal["draft", "change", "fix", "again"]


@dataclass(frozen=True)
class DeploySubject:
    """What a deploy approval asks about: a draft, a change to a live workflow, a fix, or Deploy
    to live again, with whose it is (None for Deploy to live again) and its workflow."""

    kind: DeployKind
    maker: UserId | None
    use_case_id: str | None
