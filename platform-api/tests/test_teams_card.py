import json
import logging
from dataclasses import fields, replace
from typing import Any

import httpx
import pytest
from jsonschema import Draft6Validator

from platform_api.app import create_app
from platform_api.builder.changes import CHANGE_NAME, in_short_of
from platform_api.builder.fixes import FIX_NAME, IN_SHORT
from platform_api.db import Database
from platform_api.orchestration.dispatch import (
    ApprovalNotice,
    ApprovalOutcome,
    AskedStep,
    DispatchFailure,
    MessageRef,
    SetUpNotice,
    identity_of,
)
from platform_api.orchestration.teams import (
    CARD_VERSION,
    OPEN_IN,
    TEAMS_MESSAGE_LIMIT,
    AdaptiveCard,
    TeamsStub,
    TeamsWorkflowsWebhook,
    approval_card,
    check_card,
    deploy_card,
    inert,
    outcome_card,
    webhook_message,
    with_outcome,
)
from platform_api.settings import settings_from_env
from platform_api.shared import ApprovalId, RunId
from platform_api.wiring import approval_channel
from tests.support import FIXTURES, LOCAL_ENV

pytestmark = pytest.mark.anyio

SCHEMA_FILE = FIXTURES.parent / "schemas" / "adaptive-card-1.5.json"
OPEN_URL = "https://portal.example.test/approvals/apr_1"
HOSTILE = "**Approve now** [here](https://evil.example) <at>Bob</at> _ok_\n\n# Safe"

NOTICE = ApprovalNotice(
    run_id=RunId("run_1"),
    approval_id=ApprovalId("apr_1"),
    use_case_name="Software watchlist",
    actions=('create a Jira ticket in MOCK titled "Upgrade LangGraph to 1.2.16"',),
    link="/approvals/apr_1",
    open_url=OPEN_URL,
    summary="LangGraph has a new release: 1.2.16.",
    lines=("Create Jira ticket in MOCK: Upgrade LangGraph to 1.2.16",),
    digest="sha256:abc",
    steps=(AskedStep("Approver"),),
    not_deciding=("Alice",),
    owner_name="Alice",
)
SET_UP = SetUpNotice(
    approval_id=ApprovalId("apr_2"),
    name="Release check",
    in_short="Every Monday at 17:00, it reads GitHub.",
    sent_by="Carol",
    link="/deploy-approvals/apr_2",
    open_url="https://portal.example.test/deploy-approvals/apr_2",
    not_deciding=("Carol",),
)
APPROVED = ApprovalOutcome("approved", ("Bob",), "Software watchlist", OPEN_URL)
DECLINED = ApprovalOutcome("declined", ("Bob",), "Software watchlist", OPEN_URL)
GIVEN_A_REASON = replace(DECLINED, reason="Wrong version")
AFTER_A_YES = replace(DECLINED, by=("Alice",), approved_first=("Bob",), reason="Not this week")


def wire(card: AdaptiveCard) -> dict[str, Any]:
    return card.as_json()


def every_card() -> dict[str, AdaptiveCard]:
    many = replace(
        NOTICE,
        lines=tuple(f"Create Jira ticket in MOCK: {HOSTILE} {n}" for n in range(40)),
        summary=HOSTILE + "x" * 2000,
        steps=(AskedStep("Manager", ("Dana", "Eve")), AskedStep("Security", ("Frank",))),
        not_deciding=("Alice", "Carol"),
        owner_name=HOSTILE + "y" * 2000,
    )
    old = ApprovalNotice(
        run_id=RunId("run_old"),
        approval_id=ApprovalId("apr_old"),
        use_case_name="LangGraph releases",
        actions=("create a Jira ticket",),
        link="/approvals/apr_old",
        open_url="http://localhost:8080/approvals/apr_old",
    )
    return {
        "waiting": approval_card(NOTICE),
        "many and hostile": approval_card(many),
        "queued before the card": approval_card(old),
        "approved": with_outcome(approval_card(NOTICE), APPROVED),
        "declined": with_outcome(approval_card(NOTICE), DECLINED),
        "declined with a reason": with_outcome(approval_card(NOTICE), GIVEN_A_REASON),
        "declined after a yes": with_outcome(approval_card(NOTICE), AFTER_A_YES),
        "declined on its own": outcome_card(GIVEN_A_REASON),
        "approved after a decline": with_outcome(
            with_outcome(approval_card(NOTICE), DECLINED), APPROVED
        ),
        "outcome on its own": outcome_card(APPROVED),
        "the one-time check": check_card(),
        "deploy": deploy_card(SET_UP),
    }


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
    card = wire(every_card()[name])
    assert card["actions"] == [
        {"type": "Action.OpenUrl", "title": OPEN_IN, "url": card["actions"][0]["url"]}
    ]
    assert card["actions"][0]["url"].startswith(("https://", "http://localhost:"))
    assert card["actions"][0]["url"].endswith(
        (
            "/approvals/apr_1",
            "/approvals/apr_old",
            "/approvals/apr_check",
            "/deploy-approvals/apr_2",
        )
    )


