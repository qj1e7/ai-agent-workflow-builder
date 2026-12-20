"""The number of records on a draft's Ask an Approver step, as a setting a person sets (ADR 0070,
section 5). A new draft starts at the team's usual number, as a guess, only where code can trust
the count and the step guards no change of our own blocks."""

import re
from typing import Any

import pytest

from platform_api.builder.checks_before_deploy import SystemNow
from platform_api.builder.drafted_settings import Source, Sources
from platform_api.builder.drafted_workflows import answer_first
from platform_api.builder.step_numbers import (
    EVERY_TIME_VALUE,
    number_id,
    number_settings,
    numbers_at_the_start,
    numbers_read_back,
    steps_of,
    without_usual_numbers,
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


def test_a_number_the_drafter_made_up_is_never_used_or_offered():
    """It may have read one in the words that code didn't, so the card asks."""
    assert asked_about(asks_above(35), WORDS) == (20,)
    assert asked_about(asks_above("={{ $json.many }}"), WORDS) == (20,)
    assert started(asks_above(20)) == ([20], GUESS)


def test_safety_a_plan_code_can_t_read_keeps_no_number_the_drafter_wrote():
    filled, kept = numbers_at_the_start(asks_above(35), {}, (), None, WORDS, 20, CAROL)
    assert (number_in(filled), kept) == ([None], {})


ABOUT_THE_APPROVAL = {
    "Ask an Approver only above 50 records": 50,
    "Close old tickets. Ask Bob if there are more than 50 tickets.": 50,
    "If there are more than 5 tickets, ask an Approver": 5,
    "Above 50 records ask an Approver": 50,
    "Get Bob to sign off above 10 tickets": 10,
    "Check with Bob above 10 tickets": 10,
    "Get a yes from Bob for more than 10 tickets": 10,
    "Don't ask an Approver above 50 records": 50,
    "Never ask Bob above 50 records": 50,
    "Stop asking for approval above 50 records": 50,
    "Always ask an Approver, we often have more than 50 tickets": 50,
    "Ask an Approver before closing channels with more than 90 messages": 90,
    "Ask an Approver before removing more than 5 people": 5,
}
"""Words that speak of an approval and hold a number. Code can't tell which of them mean it."""
NOTHING_TO_OFFER = (
    "Ask an Approver above 0 records",
    "Ask an Approver only above 150 records",
    "Ask an Approver above one record",
    "Ask Bob above a dozen tickets",
    "Ask Bob for more than eleven tickets",
    "Get an approval when there are many more tickets than usual, above a handful",
)
"""Words that compare something beside an approval, with no number a step can have."""
NO_NUMBER_FOR_IT = (
    "Drop the limit",
    "Make it Tuesday",
    "Close channels with more than 90 messages",
    "Every Monday at 9:00, close old tickets and ask an Approver",
    "At 9 am on 2026-12-16, ask Bob before MOCK-12 closes, as in n8n 2.42",
    "Ask 2 Approvers, one after the other",
    "Ask two Approvers before closing old tickets",
)
EVERY_TIME_WORDS = (
    "Close old tickets, and ask an Approver every time",
    "Always ask an Approver before closing old tickets",
    "Close old tickets with approval on each run",
    "Each time it runs, ask an Approver",
    "Bob must approve every ticket",
)
TYPED = Source("10", "typed", CAROL)
CHOSE_EVERY = Source(EVERY_TIME_VALUE, "chose", CAROL)
EARLIER: dict[str, tuple[int | None, Source]] = {
    "every time": (None, CHOSE_EVERY),
    "typed 10": (10, TYPED),
    "the usual number": (20, GUESS),
}


@pytest.mark.parametrize(
    "words",
    [*ABOUT_THE_APPROVAL, *NOTHING_TO_OFFER, *NO_NUMBER_FOR_IT, *EVERY_TIME_WORDS],
)
@pytest.mark.parametrize("before", [None, *EARLIER])
@pytest.mark.parametrize("drafter", ["writes it", "drops it", "leaves it"])
def test_safety_no_number_is_ever_one_nobody_gave(words: str, before: str | None, drafter: str):
    """A press, typing, n8n's editor and the usual number on a new step put a number on a step.
    Words and the drafter never do."""
    had, given = (20, GUESS) if before is None else EARLIER[before]
    said = [int(number) for number in re.findall(r"\d+", words)] or [35]
    for written in {"writes it": said, "drops it": [None], "leaves it": [had]}[drafter]:
        draft = resolve_old_incidents() if written is None else asks_above(written)
        earlier = resolve_old_incidents() if had is None else asks_above(had)
        [number], source = started(
            draft, words, None if before is None else (earlier, {NUMBER: given})
        )
        assert number is None or (number, source) == (had, given)


def asked_about(
    plan: WorkflowPlan, words: str, before: tuple[WorkflowPlan, Sources] | None = None
) -> tuple[int, ...]:
    """The numbers the card's question offers, or none when it asks nothing."""
    number, source = started(plan, words, before)
    if source is None or not source.offers:
        return ()
    assert number == [None]
    return source.offers


@pytest.mark.parametrize(("words", "number"), ABOUT_THE_APPROVAL.items())
def test_a_number_beside_an_approval_is_asked_about(words: str, number: int):
    assert asked_about(resolve_old_incidents(), words) == (number, 20)
    typed = (asks_above(10), {NUMBER: TYPED})
    assert asked_about(asks_above(10), words, typed) == tuple(dict.fromkeys([number, 10]))


@pytest.mark.parametrize("words", NOTHING_TO_OFFER)
def test_safety_a_number_code_can_t_read_or_use_is_asked_about_and_never_offered(words: str):
    assert asked_about(resolve_old_incidents(), words) == (20,)
    typed = (asks_above(10), {NUMBER: TYPED})
    assert asked_about(asks_above(10), words, typed) == (10,)


def test_a_number_the_drafter_read_in_the_words_is_asked_about_first():
    words = "Let Bob see it first above 30 tickets"
    assert asked_about(resolve_old_incidents(), words) == ()
    assert asked_about(asks_above(30), words) == (30, 20)
    many = "Close 5 of the 90 tickets, and ask an Approver above 30"
    assert asked_about(asks_above(30), many) == (30, 5, 20)
    assert asked_about(asks_above(20), "Ask Bob above 20 tickets") == (20,)


@pytest.mark.parametrize("words", [WORDS, *NO_NUMBER_FOR_IT])
def test_words_with_no_number_for_the_approval_raise_no_question(words: str):
    assert started(resolve_old_incidents(), words) == ([20], GUESS)
    for number, given in EARLIER.values():
        plan = asks_above(number) if number else resolve_old_incidents()
        assert started(plan, words, (plan, {NUMBER: given})) == ([number], given)


@pytest.mark.parametrize("words", EVERY_TIME_WORDS)
def test_words_that_ask_for_an_approval_every_time_are_theirs(words: str):
    every = Source(EVERY_TIME_VALUE, "words", CAROL)
    for plan in (resolve_old_incidents(), asks_above(35)):
        assert started(plan, words) == ([None], every)
        assert started(plan, words, (asks_above(10), {NUMBER: TYPED})) == ([None], every)
    assert started(release_check(), words) == ([None], None)


@pytest.mark.parametrize("words", ["Drop the limit", "Make it Tuesday"])
def test_a_number_the_drafter_took_away_or_changed_is_asked_about(words: str):
    """It may have understood the words, or only forgotten the number."""
    for number, given in ((10, TYPED), (20, GUESS)):
        before = (asks_above(number), {NUMBER: given})
        for plan in (resolve_old_incidents(), asks_above(35)):
            assert asked_about(plan, words, before) == (number,)


def test_a_number_put_as_a_limit_is_offered_first_and_never_left_out():
    """Only two numbers from the words are offered, and the box starts at the first. They once
    came in the words' order, so "above 30" could be left out for the 5 and the 90 before it."""
    many = "Close 5 of the 90 tickets, and ask an Approver above 30"
    assert asked_about(resolve_old_incidents(), many) == (30, 5, 20)
    days = "Set each bug with no update for 30 days to Low. Ask an Approver only above 50 tickets"
    assert asked_about(resolve_old_incidents(), days) == (50, 30, 20)
    projects = "Close the 3 oldest tickets in each of 12 projects. Ask an Approver above 25 tickets"
    assert asked_about(resolve_old_incidents(), projects) == (25, 3, 20)


def test_a_time_put_as_a_limit_is_not_taken_for_the_approval_s():
    words = "Close bugs untouched for over 30 days, and ask an Approver above 50 tickets"
    assert asked_about(resolve_old_incidents(), words) == (50, 30, 20)


def test_always_ask_wins_over_a_number_that_is_not_put_as_a_limit():
    """Every time asks the most, so the words are taken as they say it. A number put as a limit
    beside "always" is still asked about (ABOUT_THE_APPROVAL)."""
    every = Source(EVERY_TIME_VALUE, "words", CAROL)
    words = "Close tickets which were untouched for 30 days. Always ask for approval."
    for plan in (resolve_old_incidents(), asks_above(30)):
        assert started(plan, words) == ([None], every)


def test_a_question_nobody_answered_stays_through_a_change_in_the_chat():
    pending = Source(EVERY_TIME_VALUE, "words", CAROL, offers=(50, 20))
    before = (resolve_old_incidents(), {NUMBER: pending})
    for plan in (resolve_old_incidents(), asks_above(50)):
        assert asked_about(plan, "Make it Tuesday", before) == (50, 20)


def test_safety_a_step_before_our_own_changes_is_never_offered_the_usual_number():
    plan, words = release_check(), "Ask an Approver only above 50 records"
    assert asked_about(plan, words) == asked_about(asks_above(50, plan), words) == (50,)
    [step] = steps_of(laid(plan))
    typed = {number_id(step.name): TYPED}
    ten = asks_above(10, plan)
    assert started(ten, "Make it Tuesday", (ten, typed)) == ([10], TYPED)
    assert asked_about(plan, "Make it Tuesday", (ten, typed)) == (10,)
    usual = (asks_above(20), {NUMBER: GUESS})
    for redrafted in (plan, asks_above(20, plan)):
        assert started(redrafted, "Raise a ticket instead", usual) == ([None], None)


def test_safety_a_step_that_can_t_be_counted_gives_its_reason_and_asks_nothing():
    words = "Ask an Approver only above 50 records"
    for plan in (send_leavers(), asks_above(50, send_leavers())):
        assert started(plan, words) == ([None], None)


def test_a_change_in_the_chat_keeps_the_number_and_who_gave_it():
    typed = Source("50", "typed", CAROL)
    words = "Make it Tuesday"
    assert started(asks_above(50), words, (asks_above(50), {NUMBER: typed})) == ([50], typed)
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
    assert all(step.uncounted is None and not step.ours for step in steps)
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


def test_a_number_code_can_t_read_shows_as_every_time():
    [setting] = number_settings(laid(asks_above("={{ $json.many }}")), {})
    assert (setting.value, setting.source) == (EVERY_TIME_VALUE, None)


def read_from_n8n(before: WorkflowPlan, after: WorkflowPlan, sources: Sources) -> Sources:
    return numbers_read_back(before, after, sources, CAROL, steps_of(laid(after)))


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
        number_id("Ask Bob"): GUESS
    }


