"""What Home answers to bob, who may decide a run alice started, to alice, whose run waits and whose
other run stopped, and to someone on a team with no workflows yet."""

from datetime import UTC, datetime, timedelta

from platform_api.builder.home import (
    AddressItem,
    ApprovalItem,
    ChangeLine,
    ComingUp,
    ConfirmationItem,
    ConnectionItem,
    DeclinedItem,
    DeployApprovalItem,
    DraftItem,
    HomeOut,
    LiveCheckItem,
    QuestionItem,
    SettingsNewsItem,
    StoppedItem,
    UnansweredItem,
    WaitingItem,
)
from platform_api.builder.models import LiveCheckView
from platform_api.builder.team_requests import FollowingUpItem, ReplyView
from platform_api.builder.templates import SOFTWARE_WATCHLIST
from platform_api.contracts.drafted_stories import APPROVAL_ID, DRAFTED_ID, SENT
from platform_api.contracts.stories import (
    ALICE,
    BOB,
    FAILURE,
    QUESTION,
    SUCCESS,
    TICKET_TITLE,
    USE_CASE_ID,
    USE_CASE_NAME,
    Timeline,
    failure_events,
)
from platform_api.monitoring.troubleshooter import explain, what_happened
from platform_api.orchestration import ConfirmationKind, deploy_link
from platform_api.shared import ApprovalId, RunId
from platform_api.wire import WireModel

CONFIRMATIONS_ASKED = datetime(2026, 11, 9, 3, 41, tzinfo=UTC)
COMING_UP = ComingUp(
    use_case_id=USE_CASE_ID,
    name=USE_CASE_NAME,
    template=SOFTWARE_WATCHLIST.key,
    next_run_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
    time_zone="Asia/Singapore",
    more=0,
)


def home_for_bob() -> HomeOut:
    return HomeOut(
        approvals=[
            ApprovalItem(
                run_id=SUCCESS.run_id,
                approval_id=SUCCESS.approval_id,
                use_case_id=USE_CASE_ID,
                use_case_name=USE_CASE_NAME,
                started_by=ALICE,
                started_by_name="Alice",
                trigger="person",
                started_at=SUCCESS.t0,
                step=0,
                steps=1,
                step_label="Team approver",
                changes=1,
                first_changes=[
                    ChangeLine(connector="jira", operation="create_ticket", title=TICKET_TITLE)
                ],
                expires_at=SUCCESS.t0 + timedelta(days=2),
            )
        ],
        approvals_total=1,
        confirmations=[
            ConfirmationItem(
                confirmation_id="cfm_01JD4VE",
                kind=ConfirmationKind.APPROVER,
                summary="Make Dave an Approver",
                about_name="Dave",
                on=True,
                asked_by_name="Alice",
                asked_at=CONFIRMATIONS_ASKED,
            ),
            ConfirmationItem(
                confirmation_id="cfm_01JADDR",
                kind=ConfirmationKind.MODEL_ADDRESS,
                summary="Use ncs-llm-small at ai-gateway.ncs.example",
                about_name=None,
                on=True,
                asked_by_name="Alice",
                asked_at=CONFIRMATIONS_ASKED,
            ),
        ],
        stopped=[],
        stopped_total=0,
        declined=[],
        declined_total=0,
        questions_for_me=[],
        questions_for_me_total=0,
        needs_next=None,
        deploy_approvals=[
            DeployApprovalItem(
                approval_id=APPROVAL_ID,
                drafted_id=DRAFTED_ID,
                name="Release check",
                sent_by_name="Carol",
                kind="draft",
                made_by_name="Carol",
                sent_at=SENT,
                expires_at=SENT + timedelta(days=2),
                link=deploy_link(ApprovalId(APPROVAL_ID)),
            )
        ],
        unanswered=[],
        settings_news=[],
        waiting_on_others=[],
        waiting_on_others_total=0,
        waiting_on_others_next=None,
        drafts=[],
        following_up=[],
        following_up_total=0,
        following_up_next=None,
        replied=[],
        coming_up=COMING_UP,
        workflows=1,
        fixes=[],
        repositories_moved=[],
        live_checks=[],
        addresses=[],
        connections=[],
    )


