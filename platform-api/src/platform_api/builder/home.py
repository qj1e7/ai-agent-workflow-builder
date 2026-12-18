from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Literal, Protocol

from pydantic import Field

from platform_api.builder.models import (
    DeployKind,
    DeploySubject,
    DraftView,
    FixReason,
    LiveCheckView,
    RenamingView,
    RepositoryMoveView,
    UseCaseView,
    WatchedSoftwareView,
    fix_of,
    stops_wait_in,
)
from platform_api.builder.paging import Cursor, Place, cursor_text, page_of
from platform_api.builder.service import Builder
from platform_api.builder.team_requests import (
    FOLLOWING_UP,
    FollowingUpItem,
    FollowingUpPage,
    TeamRequests,
)
from platform_api.monitoring import Advice, explain_failure, what_happened
from platform_api.orchestration import (
    Ask,
    Because,
    Change,
    ConfirmationKind,
    ConfirmationRow,
    ConnectionCheck,
    ConnectionId,
    ConnectionState,
    DeclinedTest,
    News,
    PersonRuns,
    QuestionForYou,
    SetUpState,
    Stopped,
    UnansweredDeploy,
    UnansweredRun,
    Waiting,
    confirmation_summary,
    deploy_link,
    without_stops_of,
)
from platform_api.shared import ApprovalId, Principal, Role, RunId, UserId, may_change_settings
from platform_api.wire import FailureReason, LiveCheckStop, RepoName, Trigger, WireModel

SHOWN = 10
"""Each part of Needs you sends this many rows a page."""
LISTED = 50
"""Waiting on others sends this many rows a page."""
NAME_SHOWN = 80
NEEDS_LISTS = ("approvals", "stopped", "declined", "questions_for_me")
WAITING_LIST = "waiting_on_others"
ENDS = (
    "When the request ends if nobody answers, two working days after it was sent (ADR 0076). "
    "Nothing is written and nothing goes live then."
)
NEXT = "Pass it as `after` to read the next page. Null when every row has been sent."


class ChangeLine(WireModel):
    connector: str
    operation: str
    title: str | None


class ApprovalItem(WireModel):
    run_id: RunId
    approval_id: ApprovalId
    use_case_id: str
    use_case_name: str
    started_by: UserId
    started_by_name: str | None = Field(
        description="Null when the person who started it is no longer on the list."
    )
    trigger: Trigger
    started_at: datetime
    step: int = Field(description="The step waiting for approval, from 0.")
    steps: int
    step_label: str
    changes: int = Field(description="How many changes the run would write.")
    first_changes: list[ChangeLine] = Field(description="The first few of them.")
    expires_at: datetime | None = Field(
        description=f"{ENDS} Null for a request made before requests could end."
    )


class ConfirmationItem(WireModel):
    confirmation_id: str
    kind: ConfirmationKind
    summary: str
    about_name: str | None = Field(description="The person a role change is about.")
    on: bool = Field(
        description="False when the request ends a role or turns approval off, else true."
    )
    asked_by_name: str
    asked_at: datetime


class StoppedItem(WireModel):
    run_id: RunId
    use_case_id: str
    use_case_name: str
    started_at: datetime
    stopped_at: datetime
    reason: FailureReason
    retryable: bool
    what_happened: str = Field(
        description="Why it stopped, in the AI troubleshooter's one sentence, the words the "
        "workflow's row and its run say."
    )
    advice: Advice = Field(description="The AI troubleshooter's reason and what to do.")
    live_check_words: str | None = Field(
        default=None,
        description="When the live check stopped the run (reason LiveCheck), the check's own "
        "words for the stop, as the run page leads with them (ADR 0067). Else null.",
    )
    live_check_result: LiveCheckStop | None = Field(
        default=None,
        description="What the check found when it stopped the run, so the lead is chosen from "
        "it and never from the words: a write that no longer fits, a key refused, or no answer "
        "(a check that couldn't finish is no answer). Null when the check didn't stop the run.",
    )


class WaitingItem(WireModel):
    run_id: RunId
    use_case_id: str
    use_case_name: str
    trigger: Trigger
    started_at: datetime
    step: int
    steps: int
    because: Because = Field(
        description="Why this person cannot approve: they started, retried or own the run, "
        "or they approved an earlier step."
    )


class UnansweredItem(WireModel):
    """A request this person made that ended with no answer (ADR 0076)."""

    approval_id: ApprovalId
    kind: Literal["run"] | DeployKind = Field(
        description="What the request was about: a run's next steps, or Deploy to live of a "
        "draft, a change, a fix, or a workflow a system change turned off."
    )
    name: str = Field(description="The workflow, or the change or the fix to it.")
    use_case_id: str
    ended_at: datetime