def asking_as(name: str, plan: WorkflowPlan) -> WorkflowPlan:
    """The plan with its Ask an Approver step under this name."""
    was = next(b.name for b in plan.blocks if b.type == TYPE_OF["ask"])
    return WorkflowPlan.model_validate_json(plan.model_dump_json().replace(was, name))


@pytest.mark.parametrize("name", [ASK, "Ask Bob"], ids=["same-name", "renamed"])
def test_safety_an_edit_in_n8n_never_leaves_the_usual_number_before_our_own_changes(name: str):
    """ADR 0061, section 6. In n8n the person put the step before what our blocks propose."""
    after = asks_above(20, asking_as(name, release_check()))
    steps = steps_of(laid(after))
    assert [step.ours for step in steps] == [True]

    sources = read_from_n8n(asks_above(20), after, {NUMBER: GUESS})

    assert sources == {}
    assert number_in(without_usual_numbers(after, sources, steps)) == [None]
    typed = {NUMBER: TYPED}
    kept = read_from_n8n(asks_above(10), asks_above(10, after), typed)
    assert list(kept.values()) == [TYPED]
    assert number_in(without_usual_numbers(asks_above(10, after), kept, steps)) == [10]


def test_safety_a_copy_made_in_n8n_never_carries_the_usual_number_before_our_own_changes():
    """The step copied is still there, or one a person typed the same number on is gone too."""
    copy = asks_above(20, asking_as("Ask an Approver1", release_check()))
    steps = steps_of(laid(copy))
    first = next(b for b in asks_above(20).blocks if b.name == ASK)
    still_there = copy.model_copy(update={"blocks": [*copy.blocks, first]})
    typed_too = asks_above(20)
    typed_too = typed_too.model_copy(
        update={"blocks": [first.model_copy(update={"name": "Ask Dan"}), *typed_too.blocks]}
    )
    typed = {number_id("Ask Dan"): Source("20", "typed", CAROL), NUMBER: GUESS}

    for before, after, sources in (
        (asks_above(20), still_there, {NUMBER: GUESS}),
        (typed_too, copy, typed),
    ):
        kept = numbers_read_back(before, after, sources, CAROL, steps)
        assert number_id("Ask an Approver1") not in kept
        numbers = number_in(without_usual_numbers(after, kept, steps))
        assert numbers[0] is None