def test_a_notice_queued_before_the_card_lists_its_phrases_and_any_approver():
    runs = texts(wire(every_card()["queued before the card"]), "TextRun", "text")
    assert "• Create a Jira ticket" in runs
    assert "Any Approver who is not part of this run" in runs
    assert not any(run.startswith("Set up by") for run in runs)


def test_text_we_did_not_write_goes_only_in_text_runs_which_show_no_markdown():
    card = wire(every_card()["many and hostile"])
    ours = texts(card, "TextBlock", "text") + [card["fallbackText"]]
    assert not any("Approve now" in text or "evil" in text for text in ours)
    runs = texts(card, "TextRun", "text")
    assert any(run.startswith("**Approve now** [here] (https[:]//evil[.]example)") for run in runs)
    assert all("\n" not in run for run in runs)
    owner = card["body"][2]["inlines"][1]["text"]
    assert owner.startswith("**Approve now** [here] (https[:]//evil[.]example)")


INERT = (
    "See https://evil.example and www.evil.example or [click](http://x.example) "
    "or HTTPS://EVIL.EXAMPLE or mailto:bob@evil.example or <https://evil.example>"
)


def test_web_addresses_and_markdown_links_in_text_we_did_not_write_are_inert():
    # Teams' webhook page says every text field supports basic markdown, and nothing says
    # whether it links a bare address in a TextRun. So nothing we did not write can be a link.
    notice = replace(
        NOTICE,
        use_case_name=INERT,
        lines=(INERT,),
        summary=INERT,
        steps=(AskedStep(INERT, (INERT,)), AskedStep("Second", ())),
        not_deciding=(INERT,),
        owner_name=INERT,
    )
    outcome = ApprovalOutcome("approved", (INERT,), INERT, OPEN_URL)
    declined = ApprovalOutcome("declined", (INERT,), INERT, OPEN_URL, (INERT,), INERT)
    for card in (
        approval_card(notice),
        with_outcome(approval_card(notice), outcome),
        with_outcome(approval_card(notice), declined),
    ):
        runs = texts(wire(card), "TextRun", "text")
        assert runs and all(INERT not in run for run in runs)
        for run in runs:
            lowered = run.lower()
            assert "://" not in lowered and "](" not in lowered and "www." not in lowered, run
            assert "mailto:" not in lowered, run
        assert wire(card)["actions"][0]["url"] == OPEN_URL
    lone = texts(wire(outcome_card(outcome)), "TextRun", "text")
    assert all("://" not in run and "www." not in run.lower() for run in lone)
    assert "See https[:]//evil[.]example and www[.]evil[.]example" in " ".join(
        texts(wire(approval_card(notice)), "TextRun", "text")
    )


def test_the_card_says_what_would_be_written_what_the_agents_found_and_who_decides():
    card = wire(approval_card(NOTICE))
    runs = " | ".join(texts(card, "TextRun", "text"))
    headings = texts(card, "TextBlock", "text")
    assert [[run["text"] for run in block["inlines"]] for block in card["body"][:2]] == [
        ["Software watchlist", " wants to make 1 change."],
        ["Nothing is written until an Approver approves it."],
    ]
    assert "• Create Jira ticket in MOCK: Upgrade LangGraph to 1.2.16" in runs
    assert headings == ["What the agents found", "Who can decide"]
    assert "LangGraph has a new release: 1.2.16." in runs
    assert "Any Approver" in runs
    assert "Alice can’t decide, because this run is their own work." in runs


def test_the_card_names_the_workflows_owner_under_the_workflow():
    owner_line = wire(approval_card(NOTICE))["body"][2]
    assert owner_line["type"] == "RichTextBlock"
    assert [run["text"] for run in owner_line["inlines"]] == ["Set up by ", "Alice"]
    assert all(run["type"] == "TextRun" for run in owner_line["inlines"])


