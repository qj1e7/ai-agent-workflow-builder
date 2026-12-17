"""What the page of a stopped run says changed since the workflow last worked (#516, step 3), from
what the stores returned."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from platform_api.builder.asked_steps import system_called
from platform_api.builder.deploys import APPROVED_JIRA, TELL_NONE, SystemPlace
from platform_api.builder.key_sweep import SWEEP_EVERY
from platform_api.builder.what_changed import (
    NEVER_WORKED,
    Facts,
    RanVersion,
    WentLive,
    WhatChangedView,
    view_of,
    what_changed,
)
from platform_api.orchestration import (
    AI_MODEL,
    TELL_POSTS,
    AgentsRead,
    ConnectionSaved,
    Emptied,
    FarFrom,
    FieldGone,
    FieldRetyped,
    InputsCompared,
    N8nSilent,
    NoLongerEmpty,
    NotKept,
    NotRunThen,
    PointsTo,
    RenewalUnsure,
    Repointed,
    SavedPart,
    SaveNotRead,
)
from platform_api.shared import RunId
from tests.support import TEAM_ZONE

ZONE = ZoneInfo(TEAM_ZONE)
MONDAY = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)
TUESDAY = datetime(2026, 12, 15, 2, 20, tzinfo=UTC)
WEDNESDAY = datetime(2026, 12, 16, 1, 0, tzinfo=UTC)
"""The run that stopped, stopped then."""
THURSDAY = datetime(2026, 12, 17, 3, 0, tzinfo=UTC)
BEFORE = MONDAY - timedelta(days=3)
JIRA = SystemPlace("Jira", "https://jira.example.test", "bot@example.test")
GITHUB = SystemPlace("GitHub", "https://api.github.com", None)
SLACK = SystemPlace("Slack", "https://slack.com/api", None)
READ = {"name": "Read release", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2}


def workflow(*names: str, kind: str = "n8n-nodes-base.httpRequest") -> dict[str, Any]:
    nodes = [
        {
            "id": name,
            "name": name,
            "type": kind,
            "typeVersion": 4.2,
            "position": [0, 0],
            "parameters": {},
        }
        for name in names
    ]
    return {"name": "Release check", "nodes": nodes, "connections": {}, "settings": {}}


APPROVED = SystemPlace(APPROVED_JIRA, "https://jira.example.test", "writer@example.test")
CONFLUENCE = SystemPlace("Confluence", "https://wiki.example.test", "bot@example.test")
TEAMS = SystemPlace("Teams", "flow:a-mark", None, end="a1b2")
NO_TEAMS = SystemPlace("Teams", TELL_NONE, None)
NOWHERE = replace(JIRA, address=None)
MOVED = "https://moved.example.test"


def holding(*places: SystemPlace) -> dict[str, SystemPlace]:
    return {place.system: place for place in places}


VERSION_3 = RanVersion(3, workflow("Read release"), (JIRA, GITHUB), BEFORE)
SAME = Facts(
    since=MONDAY,
    until=WEDNESDAY,
    worked=VERSION_3,
    stopped=VERSION_3,
    went_live=(),
    saves=(),
    held=holding(JIRA, GITHUB),
    settings_only=frozenset(),
    calls="GitHub",
    inputs=InputsCompared(),
)


def using(*places: SystemPlace, held: Mapping[str, SystemPlace]) -> Facts:
    """The same version ran both times, and its record names these places."""
    ran = replace(VERSION_3, systems=places)
    return replace(SAME, worked=ran, stopped=ran, held=held)


def key_saved(by: str, at: datetime, was: SystemPlace, now: SystemPlace) -> ConnectionSaved:
    moved = Repointed(PointsTo(was.address, was.account), PointsTo(now.address, now.account))
    return ConnectionSaved("Jira", ("address", "key"), by, at, moved)


def shown(facts: Facts | None) -> WhatChangedView:
    return view_of(RunId("run_2"), what_changed(facts), ZONE)


def said(facts: Facts) -> list[tuple[str, str, list[str]]]:
    return [(change.kind, change.words, change.details) for change in shown(facts).changes]


def test_a_workflow_that_never_worked_has_nothing_to_compare():
    view = shown(None)
    assert (view.state, view.words, view.changes) == ("never_worked", NEVER_WORKED, [])


def test_nothing_recorded_says_so_and_points_at_the_other_system():
    view = shown(SAME)
    assert (view.state, view.changes, view.not_checked) == ("nothing_recorded", [], [])
    assert view.words == (
        "Nothing we record changed since it last worked on 14 Dec, 09:00. Check GitHub next."
    )
    assert shown(replace(SAME, calls=None)).words.endswith(" Check the other system next.")


def test_a_new_version_says_who_put_it_live_when_and_which_steps_differ():
    now = RanVersion(5, workflow("Read release", "Tidy up"), VERSION_3.systems, TUESDAY)
    live = (
        WentLive(5, TUESDAY, "Carol", "deployed"),
        WentLive(4, MONDAY, "Alice", "saved_its_schedule"),
    )
    facts = replace(SAME, stopped=now, went_live=live)
    assert said(facts) == [
        (
            "new_version",
            "Version 5 went live on 15 Dec, 10:20. Carol deployed it.",
            [
                "Added “Tidy up”.",
                "Version 4 went live on 14 Dec, 09:00. Alice saved its schedule.",
            ],
        )
    ]
    assert shown(facts).words == "It last worked on 14 Dec, 09:00."


def test_a_version_no_record_names_is_still_a_change():
    facts = replace(SAME, stopped=replace(VERSION_3, number=4))
    assert said(facts) == [
        (
            "new_version",
            "It ran version 4. Version 3 ran when it last worked.",
            ["No change to its blocks."],
        )
    ]


def test_steps_no_longer_kept_are_unknown_never_the_same():
    facts = replace(SAME, stopped=RanVersion(4, None, VERSION_3.systems, TUESDAY))
    view = shown(facts)
    assert view.changes[0].details == []
    assert view.not_checked == ["We no longer have version 4’s steps, so we can’t compare them."]


@pytest.mark.parametrize(
    ("save", "words"),
    [
        (
            ConnectionSaved("Jira", ("key",), "Carol", TUESDAY),
            "Jira’s key was renewed on 15 Dec, 10:20, by Carol.",
        ),
        (
            ConnectionSaved("Jira", ("address", "account", "key"), "Carol", TUESDAY),
            "Jira’s address, account and key were changed on 15 Dec, 10:20, by Carol.",
        ),
        (
            ConnectionSaved("Jira", (), "Alice, acting as Carol", TUESDAY),
            "Jira was added on 15 Dec, 10:20, by Alice, acting as Carol.",
        ),
        (
            ConnectionSaved("Jira", ("key",), None, TUESDAY),
            "Jira’s key was renewed on 15 Dec, 10:20.",
        ),
    ],
)
def test_a_saved_connection_says_what_changed_who_and_when(save: ConnectionSaved, words: str):
    assert said(replace(SAME, saves=(save,))) == [("connection", words, [])]


def test_only_connections_the_workflow_uses_are_said():
    elsewhere = (
        ConnectionSaved("Slack", ("key",), "Carol", TUESDAY),
        ConnectionSaved(TELL_POSTS, ("address",), "Carol", TUESDAY),
        ConnectionSaved(AI_MODEL, ("settings",), "Carol", TUESDAY),
    )
    assert shown(replace(SAME, saves=elsewhere)).state == "nothing_recorded"


def test_a_tell_goes_by_the_teams_posts_and_an_agent_by_the_ai_model():
    agent = workflow("Version checker", kind="CUSTOM.wabAgent")
    posts = replace(TEAMS, system="Teams and email")
    uses = replace(VERSION_3, document=agent, systems=(posts,))
    facts = replace(SAME, stopped=uses, held=holding(posts))
    saved = (
        ConnectionSaved(TELL_POSTS, ("address",), "Carol", TUESDAY),
        ConnectionSaved(AI_MODEL, ("settings",), "Bob", TUESDAY),
    )
    assert [words for _, words, _ in said(replace(facts, saves=saved))] == [
        "Teams posts’ address was changed on 15 Dec, 10:20, by Carol.",
        "The AI model’s settings were changed on 15 Dec, 10:20, by Bob.",
    ]


def test_the_newest_of_the_same_saves_is_said_once():
    saved = (
        ConnectionSaved("Jira", ("key",), "Carol", TUESDAY),
        ConnectionSaved("Jira", ("key",), "Alice", MONDAY),
    )
    assert [words for _, words, _ in said(replace(SAME, saves=saved))] == [
        "Jira’s key was renewed on 15 Dec, 10:20, by Carol."
    ]


NO_RECORD_OF_WHEN = "We have no record of when."


@pytest.mark.parametrize(
    ("recorded", "now", "words"),
    [
        (
            JIRA,
            replace(JIRA, address=MOVED),
            "Jira’s address was changed in the platform’s settings.",
        ),
        (
            CONFLUENCE,
            replace(CONFLUENCE, address=MOVED, account="robot@example.test"),
            "Confluence’s address and account were changed in the platform’s settings.",
        ),
        (
            APPROVED,
            replace(APPROVED, address=MOVED),
            "Jira’s address for approved changes was changed in the platform’s settings.",
        ),
        (
            TEAMS,
            replace(TEAMS, address="flow:another-mark", end="c3d4"),
            "Teams posts’ address was changed in the platform’s settings.",
        ),
        (TEAMS, NO_TEAMS, "Teams posts’ address was changed in the platform’s settings."),
        (SLACK, None, "Slack’s key was removed from the platform’s settings."),
    ],
)
def test_a_place_no_save_moved_was_moved_by_the_platform_s_settings(
    recorded: SystemPlace, now: SystemPlace | None, words: str
):
    """A restart takes new settings with no line in the settings history, so nobody is named."""
    facts = using(recorded, held={} if now is None else holding(now))
    assert said(facts) == [("connection", f"{words} {NO_RECORD_OF_WHEN}", [])]


def test_a_place_deployed_again_since_is_still_a_change():
    then = replace(VERSION_3, systems=(JIRA,))
    moved = replace(JIRA, address=MOVED)
    now = RanVersion(3, VERSION_3.document, (moved,), TUESDAY)
    facts = replace(SAME, worked=then, stopped=now, held=holding(JIRA))
    assert [words for _, words, _ in said(facts)] == [
        f"Jira’s address was changed in the platform’s settings. {NO_RECORD_OF_WHEN}"
    ]


def test_a_person_s_move_is_never_said_as_the_platform_s_settings():
    moved = replace(JIRA, address=MOVED)
    facts = using(JIRA, held=holding(moved))
    for at, shows in ((TUESDAY, 1), (THURSDAY, 0)):
        saves = (key_saved("Carol", at, JIRA, moved),)
        assert len(said(replace(facts, saves=saves))) == shows, (
            "after the stop, it explains nothing"
        )
    deployed_again = replace(facts.stopped, systems=(moved,), described_at=WEDNESDAY)
    saves = (key_saved("Carol", TUESDAY, JIRA, moved),)
    assert [words for _, words, _ in said(replace(facts, stopped=deployed_again, saves=saves))] == [
        "Jira’s address and key were changed on 15 Dec, 10:20, by Carol."
    ]


def test_a_key_an_admin_removed_names_who_and_when_and_leaves_nothing_unknown():
    """ADR 0080. Nothing holds the place after, and the removal alone says why."""
    nowhere = SystemPlace("Slack", None, None, removals=1)
    was = PointsTo(SLACK.address, SLACK.account)
    saved = ConnectionSaved("Slack", ("removed",), "Carol", TUESDAY, Repointed(was, None))
    facts = replace(using(SLACK, held=holding(nowhere)), saves=(saved,))
    assert said(facts) == [
        ("connection", "Slack’s key was removed on 15 Dec, 10:20, by Carol.", [])
    ]
    assert (shown(facts).state, shown(facts).not_checked) == ("changed", [])


@pytest.mark.parametrize("put_right", [TUESDAY, THURSDAY])
def test_a_place_the_settings_moved_is_said_once_a_person_put_it_right(put_right: datetime):
    moved = replace(JIRA, address=MOVED)
    saves = (key_saved("Carol", put_right, moved, JIRA),)
    words = [words for _, words, _ in said(replace(using(JIRA, held=holding(JIRA)), saves=saves))]
    assert words[-1] == (
        f"Jira’s address was changed in the platform’s settings. {NO_RECORD_OF_WHEN}"
    )


def test_a_place_the_settings_moved_after_a_save_that_followed_the_stop_is_left_out():
    moved = replace(JIRA, address=MOVED)
    saves = (key_saved("Carol", THURSDAY, JIRA, JIRA),)
    facts = replace(using(JIRA, held=holding(moved)), saves=saves)
    assert shown(facts).state == "nothing_recorded"


def by_settings(*parts: SavedPart, at: datetime) -> ConnectionSaved:
    """What the platform's settings did to GitHub's key. No parts means they added it."""
    moved = Repointed(PointsTo(None), None) if parts == ("removed",) else None
    return ConnectionSaved("GitHub", parts, None, at, moved, in_settings=True)


ADDED = "GitHub’s key was added in the platform’s settings"
RENEWED = "GitHub’s key was renewed in the platform’s settings"
REMOVED = "GitHub’s key was removed from the platform’s settings"


@pytest.mark.parametrize(
    ("save", "words"),
    [
        (by_settings(at=TUESDAY), f"{ADDED} on 15 Dec, 10:20."),
        (by_settings("key", at=TUESDAY), f"{RENEWED} on 15 Dec, 10:20."),
        (by_settings("removed", at=TUESDAY), f"{REMOVED} on 15 Dec, 10:20."),
        (by_settings("key", at=WEDNESDAY + SWEEP_EVERY), f"{RENEWED} on 16 Dec, 09:01."),
    ],
    ids=["added", "renewed", "removed", "renewed, as the next sweep notes it"],
)
def test_a_key_the_platform_s_settings_changed_says_when_and_names_nobody(
    save: ConnectionSaved, words: str
):
    assert said(replace(SAME, saves=(save,))) == [("connection", words, [])]


@pytest.mark.parametrize(
    ("saves", "words"),
    [
        (
            (by_settings("removed", at=WEDNESDAY + SWEEP_EVERY),),
            f"{REMOVED} on 16 Dec, 09:01",
        ),
        (
            (by_settings("key", at=THURSDAY + SWEEP_EVERY), by_settings("key", at=THURSDAY)),
            f"{RENEWED} on 17 Dec, 11:00",
        ),
    ],
    ids=["removed", "renewed twice"],
)
def test_a_key_the_settings_took_or_replaced_after_the_stop_is_unknown(
    saves: tuple[ConnectionSaved, ...], words: str
):
    """The old key may have stopped working before the settings changed it."""
    view = shown(replace(SAME, saves=saves))
    assert (view.state, view.changes, view.not_checked) == (
        "unknown",
        [],
        [f"{words}, after this run stopped, so we can’t tell if it matters here."],
    )


def test_a_key_the_settings_added_after_the_stop_is_no_cause():
    facts = replace(SAME, saves=(by_settings(at=THURSDAY),))
    assert shown(facts).state == "nothing_recorded"


def test_a_settings_key_the_workflow_doesn_t_use_is_not_said():
    saves = tuple(
        replace(by_settings("key", at=at), connection="Slack") for at in (TUESDAY, THURSDAY)
    )
    assert shown(replace(SAME, saves=saves)).state == "nothing_recorded"


def test_a_person_s_renewal_and_the_settings_own_are_both_said():
    """Carol's took the place of the one the settings gave."""
    saves = (
        ConnectionSaved("GitHub", ("key",), "Carol", TUESDAY + SWEEP_EVERY),
        by_settings("key", at=TUESDAY),
    )
    assert [words for _, words, _ in said(replace(SAME, saves=saves))] == [
        "GitHub’s key was renewed on 15 Dec, 10:21, by Carol.",
        f"{RENEWED} on 15 Dec, 10:20.",
    ]


