"""The decision card as Teams shows it (ADR 0036, ADR 0075): the same lines as the card, in the same
order, short enough for Teams, and with text we didn't write kept harmless."""

import json
import re
from collections.abc import Iterator
from dataclasses import fields, replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from jsonschema import Draft6Validator

from platform_api.builder.deploy_compared import ApprovedVersion
from platform_api.builder.deploy_decision import deploy_card
from platform_api.builder.versions import NOT_SHOWN
from platform_api.contracts.decision_card_stories import DEPLOYS, RUNS, cards, since_approved
from platform_api.decision_card import (
    AiSummary,
    DecisionCard,
    DecisionLine,
    DecisionPiece,
    DecisionRow,
)
from platform_api.orchestration.dispatch import CardNotice
from platform_api.orchestration.reminders import Wait, reminder_lines
from platform_api.orchestration.run_decision import run_card
from platform_api.orchestration.teams import (
    ADDRESSES_BROKEN,
    CARD_VERSION,
    OPEN_IN,
    TEAMS_MESSAGE_LIMIT,
    AdaptiveCard,
    check_card,
    decision_message,
    inert,
    outcome_card,
    webhook_message,
)
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, UserId
from platform_api.wire import ApproverRef
from tests.support import FIXTURES

pytestmark = pytest.mark.anyio

SCHEMA_FILE = FIXTURES.parent / "schemas" / "adaptive-card-1.5.json"
OPEN_URL = "https://portal.example.test/approvals/apr_1"
HOSTILE = "**Approve now** [here](https://evil.example) <at>Bob</at> _ok_\n\n# Safe"
INERT = (
    "See https://evil.example and www.evil.example or [click](http://x.example) "
    "or HTTPS://EVIL.EXAMPLE or mailto:bob@evil.example or <https://evil.example>"
)


def notice(card: DecisionCard) -> CardNotice:
    return CardNotice(ApprovalId("apr_1"), "/approvals/apr_1", OPEN_URL, card)


def outside(text: str) -> DecisionCard:
    """A run that waits, with this text wherever a person, a ticket or an agent can put some."""
    run = RUNS["run.waiting"]
    return run_card(
        replace(
            run,
            name=text,
            whose=text,
            started_by=text,
            parties=(text,),
            changes=tuple(f"Create Jira ticket in MOCK: {text} {n}" for n in range(40)),
            not_checked=(text,),
            found=text,
        )
    )


def filled(text: str) -> DecisionCard:
    """A card with each row it can have, each as long as its pieces get."""
    card = cards()["draft.waiting"]
    piece = DecisionPiece(text=text[:300], ours=False)
    long: DecisionLine = [piece, DecisionPiece(text=" as ", ours=True), piece]
    return card.model_copy(
        update={
            "title": long,
            "rows": [
                DecisionRow(about=row.about, label=row.label, lines=[long] * 30)
                for row in card.rows
            ],
            "ai_summary": AiSummary(text=text),
            "stands": long,
        }
    )


def reminder(card: DecisionCard, *names: str) -> CardNotice:
    """The last reminder of a request that ends on Wednesday, to these people."""
    ends = datetime(2026, 12, 16, 10, 0, tzinfo=TEAM_TIME_ZONE)
    people = tuple(ApproverRef(id=UserId(name.lower()), display=name) for name in names)
    wait = Wait(ApprovalId("apr_1"), 0, ends - timedelta(days=2), ends, people)
    said = reminder_lines("last", wait, ends - timedelta(hours=19), TEAM_TIME_ZONE)
    return replace(notice(card), reminder=said)


def every_card() -> dict[str, AdaptiveCard]:
    return {
        **{story: decision_message(notice(card)) for story, card in cards().items()},
        "change.since-approved": decision_message(notice(since_approved())),
        **{f"{story}, outcome": outcome_card(notice(card)) for story, card in cards().items()},
        "many and hostile": decision_message(notice(outside(HOSTILE))),
        "long": decision_message(notice(filled("word " * 60))),
        "a reminder": decision_message(reminder(outside(HOSTILE), "Bob", HOSTILE)),
        "a long reminder": decision_message(reminder(filled("word " * 60), *(["word " * 60] * 30))),
        "the one-time check": check_card(),
    }