class SettingsNewsItem(WireModel):
    """A change another Admin made to what happens when nobody answers (ADR 0076)."""

    id: int
    said: str = Field(description="Who changed what, as the settings history keeps it.")
    changed_at: datetime


class DeclinedItem(WireModel):
    run_id: RunId
    use_case_id: str
    use_case_name: str
    started_at: datetime
    declined_at: datetime
    declined_by: UserId
    declined_by_name: str | None = Field(
        description="Null when the Approver who declined is no longer on the list."
    )
    decline_reason: str | None = Field(
        description="Why the Approver declined, when they gave a reason."
    )
    test_refused: str | None = Field(
        default=None,
        description="For a draft, why Do a check again would make no run, in words to show, "
        "as the press would answer (ADR 0061, amended 6 Dec 2026). Null when it would start, "
        "and for a workflow that isn't a draft. The Portal offers it only when this is null.",
    )


class QuestionItem(WireModel):
    question_id: str
    approval_id: ApprovalId
    run_id: RunId
    use_case_id: str
    use_case_name: str
    asked_by: UserId
    asked_by_name: str | None = Field(
        description="Null when the Approver who asked is no longer on the list."
    )
    asked_at: datetime
    text: str


class DeployApprovalItem(WireModel):
    """A drafted workflow's deploy approval that this person may decide now (ADR 0051)."""

    approval_id: str
    drafted_id: str
    name: str
    sent_by_name: str
    kind: DeployKind = Field(
        description="What it asks about: a draft, a change to a live workflow, a fix, or Deploy "
        "to live again, so Needs you words it as its approval page does."
    )
    made_by_name: str | None = Field(
        default=None,
        description="Whose it is, by name, as its approval page's heading names them: a draft's "
        "maker, a change's opener or a fix's asker. Null for Deploy to live again.",
    )
    use_case_id: str | None = Field(
        default=None, description="The workflow it belongs to. Null when it is not known."
    )
    sent_at: datetime
    expires_at: datetime | None = Field(description=ENDS)
    link: str = Field(description="Its approval page, as the Teams card opens it.")


class DraftItem(WireModel):
    draft_id: str
    name: str | None = Field(description="The draft's `name`, when the Portal saved one.")
    step: int | None
    saved_at: datetime


class ComingUp(WireModel):
    use_case_id: str
    name: str
    template: str
    next_run_at: datetime
    time_zone: str = Field(
        description="The time zone of its schedule, as on the workflow, so every page shows "
        "the next run at the same hour."
    )
    more: int = Field(description="How many other workflows have a next run.")


class ConnectionItem(WireModel):
    id: ConnectionId
    name: str
    state: ConnectionState
    problem: str | None
    fix: str | None
    checked_at: datetime | None = Field(
        description="When the result shown was found. Null while nothing has been tried with "
        "the address and key in use now."
    )
    last_ok_at: datetime | None
    expires_at: datetime | None = Field(
        description="When the system says the key runs out. A working connection is here only "
        "when that is soon."
    )


class FixItem(WireModel):
    use_case_id: str
    use_case_name: str
    why: FixReason = Field(
        description="Why it can't run: no deploy record counts for its version in use "
        "(not_deployed), it has a stop the safety checker found (cant_run), or, for an "
        "Operator, the platform turned it off because a system it uses moved (system_moved, "
        "its deploy-again answer names the way back) or it was changed in n8n (changed_in_n8n, "
        "Put back does)."
    )


def fix_items(use_cases: Sequence[UseCaseView], operator: bool) -> list[FixItem]:
    """The workflows that need someone before they can run, as `fix_of` names them."""
    return [
        FixItem(use_case_id=u.use_case_id, use_case_name=u.name, why=why)
        for u in use_cases
        if (why := fix_of(u, operator)) is not None
    ]


class RepositoryMovedItem(WireModel):
    use_case_id: str
    use_case_name: str
    lines: list[str] = Field(
        description="One line for each repository that moved, as the workflow's page says it: "
        '"facebook/react moved to react/react."'
    )
    moves: list[RepositoryMoveView] = Field(
        description="The same moves by name, for the row's one action, Use react/react, which "
        "makes a new version for Deploy to live (ADR 0065, amended 18 Dec 2026)."
    )
    renaming: RenamingView | None = Field(
        description="The change that new version is, while it is on its way to live, with its own "
        "names and where it stands. The row then opens the workflow, where it is deployed, in "
        "place of Use react/react. Null otherwise."
    )