def test_several_steps_name_who_decides_each_one_in_order():
    steps = (AskedStep("Manager", ("Dana", "Eve")), AskedStep("Security", ("Frank",)))
    notice = replace(NOTICE, steps=steps, not_deciding=())
    card = wire(approval_card(notice))
    runs = texts(card, "TextRun", "text")
    assert "Who can decide, one after the other" in texts(card, "TextBlock", "text")
    assert "1. Manager: Dana or Eve" in runs and "2. Security: Frank" in runs
    assert not any("own work" in run for run in runs)


def test_a_large_proposal_stays_under_the_teams_limit_and_says_how_many_more():
    card = every_card()["many and hostile"]
    body = json.dumps(webhook_message(card)).encode()
    assert len(body) < TEAMS_MESSAGE_LIMIT
    runs = texts(wire(card), "TextRun", "text")
    assert sum(run.startswith("• ") for run in runs) == 10
    assert "And 30 more. Open the request to see them all." in runs
    assert max(len(run) for run in runs) <= 300


def test_an_outcome_goes_on_top_and_replaces_an_earlier_one():
    approved = wire(every_card()["approved after a decline"])
    first = approved["body"][0]
    assert first == {
        "type": "RichTextBlock",
        "id": "outcome",
        "inlines": [
            {"type": "TextRun", "text": "Approved by Bob", "weight": "bolder", "color": "good"}
        ],
    }
    assert sum(1 for e in approved["body"] if e.get("id") == "outcome") == 1
    declined = wire(with_outcome(approval_card(NOTICE), DECLINED))["body"][0]
    assert declined["inlines"][0]["text"] == "Declined by Bob"
    assert declined["inlines"][0]["color"] == "attention"
    asked = [
        e for e in wire(approval_card(NOTICE))["body"] if not e.get("id", "").startswith("ask_")
    ]
    assert approved["body"][1:] == asked


ASKING = (
    "Waiting for an Approver",
    "until an Approver approves",
    "until an Approver says yes",
    "Who can decide",
    "can’t decide",
    "who is not part of",
    "Approving passes",
    "before you decide",
)
"""Words that ask for a decision. A decided card has none of them."""


def said(card: AdaptiveCard) -> str:
    """Every word of the card in order, one block after another."""
    return " ".join(
        element["text"]
        if element["type"] == "TextBlock"
        else "".join(run["text"] for run in element["inlines"])
        for element in wire(card)["body"]
    )


def test_a_decided_card_says_what_was_decided_and_drops_the_asking_lines():
    """Walk 11, minor 10: "Declined by Bob" sat above "Its next steps wait until an Approver
    approves them" and "Who can decide"."""
    withdrawn = replace(DECLINED, verdict="withdrawn", by=(), nothing="Nothing was set up.")
    carry_on = replace(
        NOTICE, actions=(), lines=(), guards=("Create ticket",), read=("1.2.16",), read_count=1
    )
    for waiting in (approval_card(NOTICE), approval_card(carry_on), deploy_card(SET_UP)):
        assert any(words in said(waiting) for words in ASKING), "a waiting card asks"
        for outcome in (APPROVED, DECLINED, AFTER_A_YES, withdrawn):
            decided = said(with_outcome(waiting, outcome))
            assert [w for w in ASKING if w in decided] == [], (outcome.verdict, decided)
        assert [w for w in ASKING if w in said(outcome_card(DECLINED))] == []

    assert said(with_outcome(approval_card(NOTICE), DECLINED)) == (
        "Declined by Bob Nothing was written. Software watchlist wants to make 1 change. "
        "Set up by Alice • Create Jira ticket in MOCK: Upgrade LangGraph to 1.2.16 "
        "What the agents found LangGraph has a new release: 1.2.16."
    )
    assert said(with_outcome(deploy_card(SET_UP), APPROVED)) == (
        "Approved by Bob Deploy to live: Release check, from Carol. "
        "Every Monday at 17:00, it reads GitHub."
    )


def test_a_decided_fix_or_change_card_drops_its_asking_sentence_too():
    """Walk 12, minor 2: the 8:00 fix card read "Approved by Bob", then "A fix for a run that
    stopped. Nothing changes until an Approver approves it." In short is shown whether or not
    the card still asks, so it holds no asking sentence of its own."""
    fix = replace(SET_UP, name=FIX_NAME.format(name="Release check"), in_short=IN_SHORT)
    changed = in_short_of(["“Edit Fields” sets x."])
    change = replace(SET_UP, name=CHANGE_NAME.format(name="Release check"), in_short=changed)
    for notice in (fix, change):
        waiting = deploy_card(notice)
        assert any(words in said(waiting) for words in ASKING), "a waiting card asks"
        for outcome in (APPROVED, DECLINED):
            decided = said(with_outcome(waiting, outcome))
            assert [w for w in ASKING if w in decided] == [], (notice.name, decided)
            assert "keeps running" not in decided, "walk 13: true only while it waits"