SUPPORT_REPORT = FollowingUpItem(
    request_id="trq_01JD5RP",
    kind="support",
    about={"run_id": FAILURE.run_id},
    note="It stopped again.",
    asked_at=datetime(2026, 11, 4, 7, 2, tzinfo=UTC),
    status="answered",
    latest_reply=ReplyView(
        replied_by="bob",
        replied_by_name="Bob",
        replied_at=datetime(2026, 11, 4, 8, 30, tzinfo=UTC),
        text="Looking into it.",
        status="answered",
    ),
)


def home_for_alice(failure: Timeline) -> HomeOut:
    failed = failure.last
    assert failed.kind == "run_failed"
    return HomeOut(
        approvals=[],
        approvals_total=0,
        confirmations=[],
        stopped=[
            StoppedItem(
                run_id=FAILURE.run_id,
                use_case_id=USE_CASE_ID,
                use_case_name=USE_CASE_NAME,
                started_at=FAILURE.t0,
                stopped_at=failed.ts,
                reason=failed.data.reason,
                retryable=failed.data.retryable,
                what_happened=what_happened(failed.data),
                advice=explain(failed.data.reason),
            )
        ],
        stopped_total=1,
        declined=[],
        declined_total=0,
        questions_for_me=[],
        questions_for_me_total=0,
        needs_next=None,
        deploy_approvals=[],
        unanswered=[],
        settings_news=[],
        waiting_on_others=[
            WaitingItem(
                run_id=SUCCESS.run_id,
                use_case_id=USE_CASE_ID,
                use_case_name=USE_CASE_NAME,
                trigger="person",
                started_at=SUCCESS.t0,
                step=0,
                steps=1,
                because="started",
            )
        ],
        waiting_on_others_total=1,
        waiting_on_others_next=None,
        drafts=[
            DraftItem(
                draft_id="drf-7f3a2c",
                name="Nudge stale tickets",
                step=2,
                saved_at=datetime(2026, 11, 4, 6, 24, tzinfo=UTC),
            )
        ],
        following_up=[SUPPORT_REPORT],
        following_up_total=1,
        following_up_next=None,
        replied=[SUPPORT_REPORT],
        coming_up=COMING_UP,
        workflows=1,
        fixes=[],
        repositories_moved=[],
        live_checks=[],
        addresses=[
            AddressItem(
                software_id="sw_01JC2A3B4C5D6E7F8G9H0J1K2M",
                name="FastAPI",
                repo="tiangolo/fastapi",
                moved_to="fastapi/fastapi",
                not_found=False,
                checked_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
            ),
            AddressItem(
                software_id="sw_01JC2A3B4C5D6E7F8G9H0J1K2N",
                name="LangServe",
                repo="langchain-ai/langserve",
                moved_to=None,
                not_found=True,
                checked_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
            ),
        ],
        connections=[
            ConnectionItem(
                id="jira",
                name="Jira",
                state="not_answering",
                problem="Jira is not answering.",
                fix="Nothing to change yet. Check again in a few minutes.",
                checked_at=datetime(2026, 11, 9, 2, 10, tzinfo=UTC),
                last_ok_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
                expires_at=None,
            ),
            ConnectionItem(
                id="github",
                name="GitHub",
                state="working",
                problem="The key runs out soon.",
                fix="Ask whoever set up GitHub for a new key before this one runs out.",
                checked_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
                last_ok_at=datetime(2026, 11, 9, 1, 0, tzinfo=UTC),
                expires_at=datetime(2026, 11, 18, 9, 0, tzinfo=UTC),
            ),
        ],
    )


DAY_ONE = HomeOut(
    approvals=[],
    approvals_total=0,
    confirmations=[],
    stopped=[],
    stopped_total=0,
    declined=[],
    declined_total=0,
    questions_for_me=[],
    questions_for_me_total=0,
    needs_next=None,
    deploy_approvals=[],
    unanswered=[],
    settings_news=[],
    waiting_on_others=[],
    waiting_on_others_total=0,
    waiting_on_others_next=None,
    drafts=[],
    following_up=[],
    following_up_total=0,
    following_up_next=None,
    replied=[],
    coming_up=None,
    workflows=0,
    fixes=[],
    repositories_moved=[],
    live_checks=[],
    addresses=[],
    connections=[],
)