def moved_items(use_cases: Sequence[UseCaseView], operator: bool) -> list[RepositoryMovedItem]:
    """For an Operator, the workflows that read a GitHub repository that moved since it was
    approved. They still read the same repository (ADR 0065), until a version that reads the new
    name goes live, which Use react/react makes."""
    if not operator:
        return []
    return [
        RepositoryMovedItem(
            use_case_id=u.use_case_id,
            use_case_name=u.name,
            lines=u.repositories_moved,
            moves=u.repository_moves,
            renaming=u.renaming,
        )
        for u in use_cases
        if u.repositories_moved
    ]


class LiveCheckItem(WireModel):
    use_case_id: str
    use_case_name: str
    live_check: LiveCheckView = Field(description="As the workflow's page has it.")
    run_stopped: bool = Field(
        description="The run the live check stopped at its start (live_check.stopped_run_id) is "
        "one of this person's stopped runs, so it shows here, as part of this row, and not as a "
        "stopped run of its own: one item for the workflow (ADR 0066)."
    )


def stops_in_rows(
    use_cases: Sequence[UseCaseView], runs: PersonRuns, operator: bool
) -> frozenset[RunId]:
    """The stopped runs an Operator's live check rows show as part of them, which Needs you then
    lists only there (ADR 0067, section 4: a run the check stopped and the row are one item)."""
    if not operator:
        return frozenset()
    stopped = {s.run.run_id for s in runs.stopped}
    return frozenset(
        run
        for u in use_cases
        if u.live_check is not None
        and (run := u.live_check.stopped_run_id) is not None
        and run in stopped
    )


def without_runs(runs: PersonRuns, in_rows: Collection[RunId]) -> PersonRuns:
    return replace(runs, stopped=tuple(s for s in runs.stopped if s.run.run_id not in in_rows))


def live_check_items(
    use_cases: Sequence[UseCaseView], in_rows: Collection[RunId], operator: bool
) -> list[LiveCheckItem]:
    """For an Operator, each live workflow whose write no longer fits, confirmed by a second
    reading, with who can fix it (ADR 0067, section 8)."""
    if not operator:
        return []
    return [
        LiveCheckItem(
            use_case_id=u.use_case_id,
            use_case_name=u.name,
            live_check=check,
            run_stopped=check.stopped_run_id is not None and check.stopped_run_id in in_rows,
        )
        for u in use_cases
        if (check := u.live_check) is not None
    ]


class AddressItem(WireModel):
    software_id: str
    name: str
    repo: RepoName = Field(description="The repository saved for it.")
    moved_to: RepoName | None = Field(
        description="The repository GitHub now calls it, when it was renamed. The Operator may "
        "switch the list to it."
    )
    not_found: bool = Field(
        description="GitHub said the saved repository does not exist and named no new home."
    )
    checked_at: datetime | None


class NeedsPage(WireModel):
    """One page of the parts of Needs you that can run long. Each total counts every row."""

    approvals: list[ApprovalItem] = Field(
        description="Runs waiting for approval this person may give, the newest first, 10 a page."
    )
    approvals_total: int
    stopped: list[StoppedItem] = Field(
        description="Stopped runs an Operator started, owns or retried, while each is the "
        "newest run of its workflow. The newest first, 10 a page."
    )
    stopped_total: int
    declined: list[DeclinedItem] = Field(
        description="An Operator's own checks that an Approver declined, while each is the "
        "newest run of its workflow, the newest decline first. One leaves when the workflow "
        "runs again. 10 a page."
    )
    declined_total: int
    questions_for_me: list[QuestionItem] = Field(
        description="Questions Approvers asked this person on requests they started, or whose "
        "schedule they own, while each request waits for approval and the question has no answer. "
        "The newest first, 10 a page."
    )
    questions_for_me_total: int
    next: str | None = Field(description=NEXT)


class WaitingPage(WireModel):
    waiting_on_others: list[WaitingItem] = Field(
        description="Runs waiting for someone else's approval that this person is part of, the "
        "newest first, 50 a page."
    )
    waiting_on_others_total: int
    next: str | None = Field(description=NEXT)