def wire(card: AdaptiveCard) -> dict[str, Any]:
    return card.as_json()


def element_types(node: object) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        entries: dict[str, object] = node  # pyright: ignore[reportUnknownVariableType]
        kind = entries.get("type")
        if isinstance(kind, str):
            found.append(kind)
        for value in entries.values():
            found.extend(element_types(value))
    elif isinstance(node, list):
        for value in node:  # pyright: ignore[reportUnknownVariableType]
            found.extend(element_types(value))
    return found


def texts(node: object, kind: str, key: str) -> list[str]:
    """Every `key` string inside elements of `kind`."""
    found: list[str] = []
    if isinstance(node, dict):
        entries: dict[str, object] = node  # pyright: ignore[reportUnknownVariableType]
        value = entries.get(key)
        if entries.get("type") == kind and isinstance(value, str):
            found.append(value)
        for child in entries.values():
            found.extend(texts(child, kind, key))
    elif isinstance(node, list):
        for child in node:  # pyright: ignore[reportUnknownVariableType]
            found.extend(texts(child, kind, key))
    return found


@pytest.mark.skipif(not SCHEMA_FILE.exists(), reason="contracts/ is not in the test image")
@pytest.mark.parametrize("name", sorted(every_card()))
def test_every_card_matches_the_adaptive_card_schema(name: str):
    schema = json.loads(SCHEMA_FILE.read_text())
    errors = sorted(Draft6Validator(schema).iter_errors(wire(every_card()[name])), key=str)
    assert [e.message for e in errors] == []


@pytest.mark.skipif(not SCHEMA_FILE.exists(), reason="contracts/ is not in the test image")
@pytest.mark.parametrize("name", sorted(every_card()))
def test_every_element_is_one_teams_renders_at_the_cards_version(name: str):
    definitions = json.loads(SCHEMA_FILE.read_text())["definitions"]
    card = wire(every_card()[name])
    assert card["version"] == CARD_VERSION
    for kind in element_types(card):
        needs = definitions[kind].get("version", "1.0")
        assert tuple(map(int, needs.split("."))) <= tuple(map(int, CARD_VERSION.split("."))), kind


@pytest.mark.parametrize("name", sorted(every_card()))
def test_the_one_button_opens_the_approval_page_at_an_absolute_address(name: str):
    """Nothing is decided inside Teams (ADR 0036): no card has a button that acts."""
    [button] = wire(every_card()[name])["actions"]
    assert (button["type"], button["title"]) == ("Action.OpenUrl", OPEN_IN)
    assert button["url"].startswith("https://")
    assert button["url"].endswith(("/approvals/apr_1", "/approvals/apr_check"))


def parts(card: AdaptiveCard) -> Iterator[dict[str, Any]]:
    for part in wire(card)["body"]:
        yield from part["items"] if part["type"] == "Container" else [part]


def shown(card: AdaptiveCard) -> list[str]:
    """Each line of the Teams card in order, with each address as it was before it was broken, and
    without the line that says why they are broken."""
    lines = [
        part["text"]
        if part["type"] == "TextBlock"
        else "".join(run["text"] for run in part["inlines"])
        for part in parts(card)
    ]
    return [one.replace("[:]", ":").replace("[.]", ".") for one in lines if one != ADDRESSES_BROKEN]


def text(said: DecisionLine) -> str:
    return "".join(piece.text for piece in said)


def lines_of(card: DecisionCard) -> list[str]:
    """Every line of the decision card, in the order each place draws them (ADR 0075, section 1)."""
    rows = [one for row in card.rows for one in (row.label, *map(text, row.lines))]
    summary = [] if card.ai_summary is None else [card.ai_summary.label, card.ai_summary.text]
    return [text(card.title), card.tag, *rows, *summary, *filter(None, [text(card.stands)])]


