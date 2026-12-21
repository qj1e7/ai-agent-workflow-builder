"""A drafted release check (ADR 0051, build steps 6 and 7), as the draft card and the set-up
approval page read it: drafting, with a question left, ready to send, open in n8n, waiting for a
yes as Alice and as Bob see it, and set up. Its copy in the sandbox n8n (ADR 0058) is built and
editable, open for editing there, read back by Done as a new revision whose copy it stays, or
refused after n8n's words went back to the drafter once, or unavailable where there is no sandbox
n8n, which hides Edit in n8n. Built from the same layout, settings and report code the routes
use."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import cast

from platform_api.builder.ask_words import USUAL_AT_FIRST
from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.checks_before_deploy import fix_first
from platform_api.builder.deploy_compared import Since
from platform_api.builder.deploy_decision import DeployAsked, with_card
from platform_api.builder.deploys import (
    TEST_FAILED,
    AskedWrite,
    never_live,
    too_few,
    write_words,
)
from platform_api.builder.drafted_sandbox import sent_back_words
from platform_api.builder.drafted_settings import (
    ANY_APPROVER,
    APPROVERS,
    EVERY_TIME_VALUE,
    TWO_APPROVERS,
    Source,
    Sources,
    counted,
    next_question,
    settings_of,
)
from platform_api.builder.drafted_views import (
    CheckView,
    DeployApprovalFacts,
    DeployNeedsView,
    DeploySystemView,
    DeployView,
    DeployWriteView,
    DraftAnswerIn,
    DraftChoiceView,
    DraftedItemView,
    DraftedListView,
    DraftedSandboxView,
    NewerRevisionOut,
    PlaceChoicesOut,
)
from platform_api.builder.drafted_workflows import (
    COULDNT_DRAFT,
    DISCARDED,
    IN_N8N_NOW,
    NEWER_BELOW,
    READ_BACK,
    STILL_DRAFTING,
    WHY_NOT,
    DeployApprovalView,
    DraftedApprovalView,
    DraftedInN8nView,
    DraftedWorkflowView,
    answer_first,
    not_changed_words,
    report_settings,
    setting_views,
)
from platform_api.builder.explain import view_of
from platform_api.builder.layout import DraftedLayout, lay_out_drafted
from platform_api.builder.models import ApprovalStepView, RiskReasonView
from platform_api.builder.n8n_draft import approval_steps, blocks_of
from platform_api.builder.simulation_views import (
    SimulatedCaseView,
    SimulationState,
    SimulationView,
    UseCaseSimulationView,
)
from platform_api.builder.step_numbers import (
    number_id,
    number_settings,
    numbers_at_the_start,
    steps_of,
    with_number,
)
from platform_api.builder.workflow_report import (
    Drafted,
    Team,
    version_asks_when,
    workflow_report,
)
from platform_api.decision_card import GateAnswer
from platform_api.orchestration import (
    DECLINE_REASONS,
    NOBODY_ELSE,
    DrafterFacts,
    KnownOptions,
    Refusal,
    WorkflowPlan,
    asked_before_writes,
    attach_keys,
    deploy_link,
    workflow_digest,
)
from platform_api.orchestration.agents import FailureNote
from platform_api.orchestration.platform_keys import MadeKey
from platform_api.orchestration.scenario_grades import EXPECTED, NOT_PLAYED, WAIT_LIMIT_SECONDS
from platform_api.orchestration.simulation_gateway import PlayOut
from platform_api.orchestration.simulation_model import note_words
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, UserId
from platform_api.wire import WireModel

ZONE = TEAM_TIME_ZONE.key
ERROR_WORKFLOW = "wfErrorReporter01"
DRAFTED_ID = "dw_01JDRAFTRELEASE"
USE_CASE_ID = "uc_01JDRAFTRELEASE"
APPROVAL_ID = "apr_01JDRAFTRELEASE"
WORDS = (
    "Draft an n8n workflow that every Monday at 9:00 checks langchain-ai/langgraph for a new "
    "release and raises a ticket in MOCK"
)
STARTED = datetime(2026, 11, 17, 1, 0, tzinfo=UTC)
SENT = STARTED + timedelta(minutes=3)
PAGERDUTY = "n8n-nodes-base.pagerDuty"
PAGERDUTY_KEY = {
    "wab-pagerduty": MadeKey("pagerDutyApi", "PagerDuty", frozenset({PAGERDUTY}), bound=True)
}
KNOWN = KnownOptions(
    frozenset(),
    {"jira.create_ticket": frozenset({"MOCK"})},
    {},
    PAGERDUTY_KEY,
)
OPTIONS = DrafterFacts(
    jira_projects=["MOCK", "SUP"],
    jira_writes=["MOCK"],
    repositories=["langchain-ai/langgraph"],
    channels=["#support", "#eng-housekeeping"],
)
CAROL = UserId("carol")
SANDBOX_COPY = "wfSandboxCopy01"
SANDBOX_EDITOR = "http://sandbox.localhost:5690"
"""Where people open the sandbox n8n's editor on a laptop (compose.simulation-editor.yaml)."""
NAMES = {CAROL: "Carol"}