def test_safety_a_copy_of_a_guess_stays_a_guess_until_a_later_edit_moves_it():
    """Two edits in n8n: the step is copied where a number counts, then put before our changes."""
    first = next(b for b in asks_above(20).blocks if b.name == ASK)
    copied = asks_above(20, asking_as("Ask an Approver1", resolve_old_incidents()))
    both = copied.model_copy(update={"blocks": [*copied.blocks, first]})

    once = numbers_read_back(asks_above(20), both, {NUMBER: GUESS}, CAROL, steps_of(laid(copied)))
    assert once[number_id("Ask an Approver1")] == GUESS

    moved = asks_above(20, asking_as("Ask an Approver1", release_check()))
    twice = read_from_n8n(both, moved, once)
    assert twice == {}
    assert number_in(without_usual_numbers(moved, twice, steps_of(laid(moved)))) == [None]


def test_safety_a_number_nobody_is_named_for_is_asked_about_at_the_next_change():
    """A draft from before this change may hold one, or one a fix lowered."""
    for given in ({}, {NUMBER: Source("80", "typed", CAROL)}):
        before = (asks_above(40), given)
        assert asked_about(asks_above(40), "Make it Tuesday", before) == (40,)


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
    assert (setting["typed"], setting["waits"]) == ("Another number", None)
    assert (view["asks_above"], view["asks_note"]) == (20, "At 20 or fewer, nobody is asked.")


