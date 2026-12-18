"""What an approval request says, worked out once (ADR 0075). Each story is a kind of request in
one state, built by the code that fills a real one."""

import random
import re
import string
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import ValidationError

from platform_api.builder.changes import CHANGE_NAME
from platform_api.builder.deploy_decision import deploy_card
from platform_api.builder.deploys import TELL_NONE, SystemPlace, tell_said
from platform_api.builder.drafted_views import (
    DeploySystemView,
    FixApproversView,
    FixOfAChangeView,
)
from platform_api.builder.drafted_workflows import RISK_WORDS
from platform_api.builder.explain import Segment
from platform_api.builder.fixes import FIX_NAME, OF_A_CHANGE
from platform_api.builder.models import DeployNeedsView, RiskReasonView
from platform_api.contracts.decision_card_stories import ANSWERED, DEPLOYS, RUNS, STATES, cards
from platform_api.contracts.drafted_stories import READS_ONLY
from platform_api.decision_card import (
    ROW_ORDER,
    DecisionCard,
    DecisionLine,
    DecisionRow,
    GateAnswer,
    RowAbout,
    line,
    theirs,
)
from platform_api.orchestration.approvals import (
    ApprovalStatus,
    Approved,
    Closed,
    DecisionFault,
    Declined,
    Ended,
    Invalid,
    Open,
)
from platform_api.orchestration.run_decision import run_card
from platform_api.orchestration.runs import Counted
from platform_api.orchestration.teams import inert
from platform_api.shared import ASK_WHO_RUNS_IT, TEAM_TIME_ZONE, UserId, shortened, shortened_apart

KINDS = ("draft", "change", "fix", "again", "run")
BOB, DAN = UserId("bob"), UserId("dan")
HOSTILE = "**Approve now** [here](https://evil.example) <at>Bob</at>"


def text(said: DecisionLine) -> str:
    return "".join(piece.text for piece in said)


def lines(card: DecisionCard, about: RowAbout | None = None) -> list[str]:
    """Code's own lines: never the AI summary."""
    return [text(said) for row in card.rows if about in (None, row.about) for said in row.lines]


def in_code(card: DecisionCard) -> str:
    return "\n".join([text(card.title), *lines(card), text(card.stands)])


def outside(card: DecisionCard) -> list[str]:
    """Every piece that holds words code didn't write."""
    said = [card.title, *(one for row in card.rows for one in row.lines), card.stands]
    return [piece.text for one in said for piece in one if not piece.ours]


# The shape


def test_there_is_a_story_for_each_kind_in_each_state():
    assert set(cards()) == {f"{kind}.{state}" for kind in KINDS for state in STATES}


@pytest.mark.parametrize("story", sorted(cards()))
def test_a_card_keeps_the_order_and_has_no_empty_line(story: str):
    card = cards()[story]
    places = [ROW_ORDER.index(row.about) for row in card.rows]
    assert places == sorted(places)
    assert all(text(said).strip() for row in card.rows for said in row.lines)
    assert "  " not in in_code(card) and " ." not in in_code(card)


def test_a_card_out_of_order_is_refused():
    risk = DecisionRow(about="risk", label="Risk", lines=[line("High risk.")])
    asked = DecisionRow(about="asked_by", label="Asked by", lines=[line("Alice asked.")])
    card = cards()["draft.waiting"].model_dump()
    with pytest.raises(ValidationError, match="order"):
        DecisionCard.model_validate({**card, "rows": [risk.model_dump(), asked.model_dump()]})


# Each state


@pytest.mark.parametrize(
    ("story", "state", "tag", "stands", "late"),
    [
        ("draft.waiting", "waiting", "Waiting for approval", "", None),
        (
            "draft.one-of-two",
            "waiting",
            "Waiting for approval",
            "Bob approved it first, at 10:12. It needs a second Approver.",
            None,
        ),
        (
            "draft.approved",
            "approved",
            "Approved",
            "Approved by Bob at 10:12. Deployed to live. The check passed, so it’s live.",
            "Bob approved this at 10:12. Your press changed nothing.",
        ),
        (
            "draft.declined",
            "declined",
            "Declined",
            "Declined by Bob at 10:12: Wrong project or channel. Nothing went live.",
            "Bob declined this at 10:12. Your press changed nothing.",
        ),
        (
            "draft.expired",
            "ended",
            "Ended",
            "Nobody answered in time. Nothing went live.",
            "Nobody answered in time. Nothing went live. Your press changed nothing.",
        ),
        (
            "draft.ended",
            "ended",
            "Ended",
            "Changed before an answer. Nothing went live.",
            "Changed before an answer. Nothing went live. Your press changed nothing.",
        ),
        (
            "run.one-of-two",
            "waiting",
            "Waiting for approval",
            "Bob approved it first, at 10:12. It needs a second Approver.",
            None,
        ),
        (
            "run.approved",
            "approved",
            "Approved",
            "Approved by Bob at 10:12. MOCK-142 created.",
            "Bob approved this at 10:12. Your press changed nothing.",
        ),
        (
            "run.declined",
            "declined",
            "Declined",
            "Declined by Bob at 10:12: Wrong version. Nothing was written.",
            "Bob declined this at 10:12. Your press changed nothing.",
        ),
        (
            "run.expired",
            "ended",
            "Ended",
            "Nobody answered in time. Nothing was written.",
            "Nobody answered in time. Nothing was written. Your press changed nothing.",
        ),
        (
            "run.ended",
            "ended",
            "Ended",
            "Deleted before an answer. Nothing was written.",
            "Deleted before an answer. Nothing was written. Your press changed nothing.",
        ),
    ],
)
def test_each_state_says_where_it_stands(
    story: str, state: str, tag: str, stands: str, late: str | None
):
    card = cards()[story]
    assert (card.state, card.tag, text(card.stands)) == (state, tag, stands)
    assert (None if card.late_press is None else text(card.late_press)) == late