class HomeOut(WireModel):
    """The first page of each list that can run long, with its total, and the cursor that reads
    the rest, so every row a total counts can be reached."""

    approvals: list[ApprovalItem] = Field(
        description="Runs waiting for approval this person may give, the newest first. The first "
        "10."
    )
    approvals_total: int
    confirmations: list[ConfirmationItem] = Field(
        description="Setup changes this person may confirm, the newest first."
    )
    stopped: list[StoppedItem] = Field(
        description="Stopped runs an Operator started, owns or retried, while each is the "
        "newest run of its workflow. The newest first. The first 10."
    )
    stopped_total: int
    waiting_on_others: list[WaitingItem] = Field(
        description="Runs waiting for someone else's approval that this person is part of. The "
        "first 50."
    )
    waiting_on_others_total: int
    waiting_on_others_next: str | None = Field(
        description="Pass it as `after` to `/api/v1/home/waiting-on-others` for the rest. Null "
        "when all are here."
    )
    declined: list[DeclinedItem] = Field(
        description="An Operator's own checks that an Approver declined, while each is the "
        "newest run of its workflow, the newest decline first. They are part of Needs you, and "
        "one leaves when the workflow runs again. The first 10."
    )
    declined_total: int
    questions_for_me: list[QuestionItem] = Field(
        description="Questions Approvers asked this person on requests they started, or whose "
        "schedule they own, while each request waits for approval and the question has no answer. "
        "The newest first. They are part of Needs you. The first 10."
    )
    questions_for_me_total: int
    needs_next: str | None = Field(
        description="Pass it as `after` to `/api/v1/home/needs` for the rest of approvals, "
        "stopped, declined and questions_for_me. Null when all are here."
    )
    deploy_approvals: list[DeployApprovalItem] = Field(
        description="Drafted workflows' deploy approvals this person may decide now, the newest "
        "first. They are part of Needs you, and the Teams button counts them with the runs."
    )
    unanswered: list[UnansweredItem] = Field(
        description="This person's own requests that ended with no answer, the newest first and "
        "only the newest of each workflow's runs and of its deploys: a run they started or whose "
        "schedule they own, and a Deploy to live they pressed. Part of Needs you. One leaves once "
        "they ask again or put it away."
    )
    settings_news: list[SettingsNewsItem] = Field(
        description="For an Admin, what another Admin changed about reminders and backup "
        "Approvers, the newest first. Part of Needs you. One leaves once they put it away."
    )
    drafts: list[DraftItem] = Field(description="An Operator's own drafts, the last saved first.")
    following_up: list[FollowingUpItem] = Field(
        description="This person's own requests to the team, Ask the team and Report to "
        "support, the newest first, with the status and the latest reply. The first 50. A "
        "request marked Done leaves after 30 days."
    )
    following_up_total: int
    following_up_next: str | None = Field(
        description="Pass it as `after` to `/api/v1/home/following-up` for the rest. Null when "
        "all are here."
    )
    replied: list[FollowingUpItem] = Field(
        description="This person's own requests that someone on the team has replied to since "
        "they last opened them, the newest reply first, each with that reply. They are part of "
        "Needs you, and a request leaves this list when its asker opens it. Done requests "
        "leave after 30 days."
    )
    coming_up: ComingUp | None = Field(description="The workflow that runs next, if any.")
    workflows: int = Field(
        description="How many rows this person sees on Workflows: the team's workflows, the "
        "drafted workflows they described that aren't set up yet, and those whose deploy "
        "approval they may decide now."
    )
    repositories_moved: list[RepositoryMovedItem] = Field(
        description="For an Operator, each workflow whose version in use reads a GitHub "
        "repository that moved since it was approved, in the words its page says. It still "
        "reads the same repository, by GitHub's id (ADR 0065). Part of Needs you.",
    )
    live_checks: list[LiveCheckItem] = Field(
        description="For an Operator, each live workflow whose write the daily live check found "
        "no longer fits, confirmed by a second reading a few minutes later, with who can fix it "
        "(ADR 0067). One row for each workflow: a run the check stopped that is one of this "
        "person's stopped runs is part of its row, and not in stopped or stopped_total. Part of "
        "Needs you.",
    )
    fixes: list[FixItem] = Field(
        description="Workflows that can't run, which this person has a button for: a version "
        "that needs a fix, or, for an Operator, one the platform turned off. They are part of "
        "Needs you."
    )
    addresses: list[AddressItem] = Field(
        description="For an Operator, the watched software whose repository GitHub moved or "
        "cannot find, as the latest check left it, in the order of the Software page. The same "
        "rows the Software page lists under Needs attention."
    )
    connections: list[ConnectionItem] = Field(
        description="For an Admin, who fixes them in Settings (ADR 0069), the connections that "
        "do not work and the keys that run out soon, as the last check left them, and the AI "
        "model while none is set up, as its settings say now. Home never starts a check."
    )