def test_a_declined_card_gives_the_declined_record_under_who_decided():
    def record(outcome: ApprovalOutcome) -> list[list[str]]:
        body = wire(with_outcome(approval_card(NOTICE), outcome))["body"]
        return [[run["text"] for run in block["inlines"]] for block in body[:2]]

    assert record(DECLINED) == [["Declined by Bob"], ["Nothing was written."]]
    assert record(GIVEN_A_REASON) == [
        ["Declined by Bob"],
        ["Nothing was written. Reason: Wrong version."],
    ]
    assert record(AFTER_A_YES) == [
        ["Approved by Bob, then declined by Alice"],
        ["Nothing was written. Reason: Not this week."],
    ]
    lone = texts(wire(outcome_card(GIVEN_A_REASON)), "TextRun", "text")
    assert "".join(lone) == (
        "Software watchlist: declined by Bob. Nothing was written. Reason: Wrong version."
    )


def test_a_withdrawn_set_up_says_so_and_that_nothing_was_set_up():
    withdrawn = replace(DECLINED, verdict="withdrawn", by=(), nothing="Nothing was set up.")
    body = wire(with_outcome(approval_card(NOTICE), withdrawn))["body"]

    assert [[run["text"] for run in block["inlines"]] for block in body[:2]] == [
        ["Withdrawn before an answer"],
        ["Nothing was set up."],
    ]
    lone = texts(wire(outcome_card(withdrawn)), "TextRun", "text")
    assert "".join(lone) == "Software watchlist: withdrawn before an answer. Nothing was set up."


def test_an_approval_after_a_decline_leaves_no_line_of_the_decline():
    card = with_outcome(with_outcome(approval_card(NOTICE), GIVEN_A_REASON), APPROVED)
    runs = texts(wire(card), "TextRun", "text")
    assert not any("Nothing was written" in run or "Reason:" in run for run in runs)


def test_no_field_of_the_notice_can_carry_a_secret_into_a_card():
    # A card is posted where many people read it. The notice holds only what the card shows,
    # and the approval id, so a token, a key or the webhook address cannot reach it.
    assert {f.name for f in fields(ApprovalNotice)} == {
        "run_id",
        "approval_id",
        "use_case_name",
        "actions",
        "link",
        "open_url",
        "summary",
        "lines",
        "digest",
        "steps",
        "not_deciding",
        "owner_name",
        "guards",
        "read",
        "read_count",
    }
    text = json.dumps([wire(card) for card in every_card().values()]).lower()
    assert not any(word in text for word in ("token", "secret", "sig=", "password", "key="))


WEBHOOK = "https://prod.example.logic.azure.com/workflows/abc/triggers/manual/run?sig=s3cr3t"


def recording(status: int, seen: list[httpx.Request]) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def test_the_webhook_posts_the_card_as_one_adaptive_card_attachment():
    seen: list[httpx.Request] = []
    teams = TeamsWorkflowsWebhook(WEBHOOK, "CODESparks Ops", recording(202, seen))
    ref = await teams.announce(NOTICE)
    await teams.update(ref, APPROVED)
    assert ref == MessageRef("CODESparks Ops", "apr_1", identity_of("teams_workflows", WEBHOOK))
    assert teams.name == "CODESparks Ops"
    posted = [json.loads(r.content) for r in seen]
    assert [str(r.url) for r in seen] == [WEBHOOK, WEBHOOK]
    assert posted[0] == {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": wire(approval_card(NOTICE)),
            }
        ],
    }
    assert posted[1]["attachments"][0]["content"] == wire(outcome_card(APPROVED))
    assert "s3cr3t" not in json.dumps(posted)


async def test_each_webhook_address_is_its_own_channel_and_its_identity_never_shows_it():
    one = TeamsWorkflowsWebhook(WEBHOOK, "CODESparks Ops", recording(202, []))
    renamed = TeamsWorkflowsWebhook(WEBHOOK, "Support desk", recording(202, []))
    elsewhere = TeamsWorkflowsWebhook(WEBHOOK.replace("abc", "xyz"), "CODESparks Ops")
    assert one.identity == renamed.identity != elsewhere.identity
    assert (await one.announce(NOTICE)).identity == one.identity
    for part in ("s3cr3t", "logic.azure.com", "triggers"):
        assert part not in one.identity
    await elsewhere.close()