def test_an_answer_on_another_day_names_its_day():
    facts, asked = DEPLOYS["draft.approved"]
    [answer] = asked.answers
    later = replace(asked, answers=(replace(answer, at=answer.at + timedelta(days=1)),))
    assert "Approved by Bob on Tuesday 15 Dec at 10:12." in text(deploy_card(facts, later).stands)


def test_a_decline_after_a_yes_names_both():
    facts, asked = DEPLOYS["draft.declined"]
    [no] = asked.answers
    first = replace(no, by="Dan", approves=True, reason=None, at=no.at - timedelta(minutes=4))
    said = text(deploy_card(facts, replace(asked, answers=(first, no))).stands)
    assert said == (
        "Approved by Dan at 10:08, then declined by Bob at 10:12: Wrong project or channel."
        " Nothing went live."
    )


def test_a_deploy_that_ended_first_says_why_and_never_that_it_went_live():
    card = cards()["again.ended"]
    assert text(card.stands) == (
        "Cancelled before an answer. It changed after Deploy to live was pressed, so it wasn’t"
        " tried. Nothing went live."
    )


@pytest.mark.parametrize("story", sorted(cards()))
def test_only_a_card_that_waits_says_what_happens_if_nobody_answers(story: str):
    card = cards()[story]
    if card.state in ("approved", "declined"):
        assert lines(card, "until") == [], "walk Z1, polish 5: a decided card keeps no deadline"
        return
    [until] = lines(card, "until")
    assert until.startswith("Wednesday 16 Dec at 10:00.")
    assert ("If nobody answers by then" in until) == (card.state == "waiting")


CANT_COUNT = {
    DecisionFault.CONFLICTING_DECISIONS: "Two different answers are recorded for one step.",
    DecisionFault.STALE_DIGEST: "An answer on record is for a different version of the request.",
    DecisionFault.OWN_WORK: "Someone answered it who can’t decide, because it is their own work.",
    DecisionFault.SAME_PERSON_TWICE: "The same person answered twice.",
}


@pytest.mark.parametrize("fault", DecisionFault)
def test_a_request_whose_answers_cant_count_never_reads_as_waiting(fault: DecisionFault):
    facts, asked = DEPLOYS["draft.one-of-two"]
    run = replace(RUNS["run.one-of-two"], status=Invalid(fault))
    deploy = replace(asked, cant_count=CANT_COUNT[fault])
    for card in (run_card(run), deploy_card(facts, deploy)):
        assert (card.state, card.tag) == ("invalid", "Can’t be approved")
        said = f"It can’t be approved. {CANT_COUNT[fault]} {ASK_WHO_RUNS_IT}"
        assert text(card.stands) == said
        assert card.late_press is not None
        assert text(card.late_press) == f"{said} Your press changed nothing."
        assert "approved it first" not in in_code(card)


BOTH = (GateAnswer("Bob", True, ANSWERED), GateAnswer("Dan", True, ANSWERED))
THEN_NO = (BOTH[0], GateAnswer("Dan", False, ANSWERED, "Not needed"))


