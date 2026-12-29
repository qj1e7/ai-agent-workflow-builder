"""What the draft card, its questions and the deploy approval page read of a drafted workflow
(ADR 0051, ADR 0061): the wire models, and each setting in code's words for whoever reads it.
Pure."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final, Literal

from pydantic import Field

from platform_api.builder.ask_words import USUAL_AT_FIRST
from platform_api.builder.checks_before_deploy import Check, CheckState
from platform_api.builder.drafted_settings import (
    EVERY_TIME_VALUE,
    Asking,
    How,
    SettingNow,
    asking,
    shown,
)
from platform_api.builder.explain import Segment, WorkflowExplained, segments
from platform_api.builder.models import (
    ApprovalStepView,
    DeployNeedsView,
    N8nBlockView,
)
from platform_api.builder.place_links import LINKED
from platform_api.builder.simulation_views import SimulationView
from platform_api.builder.workflow_report import (
    DraftSetting,
    Filled,
    Guessed,
    Needed,
    Words,
    quoted,
)
from platform_api.decision_card import DecisionCard
from platform_api.orchestration import (
    HIDDEN,
    KEY_SHAPE,
    DeployDeclineReason,
    DrafterFacts,
    DraftStage,
)
from platform_api.shared import UserId
from platform_api.wire import WireIn, WireModel

type DraftedState = Literal[
    "drafting", "not_drafted", "draft", "waiting", "deploying", "deployed", "declined", "discarded"
]
type ListedState = Literal["drafting", "draft", "waiting", "deploying", "declined"]


class RemindedOut(WireModel):
    at: datetime
    said: str = Field(description="Who it asked, such as: Reminded Bob. Asked Dan, the backup.")


class DraftedApprovalView(WireModel):
    approval_id: str
    link: str = Field(description="The deploy approval page, as the Teams card opens it.")
    status: Literal[
        "waiting", "approved", "declined", "expired", "replaced", "withdrawn", "ended"
    ] = Field(
        description="expired when nobody answered in time, replaced by a newer revision, "
        "withdrawn when the drafted workflow was discarded or deployed with approval off, ended "
        "when its deploy ended without going live before an answer, as its deploy's words say. "
        "None of the four went live."
    )
    sent_by: str
    sent_at: datetime
    expires_at: datetime | None
    approvers: int = Field(
        description="How many different Approvers must approve it, one after the other."
    )
    approved_by: list[str] = Field(
        description="Who approved it so far, by name, in order. With two Approvers, the first is "
        "here while it still waits."
    )
    decided_by: str | None = Field(
        description="Who gave the last word, once it is approved or declined."
    )
    decided_at: datetime | None
    reason: str | None = Field(description="Why it was declined, from the short list.")
    posted: Literal["waiting", "sent", "failed", "unconfirmed"] = Field(
        description="Whether the request is in the Teams channel yet."
    )
    reminded: list[RemindedOut] = Field(
        description="The reminders that went to the channel, in order (ADR 0076, section 8)."
    )


class DeployView(WireModel):
    """One press of Deploy to live (ADR 0061), as its deploy record keeps it."""

    deploy_id: str
    state: Literal[
        "pressed",
        "waiting",
        "approved",
        "approval_off",
        "approval_not_needed",
        "moved",
        "tested",
        "on",
        "test_failed",
        "failed",
        "declined",
        "withdrawn",
        "expired",
    ] = Field(
        description="pressed until its approval is sent; waiting for an Approver; approved, or "
        "approval_off when approval was off at the press, or approval_not_needed when it only "
        "reads and reports and the choice was Ask by risk; moved into the platform's n8n; tested "
        "once the real check passed; on once it is live. It ends test_failed when the check "
        "didn't pass, failed when n8n or today's check refused it, declined, withdrawn or expired. "
        "Nothing went live in any of those."
    )
    approval: Literal["asked", "off", "not_needed", "before_adr_0061"] = Field(
        description="asked: an Approver decides or decided. off: approval was off at the press. "
        "not_needed: it only reads and reports, and the choice was Ask by risk. "
        "before_adr_0061: it went live before Deploy to live, with no Approver on record."
    )
    pressed_by: str = Field(description="The name of the person who pressed Deploy to live.")
    approved_by: str | None = Field(
        description="The Approver's name, once approved, or both names when it needed two."
    )
    approval_off_by: str | None = Field(
        description="Who turned approval off, when it was off at the press."
    )
    use_case_id: str | None = Field(
        description="The workflow on Workflows, once it is in the platform's n8n."
    )
    words: str | None = Field(
        description="Why it ended as it did, in words to show: the decline's reason, or why the "
        "check or n8n didn't take it."
    )
    stuck: bool = Field(
        description="n8n didn't answer after every try, so pressing Deploy to live tries again."
    )


class DeploySystemView(WireModel):
    system: str
    address: str | None = Field(
        description="Where the platform's key for it points. Null if unset."
    )
    account: str | None = Field(description="The account the key signs in as, when known.")
    renewed_by: str | None = Field(
        default=None,
        description="Who renewed the system's key last, by name. A renewal pauses nothing, so "
        "the Approver reads it here. Null when nobody has renewed it.",
    )
    renewed_at: datetime | None = Field(default=None, description="When that renewal was saved.")
    practice: bool = Field(
        default=False,
        description="True when the address is the platform's own practice copy of the system, "
        "so a page says so in words and shows no address.",
    )
    said: str | None = Field(
        default=None,
        description="For a Tell's place, where its posts go in the page's words, such as "
        '"Teams, through flow …a1b2" (ADR 0063, section 4). Its address and account are '
        "then null. Null for any other system.",
    )


class DeployWriteView(WireModel):
    block: str
    asked: bool = Field(description="Every path to it passes an Ask an Approver step.")
    words: str = Field(
        description="What follows the write's quoted name in one sentence: waits for an Approver "
        "on each run or above its step's number of records, or skips the Ask an Approver step on "
        "some paths. For a trigger that registers itself in its system, starts runs from <system> "
        "and registers itself there."
    )


type AfterYes = Literal["approved", "testing", "live", "test_failed", "ended"]


class AfterYesView(WireModel):
    """Where a fix or a change stands once an Approver said yes, from its own record, in the
    words the workflow's page or the run's page shows for the same state."""

    state: AfterYes = Field(
        description="approved until its check starts: a change's starts on its own, a fix's "
        "once an Operator turns the workflow back on. testing while the check, which writes "
        "nothing, tries it. live once it passed. test_failed when it didn't pass, so it never went "
        "live and the workflow stays as it was. ended when it was dropped."
    )
    words: str


class DraftChoiceView(WireModel):
    value: str = Field(description="Send it back as the answer's choice.")
    label: str


class PlaceChoicesOut(WireModel):
    """A set-up card input's pick list (DG15): the team's own places first, then each other one
    the system's key can see, by the system's own names."""

    kind: Literal["github_repo", "confluence_page"]
    choices: list[DraftChoiceView] = Field(
        description="A repository's value and label are owner/name. A Confluence page's value is "
        "its id and its label its title. Empty when there are none."
    )
    why_short: str | None = Field(
        description="Why some may be missing: the system's own words when it didn't answer. Null "
        "when it answered, or nobody added it, when only the team's own are offered."
    )


class StepNumberView(WireModel):
    """Above how many records an Ask an Approver step asks (ADR 0070, section 5). Answer the
    setting with choice every_time, or with typed as the number was typed."""

    above: int | None = Field(
        description="The number it has. Null while it asks every time, or while it is needed."
    )
    start_at: int = Field(
        description="What the box holds when Only above is picked: the number it has, else the "
        "first number its question offers, else the team's usual number."
    )


class DraftSettingView(WireModel):
    """One setting of the newest revision, with the question that fills it. Code writes every
    word, and a string from the plan, such as its label, is a quoted segment."""

    id: str
    kind: Literal[
        "run_time",
        "jira_project",
        "channel",
        "address",
        "repository",
        "confluence_page",
        "text",
        "approvers",
        "key",
        "ask_above",
        "tell",
    ] = Field(
        description="tell is where a Tell posts, with the Tell's name quoted in label: the team's "
        "Teams channel, its email list or both. Its choices are only the places the platform "
        "can post a Tell to now. With no other, waits says why. ask_above is when an Ask an "
        "Approver "
        "step asks, every time or only above a "
        "number of records, with the step's name quoted in label. One for each step that could "
        "use a number. It is needed while a number in the person's words may be the approval's, "
        "or while the drafter moved the one it had: its choices are then Every time and each "
        "number that may be meant, and the step asks every time until it is answered. A step "
        "that guards our own proposed changes has one only while it is needed or has a number."
    )
    key: str = Field(description="The short words before its question, as When or Jira.")
    label: list[Segment]
    value: str | None = Field(description="As a person reads it. Null while it is needed.")
    mark: Literal["filled", "guessed", "needed"]
    said: str = Field(
        description="Where the value came from, as You chose or From Alice's words, or I guessed "
        "or Needed."
    )
    question: str = Field(description="Its question, which a guessed one's Change asks too.")
    choices: list[DraftChoiceView] = Field(description="2 to 4 from the team's own data.")
    typed: str | None = Field(
        description="The words on the button that opens a box to type an answer in. Null when "
        "typing isn't read."
    )
    waits: str | None = Field(
        description="Why it can't be answered now, as for a write key, which comes in a later "
        "step. It then has no choices. For ask_above, why the step asks every time and takes no "
        "number, naming the block that is why. It is then the row's only words."
    )
    number: StepNumberView | None = Field(
        default=None,
        description="For ask_above where a number counts. Null for any other kind, and for a "
        "step that asks every time, where waits says why.",
    )
    how: Literal["words", "chose", "typed", "n8n", "default", "link"] | None = Field(
        description="How its value was given. default is a team default, which the card shows in "
        "its one Defaults row. link is a pasted link. Null while needed or guessed by the drafter."
    )
    name: str | None = Field(
        description="The system's own name for the value, as a Confluence page's title or a Jira "
        "project's name. Null when the platform knows none."
    )
    linkable: bool = Field(
        description="Its question takes Paste a link: a Jira project, a Confluence page or a "
        "GitHub repository."
    )


class CheckView(WireModel):
    """One line of Checks before deploy (DG14), read against the real system, read only. A
    write's line says whether the write still fits (ADR 0067, section 7): doesnt_fit waits, and
    not_checked passes, as passed does."""

    state: CheckState = Field(
        description="passed and not_checked pass. not_found, not_added, not_working, no_answer "
        "and doesnt_fit wait, each with its words. A write's line that the system refused the "
        "key for is not_working."
    )
    words: str
    system: str = Field(description="As the workflow report names it, as Slack.")
    system_id: str | None = Field(
        description="The system on Settings, Systems whose form adds or fixes it, for an "
        "Operator, as slack. Null when the form can't help."
    )
    setting: str | None = Field(
        description="The setting whose place it checks. A place not found is fixed by picking "
        "one of that setting's choices, or pasting a link."
    )


def check_views(checks: Sequence[Check]) -> list[CheckView]:
    return [
        CheckView(
            state=c.state,
            words=c.words,
            system=c.system,
            system_id=c.system_id,
            setting=c.setting,
        )
        for c in checks
    ]


class DraftedInN8nView(WireModel):
    """A draft's copy open for editing in the sandbox n8n, in its person's own space there (ADR
    0058, decision 3). Nothing changes the drafted workflow, or makes its copy again, until they
    press Done."""

    by: UserId
    by_name: str
    since: datetime
    revision: int = Field(description="The revision that was opened in n8n.")
    editor_url: str | None = Field(
        description="Where the copy is in n8n's editor, for the person who has it "
        "open. Null for anyone else, or when the editor's address isn't set."
    )


type SandboxState = Literal[
    "building", "built", "refused", "not_answered", "removed", "unavailable"
]


class DraftedSandboxView(WireModel):
    """The newest revision's copy in the sandbox n8n, where drafts are built and changed (ADR
    0058). The builder's revision stays the record, and its copy is made again whenever it is
    missing. The card's words for each state wait for the team lead's OK (point 9)."""

    state: SandboxState = Field(
        description="building: asked for, with no answer yet. built: n8n took it, "
        "and its read-back matched the revision. refused: n8n refused it or kept something "
        "else, with findings. not_answered: n8n didn't answer, so it is asked again when "
        "someone next reads the drafted workflow. removed: its version moved to the platform's "
        "n8n, so the copy went. unavailable: there is no practice n8n here, so the card says "
        "nothing about it."
    )
    workflow_id: str | None = Field(description="The copy's id in n8n, once built.")
    findings: list[str] = Field(description="n8n's words, when refused.")
    sent_back: bool = Field(
        description="When refused: n8n's words went back to the drafter once already for this "
        "drafted workflow, so none go back on their own again and these stay as advice."
    )


type RefinementState = Literal["offered", "off", "refining", "refined", "unchanged", "gave_up"]


class RefinementRoundView(WireModel):
    """One round of a refinement, as code counted it: the cases that apply, and how many passed."""

    round: int
    passed: int
    scenarios: int


class RefinementView(WireModel):
    """A drafted revision's Check refined on practice systems (ADR 0054, section 7). The same
    coordinator as Fix it for me drafts a change, and code decides when it is done. A refined
    draft is a new revision that goes through the same Check. Nothing turns on and nothing is
    written."""

    state: RefinementState = Field(
        description="offered: an Operator can start it, as a case failed or no case reached a "
        "block. off: it would be offered, but it isn't turned on here, as said. refining: under "
        "way. refined: a new revision, checked again. unchanged: every "
        "case passed, so nothing changed. gave_up: it ended with no refined draft, with said."
    )
    said: str = Field(description="What happened, in words to show.")
    rounds: list[RefinementRoundView] = Field(description="Each round so far, oldest first.")
    revision: int | None = Field(description="The refined revision, once refined.")
    ends_by: datetime | None = Field(description="When it counts as given up, while refining.")
    can_start: bool = Field(description="Whether this person can start it now.")


type DraftStep = DraftStage | Literal["preparing", "validating"]


class DraftProgress(WireModel):
    revision: int = Field(ge=1)
    sequence: int = Field(ge=1)
    stage: DraftStep


class DraftedWorkflowView(WireModel):
    drafted_id: str
    revision: int = Field(description="The newest revision.")
    card_revision: int = Field(
        description="The newest revision that started a card: the first, a change asked for in "
        "the chat, or a read-back from n8n. An answer makes a revision on the same card. A card "
        "for an older revision settles."
    )
    made_by: Literal["drafter", "answer", "n8n", "refined"] = Field(
        description="How the newest revision was made: by the drafter, by code from an answer, "
        "by a person in n8n (read back by Done, or the start of Build it in the "
        "n8n), or refined on practice copies."
    )
    name: str | None = Field(description="The plan's name. Null until the first plan.")
    state: DraftedState = Field(
        description="drafting while the drafter works; not_drafted with said; draft until Deploy "
        "to live is pressed; waiting for an Approver; deploying while it moves, is tested and "
        "turned on; deployed once it is on; declined; discarded by its drafter, which takes it off "
        "every list for good. A deploy that expired, was withdrawn or whose test failed leaves it "
        "a draft, with deploy saying why."
    )
    words: str = Field(description="The words this revision was drafted from.")
    said: str | None = Field(description="Why it wasn't drafted, in words to show.")
    missing: Literal["booking_system"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="A detail the drafter asked for on this revision. It grants no edit access.",
    )
    progress: DraftProgress | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Latest step reached while drafting. Only a finished card gives the result.",
    )
    instead: str | None = Field(
        default=None,
        description="When it wasn't drafted, a task the drafter could draft in its place, in the "
        "person's kind of words, for a chip that sends it to the Planner. Null when it named none.",
    )
    started_at: datetime
    blocks: list[N8nBlockView] = Field(description="Its blocks in the order a run meets them.")
    report: WorkflowExplained | None = Field(
        description="Code's workflow report of this revision. Null while drafting or when not "
        "drafted."
    )
    needed: int = Field(description="The settings still needed, write keys included.")
    risky: int = Field(
        description="How many things look risky: the report's risk notes, which never stop it "
        '(ADR 0061, section 5). The card reads "3 things look risky." or "Nothing looks '
        'risky."'
    )
    approval_steps: list[ApprovalStepView] = Field(
        description="One for each of our writes, in the revision's order, with whether an Ask an "
        "Approver step stands before it on every path. Empty when it writes nothing."
    )
    settings: list[DraftSettingView] = Field(
        description="Every setting, in the plan's order, then the write keys, the Approvers and "
        "each Ask an Approver step's number of records."
    )
    asks_above: int | None = Field(
        default=None,
        description="Its Ask an Approver steps ask only above this many records in a run (ADR "
        "0070, section 5). The highest number in use, when the steps differ, so another step may "
        "still ask at fewer records or every time. Null when no step uses a number.",
    )
    asks_note: str | None = Field(
        default=None,
        description="A sentence for the number: what a run at or under it does, or why the number "
        "isn't used. Null when no step has one.",
    )
    question: str | None = Field(
        description="The id of the one setting the card asks for now, in the ADR's order. Null "
        "when nothing can be asked now, or it isn't a draft."
    )
    notes: list[str] = Field(
        description="What came back from n8n with this revision that didn't count, such as a "
        "channel typed there that the platform can't post in, in words to show on the card."
    )
    not_changed: str | None = Field(
        default=None,
        description="When the drafter couldn't make the change this revision was asked for: why, "
        "in words to show first on its card. The revision is then the one before it, as it was, "
        "so the draft keeps every way forward. Null otherwise.",
    )
    in_n8n: DraftedInN8nView | None = Field(
        description="Who has its copy open in their own space in n8n, without the "
        "platform's keys. Done in n8n reads it back as a new revision."
    )
    can_edit_in_n8n: bool = Field(
        description="Whether Edit in n8n shows for this person now: an Operator with n8n access, "
        "where an n8n with its editor is linked, on the newest revision of a draft that "
        "nobody has open and no approval waits for, once its copy is built there. False, and "
        "hidden, where there is no practice n8n."
    )
    can_deploy: bool = Field(
        description="Whether Deploy to live shows for this person now: on a draft with nothing "
        "needed and no stop, risk notes or not, or, with approval off, on one still waiting for an "
        "Approver, which the press withdraws."
    )
    can_discard: bool = Field(
        description="Whether Discard shows for this person now: only the Operator who drafted it, "
        "while it is a draft, waits for approval or was declined, and nobody has it open in the "
        "n8n. Discarding withdraws an approval still waiting."
    )
    why_not_deploy: str | None = Field(
        description="Why Deploy to live can't be pressed now, in words shown in its place."
    )
    checks: list[CheckView] = Field(
        default_factory=list[CheckView],
        description="Checks before deploy, on a draft: one line for each place it names and each "
        "system n8n's own blocks use. Deploy to live waits until every line passes, and until "
        "then why_not_deploy reads Fix N checks first.",
    )
    replaced_waiting: bool = Field(
        description="This revision replaced a deploy approval that was still waiting."
    )
    approval: DraftedApprovalView | None = Field(
        description="This revision's deploy approval, once sent."
    )
    deploy: DeployView | None = Field(description="This revision's newest Deploy to live.")
    approval_off: bool = Field(description="Approval is off, so Deploy to live goes live at once.")
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers a press asks now, and why when it is two. Null when there "
        "is no version to deploy.",
    )
    simulation: SimulationView | None = Field(
        description="The newest revision tried on practice copies. Null while drafting or when "
        "not drafted. Waiting while a setting is still needed."
    )
    refinement: RefinementView | None = Field(
        default=None,
        description="Refining the newest revision's Check on practice copies (ADR 0054, "
        "section 7): offered to an Operator, under way, refined, or given up with why. Null when "
        "there is nothing to refine, or refining isn't turned on here.",
    )
    sandbox: DraftedSandboxView | None = Field(
        default=None,
        description="The newest revision's copy in n8n (ADR 0058). Null while "
        "drafting or when not drafted.",
    )
    moved_revision: int | None = Field(
        default=None,
        description="While a deploy left its workflow a draft in the platform's n8n, the revision "
        "that workflow holds, which the workflow's page draws. A newer revision goes into the same "
        "workflow at Deploy to live (W16h A1). Null otherwise.",
    )
    left_out: list[str] = Field(
        default_factory=list[str],
        description="The parts of the request the Planner crossed before the drafter read it, in "
        "the person's own words, which the workflow keeps as its Left out once deployed (plan "
        "4.6). The draft's card names them, so a part it can't do never reads as part of the "
        "draft once the chat is gone. Text for people to read: nothing runs from it.",
    )


class DraftedItemView(WireModel):
    """A drafted workflow not in the platform's n8n yet, as Workflows lists it, so it can be found
    again once the chat that made it is gone."""

    drafted_id: str
    use_case_id: str = Field(
        description="The workflow it becomes once deployed. Its Sticky Note in n8n links to "
        "/workflows/{use_case_id}, which opens this draft until then."
    )
    name: str | None = Field(description="The plan's name. Null until the first plan.")
    state: ListedState = Field(
        description="As the draft card reads it. deploying until n8n takes it, when it moves to "
        "Workflows."
    )
    in_n8n: bool = Field(description="Someone has it open in their own space in n8n.")
    saved_at: datetime = Field(description="When its newest revision was asked for.")
    sent_at: datetime | None = Field(
        description="When Deploy to live was pressed, while it waits for an Approver."
    )
    declined_by: str | None = Field(
        default=None,
        description="The Approver who declined its deploy, by name, while its state is declined. "
        "A declined draft is still a draft, which its maker may change, deploy again or discard.",
    )
    reason: str | None = Field(default=None, description="The reason they gave.")
    approval_to_decide: str | None = Field(
        default=None,
        description="Its deploy approval, while it waits and the person reading may decide it "
        "now, so Home's Needs you has it too. Null otherwise.",
    )


class DraftedListView(WireModel):
    drafted: list[DraftedItemView] = Field(description="The newest saved first.")


class FixScenarioView(WireModel):
    """One scenario's grade on practice systems, as platform-api's own simulation gave it."""

    name: str
    kind: str | None
    verdict: Literal["passed", "failed", "not_tried"]
    step: str | None = Field(description="The block where it stopped, if one did.")
    why: str | None = Field(description="How a failed run ended, as code read it.")


class FixApproversView(WireModel):
    """An Ask an Approver step whose Approver count the fix changes, or that asks on fewer runs
    after it, as each version lays it out. A fix may ask more Approvers, never fewer."""

    step: str
    before: int
    after: int
    above_before: int | None = Field(
        default=None,
        description="The step asked only above this many records. Null when it asked on each run.",
    )
    above_after: int | None = Field(
        default=None,
        description="The step asks only above this many records. Null when it asks on each run.",
    )


type FixCheck = Literal[
    "inside_the_failed_part",
    "every_scenario_passed",
    "safety_check",
    "settings_unchanged",
    "approvers_kept",
]


class FixCheckView(WireModel):
    check: FixCheck
    passed: bool
    words: str = Field(description="What code checked, in code's own words.")


class FixOfAChangeView(WireModel):
    """The change a fix starts from, when its deploy's test run didn't pass (ADR 0055, amended 6
    Dec 2026). The page leads with what differs from the version in use: the change's edits here,
    then the fix's part, which the fix's own changes mark."""

    change_id: str
    words: str = Field(description="What the page says of it, in code's own words.")
    made_by: str = Field(description="The name of the person who made the change.")
    changes: list[str] = Field(
        description="What the change changed from the version in use, in the words its own "
        "approval used. Its approval covered only the change's version, not the fix's part."
    )


class FixEvidenceView(WireModel):
    """What the approval page shows of a fix (ADR 0055, section 7), all of it code's: the cause
    as code confirmed it, the change, each scenario's grade and code's checks. The report's
    reworded text is the AI's help for the reader, never the check."""

    fix_id: str
    run_id: str
    use_case_id: str
    asked_by: str = Field(description="The name of the person who asked for the fix.")
    made_by: Literal["fix_drafter", "person"] = Field(
        description="Who made the change: the Fix drafter, or a person who answered the question "
        "a hand-back asked."
    )
    answered_by: str | None = Field(description="The person who answered, by name.")
    cause: str | None = Field(description="The cause, in code's own words.")
    failure_text: str = Field(
        description="n8n's words for the stop: the stopped run's own message, which the run's "
        "Details show as the failure text."
    )
    failed_part: list[str]
    changes: list[str] = Field(
        description="What the fix changed, block by block, in the words a change approval uses. "
        "A step's Approver count is in approvers instead. For a fix of a change, the fix's part: "
        "what it changed in the change's version."
    )
    approvers: list[FixApproversView] = Field(
        description="Each Ask an Approver step whose Approver count the fix changes, on a row of "
        "its own. Empty when it changes none."
    )
    read_list: str | None = Field(
        description="The repositories the fixed version reads that join the team's read list "
        "once it is turned back on, in code's words. Null when it adds none."
    )
    scenarios: list[FixScenarioView]
    checks: list[FixCheckView]
    of_a_change: FixOfAChangeView | None = Field(
        default=None,
        description="The change the fix starts from, whose edits differ from the version in use "
        "too. Null for a fix of a version that ran live.",
    )