def test_a_key_the_platform_can_t_compare_is_unknown_and_said_once():
    saves = tuple(RenewalUnsure("GitHub", None, at) for at in (THURSDAY, TUESDAY))
    view = shown(replace(SAME, saves=saves))
    assert (view.state, view.not_checked) == (
        "unknown",
        ["We can’t tell if GitHub’s key was renewed in the platform’s settings."],
    )
    other = tuple(replace(save, connection="Slack") for save in saves)
    assert shown(replace(SAME, saves=other)).state == "nothing_recorded"


FLOW_NOT_NOTED = (
    "We don’t record when the Teams flow’s address is renewed in the platform’s settings. "
    "Check Teams next."
)


@pytest.mark.parametrize(
    ("used", "calls", "words"),
    [
        (
            CONFLUENCE,
            "Confluence",
            "We don’t record when Confluence’s key is renewed in the platform’s settings. "
            "Check Confluence next.",
        ),
        (
            APPROVED,
            "Jira",
            "We don’t record when Jira’s key for approved changes is renewed in the platform’s "
            "settings. Check Jira next.",
        ),
        (
            JIRA,
            "Jira",
            "We don’t record when Jira’s key is renewed in the platform’s settings. "
            "Check Jira next.",
        ),
        (TEAMS, "Teams", FLOW_NOT_NOTED),
        (replace(TEAMS, system="email"), "email", FLOW_NOT_NOTED),
    ],
)
def test_a_stop_at_a_system_whose_key_nothing_notes_is_unknown(
    used: SystemPlace, calls: str, words: str
):
    given = replace(
        using(used, GITHUB, held=holding(used, GITHUB)),
        calls=calls,
        settings_only=frozenset({used.system}),
    )
    view = shown(given)
    assert (view.state, view.not_checked) == ("unknown", [words])
    assert shown(replace(given, calls="GitHub")).state == "nothing_recorded"
    saved = replace(given, settings_only=frozenset())
    assert shown(saved).state == "nothing_recorded", "one a person saved, or a sweep notes"