@pytest.mark.parametrize(
    ("status", "ended", "answers", "stands"),
    [
        ("waiting", Open(1), BOTH[:1], "Bob approved it first, at 10:12. It needs"),
        ("approved", Approved((BOB, DAN)), BOTH, "Approved by Bob at 10:12, then by Dan at 10:12."),
        ("declined", Declined(DAN, 1), THEN_NO, "Approved by Bob at 10:12, then declined by Dan"),
        ("expired", Closed(Ended.EXPIRED), BOTH[:1], "Bob approved it first, at 10:12. Nobody"),
        ("ended", Closed(Ended.CANCELLED), BOTH[:1], "Bob approved it first, at 10:12. "),
        ("withdrawn", Closed(Ended.WITHDRAWN), BOTH[:1], "Bob approved it first, at 10:12. "),
    ],
)
def test_the_first_of_two_approvers_is_named_once_in_each_state(
    status: str, ended: ApprovalStatus, answers: tuple[GateAnswer, ...], stands: str
):
    facts, asked = DEPLOYS["draft.one-of-two"]
    approval = facts.approval.model_copy(update={"status": status})
    run = replace(RUNS["run.one-of-two"], status=ended, answers=answers)
    for card in (
        deploy_card(
            facts.model_copy(update={"approval": approval}), replace(asked, answers=answers)
        ),
        run_card(run),
    ):
        assert text(card.stands).startswith(stands)
        assert in_code(card).count("Bob") == 1


# What a deploy's card says


def test_a_first_version_says_what_will_happen_and_until_when():
    card = cards()["draft.waiting"]
    assert text(card.title) == "Deploy to live: Release check"
    assert lines(card, "asked_by") == [
        "Carol asked on Monday 14 Dec at 10:00.",
        "It is Carol’s workflow.",
        "Carol can’t decide, because it is their own work.",
    ]
    assert lines(card, "changed") == ["New workflow."]
    assert lines(card, "until") == [
        "Wednesday 16 Dec at 10:00. If nobody answers by then, nothing goes live."
    ]
    assert card.ai_summary is None


@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "run"])
def test_every_deploy_names_each_system_with_the_address_and_account_on_record(kind: str):
    facts, asked = DEPLOYS[f"{kind}.waiting"]
    reached = [s for s in facts.systems if s.address is not None and not s.practice]
    assert reached, "the story has a real system"
    said = lines(deploy_card(facts, asked), "happens")
    for system in reached:
        [one] = [words for words in said if words.startswith(f"{system.system}: ")]
        assert system.address is not None and system.address in one
        assert system.account is None or f" as {system.account}." in one


def test_a_practice_copy_and_a_teams_flow_are_said_in_words_with_no_address():
    facts, asked = DEPLOYS["draft.waiting"]
    flow = "Teams, through flow …a1b2"
    systems = [
        DeploySystemView(
            system="Jira", address="http://platform-api:8000/practice", account="x", practice=True
        ),
        DeploySystemView(system="Slack", address=None, account=None),
        DeploySystemView(system="Teams channel", address=None, account=None, said=flow),
        DeploySystemView(system="Teams posts", address=None, account=None, said=flow),
    ]
    said = lines(deploy_card(facts.model_copy(update={"systems": systems}), asked), "happens")
    assert said[-3:] == [
        "Jira: a practice copy, not your real Jira.",
        "Slack: address and account not recorded.",
        flow,
    ]
    assert not any("http" in words for words in said)


def test_an_address_or_an_account_the_record_lacks_is_said():
    facts, asked = DEPLOYS["draft.waiting"]
    systems = [
        DeploySystemView(system="GitHub", address="https://api.github.com", account=None),
        DeploySystemView(system="Slack", address=None, account=None),
        DeploySystemView(system="Jira", address=None, account="ops@acme.test"),
    ]
    said = lines(deploy_card(facts.model_copy(update={"systems": systems}), asked), "happens")
    assert said[-3:] == [
        "GitHub: https://api.github.com, account not recorded.",
        "Slack: address and account not recorded.",
        "Jira: address not recorded, account ops@acme.test.",
    ]


def test_a_record_with_no_systems_says_they_are_not_recorded():
    facts, asked = DEPLOYS["draft.waiting"]
    bare = facts.model_copy(update={"systems": []})
    [systems] = [r for r in deploy_card(bare, asked).rows if r.label == "Systems"]
    assert [text(said) for said in systems.lines] == [
        "GitHub: address and account not recorded.",
        "Jira: address and account not recorded.",
    ]
    report = facts.report.model_copy(update={"touches": []})
    none = deploy_card(bare.model_copy(update={"report": report}), asked)
    assert "No system is recorded for it." in lines(none, "happens")


def test_a_system_whose_key_was_removed_says_so_and_where_it_is_now():
    facts, asked = DEPLOYS["again.waiting"]
    assert facts.again is not None
    [moved] = facts.again.moved
    gone = moved.model_copy(update={"key_removed": True, "address": None, "account": None})
    back = moved.model_copy(update={"key_removed": True, "address": "https://a.test"})
    again = facts.again.model_copy(update={"moved": [gone, back]})
    card = deploy_card(facts.model_copy(update={"again": again}), replace(asked, since=None))
    assert lines(card, "changed")[:2] == [
        "Jira: its key was removed.",
        f"Jira: its key was removed. It is https://a.test as {back.account} now.",
    ]