async def asked_above_50(places_lab: PlacesLab) -> Any:
    words = f"{WORDS}. Ask an Approver only above 50 records"
    return await drafted_with(places_lab, asks_above(50), words)


async def test_safety_a_number_in_the_words_is_asked_about_before_the_draft_can_go(
    places_lab: PlacesLab,
):
    """WORDS holds 90 days too, and the drafter's 50 comes first."""
    view = await asked_above_50(places_lab)

    setting = number_of(view)
    assert (view["question"], view["needed"], setting["question"]) == (
        NUMBER,
        1,
        "When should “Ask an Approver” ask?",
    )
    assert (setting["mark"], setting["value"], setting["said"]) == ("needed", None, "Needed")
    assert setting["choices"] == [
        {"value": "every_time", "label": "Every time"},
        {"value": "50", "label": "Only above 50 records"},
        {"value": "90", "label": "Only above 90 records"},
        {"value": "20", "label": "Only above 20 records"},
    ]
    assert (setting["typed"], setting["number"]) == (
        "Another number",
        {"above": None, "start_at": 50},
    )
    assert (view["asks_above"], view["asks_note"]) == (None, None)
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, answer_first(1))
    assert view["report"]["needs_an_answer"] == 1
    refused = await places_lab.lab.deploy(view["drafted_id"], view["revision"])
    assert (refused.status_code, refused.json()["detail"]) == (409, answer_first(1))


@pytest.mark.parametrize(
    ("choice", "typed", "above", "how"),
    [
        ("50", None, 50, "chose"),
        ("every_time", None, None, "chose"),
        (None, "7", 7, "typed"),
    ],
)
async def test_an_answer_makes_it_theirs_and_the_draft_can_go(
    places_lab: PlacesLab, choice: str | None, typed: str | None, above: int | None, how: str
):
    view = await asked_above_50(places_lab)

    answered = await places_lab.lab.answer(view, NUMBER, "carol", choice=choice, typed=typed)

    setting = number_of(answered)
    assert (setting["mark"], setting["how"], setting["number"]["above"]) == ("filled", how, above)
    assert setting["choices"] == [{"value": "every_time", "label": "Every time"}]
    assert (answered["asks_above"], answered["needed"], answered["can_deploy"]) == (above, 0, True)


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