class ChangeCheckView(WireModel):
    check: Literal["every_scenario_passed", "safety_check"]
    passed: bool
    words: str = Field(description="What code checked, in code's own words.")


class ChangeEvidenceView(WireModel):
    """What the approval page shows first of a change to a live workflow (ADR 0058, decision 5):
    what differs from the live version, in plain words, then code's checks and the scenarios it
    ran on practice systems. All of it is code's."""

    change_id: str
    use_case_id: str
    base_version: int = Field(
        description="The version in use it was made from, which keeps running until an Approver "
        "says yes."
    )
    made_by: str = Field(description="The name of the person who changed the copy in n8n.")
    changes: list[str] = Field(
        description="What differs from the live version, in plain words: each step added, "
        "deleted or changed, when it runs and its settings."
    )
    fixed: list[str] = Field(
        description="What Fix it for me set, one line for each block it changed, while the "
        "candidate is the version it kept (ADR 0055, amended 13 Dec 2026). Help for the reader, "
        "never the check.",
    )
    checks: list[ChangeCheckView]
    simulation: SimulationView = Field(description="Its scenarios on practice copies.")


class MovedSystemView(WireModel):
    """A system whose address, account or access changed since the version's deploy record named
    it."""

    system: str
    was_address: str | None = Field(description="Where the record named it.")
    was_account: str | None
    address: str | None = Field(description="Where the platform holds it now.")
    account: str | None
    less_access: bool = Field(
        description="It is where it was, and its sign-in can do less now than the version needs."
    )
    key_removed: bool = Field(
        description="An Admin removed its key since. With an address, the system is connected "
        "again, or is read with no key."
    )