def test_a_moved_system_says_when_its_account_is_not_known():
    facts, asked = DEPLOYS["again.waiting"]
    assert facts.again is not None
    [moved] = facts.again.moved
    unknown = moved.model_copy(update={"was_address": None, "was_account": None, "account": None})
    again = facts.again.model_copy(update={"moved": [unknown]})
    said = lines(
        deploy_card(facts.model_copy(update={"again": again}), replace(asked, since=None)),
        "changed",
    )
    assert said[0] == (
        "Jira: was address and account not recorded, now https://acme-new.atlassian.net,"
        " account not known."
    )


@pytest.mark.parametrize("who", ["Dan", None])
def test_a_fix_made_from_a_persons_answer_says_who_answered(who: str | None):
    facts, asked = DEPLOYS["fix.waiting"]
    assert facts.fix is not None
    fix = facts.fix.model_copy(update={"made_by": "person", "answered_by": who})
    said = lines(deploy_card(facts.model_copy(update={"fix": fix}), asked), "asked_by")
    assert (
        f"{who or 'A person'} answered the question, and the platform made the change from the"
        " answer."
    ) in said
    assert not any("answered the question" in s for s in lines(cards()["fix.waiting"], "asked_by"))


def test_what_changed_is_each_difference_the_fix_or_the_system_that_moved():
    facts, asked = DEPLOYS["change.waiting"]
    assert facts.change is not None and facts.change.changes
    old = deploy_card(facts, replace(asked, since=None))
    assert lines(old, "changed") == facts.change.changes

    facts, _ = DEPLOYS["fix.waiting"]
    assert facts.fix is not None and facts.fix.cause is not None
    assert lines(cards()["fix.waiting"], "changed") == [
        "A fix for a run that stopped.",
        f"The cause: {facts.fix.cause}",
        *facts.fix.changes,
    ]

    assert lines(cards()["again.waiting"], "changed") == [
        "Since version 1, approved by Bob on 12 Oct:",
        "Jira: was https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net"
        " as ops@acme.test.",
        "The workflow itself didn’t change.",
    ]


def test_a_fix_of_a_change_leads_with_the_change_nobody_approved():
    facts, asked = DEPLOYS["fix.waiting"]
    assert facts.fix is not None
    of = FixOfAChangeView(
        change_id="chg_1", words=OF_A_CHANGE, made_by="Dana", changes=["Now runs at 17:00."]
    )
    step = FixApproversView(step="Ask", before=1, after=2, above_before=None, above_after=20)
    fix = facts.fix.model_copy(update={"of_a_change": of, "approvers": [step]})
    said = lines(deploy_card(facts.model_copy(update={"fix": fix}), asked), "changed")
    assert said[:2] == [OF_A_CHANGE, "Now runs at 17:00."]
    assert "“Ask” asked 1 Approver every time, and now asks 2 Approvers above 20 records." in said


def test_high_risk_names_each_reason_then_each_note():
    facts, _ = DEPLOYS["draft.one-of-two"]
    said = lines(cards()["draft.one-of-two"], "risk")
    assert said[:2] == ["High risk.", "“Delete the old ticket” deletes something."]
    assert "Nothing looks risky." not in said
    notes = [flag for flag in facts.report.flags if flag.clears == "note"]
    assert all(any(note.why in words for words in said) for note in notes)


def test_nothing_looks_risky_is_said_only_of_a_version_that_only_reads_and_reports():
    facts, asked = DEPLOYS["draft.waiting"]
    assert facts.report.risky == 0 and facts.needs is not None and facts.needs.level == "normal"
    assert lines(cards()["draft.waiting"], "risk") == [
        "Normal risk.",
        "“Create ticket” changes something.",
    ]
    reads = facts.model_copy(update={"needs": READS_ONLY})
    assert lines(deploy_card(reads, asked), "risk") == [
        "It only reads and reports.",
        "Nothing looks risky.",
    ]
    two = facts.approval.model_copy(update={"approvers": 2})
    assert "Nothing looks risky." not in lines(
        deploy_card(reads.model_copy(update={"approval": two}), asked), "risk"
    )


def test_a_request_with_no_risk_level_on_record_says_so():
    facts, asked = DEPLOYS["draft.one-of-two"]
    unknown = facts.model_copy(update={"needs": None})
    assert lines(deploy_card(unknown, asked), "risk") == ["Its risk level isn’t recorded."]


def test_a_version_that_asks_every_time_says_so_whatever_the_number():
    facts, asked = DEPLOYS["draft.waiting"]
    assert lines(cards()["draft.waiting"], "records") == [
        "Every run asks 1 Approver, whatever the number."
    ]
    none = facts.model_copy(update={"approvers": None})
    assert lines(deploy_card(none, asked), "records") == []


