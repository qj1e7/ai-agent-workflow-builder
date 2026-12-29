"""Conversational planning before an Operator chooses Create draft (ADR 0086)."""

import re
from collections.abc import Awaitable, Callable
from hashlib import sha256
from uuid import uuid4

from pydantic import TypeAdapter

from platform_api.builder.discovery_checks import (
    Bindings,
    Checked,
    Gap,
    draft_body,
    draft_words,
    facts,
    next_gap,
    recap,
    schedule_update,
    summary,
)
from platform_api.builder.discovery_effects import ReviewedEffects
from platform_api.builder.discovery_lookup import DiscoveryLookup
from platform_api.builder.discovery_store import (
    DiscoveryConflict,
    DiscoveryStore,
    DiscoveryUnavailable,
    Receipt,
    Review,
    Snapshot,
    operator,
)
from platform_api.builder.drafted_workflows import KEY_PASTED, PASTED_KEY, DraftedWorkflows, Refused
from platform_api.builder.n8n_draft import DraftRefused, N8nNotReady
from platform_api.builder.planner import (
    DiscoveryCreated,
    DiscoveryInput,
    DiscoveryReply,
    DiscoveryResult,
    DraftStartedReply,
    EndorsePlan,
    OfflineReply,
    PlannerReply,
    PreviousIn,
    QuestionReply,
    RefusedReply,
    SetupCardReply,
    TypedAnswer,
    WhyStoppedReply,
    fixes_the_stopped_run,
    only_a_yes,
    to_the_drafter,
)
from platform_api.builder.service import AgentUseCaseRefused
from platform_api.builder.task_states import TaskOwner, TaskStates
from platform_api.orchestration import (
    VERSION_CHECKER_ID,
    DiscoveryContext,
    DiscoveryPlan,
    DiscoveryReading,
    WatchlistScheduleFact,
    check_value,
)
from platform_api.shared import Principal, Role
from platform_api.wire import WireModel

type Interpret = Callable[[DiscoveryContext], Awaitable[TypedAnswer]]
_SAVED = TypeAdapter(DiscoveryReply | QuestionReply)


class Conversation(WireModel):
    plan: DiscoveryPlan
    bound: Bindings
    field: str | None
    allow_notice: bool
    stalls: int


def _canonical(plan: DiscoveryPlan) -> DiscoveryPlan:
    changes: dict[str, object] = {}
    if plan.project:
        changes["project"] = plan.project.strip().upper()
    if plan.day == "manual":
        changes.update(at=None, ambiguous_time=None)
    return plan.model_copy(update=changes)


def _pick(current: Conversation, action: str, text: str) -> DiscoveryReading:
    plan = current.plan
    if action == "project" and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", text):
        key, value, issue = "project", text.upper(), "project"
    elif action == "repository" and not check_value("github_repo", text):
        key, value, issue = "subject", text, "source"
    else:
        raise DiscoveryConflict
    if current.field != issue:
        raise DiscoveryConflict
    issues = {k: v for k, v in plan.issues.items() if k != issue}
    return DiscoveryReading(plan=plan.model_copy(update={key: value, "issues": issues}))


def _reading(
    typed: TypedAnswer,
    context: DiscoveryContext,
    text: str,
    previous: PreviousIn | None,
) -> DiscoveryReading | PlannerReply:
    """No answer in the negotiated path calls the legacy automatic draft operation."""
    reply = typed.reply
    if isinstance(reply, RefusedReply) and context.plan:
        message = (
            "An Approver must be someone other than the person responsible for this work."
            if reply.reason == "own_work"
            else "Only Admins can change the team’s approval setting. This plan is unchanged."
        )
        return DiscoveryReading(plan=context.plan, side=True, message=message)
    if isinstance(reply, OfflineReply | RefusedReply):
        return reply
    if context.plan is None and fixes_the_stopped_run(previous, text):
        return WhyStoppedReply(use_case_id=None, trace_id=reply.trace_id)
    if typed.discovery:
        return typed.discovery
    if context.plan:
        # An older or unavailable reader cannot replace the active plan with a card.
        raise DiscoveryUnavailable
    if only_a_yes(text):
        return QuestionReply(text="What would you like the workflow to do?", looked_at=[])
    if isinstance(reply, SetupCardReply) or to_the_drafter(reply, typed.task):
        # Require the runtime’s checked timing and restrictions, even when the
        # message starts with “Draft a workflow”. Never infer consent or a plan
        # from a legacy card, a capability answer or a clarifying question.
        raise DiscoveryUnavailable
    return reply


