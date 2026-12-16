"""The number of records on a draft's Ask an Approver step, as a setting a person sets (ADR 0070,
section 5). A new draft starts at the team's usual number, as a guess, only where code can trust
the count and the step guards no change of our own blocks."""

from typing import Any

import pytest

from platform_api.builder.checks_before_deploy import SystemNow
from platform_api.builder.drafted_settings import Source, Sources
from platform_api.builder.step_numbers import (
    EVERY_TIME_VALUE,
    number_id,
    number_settings,
    numbers_at_the_start,
    numbers_read_back,
    steps_of,
)
from platform_api.contracts.drafted_stories import (
    PAGERDUTY_KEY,
    laid,
    resolve_old_incidents,
    send_leavers,
)
from platform_api.orchestration import TYPE_OF, WorkflowPlan
from platform_api.shared import UserId
from tests.test_checks_before_deploy import PlacesLab, places_lab
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import drafted
from tests.test_usual_number import put, read, row

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

ASK = "Ask an Approver"
NUMBER = number_id(ASK)
ONLY_1_TO_100 = "Use a whole number from 1 to 100."
WORDS = "Every Monday, resolve the PagerDuty incidents nobody touched for 90 days"
CAROL = UserId("carol")


def asks_above(number: object, plan: WorkflowPlan | None = None) -> WorkflowPlan:
    plan = plan or resolve_old_incidents()
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "askAbove": number}})
        if b.type == TYPE_OF["ask"]
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def number_in(plan: WorkflowPlan) -> list[object]:
    return [b.parameters.get("askAbove") for b in plan.blocks if b.type == TYPE_OF["ask"]]


def started(
    plan: WorkflowPlan,
    words: str = WORDS,
    before: tuple[WorkflowPlan, Sources] | None = None,
    usual: int | None = 20,
) -> tuple[list[object], Source | None]:
    """The number a draft starts with, and who gave it."""
    sources = {} if before is None else before[1]
    filled, kept = numbers_at_the_start(
        plan, sources, steps_of(laid(plan)), None if before is None else before[0], words, usual,
        CAROL,
    )  # fmt: skip
    ids = [key for key in kept if key.startswith("ask_above:")]
    assert len(ids) <= 1
    return number_in(filled), kept[ids[0]] if ids else None


GUESS = Source("20", "default", None)


def test_a_new_draft_starts_at_the_usual_number_as_a_guess():
    assert started(resolve_old_incidents()) == ([20], GUESS)
    assert started(resolve_old_incidents(), usual=35) == ([35], Source("35", "default", None))


def test_safety_no_draft_gets_a_number_where_the_count_can_t_be_trusted():
    assert started(send_leavers()) == ([None], None)
    own_number = asks_above(50, send_leavers())
    assert started(own_number) == ([None], None), "nor one the drafter made up"
    chosen = {NUMBER: Source("50", "typed", CAROL)}
    redrafted = started(own_number, "Use the HR API instead", (asks_above(50), chosen))
    assert redrafted == ([None], None), "nor one a person chose for other blocks"


def test_safety_a_step_guarding_our_own_proposals_never_gets_one():
    """ADR 0061, section 6: it keeps asking on every run, and the card offers no number."""
    plan = release_check()

    assert started(plan) == ([None], None)
    assert started(asks_above(50, plan)) == ([None], None)
    guessed = (asks_above(20), {NUMBER: GUESS})
    assert started(asks_above(20, plan), "Raise a ticket instead", guessed) == ([None], None)
    assert number_settings(laid(plan), {}) == ()


def test_a_number_the_drafter_made_up_is_never_the_person_s():
    assert started(asks_above(90)) == ([20], GUESS), "90 is the days in the words"


@pytest.mark.parametrize(
    "words",
    [
        "Close old tickets, and ask an Approver only above 50 records",
        "Close old tickets. Ask Bob only if there are more than 50 tickets.",
        "Close old tickets. Ask an Approver if a run has more than 50 tickets.",
        "Close old tickets, with approval for more than 50 tickets",
        "Close old tickets. Above 50 records ask an Approver.",
        "Close channels with more than 90 messages, and ask an Approver only above 50 records",
        "Ask above 50 instead",
        "Close old tickets, ask an Approver only over 50",
        "Close old tickets, and asks an Approver only above 50 records, then tells Slack",
    ],
)
def test_a_number_in_the_person_s_words_is_theirs(words: str):
    assert started(asks_above(50), words) == ([50], Source("50", "words", CAROL))