def test_a_jira_with_no_key_of_its_own_is_said_once():
    """Our reads then sign in as the account that makes approved changes, so it is one key."""
    facts = replace(
        using(APPROVED, JIRA, held=holding(APPROVED, JIRA)),
        calls="Jira",
        settings_only=frozenset({APPROVED.system, JIRA.system}),
    )
    assert shown(facts).not_checked == [
        "We don’t record when Jira’s key is renewed in the platform’s settings. Check Jira next."
    ]


@pytest.mark.parametrize(
    ("save", "words"),
    [
        (
            SaveNotRead(None, "Carol", TUESDAY),
            "Carol saved a change in Settings on 15 Dec, 10:20 that we can’t read, so we can’t "
            "tell if it matters here.",
        ),
        (
            SaveNotRead(TELL_POSTS, None, TUESDAY),
            "Someone renewed a Teams flow’s address on 15 Dec, 10:20, and we can’t tell if it was "
            "the one for Teams posts.",
        ),
    ],
)
def test_a_save_nobody_can_read_is_unknown(save: SaveNotRead, words: str):
    facts = replace(using(TEAMS, held=holding(TEAMS)), saves=(save,))
    view = shown(facts)
    assert (view.state, view.not_checked) == ("unknown", [words])
    assert shown(replace(facts, until=MONDAY)).state == "nothing_recorded", "it came after the stop"