def _question(gap: Gap, stalled: bool) -> str:
    if not stalled:
        return gap.question
    options = {
        "project": "You can look up a Jira project or pause here. Which would help?",
        "source": "You can give me the GitHub owner/name, find a repository or pause here.",
        "schedule": "You can set a time beside the message box or pause here.",
        "half": "You can use a 24-hour time such as 09:00 or 21:00, or pause here.",
        "outcome": "You can say “Create a Jira ticket” or pause here.",
    }
    return options.get(gap.field, "We can pause here. What would you like to clarify first?")


def _preview(plan: DiscoveryPlan, reading: DiscoveryReading) -> WatchlistScheduleFact | None:
    """A side question may offer one schedule, never replace the plan under review."""
    option = reading.schedule_preview
    if (
        not option
        or not reading.side
        or reading.uncertain
        or not reading.message
        or reading.plan != plan
        or plan.day in (None, "manual", "weekly")
        or not plan.at
        or plan.ambiguous_time
        or "schedule" in plan.issues
        or (option.day, option.at) == (plan.day, plan.at)
    ):
        return None
    return option


def _reply(
    current: Conversation,
    snapshot: Snapshot,
    checked: Checked,
    gap: Gap | None,
    message: str | None,
    trace: str | None,
    prior: Conversation | None,
) -> DiscoveryReply:
    plan, bound = current.plan, checked.bound
    paused_route = current.field == "route"
    stalled = current.stalls >= 2 and not paused_route
    choices = ()
    if gap and gap.field == "project":
        choices = checked.projects
    if gap and gap.field == "source":
        choices = checked.repositories
    # Keep the full summary the first time a review is ready. Later edits and
    # edits made while another question is open need their own confirmation.
    if prior and (gap or not prior.field or plan.kind == "general"):
        if update := schedule_update(prior.plan, plan, bound.zone):
            message = f"{message} {update}" if message else update
        elif plan.kind == "general" and not gap and not message and prior.plan != plan:
            message = recap(plan, checked, current.allow_notice)
    if not message:
        if not gap:
            message = summary(plan, bound)
        elif gap.field == "outcome" and not plan.outcome and bound.repository:
            message = f"I found {bound.repository} on GitHub."
        elif gap.field == "project" and plan.ask and not (prior and prior.plan.ask):
            message = "I’ll include an approval step before creating a ticket."
        elif gap.field == "schedule" and bound.project:
            if not prior or prior.bound.project != bound.project:
                message = f"I’ve got the Jira project, {bound.project}."
            elif prior.plan.ask != plan.ask:
                message = (
                    "I’ll ask an Approver before each ticket."
                    if plan.ask
                    else "Tickets won’t wait for approval on each run."
                )
    return DiscoveryReply(
        plan_id=snapshot.plan_id,
        revision=snapshot.revision,
        review_id=snapshot.review_id,
        name=bound.name,
        message=message or "",
        field=current.field,
        question=_question(gap, stalled) if gap else None,
        why=gap.why if gap else None,
        blocked=bool(gap and gap.blocked),
        allow_notice=current.allow_notice,
        can_pause=stalled or paused_route,
        similar=bound.similar,
        facts=facts(plan, bound, current.allow_notice),
        choices=list(choices),
        day=plan.day,
        at=plan.at,
        zone=bound.zone,
        trace_id=trace,
    )