class RunsForPerson(Protocol):
    async def runs_for(self, viewer: Principal) -> PersonRuns: ...


class SetUpsForHome(Protocol):
    async def waiting_for(self, principal: Principal) -> list[SetUpState]: ...


class UnansweredForHome(Protocol):
    async def deploys(self, sent: Collection[ApprovalId]) -> list[UnansweredDeploy]: ...

    async def put_away(self, approval_id: ApprovalId, person: Principal) -> bool: ...


type SentUnanswered = Callable[[UserId], Awaitable[Mapping[ApprovalId, str]]]
"""A person's deploy requests nobody answered that they haven't asked again, each with its
workflow (`Deploys.unanswered`)."""

type Subjects = Callable[[Sequence[str]], Awaitable[Mapping[str, DeploySubject]]]
"""Whose draft each deploy approval asks about, by the id it is filed under."""


class NewsForHome(Protocol):
    async def news(self, viewer: Principal) -> list[News]: ...

    async def put_away(self, change: int, viewer: Principal) -> bool: ...


class ConnectionsForHome(Protocol):
    async def needing_attention(self) -> list[ConnectionCheck]: ...


class AddressesForHome(Protocol):
    async def needing_attention(self) -> list[WatchedSoftwareView]: ...


class PeopleForHome(Protocol):
    async def confirmations(self, viewer: Principal) -> list[ConfirmationRow]: ...

    async def listed(self) -> list[Principal]: ...


def _connection(check: ConnectionCheck) -> ConnectionItem:
    return ConnectionItem(
        id=check.id,
        name=check.name,
        state=check.state,
        problem=check.problem,
        fix=check.fix,
        checked_at=check.checked_at,
        last_ok_at=check.last_ok_at,
        expires_at=check.expires_at,
    )


def _address(row: WatchedSoftwareView) -> AddressItem:
    return AddressItem(
        software_id=row.id,
        name=row.name,
        repo=row.source.ref,
        moved_to=row.moved_to,
        not_found=row.not_found,
        checked_at=row.checked_at,
    )


def _change(change: Change) -> ChangeLine:
    return ChangeLine(connector=change.connector, operation=change.operation, title=change.title)


def _approval(ask: Ask, names: dict[UserId, str]) -> ApprovalItem:
    run = ask.run
    return ApprovalItem(
        run_id=run.run_id,
        approval_id=ask.approval_id,
        use_case_id=run.use_case_id,
        use_case_name=run.use_case_name,
        started_by=run.started_by,
        started_by_name=names.get(run.started_by),
        trigger=run.trigger,
        started_at=run.started_at,
        step=ask.step,
        steps=ask.steps,
        step_label=ask.step_label,
        changes=ask.changes,
        first_changes=[_change(c) for c in ask.first_changes],
        expires_at=ask.expires_at,
    )


def _stopped(stop: Stopped) -> StoppedItem:
    run = stop.run
    return StoppedItem(
        run_id=run.run_id,
        use_case_id=run.use_case_id,
        use_case_name=run.use_case_name,
        started_at=run.started_at,
        stopped_at=stop.stopped_at,
        reason=stop.failure.reason,
        retryable=stop.retryable,
        what_happened=what_happened(stop.failure),
        advice=explain_failure(stop.failure, stop.retry),
        live_check_words=stop.failure.message if stop.failure.reason == "LiveCheck" else None,
        live_check_result=stop.failure.live_check if stop.failure.reason == "LiveCheck" else None,
    )


def _waiting(wait: Waiting) -> WaitingItem:
    run = wait.run
    return WaitingItem(
        run_id=run.run_id,
        use_case_id=run.use_case_id,
        use_case_name=run.use_case_name,
        trigger=run.trigger,
        started_at=run.started_at,
        step=wait.step,
        steps=wait.steps,
        because=wait.because,
    )


def _declined(test: DeclinedTest, names: dict[UserId, str]) -> DeclinedItem:
    run = test.run
    return DeclinedItem(
        run_id=run.run_id,
        use_case_id=run.use_case_id,
        use_case_name=run.use_case_name,
        started_at=run.started_at,
        declined_at=test.declined_at,
        declined_by=test.declined_by,
        declined_by_name=names.get(test.declined_by),
        decline_reason=test.reason,
    )