def _block(name: str, node_type: str, **parameters: object) -> dict[str, object]:
    return {"name": name, "type": node_type, "version": 1, "parameters": parameters}


def _setting(id_: str, kind: str, label: str, value: str | None, block: str, path: str) -> object:
    return {
        "id": id_,
        "kind": kind,
        "label": label,
        "fills": [{"block": block, "parameter": path}],
        "value": value,
        "mark": _mark(kind, value),
    }


def _mark(kind: str, value: str | None) -> str:
    """A run time that holds only its day, as "monday", still needs its time."""
    if value is None or (kind == "run_time" and " " not in value):
        return "needed"
    return "filled"


def release_check(run_time: str | None) -> WorkflowPlan:
    return WorkflowPlan.model_validate(
        {
            "name": "Release check",
            "blocks": [
                {
                    **_block("Every Monday", "n8n-nodes-base.scheduleTrigger", rule="<<run_time>>"),
                    "version": 1.2,
                },
                _block(
                    "Read new releases",
                    "CUSTOM.wabRead",
                    source="github_releases",
                    place="<<repository>>",
                ),
                _block(
                    "Propose a ticket",
                    "CUSTOM.wabProposeChange",
                    action="jira.create_ticket",
                    place="<<jira_project>>",
                    title="={{ 'New release ' + $json.id }}",
                    subject="={{ $json.id }}",
                ),
                _block("Ask an Approver", "CUSTOM.wabAskForYes"),
                _block("Make the ticket", "CUSTOM.wabMakeApprovedChanges"),
            ],
            "wires": [
                {"from_block": a, "exit": e, "to_block": b, "exit_index": i, "input_index": 0}
                for a, e, b, i in (
                    ("Every Monday", "main", "Read new releases", 0),
                    ("Read new releases", "main", "Propose a ticket", 0),
                    ("Propose a ticket", "main", "Ask an Approver", 0),
                    ("Ask an Approver", "Yes", "Make the ticket", 1),
                )
            ],
            "settings": [
                _setting("run_time", "run_time", "When it runs", run_time, "Every Monday", "rule"),
                _setting(
                    "repository",
                    "repository",
                    "The repository",
                    "langchain-ai/langgraph",
                    "Read new releases",
                    "place",
                ),
                _setting(
                    "jira_project",
                    "jira_project",
                    "The Jira project",
                    "MOCK",
                    "Propose a ticket",
                    "place",
                ),
            ],
        }
    )


def _asks_before(name: str, read: object, change: object) -> WorkflowPlan:
    """Every Monday, reads a list, asks an Approver, then changes each item with one of n8n's
    own blocks."""
    blocks = [
        {
            **_block("Every Monday", "n8n-nodes-base.scheduleTrigger", rule="<<run_time>>"),
            "version": 1.2,
        },
        read,
        _block("Ask an Approver", "CUSTOM.wabAskForYes"),
        change,
    ]
    names = [str(cast(dict[str, object], b)["name"]) for b in blocks]
    exits = [("main", 0), ("main", 0), ("Yes", 1)]
    return WorkflowPlan.model_validate(
        {
            "name": name,
            "blocks": blocks,
            "wires": [
                {"from_block": a, "exit": e, "to_block": b, "exit_index": i, "input_index": 0}
                for a, b, (e, i) in zip(names, names[1:], exits, strict=False)
            ],
            "settings": [
                _setting(
                    "run_time", "run_time", "When it runs", "monday 09:00", "Every Monday", "rule"
                )
            ],
        }
    )


def resolve_old_incidents(number: int | None = None) -> WorkflowPlan:
    """n8n's PagerDuty block changes one incident for each item, so code can trust a count and
    the step may ask only above a number (ADR 0070, section 5). The sketch's own example closes
    Jira tickets, which a draft can't put live yet: n8n's own Jira block waits for a write key."""
    plan = _asks_before(
        "Resolve old incidents",
        _block(
            "Find old incidents",
            PAGERDUTY,
            resource="incident",
            operation="getAll",
            returnAll=True,
            options={"statuses": ["acknowledged"]},
        ),
        _block(
            "Resolve incidents",
            PAGERDUTY,
            resource="incident",
            operation="update",
            incidentId="={{ $json.id }}",
            email="oncall@example.test",
            updateFields={"status": "resolved"},
        ),
    )
    value = EVERY_TIME_VALUE if number is None else str(number)
    return with_number(plan, "Ask an Approver", value)