# Bob declined Alice's test run, and said why.
DECLINED_TEST = DAY_ONE.model_copy(
    update={
        "declined": [
            DeclinedItem(
                run_id=RunId("run_01JD7TS"),
                use_case_id="uc_01JD7TS",
                use_case_name="Weekly closed-ticket summary",
                started_at=datetime(2026, 11, 10, 1, 2, tzinfo=UTC),
                declined_at=datetime(2026, 11, 10, 1, 10, tzinfo=UTC),
                declined_by=BOB,
                declined_by_name="Bob",
                decline_reason="Something in it is wrong",
            )
        ],
        "declined_total": 1,
        "workflows": 1,
    }
)


# Bob asked Alice a question on the run she started, which still waits for his yes.
QUESTION_FOR_ALICE = DAY_ONE.model_copy(
    update={
        "questions_for_me": [
            QuestionItem(
                question_id=QUESTION.question_id,
                approval_id=SUCCESS.approval_id,
                run_id=SUCCESS.run_id,
                use_case_id=USE_CASE_ID,
                use_case_name=USE_CASE_NAME,
                asked_by=BOB,
                asked_by_name="Bob",
                asked_at=QUESTION.asked_at,
                text=QUESTION.text,
            )
        ],
        "questions_for_me_total": 1,
        "workflows": 1,
    }
)


# Nobody answered the request of the run Alice started (ADR 0076).
NO_ANSWER_FOR_ALICE = DAY_ONE.model_copy(
    update={
        "unanswered": [
            UnansweredItem(
                approval_id=SUCCESS.approval_id,
                kind="run",
                name=USE_CASE_NAME,
                use_case_id=USE_CASE_ID,
                ended_at=SUCCESS.t0 + timedelta(days=2),
            )
        ],
        "workflows": 1,
    }
)


# Bob, another Admin, marked a backup Approver (ADR 0076).
NEWS_FOR_ALICE = DAY_ONE.model_copy(
    update={
        "settings_news": [
            SettingsNewsItem(
                id=7,
                said="Bob made Dave a backup Approver.",
                changed_at=SUCCESS.t0,
            )
        ]
    }
)


# The daily live check found, and a second reading 5 minutes later confirmed, that Jira project
# SUP now needs a Component on new tickets. It then stopped the workflow's next run at its start,
# which shows as part of the workflow's one row, not as a stopped run too (ADR 0067, section 4).
LIVE_CHECK_STOPPED = DAY_ONE.model_copy(
    update={
        "live_checks": [
            LiveCheckItem(
                use_case_id=USE_CASE_ID,
                use_case_name=USE_CASE_NAME,
                live_check=LiveCheckView(
                    words="Jira project SUP now needs Component/s on new tickets.",
                    fields=["Component/s"],
                    fix_by="jira_admin",
                    first_seen_at=datetime(2026, 12, 14, 1, 0, tzinfo=UTC),
                    confirmed_at=datetime(2026, 12, 14, 1, 5, tzinfo=UTC),
                    checked_at=datetime(2026, 12, 14, 1, 5, tzinfo=UTC),
                    stopped_run_id=RunId("run_01JLC0STOP"),
                ),
                run_stopped=True,
            )
        ],
        "workflows": 1,
    }
)


def home_fixtures() -> dict[str, WireModel]:
    return {
        "builder/home.bob.json": home_for_bob(),
        "builder/home.alice.json": home_for_alice(failure_events()),
        "builder/home.alice.declined-test.json": DECLINED_TEST,
        "builder/home.alice.question.json": QUESTION_FOR_ALICE,
        "builder/home.alice.no-answer.json": NO_ANSWER_FOR_ALICE,
        "builder/home.alice.settings-news.json": NEWS_FOR_ALICE,
        "builder/home.alice.live-check.json": LIVE_CHECK_STOPPED,
        "builder/home.day-one.json": DAY_ONE,
    }
