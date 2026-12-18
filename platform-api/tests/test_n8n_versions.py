"""The versions sweep, roll back and Add the yes back (ENGINE-PLAN 2.5, D5, D7; ADR 0058,
decision 5): a workflow changed in n8n outside the platform is turned off and marked with what
changed, and the change is never kept as a version; a version the platform wrote is never
flagged; only a safe version is put back in use, under the version compare; every author of a
workflow a version puts back joins its runs; a delete cancels the open request, then archives
and deletes in n8n; a workflow deleted in n8n keeps its runs and versions."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from platform_api.builder import Builder
from platform_api.builder.beside_deploys import Trying, WentLive
from platform_api.builder.checks_before_deploy import Places
from platform_api.builder.deploys import HeldNow, Systems, counted_for
from platform_api.builder.layout import LayoutPlan, release_check, schedule_rule
from platform_api.builder.lifecycle_http import NOT_APPROVED
from platform_api.builder.models import RepublishIn, ScheduleSaveIn, WatchlistView
from platform_api.builder.service import NO_START, TURNED_OFF
from platform_api.builder.sweep import ASKED_GAP, UNNAMED, Drifted, Regraded, VersionsSweep
from platform_api.builder.use_case_simulations import UseCaseSimulations
from platform_api.builder.versions import (
    NO_CHANGE,
    SHOWN_SETTINGS,
    Held,
    Made,
    Publication,
    add_version,
    changes_between,
    run_digest,
    schedule_of,
)
from platform_api.builder.watchlist import MovedToN8n
from platform_api.db import Database
from platform_api.orchestration import (
    GRADING_RULES,
    ChangedInN8n,
    KnownOptions,
    N8nError,
    N8nWorkflow,
    Schedule,
    grade,
)
from platform_api.orchestration.n8n_blocks import plain_type
from platform_api.orchestration.n8n_calls import (
    VERSION_FAILED,
    ExecutionFacts,
    OwnWorkflow,
    decide_link,
)
from platform_api.orchestration.n8n_schedule import SCHEDULE_TRIGGER
from platform_api.orchestration.pack_defaults import PACK
from platform_api.orchestration.schedule import DAYS
from platform_api.shared import UseCaseId, UserId
from tests.fake_n8n import FakeN8n
from tests.support import ALICE, CAROL, NOW, TEAM_ZONE
from tests.test_builder_lifecycle import Lab, ModelConnected, start_run
from tests.test_drafted_workflows import HELD
from tests.test_n8n_builder import ERROR_WORKFLOW, WRITES, Drafts, N8nLab, as_linked, lab
from tests.test_n8n_lifecycle import Workflows, made, move, version_row
from tests.test_watchlist_n8n import Starts, World, watchlist_before_the_move, world

pytestmark = pytest.mark.anyio

__all__ = ["lab", "world"]

DAVE_IN_N8N = "n8n-user-dave"
DAVE = UserId("dave")
CHANGED_SINCE = "Changed again since, in n8n. Nothing was saved."


@dataclass
class Accounts:
    people: dict[str, UserId] = field(default_factory=lambda: {DAVE_IN_N8N: DAVE})

    async def people_by_n8n_user(self) -> Mapping[str, UserId]:
        return self.people


@dataclass
class Requests:
    """The orchestrator's cancel, recorded with how far n8n had got when it was asked."""

    n8n: FakeN8n
    cancelled: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])

    async def cancel_for_deleted(self, use_case_id: UseCaseId) -> int:
        self.cancelled.append((use_case_id, len(self.n8n.calls)))
        return 1


AGAIN = " Save its schedule again, or change its time zone in n8n."
"""What every time zone finding says to do."""


@dataclass
class Versions:
    own: N8nLab
    accounts: Accounts
    requests: Requests

    @property
    def n8n(self) -> FakeN8n:
        return self.own.n8n

    @property
    def builder(self) -> Builder:
        return self.own.lab.builder

    async def sweep(self) -> int:
        assert self.builder.sweep is not None
        return len(await self.builder.sweep.sweep())

    async def call(self, user: str, method: str, path: str, body: Any = None) -> Any:
        return await self.own.lab.call(user, method, path, body)

    async def view(self, use_case_id: str) -> dict[str, Any]:
        return (await self.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")).json()

    async def rollback(self, user: str, use_case_id: str, to: int, in_use: int | None) -> Any:
        path = f"/api/v1/use-cases/{use_case_id}/versions/{to}/rollback"
        return await self.call(user, "POST", path, {"via": "page", "in_use": in_use})

    async def parties(self, use_case_id: str, version: int, workflow_id: str) -> set[UserId]:
        row = await version_row(self.own, use_case_id, version)
        facts = self.own.lab.builder.facts
        ran = await as_linked(self.own.lab.h.db, facts, workflow_id, row["n8n_version_id"])
        assert ran is not None
        return set(ran.parties)


def on_n8n(
    lab: Lab,
    n8n: FakeN8n,
    requests: Requests,
    zone: str = TEAM_ZONE,
    simulations: UseCaseSimulations | None = None,
    systems: Systems | None = None,
    places: Places | None = None,
) -> None:
    lab.builder = Builder(
        lab.h.db,
        lab.h.orchestrator,
        lab.app.state.watchlist,
        "https://portal.example",
        ModelConnected(),
        n8n=Workflows(n8n, lab.h.db),
        writes=WRITES,
        requests=requests,
        time_zone=ZoneInfo(zone),
        simulations=simulations,
        systems=systems or HeldNow(HELD),
        places=places,
    )
    lab.app.state.builder = lab.builder


@pytest.fixture
async def v(lab: Lab) -> AsyncIterator[Versions]:
    n8n = FakeN8n()
    accounts, requests = Accounts(), Requests(n8n)
    on_n8n(lab, n8n, requests)
    yield Versions(N8nLab(lab, n8n), accounts, requests)


def without_yes(workflow: dict[str, Any]) -> None:
    """Deletes Ask an Approver in n8n's editor and joins the block before it to the write."""
    connections: dict[str, Any] = workflow["connections"]
    write = connections.pop("Ask an Approver")["main"][1][0]["node"]
    workflow["nodes"] = [n for n in workflow["nodes"] if n["name"] != "Ask an Approver"]
    for outputs in connections.values():
        for targets in outputs["main"]:
            for target in targets:
                if target["node"] == "Ask an Approver":
                    target["node"] = write


def adding(node_type: str) -> Callable[[dict[str, Any]], None]:
    """Adds a block and joins it after Read release, so a run reaches it (a block nothing connects
    to is a stop of its own)."""

    def change(workflow: dict[str, Any]) -> None:
        after = "Read release"
        workflow["nodes"].append(
            {"name": "Added in n8n", "type": node_type, "parameters": {}, "position": [0, 0]}
        )
        joined = workflow["connections"].setdefault(after, {}).setdefault("main", [[]])
        joined[0].append({"node": "Added in n8n", "type": "main", "index": 0})

    return change


def at_seven_thirty(workflow: dict[str, Any]) -> None:
    for node in workflow["nodes"]:
        if node["type"] == "n8n-nodes-base.scheduleTrigger":
            node["parameters"] = schedule_rule(Schedule("every_day", "07:30", TEAM_ZONE))


async def kept_as_published_in_n8n(
    db: Database,
    n8n: FakeN8n,
    known: KnownOptions,
    use_case_id: str,
    workflow_id: str,
    change: Callable[[dict[str, Any]], None],
    by: str,
    person: UserId | None,
) -> int:
    """A version published in n8n's editor, kept as the versions sweep kept one until the drift
    check replaced adoption (ADR 0058, decision 5). Teams' records still hold such versions, so
    they still roll back, take the yes back, keep their authors and show what they run."""
    live = n8n.publish_as(workflow_id, by, change)
    document = await Workflows(n8n, db).kept(workflow_id, live)
    assert document is not None
    graded = grade(document, ERROR_WORKFLOW, TEAM_ZONE, known)
    findings = tuple(f.text for f in graded.findings)
    async with db.transaction("builder") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT current_version FROM builder.use_cases WHERE use_case_id = %s FOR UPDATE",
                (use_case_id,),
            )
        ).fetchone()
        assert row is not None
        newest = row["current_version"]
        return await add_version(
            uow,
            use_case_id,
            newest,
            newest,
            Held(live, document, graded.grade, findings),
            Made("published_in_n8n", None, None),
            Publication(person, "n8n"),
            (),
            n8n.workflows[workflow_id]["versionId"],
        )


async def on_and_changed(
    v: Versions,
    change: Callable[[dict[str, Any]], None] = without_yes,
    by: str = DAVE_IN_N8N,
    **made_with: Any,
) -> tuple[str, str]:
    """On, with version 2 published in n8n by `by` and kept before the drift check."""
    use_case_id, workflow_id = await made(v.own, on=True, **made_with)
    known = await v.builder.facts.known()
    person = v.accounts.people.get(by)
    db = v.own.lab.h.db
    await kept_as_published_in_n8n(db, v.n8n, known, use_case_id, workflow_id, change, by, person)
    assert await v.sweep() == 0, "n8n runs the version kept"
    return use_case_id, workflow_id


async def as_if_deployed(v: Versions, use_case_id: str, version: int) -> None:
    """A record that counts for the version, as Deploy to live writes for a version with a
    write and no Ask before it, which runs with a risk note (DG10)."""
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approved_by, version, n8n_workflow_id, n8n_version_id, settings,"
            " run_digest, systems, writes) SELECT 'dep_as_if_' || v.version, v.use_case_id,"
            " 'on', 'alice', %s, 'asked', 'bob', v.version, u.n8n_workflow_id, v.n8n_version_id,"
            " v.document -> 'settings', v.digest, '[]', '[]' FROM builder.use_case_versions v"
            " JOIN builder.use_cases u ON u.use_case_id = v.use_case_id"
            " WHERE v.use_case_id = %s AND v.version = %s",
            (uow.now, use_case_id, version),
        )


async def changed_in_n8n(
    v: Versions, change: Callable[[dict[str, Any]], None] = without_yes, **made_with: Any
) -> tuple[str, str, Drifted]:
    """On, then changed and published in n8n's editor, and found by the next look."""
    use_case_id, workflow_id = await made(v.own, on=True, **made_with)
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, change)
    assert v.builder.sweep is not None
    [drifted] = await v.builder.sweep.sweep()
    assert isinstance(drifted, Drifted)
    return use_case_id, workflow_id, drifted


@pytest.mark.parametrize("day", DAYS)
def test_the_schedule_is_read_back_from_the_rule_the_planner_lays_out(day: str):
    schedule = Schedule(day, "07:30", TEAM_ZONE)  # type: ignore[arg-type]
    trigger = {"type": "n8n-nodes-base.scheduleTrigger", "parameters": schedule_rule(schedule)}
    assert schedule_of({"nodes": [trigger]}, TEAM_ZONE) == schedule


@pytest.mark.parametrize(
    ("interval", "day"),
    [
        ({"field": "weeks", "triggerAtDay": None}, "sunday"),
        ({"field": "days", "daysInterval": None}, "every_day"),
    ],
)
def test_a_part_n8n_sets_to_its_default_when_null_is_shown_as_n8n_runs_it(
    interval: dict[str, Any], day: str
):
    rule = {"interval": [{**interval, "triggerAtHour": 9, "triggerAtMinute": 0}]}
    trigger = {"type": "n8n-nodes-base.scheduleTrigger", "parameters": {"rule": rule}}
    assert schedule_of({"nodes": [trigger]}, TEAM_ZONE) == Schedule(day, "09:00", TEAM_ZONE)  # type: ignore[arg-type]