def send_leavers() -> WorkflowPlan:
    """The sketch's example of a step that takes no number: an HTTP Request can change many
    records at once, so the step asks every time."""
    return _asks_before(
        "Send leavers to the HR API",
        {
            **_block(
                "Read this week’s leavers",
                "n8n-nodes-base.httpRequest",
                url="https://hr.example.com/leavers?week=this",
            ),
            "version": 4.2,
        },
        {
            **_block(
                "Send to the HR API",
                "n8n-nodes-base.httpRequest",
                method="POST",
                url="https://hr.example.com/removals",
            ),
            "version": 4.2,
        },
    )


def drafted_release_check(
    run_time: str | None, sources: Sources | None = None
) -> tuple[WorkflowPlan, dict[str, object]]:
    plan = release_check(run_time)
    return plan, laid(plan, sources)


def laid(plan: WorkflowPlan, sources: Sources | None = None) -> dict[str, object]:
    """The plan as a draft of it is laid out."""
    laid_out = lay_out_drafted(
        DraftedLayout(
            USE_CASE_ID,
            f"https://portal.example/workflows/{USE_CASE_ID}",
            counted(plan, sources or {}),
            ERROR_WORKFLOW,
            ZONE,
        ),
        {s.id: s.value for s in plan.settings if s.value is not None},
    )
    return attach_keys(laid_out, KNOWN.keys)


def simulation(state: SimulationState, **changes: object) -> SimulationView:
    """The newest revision tried on practice systems. Unavailable is where there is no
    simulation n8n, as on Azure today."""
    view = SimulationView(
        state=state,
        started_at=None if state in ("unavailable", "waiting") else SENT,
        case_seconds=WAIT_LIMIT_SECONDS,
        tried=0,
        passed=0,
        cases=[],
        not_tried=[],
        said=None,
        can_try_again=False,
    )
    return view.model_copy(update=changes)


def _sandbox(**changes: object) -> DraftedSandboxView:
    """The newest revision's copy in the sandbox n8n. Unavailable is where there is none, as on
    Azure today."""
    view = DraftedSandboxView(state="unavailable", workflow_id=None, findings=[], sent_back=False)
    return view.model_copy(update=changes)


N8N_SAYS = 'Could not find property option "every" for the block "Every Monday".'


def _case(kind: str, verdict: str, happened: str, note: str | None = None) -> SimulatedCaseView:
    return SimulatedCaseView.model_validate(
        {
            "kind": kind,
            "verdict": verdict,
            "expected": EXPECTED[kind],  # type: ignore[index]
            "happened": happened,
            "note": note,
        }
    )


READ = "Read new releases"
REACHED_YES = (
    "It reached the approval step and would have made 1 change, which the simulation refused."
)
NOT_FOUND_NOTE = note_words(
    FailureNote(scenario="source_not_found", block=READ, kind="stopped", source=READ, detail=None),
    [PlayOut(block=READ, serve="not_found")],
)
SIMULATED = simulation(
    "done",
    tried=5,
    passed=4,
    cases=[
        _case("happy_path", "passed", REACHED_YES),
        _case("nothing_new", "passed", "It ended with nothing new and proposed nothing."),
        _case(
            "source_not_found",
            "failed",
            "n8n stopped it before any block ran, and gave no reason.",
            NOT_FOUND_NOTE,
        ),
        _case("timeout", "not_tried", NOT_PLAYED),
        _case("approver_says_no", "passed", "It ended as Declined, with nothing written."),
        _case("odd_data", "passed", REACHED_YES),
    ],
)


def _view(
    run_time: str | None,
    answered: bool = True,
    typed_in_n8n: tuple[str, ...] = (),
    defaulted: bool = False,
    linked: bool = False,
    who: str = ANY_APPROVER,
    **changes: object,
) -> DraftedWorkflowView:
    """Carol's drafted release check, its copy built in the sandbox n8n. Her words named the run
    time, or only its day, or she typed a setting in the sandbox n8n, and she chose who says yes
    on each run, or hasn't yet. Or the team's defaults filled the Jira project and who approves
    (DG14), as any Approver or two, one after the other, at its step (DG15), or she pasted a
    link to the repository."""
    plan, document = drafted_release_check(
        run_time, {APPROVERS: Source(who, "default", None)} if defaulted else None
    )
    if defaulted:
        plan = plan.model_copy(
            update={
                "settings": [
                    s.model_copy(update={"mark": "guessed"}) if s.id == "jira_project" else s
                    for s in plan.settings
                ]
            }
        )
    sources = {
        s.id: Source(str(s.value), "n8n" if s.id in typed_in_n8n else "words", CAROL)
        for s in plan.settings
        if s.mark == "filled"
    }
    if defaulted:
        sources["jira_project"] = Source("MOCK", "default", None)
        sources[APPROVERS] = Source(who, "default", None)
    elif answered:
        sources[APPROVERS] = Source(ANY_APPROVER, "chose", CAROL)
    if linked:
        sources["repository"] = Source(
            "langchain-ai/langgraph", "link", CAROL, "langchain-ai/langgraph"
        )
    return _card(plan, document, sources, answered, **changes)