class Discovery:
    def __init__(
        self,
        store: DiscoveryStore,
        lookup: DiscoveryLookup,
        drafted: DraftedWorkflows,
        states: TaskStates,
        operators: frozenset[str] = frozenset(),
        *,
        enabled: bool = True,
    ) -> None:
        self._store = store
        self._lookup = lookup
        self._drafted = drafted
        self._states = states
        self._operators = operators
        self._enabled = enabled

    def offered_to(self, viewer: Principal) -> bool:
        return (
            self._enabled
            and Role.OPERATOR in viewer.roles
            and (not self._operators or viewer.user_id in self._operators)
        )

    async def require_reference(self, viewer: Principal, chat: str) -> None:
        """A client losing the active plan cannot silently drop back to word-based drafting."""
        if await self._store.read(operator(viewer, chat)):
            raise DiscoveryConflict

    async def turn(
        self,
        viewer: Principal,
        chat: str,
        event: DiscoveryInput,
        text: str,
        key: str,
        previous: PreviousIn | None,
        interpret: Interpret,
    ) -> PlannerReply:
        if not self.offered_to(viewer):
            raise DiscoveryConflict
        owner = operator(viewer, chat)
        fingerprint = sha256(f"{event.model_dump_json()}\n{text}".encode()).hexdigest()
        saved = await self._store.replay(owner, key, fingerprint)
        if saved is not None:
            return _SAVED.validate_python(saved)
        before = await self._store.read(owner)
        action = event.action
        if action == "refresh":
            if not before:
                return QuestionReply(
                    text="This plan is no longer open. Describe the workflow to start again.",
                    looked_at=[],
                )
        elif (before.plan_id if before else None, before.revision if before else None) != (
            event.plan_id,
            event.revision,
        ):
            raise DiscoveryConflict
        if action == "cancel":
            closed = QuestionReply(text="I’ve closed the plan. No draft was created.", looked_at=[])
            result = await self._store.save(
                owner, before, None, key, fingerprint, closed.model_dump(mode="json")
            )
            return _SAVED.validate_python(result)
        prior = Conversation.model_validate(before.content) if before else None
        trace = None
        if prior and PASTED_KEY.search(text):
            reading = DiscoveryReading(plan=prior.plan, message=KEY_PASTED, side=True)
        elif prior and action in ("allow_notice", "remove_notice", "refresh"):
            if action == "allow_notice" and prior.field != "notice":
                raise DiscoveryConflict
            if action == "remove_notice" and not prior.allow_notice:
                raise DiscoveryConflict
            reading = DiscoveryReading(plan=prior.plan)
        elif prior and action in ("project", "repository"):
            reading = _pick(prior, action, text)
        else:
            if prior and action == "general":
                raise DiscoveryConflict
            context = DiscoveryContext(
                plan=prior.plan if prior else None,
                field=prior.field if prior else None,
                zone=self._lookup.zone,
            )
            typed = await interpret(context)
            answer = _reading(typed, context, text, previous)
            if not isinstance(answer, DiscoveryReading):
                return answer
            reading = answer
            trace = typed.reply.trace_id
        plan = prior.plan if prior and reading.side else _canonical(reading.plan)
        if prior and plan.kind != prior.plan.kind:
            raise DiscoveryConflict
        if PASTED_KEY.search(plan.request):
            raise DiscoveryConflict
        known = prior.bound if prior and plan.subject == prior.plan.subject else None
        if action == "repository" or (
            prior
            and prior.field == "source"
            and plan.subject
            and text.strip().casefold() == plan.subject.casefold()
        ):
            known = None
        checked = await self._lookup.check(plan, known, fresh=action == "refresh")
        changed = prior is None or (prior.plan, prior.bound) != (plan, checked.bound)
        allow = bool(
            not changed
            and action != "remove_notice"
            and prior
            and (action == "allow_notice" or prior.allow_notice)
        )
        message = reading.message
        # After reload there is no transcript beside the next question. Show the
        # checked plan, including any notice restriction, before asking again.
        if not message and not reading.uncertain and (action == "refresh" or reading.side):
            message = recap(plan, checked, allow)
        return await self._save(
            owner,
            before,
            key,
            fingerprint,
            prior,
            plan,
            checked,
            allow,
            message,
            reading,
            trace,
        )

    async def _save(
        self,
        owner: TaskOwner,
        before: Snapshot | None,
        key: str,
        fingerprint: str,
        prior: Conversation | None,
        plan: DiscoveryPlan,
        checked: Checked,
        allow: bool,
        message: str | None = None,
        reading: DiscoveryReading | None = None,
        trace: str | None = None,
    ) -> DiscoveryReply:
        gap = next_gap(plan, checked, allow)
        field = gap.field if gap else None
        same = bool(
            prior
            and prior.plan == plan
            and prior.bound == checked.bound
            and prior.allow_notice == allow
            and prior.field == field
        )
        current = Conversation(
            plan=plan,
            bound=checked.bound,
            field=field,
            allow_notice=allow,
            stalls=min(2, prior.stalls + 1)
            if same and prior and reading and reading.uncertain
            else 0,
        )
        old_review = before.review_id if before and same else None
        after = Snapshot(
            plan_id=before.plan_id if before else str(uuid4()),
            revision=before.revision + int(not same) if before else 1,
            review_id=None if gap else old_review or str(uuid4()),
            content=current.model_dump(mode="json"),
        )
        reply = _reply(current, after, checked, gap, message, trace, prior)
        # Keep the offer on this reply for retries. It is never part of a plan or approval.
        if same and reading:
            reply.schedule_preview = _preview(plan, reading)
        saved = await self._store.save(
            owner, before, after, key, fingerprint, reply.model_dump(mode="json")
        )
        return DiscoveryReply.model_validate(saved)

    async def _created(
        self, owner: TaskOwner, receipt: Receipt
    ) -> DiscoveryCreated | DraftStartedReply:
        if receipt.kind == "structured":
            return DiscoveryCreated(use_case_id=receipt.draft_id, name=receipt.name)
        read = await self._states.read(owner)
        return DraftStartedReply(
            drafted_id=receipt.draft_id,
            refused=None,
            draft_focus=read.replay_focus(receipt.draft_id),
        )

    async def create(self, body: EndorsePlan, viewer: Principal, key: str) -> DiscoveryResult:
        owner = operator(viewer, body.chat)
        review = Review(body.plan_id, body.revision, body.review_id)
        builder = self._lookup.builder
        # Check a committed receipt before relying on a still-open plan. This also repairs
        # an interrupted schedule installation without allocating a second workflow.
        receipt = await builder.reviewed_result(viewer, body.chat, review, key)
        if receipt:
            return await self._created(owner, receipt)
        if not self.offered_to(viewer):
            raise DiscoveryConflict
        before = await self._store.read(owner)
        if (
            before is None
            or before.plan_id != review.plan_id
            or before.revision != review.revision
            or before.review_id != review.review_id
        ):
            # The winning request could have committed since the receipt read.
            receipt = await builder.reviewed_result(viewer, body.chat, review, key)
            if receipt:
                return await self._created(owner, receipt)
            raise DiscoveryConflict
        prior = Conversation.model_validate(before.content)
        plan = prior.plan
        checked = await self._lookup.check(plan, prior.bound, fresh=True)
        if checked.bound != prior.bound or next_gap(plan, checked, prior.allow_notice):
            return await self._save(
                owner,
                before,
                sha256(f"review:{key}".encode()).hexdigest(),
                sha256(body.model_dump_json().encode()).hexdigest(),
                prior,
                plan,
                checked,
                False,
                "A checked detail changed. Review the updated plan. No draft was created.",
            )
        if plan.kind == "release":
            version = checked.bound.agent_version
            if version is None:
                raise DiscoveryConflict
            result = await builder.create_reviewed(
                viewer,
                body.chat,
                review,
                key,
                before,
                draft_body(plan, checked.bound),
                {VERSION_CHECKER_ID: version},
            )
            match result:
                case Receipt():
                    return await self._created(owner, result)
                case N8nNotReady():
                    raise DiscoveryUnavailable
                case AgentUseCaseRefused() | DraftRefused():
                    raise DiscoveryConflict
        started = await self._drafted.start_reviewed(
            viewer,
            body.chat,
            review,
            key,
            before,
            draft_words(plan, checked.bound),
            ReviewedEffects.of(plan, checked.bound.zone, prior.allow_notice),
        )
        if isinstance(started, Refused):
            return DraftStartedReply(drafted_id=None, refused=started.words)
        return await self._created(owner, started)