class AgainEvidenceView(WireModel):
    """What the approval page shows first of Deploy to live again: the version in use, which
    doesn't change, and each system that moved since its record. All of it is code's."""

    use_case_id: str
    version: int = Field(description="The version in use, which goes live again as it is.")
    moved: list[MovedSystemView]


class ComparedView(WireModel):
    """What the version is compared with, in a part of its own on the approval page (ADR 0074).
    All of it is code's, from the stored versions and the deploy records."""

    in_use: int = Field(description="The version in use when somebody pressed Deploy to live.")
    changes: list[str] = Field(
        description="What differs from it, in plain words. One line says so when nothing does, or "
        "when the two can't be compared."
    )
    last_approved: str = Field(
        description="Which version an Approver approved last, who did and when, as the request "
        "kept it, or that none was approved before."
    )
    last_approval_id: str | None = Field(
        description="That version's own approval, whose page it links to. Null when there is none."
    )


class DeployApprovalFacts(WireModel):
    """A deploy approval as its page shows it: code's report of the exact version the digest
    binds, what the deploy record says it reaches and whether each write waits for an Approver, and
    when, and whether this person may decide it now, by the run gate's own rule."""

    approval_id: str
    drafted_id: str
    revision: int
    name: str
    digest: str = Field(description="Send it back with the decision.")
    approval: DraftedApprovalView
    made_by: str | None = Field(
        default=None,
        description="Whose draft it is, by name: the drafted workflow's drafter, or the Operator "
        "who set up the Planner layout. The heading names them, and approval.sent_by too when "
        "someone else pressed Deploy to live. Null for a fix, a change or Deploy to live again, "
        "which name their own maker.",
    )
    report: WorkflowExplained
    needs: DeployNeedsView | None = Field(
        default=None,
        description="How many Approvers it asks, and why when it is two. Null for a request with "
        "no deploy record.",
    )
    you_can_decide: bool
    why_not: str | None = Field(description="Why this person can't decide it now.")
    decline_reasons: list[str]
    deploy: DeployView | None = Field(
        description="A drafted workflow's deploy. Null for a fix or a change, which after_yes says."
    )
    systems: list[DeploySystemView] = Field(
        description="Each system it uses, with the address and account the deploy record keeps. "
        "Empty for a fix or a change until they deploy the same way."
    )
    writes: list[DeployWriteView] = Field(
        description="Each of its writes, and whether it waits for an Approver, and when."
    )
    after_yes: AfterYesView | None = Field(
        description="A fix's or a change's state once approved. Null until it is approved, and "
        "for a drafted workflow."
    )
    fix: FixEvidenceView | None = Field(
        default=None,
        description="For a fix to a workflow (ADR 0055): its cause, change, scenarios and code's "
        "checks. Null for a drafted workflow's deploy.",
    )
    change: ChangeEvidenceView | None = Field(
        default=None,
        description="For a change to a live workflow made in n8n (ADR 0058): what "
        "differs from the live version, then code's checks and scenarios. Null otherwise.",
    )
    again: AgainEvidenceView | None = Field(
        default=None,
        description="For Deploy to live again, after a system's address or account changed: "
        "the version in use and each system that moved. Null otherwise.",
    )
    compared: ComparedView | None = Field(
        default=None,
        description="For a workflow with a version in use: what differs from it, and the last "
        "approved version. Null for a new workflow, and for a request from before the platform "
        "kept the last approved version.",
    )
    simulation: SimulationView | None = Field(
        default=None,
        description="For a drafted workflow's deploy or a Planner layout's: the version tried "
        "on practice copies, with each case's result, as the Operator saw it. Null for a fix, "
        "a change or Deploy to live again, which have their own evidence.",
    )
    approvers: int | None = Field(
        default=None,
        description="For a drafted workflow's deploy, a fix or a change: how many Approvers its "
        "Ask an Approver step asks, one after the other, whether or not a write "
        "follows. Null when it has no such step.",
    )
    asks_on_each_run: bool = Field(
        default=True,
        description="False when its Ask an Approver step comes after a proposal, so it asks only "
        "when a run proposes a change, as the workflow page says it. The same reading the "
        "workflow's short words use.",
    )
    asks_above: int | None = Field(
        default=None,
        description="Its Ask an Approver step asks only when a run holds more than this many "
        "records. At or under it a run may go on with nobody asked. Null when it asks every "
        "time (ADR 0070, section 5).",
    )
    asks_note: str | None = Field(
        default=None,
        description="For a step with a number, the sentence to show after who approves: what a run "
        "at or under the number does, or why the number isn't used. Null otherwise.",
    )


