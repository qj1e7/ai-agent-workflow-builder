"""The decision card as Teams shows it (ADR 0036, ADR 0075): the same lines as the card, in the same
order, short enough for Teams, and with text we didn't write kept harmless."""

import json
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
    ALSO,
    APP_NAME,
    ASKS,
    CARD_VERSION,
    OPEN_IN,
    TEAMS_MESSAGE_LIMIT,
    AdaptiveCard,
    check_card,
    decision_message,
    inert,
    on_the_card,
    outcome_card,
    webhook_message,
    words_only,
)
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, UserId
from platform_api.wire import ApproverRef
from tests.support import FIXTURES

pytestmark = pytest.mark.anyio

SCHEMA_FILE = FIXTURES.parent / "schemas" / "adaptive-card-1.5.json"
OPEN_URL = "https://portal.example.test/approvals/apr_1"
HOSTILE = "**Approve now** [here](https://evil.example) <at>Bob</at> _ok_\n\n# Safe"
ON_THE_PAGE = "(address on the request page)"
ON_THE_RUN = "(address on the run page)"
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


TEAMS_ONLY = {"roundedCorners"}
"""What Teams adds to the Adaptive Card schema. Another host leaves it out and draws the card."""


def without_teams_only(node: Any) -> Any:
    if isinstance(node, dict):
        entries: dict[str, Any] = node  # pyright: ignore[reportUnknownVariableType]
        return {k: without_teams_only(v) for k, v in entries.items() if k not in TEAMS_ONLY}
    if isinstance(node, list):
        return [without_teams_only(v) for v in node]  # pyright: ignore[reportUnknownVariableType]
    return node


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
    card = without_teams_only(wire(every_card()[name]))
    errors = sorted(Draft6Validator(schema).iter_errors(card), key=str)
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
    assert (button["type"], button["title"], button["style"]) == (
        "Action.OpenUrl",
        OPEN_IN,
        "positive",
    )
    assert button["url"].startswith("https://")
    assert button["url"].endswith(("/approvals/apr_1", "/approvals/apr_check"))


STYLE_OF: dict[str, str] = {
    "waiting": "warning",
    "approved": "good",
    "declined": "attention",
    "ended": "emphasis",
    "invalid": "attention",
}
"""Amber while it waits, green once approved, red once declined or unusable, grey once ended."""


@pytest.mark.parametrize("story", sorted(cards()))
def test_the_card_opens_on_a_header_that_says_where_it_stands_in_its_colour(story: str):
    card = cards()[story]
    for drawn in (decision_message(notice(card)), outcome_card(notice(card))):
        header, title, *_ = wire(drawn)["body"]
        named, standing = header["columns"]
        assert [part["text"] for part in named["items"]] == [APP_NAME, ASKS]
        [label] = standing["items"]
        assert (label["style"], label["roundedCorners"]) == (STYLE_OF[card.state], True)
        assert label["items"][0]["text"] == card.tag
        assert "".join(run["text"] for run in title["inlines"]) == text(card.title)
        assert {run.get("size") for run in title["inlines"]} == {"large"}


def test_a_reminder_keeps_why_it_comes_above_the_header():
    reminded = wire(decision_message(reminder(cards()["draft.waiting"], "Bob")))["body"]
    assert [part["type"] for part in reminded[:3]] == [
        "RichTextBlock",
        "RichTextBlock",
        "ColumnSet",
    ]