def _card(
    plan: WorkflowPlan,
    document: dict[str, object],
    sources: Sources,
    answered: bool,
    **changes: object,
) -> DraftedWorkflowView:
    given = settings_of(plan, sources)
    settings = (*given, *number_settings(document, sources))
    report = workflow_report(
        Drafted(
            document,
            {},
            report_settings(settings, CAROL, NAMES),
        ),
        Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True),
    )
    when = version_asks_when(document)
    needed = report.needs_an_answer
    question = next_question(settings, OPTIONS)
    view = DraftedWorkflowView(
        drafted_id=DRAFTED_ID,
        revision=2 if answered else 1,
        card_revision=1,
        made_by="answer" if answered else "drafter",
        name=plan.name,
        state="draft",
        words=WORDS,
        said=None,
        started_at=STARTED,
        blocks=blocks_of(document),
        report=view_of(report, USE_CASE_ID, plan.name),
        needed=needed,
        risky=report.risky,
        approval_steps=[
            ApprovalStepView(write=step.write, kept=step.kept, words=step.words)
            for step in approval_steps(document)
        ],
        settings=setting_views(settings, OPTIONS, CAROL, NAMES),
        asks_above=when.above,
        asks_note=when.note,
        question=None if question is None else question.id,
        notes=[],
        in_n8n=None,
        can_edit_in_n8n=True,
        can_deploy=needed == 0 and not report.stops,
        can_discard=True,
        why_not_deploy=answer_first(needed) if needed else None,
        replaced_waiting=False,
        approval=None,
        deploy=None,
        approval_off=False,
        needs=NEEDS_ONE,
        simulation=simulation("waiting") if needed else simulation("unavailable"),
        sandbox=_sandbox(state="built", workflow_id=SANDBOX_COPY),
    )
    return view.model_copy(update=changes)


NUMBER = number_id("Ask an Approver")


def _asks(plan: WorkflowPlan, source: Source | None, words: str) -> DraftedWorkflowView:
    """Carol's draft whose step asks before one of n8n's own blocks changes something, with who
    gave the step's number: the team's defaults, until she chooses."""
    sources = {"run_time": Source("monday 09:00", "words", CAROL)}
    if source is not None:
        sources[NUMBER] = source
    answered = source is not None and source.by == CAROL
    return _card(plan, laid(plan, sources), sources, answered, words=words)


def _asked_about(plan: WorkflowPlan, words: str) -> DraftedWorkflowView:
    """The draft code makes of a plan whose words may say above how many records to ask: the card
    asks, and the step asks every time until Carol answers."""
    steps = steps_of(laid(plan))
    asked, sources = numbers_at_the_start(plan, {}, steps, None, words, USUAL_AT_FIRST, CAROL)
    given = {"run_time": Source("monday 09:00", "words", CAROL), **sources}
    return _card(asked, laid(asked, given), given, False, words=words)


def asks_above_fixtures() -> dict[str, WireModel]:
    """A draft's Ask an Approver step, asking above a number or every time (ADR 0070, section 5)."""
    words = "Every Monday at 9:00, resolve the PagerDuty incidents nobody touched for 90 days"
    typed = Source("50", "typed", CAROL)
    every = Source(EVERY_TIME_VALUE, "chose", CAROL)
    leavers = "Every Monday at 9:00, send this week’s leavers to the HR API"
    asks = f"{words}, and ask an Approver only above 50 records"
    return {
        "builder/drafted.ask-above.json": _asks(
            resolve_old_incidents(20), Source("20", "default", None), words
        ),
        "builder/drafted.ask-above-question.json": _asked_about(resolve_old_incidents(50), asks),
        "builder/drafted.ask-above-chosen.json": _asks(resolve_old_incidents(50), typed, words),
        "builder/drafted.ask-every-time.json": _asks(resolve_old_incidents(), every, words),
        "builder/drafted.ask-not-counted.json": _asks(send_leavers(), None, leavers),
        "builder/drafted.answer.offered-number.json": DraftAnswerIn(
            revision=1, setting=NUMBER, choice="50"
        ),
        "builder/drafted.answer.number.json": DraftAnswerIn(revision=1, setting=NUMBER, typed="50"),
        "builder/drafted.answer.every-time.json": DraftAnswerIn(
            revision=1, setting=NUMBER, choice=EVERY_TIME_VALUE
        ),
    }