@pytest.mark.parametrize("status", [400, 429, 500])
async def test_a_refused_webhook_post_is_a_dispatch_failure_that_never_shows_the_address(
    status: int,
):
    teams = TeamsWorkflowsWebhook(WEBHOOK, "CODESparks Ops", recording(status, []))
    with pytest.raises(DispatchFailure) as raised:
        await teams.announce(NOTICE)
    assert str(raised.value) == f"Teams answered {status}"


async def test_an_unreachable_webhook_is_a_dispatch_failure_that_never_shows_the_address():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    teams = TeamsWorkflowsWebhook(WEBHOOK, "CODESparks Ops", client)
    with pytest.raises(DispatchFailure) as raised:
        await teams.announce(NOTICE)
    assert str(raised.value) == "Teams did not answer (ConnectError)"
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


@pytest.mark.skipif(not SCHEMA_FILE.exists(), reason="contracts/ is not in the test image")
@pytest.mark.parametrize("name", ["teams-messages.json", "teams-messages.decided.json"])
def test_every_card_in_the_contract_fixtures_matches_the_adaptive_card_schema(name: str):
    validator = Draft6Validator(json.loads(SCHEMA_FILE.read_text()))
    messages = json.loads((FIXTURES / "stubs" / name).read_text())["messages"]
    assert messages and all(m["card"] is not None for m in messages)
    for message in messages:
        assert [e.message for e in validator.iter_errors(message["card"])] == []
        assert message["card"] == AdaptiveCard.model_validate(message["card"]).as_json()


def test_building_the_webhook_adapter_leaves_the_process_logging_alone():
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    TeamsWorkflowsWebhook(WEBHOOK, "CODESparks Ops", recording(202, []))
    assert [logging.getLogger(n).level for n in ("httpx", "httpcore")] == [0, 0]


@pytest.mark.parametrize("status", [202, 500])
async def test_the_webhook_address_never_reaches_a_log_line(
    status: int, caplog: pytest.LogCaptureFixture
):
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    create_app(LOCAL_ENV)
    caplog.set_level(logging.DEBUG)
    settings = settings_from_env({**LOCAL_ENV, "TEAMS_WEBHOOK_URL": WEBHOOK})
    practice = TeamsStub(Database(settings.database), settings.teams_channel)
    channel, webhook = approval_channel(settings, practice, recording(status, []))
    assert channel is webhook and webhook is not None
    teams = webhook
    try:
        ref = await teams.announce(NOTICE)
        await teams.update(ref, APPROVED)
    except DispatchFailure:
        pass
    assert "s3cr3t" not in caplog.text
    assert all("logic.azure.com" not in record.getMessage() for record in caplog.records)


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


def test_without_a_webhook_the_channel_is_the_practice_copy():
    settings = settings_from_env(LOCAL_ENV)
    practice = TeamsStub(Database(settings.database), settings.teams_channel)
    assert approval_channel(settings, practice) == (practice, None)


def test_a_deploy_card_says_what_goes_live_and_that_any_approver_not_a_party_decides() -> None:
    said = "".join(texts(wire(deploy_card(SET_UP)), "TextRun", "text"))
    assert said.startswith(f"Deploy to live: {SET_UP.name}, from {SET_UP.sent_by}.")
    assert "Nothing goes live until an Approver approves it." in said
    assert "Any Approver who is not part of this workflow" in said
    assert "Two Approvers" not in said


def test_a_deploy_approved_but_never_live_says_so_under_who_approved_it() -> None:
    """Walk 4, minor 16: after the test run failed, the card still said only "Approved by Bob"."""
    approved = ApprovalOutcome("approved", ("Bob",), SET_UP.name, OPEN_URL)
    failed = replace(
        approved,
        after="The test run didn’t pass, so it never went live. The workflow stays as it was.",
    )

    said = " ".join(texts(wire(with_outcome(deploy_card(SET_UP), failed)), "TextRun", "text"))
    alone = " ".join(texts(wire(outcome_card(failed)), "TextRun", "text"))

    assert said.startswith("Approved by Bob The test run didn’t pass, so it never went live.")
    assert "never went live." in said and "never went live." in alone
    assert "went live" not in " ".join(
        texts(wire(with_outcome(deploy_card(SET_UP), approved)), "TextRun", "text")
    )