def flat(part: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """A part's lines in reading order: a box's items, and a row's columns from the left."""
    match part["type"]:
        case "Container":
            for item in part["items"]:
                yield from flat(item)
        case "ColumnSet":
            for column in part["columns"]:
                for item in column["items"]:
                    yield from flat(item)
        case _:
            yield part


def parts(card: AdaptiveCard) -> Iterator[dict[str, Any]]:
    for part in wire(card)["body"]:
        yield from flat(part)


def shown(card: AdaptiveCard) -> list[str]:
    """Each line of the Teams card in order."""
    return [
        part["text"]
        if part["type"] == "TextBlock"
        else "".join(run["text"] for run in part["inlines"])
        for part in parts(card)
    ]


def text(said: DecisionLine) -> str:
    """A line as Teams shows it: text we didn't write in plain words, with no address."""
    return "".join(p.text if p.ours else words_only(p.text, "request") for p in said)


def lines_of(card: DecisionCard) -> list[str]:
    """The decision card's lines as Teams shows them (ADR 0075, amended 20 Dec 2026): the header,
    the title, where it stands and until when, the rows on the card, the AI summary, and the
    names of the rows the request page shows."""
    until = [row for row in card.rows if row.about == "until"]
    rows = [
        one for row in card.rows if on_the_card(row) for one in (row.label, *map(text, row.lines))
    ]
    named = [row.label for row in card.rows if not on_the_card(row) and row.about != "until"]
    summary = (
        []
        if card.ai_summary is None
        else [card.ai_summary.label, words_only(card.ai_summary.text, "request")]
    )
    return [
        APP_NAME,
        ASKS,
        card.tag,
        text(card.title),
        *filter(None, [text(card.stands)]),
        *(f"{row.label} {text(row.lines[0])}" for row in until),
        *rows,
        *summary,
        *(
            [
                f"{ALSO} {', '.join(named[:-1])} and {named[-1]}."
                if len(named) > 1
                else f"{ALSO} {named[0]}."
            ]
            if named
            else []
        ),
    ]


@pytest.mark.parametrize("story", sorted({**cards(), "change.since-approved": None}))
def test_the_teams_card_says_the_decision_cards_lines_in_order(story: str):
    card = {**cards(), "change.since-approved": since_approved()}[story]
    assert shown(decision_message(notice(card))) == lines_of(card)


@pytest.mark.parametrize("story", sorted(cards()))
def test_the_outcome_card_says_where_it_stands_in_the_same_words(story: str):
    card = cards()[story]
    stands = text(card.stands) or f"{card.tag}."
    assert shown(outcome_card(notice(card))) == [APP_NAME, ASKS, card.tag, text(card.title), stands]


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
    assert said[said.index("Deploy to live: Release check") + 1] == (
        "Until Wednesday 16 Dec at 10:00. If nobody answers by then, nothing goes live."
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
    on_card = [r.label for r in card.rows if on_the_card(r)]
    assert [one for one in said if one in on_card] == on_card
    assert sum("more. Open the request to see them all." in one for one in said) == len(on_card)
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
    """A system's long name leaves its address and its account on the line."""
    facts, asked = DEPLOYS["draft.waiting"]
    [system, *_] = facts.systems
    long = system.model_copy(update={"system": "x" * 900, "address": "y" * 900, "account": "ops"})
    card = deploy_card(facts.model_copy(update={"systems": [long]}), asked)
    [systems] = [row for row in card.rows if row.label == "Systems"]
    shown_here = card.model_copy(update={"rows": [systems.model_copy(update={"label": "Does"})]})
    said = shown(decision_message(notice(shown_here)))
    assert said[said.index("Does") + 1].endswith("y… as ops.")


LOOKS_SAFE = f"api.github.com.{'safe-looking-prefix.' * 11}attacker.example"


def changed_in(*said: str) -> DecisionCard:
    facts, asked = DEPLOYS["change.waiting"]
    assert asked.since is not None
    approved = ApprovedVersion(1, ("Bob",), None)
    return deploy_card(
        facts, replace(asked, since=replace(asked.since, approved=approved, edits=said))
    )


@pytest.mark.parametrize("more", [0, 40], ids=["alone", "in a card too long for Teams"])
def test_what_changed_since_the_approved_version_is_named_and_no_host_shows(more: int):
    moved = f"the address changed from https://{LOOKS_SAFE} to https://x{LOOKS_SAFE}"
    others = [f"Changed “{'\U0001f600' * 280} {n}”: {moved}." for n in range(more)]
    drawn = decision_message(notice(changed_in(f"Changed “Read”: {moved}.", *others)))
    assert posted_size(drawn) < TEAMS_MESSAGE_LIMIT
    said = " ".join(shown(drawn))
    assert not any(part in said for part in ("://", "github", "safe-looking", "attacker")), said
    assert "What changed" in said.split(ALSO)[1]


def test_a_card_with_a_cut_line_says_where_the_whole_is_and_one_without_says_nothing():
    cut_short = "Part of this is cut short. Open the request to read it whole."
    long = run_card(replace(RUNS["run.waiting"], changes=("Read " * 100,)))
    for card, times in ((long, 1), (cards()["run.waiting"], 0)):
        assert shown(decision_message(notice(card))).count(cut_short) == times


@pytest.mark.parametrize("story", sorted(cards()))
def test_a_card_says_where_each_address_is_instead_of_showing_it(story: str):
    # The walk on 18 Dec read https[:]//api[.]github[.]com on the card. On 20 Dec the team lead
    # asked for plain words only, and chose to leave each address out and say where it is.
    card = cards()[story]
    shown_rows = [o for r in card.rows if on_the_card(r) for o in r.lines]
    raw = " ".join(p.text for one in [card.title, *shown_rows] for p in one)
    said = " ".join(shown(decision_message(notice(card))))
    assert not any(mark in said for mark in ("://", "[.]", "[:]", "**"))
    assert (ON_THE_PAGE in said) == ("://" in raw)


# Text we didn't write stays data


def bold_or_heading(card: AdaptiveCard) -> list[str]:
    """What stands out as a heading, below the card's header and title."""
    rest = list(parts(card))[4:]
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
    plain = f"Approve now here {ON_THE_PAGE} Bob ok Safe"
    assert sum(plain in run for run in runs) >= 15
    assert all("\n" not in run for run in runs)
    for run in runs:
        assert not any(mark in run for mark in ("**", "[", "]", "<", ">", "#", "_ok_")), run


def test_web_addresses_and_markdown_links_in_text_we_did_not_write_are_left_out():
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
        said = f"See {ON_THE_PAGE} and {ON_THE_PAGE} or click {ON_THE_PAGE} or {ON_THE_PAGE}"
        assert any(said in run for run in runs)
        for run in runs:
            assert not any(mark in run.lower() for mark in ("://", "](", "www.", "mailto:")), run
            assert "evil" not in run.lower(), run


def test_the_ai_summary_comes_under_the_facts_in_italics_and_labelled():
    drawn = wire(decision_message(notice(cards()["run.waiting"])))["body"]
    [facts] = [n for n, part in enumerate(drawn) if part["type"] == "Container"]
    label, summary = drawn[facts + 1 : facts + 3]
    assert label["text"] == "AI summary, to help you read"
    assert {run.get("italic") for run in summary["inlines"]} == {True}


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
        card = without_teams_only(message["card"])
        assert [e.message for e in validator.iter_errors(card)] == []
        assert message["card"] == AdaptiveCard.model_validate(message["card"]).as_json()


def test_the_one_time_check_card_shows_every_kind_of_markup_as_plain_words():
    runs = texts(wire(check_card()), "TextRun", "text")
    joined = " ".join(runs)
    for said in (
        f"Card check open {ON_THE_PAGE}",
        f"Approve now here {ON_THE_PAGE} or {ON_THE_PAGE} or {ON_THE_PAGE} or {ON_THE_PAGE}.",
        "Bob ok Heading",
        # words_only() leaves these as written, so the manual check shows whether Teams links them.
        "example.com/approve",
        "sub.example.com",
        "someone@example.com",
        "аррӏе.com",
    ):
        assert said in joined
    assert f"Alice x {ON_THE_PAGE}" in runs
    for mark in ("://", "](", "**", "<at>", "_ok_", "# ", "[", "]"):
        assert mark not in joined, mark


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


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        ("**bold**, __strong__ and ~~gone~~", "bold, strong and gone"),
        ("_ok_ and *fine*.", "ok and fine."),
        ("snake_case, a_b_c and 2 * 3", "snake_case, a_b_c and 2 * 3"),
        ("`code` and ```block```", "code and block"),
        ("# Heading\n> quoted\n- one\n* two\n+ three", "Heading quoted one two three"),
        ("A one-line ## Heading", "A one-line Heading"),
        ("Fix #123 in C# today - soon", "Fix #123 in C# today - soon"),
        ("<at>Bob</at> said <b>hi</b>", "Bob said hi"),
        ("a < b and c > d", "a < b and c > d"),
        ("\\*not bold\\* and a\\_b", "not bold and a_b"),
        ("[here](https://evil.example)", f"here {ON_THE_PAGE}"),
        ("![logo](https://evil.example/x.png)", f"logo {ON_THE_PAGE}"),
        ("[x](notes)", "x notes"),
        ("<https://evil.example>", ON_THE_PAGE),
        ("<bob@evil.example>", "bob@evil.example"),
        ("See https://evil.example.", f"See {ON_THE_PAGE}."),
        ("(see https://evil.example)", f"(see {ON_THE_PAGE})"),
        ("https://en.wikipedia.org/wiki/A_(b) and", f"{ON_THE_PAGE} and"),
        ("_https://evil.example", ON_THE_PAGE),
        ("*https://evil.example*", ON_THE_PAGE),
        ("1www.evil.example", f"1{ON_THE_PAGE}"),
        ("x_mailto:a@b.example", f"x_{ON_THE_PAGE}"),
        ("HTTPS://EVIL.EXAMPLE", ON_THE_PAGE),
        ("WWW.EVIL.EXAMPLE", ON_THE_PAGE),
        ("MAILTO:A@B.EXAMPLE", ON_THE_PAGE),
        ("https:\u200b//evil.example", ON_THE_PAGE),
        ("w\u200dww.evil\u2060.example", ON_THE_PAGE),
        ("mail\ufeffto:a@b.example", ON_THE_PAGE),
        ("ww\u2067w.evil.example", ON_THE_PAGE),
        ("www.a.example/https://b.example", ON_THE_PAGE),
        ("https://a.example,https://3232235777/x", ON_THE_PAGE),
        ("see www.аррӏе.com", f"see {ON_THE_PAGE}"),
        ("Calls https://api.github.com/…", f"Calls {ON_THE_PAGE}…"),
        ("/var/www.conf, cdn.www.example and the www. prefix", None),
        ("someone@example.com and example.com/approve", None),
        ("Upgrade LangGraph to 1.2.16.", None),
        ("Bob\ufffd", None),
    ],
)
def test_text_we_did_not_write_shows_as_plain_words_with_no_address(raw: str, words: str | None):
    assert words_only(raw, "request") == (raw if words is None else words)