def test_a_renewed_flow_matters_only_to_a_workflow_that_posts_in_teams():
    facts = replace(SAME, saves=(SaveNotRead(TELL_POSTS, "Carol", TUESDAY),))
    assert shown(facts).state == "nothing_recorded"


def test_a_moved_place_beside_a_save_nobody_can_read_blames_nothing():
    facts = using(JIRA, held=holding(replace(JIRA, address=MOVED)))
    view = shown(replace(facts, saves=(SaveNotRead(None, "Carol", TUESDAY),)))
    assert view.changes[0].words == (
        "Jira’s address was changed. We have no record of who changed it, or when."
    )


@pytest.mark.parametrize("named", [4, 3])
def test_a_changed_model_is_unknown_once_the_version_s_steps_are_gone(named: int):
    """With the same version there are no steps to compare, so only this says it."""
    facts = replace(
        SAME,
        stopped=replace(VERSION_3, number=named, document=None),
        saves=(ConnectionSaved(AI_MODEL, ("settings",), "Bob", TUESDAY),),
    )
    assert shown(facts).not_checked[-1] == (
        "The AI model’s settings were changed on 15 Dec, 10:20, by Bob. We no longer have version "
        f"{named}’s steps, so we can’t tell if it uses the model."
    )
    assert shown(replace(facts, saves=())).state == (
        "changed" if named == 4 else "nothing_recorded"
    )