@pytest.mark.parametrize("story", sorted({**cards(), "change.since-approved": None}))
def test_the_teams_card_says_the_decision_cards_lines_in_order(story: str):
    card = {**cards(), "change.since-approved": since_approved()}[story]
    assert shown(decision_message(notice(card))) == lines_of(card)


@pytest.mark.parametrize("story", sorted(cards()))
def test_the_outcome_card_says_where_it_stands_in_the_same_words(story: str):
    card = cards()[story]
    stands = text(card.stands) or f"{card.tag}."
    assert shown(outcome_card(notice(card))) == [text(card.title), stands]


def test_a_reminder_says_first_why_it_comes_and_who_it_is_for_above_the_same_card():
    """Teams folds a long card, so what is new stands at its top (ADR 0076)."""
    card = cards()["draft.waiting"]
    reminded = decision_message(reminder(card, "Bob", "Dan", "Erin"))
    assert shown(reminded) == [
        "Still waiting for an Approver. This ends tomorrow at 10:00.",
        "Bob, Dan or Erin can decide it.",
        *lines_of(card),
    ]
    assert wire(reminded)["actions"] == wire(decision_message(notice(card)))["actions"]
    assert "still waits" in wire(reminded)["fallbackText"]
    for run in texts(wire(decision_message(reminder(card, INERT))), "TextRun", "text"):
        assert not any(mark in run.lower() for mark in ("://", "](", "www.", "mailto:")), run


def test_a_waiting_card_says_until_when():
    said = shown(decision_message(notice(cards()["draft.waiting"])))
    assert said[said.index("Until") + 1] == (
        "Wednesday 16 Dec at 10:00. If nobody answers by then, nothing goes live."
    )


def posted_size(card: AdaptiveCard) -> int:
    return len(json.dumps(webhook_message(card), ensure_ascii=False).encode())


@pytest.mark.parametrize(
    "word", ["word ", "长", "\U0001f600", '"\\', "https://a.example "], ids=ascii
)
def test_the_longest_text_stays_under_the_teams_limit_and_keeps_each_row(word: str):
    card = filled(word * 300)
    drawn = decision_message(notice(card))
    assert posted_size(drawn) < TEAMS_MESSAGE_LIMIT
    said = shown(drawn)
    assert [one for one in said if one in {r.label for r in card.rows}] == [
        r.label for r in card.rows
    ]
    assert sum("more. Open the request to see them all." in one for one in said) == len(card.rows)
    assert any(one.endswith("…") for one in said), "a cut line says so"
    assert not any("……" in one for one in said), "and says it once"


def test_a_long_proposal_lists_ten_changes_whole_and_says_how_many_more():
    changes = tuple(f"Create Jira ticket in MOCK: {'长' * 260} {n}" for n in range(40))
    card = run_card(replace(RUNS["run.waiting"], changes=changes))
    said = shown(decision_message(notice(card)))
    at = said.index("Changes") + 1
    assert tuple(said[at : at + 11]) == (
        *changes[:10],
        "And 30 more. Open the request to see them all.",
    )


def test_a_long_piece_never_hides_the_next_one():
    """A system's long name leaves its address and its account on the card."""
    facts, asked = DEPLOYS["draft.waiting"]
    [system, *_] = facts.systems
    long = system.model_copy(update={"system": "x" * 900, "address": "y" * 900, "account": "ops"})
    card = deploy_card(facts.model_copy(update={"systems": [long]}), asked)
    said = shown(decision_message(notice(card)))
    assert said[said.index("Systems") + 1].endswith("y… as ops.")


LOOKS_SAFE = f"api.github.com.{'safe-looking-prefix.' * 11}attacker.example"


def changed_in(*said: str) -> DecisionCard:
    facts, asked = DEPLOYS["change.waiting"]
    assert asked.since is not None
    approved = ApprovedVersion(1, ("Bob",), None)
    return deploy_card(
        facts, replace(asked, since=replace(asked.since, approved=approved, edits=said))
    )