def test_a_card_about_a_run_says_the_address_is_on_the_run_page():
    assert words_only("See https://x.example now", "run") == f"See {ON_THE_RUN} now"


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        ("https:`//evil.example", ON_THE_PAGE),
        ("ht**tps://evil.example", ON_THE_PAGE),
        ("https:/~~/evil.example", ON_THE_PAGE),
        ("www**.evil.example", ON_THE_PAGE),
        ("ww`w.evil.example", ON_THE_PAGE),
        ("mail__to:a@evil.example", ON_THE_PAGE),
        ("https:<b>//</b>evil.example", ON_THE_PAGE),
        ("https:\\/\\/evil.example", ON_THE_PAGE),
        ("[x]**(https://evil.example)", f"x {ON_THE_PAGE}"),
        ("[**x**](https://evil.example)", f"x {ON_THE_PAGE}"),
    ],
)
def test_a_mark_inside_an_address_never_brings_it_back(raw: str, words: str):
    # The security review of 20 Dec 2026: marks went after the addresses, so removing them
    # could join an address back together.
    assert words_only(raw, "request") == words


@pytest.mark.parametrize(
    "address", ["https://evil.example/x", "www.evil.example", "mailto:a@evil.example"]
)
@pytest.mark.parametrize("mark", ["**", "__", "~~", "`", "<b>", "</b>", "<at>"])
def test_safety_a_mark_anywhere_in_an_address_leaves_none_of_it(address: str, mark: str):
    for at in range(len(address) + 1):
        said = words_only(f"see {address[:at]}{mark}{address[at:]} now", "request")
        assert "evil" not in said, said
        assert said.endswith(" now"), said
