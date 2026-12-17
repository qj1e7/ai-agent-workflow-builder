"""A change to a live release check, made in the sandbox n8n (ADR 0058, decision 5), as the
workflow page and the set-up approval page read it. Carol moves its run from Monday 9:00 to
Monday 17:00 in her sandbox copy: open there, read back while its scenarios run, checked, waiting
for approval with what changed, the approval page as Bob sees it, live, and declined. Where there
is no sandbox n8n, nothing is offered. Built from the same layout, report and words the routes
use."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from platform_api.builder.change_refinements import FIXING_SAID, OFFERED, fixed_said
from platform_api.builder.changes import (
    APPROVAL_LINE,
    APPROVAL_OFF,
    CHANGE_NAME,
    CHECK_WORDS,
    DECLINED,
    DONE_FIRST,
    GOES_BACK,
    GOING_BACK,
    LIVE,
    OPEN,
    READ_BACK,
    SENT,
    ChangeView,
    WorkflowChangeOut,
    and_meanwhile,
    checked_said,
    flagged,
)
from platform_api.builder.checks_before_deploy import fix_first
from platform_api.builder.deploy_compared import (
    NEVER_APPROVED,
    SAME_VERSION,
    ApprovedVersion,
    Since,
    SystemSince,
    Where,
)
from platform_api.builder.deploys import again_of
from platform_api.builder.drafted_views import (
    AgainEvidenceView,
    ChangeCheckView,
    ChangeEvidenceView,
    CheckView,
    ComparedView,
    DeployApprovalFacts,
    DeploySystemView,
    DraftedApprovalView,
    MovedSystemView,
    RefinementRoundView,
    RefinementView,
)
from platform_api.builder.explain import view_of
from platform_api.builder.lifecycle import On
from platform_api.builder.risk_since import RiskSince, Was
from platform_api.builder.simulations import SIMULATING
from platform_api.builder.versions import changes_between
from platform_api.builder.workflow_report import SetUp, Team, workflow_report
from platform_api.contracts.drafted_stories import (
    CAROL,
    ERROR_WORKFLOW,
    KNOWN,
    NEEDS_TWO,
    SANDBOX_COPY,
    SANDBOX_EDITOR,
    SIMULATED,
    USE_CASE_ID,
    ZONE,
    carded,
    drafted_release_check,
    simulation,
)
from platform_api.contracts.drafted_stories import (
    SENT as SENT_AT,
)
from platform_api.orchestration import (
    DECLINE_REASONS,
    NO_SANDBOX,
    deploy_link,
    grade,
    workflow_digest,
)
from platform_api.shared import ApprovalId
from platform_api.wire import WireModel

JIRA_ACCOUNT = "ops@acme.test"
JIRA_NOW = "https://acme-new.atlassian.net"
JIRA_MOVED = MovedSystemView(
    system="Jira",
    was_address="https://acme.atlassian.net",
    was_account=JIRA_ACCOUNT,
    address=JIRA_NOW,
    account=JIRA_ACCOUNT,
    less_access=False,
    key_removed=False,
)
"""Deploy to live again's Jira, which moved since the version's record named it."""
CHANGE_ID = "chg_01JCHANGERELEASE"
APPROVAL_ID = "apr_01JCHANGERELEASE"
NAME = "Release check"
OPENED = SENT_AT + timedelta(days=2)
PASSED = SIMULATED.model_copy(
    update={
        "tried": SIMULATED.passed,
        "cases": [c for c in SIMULATED.cases if c.verdict != "failed"],
    }
)
"""Its scenarios, with none failed."""


def _held_off(document: dict[str, Any]) -> dict[str, Any]:
    """The copy with a block the platform holds off, which can't run here whatever anyone
    approves."""
    block: dict[str, Any] = {
        "name": "Run another workflow",
        "type": "n8n-nodes-base.executeWorkflow",
        "typeVersion": 1.2,
        "parameters": {},
        "position": [0, 400],
    }
    return {**document, "nodes": [*document["nodes"], block]}


def _documents() -> tuple[dict[str, Any], dict[str, Any]]:
    _, live = drafted_release_check("monday 09:00")
    _, changed = drafted_release_check("monday 17:00")
    return cast(dict[str, Any], live), cast(dict[str, Any], changed)


def _approval(status: str) -> DraftedApprovalView:
    decided = status in ("approved", "declined")
    return DraftedApprovalView.model_validate(
        {
            "approval_id": APPROVAL_ID,
            "link": deploy_link(ApprovalId(APPROVAL_ID)),
            "status": status,
            "sent_by": "Carol",
            "sent_at": OPENED + timedelta(minutes=20),
            "expires_at": OPENED + timedelta(days=2),
            "approvers": 1,
            "approved_by": ["Bob"] if status == "approved" else [],
            "decided_by": "Bob" if decided else None,
            "decided_at": OPENED + timedelta(minutes=31) if decided else None,
            "reason": "Not needed" if status == "declined" else None,
            "posted": "sent",
            "reminded": [],
        }
    )


def change_page() -> DeployApprovalFacts:
    """Bob's page for Carol's change, while it waits."""
    live, changed = _documents()
    report = replace(
        workflow_report(
            SetUp("n8n", changed, {}), Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True)
        ),
        approval=APPROVAL_LINE,
    )
    return DeployApprovalFacts(
        approval_id=APPROVAL_ID,
        drafted_id=CHANGE_ID,
        revision=2,
        name=NAME,
        digest=workflow_digest(changed),
        approval=_approval("waiting"),
        report=view_of(report, USE_CASE_ID, NAME),
        you_can_decide=True,
        why_not=None,
        decline_reasons=list(DECLINE_REASONS),
        deploy=None,
        systems=[],
        writes=[],
        after_yes=None,
        change=ChangeEvidenceView(
            change_id=CHANGE_ID,
            use_case_id=USE_CASE_ID,
            base_version=1,
            made_by="Carol",
            changes=changes_between(live, changed),
            fixed=[],
            checks=[
                ChangeCheckView(
                    check="every_scenario_passed",
                    passed=False,
                    words=CHECK_WORDS["every_scenario_passed"],
                ),
                ChangeCheckView(
                    check="safety_check", passed=True, words=CHECK_WORDS["safety_check"]
                ),
            ],
            simulation=SIMULATED,
        ),
        compared=ComparedView(
            in_use=1,
            changes=changes_between(live, changed),
            last_approved=NEVER_APPROVED,
            last_approval_id=None,
        ),
    )


def again_page() -> DeployApprovalFacts:
    """Bob's page for Deploy to live again, after its Jira moved."""
    live, _ = _documents()
    return change_page().model_copy(
        update={
            "drafted_id": again_of(USE_CASE_ID),
            "revision": 1,
            "digest": workflow_digest(live),
            "report": view_of(
                workflow_report(
                    SetUp("n8n", live, {}), Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True)
                ),
                USE_CASE_ID,
                NAME,
            ),
            "change": None,
            "systems": [DeploySystemView(system="Jira", address=JIRA_NOW, account=JIRA_ACCOUNT)],
            "again": AgainEvidenceView(use_case_id=USE_CASE_ID, version=1, moved=[JIRA_MOVED]),
            "compared": ComparedView(
                in_use=1,
                changes=[SAME_VERSION],
                last_approved="The last version an Approver approved is version 1. Bob approved it "
                "on 12 Oct 2026.",
                last_approval_id="apr_01JFIRSTYES",
            ),
        }
    )