def test_a_number_in_the_person_s_words_counts_when_the_drafter_missed_it():
    """The team's 20 would ask less often than the 10 they asked for."""
    words = "Close old tickets, and ask an Approver only above 10 records"
    theirs = ([10], Source("10", "words", CAROL))
    assert started(resolve_old_incidents(), words) == theirs
    assert started(asks_above(90), words) == theirs


NOT_ABOUT_THE_APPROVAL = [
    "Close channels with more than 90 messages",
    "Ask an Approver before closing channels with more than 90 messages",
    "Ask an Approver and close channels with more than 90 messages",
    "Ask an Approver when there are more than 90 messages in a channel",
    "Close channels with more than 90 messages, and ask an Approver",
    "Channels with more than 90 messages need approval",
    "Ask Jira if there are more than 90 tickets",
    "Tell the Approvers when there are more than 90 tickets",
    "Ask an Approver above 90 days",
    "Ask an Approver above 90% full",
    "Ask an Approver above 90 or 95 records",
]


@pytest.mark.parametrize("words", NOT_ABOUT_THE_APPROVAL)
def test_safety_a_number_about_something_else_is_never_the_person_s(words: str):
    assert started(asks_above(90), words) == ([20], GUESS)


@pytest.mark.parametrize("words", NOT_ABOUT_THE_APPROVAL)
def test_safety_a_number_about_something_else_never_moves_what_the_person_chose(words: str):
    """The drafter reads the same words, and may write the number or drop the one there."""
    every = Source(EVERY_TIME_VALUE, "chose", CAROL)
    ten = Source("10", "typed", CAROL)
    for drafted_one in (asks_above(90), asks_above(10), resolve_old_incidents()):
        chose_every = (resolve_old_incidents(), {NUMBER: every})
        assert started(drafted_one, words, chose_every) == ([None], every)
        assert started(drafted_one, words, (asks_above(10), {NUMBER: ten})) == ([10], ten)


def test_safety_two_numbers_for_the_approval_are_neither_the_person_s():
    words = "Ask an Approver above 50 records. On Fridays, ask an Approver above 10 records"
    for written in (10, 50):
        assert started(asks_above(written), words) == ([20], GUESS)
    ten = Source("10", "typed", CAROL)
    assert started(asks_above(50), words, (asks_above(10), {NUMBER: ten})) == ([10], ten)
    assert started(asks_above(50), "Ask an Approver above 50 records, or above 10 on Fridays") == (
        [20],
        GUESS,
    )


def test_a_number_in_the_words_stands_on_a_step_before_our_own_changes_too():
    """The engine decides whether it counts. The card shows it, so it can be taken away."""
    plan, words = asks_above(1, release_check()), "asks an Approver only above 1 record"
    assert started(plan, words) == ([1], Source("1", "words", CAROL))
    [setting] = number_settings(laid(plan), {})
    assert (setting.value, setting.mark) == ("1", "filled")


@pytest.mark.parametrize(
    "words",
    [
        "Close old tickets, and ask an Approver every time",
        "Always ask an Approver before closing old tickets",
        "Close old tickets with approval on each run",
        "Always get an approval before closing old tickets",
        "Each time it runs, ask an Approver",
        "Bob must approve every ticket",
        "Ask an Approver above 0 records",
    ],
)
def test_words_that_say_every_time_are_never_turned_into_a_number(words: str):
    every = Source(EVERY_TIME_VALUE, "words", CAROL)
    assert started(resolve_old_incidents(), words) == ([None], every)
    before = (asks_above(20), {NUMBER: GUESS})
    assert started(asks_above(20), words, before) == ([None], every)