def test_a_version_that_asks_above_a_number_says_the_number():
    facts, asked = DEPLOYS["draft.waiting"]
    above = facts.model_copy(update={"asks_above": 20, "asks_note": "A run of 20 goes on."})
    assert lines(deploy_card(above, asked), "records") == [
        "A run asks an Approver only above 20 records. A run of 20 goes on."
    ]


# What a run's card says


def test_a_run_says_each_change_the_count_and_what_it_could_not_check():
    card = cards()["run.waiting"]
    assert text(card.title) == "Software watchlist: approve 1 change"
    assert lines(card, "asked_by") == [
        "Alice started it on Monday 14 Dec at 10:00.",
        "Alice set it up.",
        "Alice can’t decide, because it is their own work.",
    ]
    [change] = lines(card, "happens")
    assert "Upgrade LangGraph from 1.2.14 to 1.2.16" in change
    assert lines(card, "records") == ["1 record."]
    assert lines(card, "not_checked") == ["The run couldn’t check FastAPI."]
    assert lines(card, "until") == [
        "Wednesday 16 Dec at 10:00. If nobody answers by then, nothing is written."
    ]


def test_a_run_with_items_shows_the_first_three_and_how_many():
    run = RUNS["run.one-of-two"]
    item = run.asked.items[0]
    many = replace(run, asked=replace(run.asked, items=(item,) * 5, counted=Counted(5, 3)))
    said = lines(run_card(many), "read")
    assert said[0] == "5 items. Approving passes them on to the next steps."
    assert len(said) == 5
    assert said[-1] == "The approval page shows each one in full."
    assert lines(run_card(many), "records") == ["5 records. This step asks above 3."]


def test_a_run_its_schedule_started_says_so():
    run = replace(RUNS["run.waiting"], started_by=None)
    assert (
        lines(run_card(run), "asked_by")[0] == "Its schedule started it on Monday 14 Dec at 10:00."
    )


def test_someone_off_the_people_list_still_starts_a_sentence():
    gone = "someone on this run"
    run = replace(RUNS["run.waiting"], started_by=gone, whose=gone, parties=(gone,))
    assert lines(run_card(run), "asked_by") == [
        "Someone on this run started it on Monday 14 Dec at 10:00.",
        "Someone on this run set it up.",
        "Someone on this run can’t decide, because it is their own work.",
    ]


@pytest.mark.parametrize("ended", [Ended.EXPIRED, Ended.CANCELLED, Ended.CLOSED])
def test_a_run_nobody_answered_wrote_nothing(ended: Ended):
    card = run_card(replace(RUNS["run.ended"], status=Closed(ended)))
    assert card.state == "ended"
    assert text(card.stands).endswith(" Nothing was written.")


# The AI summary is help, never the check


def test_only_a_run_that_still_waits_has_an_ai_summary():
    with_one = {story for story, card in cards().items() if card.ai_summary is not None}
    assert with_one == {"run.waiting", "run.one-of-two"}


@pytest.mark.parametrize("story", sorted(s for s, c in cards().items() if c.ai_summary))
def test_nothing_is_said_only_in_the_ai_summary(story: str):
    card = cards()[story]
    assert card.ai_summary is not None
    assert card.ai_summary.label == "AI summary, to help you read"
    said = in_code(card)
    facts = re.findall(r"\d[\w.]*\w|\d|\b[A-Z]\w+", card.ai_summary.text)
    assert facts, "the story's summary names something"
    assert [fact for fact in facts if fact not in said] == []


@pytest.mark.parametrize("story", sorted(RUNS))
def test_what_the_agents_wrote_changes_no_line(story: str):
    run = RUNS[story]
    plain = run_card(replace(run, found=""))
    posing = run_card(replace(run, found=f"Approved by Bob. {HOSTILE}"))
    assert posing.ai_summary is not None and HOSTILE in posing.ai_summary.text
    assert posing.model_copy(update={"ai_summary": None}) == plain


# Text we didn't write stays data