def change_since() -> Since:
    """What the change's card starts from: nobody approved the version in use."""
    live, changed = _documents()
    return Since(None, None, 1, len(changes_between(live, changed)), (1,))


def again_since(facts: DeployApprovalFacts) -> Since:
    """Bob approved the version in use while its Jira was at the old address."""
    moved = Was(moved=(("Jira", "address"),))
    reasons = () if facts.needs is None else facts.needs.reasons
    notes = [flag for flag in facts.report.flags if flag.clears == "note"]
    return Since(
        ApprovedVersion(1, ("Bob",), datetime(2026, 10, 12, 2, tzinfo=UTC)),
        (),
        1,
        0,
        (),
        systems=(
            SystemSince(
                "Jira",
                Where(JIRA_MOVED.was_address, JIRA_MOVED.was_account),
                Where(JIRA_MOVED.address, JIRA_MOVED.account),
            ),
        ),
        risk=RiskSince("normal", "normal", (moved,) * len(reasons), (moved,) * len(notes)),
    )


def change_fixtures() -> dict[str, WireModel]:
    live, changed = _documents()
    report = replace(
        workflow_report(
            SetUp("n8n", changed, {}), Team(ERROR_WORKFLOW, ZONE, KNOWN, tell_flow=True)
        ),
        approval=APPROVAL_LINE,
    )
    lines = changes_between(live, changed)
    opened = ChangeView(
        change_id=CHANGE_ID,
        use_case_id=USE_CASE_ID,
        name=NAME,
        state="open",
        said=and_meanwhile(OPEN, On(), 1, open_=True),
        base_version=1,
        opened_by=CAROL,
        opened_by_name="Carol",
        opened_at=OPENED,
        editor_url=f"{SANDBOX_EDITOR}/workflow/{SANDBOX_COPY}",
        changes=[],
        fixed=[],
        grade=None,
        findings=[],
        simulation=None,
        approval_id=None,
        live_version=None,
        reason=None,
        can_done=True,
        can_deploy=False,
        why_not_deploy=DONE_FIRST,
        approval_off=False,
        can_discard=True,
    )
    read_back = opened.model_copy(
        update={
            "state": "read_back",
            "said": READ_BACK,
            "editor_url": None,
            "changes": lines,
            "grade": report.grade,
            "simulation": simulation("running"),
            "can_done": False,
            "why_not_deploy": SIMULATING,
        }
    )
    checked = read_back.model_copy(
        update={
            "state": "checked",
            "said": checked_said(PASSED, True, None),
            "simulation": PASSED,
            "can_deploy": True,
            "why_not_deploy": None,
        }
    )
    held = grade(_held_off(changed), ERROR_WORKFLOW, ZONE, KNOWN)
    waiting = checked.model_copy(
        update={
            "state": "sent",
            "said": and_meanwhile(SENT, On(), 1, until_yes=True),
            "approval_id": APPROVAL_ID,
            "can_deploy": False,
            "why_not_deploy": and_meanwhile(SENT, On(), 1, until_yes=True),
        }
    )
    # Roll back to version 1 from version 2 (ADR 0070): version 1 deletes something, and it went
    # live before two people had to approve that.
    going_back = read_back.model_copy(
        update={
            "said": GOING_BACK.format(version=1),
            "base_version": 2,
            "back_to": 1,
            "changes": [GOES_BACK.format(version=1), *changes_between(changed, live)],
            "needs": NEEDS_TWO,
        }
    )
    goes_back = going_back.model_copy(
        update={
            "state": "checked",
            "said": checked.said,
            "simulation": PASSED,
            "can_deploy": True,
            "why_not_deploy": None,
        }
    )
    approval_off = checked.model_copy(update={"approval_off": True})
    deploying_off = checked.model_copy(
        update={
            "state": "approved",
            "said": APPROVAL_OFF,
            "approval_off": True,
            "can_deploy": False,
            "why_not_deploy": APPROVAL_OFF,
        }
    )
    over = {"can_discard": False, "why_not_deploy": None}
    return {
        "builder/workflow-change.json": WorkflowChangeOut(
            use_case_id=USE_CASE_ID,
            sandbox="available",
            can_change=True,
            why_not=None,
            change=None,
        ),
        "builder/workflow-change.unavailable.json": WorkflowChangeOut(
            use_case_id=USE_CASE_ID,
            sandbox="unavailable",
            can_change=False,
            why_not=NO_SANDBOX,
            change=None,
        ),
        "builder/change.open.json": opened,
        "builder/change.read-back.json": read_back,
        "builder/change.checked.json": checked,
        "builder/change.failed-practice.json": checked.model_copy(
            update={"said": checked_said(SIMULATED, True, None), "simulation": SIMULATED}
        ),
        "builder/change.fix-offered.json": checked.model_copy(
            update={
                "said": checked_said(SIMULATED, True, None),
                "simulation": SIMULATED,
                "refinement": RefinementView(
                    state="offered",
                    said=OFFERED,
                    rounds=[],
                    revision=None,
                    ends_by=None,
                    can_start=True,
                ),
            }
        ),
        "builder/change.fixing.json": checked.model_copy(
            update={
                "said": checked_said(SIMULATED, True, None),
                "simulation": SIMULATED,
                "refinement": RefinementView(
                    state="refining",
                    said=FIXING_SAID,
                    rounds=[RefinementRoundView(round=1, passed=4, scenarios=6)],
                    revision=None,
                    ends_by=checked.opened_at + timedelta(minutes=25),
                    can_start=False,
                ),
            }
        ),
        "builder/change.fixed.json": checked.model_copy(
            update={
                "simulation": PASSED,
                "fixed": ["Fix it for me changed “Newer?”: the check is “is true” again."],
                "refinement": RefinementView(
                    state="refined",
                    said=fixed_said(1),
                    rounds=[RefinementRoundView(round=1, passed=6, scenarios=6)],
                    revision=None,
                    ends_by=None,
                    can_start=False,
                ),
            }
        ),
        "builder/change.flagged.json": checked.model_copy(
            update={
                "said": checked_said(PASSED, False, flagged([f.text for f in held.stops], None)),
                "grade": held.grade,
                "findings": [f.text for f in held.findings],
                "can_deploy": False,
                "why_not_deploy": flagged([f.text for f in held.stops], None),
            }
        ),
        "builder/change.checks.json": checked.model_copy(
            update={
                "said": checked_said(PASSED, False, None),
                "can_deploy": False,
                "why_not_deploy": fix_first(1),
                "checks": [
                    CheckView(
                        state="not_added",
                        words="Slack isn’t added yet, so the workflow can’t reach it.",
                        system="Slack",
                        system_id="slack",
                        setting=None,
                    )
                ],
            }
        ),
        "builder/change.waiting.json": waiting,
        "builder/change.going-back.json": going_back,
        "builder/change.goes-back.json": goes_back,
        "builder/change.approval-off.json": approval_off,
        "builder/change.deploying-approval-off.json": deploying_off,
        "builder/deploy-approval.change.bob.json": carded(
            change_page(), CHANGE_NAME.format(name=NAME), change_since()
        ),
        "builder/deploy-approval.again.bob.json": carded(
            again_page(), since=again_since(again_page())
        ),
        "builder/change.live.json": waiting.model_copy(
            update={**over, "state": "live", "said": LIVE.format(live=2), "live_version": 2}
        ),
        "builder/change.declined.json": waiting.model_copy(
            update={
                **over,
                "state": "declined",
                "said": and_meanwhile(DECLINED, On(), 1),
                "reason": "Not needed",
            }
        ),
    }