def test_safety_every_time_in_the_words_wins_over_any_number_there():
    every = Source(EVERY_TIME_VALUE, "words", CAROL)
    ten = {NUMBER: Source("10", "typed", CAROL)}
    for words in (
        "Always ask an Approver, we often have more than 50 tickets",
        "Ask an Approver every time, above 50 records too",
        "Ask an Approver above 50 records. Ask an Approver every time.",
    ):
        assert started(asks_above(50), words) == ([None], every)
        assert started(asks_above(50), words, (asks_above(10), ten)) == ([None], every)
        assert started(asks_above(50, release_check()), words) == ([None], None)


def test_a_change_in_the_chat_keeps_the_number_and_who_gave_it():
    typed = Source("50", "typed", CAROL)
    words = "Make it Tuesday"
    assert started(asks_above(50), words, (asks_above(50), {NUMBER: typed})) == ([50], typed)
    assert started(asks_above(99), words, (asks_above(50), {NUMBER: typed})) == ([50], typed)
    assert started(asks_above(20), words, (asks_above(20), {NUMBER: GUESS})) == ([20], GUESS)
    renamed = renamed_step(asks_above(50))
    assert started(renamed, words, (asks_above(50), {NUMBER: typed})) == ([50], typed)


def renamed_step(plan: WorkflowPlan, name: str = "Ask Bob") -> WorkflowPlan:
    held = plan.model_dump_json().replace(f'"{ASK}"', f'"{name}"')
    return WorkflowPlan.model_validate_json(held)


def test_safety_a_draft_from_before_never_gets_a_number_from_a_change_in_the_chat():
    before = (resolve_old_incidents(), {})
    assert started(resolve_old_incidents(), "Make it Tuesday", before) == ([None], None)
    assert started(asks_above(30), "Make it Tuesday", before) == ([None], None)


def test_the_drafter_takes_away_only_a_guess_never_a_number_the_person_chose():
    typed = Source("50", "typed", CAROL)
    dropped = resolve_old_incidents()
    assert started(dropped, "Make it Tuesday", (asks_above(50), {NUMBER: typed})) == ([50], typed)
    assert started(dropped, "Make it Tuesday", (asks_above(20), {NUMBER: GUESS})) == ([None], None)
    ours, words = asks_above(5, release_check()), Source("5", "words", CAROL)
    [step] = steps_of(laid(ours))
    kept = started(ours, "Make it Tuesday", (ours, {number_id(step.name): words}))
    assert kept == ([5], words), "nor one before our own changes"


def with_a_second_step(plan: WorkflowPlan, name: str) -> WorkflowPlan:
    """The plan with one more Ask an Approver step and change, after the same read."""
    blocks, wires = {b.name: b for b in plan.blocks}, plan.wires
    ask = next(b for b in plan.blocks if b.type == TYPE_OF["ask"])
    into = next(w for w in wires if w.to_block == ask.name)
    out = next(w for w in wires if w.from_block == ask.name)
    again = blocks[out.to_block].model_copy(update={"name": "Resolve again"})
    return plan.model_copy(
        update={
            "blocks": [*plan.blocks, ask.model_copy(update={"name": name}), again],
            "wires": [
                *wires,
                into.model_copy(update={"to_block": name}),
                out.model_copy(update={"from_block": name, "to_block": again.name}),
            ],
        }
    )


def each_step(
    plan: WorkflowPlan, words: str, before: tuple[WorkflowPlan, Sources]
) -> dict[str, tuple[object, Source | None]]:
    steps = steps_of(laid(plan))
    assert all(step.takes_a_number for step in steps)
    filled, kept = numbers_at_the_start(plan, before[1], steps, before[0], words, 20, CAROL)
    asks = [b for b in filled.blocks if b.type == TYPE_OF["ask"]]
    return {b.name: (b.parameters.get("askAbove"), kept.get(number_id(b.name))) for b in asks}


EVERY_TIME_CHOSEN = (
    resolve_old_incidents(),
    {NUMBER: Source(EVERY_TIME_VALUE, "chose", CAROL)},
)
ADD_ONE = "Ask Dan too, before a second change"


def test_safety_a_step_renamed_as_another_is_added_never_starts_at_the_usual_number():
    """Neither name says which step the person set to every time, so both ask every time."""
    for written in (None, 20, 90):
        plan = with_a_second_step(renamed_step(asks_above(written)), "Ask Dan")
        assert each_step(plan, ADD_ONE, EVERY_TIME_CHOSEN) == {
            "Ask Bob": (None, None),
            "Ask Dan": (None, None),
        }