def _question(asked: QuestionForYou, names: dict[UserId, str]) -> QuestionItem:
    run, question = asked.run, asked.question
    return QuestionItem(
        question_id=question.id,
        approval_id=question.approval_id,
        run_id=run.run_id,
        use_case_id=run.use_case_id,
        use_case_name=run.use_case_name,
        asked_by=question.asked_by,
        asked_by_name=names.get(question.asked_by),
        asked_at=question.asked_at,
        text=question.text,
    )


def _confirmation(row: ConfirmationRow) -> ConfirmationItem:
    c = row.confirmation
    return ConfirmationItem(
        confirmation_id=c.id,
        kind=c.kind,
        summary=confirmation_summary(c, row.about),
        about_name=row.about.display if row.about is not None else None,
        on=c.gives,
        asked_by_name=row.asked_by_name,
        asked_at=c.asked_at,
    )


def _unanswered_run(row: UnansweredRun) -> UnansweredItem:
    return UnansweredItem(
        approval_id=row.approval_id,
        kind="run",
        name=row.run.use_case_name,
        use_case_id=row.run.use_case_id,
        ended_at=row.ended_at,
    )


def _set_up(
    state: SetUpState, subject: DeploySubject | None, maker: str | None
) -> DeployApprovalItem:
    request = state.request
    return DeployApprovalItem(
        approval_id=request.id,
        drafted_id=request.drafted_id,
        name=request.name,
        sent_by_name=state.names.get(request.sent_by, "Someone"),
        kind="draft" if subject is None else subject.kind,
        made_by_name=maker,
        use_case_id=None if subject is None else subject.use_case_id,
        sent_at=request.created_at,
        expires_at=request.expires_at,
        link=deploy_link(request.id),
    )


def _draft(draft: DraftView) -> DraftItem:
    saved = draft.content.get("name")
    name = saved.strip() if isinstance(saved, str) and saved.strip() else None
    if name is not None and len(name) > NAME_SHOWN:
        name = name[: NAME_SHOWN - 1].rstrip() + "…"
    return DraftItem(draft_id=draft.draft_id, name=name, step=draft.step, saved_at=draft.saved_at)


def _coming_up(use_cases: Sequence[UseCaseView]) -> ComingUp | None:
    scheduled = [
        (u.next_run_at, u.schedule, u)
        for u in use_cases
        if u.next_run_at is not None and u.schedule is not None
    ]
    if not scheduled:
        return None
    at, schedule, first = min(scheduled, key=lambda row: (row[0], row[2].use_case_id))
    return ComingUp(
        use_case_id=first.use_case_id,
        name=first.name,
        template=first.template,
        next_run_at=at,
        time_zone=schedule.time_zone,
        more=len(scheduled) - 1,
    )


def _run_place(row: Ask | Stopped | Waiting) -> Place:
    """Where the run sits among runs started, the newest first, as the runs are read."""
    return Place(row.run.started_at, row.run.run_id)


def _part[R](
    rows: Sequence[R],
    place: Callable[[R], Place],
    name: str,
    after: Cursor | None,
    left: dict[str, Place],
    size: int = SHOWN,
) -> list[R]:
    """One list's rows on this page. A list the cursor leaves out has sent all its rows."""
    if after is not None and name not in after:
        return []
    page, rest = page_of(rows, place, None if after is None else after[name], size)
    if rest is not None:
        left[name] = rest
    return page


def _needs_page(
    runs: PersonRuns,
    live: set[str],
    names: dict[UserId, str],
    after: Cursor | None,
) -> NeedsPage:
    stopped = [s for s in runs.stopped if s.run.use_case_id in live]
    declined = [d for d in runs.declined if d.run.use_case_id in live]
    left: dict[str, Place] = {}
    return NeedsPage(
        approvals=[
            _approval(a, names) for a in _part(runs.asks, _run_place, "approvals", after, left)
        ],
        approvals_total=len(runs.asks),
        stopped=[_stopped(s) for s in _part(stopped, _run_place, "stopped", after, left)],
        stopped_total=len(stopped),
        declined=[
            _declined(d, names)
            for d in _part(
                declined, lambda d: Place(d.declined_at, d.run.run_id), "declined", after, left
            )
        ],
        declined_total=len(declined),
        questions_for_me=[
            _question(q, names)
            for q in _part(
                runs.questions,
                lambda q: Place(q.question.asked_at, q.question.id),
                "questions_for_me",
                after,
                left,
            )
        ],
        questions_for_me_total=len(runs.questions),
        next=cursor_text(left),
    )