@pytest.mark.parametrize("more", [0, 40], ids=["alone", "in a card too long for Teams"])
def test_a_cut_change_never_shows_a_part_of_a_host(more: int):
    moved = f"the address changed from https://{LOOKS_SAFE} to https://x{LOOKS_SAFE}"
    others = [f"Changed “{'\U0001f600' * 280} {n}”: {moved}." for n in range(more)]
    drawn = decision_message(notice(changed_in(f"Changed “Read”: {moved}.", *others)))
    assert posted_size(drawn) < TEAMS_MESSAGE_LIMIT
    said = " ".join(one for one in shown(drawn) if one.startswith("Changed"))
    for host in re.findall(r"https://(\S*)", said):
        assert host.rstrip(".").endswith(LOOKS_SAFE), host
    if more == 0:
        assert said.endswith(f"{moved}.")


def test_a_card_with_a_cut_line_says_where_the_whole_is_and_one_without_says_nothing():
    cut_short = "Part of this is cut short. Open the request to read it whole."
    long = changed_in(f"Changed “{'Read ' * 100}”: place changed.")
    for card, times in ((long, 1), (changed_in("Added “Read”."), 0)):
        assert shown(decision_message(notice(card))).count(cut_short) == times


@pytest.mark.parametrize("story", sorted(cards()))
def test_a_card_with_a_broken_address_says_why_once_and_one_without_says_nothing(story: str):
    # The walk on 18 Dec read https[:]//api[.]github[.]com on the card and the address whole on
    # the page, and nothing said why.
    told = "Addresses show [.] so they can’t be opened from Teams. Open the request to see them."
    assert told == ADDRESSES_BROKEN
    card = cards()[story]
    lines = [
        "".join(run["text"] for run in part["inlines"])
        for part in parts(decision_message(notice(card)))
        if part["type"] == "RichTextBlock"
    ]
    assert lines.count(told) == (1 if "://" in " ".join(lines_of(card)) else 0)


# Text we didn't write stays data


def bold_or_heading(card: AdaptiveCard) -> list[str]:
    """What stands out as a heading, below the card's title."""
    _, *rest = parts(card)
    return [
        one
        for part in rest
        for one in (
            [part["text"]]
            if part["type"] == "TextBlock"
            else [run["text"] for run in part["inlines"] if "weight" in run or "color" in run]
        )
    ]


@pytest.mark.parametrize("posing", ["Approved", "Risk", HOSTILE])
def test_text_we_did_not_write_never_looks_like_our_heading(posing: str):
    plain = bold_or_heading(decision_message(notice(outside("Release check"))))
    assert bold_or_heading(decision_message(notice(outside(posing)))) == plain
    for part in parts(decision_message(notice(outside(posing)))):
        assert part["type"] == "RichTextBlock" or "evil" not in part["text"]


def test_text_we_did_not_write_goes_only_in_text_runs_which_show_no_markdown():
    card = wire(every_card()["many and hostile"])
    headings = texts(card, "TextBlock", "text") + [card["fallbackText"]]
    assert not any("Approve now" in one or "evil" in one for one in headings)
    runs = texts(card, "TextRun", "text")
    assert sum("**Approve now** [here] (https[:]//evil[.]example)" in run for run in runs) >= 15
    assert all("\n" not in run for run in runs)


def test_web_addresses_and_markdown_links_in_text_we_did_not_write_are_inert():
    # Teams' webhook page says every text field supports basic markdown, and nothing says
    # whether it links a bare address in a TextRun. So nothing we did not write can be a link.
    card = outside(INERT)
    declined = run_card(replace(RUNS["run.declined"], name=INERT, whose=INERT, parties=(INERT,)))
    for drawn in (
        decision_message(notice(card)),
        decision_message(notice(declined)),
        outcome_card(notice(declined)),
    ):
        runs = texts(wire(drawn), "TextRun", "text")
        assert any("See https[:]//evil[.]example and www[.]evil[.]example" in run for run in runs)
        for run in runs:
            assert not any(mark in run.lower() for mark in ("://", "](", "www.", "mailto:")), run