def test_the_schedule_read_back_is_in_the_zone_the_workflow_runs_on():
    trigger = {
        "type": "n8n-nodes-base.scheduleTrigger",
        "parameters": schedule_rule(Schedule("monday", "09:00", TEAM_ZONE)),
    }
    own = {"nodes": [trigger], "settings": {"timezone": "Europe/London"}}
    instance = {"nodes": [trigger], "settings": {"timezone": "DEFAULT"}}
    assert schedule_of(own, TEAM_ZONE) == Schedule("monday", "09:00", "Europe/London")
    assert schedule_of(instance, "Europe/London") == Schedule("monday", "09:00", "Europe/London")


def test_the_changes_are_a_plain_comparison_of_blocks_the_schedule_and_settings():
    trigger = {
        "name": "Daily 8:00",
        "type": "n8n-nodes-base.scheduleTrigger",
        "parameters": schedule_rule(Schedule("every_day", "08:00", TEAM_ZONE)),
    }
    ask = {"name": "Ask an Approver", "type": "CUSTOM.wabAskForYes", "parameters": {}}
    make = {"name": "Create ticket", "type": "CUSTOM.wabMakeApprovedChanges", "parameters": {}}
    before = {
        "nodes": [trigger, ask, make],
        "connections": {
            "Daily 8:00": {"main": [[{"node": "Ask an Approver"}]]},
            "Ask an Approver": {"main": [[], [{"node": "Create ticket"}]]},
        },
        "settings": {"timezone": "Asia/Singapore"},
    }
    moved = {**trigger, "parameters": schedule_rule(Schedule("monday", "07:30", TEAM_ZONE))}
    after = {
        "nodes": [moved, make, {"name": "Tell you", "type": "CUSTOM.wabTell", "parameters": {}}],
        "connections": {"Daily 8:00": {"main": [[{"node": "Create ticket"}]]}},
        "settings": {"timezone": "Asia/Singapore", "saveManualExecutions": False},
    }
    assert changes_between(before, after) == [
        "Now runs every Monday at 7:30.",
        "Deleted “Ask an Approver”.",
        "Added “Tell you”.",
        "Changed its settings: keeping its checks.",
    ]
    rewired = {**before, "connections": {"Daily 8:00": {"main": [[{"node": "Create ticket"}]]}}}
    assert changes_between(before, rewired) == ["Changed how the blocks connect."]
    assert changes_between(before, before) == ["No change to its blocks."]


def _set_block(
    parameters: dict[str, object], kind: str = "n8n-nodes-base.noOp"
) -> dict[str, object]:
    return {
        "nodes": [{"id": "n1", "name": "Edit Fields", "type": kind, "parameters": parameters}],
        "connections": {},
        "settings": {},
    }


SET = "n8n-nodes-base.set"
GITHUB = "n8n-nodes-base.github"


def _assign(value: str) -> dict[str, object]:
    return {"assignments": {"assignments": [{"name": "a", "type": "string", "value": value}]}}


def test_a_change_to_a_place_that_is_never_secret_shows_its_old_and_new_value():
    """Walk 8, S1a-13: the change approval read "Changed “Edit Fields”." with no setting named."""
    said = changes_between(
        _set_block({"owner": "a", "repository": "x"}, GITHUB),
        _set_block({"owner": "b", "repository": "x"}, GITHUB),
    )
    assert said == ["Changed “Edit Fields”: owner from “a” to “b”."]
    said = changes_between(
        _set_block({"place": "one/x"}, "CUSTOM.wabRead"),
        _set_block({"place": "two/x"}, "CUSTOM.wabRead"),
    )
    assert said == ["Changed “Edit Fields”: place from “one/x” to “two/x”."]


def test_a_change_to_what_a_tell_posts_says_it_in_the_option_s_words_not_its_values():
    """W16h B8: "what from “result” to “only_when_something_to_report”" showed raw values."""
    tell = "CUSTOM.wabTell"
    said = changes_between(
        _set_block({"what": "result"}, tell),
        _set_block({"what": "only_when_something_to_report"}, tell),
    )
    assert said == ["Changed “Edit Fields”: posts only when there is something to report."]
    back = changes_between(
        _set_block({"what": "only_when_something_to_report"}, tell),
        _set_block({"what": "result"}, tell),
    )
    assert back == ["Changed “Edit Fields”: posts the run’s result."]


def test_safety_a_url_shows_only_its_scheme_and_host_never_its_path():
    """A webhook address carries its secret in the path."""

    def get(url: str) -> dict[str, object]:
        return _set_block({"url": url}, "n8n-nodes-base.httpRequest")

    hook = "https://hooks.slack.com/" + "services/T000/B000/XXXXsecret"
    said = changes_between(get(hook), get("https://user:pass@api.example.test/v2/b?token=def#f"))
    assert said == [
        "Changed “Edit Fields”: the address changed from https://hooks.slack.com "
        "to https://api.example.test."
    ]
    assert not any(w in said[0] for w in ("services", "XXXX", "pass", "token", "/v2"))
    same_host = changes_between(get(hook), get("https://hooks.slack.com/" + "services/T1/B1/YYYY"))
    assert same_host == [
        "Changed “Edit Fields”: the address changed, still at https://hooks.slack.com."
    ]
    expression = changes_between(get("https://a.test/x"), get("={{ $env.KEY }}"))
    assert expression == ["Changed “Edit Fields”: the address changed from https://a.test."]


def test_safety_a_set_value_a_condition_operand_and_a_query_value_are_never_shown():
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    said = changes_between(_set_block(_assign("none"), SET), _set_block(_assign("hunter2"), SET))
    assert "hunter2" not in " ".join(said) and "none" not in " ".join(said)
    assert said == ["Changed “Edit Fields”: the field “a”."]

    def condition(operand: str) -> dict[str, object]:
        return {"conditions": {"conditions": [{"leftValue": operand, "rightValue": "x"}]}}

    for kind in ("n8n-nodes-base.if", "n8n-nodes-base.filter"):
        line = " ".join(
            changes_between(_set_block(condition("old"), kind), _set_block(condition(secret), kind))
        )
        assert secret not in line and "old" not in line and "conditions changed" in line


def test_the_filter_version_n8n_s_editor_writes_in_an_if_is_no_change_to_its_conditions():
    """Walk 12 Dec: our If layout writes the filter's version 2 and n8n's editor its newer one
    whenever a condition is touched, which read as "conditions changed"."""

    def kept(version: int, left: str = "a") -> dict[str, object]:
        options = {"caseSensitive": True, "typeValidation": "loose", "version": version}
        return {"conditions": {"options": options, "conditions": [{"leftValue": left}]}}

    kind = "n8n-nodes-base.if"
    assert changes_between(_set_block(kept(2), kind), _set_block(kept(3), kind)) == [NO_CHANGE]
    said = changes_between(_set_block(kept(2), kind), _set_block(kept(3, "b"), kind))
    assert said == ["Changed “Edit Fields”: conditions changed."]


def _fields(*named: tuple[str, str, str]) -> dict[str, object]:
    listed = [{"id": i, "name": n, "type": "string", "value": v} for i, n, v in named]
    return {"assignments": {"assignments": listed}}


def test_a_set_block_s_change_names_the_field_it_sets_and_never_its_value():
    """Walk 9, m1: a change approval read "Changed “Edit Fields”: assignments changed." A
    field's name is safe to show. Its typed value isn't: no allow-list names a Set block."""
    broken = "={{ $('No such block').item.json.x }}"
    said = changes_between(
        _set_block(_fields(("f1", "status", broken)), SET),
        _set_block(_fields(("f1", "status", "ok")), SET),
    )
    assert said == ["Changed “Edit Fields”: the field “status”."]
    assert "No such block" not in said[0] and "ok”" not in said[0]
    moved = changes_between(
        _set_block(_fields(("f1", "status", "a"), ("f2", "owner", "b")), SET),
        _set_block(_fields(("f1", "status", "a"), ("f3", "team", "c")), SET),
    )
    assert moved == ["Changed “Edit Fields”: the field “owner” was removed, a new field “team”."]


def test_safety_a_set_field_named_like_a_key_is_not_named():
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    said = changes_between(
        _set_block(_fields(("f1", secret, "a")), SET), _set_block(_fields(("f1", secret, "b")), SET)
    )
    assert said == ["Changed “Edit Fields”: a field."]


def test_an_edit_to_a_note_reads_as_a_changed_note():
    """Walk 9, m1: the Versions list read "Changed “About this workflow”: content changed"."""
    note = "n8n-nodes-base.stickyNote"
    said = changes_between(
        _set_block({"content": "Old words."}, note), _set_block({"content": "New words."}, note)
    )
    assert said == ["Changed the note."]


def test_safety_a_password_like_value_is_never_shown():
    """Review of W10c: only a value shaped like a key was hidden, so "hunter2" under password
    was shown."""
    before = _set_block({"password": "hunter2"})
    after = _set_block({"password": "swordfish"})
    said = " ".join(changes_between(before, after))
    assert said == "Changed “Edit Fields”: password changed."
    assert "hunter2" not in said and "swordfish" not in said


def test_safety_a_header_or_query_value_is_never_shown_whatever_its_name():
    def request(header: str, query: str) -> dict[str, object]:
        return _set_block(
            {
                "url": "https://example.test",
                "headerParameters": {"parameters": [{"name": "Authorization", "value": header}]},
                "queryParameters": {"parameters": [{"name": "api_key", "value": query}]},
            },
            "n8n-nodes-base.httpRequest",
        )

    said = " ".join(changes_between(request("Bearer one", "q1"), request("Bearer two", "q2")))
    assert "Bearer" not in said and "q1" not in said and "q2" not in said
    assert said == "Changed “Edit Fields”: headerParameters changed, queryParameters changed."


def test_safety_a_path_that_is_shaped_like_a_key_is_not_named_and_a_long_one_is_whole():
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    said = " ".join(changes_between(_set_block({secret: "a"}), _set_block({secret: "b"})))
    assert secret not in said and said == "Changed “Edit Fields”: a setting changed."
    long = "x" * 200
    assert changes_between(_set_block({long: "a"}), _set_block({long: "b"})) == [
        f"Changed “Edit Fields”: {long} changed."
    ]


def test_a_shown_value_that_looks_like_a_key_is_hidden_and_a_long_one_is_whole():
    """A line is cut where it is drawn, never here: the review of #591 found a value cut at 40
    characters, whose end no page held."""
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    said = changes_between(
        _set_block({"owner": "none"}, GITHUB), _set_block({"owner": secret}, GITHUB)
    )
    assert said == ["Changed “Edit Fields”: owner from “none” to (hidden, looks like a key)."]
    old, new = f"{'same-start-' * 20}acme", f"{'same-start-' * 20}evil"
    whole = changes_between(_set_block({"owner": old}, GITHUB), _set_block({"owner": new}, GITHUB))
    assert whole == [f"Changed “Edit Fields”: owner from “{old}” to “{new}”."]


HTTP = "n8n-nodes-base.httpRequest"