def test_a_really_new_second_step_starts_at_the_usual_number_as_a_guess():
    plan = with_a_second_step(resolve_old_incidents(), "Ask Dan")
    assert each_step(plan, ADD_ONE, EVERY_TIME_CHOSEN) == {
        ASK: (None, EVERY_TIME_CHOSEN[1][NUMBER]),
        "Ask Dan": (20, GUESS),
    }


def test_a_number_code_can_t_read_stays_as_it_is_and_asks_every_time():
    assert started(asks_above("={{ $json.many }}")) == (["={{ $json.many }}"], None)
    [setting] = number_settings(laid(asks_above("={{ $json.many }}")), {})
    assert (setting.value, setting.source) == (EVERY_TIME_VALUE, None)


def read_from_n8n(before: WorkflowPlan, after: WorkflowPlan, sources: Sources) -> Sources:
    return numbers_read_back(before, after, sources, CAROL)


def test_a_number_set_in_n8n_is_the_person_s_and_an_unchanged_guess_stays_a_guess():
    guess = {NUMBER: GUESS}
    typed = Source("50", "n8n", CAROL)
    assert read_from_n8n(asks_above(20), asks_above(20), guess) == guess
    assert read_from_n8n(asks_above(20), asks_above(50), guess) == {NUMBER: typed}
    assert read_from_n8n(resolve_old_incidents(), asks_above(50), {}) == {NUMBER: typed}
    assert read_from_n8n(asks_above(20), asks_above(0), guess) == {
        NUMBER: Source(EVERY_TIME_VALUE, "n8n", CAROL)
    }
    assert read_from_n8n(resolve_old_incidents(), resolve_old_incidents(), {}) == {}
    assert read_from_n8n(asks_above(20), renamed_step(asks_above(20)), guess) == {
        number_id("Ask Bob"): Source("20", "n8n", CAROL)
    }


# The draft's card, through the API.


def number_of(view: dict[str, Any]) -> dict[str, Any]:
    [setting] = [s for s in view["settings"] if s["kind"] == "ask_above"]
    return setting


async def drafted_with(places_lab: PlacesLab, plan: WorkflowPlan, words: str = WORDS) -> Any:
    places_lab.lab.facts.keys.update(PAGERDUTY_KEY)
    places_lab.places.systems["PagerDuty"] = SystemNow("working", "pagerduty")
    places_lab.lab.drafter.answers = [drafted(plan)]
    return await places_lab.lab.start("carol", words)


async def test_the_card_shows_the_usual_number_as_a_guess_with_its_source(places_lab: PlacesLab):
    view = await drafted_with(places_lab, resolve_old_incidents())

    setting = number_of(view)
    assert (setting["key"], setting["value"]) == ("Approval step", "Only above 20 records")
    assert (setting["mark"], setting["how"]) == ("guessed", "default")
    assert setting["said"] == "From team defaults. A guess you can change."
    assert setting["number"] == {"above": 20, "start_at": 20}
    assert setting["choices"] == [{"value": "every_time", "label": "Every time"}]
    assert (setting["typed"], setting["waits"]) == ("Only above", None)
    assert (view["asks_above"], view["asks_note"]) == (20, "At 20 or fewer, nobody is asked.")


async def test_the_operator_picks_every_time_or_another_number(places_lab: PlacesLab):
    lab = places_lab.lab
    view = await drafted_with(places_lab, resolve_old_incidents())

    every = await lab.answer(view, NUMBER, "carol", choice="every_time")
    setting = number_of(every)
    assert (setting["value"], setting["mark"], setting["said"]) == (
        "Every time",
        "filled",
        "You chose",
    )
    assert setting["number"] == {"above": None, "start_at": 20}
    assert (every["asks_above"], every["asks_note"]) == (None, None)

    changed = await lab.answer(every, NUMBER, "carol", typed=" 50 ")
    setting = number_of(changed)
    assert (setting["value"], setting["mark"], setting["how"]) == (
        "Only above 50 records",
        "filled",
        "typed",
    )
    assert setting["number"] == {"above": 50, "start_at": 50}
    assert changed["asks_above"] == 50
    assert changed["revision"] == view["revision"] + 2