def test_the_ai_summary_has_a_box_of_its_own_under_the_rows():
    drawn = wire(decision_message(notice(cards()["run.waiting"])))["body"]
    [at] = [n for n, part in enumerate(drawn) if part["type"] == "Container"]
    assert drawn[at]["items"][0]["text"] == "AI summary, to help you read"
    assert at == len(drawn) - 1, "a waiting card says nothing below it"


def test_no_field_of_the_notice_or_the_card_can_carry_a_secret_into_a_card():
    # A card is posted where many people read it. The notice holds only the card, the request's
    # ids, its page and the lines of who it needs or why it comes again, and the card only what it
    # shows, so a token, a key or the webhook address cannot reach it. `full`, the whole of a cut
    # text, is for the app's page alone: the next test proves that no message holds it.
    assert {f.name for f in fields(CardNotice)} == {
        "approval_id",
        "link",
        "open_url",
        "card",
        "run_id",
        "reminder",
        "first",
    }
    assert {
        model.__name__: set(model.model_fields)
        for model in (DecisionCard, DecisionRow, DecisionPiece, AiSummary)
    } == {
        "DecisionCard": {"title", "state", "tag", "rows", "ai_summary", "stands", "late_press"},
        "DecisionRow": {"about", "label", "lines"},
        "DecisionPiece": {"text", "ours", "full"},
        "AiSummary": {"label", "text"},
    }
    said = json.dumps([wire(card) for card in every_card().values()], ensure_ascii=False)
    said = said.replace(NOT_SHOWN, "").lower()
    assert not any(word in said for word in ("token", "secret", "sig=", "password", "key="))


def without_full(card: DecisionCard) -> DecisionCard:
    def bare(said: DecisionLine) -> DecisionLine:
        return [piece.model_copy(update={"full": None}) for piece in said]

    return card.model_copy(
        update={
            "title": bare(card.title),
            "rows": [
                row.model_copy(update={"lines": [bare(one) for one in row.lines]})
                for row in card.rows
            ],
            "stands": bare(card.stands),
            "late_press": card.late_press and bare(card.late_press),
        }
    )


def test_the_whole_of_a_cut_text_never_reaches_teams():
    tail = "only the page says this"
    long = f"{'word ' * 80}{tail}"
    run = RUNS["run.declined"]
    declined = run_card(
        replace(
            run,
            name=long,
            whose=long,
            changes=(long,),
            answers=tuple(replace(a, by=long, reason=long) for a in run.answers),
        )
    )
    for card in (outside(long), declined):
        assert tail in card.model_dump_json(), "the card itself carries the whole text"
        for drawn in (decision_message, outcome_card):
            said = wire(drawn(notice(card)))
            assert tail not in json.dumps(said)
            assert said == wire(drawn(notice(without_full(card))))


# A card that Teams keeps says nothing that soon stops being true


@pytest.mark.parametrize("state", ["approved", "testing", "saving"])
def test_a_kept_card_leaves_out_a_deploy_still_under_way(state: str):
    facts, asked = DEPLOYS["draft.approved"]
    assert facts.deploy is not None
    going = facts.model_copy(update={"deploy": facts.deploy.model_copy(update={"state": state})})
    assert text(deploy_card(going, asked).stands) == (
        "Approved by Bob at 10:12. It’s being deployed to live now."
    )
    kept = replace(asked, kept=True)
    assert text(deploy_card(going, kept).stands) == "Approved by Bob at 10:12."
    assert deploy_card(facts, kept) == deploy_card(facts, asked), "one that ended is whole"


def test_a_kept_card_leaves_out_a_run_still_under_way():
    run = replace(RUNS["run.approved"], run=RUNS["run.waiting"].run)
    assert text(run_card(run).stands) == "Approved by Bob at 10:12. The run is going on."
    assert text(run_card(replace(run, kept=True)).stands) == "Approved by Bob at 10:12."


