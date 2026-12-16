"""What the page of a stopped run says changed since the workflow last worked (#516, step 3), from
what the stores returned."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from platform_api.builder.deploys import APPROVED_JIRA, SystemPlace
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
)
from platform_api.shared import RunId
from tests.support import TEAM_ZONE

ZONE = ZoneInfo(TEAM_ZONE)
MONDAY = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)
TUESDAY = datetime(2026, 12, 15, 2, 20, tzinfo=UTC)
JIRA = SystemPlace("Jira", "https://jira.example.test", "bot@example.test")
GITHUB = SystemPlace("GitHub", "https://api.github.com", None)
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


VERSION_3 = RanVersion(3, workflow("Read release"), (JIRA, GITHUB))
SAME = Facts(MONDAY, VERSION_3, VERSION_3, (), (), InputsCompared())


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
        "Nothing we record changed since it last worked on 14 Dec, 09:00. "
        "Check the other system next."
    )


def test_a_new_version_says_who_put_it_live_when_and_which_steps_differ():
    now = RanVersion(5, workflow("Read release", "Tidy up"), VERSION_3.systems)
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
    facts = replace(SAME, stopped=RanVersion(4, None, VERSION_3.systems))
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
    assert said(replace(SAME, saved=(save,))) == [("connection", words, [])]


def test_only_connections_the_workflow_uses_are_said():
    elsewhere = (
        ConnectionSaved("Slack", ("key",), "Carol", TUESDAY),
        ConnectionSaved(TELL_POSTS, ("address",), "Carol", TUESDAY),
        ConnectionSaved(AI_MODEL, ("settings",), "Carol", TUESDAY),
    )
    assert shown(replace(SAME, saved=elsewhere)).state == "nothing_recorded"


def test_a_tell_goes_by_the_teams_posts_and_an_agent_by_the_ai_model():
    agent = workflow("Version checker", kind="CUSTOM.wabAgent")
    uses = RanVersion(3, agent, (SystemPlace("Teams and email", "mark", None),))
    saved = (
        ConnectionSaved(TELL_POSTS, ("address",), "Carol", TUESDAY),
        ConnectionSaved(AI_MODEL, ("settings",), "Bob", TUESDAY),
    )
    assert [words for _, words, _ in said(replace(SAME, stopped=uses, saved=saved))] == [
        "Teams posts’ address was changed on 15 Dec, 10:20, by Carol.",
        "The AI model’s settings were changed on 15 Dec, 10:20, by Bob.",
    ]


def test_the_newest_of_the_same_saves_is_said_once():
    saved = (
        ConnectionSaved("Jira", ("key",), "Carol", TUESDAY),
        ConnectionSaved("Jira", ("key",), "Alice", MONDAY),
    )
    assert [words for _, words, _ in said(replace(SAME, saved=saved))] == [
        "Jira’s key was renewed on 15 Dec, 10:20, by Carol."
    ]


def test_a_place_only_the_deploy_records_show_as_changed_names_nobody():
    """Where approved Jira changes go is set with the platform, so no history line says who."""
    writer = SystemPlace(APPROVED_JIRA, "https://old.example.test", "bot@example.test")
    then = replace(VERSION_3, systems=(writer,))
    now = replace(VERSION_3, systems=(replace(writer, address="https://new.example.test"),))
    assert said(replace(SAME, worked=then, stopped=now)) == [
        (
            "connection",
            "Jira’s address was changed. We have no record of who changed it, or when.",
            [],
        )
    ]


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
    facts = replace(SAME, stopped=replace(VERSION_3, systems=None))
    view = shown(facts)
    assert (view.state, view.not_checked) == (
        "unknown",
        ["We have no record of the systems it uses, so we can’t check its connections."],
    )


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