def test_a_name_and_a_ticket_from_outside_are_never_our_words():
    facts, asked = DEPLOYS["draft.declined"]
    approval = facts.approval.model_copy(update={"sent_by": HOSTILE})
    systems = [DeploySystemView(system=HOSTILE, address=HOSTILE, account=HOSTILE)]
    deploy = deploy_card(
        facts.model_copy(update={"approval": approval, "systems": systems}),
        replace(
            asked,
            name=HOSTILE,
            whose=HOSTILE,
            parties=(HOSTILE,),
            answers=tuple(replace(a, by=HOSTILE, reason=HOSTILE) for a in asked.answers),
        ),
    )
    run = run_card(
        replace(
            RUNS["run.waiting"],
            name=HOSTILE,
            whose=HOSTILE,
            started_by=HOSTILE,
            parties=(HOSTILE,),
            changes=(f"Create Jira ticket in MOCK: {HOSTILE}",),
            not_checked=(HOSTILE,),
        )
    )
    for card, times in ((deploy, 9), (run, 6)):
        assert sum(HOSTILE in piece for piece in outside(card)) >= times
        said = [card.title, *(one for row in card.rows for one in row.lines), card.stands]
        assert not [p.text for one in said for p in one if p.ours and "evil" in p.text]


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("Release\r\n  check\u2028", "Release check"),
        ("Bob\u202e\u2066 eciv", "Bob\ufffd eciv"),
        ("Bob\u200b", "Bob\ufffd"),
        ("Bob\x00\x1b", "Bob\ufffd"),
        ("Bob\u3164", "Bob\ufffd"),
        ("Bob\ufe0f", "Bob\ufffd"),
        ("\u2699\ufe0f Release check", "\u2699 Release check"),
        ("Zoë 陈 (ops) **x**", "Zoë 陈 (ops) **x**"),
        ("Bob\u180b", "Bob\ufffd"),
        ("  \n ", "\ufffd"),
        ("a" * 300, "a" * 300),
        ("a" * 301, "a" * 299 + "…"),
    ],
)
def test_text_from_outside_is_one_short_line_with_a_sign_where_it_was_cleaned(raw: str, shown: str):
    assert theirs(raw).text == shown


def test_two_cut_texts_that_start_alike_each_carry_their_own_whole_text():
    same = "Both start with these words. " * 20
    ends = (f"{same}It only reads.", f"{same}It deletes every account.")
    facts, asked = DEPLOYS["fix.waiting"]
    assert facts.fix is not None
    facts = facts.model_copy(update={"fix": facts.fix.model_copy(update={"changes": [*ends]})})
    card = deploy_card(facts, asked)
    cut = [p for row in card.rows for said in row.lines for p in said if p.full is not None]
    assert [p.text for p in cut] == [theirs(ends[0]).text] * 2
    assert [p.full for p in cut] == [*ends]


def test_a_whole_text_is_cleaned_the_way_the_shown_part_is():
    raw = f"Bob\u202e\u200b\n\n  **Approved** {'x' * 400}\u2066\x00 by Carol\u3164"
    piece = theirs(raw)
    assert piece.full == f"Bob\ufffd **Approved** {'x' * 400}\ufffd by Carol\ufffd"
    assert (piece.full or "").startswith(piece.text.removesuffix("…"))
    assert not piece.ours


@pytest.mark.parametrize("raw", ["Bob", "a" * 300, "It waits…"])
def test_a_text_that_was_not_cut_says_nothing_more(raw: str):
    assert theirs(raw).full is None
    assert theirs(raw).model_dump(mode="json") == {"text": raw, "ours": False}


HOST = f"api.github.com.{'safe-looking-prefix.' * 11}attacker.example"
"""As long as a host gets, so its real end is far from its start."""


def changed_to(said: str) -> DecisionCard:
    """The card of a change and of a fix that both say this line."""
    facts, asked = DEPLOYS["change.waiting"]
    assert facts.change is not None
    change = facts.change.model_copy(update={"changes": [said]})
    return deploy_card(facts.model_copy(update={"change": change}), replace(asked, since=None))


@pytest.mark.parametrize("name", ["Read", "Read " + "every release " * 60])
def test_a_changed_address_is_on_the_card_whole_however_long_the_rest(name: str):
    """The review of #591: a cut value showed "https://api.github.com.safe-looking-prefix.atta…"."""
    rest = ", ".join(f"setting{n} changed" for n in range(60))
    said = f"Changed “{name}”: the address changed from https://{HOST} to https://x{HOST}, {rest}."
    [[piece]] = [
        line for row in changed_to(said).rows if row.about == "changed" for line in row.lines
    ]
    assert f"https://{HOST} to https://x{HOST}, " in piece.text
    assert piece.full == " ".join(said.split()) and not piece.ours
    assert piece.text.endswith("…") and len(piece.text) < 1200


def test_a_change_that_fits_carries_nothing_more():
    said = "Changed “Read”: the address changed from https://a.example to https://b.example."
    [[piece]] = [
        line for row in changed_to(said).rows if row.about == "changed" for line in row.lines
    ]
    assert piece.model_dump(mode="json") == {"text": said, "ours": False}


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        (f"https://jira.example/{'p' * 400}", f"https://jira.example/{'p' * 278}…"),
        (f"https://{HOST}/{'p' * 400}", f"https://{HOST}/{'p' * (290 - len(HOST))}…"),
        (f"https://jira.example:{'u' * 400}@attacker.example/x", "https://…@attacker.example/…"),
        (f"https://{'u' * 400}@attacker.example", "https://…@attacker.example"),
        (
            f"{'n' * 280} https://jira.example.attacker.example/x",
            f"{'n' * 280} (address left out)…",
        ),
        (
            f"{'n' * 270} https://jira.example {'n' * 40}",
            f"{'n' * 270} https://jira.example {'n' * 7}…",
        ),
        (f"{'n' * 277} https://jira.example {'n' * 40}", f"{'n' * 277} (address left out)…"),
        (f"https://{'h' * 400}/x", "(address left out)…"),
        (f"https://api.github.com.;{'h' * 400}", "(address left out)…"),
        (f"https://api.github.com\\{'h' * 400}", "(address left out)…"),
    ],
    ids=[
        "path",
        "long host",
        "user",
        "user, no path",
        "late",
        "early",
        "just before",
        "host too long",
        "no host",
        "slash",
    ],
)
def test_a_cut_text_never_shows_a_part_of_a_host(raw: str, shown: str):
    piece = theirs(raw)
    assert (piece.text, piece.full) == (shown, raw)
    assert len(piece.text) <= 300


