"""What an approval request says, worked out once (ADR 0075). Each story is a kind of request in
one state, built by the code that fills a real one."""

import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import ValidationError

from platform_api.builder.changes import CHANGE_NAME, in_short_of
from platform_api.builder.deploy_decision import DeployAsked, deploy_card
from platform_api.builder.drafted_views import (
    DeployApprovalFacts,
    DeploySystemView,
    FixApproversView,
    FixOfAChangeView,
)
from platform_api.builder.fixes import FIX_NAME, IN_SHORT, OF_A_CHANGE
from platform_api.builder.redeploys import SAME_VERSION
from platform_api.builder.sweep import what_moved
from platform_api.contracts.decision_card_stories import DEPLOYS, RUNS, STATES, cards
from platform_api.contracts.drafted_stories import READS_ONLY
from platform_api.decision_card import (
    ROW_ORDER,
    DecisionCard,
    DecisionLine,
    DecisionRow,
    RowAbout,
    line,
    theirs,
)
from platform_api.orchestration.approvals import Closed, DecisionFault, Ended, Invalid
from platform_api.orchestration.dispatch import ApprovalNotice, SetUpNotice
from platform_api.orchestration.run_decision import RunAsked, run_card
from platform_api.orchestration.runs import Counted
from platform_api.orchestration.teams import WHO_CAN_DECIDE, AdaptiveCard, TextRun, approval_card
from platform_api.orchestration.teams import deploy_card as teams_deploy_card
from platform_api.shared import ApprovalId, RunId

KINDS = ("draft", "change", "fix", "again", "run")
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
        said = f"It can’t be approved. {CANT_COUNT[fault]} Ask a maintainer."
        assert text(card.stands) == said
        assert card.late_press is not None
        assert text(card.late_press) == f"{said} Your press changed nothing."
        assert "approved it first" not in in_code(card)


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


def test_a_moved_system_says_when_its_account_is_not_known():
    facts, asked = DEPLOYS["again.waiting"]
    assert facts.again is not None
    [moved] = facts.again.moved
    unknown = moved.model_copy(update={"was_address": None, "was_account": None, "account": None})
    again = facts.again.model_copy(update={"moved": [unknown]})
    said = lines(deploy_card(facts.model_copy(update={"again": again}), asked), "changed")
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
    facts, _ = DEPLOYS["change.waiting"]
    assert facts.change is not None and facts.change.changes
    assert lines(cards()["change.waiting"], "changed") == facts.change.changes

    facts, _ = DEPLOYS["fix.waiting"]
    assert facts.fix is not None and facts.fix.cause is not None
    assert lines(cards()["fix.waiting"], "changed") == [
        "A fix for a run that stopped.",
        f"The cause: {facts.fix.cause}",
        *facts.fix.changes,
    ]

    assert lines(cards()["again.waiting"], "changed") == [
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


# The card has each line today's two Teams cards have

SAID_NOW = {
    "Deploy to live: ": "Deploy to live",
    ", from ": " asked on ",
    ".": ".",
    WHO_CAN_DECIDE: "Any Approver who is not part of this workflow.",
    "Set up by ": " set it up.",
    " wants to make 1 change.": "approve 1 change",
    " wants to carry on.": "approve its next steps",
    "Nothing is written until an Approver approves it.": (
        "Nothing is written until an Approver approves it."
    ),
    "Waiting for an Approver.": "Two different Approvers decide, one after the other.",
    "See all on the approval page, in full, before you decide.": (
        "The approval page shows each one in full."
    ),
}
"""Each sentence of today's cards that is our own, and the words that say it on the card."""


def runs_of(card: AdaptiveCard) -> Iterator[str]:
    for part in card.body:
        for run in getattr(part, "inlines", []):
            assert isinstance(run, TextRun)
            yield run.text


def deploy_notice(facts: DeployApprovalFacts, asked: DeployAsked) -> SetUpNotice:
    """What the Teams card of the same request is drawn from today."""
    summary = "".join(segment.text for segment in facts.report.summary)
    in_short = summary
    if facts.change is not None:
        in_short = in_short_of(facts.change.changes, summary)
    if facts.fix is not None:
        in_short = IN_SHORT
    if facts.again is not None:
        in_short = f"{what_moved([m.system for m in facts.again.moved])} {SAME_VERSION}"
    return SetUpNotice(
        approval_id=ApprovalId(facts.approval_id),
        name=asked.name,
        in_short=in_short,
        sent_by=facts.approval.sent_by,
        link=facts.approval.link,
        open_url="https://portal.example.test",
        not_deciding=asked.parties,
        approvers=facts.approval.approvers,
        approved_first=tuple(facts.approval.approved_by),
    )


def run_notice(run: RunAsked) -> ApprovalNotice:
    return ApprovalNotice(
        run_id=RunId("run_1"),
        approval_id=ApprovalId("apr_1"),
        use_case_name=run.name,
        actions=run.changes,
        link="/approvals/apr_1",
        open_url="https://portal.example.test",
        lines=run.changes,
        steps=run.steps,
        not_deciding=run.parties,
        owner_name=run.whose,
        guards=tuple(f"“{g.block}”: {g.words}" for g in run.asked.guards),
        read=run.asked.item_lines[:3],
        read_count=len(run.asked.items),
        counted="" if run.asked.counted is None else run.asked.counted.why,
    )


SAME_THING = {
    "this run is their own work": "it is their own work",
    "Changes nothing else": "Nothing else",
    "Jira’s address or account changed": "Jira: was https://acme.atlassian.net",
}
"""Today's words for a fact the card says otherwise, and the card's."""


def unsaid(today: AdaptiveCard, card: DecisionCard) -> list[str]:
    """What today's card says that the decision card doesn't."""
    said = in_code(card).lower()
    lost: list[str] = []
    for words in runs_of(today):
        if words in SAID_NOW:
            lost += [] if SAID_NOW[words].lower() in said else [words]
            continue
        whole = re.sub(r"^(• |\d\. )", "", words).replace("[:]", ":").replace("[.]", ".")
        for sentence in re.split(r"(?<=[.!?]) (?=[A-Z])", whole):
            now = re.sub(r"^It (\w)", lambda m: m.group(1).upper(), sentence).rstrip(".")
            for before, after in SAME_THING.items():
                now = now.replace(before, after)
            lost += [] if now.lower() in said else [sentence]
    return lost


@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "run"])
@pytest.mark.parametrize("state", ["waiting", "one-of-two"])
def test_a_deploys_card_has_each_line_todays_teams_card_has(kind: str, state: str):
    facts, asked = DEPLOYS[f"{kind}.{state}"]
    assert unsaid(teams_deploy_card(deploy_notice(facts, asked)), deploy_card(facts, asked)) == []


@pytest.mark.parametrize("state", ["waiting", "one-of-two"])
def test_a_runs_card_has_each_line_todays_teams_card_has(state: str):
    run = RUNS[f"run.{state}"]
    assert unsaid(approval_card(run_notice(run)), run_card(run)) == []


def test_the_teams_names_of_a_change_and_a_fix_are_the_cards_titles():
    assert text(cards()["change.waiting"].title) == (
        f"Deploy to live: {CHANGE_NAME.format(name='Release check')}"
    )
    assert text(cards()["fix.waiting"].title) == (
        f"Deploy to live: {FIX_NAME.format(name='Release check')}"
    )
    assert text(cards()["again.waiting"].title) == "Deploy to live again: Release check"