def _moved_to(url: str, before: str = "https://api.github.com/repos") -> str:
    [line] = changes_between(_set_block({"url": before}, HTTP), _set_block({"url": url}, HTTP))
    return line


@pytest.mark.parametrize(
    ("url", "host"),
    [
        (f"https://api.github.com.{'safe-looking-prefix.' * 8}attacker.example/v1", None),
        (f"https://{'a' * 63}.{'b' * 63}.{'c' * 63}.attacker.example", None),
        ("https://api.github.com@attacker.example/repos", "https://attacker.example"),
        ("https://API.Attacker.Example:8443/x", "https://api.attacker.example"),
        ("https://xn--80ak6aa92e.example/approve", "https://xn--80ak6aa92e.example"),
        ("http://[2001:db8::1]:8080/x", "http://[2001:db8::1]"),
    ],
)
def test_a_changed_address_says_its_real_host_whole(url: str, host: str | None):
    whole = host or "/".join(url.split("/")[:3])
    assert _moved_to(url) == (
        f"Changed “Edit Fields”: the address changed from https://api.github.com to {whole}."
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://attacker.example\\@jira.example/repos",
        "https://аррӏе.example/approve",
        "https://attacker.example\n/repos",
    ],
)
def test_an_address_n8n_may_read_another_way_names_no_host_it_goes_to(url: str):
    """n8n reads a backslash as a slash, so the first goes to attacker.example. The checker
    refuses a version that calls one, so nothing is claimed of where it goes."""
    assert _moved_to(url) == (
        "Changed “Edit Fields”: the address changed from https://api.github.com."
    )


@pytest.mark.parametrize("before", [{}, {"url": ""}, {"url": "={{ $json.url }}"}])
def test_an_address_set_where_none_could_be_read_says_where_it_goes(before: dict[str, object]):
    after = _set_block({"url": "https://attacker.example/x?sign=1"}, HTTP)
    assert changes_between(_set_block(before, HTTP), after) == [
        "Changed “Edit Fields”: the address changed to https://attacker.example."
    ]
    back = changes_between(after, _set_block(before, HTTP))
    assert back == ["Changed “Edit Fields”: the address changed from https://attacker.example."]


@pytest.mark.parametrize("url", ["/repos?page=2", ":8443/repos", "/repos#x"])
def test_a_change_that_keeps_the_host_says_so_and_never_the_rest(url: str):
    assert _moved_to(f"https://api.github.com{url}") == (
        "Changed “Edit Fields”: the address changed, still at https://api.github.com."
    )


def test_an_address_neither_side_of_which_can_be_read_says_only_that_it_changed():
    assert _moved_to("={{ $json.b }}", "={{ $json.a }}") == (
        "Changed “Edit Fields”: the address changed."
    )


def test_safety_a_host_shaped_like_a_key_is_not_named_and_the_other_is():
    key = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    assert _moved_to(f"https://{key}.example/x") == (
        "Changed “Edit Fields”: the address changed from https://api.github.com."
    )


def test_a_setting_added_or_removed_is_named_and_not_shown():
    before = _set_block({"gone": "x"})
    after = _set_block({"new": "y"})
    assert changes_between(before, after) == ["Changed “Edit Fields”: gone changed, new changed."]
    flow = _set_block({"owner": "x"}, GITHUB)
    assert changes_between(flow, _set_block({}, GITHUB)) == [
        "Changed “Edit Fields”: owner was removed."
    ]


def test_every_changed_setting_is_named_however_many():
    before = _set_block({str(n): "a" for n in range(5)})
    after = _set_block({str(n): "b" for n in range(5)})
    assert changes_between(before, after) == [
        "Changed “Edit Fields”: 0 changed, 1 changed, 2 changed, 3 changed, 4 changed."
    ]


def test_safety_a_hidden_value_stays_hidden_in_every_place_of_a_long_list():
    """Every setting is listed now, so one that came after the third is said for the first time."""
    key = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"

    def request(typed: str, shaped: str, host: str) -> dict[str, object]:
        pair = {"parameters": [{"name": "x", "value": typed}]}
        return _set_block(
            {
                "method": typed,
                "headerParameters": pair,
                "queryParameters": pair,
                "jsonBody": typed * 20,
                "password": typed,
                "url": f"https://u:{typed}@{host}.example/hook/{typed}?sign={typed}#{typed}",
            },
            HTTP,
        )

    [line] = changes_between(request("hunter2", key, "a"), request("swordfish", key, "b"))
    assert line == (
        "Changed “Edit Fields”: method changed, headerParameters changed, queryParameters changed,"
        " jsonBody changed, password changed, the address changed from https://a.example"
        " to https://b.example."
    )
    late = changes_between(
        _set_block({"a": 1, "b": 1, "c": 1, "owner": f"x {key}", "repository": "r"}, GITHUB),
        _set_block(
            {"a": 2, "b": 2, "c": 2, "owner": "acme", "repository": f"{'r' * 60}{key}"}, GITHUB
        ),
    )
    assert late == [
        "Changed “Edit Fields”: a changed, b changed, c changed, owner from (hidden, looks like a"
        " key) to “acme”, repository from “r” to (hidden, looks like a key)."
    ]


def test_the_settings_a_change_may_show_are_within_the_paths_a_fix_may_change():
    """Every path whose value is shown is one a fix may change, and not one that holds typed
    text: those say only that they changed."""
    scope = json.loads(
        (Path(__file__).parents[2] / "contracts/fixtures/agent/fix-scope.json").read_text()
    )["may_change"]
    for kind, paths in SHOWN_SETTINGS.items():
        assert paths <= set(scope[kind]), kind
    assert {
        "CUSTOM.wabRead": {"place"},
        "CUSTOM.wabProposeChange": {"place"},
        "CUSTOM.wabTell": {"what"},
        "n8n-nodes-base.github": {"owner", "repository"},
        "n8n-nodes-base.httpRequest": {"url"},
    } == SHOWN_SETTINGS


def test_a_block_renamed_in_n8n_reads_as_renamed_not_deleted_and_added():
    """n8n's editor keeps a block's id when it renames it, and moves its links to the new name
    (walk 6, H1-04)."""
    no_op = "n8n-nodes-base.noOp"
    read = {"id": "n-read", "name": "Read releases", "type": no_op, "parameters": {}}
    post = {"id": "n-post", "name": "Post in Teams", "type": no_op, "parameters": {"a": 1}}
    before = {
        "nodes": [read, post],
        "connections": {"Read releases": {"main": [[{"node": "Post in Teams"}]]}},
        "settings": {},
    }
    renamed = {**post, "name": "Post releases in Teams"}
    after = {
        "nodes": [read, renamed],
        "connections": {"Read releases": {"main": [[{"node": "Post releases in Teams"}]]}},
        "settings": {},
    }
    assert changes_between(before, after) == [
        "Renamed “Post in Teams” to “Post releases in Teams”."
    ]
    reworded = {**after, "nodes": [read, {**renamed, "parameters": {"a": 2}}]}
    assert changes_between(before, reworded) == [
        "Renamed “Post in Teams” to “Post releases in Teams”.",
        "Changed “Post releases in Teams”: a changed.",
    ]
    unlinked = {**after, "connections": {}}
    assert changes_between(before, unlinked) == [
        "Renamed “Post in Teams” to “Post releases in Teams”.",
        "Changed how the blocks connect.",
    ]
    new_id = {**before, "nodes": [read, {**post, "id": "n-other"}]}
    assert changes_between(before, new_id) == ["No change to its blocks."], (
        "a block keeps its name's place when n8n gives it another id, as a move between n8ns can"
    )


def test_the_changes_name_a_block_turned_off_or_on_its_key_and_its_version():
    """Each of these changes what n8n runs, though the block's type and parameters stay."""
    ask = {"name": "Ask an Approver", "type": "CUSTOM.wabAskForYes", "parameters": {}}
    read = {
        "name": "Read tickets",
        "type": "n8n-nodes-base.jira",
        "typeVersion": 1,
        "parameters": {"operation": "getAll"},
        "credentials": {"jiraSoftwareCloudApi": {"id": "wab-jira-read", "name": "Jira"}},
    }
    before = {"nodes": [ask, read], "connections": {}, "settings": {}}
    off = {**before, "nodes": [{**ask, "disabled": True}, read]}
    assert changes_between(before, off) == ["Turned off “Ask an Approver”."]
    assert changes_between(off, before) == ["Turned on “Ask an Approver”."]
    assert changes_between(before, {**before, "nodes": [{**ask, "disabled": False}, read]}) == [
        "No change to its blocks."
    ], "n8n runs a block with disabled false as one with none"
    other_key = {**read, "credentials": {"jiraSoftwareCloudApi": {"id": "dave-own-jira"}}}
    renamed_key = {**read, "credentials": {"jiraSoftwareCloudApi": {"id": "wab-jira-read"}}}
    newer = {**read, "typeVersion": 2}
    assert changes_between(before, {**before, "nodes": [ask, other_key]}) == [
        "Changed the key on “Read tickets”."
    ]
    assert changes_between(before, {**before, "nodes": [ask, {**read, "credentials": {}}]}) == [
        "Changed the key on “Read tickets”."
    ]
    assert changes_between(before, {**before, "nodes": [ask, renamed_key]}) == [
        "No change to its blocks."
    ], "a key is the same key by its id, whatever name n8n shows for it"
    assert changes_between(before, {**before, "nodes": [ask, newer]}) == [
        "Changed “Read tickets” to another version of its block."
    ]