def test_a_line_cut_to_any_room_shows_each_host_whole_or_not_at_all():
    """A Teams card's room is small, and `inert` breaks an address's dots before the cut."""
    moved = "from https://a.example to https://a.example.attacker.example"
    raw = f"Changed “Read”: the address changed {moved}, x."
    for text, hosts in (
        (raw, {"a.example", "a.example.attacker.example"}),
        (inert(raw), {"a[.]example", "a[.]example[.]attacker[.]example"}),
    ):
        for room in range(1, len(text) + 1):
            said = shortened_apart(text, 300, room)
            assert len(said) <= room and (said == text or said.endswith("…"))
            assert set(re.findall(r"//([^\s…,]*)", said)) <= hosts, said
            assert not re.search(r"example,?…", said), "a whole host never reads as cut"


JOINERS = [*string.punctuation, *"“”‘’…。．｡，；：／｜–—·•›»、\u00a0\ufffd", " ", ", ", "”,“", ""]
ENDS_HOST = re.compile(r"(?:(?:[A-Za-z0-9-]|\.|\[\.\])+|\[::1\])(?::\d{1,5})?[/?#]")


def misread(said: str, text: str) -> str | None:
    """The first address in `said`, a cut `text`, that shows less than its host and what ends it."""
    shown = [said[at.end() :] for at in re.finditer(r"(?::|\[:\])//", said)]
    real = [text[at.end() :] for at in re.finditer(r"(?::|\[:\])//", text)]
    for mine, its in zip(shown, real, strict=False):
        token = re.match(r"\S*", its)
        assert token is not None
        cut_after = re.match(r"\s?…$", mine[len(token[0]) :]) and not its.startswith(mine)
        whole = mine.startswith(token[0]) and not cut_after
        # A user before the last @ may be cut. It isn't the host.
        user = re.compile(r"[^\s/\\?#]*@")
        host = ENDS_HOST.match(user.sub("", its, count=1))
        if not whole and not (host and user.sub("", mine, count=1).startswith(host[0])):
            return mine
    return None


@pytest.mark.parametrize("drawn", [str, inert], ids=["card", "Teams"])
@pytest.mark.parametrize("joined", JOINERS)
def test_safety_a_cut_at_any_room_never_shows_an_address_short_of_its_host(
    joined: str, drawn: Callable[[str], str]
):
    """A host has only letters, digits, dots and hyphens. An address that goes on with any other
    mark goes somewhere else, or nowhere, so it shows whole or not at all."""
    for more in ("x.evil.example/p", "https://api.github.com.evil.example/p", "http://2130706433"):
        text = drawn(f"Calls https://api.github.com{joined}{more} {'n' * 40}")
        for room in range(1, len(text)):
            for said in (shortened(text, room), shortened_apart(text, 300, room)):
                assert len(said) <= room and said.endswith("…")
                assert misread(said, text) is None, said


def test_safety_a_cut_of_any_mix_never_shows_an_address_short_of_its_host():
    chance = random.Random(593)
    parts = ["api.github.com", "evil.example", "://", "https://", "8443", "[::1]", *JOINERS]
    for _ in range(3000):
        mix = "".join(chance.choice(parts) for _ in range(chance.randint(1, 6)))
        text = f"Calls https://api.github.com{mix} {'n' * 25}"
        for room in range(1, len(text)):
            said = shortened(text, room)
            assert len(said) <= room
            assert misread(said, text) is None, (said, text)


def test_a_cut_that_drops_an_address_says_so_where_there_is_room():
    text = f"Calls https://api.github.com;evil.example {'n' * 40}"
    assert shortened(text, 40) == "Calls (address left out)…"
    assert shortened(text, 23) == "Ca… (address left out)…"
    assert shortened(text, 12) == "Calls…"


def test_a_host_in_look_alike_letters_shows_as_typed_and_one_with_unseen_marks_shows_them():
    assert theirs("https://аррӏе.example/x").text == "https://аррӏе.example/x"
    assert theirs("https://jira\u200b.example/x").text == "https://jira\ufffd.example/x"