@pytest.mark.parametrize(
    "facts",
    [
        using(NOWHERE, held=holding(JIRA)),
        using(JIRA, held=holding(NOWHERE)),
        replace(
            using(JIRA, held=holding(JIRA)),
            stopped=replace(VERSION_3, systems=(NOWHERE,), described_at=TUESDAY),
        ),
    ],
)
def test_a_place_nothing_keeps_is_unknown(facts: Facts):
    view = shown(facts)
    assert (view.state, view.not_checked) == (
        "unknown",
        ["We have no record of where “Jira” pointed, so we can’t check it."],
    )


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (Emptied("Read", 14), "“Read” passed on no records. Last time it passed on 14."),
        (NoLongerEmpty("Read", 1), "“Read” passed on 1 record. Last time it passed on none."),
        (FarFrom("Read", 120, 3), "“Read” passed on 3 records. Last time it passed on 120."),
        (FieldGone("Read", "tag"), "“Read” no longer passes on “tag”, which a step uses."),
        (
            FieldRetyped("Read", "tag", "text", "a number"),
            "“Read” now passes on “tag” as a number. Last time it was text.",
        ),
    ],
)
def test_a_different_input_says_which_step_and_how(change: Any, words: str):
    assert said(replace(SAME, inputs=InputsCompared((change,)))) == [("input", words, [])]