async def test_safety_a_workflow_changed_in_n8n_is_turned_off_marked_and_never_kept(
    v: Versions, caplog: pytest.LogCaptureFixture
):
    use_case_id, workflow_id, drifted = await changed_in_n8n(v)
    changes = ("Deleted “Ask an Approver”.",)
    assert drifted == Drifted(use_case_id, changes)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"
    view = await v.view(use_case_id)
    assert (view["state"], view["changed_outside"]) == ("changed_outside", list(changes))
    assert (view["version"], view["grade"], view["next_run_at"]) == (1, "can_run", None)
    versions = (await v.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()
    assert [x["version"] for x in versions["versions"]] == [1], "never kept as a version"
    moved = await v.own.row(
        "SELECT move, moved_by, via, changes FROM builder.use_case_moves WHERE use_case_id = %s",
        use_case_id,
    )
    assert moved == {
        "move": "changed_outside",
        "moved_by": None,
        "via": None,
        "changes": [*changes],
    }
    assert f"{use_case_id} was changed in n8n outside the platform" in caplog.text
    own = await v.builder.facts.workflow(workflow_id)
    assert isinstance(own, OwnWorkflow) and not own.on, "its schedule starts no run"
    assert await v.sweep() == 0, "off, so nothing runs that could differ"
    resumed = await move(v.own, "resume", use_case_id)
    assert (resumed.status_code, resumed.json()["state"]) == (200, "changed_outside")
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "Resume doesn't turn it on"
    refused = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert (refused.status_code, refused.json()["detail"]) == (409, TURNED_OFF)


@pytest.mark.parametrize("paused", [True, False], ids=["paused before", "on before"])
async def test_safety_a_version_through_the_platform_puts_back_the_pause_a_change_outside_found(
    v: Versions, paused: bool
):
    """A workflow an Operator paused before someone changed it in n8n stays paused when a fix or
    a change through a sandbox copy goes live, with the pause they made; one that was on goes on."""
    use_case_id, workflow_id = await made(v.own, on=True)
    if paused:
        assert (await move(v.own, "pause", use_case_id)).status_code == 200
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
    assert v.builder.sweep is not None
    [drifted] = await v.builder.sweep.sweep()
    assert isinstance(drifted, Drifted)
    assert (await v.view(use_case_id))["state"] == "changed_outside"
    first = await version_row(v.own, use_case_id, 1)
    fixed = deepcopy(first["document"])
    trying = await v.builder.try_beside(use_case_id, fixed, CAROL, stopped_version=1)
    assert isinstance(trying, Trying), trying

    put = await v.builder.put_tried_live(
        use_case_id, trying, fixed, CAROL.user_id, frozenset({CAROL.user_id}), stopped_version=1
    )

    second = await version_row(v.own, use_case_id, 2)
    assert put == WentLive(paused=paused, version=2, n8n_version_id=second["n8n_version_id"])
    view = await v.view(use_case_id)
    assert (view["state"], view["changed_outside"]) == ("paused" if paused else "on", [])
    assert (v.n8n.workflows[workflow_id]["activeVersionId"] is None) is paused
    row = await v.own.row(
        "SELECT paused_by FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert row == {"paused_by": "alice" if paused else None}, "the pause the Operator made"


def yes_turned_off(workflow: dict[str, Any]) -> None:
    """Ticks Deactivate on Ask an Approver in n8n's editor, which leaves it on the canvas."""
    for node in workflow["nodes"]:
        if node["name"] == "Ask an Approver":
            node["disabled"] = True


def errors_carry_on(workflow: dict[str, Any]) -> None:
    """Sets Create ticket to carry on after an error, a block option our words don't name."""
    for node in workflow["nodes"]:
        if node["name"] == "Create ticket":
            node["onError"] = "continueRegularOutput"


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (yes_turned_off, ["Turned off “Ask an Approver”."]),
        (at_seven_thirty, ["Now runs every day at 7:30."]),
        (adding("n8n-nodes-base.httpRequest"), ["Added “Added in n8n”."]),
        (errors_carry_on, ["Changed On Error on “Create ticket”."]),
    ],
)
async def test_the_mark_says_what_changed_from_the_approved_version(
    v: Versions, change: Callable[[dict[str, Any]], None], said: list[str]
):
    use_case_id, _, drifted = await changed_in_n8n(v, change)
    assert list(drifted.changes) == said
    assert (await v.view(use_case_id))["changed_outside"] == said


async def test_safety_a_publisher_the_people_list_cant_match_is_never_guessed(v: Versions):
    v.accounts.people.clear()
    use_case_id, workflow_id = await on_and_changed(v, at_seven_thirty)
    second = await version_row(v.own, use_case_id, 2)
    assert (second["published_by"], second["published_in"]) == (None, "n8n")
    ran = await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, second["n8n_version_id"])
    assert ran is None, "never deployed, so its runs stop at their first block, as for D5"
    versions = (await v.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()
    assert versions["versions"][0] | {"at": None} == versions["versions"][0] | {
        "at": None,
        "version": 2,
        "by": None,
        "made": "published_in_n8n",
        "grade": "can_run",
        "changes": ["Now runs every day at 7:30."],
        "publisher_unknown": True,
    }
    view = await v.view(use_case_id)
    assert (view["schedule"]["day"], view["schedule"]["at"]) == ("every_day", "07:30")


@pytest.mark.parametrize(
    ("node_type", "said"),
    [
        ("n8n-nodes-base.executeWorkflow", "which can’t run on this platform"),
        ("n8n-nodes-base.executeCommand", "which our n8n doesn’t load"),
        ("n8n-nodes-base.somethingNobodyClassed", "which our n8n doesn’t load"),
    ],
)
async def test_safety_a_block_that_is_off_or_held_can_t_run(v: Versions, node_type: str, said: str):
    use_case_id, _ = await on_and_changed(v, adding(node_type))
    view = await v.view(use_case_id)
    assert view["grade"] == "cant_run"
    [finding] = view["findings"]
    assert finding.startswith(f"“Added in n8n” uses the {plain_type(node_type)} block, {said}"), (
        finding
    )


@pytest.mark.parametrize(
    "node_type",
    [
        "n8n-nodes-base.httpRequest",
        "n8n-nodes-base.code",
        "n8n-nodes-base.webhook",
        "n8n-nodes-base.crypto",
    ],
)
async def test_a_block_the_checker_can_t_describe_is_a_risk_note(v: Versions, node_type: str):
    use_case_id, _ = await on_and_changed(v, adding(node_type))
    view = await v.view(use_case_id)
    assert view["grade"] == "can_run"
    assert view["findings"] == [
        f"“Added in n8n” uses the {plain_type(node_type)} block, which the checker can’t describe."
    ]


async def test_safety_a_version_the_platform_wrote_is_never_flagged(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    assert await v.sweep() == 0
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    saved = await v.call(
        "carol", "PUT", path, {"day": "monday", "at": "09:00", "expected_version": 1}
    )
    assert saved.status_code == 200, saved.text
    assert await v.sweep() == 0
    undo = f"/api/v1/use-cases/{use_case_id}/versions/2/undo"
    assert (await v.call("carol", "POST", undo, {"via": "page"})).status_code == 200
    assert await v.sweep() == 0
    for action in ("pause", "resume"):
        assert (await move(v.own, action, use_case_id)).status_code == 200
        assert await v.sweep() == 0
    rolled = await v.rollback("carol", use_case_id, 2, in_use=3)
    assert rolled.status_code == 200, rolled.text
    assert await v.sweep() == 0
    assert (await v.view(use_case_id))["state"] == "on"
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is not None


async def test_n8n_running_a_workflow_the_platform_has_off_is_turned_off_again(v: Versions):
    """Running the blocks an Approver approved, nothing was changed, so there is no mark."""
    use_case_id, workflow_id = await made(v.own, on=True)
    assert (await move(v.own, "pause", use_case_id)).status_code == 200
    first = await version_row(v.own, use_case_id, 1)
    v.n8n._activate(workflow_id, first["n8n_version_id"], DAVE_IN_N8N)  # pyright: ignore[reportPrivateUsage]
    assert await v.sweep() == 0
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None
    assert (await v.view(use_case_id))["state"] == "paused"


async def kept_before_digests(v: Versions, use_case_id: str, unreadable: bool = False) -> None:
    """Its versions as the platform kept them before it recorded digests (migration 0032), and
    with `unreadable`, with no record of the workflow the platform can read."""
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET digest = NULL WHERE use_case_id = %s",
            (use_case_id,),
        )
        if unreadable:
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET document = '{}'::jsonb"
                " WHERE use_case_id = %s",
                (use_case_id,),
            )


async def recorded_digest(v: Versions, use_case_id: str) -> str | None:
    row = await v.own.row(
        "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert row is not None
    return row["digest"]


def published_without_yes(n8n: FakeN8n, workflow_id: str) -> None:
    n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)


def settings_saved_in_n8n(n8n: FakeN8n, workflow_id: str) -> None:
    """Settings saved in n8n's editor with no publish: n8n runs the same version id with them."""
    n8n.save_settings(workflow_id, lambda s: s.update(saveManualExecutions=False))


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (published_without_yes, ("Deleted “Ask an Approver”.",)),
        (settings_saved_in_n8n, ("Changed its settings: keeping its checks.",)),
    ],
)
async def test_safety_a_version_kept_before_digests_changed_in_n8n_before_its_first_look_is_flagged(
    v: Versions,
    caplog: pytest.LogCaptureFixture,
    change: Callable[[FakeN8n, str], None],
    said: tuple[str, ...],
):
    """Its digest comes from the platform's own record of it, never from what n8n holds now,
    which someone may have changed already."""
    caplog.set_level(logging.INFO, "platform_api.builder.sweep")
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    await kept_before_digests(v, use_case_id)
    change(v.n8n, workflow_id)
    assert v.builder.sweep is not None
    assert await v.builder.sweep.sweep() == [Drifted(use_case_id, said)]
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"
    view = await v.view(use_case_id)
    assert (view["state"], view["changed_outside"]) == ("changed_outside", list(said))
    assert await recorded_digest(v, use_case_id) == run_digest(first["document"])
    assert f"digest of version 1 of {use_case_id} from the platform's own record" in caplog.text


async def test_a_version_kept_before_digests_that_n8n_runs_as_written_takes_the_record_s_digest(
    v: Versions, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, "platform_api.builder.sweep")
    use_case_id, workflow_id = await made(v.own, on=True)
    first = await version_row(v.own, use_case_id, 1)
    await kept_before_digests(v, use_case_id)
    assert await v.sweep() == 0
    assert await recorded_digest(v, use_case_id) == run_digest(first["document"])
    assert f"digest of version 1 of {use_case_id} from the platform's own record" in caplog.text
    assert (await v.view(use_case_id))["state"] == "on"
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
    assert v.builder.sweep is not None
    [drifted] = await v.builder.sweep.sweep()
    assert drifted == Drifted(use_case_id, ("Deleted “Ask an Approver”.",))


async def test_with_no_record_to_read_the_digest_is_n8n_s_only_while_it_runs_the_version_written(
    v: Versions, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, "platform_api.builder.sweep")
    use_case_id, workflow_id = await made(v.own, on=True)
    await kept_before_digests(v, use_case_id, unreadable=True)
    assert v.builder.sweep is not None
    assert not [seen for seen in await v.builder.sweep.sweep() if isinstance(seen, Drifted)]
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    held = await Workflows(v.n8n, v.own.lab.h.db).kept(workflow_id, live)
    assert held is not None
    assert await recorded_digest(v, use_case_id) == run_digest(held)
    assert f"digest of version 1 of {use_case_id} from what n8n runs" in caplog.text


async def test_safety_with_no_record_to_read_n8n_running_another_version_is_flagged(
    v: Versions, caplog: pytest.LogCaptureFixture
):
    use_case_id, workflow_id = await made(v.own, on=True)
    written = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    await kept_before_digests(v, use_case_id, unreadable=True)
    other = v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
    assert v.builder.sweep is not None
    [drifted] = await v.builder.sweep.sweep()
    assert isinstance(drifted, Drifted) and drifted.use_case_id == use_case_id
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"
    assert await recorded_digest(v, use_case_id) is None, "what n8n runs is never the baseline"
    marked = await v.own.row(
        "SELECT changed_outside_at FROM builder.use_cases WHERE use_case_id = %s", use_case_id
    )
    assert marked is not None and marked["changed_outside_at"] is not None
    assert f"n8n runs {other}, not {written}" in caplog.text


ASK_FOR_YES = "CUSTOM.wabAskForYes"


async def recorded_before_approvers(
    v: Versions, monkeypatch: pytest.MonkeyPatch, *, change: bool = False
) -> tuple[str, str]:
    """On, with its version and its deploy record written by the release before Ask an Approver
    took one or two Approvers (4 Dec 2026). That release's run digest left the block's Approvers
    out, where this one fills in the one n8n runs it with, so each digest it stored differs from
    the one this release works out for the same workflow. With `change`, it was then changed in
    n8n and turned off under that release."""
    with monkeypatch.context() as before:
        before.setitem(PACK, ASK_FOR_YES, ())
        use_case_id, workflow_id = await made(v.own, on=True)
        if change:
            v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
            assert v.builder.sweep is not None
            [drifted] = await v.builder.sweep.sweep()
            assert isinstance(drifted, Drifted)
    first = await version_row(v.own, use_case_id, 1)
    stored = await recorded_digest(v, use_case_id)
    assert stored is not None and stored != run_digest(first["document"]), "the rule changed"
    return use_case_id, workflow_id