class DeployApprovalView(DeployApprovalFacts):
    """A deploy approval: code's report of the exact version the digest binds, what the deploy
    record says it reaches and whether each write waits for an Approver, and when, and whether
    this person may decide it now, by the run gate's own rule. The card says the same, in the
    lines every place draws (ADR 0075)."""

    card: DecisionCard


class DraftWorkflowIn(WireIn):
    words: str = Field(min_length=1, max_length=2000)


class DraftChangeIn(WireIn):
    replace_approval_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Only for an explicit edit after reviewing a pending approval. The exact "
        "approval request the person chose to replace on this revision.",
    )
    from_chat: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        description="For a time-only follow-up outside Ask for a change, the chat which showed "
        "this revision. Only an unambiguous hour on a single existing schedule may change.",
    )
    words: str = Field(min_length=1, max_length=2000)
    revision: int = Field(ge=1, description="The revision the person asks to change.")


class NewerRevisionOut(WireModel):
    """409 for a revision that is no longer the newest: nothing was changed."""

    detail: str
    revision: int = Field(
        ge=1,
        description="The newest revision now. Read the drafted workflow to show it before the "
        "person asks again.",
    )


class DraftDeployIn(WireIn):
    revision: int = Field(ge=1)
    digest: str | None = Field(
        default=None,
        max_length=128,
        description="From the workflow's own page: the digest of the version it drew, as the "
        "workflow's view gives it. The press is refused unless the revision it names is that "
        "version.",
    )