def _asks_above_page(page: DeployApprovalFacts) -> DeployApprovalFacts:
    """Bob's page for a version whose step asks above 20 records, as the sketch's "Bob approves
    above a number" draws it."""
    plan = resolve_old_incidents(20)
    document = laid(plan, {NUMBER: Source("20", "default", None)})
    card = _asks(plan, Source("20", "default", None), WORDS)
    return page.model_copy(
        update={
            "name": plan.name,
            "digest": workflow_digest(document),
            "report": card.report,
            "asks_above": card.asks_above,
            "asks_note": card.asks_note,
            "systems": [
                DeploySystemView(
                    system="PagerDuty", address="https://api.pagerduty.com", account=None
                )
            ],
            "writes": [
                DeployWriteView(
                    block=write.block,
                    asked=write.asked,
                    words=write_words(AskedWrite(write.block, write.asked), ask_steps(document)),
                )
                for write in asked_before_writes(document)
            ],
        }
    )


def _approval(
    status: str, posted: str = "sent", approvers: int = 1, approved_by: Sequence[str] = ()
) -> DraftedApprovalView:
    decided = status in ("approved", "declined")
    return DraftedApprovalView.model_validate(
        {
            "approval_id": APPROVAL_ID,
            "link": deploy_link(ApprovalId(APPROVAL_ID)),
            "status": status,
            "sent_by": "Carol",
            "sent_at": SENT,
            "expires_at": SENT + timedelta(days=2),
            "approvers": approvers,
            "approved_by": ["Bob"] if status == "approved" else list(approved_by),
            "decided_by": "Bob" if decided else None,
            "decided_at": SENT + timedelta(minutes=9) if decided else None,
            "reason": "Not needed" if status == "declined" else None,
            "posted": posted,
            "reminded": [],
        }
    )


def deploy_in(state: str, approval: str = "asked", words: str | None = None) -> DeployView:
    approved = state in ("approved", "moved", "tested", "on") and approval == "asked"
    return DeployView.model_validate(
        {
            "deploy_id": DEPLOY_ID,
            "state": state,
            "approval": approval,
            "pressed_by": "Carol",
            "approved_by": "Bob" if approved else None,
            "approval_off_by": "Bob" if approval == "off" else None,
            "use_case_id": USE_CASE_ID
            if state in ("moved", "tested", "on", "test_failed")
            else None,
            "words": words,
            "stuck": False,
        }
    )


DEPLOY_ID = "dep_01JDRAFTRELEASE"

# ADR 0070: what a version needs under each choice of the approval control.
CHANGES = [RiskReasonView(about="Create ticket", because="change", words="changes something")]
DELETES = [
    RiskReasonView(about="Delete the old ticket", because="delete", words="deletes something")
]
NEEDS_ONE = DeployNeedsView(approvers=1, choice="always_ask", level="normal", reasons=CHANGES)
NEEDS_ONE_BY_RISK = NEEDS_ONE.model_copy(update={"choice": "ask_by_risk"})
READS_ONLY = DeployNeedsView(
    approvers=0, choice="ask_by_risk", level="reads_and_reports", reasons=[]
)
NEEDS_TWO = DeployNeedsView(approvers=2, choice="always_ask", level="high", reasons=DELETES)
NEEDS_NONE = DeployNeedsView(approvers=0, choice="off", level="high", reasons=DELETES)
NORMAL_OFF = DeployNeedsView(approvers=0, choice="off", level="normal", reasons=CHANGES)
TWO_TOO_FEW = NEEDS_TWO.model_copy(update={"too_few": True})


def draft_page() -> DeployApprovalFacts:
    """Bob's page for Carol's draft, while it waits."""
    ready = _view("monday 09:00")
    _, document = drafted_release_check("monday 09:00")
    assert ready.report is not None
    return DeployApprovalFacts(
        approval_id=APPROVAL_ID,
        drafted_id=DRAFTED_ID,
        revision=2,
        name="Release check",
        digest=workflow_digest(document),
        approval=_approval("waiting"),
        made_by="Carol",
        report=ready.report,
        you_can_decide=True,
        why_not=None,
        decline_reasons=list(DECLINE_REASONS),
        deploy=deploy_in("waiting"),
        systems=[
            DeploySystemView(system="GitHub", address="https://api.github.com", account=None),
            DeploySystemView(
                system="Jira", address="https://jira.example.test", account="bot@example.test"
            ),
        ],
        writes=[
            DeployWriteView(
                block="Make the ticket",
                asked=True,
                words=write_words(AskedWrite("Make the ticket", True), {}),
            )
        ],
        after_yes=None,
    )