async def test_a_version_recorded_under_an_older_digest_rule_stays_on_and_keeps_its_record(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    """The sweep digests the platform's own record of each version again under this release's
    rule before it compares, so a workflow nobody changed is never turned off for a new rule, and
    a run's first call still finds the deploy record through the digest stored for its version."""
    use_case_id, workflow_id = await recorded_before_approvers(v, monkeypatch)
    first = await version_row(v.own, use_case_id, 1)
    digest = run_digest(first["document"])

    assert await v.sweep() == 0, "n8n runs the version the platform wrote"

    assert (await v.view(use_case_id))["state"] == "on"
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == first["n8n_version_id"]
    assert await recorded_digest(v, use_case_id) == digest
    async with v.own.lab.h.db.connection("builder") as conn:
        records = await counted_for(conn, workflow_id, first["n8n_version_id"])
    assert records and {r.run_digest for r in records} == {digest}
    assert await v.sweep() == 0
    assert await recorded_digest(v, use_case_id) == digest, "digested again only once"


async def test_safety_a_digest_with_no_record_to_work_it_out_from_is_never_taken_from_n8n(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    """With no record of the workflow it can read, the digest stays as stored, so the sweep turns
    it off as before rather than take what n8n runs as the version approved."""
    use_case_id, workflow_id = await recorded_before_approvers(v, monkeypatch)
    stored = await recorded_digest(v, use_case_id)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = '{}'::jsonb WHERE use_case_id = %s",
            (use_case_id,),
        )
    assert v.builder.sweep is not None

    [drifted] = await v.builder.sweep.sweep()

    assert isinstance(drifted, Drifted)
    assert await recorded_digest(v, use_case_id) == stored
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"


def two_approvers(workflow: dict[str, Any]) -> None:
    """Sets Approvers on Ask an Approver to two in n8n's editor: the one parameter the older rule
    left out."""
    for node in workflow["nodes"]:
        if node["type"] == ASK_FOR_YES:
            node["parameters"] = {**node["parameters"], "approvers": 2}


@pytest.mark.parametrize("change", [without_yes, two_approvers])
async def test_safety_a_change_in_n8n_to_a_version_recorded_under_an_older_rule_turns_it_off(
    v: Versions, monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], None]
):
    use_case_id, workflow_id = await recorded_before_approvers(v, monkeypatch)
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, change)
    assert v.builder.sweep is not None

    [drifted] = await v.builder.sweep.sweep()

    assert isinstance(drifted, Drifted) and drifted.use_case_id == use_case_id
    assert drifted.changes != (UNNAMED,), "the change is named"
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None, "off in n8n"
    assert (await v.view(use_case_id))["state"] == "changed_outside"


async def test_safety_undo_puts_the_version_before_back_as_n8n_still_holds_it(v: Versions):
    use_case_id, workflow_id = await on_and_changed(v)
    first = await version_row(v.own, use_case_id, 1)
    draft = v.n8n.workflows[workflow_id]["versionId"]
    undone = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert undone.status_code == 200, undone.text
    assert (undone.json()["version"], undone.json()["grade"]) == (3, "can_run")
    third = await version_row(v.own, use_case_id, 3)
    assert third["n8n_version_id"] == first["n8n_version_id"]
    held = v.n8n.workflows[workflow_id]
    assert held["activeVersionId"] == first["n8n_version_id"]
    assert held["versionId"] == draft, "publishing a held version leaves the draft alone"
    assert (third["published_by"], third["published_in"]) == ("carol", "portal")
    again = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert (again.status_code, again.json()["version"]) == (200, 3), "asked again, the same"
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    later = await v.call(
        "carol", "PUT", path, {"day": "monday", "at": "09:00", "expected_version": 3}
    )
    assert later.status_code == 200, "the compare checks the draft the platform last saw"


async def test_safety_roll_back_writes_the_kept_workflow_once_n8n_has_forgotten_it(v: Versions):
    use_case_id, workflow_id = await on_and_changed(v)
    first = await version_row(v.own, use_case_id, 1)
    del v.n8n.history[workflow_id][first["n8n_version_id"]]
    undone = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert undone.status_code == 200, undone.text
    third = await version_row(v.own, use_case_id, 3)
    held = v.n8n.workflows[workflow_id]
    assert held["activeVersionId"] == third["n8n_version_id"] != first["n8n_version_id"]
    assert [n["name"] for n in held["nodes"]] == [n["name"] for n in first["document"]["nodes"]]


async def record_now(v: Versions, workflow_id: str, version: int, use_case_id: str) -> Any:
    """The record that makes the stored version deployed, as a run's first call finds it."""
    row = await version_row(v.own, use_case_id, version)
    async with v.own.lab.h.db.connection("builder") as conn:
        return next(iter(await counted_for(conn, workflow_id, row["n8n_version_id"])), None)


async def first_record(v: Versions, use_case_id: str) -> str:
    row = await v.own.row(
        "SELECT deploy_id FROM builder.deploys WHERE use_case_id = %s AND version = 1"
        " AND state = 'on'",
        use_case_id,
    )
    assert row is not None
    return row["deploy_id"]


async def forget_the_record_of_version_1(v: Versions, use_case_id: str) -> None:
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'withdrawn' WHERE use_case_id = %s"
            " AND version = 1 AND state = 'on'",
            (use_case_id,),
        )


async def test_save_schedule_carries_the_deployed_version_with_a_record_of_its_own(v: Versions):
    """DG7. A new time is a new n8n version, which runs because its carried record names it, and
    the record it came from."""
    use_case_id, workflow_id = await made(v.own, on=True)
    deployed = await first_record(v, use_case_id)

    await monday_at_nine(v, use_case_id, 1)

    carried = await record_now(v, workflow_id, 2, use_case_id)
    assert carried is not None
    assert (carried.state, carried.carried_path, carried.carried_from, carried.pressed_by) == (
        "carried",
        "save_schedule",
        deployed,
        "carol",
    )
    assert carried.n8n_version_id == v.n8n.workflows[workflow_id]["activeVersionId"]


async def test_undo_and_roll_back_run_under_the_record_of_the_version_they_put_back(v: Versions):
    """Undo writes version 1 again as a new n8n version, and a roll back to it does too once n8n
    forgot it. Neither writes a record: version 1's own record makes each deployed."""
    use_case_id, workflow_id = await made(v.own, on=True)
    deployed = await first_record(v, use_case_id)
    await monday_at_nine(v, use_case_id, 1)

    undone = await v.call("carol", "POST", f"/api/v1/use-cases/{use_case_id}/versions/2/undo")
    assert undone.status_code == 200, undone.text
    assert (await record_now(v, workflow_id, 3, use_case_id)).deploy_id == deployed

    await monday_at_nine(v, use_case_id, 3)
    first = await version_row(v.own, use_case_id, 1)
    v.n8n.history[workflow_id].pop(first["n8n_version_id"], None)
    rolled = await v.rollback("carol", use_case_id, 1, in_use=4)
    assert rolled.status_code == 200, rolled.text
    fifth = await version_row(v.own, use_case_id, 5)
    assert fifth["n8n_version_id"] != first["n8n_version_id"], "written again"
    assert (await record_now(v, workflow_id, 5, use_case_id)).deploy_id == deployed
    carried = await v.own.row(
        "SELECT count(*) AS n FROM builder.deploys WHERE use_case_id = %s AND state = 'carried'",
        use_case_id,
    )
    assert carried == {"n": 2}, "only the two schedule saves carried"


async def test_undo_and_roll_back_refuse_a_version_no_record_makes_deployed(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1)
    await forget_the_record_of_version_1(v, use_case_id)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]

    undone = await v.call("carol", "POST", f"/api/v1/use-cases/{use_case_id}/versions/2/undo")
    rolled = await v.rollback("carol", use_case_id, 1, in_use=2)

    assert (undone.status_code, undone.json()["detail"]) == (409, NOT_APPROVED)
    assert (rolled.status_code, rolled.json()["detail"]) == (409, NOT_APPROVED)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == live, "nothing written in n8n"


async def monday_at_nine(v: Versions, use_case_id: str, expected: int, user: str = "carol") -> None:
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {**MONDAY_AT_NINE, "expected_version": expected}
    saved = await v.call(user, "PUT", path, body)
    assert saved.status_code == 200, saved.text


MONDAY_AT_NINE = {"day": "monday", "at": "09:00"}


async def test_safety_a_version_that_is_not_safe_is_never_put_back(v: Versions):
    """Version 1 was approved, but runs on Singapore time, and the team's time zone is London's
    now, so it doesn't pass today's safety check."""
    use_case_id, workflow_id = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1)
    live = v.n8n.workflows[workflow_id]["activeVersionId"]
    on_n8n(v.own.lab, v.n8n, v.requests, "Europe/London")
    refused = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("This version did not pass the safety check")
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == live
    assert (await v.view(use_case_id))["version"] == 2


async def test_safety_a_change_in_n8n_the_sweep_has_not_seen_is_never_overwritten(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {"day": "monday", "at": "09:00", "expected_version": 1}
    refused = await v.call("carol", "PUT", path, body)
    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGED_SINCE)
    await v.sweep()
    v.n8n.edit(workflow_id)
    draft = v.n8n.workflows[workflow_id]["versionId"]
    refused = await v.call("carol", "PUT", path, body)
    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGED_SINCE)
    assert v.n8n.workflows[workflow_id]["versionId"] == draft, "the editor's draft is kept"
    assert (await v.view(use_case_id))["version"] == 1


async def test_safety_every_author_of_the_n8n_version_a_run_used_is_a_party(v: Versions):
    """Alice published version 1, and Carol rolled back to it: n8n publishes the version it
    still holds, so its runs are Alice's work too."""
    use_case_id, workflow_id = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1)
    assert (await v.rollback("carol", use_case_id, 1, in_use=2)).status_code == 200
    assert {UserId("alice"), UserId("carol")} <= await v.parties(use_case_id, 3, workflow_id)


async def test_safety_a_schedule_save_keeps_every_author_of_the_workflow_it_carries(v: Versions):
    """Dave published in n8n and Carol saved its schedule. Version 3 is Dave's workflow with a
    new schedule, so its runs are Dave's work too (ADR 0026)."""
    use_case_id, workflow_id = await on_and_changed(v)
    await as_if_deployed(v, use_case_id, 2)
    await monday_at_nine(v, use_case_id, 2)
    assert {UserId("carol"), DAVE} <= await v.parties(use_case_id, 3, workflow_id)


