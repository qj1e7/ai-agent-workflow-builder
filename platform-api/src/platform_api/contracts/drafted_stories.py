"""A drafted release check (ADR 0051, build steps 6 and 7), as the draft card and the set-up
approval page read it: drafting, with a question left, ready to send, open in n8n, waiting for a
yes as Alice and as Bob see it, and set up. Its copy in the sandbox n8n (ADR 0058) is built and
editable, open for editing there, read back by Done as a new revision whose copy it stays, or
refused after n8n's words went back to the drafter once, or unavailable where there is no sandbox
n8n, which hides Edit in n8n. Built from the same layout, settings and report code the routes
use."""

from datetime import UTC, datetime, timedelta

from platform_api.builder.drafted_sandbox import sent_back_words
from platform_api.builder.drafted_settings import (
    ANY_APPROVER,
    APPROVERS,
    Source,
    next_question,
    settings_of,
)
from platform_api.builder.drafted_views import DraftedItemView, DraftedListView, DraftedSandboxView
from platform_api.builder.drafted_workflows import (
    DISCARDED,
    IN_N8N_NOW,
    READ_BACK,
    STILL_DRAFTING,
    DraftedApprovalView,
    DraftedInN8nView,
    DraftedSetUpView,
    DraftedWorkflowView,
    SetUpApprovalView,
    answer_first,
    report_settings,
    setting_views,
)
from platform_api.builder.explain import view_of
from platform_api.builder.layout import DraftedLayout, lay_out_drafted
from platform_api.builder.n8n_draft import blocks_of
from platform_api.builder.simulation_views import (
    SimulatedCaseView,
    SimulationState,
    SimulationView,
    UseCaseSimulationView,
)
from platform_api.builder.workflow_report import Drafted, Team, workflow_report
from platform_api.orchestration import (
    DECLINE_REASONS,
    DrafterFacts,
    KnownOptions,
    WorkflowPlan,
    add_yes,
    attach_keys,
    set_up_link,
    workflow_digest,
)
from platform_api.orchestration.agents import FailureNote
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
KNOWN = KnownOptions(
    frozenset(),
    {"github_releases": frozenset({"langchain-ai/langgraph"})},
    {"jira.create_ticket": frozenset({"MOCK"})},
    {},
    {},
)
OPTIONS = DrafterFacts(
    jira_projects=["MOCK"],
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
                    title="={{ 'New release ' + $json.tag }}",
                    subject="={{ $json.tag }}",
                ),
                _block("Ask for approval", "CUSTOM.wabAskForYes"),
                _block("Make the ticket", "CUSTOM.wabMakeApprovedChanges"),
            ],
            "wires": [
                {"from_block": a, "exit": e, "to_block": b, "exit_index": i, "input_index": 0}
                for a, e, b, i in (
                    ("Every Monday", "main", "Read new releases", 0),
                    ("Read new releases", "main", "Propose a ticket", 0),
                    ("Propose a ticket", "main", "Ask for approval", 0),
                    ("Ask for approval", "Yes", "Make the ticket", 1),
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


def drafted_release_check(run_time: str | None) -> tuple[WorkflowPlan, dict[str, object]]:
    plan = release_check(run_time)
    laid = lay_out_drafted(
        DraftedLayout(
            USE_CASE_ID,
            f"https://portal.example/workflows/{USE_CASE_ID}",
            plan,
            ERROR_WORKFLOW,
            ZONE,
        ),
        {s.id: s.value for s in plan.settings if s.value is not None},
    )
    return plan, attach_keys(add_yes(laid, USE_CASE_ID).document, KNOWN.keys)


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
        _case("source_not_found", "failed", "It failed, and n8n names no block.", NOT_FOUND_NOTE),
        _case("timeout", "not_tried", NOT_PLAYED),
        _case("approver_says_no", "passed", "It ended as Declined, with nothing written."),
        _case("odd_data", "passed", REACHED_YES),
    ],
)


def _view(
    run_time: str | None,
    answered: bool = True,
    typed_in_n8n: tuple[str, ...] = (),
    **changes: object,
) -> DraftedWorkflowView:
    """Carol's drafted release check, its copy built in the sandbox n8n. Her words named the run
    time, or only its day, or she typed a setting in the sandbox n8n, and she chose who says yes
    on each run, or hasn't yet."""
    plan, document = drafted_release_check(run_time)
    sources = {
        s.id: Source(str(s.value), "n8n" if s.id in typed_in_n8n else "words", CAROL)
        for s in plan.settings
        if s.mark == "filled"
    }
    if answered:
        sources[APPROVERS] = Source(ANY_APPROVER, "chose", CAROL)
    settings = settings_of(plan, sources)
    report = workflow_report(
        Drafted(document, {}, report_settings(settings, CAROL, NAMES)),
        Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True),
    )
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
        flags=len(report.flags),
        settings=setting_views(settings, OPTIONS, CAROL, NAMES),
        question=None if question is None else question.id,
        notes=[],
        in_n8n=None,
        can_edit_in_n8n=True,
        can_send=needed == 0 and not report.flags,
        can_discard=True,
        why_not_send=answer_first(needed) if needed else None,
        replaced_waiting=False,
        approval=None,
        set_up=None,
        simulation=simulation("waiting") if needed else simulation("unavailable"),
        sandbox=_sandbox(state="built", workflow_id=SANDBOX_COPY),
    )
    return view.model_copy(update=changes)