@pytest.mark.parametrize(
    ("unknown", "words"),
    [
        (N8nSilent(), "n8n didn’t answer, so we can’t compare what its steps passed on."),
        (
            NotKept("worked"),
            "n8n no longer has the run that worked, so we can’t compare what its steps passed on.",
        ),
        (
            NotKept("stopped"),
            "n8n no longer has this run, so we can’t compare what its steps passed on.",
        ),
        (NotRunThen("Read"), "“Read” didn’t run when it last worked, so we can’t compare it."),
        (AgentsRead("Checker"), "“Checker” is an agent, and we don’t keep what it read."),
    ],
)
def test_what_could_not_be_checked_is_never_said_as_nothing_changed(unknown: Any, words: str):
    view = shown(replace(SAME, inputs=InputsCompared(unknown=(unknown,))))
    assert view.state == "unknown"
    assert view.words == (
        "We found no change since it last worked on 14 Dec, 09:00, but we couldn’t check "
        "everything."
    )
    assert view.not_checked == [words]


def test_systems_no_record_names_are_unknown():
    nowhere = replace(VERSION_3, systems=None)
    for facts, words in (
        (
            replace(SAME, stopped=nowhere),
            "We have no record of the systems it uses, so we can’t check its connections.",
        ),
        (
            replace(SAME, worked=nowhere),
            "We have no record of the systems it used when it last worked, so we can’t tell if one "
            "moved.",
        ),
    ):
        view = shown(facts)
        assert (view.state, view.not_checked) == ("unknown", [words])


def test_a_change_found_still_says_what_could_not_be_checked():
    inputs = InputsCompared((Emptied("Read", 2),), unknown=(AgentsRead("Checker"),))
    view = shown(replace(SAME, inputs=inputs))
    assert (view.state, len(view.changes), len(view.not_checked)) == ("changed", 1, 1)


@pytest.mark.parametrize(
    ("blocks", "words"),
    [
        (("A",), "It stopped before “A” passed anything on, so there’s nothing to compare."),
        (
            ("A", "B", "C", "D", "E"),
            "It stopped before “A”, “B”, “C” and 2 more passed anything on, so there’s nothing to "
            "compare.",
        ),
    ],
)
def test_a_run_that_stopped_before_it_read_has_nothing_to_compare(
    blocks: tuple[str, ...], words: str
):
    view = shown(replace(SAME, inputs=InputsCompared(not_reached=blocks)))
    assert (view.state, view.not_checked) == ("nothing_recorded", [words])


def step(kind: str, **parameters: object) -> dict[str, Any]:
    found = workflow("A step", kind=kind)
    found["nodes"][0]["parameters"] = parameters
    return found


@pytest.mark.parametrize(
    ("document", "system"),
    [
        (step("CUSTOM.wabRead", source="confluence_page"), "Confluence"),
        (step("CUSTOM.wabTell", where="channel"), "Teams"),
        (step("CUSTOM.wabMakeApprovedChanges"), "Jira"),
        (step("n8n-nodes-base.slack", resource="message"), "Slack"),
        (
            step("n8n-nodes-base.httpRequest", url="https://status.example.test/api"),
            "status.example.test",
        ),
        (step("n8n-nodes-base.httpRequest", url="={{ $json.url }}"), None),
        (step("n8n-nodes-base.noOp"), None),
        (workflow("Another step"), None),
    ],
)
def test_the_system_a_stopped_step_calls_is_named(document: dict[str, Any], system: str | None):
    assert system_called(document, "A step") == system