class DraftAnswerIn(WireIn):
    revision: int = Field(ge=1, description="The revision the question was asked on.")
    setting: str = Field(min_length=1, max_length=200)
    choice: str | None = Field(
        default=None, max_length=200, description="One of the question's choices, as its value."
    )
    typed: str | None = Field(
        default=None, min_length=1, max_length=200, description="What the person typed."
    )
    link: str | None = Field(
        default=None,
        min_length=1,
        max_length=2000,
        description="A pasted link to a Jira project, a Confluence page or a GitHub repository. "
        "It counts only when it points at the system the team's key reaches and names a place "
        "that system holds.",
    )


class DraftInN8nIn(WireIn):
    revision: int = Field(ge=1)


class DraftSimulationIn(WireIn):
    revision: int = Field(ge=1, description="The newest revision, to try on practice copies.")


class DeployDecisionIn(WireIn):
    verdict: Literal["approve", "decline"]
    digest: str
    reason: DeployDeclineReason | None = Field(
        default=None, description="Needed to decline, from the short list. None to approve."
    )


def report_settings(
    settings: Sequence[SettingNow], viewer: UserId | None, names: Mapping[UserId, str]
) -> tuple[DraftSetting, ...]:
    """Each setting as the workflow report shows it, with where its value came from in words
    for this viewer. The report says itself when each step asks and where each Tell posts, so a
    step's number and a Tell's place are here only while they are a question to answer."""
    return tuple(
        _draft_setting(s, _said(s, viewer, names))
        for s in settings
        if s.kind not in ("ask_above", "tell") or s.mark == "needed"
    )