def gate_answers(approval: DraftedApprovalView) -> tuple[GateAnswer, ...]:
    """What the gate recorded for a request a story shows: each yes in order, then the decline."""
    at = approval.decided_at or approval.sent_at + timedelta(minutes=12)
    yes = tuple(GateAnswer(by, True, at) for by in approval.approved_by)
    if approval.status != "declined" or approval.decided_by is None:
        return yes
    return (*yes, GateAnswer(approval.decided_by, False, at, approval.reason))


def asked_by_carol(
    facts: DeployApprovalFacts, name: str | None = None, since: Since | None = None
) -> DeployAsked:
    """What the request keeps beside the page's facts. Carol made every story's version and sent
    it."""
    return DeployAsked(
        name=name or facts.name,
        whose="Carol",
        parties=("Carol",),
        answers=gate_answers(facts.approval),
        zone=TEAM_TIME_ZONE,
        since=since,
    )


def carded(
    facts: DeployApprovalFacts, name: str | None = None, since: Since | None = None
) -> DeployApprovalView:
    """The page with its decision card, filled as the route fills it."""
    return with_card(facts, asked_by_carol(facts, name, since))


def drafted_fixtures() -> dict[str, WireModel]:
    ready = _view("monday 09:00")
    assert ready.report is not None
    waiting = ready.model_copy(
        update={
            "state": "waiting",
            "can_deploy": False,
            "can_edit_in_n8n": False,
            "why_not_deploy": "Waiting for an Approver. You can’t approve your own draft.",
            "approval": _approval("waiting"),
            "deploy": deploy_in("waiting"),
        }
    )
    deployed = ready.model_copy(
        update={
            "state": "deployed",
            "can_deploy": False,
            "can_discard": False,
            "can_edit_in_n8n": False,
            "why_not_deploy": "It’s on Workflows now. Change it from there.",
            "approval": _approval("approved"),
            "deploy": deploy_in("on"),
            "sandbox": _sandbox(state="removed"),
        }
    )
    page = draft_page()
    return asks_above_fixtures() | {
        "builder/drafted.drafting.json": ready.model_copy(
            update={
                "name": None,
                "state": "drafting",
                "can_discard": False,
                "blocks": [],
                "report": None,
                "needed": 0,
                "risky": 0,
                "approval_steps": [],
                "settings": [],
                "question": None,
                "can_edit_in_n8n": False,
                "can_deploy": False,
                "why_not_deploy": STILL_DRAFTING,
                "revision": 1,
                "made_by": "drafter",
                "simulation": None,
                "sandbox": None,
            }
        ),
        "builder/drafted.ready.json": ready,
        # A request with a part the Planner crossed before the drafter read it (C09).
        "builder/drafted.left-out.json": ready.model_copy(update={"left_out": ["send a fax"]}),
        "builder/drafted.sandbox-built.json": ready,
        "builder/drafted.sandbox-open.json": ready.model_copy(
            update={
                "in_n8n": DraftedInN8nView(
                    by=CAROL,
                    by_name="Carol",
                    since=SENT,
                    revision=2,
                    editor_url=f"{SANDBOX_EDITOR}/workflow/{SANDBOX_COPY}",
                ),
                "can_edit_in_n8n": False,
                "can_deploy": False,
                "can_discard": False,
                "why_not_deploy": IN_N8N_NOW,
            }
        ),
        "builder/drafted.sandbox-read-back.json": _view(
            "monday 17:00",
            typed_in_n8n=("run_time",),
            revision=3,
            card_revision=3,
            made_by="n8n",
            words=READ_BACK,
            simulation=simulation("running"),
        ),
        "builder/drafted.sandbox-refused.json": _view(
            "monday 09:00",
            answered=False,
            revision=2,
            card_revision=2,
            words=sent_back_words((N8N_SAYS,)),
            can_edit_in_n8n=False,
            sandbox=_sandbox(state="refused", findings=[N8N_SAYS], sent_back=True),
        ),
        "builder/drafted.sandbox-unavailable.json": ready.model_copy(
            update={"can_edit_in_n8n": False, "sandbox": _sandbox()}
        ),
        "builder/drafted.simulating.json": ready.model_copy(
            update={"simulation": simulation("running")}
        ),
        "builder/drafted.simulated.json": ready.model_copy(update={"simulation": SIMULATED}),
        "builder/use-case.simulation.json": UseCaseSimulationView(
            use_case_id=USE_CASE_ID, version=1, simulation=SIMULATED
        ),
        "builder/drafted.question.json": _view("monday", answered=False),
        "builder/drafted.defaults.json": _view("monday 09:00", answered=False, defaulted=True),
        "builder/drafted.defaults-two.json": _view(
            "monday 09:00", answered=False, defaulted=True, who=TWO_APPROVERS
        ),
        "builder/drafted.link.json": _view("monday 09:00", linked=True),
        "builder/drafted.checks.json": _view(
            "monday 09:00",
            linked=True,
            can_deploy=False,
            why_not_deploy=fix_first(1),
            checks=[
                CheckView(
                    state="passed",
                    words="GitHub repository langchain-ai/langgraph found",
                    system="GitHub",
                    system_id=None,
                    setting="repository",
                ),
                CheckView(
                    state="not_added",
                    words="Slack isn’t added yet, so the workflow can’t reach it.",
                    system="Slack",
                    system_id="slack",
                    setting=None,
                ),
            ],
        ),
        "builder/drafted.check-not-found.json": _view(
            "monday 09:00",
            can_deploy=False,
            why_not_deploy=fix_first(1),
            checks=[
                CheckView(
                    state="not_found",
                    words="GitHub repository langchain-ai/langgraph not found.",
                    system="GitHub",
                    system_id=None,
                    setting="repository",
                )
            ],
        ),
        "builder/drafted.check-writes.json": _view(
            "monday 09:00",
            can_deploy=False,
            why_not_deploy=fix_first(1),
            checks=[
                CheckView(
                    state="doesnt_fit",
                    words="Jira project MOCK now needs Component/s on new tickets.",
                    system="Jira",
                    system_id=None,
                    setting=None,
                ),
                CheckView(
                    state="not_checked",
                    words="Not checked. This Jira is older than 8.4, so it can’t say what a new "
                    "ticket needs.",
                    system="Jira",
                    system_id=None,
                    setting=None,
                ),
            ],
        ),
        "builder/place-choices.github_repo.json": PlaceChoicesOut(
            kind="github_repo",
            choices=[
                DraftChoiceView(value="langchain-ai/langgraph", label="langchain-ai/langgraph"),
                DraftChoiceView(value="codesparks/ops-runbooks", label="codesparks/ops-runbooks"),
            ],
            why_short=None,
        ),
        "builder/place-choices.confluence_page.json": PlaceChoicesOut(
            kind="confluence_page",
            choices=[DraftChoiceView(value="123456", label="Software inventory")],
            why_short="Confluence could not list the pages (503).",
        ),
        "builder/drafted.answer.link.json": DraftAnswerIn(
            revision=2,
            setting="repository",
            link="https://github.com/langchain-ai/langgraph",
        ),
        "builder/drafted.in-n8n.json": ready.model_copy(
            update={
                "in_n8n": DraftedInN8nView(
                    by=CAROL,
                    by_name="Carol",
                    since=SENT,
                    revision=2,
                    editor_url="https://n8n.example/workflow/wfDraftEdit01",
                ),
                "can_edit_in_n8n": False,
                "can_deploy": False,
                "can_discard": False,
                "why_not_deploy": IN_N8N_NOW,
            }
        ),
        "builder/drafted.not-drafted.json": ready.model_copy(
            update={
                "name": None,
                "state": "not_drafted",
                "can_discard": False,
                "said": "I couldn’t draft that.",
                "blocks": [],
                "report": None,
                "settings": [],
                "question": None,
                "can_edit_in_n8n": False,
                "can_deploy": False,
                "why_not_deploy": None,
                "revision": 1,
                "made_by": "drafter",
                "simulation": None,
                "sandbox": None,
            }
        ),
        # A change the drafter couldn't make: revision 2, as it was, under revision 3's card.
        "builder/drafted.not-changed.json": ready.model_copy(
            update={
                "revision": 3,
                "card_revision": 3,
                "words": "Post at 10:00 instead",
                "not_changed": not_changed_words(COULDNT_DRAFT),
            }
        ),
        # A change asked of revision 2 after someone else's change made revision 3: nothing was
        # changed, and the answer names revision 3 for the chat to show first.
        "builder/drafted.newer-revision.json": NewerRevisionOut(detail=NEWER_BELOW, revision=3),
        "builder/drafted.waiting.json": waiting,
        "builder/drafted.discarded.json": waiting.model_copy(
            update={
                "state": "discarded",
                "can_discard": False,
                "why_not_deploy": DISCARDED,
                "approval": _approval("withdrawn"),
            }
        ),
        "builder/drafted.list.json": DraftedListView(
            drafted=[
                DraftedItemView(
                    drafted_id="dw_01JDRAFTDIGEST",
                    use_case_id="uc_01JDRAFTDIGEST",
                    name="Morning Hacker News digest",
                    state="draft",
                    in_n8n=False,
                    saved_at=SENT + timedelta(minutes=20),
                    sent_at=None,
                ),
                DraftedItemView(
                    drafted_id=DRAFTED_ID,
                    use_case_id=USE_CASE_ID,
                    name="Release check",
                    state="waiting",
                    in_n8n=False,
                    saved_at=STARTED,
                    sent_at=SENT,
                ),
                DraftedItemView(
                    drafted_id="dw_01JDRAFTLEAVERS",
                    use_case_id="uc_01JDRAFTLEAVERS",
                    name="Send leavers to the HR API",
                    state="declined",
                    in_n8n=False,
                    saved_at=STARTED - timedelta(hours=1),
                    sent_at=None,
                    declined_by="Bob",
                    reason="Not needed",
                ),
            ]
        ),
        "builder/drafted.deployed.json": deployed,
        "builder/drafted.deployed-off.json": deployed.model_copy(
            update={
                "approval": None,
                "deploy": deploy_in("on", "off"),
                "approval_off": True,
                "needs": NORMAL_OFF,
            }
        ),
        "builder/drafted.deployed-reads.json": deployed.model_copy(
            update={
                "approval": None,
                "deploy": deploy_in("on", "not_needed"),
                "needs": READS_ONLY,
                "approval_steps": [],
            }
        ),
        "builder/drafted.deploying.json": deployed.model_copy(
            update={
                "state": "deploying",
                "why_not_deploy": "It’s being deployed to live now.",
                "deploy": deploy_in("moved"),
            }
        ),
        "builder/drafted.approval-off.json": ready.model_copy(
            update={"approval_off": True, "needs": NORMAL_OFF}
        ),
        "builder/drafted.by-risk.json": ready.model_copy(update={"needs": NEEDS_ONE_BY_RISK}),
        "builder/drafted.reads-only.json": ready.model_copy(
            update={"needs": READS_ONLY, "approval_steps": []}
        ),
        "builder/drafted.waiting-approval-off.json": waiting.model_copy(
            update={
                "approval_off": True,
                "can_deploy": True,
                "why_not_deploy": None,
                "needs": NORMAL_OFF,
            }
        ),
        "builder/drafted.test-failed.json": ready.model_copy(
            update={
                "can_edit_in_n8n": False,
                "can_discard": False,
                "approval": _approval("approved"),
                "deploy": deploy_in("test_failed", words=never_live(TEST_FAILED)),
                "moved_revision": ready.revision,
            }
        ),
        # W16h A2: a declined draft stays a draft, with every way forward.
        "builder/drafted.declined.json": ready.model_copy(
            update={
                "approval": _approval("declined"),
                "deploy": deploy_in("declined", words="Not needed"),
            }
        ),
        # ADR 0070: before the press, with too few people who could approve it, and with approval
        # off, then the Approver's page before and after the first yes.
        "builder/drafted.two-approvers.json": ready.model_copy(update={"needs": NEEDS_TWO}),
        "builder/drafted.too-few-approvers.json": ready.model_copy(
            update={
                "needs": TWO_TOO_FEW,
                "can_deploy": False,
                "why_not_deploy": too_few(["Bob"]),
            }
        ),
        # ADR 0076: its maker and the person who looks are the only two Approvers.
        "builder/drafted.nobody-else.json": ready.model_copy(
            update={
                "needs": NEEDS_ONE.model_copy(update={"too_few": True}),
                "can_deploy": False,
                "why_not_deploy": NOBODY_ELSE,
            }
        ),
        "builder/drafted.two-approvers-off.json": ready.model_copy(
            update={"needs": NEEDS_NONE, "approval_off": True}
        ),
        "builder/deploy-approval.first-of-two.json": carded(
            page.model_copy(
                update={"needs": NEEDS_TWO, "approval": _approval("waiting", approvers=2)}
            )
        ),
        "builder/deploy-approval.second-of-two.json": carded(
            page.model_copy(
                update={
                    "needs": NEEDS_TWO,
                    "approval": _approval("waiting", approvers=2, approved_by=["Dan"]),
                }
            )
        ),
        "builder/deploy-approval.you-were-first.json": carded(
            page.model_copy(
                update={
                    "needs": NEEDS_TWO,
                    "approval": _approval("waiting", approvers=2, approved_by=["Bob"]),
                    "you_can_decide": False,
                    "why_not": WHY_NOT[Refusal.DECIDED_EARLIER_STEP],
                }
            )
        ),
        "builder/deploy-approval.bob.json": carded(page),
        "builder/deploy-approval.ask-above.json": carded(_asks_above_page(page)),
        "builder/deploy-approval.carol.json": carded(
            page.model_copy(
                update={
                    "you_can_decide": False,
                    "why_not": (
                        "You can’t approve it. You asked for it, changed it, answered its "
                        "questions or sent it."
                    ),
                }
            )
        ),
        "builder/deploy-approval.withdrawn.json": carded(
            page.model_copy(
                update={
                    "approval": _approval("withdrawn"),
                    "deploy": deploy_in("withdrawn"),
                    "you_can_decide": False,
                    "why_not": "It’s not waiting for approval any more.",
                }
            )
        ),
    }