def _approval(status: str, posted: str = "sent") -> DraftedApprovalView:
    decided = status in ("approved", "declined")
    return DraftedApprovalView.model_validate(
        {
            "approval_id": APPROVAL_ID,
            "link": set_up_link(ApprovalId(APPROVAL_ID)),
            "status": status,
            "sent_by": "Carol",
            "sent_at": SENT,
            "expires_at": SENT + timedelta(days=2),
            "decided_by": "Bob" if decided else None,
            "decided_at": SENT + timedelta(minutes=9) if decided else None,
            "reason": "Not needed" if status == "declined" else None,
            "posted": posted,
        }
    )


def drafted_fixtures() -> dict[str, WireModel]:
    ready = _view("monday 09:00")
    _, document = drafted_release_check("monday 09:00")
    assert ready.report is not None
    waiting = ready.model_copy(
        update={
            "state": "waiting",
            "can_send": False,
            "can_edit_in_n8n": False,
            "why_not_send": "Waiting for an Approver. You can't approve your own draft.",
            "approval": _approval("waiting"),
        }
    )
    set_up = ready.model_copy(
        update={
            "state": "approved",
            "can_send": False,
            "can_discard": False,
            "can_edit_in_n8n": False,
            "why_not_send": "Approved.",
            "approval": _approval("approved"),
            "set_up": DraftedSetUpView(state="set_up", use_case_id=USE_CASE_ID, words=None),
            "sandbox": _sandbox(state="removed"),
        }
    )
    page = SetUpApprovalView(
        approval_id=APPROVAL_ID,
        drafted_id=DRAFTED_ID,
        revision=2,
        name="Release check",
        digest=workflow_digest(document),
        approval=_approval("waiting"),
        report=ready.report,
        you_can_decide=True,
        why_not=None,
        decline_reasons=list(DECLINE_REASONS),
        set_up=None,
        after_yes=None,
    )
    return {
        "builder/drafted.drafting.json": ready.model_copy(
            update={
                "name": None,
                "state": "drafting",
                "can_discard": False,
                "blocks": [],
                "report": None,
                "needed": 0,
                "flags": 0,
                "settings": [],
                "question": None,
                "can_edit_in_n8n": False,
                "can_send": False,
                "why_not_send": STILL_DRAFTING,
                "revision": 1,
                "made_by": "drafter",
                "simulation": None,
                "sandbox": None,
            }
        ),
        "builder/drafted.ready.json": ready,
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
                "can_send": False,
                "can_discard": False,
                "why_not_send": IN_N8N_NOW,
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
                "can_send": False,
                "can_discard": False,
                "why_not_send": IN_N8N_NOW,
            }
        ),
        "builder/drafted.not-drafted.json": ready.model_copy(
            update={
                "name": None,
                "state": "not_drafted",
                "can_discard": False,
                "said": "I couldn't draft that.",
                "blocks": [],
                "report": None,
                "settings": [],
                "question": None,
                "can_edit_in_n8n": False,
                "can_send": False,
                "why_not_send": None,
                "revision": 1,
                "made_by": "drafter",
                "simulation": None,
                "sandbox": None,
            }
        ),
        "builder/drafted.waiting.json": waiting,
        "builder/drafted.discarded.json": waiting.model_copy(
            update={
                "state": "discarded",
                "can_discard": False,
                "why_not_send": DISCARDED,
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
            ]
        ),
        "builder/drafted.set-up.json": set_up,
        "builder/setup-approval.bob.json": page,
        "builder/setup-approval.carol.json": page.model_copy(
            update={
                "you_can_decide": False,
                "why_not": (
                    "You can't approve it. You asked for it, changed it, answered its questions "
                    "or sent it."
                ),
            }
        ),
        "builder/setup-approval.withdrawn.json": page.model_copy(
            update={
                "approval": _approval("withdrawn"),
                "you_can_decide": False,
                "why_not": "It's not waiting for approval any more.",
            }
        ),
    }