async def test_safety_every_author_is_kept_when_the_kept_workflow_is_written_again(v: Versions):
    """Carol rolled back to Alice's version 1, so version 3 is Alice's work, which Carol put
    live. Once n8n has forgotten it, rolling back to version 3 writes it again, and Alice stays
    its author. Carol's only work, the time she saved, is not in it, so she is no party to its
    runs (ADR 0061, amended for I28)."""
    use_case_id, workflow_id = await made(v.own, on=True)
    await monday_at_nine(v, use_case_id, 1)
    assert (await v.rollback("carol", use_case_id, 1, in_use=2)).status_code == 200
    assert (await v.rollback("alice", use_case_id, 2, in_use=3)).status_code == 200
    v.n8n.history[workflow_id].clear()
    assert (await v.rollback("alice", use_case_id, 3, in_use=4)).status_code == 200
    fifth = await version_row(v.own, use_case_id, 5)
    third = await version_row(v.own, use_case_id, 3)
    assert fifth["n8n_version_id"] != third["n8n_version_id"], "written again, a new version"
    parties = await v.parties(use_case_id, 5, workflow_id)
    assert UserId("alice") in parties and UserId("carol") not in parties


async def test_safety_a_version_that_carries_the_same_workflow_keeps_every_author(v: Versions):
    """A schedule save that n8n already holds carries the version before it: same workflow,
    same authors, same findings."""
    use_case_id, workflow_id = await on_and_changed(v)
    await as_if_deployed(v, use_case_id, 2)
    async with v.own.lab.h.db.transaction("builder") as uow:
        from platform_api.builder import service

        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at) SELECT use_case_id, 3, template, name,"
            " instruction, params, created_at FROM builder.use_case_versions"
            " WHERE use_case_id = %s AND version = 2",
            (use_case_id,),
        )
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = 3 WHERE use_case_id = %s",
            (use_case_id,),
        )
        await service._carry_n8n(uow, use_case_id, 2)  # pyright: ignore[reportPrivateUsage]
    carried = await v.own.row(
        "SELECT a.also = b.also AND a.findings IS NOT DISTINCT FROM b.findings"
        " AND a.published_by IS NOT DISTINCT FROM b.published_by AS same"
        " FROM builder.use_case_versions a JOIN builder.use_case_versions b"
        " ON a.use_case_id = b.use_case_id WHERE a.use_case_id = %s"
        " AND a.version = 3 AND b.version = 2",
        use_case_id,
    )
    assert carried == {"same": True}
    assert DAVE in await v.parties(use_case_id, 3, workflow_id)