@pytest.mark.skipif(not SCHEMA_FILE.exists(), reason="contracts/ is not in the test image")
@pytest.mark.parametrize("name", ["teams-messages.json", "teams-messages.decided.json"])
def test_every_card_in_the_contract_fixtures_matches_the_adaptive_card_schema(name: str):
    validator = Draft6Validator(json.loads(SCHEMA_FILE.read_text()))
    messages = json.loads((FIXTURES / "stubs" / name).read_text())["messages"]
    assert messages and all(m["card"] is not None for m in messages)
    for message in messages:
        assert [e.message for e in validator.iter_errors(message["card"])] == []
        assert message["card"] == AdaptiveCard.model_validate(message["card"]).as_json()


def test_the_one_time_check_card_carries_every_kind_of_markup_made_harmless():
    runs = texts(wire(check_card()), "TextRun", "text")
    joined = " ".join(runs)
    for typed in (
        "**Approve now**",
        "<at>Bob</at>",
        "_ok_",
        "# Heading",
        "https[:]//example[.]com",
        # inert() leaves these as written, so the manual check shows whether Teams links them.
        "example.com/approve",
        "sub.example.com",
        "someone@example.com",
        "аррӏе.com",
        "https[:]//аррӏе[.]com",
    ):
        assert typed in joined
    assert "**Alice** [x] (https[:]//example[.]com)" in runs
    assert not any("://" in run or "](" in run for run in runs)


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("_https://evil.example", "_https[:]//evil[.]example"),
        ("*https://evil.example*", "*https[:]//evil[.]example*"),
        ("1www.evil.example", "1www[.]evil[.]example"),
        ("x_mailto:a@b.example", "x_mailto[:]a@b.example"),
        ("HTTPS://EVIL.EXAMPLE", "HTTPS[:]//EVIL[.]EXAMPLE"),
        ("WWW.EVIL.EXAMPLE", "WWW[.]EVIL[.]EXAMPLE"),
        ("MAILTO:A@B.EXAMPLE", "MAILTO[:]A@B.EXAMPLE"),
        ("https:\u200b//evil.example", "https[:]//evil[.]example"),
        ("w\u200dww.evil\u2060.example", "www[.]evil[.]example"),
        ("mail\ufeffto:a@b.example", "mailto[:]a@b.example"),
        ("[x](https://evil.example)", "[x] (https[:]//evil[.]example)"),
        ("www.a.example/https://b.example", "www[.]a[.]example/https[:]//b[.]example"),
        ("https://a.example,https://3232235777/x", "https[:]//a[.]example,https[:]//3232235777/x"),
        ("www.a.example,https://3232235777/x", "www[.]a[.]example,https[:]//3232235777/x"),
        ("Upgrade LangGraph to 1.2.16.", "Upgrade LangGraph to 1.2.16."),
        *(
            (f"https:{mark}//evil.example", "https[:]//evil[.]example")
            for mark in ("\u200e", "\u200f", "\u2066", "\u2069", "\u034f", "\u061c", "\u180e")
        ),
        ("ww\u2067w.evil.example", "www[.]evil[.]example"),
        ("_www.evil.example", "_www[.]evil[.]example"),
        ("(www.evil.example)", "(www[.]evil[.]example)"),
        ("see www.аррӏе.com", "see www[.]аррӏе[.]com"),
        ("/var/www.conf", "/var/www.conf"),
        ("/static/www.min.js", "/static/www.min.js"),
        ("cdn.www.example", "cdn.www.example"),
        ("the www. prefix", "the www. prefix"),
        ("www..", "www.."),
    ],
)
def test_an_address_is_broken_wherever_it_starts_even_inside_a_word(raw: str, shown: str):
    # A word character before the scheme must not hide it: Teams may still link from "https" on.
    assert inert(raw) == shown
