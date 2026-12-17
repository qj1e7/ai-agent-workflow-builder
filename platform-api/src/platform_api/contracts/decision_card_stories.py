"""The decision card of each kind of request in each state (ADR 0075): a first version, a change,
a fix, Deploy to live again and a run. Every story is asked on Monday 14 Dec at 10:00 and, when
Bob answers it, answered at 10:12. Built by the code that fills a real request's card."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, get_args

from platform_api.builder.changes import CHANGE_NAME
from platform_api.builder.deploy_compared import ApprovedVersion, Since, SystemSince, Where
from platform_api.builder.deploy_decision import DeployAsked, deploy_card, with_card
from platform_api.builder.deploys import NOT_AS_PRESSED
from platform_api.builder.drafted_views import (
    AfterYesView,
    ComparedView,
    DeployApprovalFacts,
    DeployApprovalView,
    DeployNeedsView,
    DeploySystemView,
    FixEvidenceView,
)
from platform_api.builder.drafted_workflows import RISK_WORDS
from platform_api.builder.fixes import FIX_NAME
from platform_api.builder.models import RiskReasonView
from platform_api.builder.risk_since import New, RiskSince, Was
from platform_api.builder.versions import NOT_SHOWN
from platform_api.contracts.change_stories import (
    again_page,
    again_since,
    change_page,
    change_since,
)
from platform_api.contracts.drafted_stories import (
    NEEDS_ONE,
    NEEDS_TWO,
    USE_CASE_ID,
    asked_by_carol,
    deploy_in,
    draft_page,
)
from platform_api.contracts.stories import (
    SUCCESS,
    TICKET_KEY,
    access_review_asked,
    watchlist_asked,
)
from platform_api.decision_card import DecisionCard, GateAnswer
from platform_api.orchestration.approvals import Approved, Closed, Declined, Ended
from platform_api.orchestration.run_decision import RunAsked, run_card
from platform_api.orchestration.runs import Outcome, Succeeded, WriteDone
from platform_api.shared import UserId
from platform_api.wire import WireModel

type CardStory = Literal["waiting", "one-of-two", "approved", "declined", "expired", "ended"]
STATES: Final[tuple[CardStory, ...]] = get_args(CardStory.__value__)

ASKED = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
ANSWERED = ASKED + timedelta(minutes=12)
ENDS = ASKED + timedelta(days=2)
BOB = UserId("bob")

JIRA = DeploySystemView(
    system="Jira", address="https://acme.atlassian.net", account="ops@acme.test"
)
GITHUB = DeploySystemView(system="GitHub", address="https://api.github.com", account=None)


def fix_page() -> DeployApprovalFacts:
    """Bob's page for a fix of Carol's workflow, whose ticket project was gone."""
    page = change_page()
    return page.model_copy(
        update={
            "drafted_id": "fix_01JFIXRELEASE",
            "change": None,
            "compared": None,
            "fix": FixEvidenceView(
                fix_id="fix_01JFIXRELEASE",
                run_id=SUCCESS.run_id,
                use_case_id=USE_CASE_ID,
                asked_by="Carol",
                made_by="fix_drafter",
                answered_by=None,
                cause="Jira has no project OLD.",
                failure_text="The project OLD doesn’t exist",
                failed_part=["Make the ticket"],
                changes=["“Make the ticket”: the project is MOCK, not OLD."],
                approvers=[],
                read_list=None,
                scenarios=[],
                checks=[],
            ),
        }
    )


def _standing(facts: DeployApprovalFacts, state: CardStory) -> DeployApprovalFacts:
    """The page once its request is in this state."""
    two = state == "one-of-two"
    draft = not (facts.change or facts.fix or facts.again)
    ended: Mapping[bool, str] = {True: "replaced", False: "withdrawn"}
    status = {
        "one-of-two": "waiting",
        "ended": "ended" if facts.again else ended[draft],
    }.get(state, state)
    decided = state in ("approved", "declined")
    approval = facts.approval.model_copy(
        update={
            "status": status,
            "sent_at": ASKED,
            "expires_at": ENDS,
            "approvers": 2 if two else 1,
            "approved_by": ["Bob"] if state in ("one-of-two", "approved") else [],
            "decided_by": "Bob" if decided else None,
            "decided_at": ANSWERED if decided else None,
            "reason": "Wrong project or channel" if state == "declined" else None,
        }
    )
    deploy = {
        "approved": deploy_in("on"),
        "ended": deploy_in("failed", words=NOT_AS_PRESSED) if facts.again else None,
    }.get(state, deploy_in("waiting"))
    live = AfterYesView(state="live", words="It’s live.")
    return facts.model_copy(
        update={
            "approval": approval,
            "needs": NEEDS_TWO if two else NEEDS_ONE,
            "deploy": deploy,
            "after_yes": live if state == "approved" and (facts.change or facts.fix) else None,
            "systems": facts.systems or [GITHUB, JIRA],
            "approvers": 1,
        }
    )


def _deploys() -> dict[str, tuple[DeployApprovalFacts, DeployAsked]]:
    draft, change, fix, again = draft_page(), change_page(), fix_page(), again_page()
    pages = {
        "draft": (draft, draft.name, None),
        "change": (change, CHANGE_NAME.format(name=change.name), change_since()),
        "fix": (fix, FIX_NAME.format(name=fix.name), None),
        "again": (again, again.name, None),
    }
    return {
        f"{kind}.{state}": (
            facts,
            asked_by_carol(facts, name, since or (again_since(facts) if facts.again else None)),
        )
        for kind, (page, name, since) in pages.items()
        for state in STATES
        for facts in [_standing(page, state)]
    }


def _runs() -> dict[str, RunAsked]:
    waiting = replace(
        watchlist_asked(SUCCESS),
        started_at=ASKED,
        expires_at=ENDS,
        not_checked=("FastAPI",),
    )
    yes = GateAnswer("Bob", True, ANSWERED)
    quiet = replace(waiting, found="")
    written = WriteDone("jira", "create_ticket", TICKET_KEY, (BOB,))
    return {
        "run.waiting": waiting,
        "run.one-of-two": replace(
            access_review_asked(SUCCESS),
            started_at=ASKED,
            expires_at=ENDS,
            found="2 accounts have not signed in for 112 days: Ann Lee and Ben Ko.",
            answers=(yes,),
        ),
        "run.approved": replace(
            quiet,
            answers=(yes,),
            status=Approved((BOB,)),
            run=Succeeded(SUCCESS.run_id, Outcome.WRITTEN, (written,)),
        ),
        "run.declined": replace(
            quiet,
            answers=(GateAnswer("Bob", False, ANSWERED, "Wrong version"),),
            status=Declined(BOB, 0),
        ),
        "run.expired": replace(quiet, status=Closed(Ended.EXPIRED)),
        "run.ended": replace(quiet, status=Closed(Ended.CANCELLED)),
    }


DEPLOYS: Final = _deploys()
RUNS: Final = _runs()


def cards() -> dict[str, DecisionCard]:
    return {
        **{story: deploy_card(facts, asked) for story, (facts, asked) in DEPLOYS.items()},
        **{story: run_card(run) for story, run in RUNS.items()},
    }


def since_approved() -> DecisionCard:
    return since_approved_page().card


def since_approved_page() -> DeployApprovalView:
    """The sketch's change of an access review, two versions after the last approved one (ADR
    0074): GitLab moved, the filter before the delete changed and a post is new."""
    facts, asked = DEPLOYS["change.one-of-two"]
    removes = "Remove from GitLab"
    gitlab = Where("https://gitlab.codesparks.example", "gitlab-admin")
    needs = DeployNeedsView(
        approvers=2,
        choice="always_ask",
        level="high",
        reasons=[
            RiskReasonView(about=removes, because="access", words=RISK_WORDS["access"]),
            RiskReasonView(about="Remove the group", because="delete", words=RISK_WORDS["delete"]),
        ],
    )
    gone = Was(moved=(("GitLab", "address"),), step_before=True)
    edits = (
        f"Changed “Only leavers”: conditions changed. {NOT_SHOWN}",
        "Added “Remove the group”.",
    )
    since = Since(
        ApprovedVersion(4, ("Bob", "Dan"), datetime(2026, 11, 3, 2, tzinfo=UTC)),
        edits,
        6,
        2,
        (5, 6),
        systems=(SystemSince("GitLab", Where("https://git.old.example", "gitlab-admin"), gitlab),),
        risk=RiskSince(
            "high",
            "high",
            (gone, New()),
            (gone,) * sum(flag.clears == "note" for flag in facts.report.flags),
        ),
    )
    gitlab_view = DeploySystemView(system="GitLab", address=gitlab.address, account=gitlab.account)
    assert facts.change is not None
    changes = [edit.removesuffix(f" {NOT_SHOWN}") for edit in edits]
    page = facts.model_copy(
        update={
            "needs": needs,
            "systems": [gitlab_view],
            "change": facts.change.model_copy(
                update={"base_version": since.in_use, "changes": changes}
            ),
            "compared": ComparedView(
                in_use=since.in_use,
                changes=changes,
                last_approved="The last version an Approver approved is version 4. Bob and Dan"
                " approved it on 3 Nov 2026.",
                last_approval_id="apr_01JFIRSTYES",
            ),
        }
    )
    return with_card(page, replace(asked, name="a change to Access review", since=since))


def decision_card_fixtures() -> dict[str, WireModel]:
    stories = {**cards(), "change.since-approved": since_approved()}
    return {f"decision-cards/{story}.json": card for story, card in stories.items()}