def setting_views(
    settings: Sequence[SettingNow],
    options: DrafterFacts,
    viewer: UserId | None,
    names: Mapping[UserId, str],
    listed_at: str | None = None,
    usual: int = USUAL_AT_FIRST,
) -> list[DraftSettingView]:
    """Each setting as the draft card shows it, with its question and choices. `listed_at` is when
    Slack last listed its channels, once it stopped answering. `usual` is the team's usual number
    of records, which a step that asks every time offers first."""
    return [
        _setting_view(
            s, asking(s, options, listed_at), _said(s, viewer, names), options.names, usual
        )
        for s in settings
    ]


def _number_view(setting: SettingNow, usual: int) -> StepNumberView | None:
    if setting.kind != "ask_above" or setting.always_asks is not None:
        return None
    if setting.offers:
        return StepNumberView(above=None, start_at=setting.offers[0])
    above = None if setting.value in (None, EVERY_TIME_VALUE) else int(setting.value)
    return StepNumberView(above=above, start_at=usual if above is None else above)


def _name_of(setting: SettingNow, names: Mapping[str, str]) -> str | None:
    if setting.value is None:
        return None
    given = setting.source.name if setting.source is not None else None
    return given or names.get(setting.value)


def _setting_view(
    setting: SettingNow, question: Asking, said: str, names_of: Mapping[str, str], usual: int
) -> DraftSettingView:
    label = _label(setting)
    return DraftSettingView(
        id=setting.id,
        kind=setting.kind,
        key=question.key,
        label=segments((quoted(label),) if isinstance(label, str) else label),
        value=None if (value := shown(setting)) is None else KEY_SHAPE.sub(HIDDEN, value),
        mark=setting.mark,
        said=said,
        question=question.words,
        choices=[DraftChoiceView(value=c.value, label=c.label) for c in question.choices],
        typed=question.typed,
        waits=question.waits,
        number=_number_view(setting, usual),
        how=None if setting.source is None else setting.source.how,
        name=_name_of(setting, names_of),
        linkable=setting.kind in LINKED,
    )