@pytest.mark.parametrize("typed", ["0", "150", "12.5", "-1", "twenty", "1e1"])
async def test_anything_else_is_refused_and_the_draft_keeps_its_number(
    places_lab: PlacesLab, typed: str
):
    view = await drafted_with(places_lab, resolve_old_incidents())

    refused = await places_lab.lab.answer(view, NUMBER, "carol", typed=typed, status=409)

    assert refused["detail"] == ONLY_1_TO_100
    after = await places_lab.lab.read(view["drafted_id"])
    assert (after["revision"], number_of(after)["number"]["above"]) == (view["revision"], 20)


async def test_safety_a_step_code_can_t_count_says_why_and_takes_no_number(places_lab: PlacesLab):
    view = await drafted_with(places_lab, send_leavers(), "Send this week's leavers to the HR API")

    setting = number_of(view)
    why = "Asks every time, because “Send to the HR API” can change many records at once."
    assert (setting["waits"], setting["value"], setting["number"]) == (why, "Every time", None)
    assert (setting["choices"], setting["typed"], setting["mark"]) == ([], None, "filled")
    refused = await places_lab.lab.answer(view, NUMBER, "carol", typed="20", status=409)
    assert refused["detail"] == why
    assert (view["asks_above"], view["asks_note"]) == (None, None)


async def test_safety_a_draft_that_proposes_through_our_blocks_shows_no_number(
    places_lab: PlacesLab,
):
    view = await drafted_with(places_lab, release_check(), "Raise a ticket for each release")

    assert [s for s in view["settings"] if s["kind"] == "ask_above"] == []
    refused = await places_lab.lab.answer(
        view, number_id("Ask for a yes"), "carol", typed="20", status=409
    )
    assert refused["detail"]
    assert (await places_lab.lab.read(view["drafted_id"]))["asks_above"] is None


async def test_safety_changing_the_usual_number_changes_no_draft_and_no_live_workflow(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    view = await drafted_with(places_lab, resolve_old_incidents())
    live = await drafted_with(places_lab, resolve_old_incidents())
    live = await lab.deployed(live)
    assert live["state"] == "deployed", live["why_not_deploy"]
    before = {u["use_case_id"]: u["document"] for u in await lab.use_cases()}

    assert row((await put(places_lab, "alice", "35")).json())["value"] == "35"

    after = await lab.read(view["drafted_id"])
    assert (after["revision"], number_of(after)["number"]["above"]) == (view["revision"], 20)
    assert number_of(after)["how"] == "default"
    assert {u["use_case_id"]: u["document"] for u in await lab.use_cases()} == before
    assert (await lab.read(live["drafted_id"]))["asks_above"] == 20
    again = resolve_old_incidents().model_copy(update={"name": "Resolve them again"})
    new = await drafted_with(places_lab, again)
    assert number_of(new)["number"] == {"above": 35, "start_at": 35}
    assert row(await read(places_lab))["value"] == "35"


async def test_safety_an_approval_for_the_old_number_never_covers_the_new_one(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    view = await drafted_with(places_lab, resolve_old_incidents())
    pressed = (await lab.deploy(view["drafted_id"], view["revision"])).json()
    old = (
        await lab.call(
            "bob", "GET", f"/api/v1/deploy-approvals/{pressed['approval']['approval_id']}"
        )
    ).json()
    assert old["asks_above"] == 20
    await lab.call(
        "bob",
        "POST",
        f"/api/v1/deploy-approvals/{old['approval_id']}/decisions",
        {"verdict": "decline", "digest": old["digest"], "reason": old["decline_reasons"][0]},
    )

    changed = await lab.answer(await lab.read(view["drafted_id"]), NUMBER, "carol", typed="50")

    again = (await lab.deploy(changed["drafted_id"], changed["revision"])).json()
    assert again["state"] == "waiting"
    assert again["approval"]["approval_id"] != old["approval_id"]
    new = await lab.call(
        "bob", "GET", f"/api/v1/deploy-approvals/{again['approval']['approval_id']}"
    )
    assert new.json()["digest"] != old["digest"]
    assert new.json()["asks_above"] == 50