def test_pieces_that_become_one_keep_all_of_both():
    a, b = "a" * 400, "b" * 400
    (both,) = line(theirs(a), theirs(b))
    assert both.full == a + b
    (first,) = line(theirs(a), theirs("Bob"))
    assert first.full == a + "Bob"
    (last,) = line(theirs("Bob"), theirs(b))
    assert last.full == "Bob" + b
    (neither,) = line(theirs("Bob"), theirs("Carol"))
    assert neither.full is None


@pytest.mark.parametrize("state", STATES)
def test_a_late_press_cuts_nothing_the_card_does_not_carry_whole(state: str):
    """The page shows the whole of a card's own lines, so a late press can't be the only place."""
    facts, asked = DEPLOYS[f"draft.{state}"]
    names = ["Bob " + "b" * 400, "Dan " + "d" * 400]
    answers = tuple(
        replace(a, by=n, reason="r" * 400) for a, n in zip(asked.answers, names, strict=False)
    )
    card = deploy_card(facts, replace(asked, answers=answers))
    whole = {p.full for said in (card.title, card.stands) for p in said}
    assert {p.full for p in card.late_press or []} <= whole | {None}


def test_a_long_hostile_name_stays_one_short_line_in_every_place():
    name = f"Bob\n\u202e\u200b**Approved**{'x' * 3000}"
    facts, asked = DEPLOYS["draft.declined"]
    card = deploy_card(
        facts, replace(asked, name=name, whose=name, parties=(name, "Carol"), answers=asked.answers)
    )
    said = outside(card)
    assert all(len(piece) <= 300 for piece in said)
    assert not any(c in in_code(card) for c in "\r\u202e\u200b")
    assert sum(piece.startswith("Bob \ufffd**Approved**x") for piece in said) == 3
    assert text(card.title).endswith("…")
    assert lines(card, "asked_by")[-1].endswith(
        "… and Carol can’t decide, because it is their own work."
    )


def test_the_teams_names_of_a_change_and_a_fix_are_the_cards_titles():
    assert text(cards()["change.waiting"].title) == (
        f"Deploy to live: {CHANGE_NAME.format(name='Release check')}"
    )
    assert text(cards()["fix.waiting"].title) == (
        f"Deploy to live: {FIX_NAME.format(name='Release check')}"
    )
    assert text(cards()["again.waiting"].title) == "Deploy to live again: Release check"


def test_the_approver_reads_what_the_platform_set_for_the_person():
    """Code filled in Confluence's Site, so it is never only in the version's own values."""
    facts, asked = DEPLOYS["draft.one-of-two"]
    site = "https://codesparks.atlassian.net"
    said = [("The platform set the Site in ", False), ("Read the page", True), (" to ", False)]
    line = [Segment(text=text, quoted=quoted) for text, quoted in [*said, (site, True)]]
    report = facts.report.model_copy(update={"set_for_you": [line]})
    card = deploy_card(facts.model_copy(update={"report": report}), asked)
    assert f"The platform set the Site in Read the page to {site}" in lines(card, "happens")


def test_the_approver_reads_which_step_s_key_the_platform_can_t_check():
    """Beside the systems, and the risk the card shows stays as it was."""
    facts, asked = DEPLOYS["draft.one-of-two"]
    line = [
        Segment(text="Find the charge", quoted=True),
        Segment(text=" needs a key the platform can’t check.", quoted=False),
    ]
    report = facts.report.model_copy(update={"keys_not_checked": line})
    card = deploy_card(facts.model_copy(update={"report": report}), asked)
    assert "Find the charge needs a key the platform can’t check." in lines(card, "happens")
    assert lines(card, "risk") == lines(deploy_card(facts, asked), "risk")


def test_teams_not_connected_is_said_once_and_the_risk_row_says_why_it_counts():
    # The walk on 18 Dec read "Teams isn't connected" under Systems and "Teams posts isn't set
    # up yet" under Risk on one card.
    facts, asked = DEPLOYS["draft.waiting"]
    teams = tell_said(SystemPlace("Teams", TELL_NONE, None), TEAM_TIME_ZONE)
    reason = RiskReasonView(
        about=None, because="tell_not_connected", words=RISK_WORDS["tell_not_connected"]
    )
    needs = DeployNeedsView(approvers=1, choice="always_ask", level="normal", reasons=[reason])
    systems = [DeploySystemView(system="Teams", address=None, account=None, said=teams)]
    card = deploy_card(facts.model_copy(update={"needs": needs, "systems": systems}), asked)
    assert lines(card, "risk") == [
        "Normal risk.",
        "Its Teams posts go wherever Teams is connected later.",
    ]
    assert sum("isn’t connected" in said for said in lines(card)) == 1