def _waiting_page(runs: PersonRuns, after: Cursor | None) -> WaitingPage:
    left: dict[str, Place] = {}
    waiting = _part(runs.waiting, _run_place, WAITING_LIST, after, left, LISTED)
    return WaitingPage(
        waiting_on_others=[_waiting(w) for w in waiting],
        waiting_on_others_total=len(runs.waiting),
        next=cursor_text(left),
    )


class Home:
    def __init__(
        self,
        builder: Builder,
        runs: RunsForPerson,
        people: PeopleForHome,
        requests: TeamRequests,
        connections: ConnectionsForHome,
        addresses: AddressesForHome,
        setups: SetUpsForHome | None = None,
        unanswered: UnansweredForHome | None = None,
        news: NewsForHome | None = None,
    ) -> None:
        self._builder = builder
        self._runs = runs
        self._people = people
        self._requests = requests
        self._connections = connections
        self._addresses = addresses
        self._setups = setups
        self._unanswered = unanswered
        self._news = news
        self._sent: SentUnanswered | None = None
        self._drafted: Callable[[Principal], Awaitable[int]] | None = None
        self._subjects: Subjects | None = None

    def counts_drafted(self, listed: Callable[[Principal], Awaitable[int]]) -> None:
        """How many drafted workflows Workflows lists for a person, bound once they are built."""
        self._drafted = listed

    def reads_subjects(self, subjects: Subjects) -> None:
        """What each deploy approval asks about, and whose it is, bound once drafted workflows are
        built."""
        self._subjects = subjects

    def reads_deploys(self, sent: SentUnanswered) -> None:
        """Which of a person's deploy requests nobody answered, bound once deploys are built."""
        self._sent = sent

    async def put_away(self, approval_id: ApprovalId, person: Principal) -> bool:
        """Takes a request nobody answered off this person's Needs you. False when it isn't
        theirs, or it didn't end that way."""
        return self._unanswered is not None and await self._unanswered.put_away(approval_id, person)

    async def put_news_away(self, change: int, person: Principal) -> bool:
        """Takes an Admin's news off their own Needs you. False when it was never told to them."""
        return self._news is not None and await self._news.put_away(change, person)

    async def _unanswered_deploys(self, viewer: Principal) -> list[UnansweredItem]:
        if self._sent is None or self._unanswered is None:
            return []
        sent = await self._sent(viewer.user_id)
        if not sent:
            return []
        ended = await self._unanswered.deploys(sent)
        subjects: Mapping[str, DeploySubject] = (
            {}
            if self._subjects is None or not ended
            else await self._subjects([deploy.subject_id for deploy in ended])
        )
        return [
            UnansweredItem(
                approval_id=deploy.approval_id,
                kind="draft" if (of := subjects.get(deploy.subject_id)) is None else of.kind,
                name=deploy.name,
                use_case_id=sent[deploy.approval_id],
                ended_at=deploy.ended_at,
            )
            for deploy in ended
        ]

    async def _deploy_approvals(
        self, viewer: Principal, names: Mapping[UserId, str]
    ) -> list[DeployApprovalItem]:
        """The deploy approvals this person may decide now, each naming the draft's maker beside
        its sender, as its approval page does."""
        states = [] if self._setups is None else await self._setups.waiting_for(viewer)
        ids = [state.request.drafted_id for state in states]
        subjects: Mapping[str, DeploySubject] = (
            {} if self._subjects is None or not ids else await self._subjects(ids)
        )
        return [
            _set_up(
                state,
                subject := subjects.get(state.request.drafted_id),
                None
                if subject is None or subject.maker is None
                else names.get(subject.maker, "Someone"),
            )
            for state in states
        ]

    async def deploys_needing(
        self, viewer: Principal
    ) -> dict[str, Literal["approval", "unanswered"]]:
        """The workflows whose Deploy to live this person may decide now, or asked for and nobody
        answered, so a workflow needs them exactly when their Home has its row."""
        found: dict[str, Literal["approval", "unanswered"]] = {
            item.use_case_id: "unanswered" for item in await self._unanswered_deploys(viewer)
        }
        for item in await self._deploy_approvals(viewer, await self._names()):
            if item.use_case_id is not None:
                found[item.use_case_id] = "approval"
        return found

    async def _names(self) -> dict[UserId, str]:
        return {p.user_id: p.display for p in await self._people.listed()}

    async def needs(self, viewer: Principal, after: Cursor | None) -> NeedsPage:
        """The page of Needs you after the cursor `needs_next` or an earlier page gave out, or
        the first page, as Home has it."""
        use_cases = (await self._builder.list_use_cases()).use_cases
        live = {u.use_case_id for u in use_cases}
        runs = without_stops_of(await self._runs.runs_for(viewer), stops_wait_in(use_cases))
        operator = Role.OPERATOR in viewer.roles
        runs = without_runs(runs, stops_in_rows(use_cases, runs, operator))
        return await self._tested_again(
            _needs_page(runs, live, await self._names(), after), use_cases
        )

    async def _tested_again(self, page: NeedsPage, use_cases: Sequence[UseCaseView]) -> NeedsPage:
        """Each declined test run of a draft says whether Do a test run again would start, as the
        press would answer, so Home never offers a button the platform refuses (principle 9)."""
        drafts = {u.use_case_id for u in use_cases if u.state == "draft"}
        declined = [
            item.model_copy(
                update={"test_refused": await self._builder.test_run_refused(item.use_case_id)}
            )
            if item.use_case_id in drafts
            else item
            for item in page.declined
        ]
        return page.model_copy(update={"declined": declined})

    async def waiting_on_others(self, viewer: Principal, after: Cursor | None) -> WaitingPage:
        return _waiting_page(await self._runs.runs_for(viewer), after)

    async def following_up(self, viewer: Principal, after: Cursor | None) -> FollowingUpPage:
        place = None if after is None else after[FOLLOWING_UP]
        return await self._requests.following_up(viewer, place)

    async def for_person(self, viewer: Principal) -> HomeOut:
        runs = await self._runs.runs_for(viewer)
        names = await self._names()
        confirmations = sorted(
            (row for row in await self._people.confirmations(viewer) if row.why_not is None),
            key=lambda row: row.confirmation.asked_at,
            reverse=True,
        )
        use_cases = (await self._builder.list_use_cases()).use_cases
        operator = Role.OPERATOR in viewer.roles
        live = {u.use_case_id for u in use_cases}
        shown = without_stops_of(runs, stops_wait_in(use_cases))
        in_rows = stops_in_rows(use_cases, shown, operator)
        needs = await self._tested_again(
            _needs_page(
                without_runs(shown, in_rows),
                live,
                names,
                None,
            ),
            use_cases,
        )
        waiting = _waiting_page(runs, None)
        unanswered = [
            *(_unanswered_run(u) for u in runs.unanswered if u.run.use_case_id in live),
            *await self._unanswered_deploys(viewer),
        ]
        drafts = (await self._builder.list_drafts(viewer)).drafts if operator else []
        following = await self._requests.following_up(viewer, None)
        # Only an Admin can fix a connection in Settings (ADR 0069), so only an Admin is asked to.
        admin = may_change_settings(viewer.roles)
        connections = await self._connections.needing_attention() if admin else []
        addresses = await self._addresses.needing_attention() if operator else []
        replied = await self._requests.replied(viewer)
        # Workflows lists drafted rows for an Operator or an Approver only (I12, walk Z1 W3).
        drafting = operator or Role.APPROVER in viewer.roles
        drafted = await self._drafted(viewer) if drafting and self._drafted is not None else 0
        return HomeOut(
            approvals=needs.approvals,
            approvals_total=needs.approvals_total,
            confirmations=[_confirmation(row) for row in confirmations],
            stopped=needs.stopped,
            stopped_total=needs.stopped_total,
            declined=needs.declined,
            declined_total=needs.declined_total,
            questions_for_me=needs.questions_for_me,
            questions_for_me_total=needs.questions_for_me_total,
            needs_next=needs.next,
            waiting_on_others=waiting.waiting_on_others,
            waiting_on_others_total=waiting.waiting_on_others_total,
            waiting_on_others_next=waiting.next,
            deploy_approvals=await self._deploy_approvals(viewer, names),
            unanswered=sorted(unanswered, key=lambda u: (u.ended_at, u.approval_id), reverse=True),
            settings_news=[
                SettingsNewsItem(id=n.id, said=n.said, changed_at=n.at)
                for n in ([] if self._news is None else await self._news.news(viewer))
            ],
            drafts=[_draft(d) for d in drafts],
            following_up=following.following_up,
            following_up_total=following.following_up_total,
            following_up_next=following.next,
            replied=replied,
            coming_up=_coming_up(use_cases),
            workflows=len(use_cases) + drafted,
            fixes=fix_items(use_cases, operator),
            repositories_moved=moved_items(use_cases, operator),
            live_checks=live_check_items(use_cases, in_rows, operator),
            addresses=[_address(a) for a in addresses],
            connections=[_connection(c) for c in connections],
        )