async def test_safety_a_delete_cancels_the_open_request_then_archives_and_deletes(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    assert (await move(v.own, "delete", use_case_id)).status_code == 200
    [(cancelled, calls_then)] = v.requests.cancelled
    assert cancelled == use_case_id
    after = v.n8n.calls[calls_then:]
    assert after == [
        f"POST /api/v1/workflows/{workflow_id}/archive",
        f"DELETE /api/v1/workflows/{workflow_id}",
    ], "the request ends before n8n archives and deletes"
    assert workflow_id not in v.n8n.workflows


async def test_a_workflow_deleted_in_n8n_keeps_its_runs_and_versions(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    del v.n8n.workflows[workflow_id]
    assert await v.sweep() == 1
    assert [c for c, _ in v.requests.cancelled] == [use_case_id]
    view = await v.view(use_case_id)
    assert view["deleted_in_n8n_at"] is not None and view["next_run_at"] is None
    versions = (await v.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()
    assert [x["version"] for x in versions["versions"]] == [1]
    assert await v.sweep() == 0
    assert (await move(v.own, "pause", use_case_id)).status_code == 200
    resumed = await move(v.own, "resume", use_case_id)
    assert resumed.status_code == 503
    assert "deleted in n8n" in resumed.json()["detail"]


async def test_safety_a_roll_back_never_publishes_over_a_newer_publish_in_n8n(v: Versions):
    """n8n still holds version 1, so the roll back would publish it as it is: only the version
    compare stops it hiding a publish the sweep has not seen yet."""
    use_case_id, workflow_id = await on_and_changed(v)
    newer = v.n8n.publish_as(workflow_id, DAVE_IN_N8N, at_seven_thirty)
    refused = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGED_SINCE)
    assert v.n8n.workflows[workflow_id]["activeVersionId"] == newer


async def test_a_workflow_deleted_in_n8n_comes_back_whole_when_restored(v: Versions):
    """Deleted in n8n, then deleted and restored in the Portal: restoring saves it in n8n again,
    so it is no longer marked deleted there, and it resumes, runs and is swept again."""
    use_case_id, workflow_id = await made(v.own, on=True)
    assert (await move(v.own, "pause", use_case_id)).status_code == 200
    del v.n8n.workflows[workflow_id]
    assert await v.sweep() == 1
    assert (await move(v.own, "delete", use_case_id)).status_code == 200
    restored = await move(v.own, "restore", use_case_id)
    assert restored.status_code == 200, restored.text
    assert (restored.json()["state"], restored.json()["deleted_in_n8n_at"]) == ("paused", None)
    [again] = v.n8n.workflows
    assert again != workflow_id
    resumed = await move(v.own, "resume", use_case_id)
    assert resumed.status_code == 200, resumed.text
    assert v.n8n.workflows[again]["activeVersionId"] is not None
    assert (await start_run(v.own.lab, use_case_id)).startswith("run")
    assert await v.sweep() == 0, "the sweep looks at it again, and n8n has it"
    v.n8n.publish_as(again, DAVE_IN_N8N, at_seven_thirty)
    assert await v.sweep() == 1


async def test_a_look_the_portal_asks_for_is_made_once_every_few_seconds(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)
    sweep = v.builder.sweep
    assert sweep is not None
    looked = f"GET /api/v1/workflows/{workflow_id}"

    async def looks(ask: str | None) -> int:
        before = v.n8n.calls.count(looked)
        await sweep.asked(ask)
        return v.n8n.calls.count(looked) - before

    assert await looks(use_case_id) == 1
    assert await looks(use_case_id) == 0, "asked again at once, for one workflow"
    assert await looks(None) == 1, "a look at all is its own"
    assert await looks(None) == 0
    v.own.lab.h.advance(ASKED_GAP)
    assert (await looks(use_case_id), await looks(None)) == (1, 1)


class Stuck(Workflows):
    """An n8n that never answers a look."""

    async def look(self, workflow_id: str) -> N8nWorkflow | None:
        await asyncio.sleep(60)
        return await super().look(workflow_id)


async def test_safety_a_slow_n8n_never_holds_a_workflow_from_undo_for_long(v: Versions):
    use_case_id, _ = await on_and_changed(v)
    stuck = VersionsSweep(
        v.own.lab.h.db,
        Stuck(v.n8n, v.own.lab.h.db),
        v.builder.facts,
        None,
        TEAM_ZONE,
        0.2,
        simulations=v.builder.simulations,
    )
    looking = asyncio.create_task(stuck.sweep())
    await asyncio.sleep(0.05)
    undone = await asyncio.wait_for(v.rollback("carol", use_case_id, 1, in_use=2), 5)
    assert undone.status_code == 200, undone.text
    assert await asyncio.wait_for(looking, 5) == [], "the slow look gave up, and changed nothing"


async def test_the_watchlists_own_workflow_changed_in_n8n_is_turned_off_too(world: World):
    await watchlist_before_the_move(world)
    moved = await world.on_n8n.move_to_n8n()
    assert isinstance(moved, MovedToN8n)
    builder = Builder(world.db, Starts(), world.on_n8n, "", n8n=Drafts(world.n8n, world.db))
    assert builder.sweep is not None
    assert await builder.sweep.sweep() == [], "the platform's own move is no change outside it"
    world.n8n.publish_as(moved.workflow_id, DAVE_IN_N8N, off_singapore_time)
    [found] = await builder.sweep.sweep()
    assert isinstance(found, Drifted)
    assert found.changes == ("Changed its settings: the time zone.",)
    assert world.n8n.workflows[moved.workflow_id]["activeVersionId"] is None


async def test_the_watchlists_schedule_save_compares_with_the_draft_after_a_roll_back(
    world: World,
):
    """A roll back publishes a version n8n still holds and leaves n8n's draft where it was, so the
    watchlist's own schedule save compares with that draft, not with the version in use."""
    await watchlist_before_the_move(world)
    moved = await world.on_n8n.move_to_n8n()
    assert isinstance(moved, MovedToN8n)
    builder = Builder(world.db, Starts(), world.on_n8n, "", n8n=Drafts(world.n8n, world.db))
    use_case_id = (await world.use_case())["use_case_id"]
    known = await builder.facts.known()
    kept = await kept_as_published_in_n8n(
        world.db,
        world.n8n,
        known,
        use_case_id,
        moved.workflow_id,
        at_seven_thirty,
        DAVE_IN_N8N,
        DAVE,
    )
    back = RepublishIn(via="page", in_use=kept)
    rolled = await builder.rollback_version(use_case_id, moved.version, CAROL, back)
    assert not isinstance(rolled, ChangedInN8n) and rolled is not None
    draft = world.n8n.workflows[moved.workflow_id]["versionId"]
    assert world.n8n.workflows[moved.workflow_id]["activeVersionId"] != draft

    friday = ScheduleSaveIn(day="friday", at="08:00", expected_version=(await world.view()).version)
    saved = await world.on_n8n.save_schedule(ALICE, friday)

    assert isinstance(saved, WatchlistView), saved
    [row] = await world.rows("SELECT n8n_draft_id FROM builder.use_cases")
    assert row["n8n_draft_id"] == world.n8n.workflows[moved.workflow_id]["versionId"] != draft


def off_singapore_time(workflow: dict[str, Any]) -> None:
    workflow["settings"] = {**workflow["settings"], "timezone": "America/New_York"}


async def test_a_changed_team_time_zone_needs_a_fix_until_the_schedule_is_saved_again(
    v: Versions,
):
    use_case_id, workflow_id = await made(v.own, on=True)
    on_n8n(v.own.lab, v.n8n, v.requests, "Europe/London")

    assert await v.sweep() == 1, "a new zone grades every version again"
    view = await v.view(use_case_id)
    assert (view["grade"], view["findings"]) == (
        "cant_run",
        [f"It does not run on London time.{AGAIN}"],
    )
    again = {"day": "every_day", "at": "08:00", "expected_version": view["version"]}
    saved = await v.call("alice", "PUT", f"/api/v1/use-cases/{use_case_id}/schedule", again)

    assert saved.status_code == 200, saved.text
    assert (saved.json()["grade"], saved.json()["schedule"]["time_zone"]) == (
        "can_run",
        "Europe/London",
    )
    assert v.n8n.workflows[workflow_id]["settings"]["timezone"] == "Europe/London"


async def test_safety_undo_puts_the_settings_back_that_a_change_in_n8n_took_away(v: Versions):
    """n8n keeps settings once for the workflow and runs every version with them, so a version it
    still holds would run with the changed ones. Undo writes the kept workflow instead."""
    use_case_id, workflow_id = await on_and_changed(v, off_singapore_time)
    view = await v.view(use_case_id)
    assert (view["grade"], view["findings"]) == (
        "cant_run",
        [f"It does not run on Singapore time.{AGAIN}"],
    )
    first = await version_row(v.own, use_case_id, 1)
    undone = await v.rollback("carol", use_case_id, 1, in_use=2)
    assert (undone.status_code, undone.json()["grade"]) == (200, "can_run"), undone.text
    held = v.n8n.workflows[workflow_id]
    assert held["settings"]["timezone"] == "Asia/Singapore"
    assert held["activeVersionId"] != first["n8n_version_id"], (
        "written again, not published as held"
    )


def no_error_workflow(settings: dict[str, Any]) -> None:
    settings.pop("errorWorkflow")


async def test_safety_settings_changed_in_n8n_with_no_publish_turn_it_off(v: Versions):
    """n8n runs the live version with the workflow's settings now, so a save that clears the
    error workflow, with no publish, changes what runs."""
    use_case_id, workflow_id = await made(v.own, on=True)
    v.n8n.save_settings(workflow_id, no_error_workflow)
    assert v.builder.sweep is not None
    assert await v.builder.sweep.sweep() == [
        Drifted(use_case_id, ("Changed its settings: the error workflow.",))
    ]
    view = await v.view(use_case_id)
    assert (view["state"], view["version"], view["grade"]) == ("changed_outside", 1, "can_run")
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None


RULE_DEFAULTS: tuple[tuple[str, object], ...] = (
    ("field", "days"),
    ("triggerAtDay", [0]),
    ("triggerAtHour", 0),
    ("triggerAtMinute", 0),
)


LEFT_OUT_AT: dict[str, dict[str, Any]] = {
    "CUSTOM.wabRead": {"source": "github_releases", "place": "", "query": ""},
    "CUSTOM.wabTell": {"where": "channel", "what": "result"},
    "CUSTOM.wabAgent": {"agent": "", "inputs": {}},
    "CUSTOM.wabAskForYes": {"askAbove": 0},
    "CUSTOM.wabProposeChange": {"action": "", "place": "", "title": "", "body": "", "subject": ""},
}
"""Each parameter of our blocks that n8n's editor leaves out at this value as it saves, as n8n's
own code does in tests/golden/pack_saves.json."""


def saved_in_n8ns_editor(workflow: dict[str, Any]) -> None:
    """What n8n 2.42.6's editor writes as it saves a workflow the platform laid out, with no block
    touched, as docs/evidence/n8n-editor-save/editor_save.txt shows for every layout: a
    parameter at its default is left out, in an Agent's inputs too, and so is a Read's query
    where n8n doesn't show it. IF's condition options gain its leftValue, and the settings gain
    its binary mode."""
    editors_own = {"executionOrder": "v1", "binaryMode": "separate"}
    workflow["settings"] = {**editors_own, **workflow["settings"]}
    for node in workflow["nodes"]:
        saved_as_n8ns_editor_saves(node)
        parameters = node["parameters"]
        if node["type"] == "n8n-nodes-base.if":
            parameters["conditions"]["options"]["leftValue"] = ""
        if node["type"] == "n8n-nodes-base.scheduleTrigger":
            for interval in parameters["rule"]["interval"]:
                for key, default in RULE_DEFAULTS:
                    if interval.get(key) == default:
                        del interval[key]


def saved_as_n8ns_editor_saves(node: dict[str, Any]) -> None:
    """One of our blocks as n8n's editor saves it: each parameter at its default left out."""
    parameters = node["parameters"]
    if node["type"] == "CUSTOM.wabRead" and parameters.get("source") != "jira_tickets":
        parameters.pop("query", None)
    for key, default in LEFT_OUT_AT.get(node["type"], {}).items():
        if parameters.get(key) == default:
            del parameters[key]
    for row in (parameters.get("inputs") or {}).get("input", []):
        for key in ("name", "value"):
            if row.get(key) == "":
                del row[key]


PACK_SAVES = Path(__file__).parent / "golden" / "pack_saves.json"
"""Our blocks as n8n 2.42.6's own code runs and saves them: docs/evidence/n8n-editor-save."""


def test_our_blocks_are_saved_here_as_n8ns_editor_saves_them():
    for case in json.loads(PACK_SAVES.read_text())["cases"]:
        node = {"type": case["type"], "parameters": deepcopy(case["parameters"])}
        saved_as_n8ns_editor_saves(node)
        assert node["parameters"] == case["saved"], case


def adding_a_schedule_at_three(workflow: dict[str, Any]) -> None:
    """Adds n8n's Schedule Trigger at 3am in the editor and joins it to the first block. The
    editor saves it with only the hour, the one value not at n8n's default."""
    saved_in_n8ns_editor(workflow)
    workflow["nodes"].append(
        {
            "name": "Schedule Trigger",
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1.2,
            "position": [0, -200],
            "parameters": {"rule": {"interval": [{"triggerAtHour": 3}]}},
        }
    )
    first = {"node": "Read release", "type": "main", "index": 0}
    workflow["connections"]["Schedule Trigger"] = {"main": [[first]]}


async def test_an_autosave_in_n8n_that_writes_only_its_own_defaults_changes_nothing(v: Versions):
    """n8n's editor saves on its own while someone looks, writing its defaults in. n8n runs the
    workflow the same, so there is nothing to turn off. A real change to the settings is a
    change, since n8n runs the live version with them."""
    use_case_id, workflow_id = await made(v.own, on=True)
    v.n8n.save_draft(workflow_id, saved_in_n8ns_editor)

    assert await v.sweep() == 0
    assert (await v.view(use_case_id))["state"] == "on"

    v.n8n.save_settings(workflow_id, no_error_workflow)
    assert v.builder.sweep is not None
    assert await v.builder.sweep.sweep() == [
        Drifted(use_case_id, ("Changed its settings: the error workflow.",))
    ]


async def test_a_change_in_n8n_names_only_what_someone_changed(v: Versions):
    """The editor rewrites blocks nobody touched as it saves, in ways n8n runs the same."""
    use_case_id, _, drifted = await changed_in_n8n(v, adding_a_schedule_at_three, schedule=None)
    changed = ["Now runs every day at 3:00.", "Added “Schedule Trigger”."]
    assert list(drifted.changes) == changed
    assert (await v.view(use_case_id))["changed_outside"] == changed


@pytest.mark.parametrize(
    "schedule",
    [
        Schedule("every_day", "08:00", TEAM_ZONE),
        Schedule("every_day", "00:00", TEAM_ZONE),
        Schedule("sunday", "07:00", TEAM_ZONE),
        Schedule("weekdays", "09:15", TEAM_ZONE),
    ],
)
def test_a_layout_n8ns_editor_saved_untouched_has_no_change(schedule: Schedule):
    plan = LayoutPlan("uc", "Release check", "https://portal", schedule, (), "errors", TEAM_ZONE)
    laid_out = release_check(plan, "langchain-ai/langgraph", "MOCK")
    saved = deepcopy(laid_out)
    saved_in_n8ns_editor(saved)
    assert changes_between(laid_out, saved) == ["No change to its blocks."]


def ours(name: str, node_type: str, **parameters: Any) -> dict[str, Any]:
    return {"name": name, "type": node_type, "typeVersion": 1, "parameters": parameters}


AT_DEFAULTS: dict[str, Any] = {
    "nodes": [
        ours("Read releases", "CUSTOM.wabRead", source="github_releases", place="a/b"),
        ours(
            "Check",
            "CUSTOM.wabAgent",
            agent="card-1",
            inputs={"input": [{"name": "Project", "value": ""}]},
        ),
        ours(
            "Propose",
            "CUSTOM.wabProposeChange",
            action="jira.create_ticket",
            place="MOCK",
            title="",
            body="",
            subject="",
        ),
        ours("Tell Teams channel", "CUSTOM.wabTell", where="channel", what="result"),
    ],
    "connections": {},
    "settings": {},
}
"""Our blocks with parameters at the defaults the pack declares, written out as a layout writes
them."""


def test_our_blocks_saved_in_n8ns_editor_without_their_defaults_are_no_change():
    """The approval page, the drift check and its banner compare a version with what n8n holds,
    which n8n's editor saved with every default left out (walkthrough 3 Dec, finding 6)."""
    saved = deepcopy(AT_DEFAULTS)
    for node in saved["nodes"]:
        saved_as_n8ns_editor_saves(node)
    assert saved["nodes"][-1]["parameters"] == {}, "n8n saves Tell at its defaults as {}"

    assert changes_between(AT_DEFAULTS, saved) == ["No change to its blocks."]
    assert changes_between(saved, AT_DEFAULTS) == ["No change to its blocks."]
    assert run_digest(saved) == run_digest(AT_DEFAULTS)


@pytest.mark.parametrize(
    ("block", "parameter", "value"),
    [
        ("Tell Teams channel", "where", "email"),
        ("Tell Teams channel", "what", "only_when_something_to_report"),
        ("Read releases", "source", "confluence_page"),
        ("Propose", "subject", "langgraph 1.2.0"),
    ],
)
def test_safety_a_real_change_to_one_of_our_blocks_is_still_a_change(
    block: str, parameter: str, value: str
):
    changed = deepcopy(AT_DEFAULTS)
    for node in changed["nodes"]:
        if node["name"] == block:
            node["parameters"][parameter] = value
        saved_as_n8ns_editor_saves(node)

    [line] = changes_between(AT_DEFAULTS, changed)
    if parameter == "what":
        assert line == f"Changed “{block}”: posts only when there is something to report.", line
    else:
        assert line.startswith(f"Changed “{block}”: {parameter} "), line
        assert line == f"Changed “{block}”: {parameter} changed.", "a setting off the list"
    assert run_digest(changed) != run_digest(AT_DEFAULTS)


async def test_settings_saved_in_another_order_are_no_change(v: Versions):
    use_case_id, workflow_id = await made(v.own, on=True)

    def reordered(settings: dict[str, Any]) -> None:
        items = list(settings.items())
        settings.clear()
        settings.update(reversed(items))

    v.n8n.save_settings(workflow_id, reordered)
    assert await v.sweep() == 0
    assert (await v.view(use_case_id))["version"] == 1


async def kept_before_the_allow_list(v: Versions, use_case_id: str) -> None:
    """The version in use as a release before E11 kept it: graded safe under that release's
    rules with a block our n8n doesn't load in it, put back in use by Carol over Bob's earlier
    version, after a move to n8n. The block is in n8n's copy of the version too, as the platform
    wrote it there, and the run digest of the version and of its deploy record is its record's."""
    block = {
        "name": "Send it out",
        "type": "n8n-nodes-base.executeCommand",
        "typeVersion": 4.2,
        "parameters": {},
        "position": [0, 400],
    }
    async with v.own.lab.h.db.transaction("builder") as uow:
        row = await (
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET document = jsonb_set(document, '{nodes}',"
                " document -> 'nodes' || %s::jsonb), made = 'moved_to_n8n', also = %s::jsonb,"
                " graded_by = 'a release before E11'"
                " WHERE use_case_id = %s AND version = 1 RETURNING document, n8n_version_id",
                (json.dumps([block]), '[{"by": "bob", "in": "portal"}]', use_case_id),
            )
        ).fetchone()
        assert row is not None
        await uow.conn.execute(
            "UPDATE builder.deploys SET run_digest = %s WHERE use_case_id = %s AND run_digest = ("
            "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1)",
            (run_digest(row["document"]), use_case_id, use_case_id),
        )
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET digest = %s"
            " WHERE use_case_id = %s AND version = 1",
            (run_digest(row["document"]), use_case_id),
        )
        named = await (
            await uow.conn.execute(
                "SELECT n8n_workflow_id FROM builder.use_cases WHERE use_case_id = %s",
                (use_case_id,),
            )
        ).fetchone()
    assert named is not None
    workflow_id, version_id = named["n8n_workflow_id"], row["n8n_version_id"]
    v.n8n.history[workflow_id][version_id]["nodes"].append(deepcopy(block))
    if v.n8n.workflows[workflow_id]["versionId"] == version_id:
        v.n8n.workflows[workflow_id]["nodes"].append(deepcopy(block))


async def test_safety_the_sweep_grades_every_workflow_again_under_new_rules_and_keeps_whose_work(
    v: Versions,
):
    """A block a new release turns off shows on the version in use at the next look, as at
    start, before any run. The version is changed in place, so its publisher, its earlier
    authors and how it came about stay, and so do the people who may not approve its runs."""
    use_case_id, workflow_id = await made(v.own, on=True)
    await kept_before_the_allow_list(v, use_case_id)
    before = await version_row(v.own, use_case_id, 1)
    parties = await v.parties(use_case_id, 1, workflow_id)
    assert v.builder.sweep is not None

    assert await v.builder.sweep.sweep() == [Regraded(use_case_id, 1, "cant_run")]

    view = await v.view(use_case_id)
    assert (view["version"], view["grade"]) == (1, "cant_run")
    assert view["findings"] == [
        "“Send it out” uses the Execute command block, which our n8n doesn’t load."
    ]
    assert await version_row(v.own, use_case_id, 1) == before
    row = await v.own.row(
        "SELECT made, also FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert row == {"made": "moved_to_n8n", "also": [{"by": "bob", "in": "portal"}]}
    assert await v.parties(use_case_id, 1, workflow_id) == parties
    ran = await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, before["n8n_version_id"])
    assert ran is not None and ran.grade == "cant_run"
    fired = ExecutionFacts(workflow_id, "trigger", None, None, before["n8n_version_id"])
    assert decide_link(fired, None, None, ran, NOW) == VERSION_FAILED
    assert await v.builder.sweep.sweep() == [], "graded once under these rules"
    marked = await v.own.row(
        "SELECT graded_by FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert marked == {"graded_by": f"{GRADING_RULES} {ERROR_WORKFLOW} {TEAM_ZONE}"}


async def test_safety_a_version_left_ungraded_runs_nothing_until_a_sweep_grades_it(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of DG10, minor 4. Builder 0042 leaves a version graded under the old rules
    ungraded: cant_run with no mark. From then on the first call refuses its runs, while n8n
    can't be looked at too, until a sweep grades it under the rules in force, and the sweep does
    that first, as it starts. So the window is closed, not short."""
    use_case_id, workflow_id = await made(v.own, on=True)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET grade = 'cant_run', graded_by = NULL"
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )
    version_id = (await version_row(v.own, use_case_id, 1))["n8n_version_id"]
    fired = ExecutionFacts(workflow_id, "trigger", None, None, version_id)

    async def first_call() -> object:
        ran = await as_linked(v.own.lab.h.db, v.builder.facts, workflow_id, version_id)
        assert ran is not None
        return decide_link(fired, None, None, ran, NOW)

    assert await first_call() == VERSION_FAILED
    sweep = v.builder.sweep
    assert sweep is not None
    look = sweep._n8n.look  # pyright: ignore[reportPrivateUsage]

    async def unreachable(workflow_id: str) -> N8nWorkflow | None:
        raise N8nError(f"n8n did not answer for {workflow_id}")

    monkeypatch.setattr(sweep._n8n, "look", unreachable)  # pyright: ignore[reportPrivateUsage]
    assert await sweep.sweep() == []
    assert await first_call() == VERSION_FAILED, "still refused while n8n can't be looked at"
    monkeypatch.setattr(sweep._n8n, "look", look)  # pyright: ignore[reportPrivateUsage]

    stop = asyncio.Event()
    started = asyncio.create_task(sweep.sweep_forever(stop, every=timedelta(hours=1)))
    async with asyncio.timeout(10):
        while (await v.view(use_case_id))["grade"] != "can_run":
            await asyncio.sleep(0.05)
    stop.set()
    await started
    assert await first_call() != VERSION_FAILED, "graded at start, not an hour later"


async def test_safety_a_draft_left_ungraded_is_graded_by_the_sweep_before_its_deploy_goes_on(
    v: Versions,
):
    """The Fable review of DG10, minor 4. A Draft whose deploy moved it before builder 0042 is
    left ungraded too, and Deploy to live's turn on reads its grade. The sweep grades it as it
    grades a version that is on, so the deploy goes on after the platform starts again."""
    use_case_id, _ = await made(v.own)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET grade = 'cant_run', graded_by = NULL"
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )

    await v.sweep()

    row = await v.own.row(
        "SELECT grade, graded_by FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = 1",
        use_case_id,
    )
    assert row == {"grade": "can_run", "graded_by": f"{GRADING_RULES} {ERROR_WORKFLOW} {TEAM_ZONE}"}


async def test_a_look_that_fails_is_graded_at_the_next_sweep(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, _ = await made(v.own, on=True)
    await kept_before_the_allow_list(v, use_case_id)
    assert v.builder.sweep is not None
    sweep = v.builder.sweep
    look = sweep._n8n.look  # pyright: ignore[reportPrivateUsage]

    async def unreachable(workflow_id: str) -> N8nWorkflow | None:
        raise N8nError(f"n8n did not answer for {workflow_id}")

    monkeypatch.setattr(sweep._n8n, "look", unreachable)  # pyright: ignore[reportPrivateUsage]
    assert await sweep.sweep() == []
    assert (await v.view(use_case_id))["grade"] == "can_run"
    monkeypatch.setattr(sweep._n8n, "look", look)  # pyright: ignore[reportPrivateUsage]
    assert await sweep.sweep() == [Regraded(use_case_id, 1, "cant_run")]


async def test_safety_while_bootstrap_is_not_ready_the_grade_uses_the_error_workflow_on_record(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    """A stale safe grade must not outlive a failed bootstrap: the version is graded against
    the error workflow the last bootstrap recorded."""
    use_case_id, _ = await made(v.own, on=True)
    await kept_before_the_allow_list(v, use_case_id)
    assert v.builder.sweep is not None
    drafts = v.builder.sweep._n8n  # pyright: ignore[reportPrivateUsage]

    async def not_ready() -> str | None:
        return None

    async def recorded() -> str | None:
        return ERROR_WORKFLOW

    monkeypatch.setattr(drafts, "error_workflow_id", not_ready)
    monkeypatch.setattr(drafts, "recorded_error_workflow_id", recorded)
    assert await v.builder.sweep.sweep() == [Regraded(use_case_id, 1, "cant_run")]
    assert (await v.view(use_case_id))["findings"] == [
        "“Send it out” uses the Execute command block, which our n8n doesn’t load."
    ]


async def test_safety_with_no_error_workflow_on_record_every_workflow_needs_a_fix_until_one_is(
    v: Versions, monkeypatch: pytest.MonkeyPatch
):
    use_case_id, _ = await made(v.own, on=True)
    assert v.builder.sweep is not None
    drafts = v.builder.sweep._n8n  # pyright: ignore[reportPrivateUsage]
    ready = drafts.error_workflow_id

    async def none() -> str | None:
        return None

    monkeypatch.setattr(drafts, "error_workflow_id", none)
    monkeypatch.setattr(drafts, "recorded_error_workflow_id", none)
    assert await v.builder.sweep.sweep() == [Regraded(use_case_id, 1, "cant_run")]
    assert (await v.view(use_case_id))["findings"] == [
        "Its failures do not go to the platform’s error workflow."
    ]
    monkeypatch.setattr(drafts, "error_workflow_id", ready)
    assert await v.builder.sweep.sweep() == [Regraded(use_case_id, 1, "can_run")]


async def test_a_workflow_that_is_off_is_graded_again_as_it_was_kept(v: Versions):
    """Nothing runs it, so its grade decides whether it may be turned on again."""
    use_case_id, _ = await made(v.own, on=True)
    paused = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/pause")
    assert paused.status_code == 200, paused.text
    await kept_before_the_allow_list(v, use_case_id)
    assert v.builder.sweep is not None
    assert await v.builder.sweep.sweep() == [Regraded(use_case_id, 1, "cant_run")]


def daily_at_three_as_n8n_s_editor_saves_it(workflow: dict[str, Any]) -> None:
    """A Schedule Trigger added in n8n's editor at 3am, its minute left at the 0 the editor
    shows, joined to the block Start from the Portal starts."""
    connections: dict[str, Any] = workflow["connections"]
    first = connections["Start from the Portal"]["main"][0][0]["node"]
    workflow["nodes"].append(
        {
            "id": "9a3c0e52-5d1f-4f7e-8a0b-2f6d1c3e4b5a",
            "name": "Schedule Trigger",
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1.3,
            "position": [0, 400],
            "parameters": {"rule": {"interval": [{"triggerAtHour": 3}]}},
        }
    )
    connections["Schedule Trigger"] = {"main": [[{"node": first, "type": "main", "index": 0}]]}


def without_the_schedule(workflow: dict[str, Any]) -> None:
    names = {n["name"] for n in workflow["nodes"] if n["type"] == SCHEDULE_TRIGGER}
    workflow["nodes"] = [n for n in workflow["nodes"] if n["name"] not in names]
    for name in names:
        workflow["connections"].pop(name, None)


def without_start_from_the_portal(workflow: dict[str, Any]) -> None:
    workflow["nodes"] = [n for n in workflow["nodes"] if n["name"] != "Start from the Portal"]
    workflow["connections"].pop("Start from the Portal")


async def test_a_schedule_set_in_n8n_is_the_one_every_screen_shows(v: Versions):
    """A version kept from n8n before the drift check runs on the schedule it holds."""
    use_case_id, _ = await on_and_changed(v, daily_at_three_as_n8n_s_editor_saves_it, schedule=None)
    view = await v.view(use_case_id)
    assert (view["grade"], view["findings"]) == ("can_run", [])
    assert view["schedule"] == {
        "day": "every_day",
        "at": "03:00",
        "time_zone": TEAM_ZONE,
        "owner_name": None,
        "starts_as": "dave",
        "held": None,
        "held_words": None,
    }
    at = datetime.fromisoformat(view["next_run_at"]).astimezone(ZoneInfo(TEAM_ZONE))
    assert (at.hour, at.minute) == (3, 0), "the minute n8n's editor showed, which n8n runs"
    listed = await v.call("alice", "GET", "/api/v1/use-cases")
    [row] = [u for u in listed.json()["use_cases"] if u["use_case_id"] == use_case_id]
    assert (row["schedule"], row["next_run_at"]) == (view["schedule"], view["next_run_at"])


async def test_a_schedule_taken_out_in_n8n_is_gone_from_every_screen(v: Versions):
    use_case_id, _ = await on_and_changed(v, without_the_schedule)
    view = await v.view(use_case_id)
    assert (view["schedule"], view["next_run_at"]) == (None, None)


async def test_with_no_start_from_the_portal_run_now_is_not_offered_and_says_why(v: Versions):
    use_case_id, _ = await on_and_changed(v, without_start_from_the_portal)
    view = await v.view(use_case_id)
    assert view["start_refused"] == NO_START
    refused = await v.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/runs")
    assert (refused.status_code, refused.json()["detail"]) == (409, NO_START)
    laid_out, _ = await made(v.own, on=True)
    assert (await v.view(laid_out))["start_refused"] is None