FROM_DEFAULTS: Final = "From your team’s defaults"
SAID_BY: Final[Mapping[How, tuple[str, str]]] = {
    "words": ("From your words", "From {name}’s words"),
    "chose": ("You chose", "{name} chose"),
    "typed": ("You typed it", "{name} typed it"),
    "n8n": ("You typed it in n8n", "{name} typed it in n8n"),
    "default": (FROM_DEFAULTS, FROM_DEFAULTS),
    "link": ("From your link", "From {name}’s link"),
}
FROM_THE_USUAL: Final = "From team defaults. A guess you can change."
NUMBER_SET: Final = "Set in this draft"
NO_NUMBER: Final = "No number is set"
GUESSED: Final = "I guessed"
NEEDED: Final = "Needed"


def _said(setting: SettingNow, viewer: UserId | None, names: Mapping[UserId, str]) -> str:
    """Where a value came from, in words for whoever reads it."""
    if setting.kind == "ask_above" and setting.mark != "needed":
        if setting.always_asks is not None:
            return setting.always_asks
        if setting.mark == "guessed":
            return FROM_THE_USUAL
        if setting.source is None:
            return NO_NUMBER if setting.value == EVERY_TIME_VALUE else NUMBER_SET
    if setting.mark == "guessed":
        return FROM_DEFAULTS if setting.source is not None else GUESSED
    if setting.mark == "needed" or setting.source is None:
        return NEEDED
    yours, theirs = SAID_BY[setting.source.how]
    by = setting.source.by
    if by is None:
        return (
            "From the words it was asked in"
            if setting.source.how == "words"
            else theirs.format(name="Someone")
        )
    return yours if by == viewer else theirs.format(name=names.get(by, "Someone"))


def _label(setting: SettingNow) -> str | Words:
    """The plan's label, shown in quotes, or code's own words for a setting the builder adds."""
    if setting.kind in ("key", "ask_above", "tell"):
        return (f"{setting.label} ", quoted(setting.block or ""))
    if setting.kind == "approvers":
        return (setting.label,)
    return setting.label


def _value_words(setting: SettingNow) -> str | Words:
    """The value as the report shows it: a run time in code's words, else as written."""
    value = shown(setting) or ""
    return (value,) if setting.kind in ("run_time", "approvers") else value


def _draft_setting(setting: SettingNow, said: str) -> DraftSetting:
    if setting.mark == "needed" or setting.value is None:
        given: Filled | Guessed | Needed = Needed()
    elif setting.mark == "guessed":
        given = Guessed(_value_words(setting))
    else:
        given = Filled(_value_words(setting))
    return DraftSetting(_label(setting), given, said)
