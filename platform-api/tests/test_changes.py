"""A change to a live workflow, made in the sandbox n8n (ADR 0058, decision 5 and point 5), end to
end in platform-api on a fake n8n, with the gateway's draft routes and the test run's outcome
faked. A person changes a copy of the version in use in the sandbox n8n, Done reads it back and
checks it, and only Deploy to live puts it live (ADR 0061): with approval on, after one Approver
who isn't a party says yes, and with it off, at once. Either way the one real test run must pass
first. The live version keeps running until then, and Pause never waits for any of it. Where
there is no sandbox n8n, nothing is offered."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

import psycopg
import pytest

from platform_api.auth import DEV_PEOPLE
from platform_api.builder import changes as changes_module
from platform_api.builder.beside_deploys import NOT_AS_PRESSED, BesideDeploys, WentLive
from platform_api.builder.changes import (
    ANOTHER_GOING,
    APPROVAL_LINE,
    APPROVAL_OFF,
    APPROVED,
    CANT_READ_DETAILS,
    CHECKED_ONLY,
    COPY_GONE,
    COPY_REFUSED,
    DONE_FIRST,
    EDIT_TO_FIX,
    FLAGGED,
    LIVE,
    STALE,
    TEST_FAILED,
    WAITS_NOW,
    Changes,
    candidate_of,
    only_the_opener,
)
from platform_api.builder.deploys import POLL, Deploys, HeldNow, Passed, Stop
from platform_api.builder.deploys import TEST_FAILED as DEPLOY_TEST_FAILED
from platform_api.builder.drafted_sandbox import owner_of
from platform_api.builder.drafted_workflows import NOTHING_CHANGED, DraftedWorkflows
from platform_api.builder.layout import (
    NEWER,
    READ_RELEASE,
    RECORD,
    NoteLine,
    schedule_rule,
    when_label,
)
from platform_api.builder.place_links import Named
from platform_api.builder.simulations import SIMULATING, Simulating, Simulations
from platform_api.builder.sweep import Drifted
from platform_api.builder.versions import changes_between, run_digest
from platform_api.db import hold_workflow, json
from platform_api.orchestration import (
    GRADE_RULE,
    KNOWN_WRITES_RULE,
    NO_SANDBOX,
    DraftCopyOut,
    HeldCopyOut,
    NotSimulated,
    Schedule,
    ScheduleBook,
    copy_owner,
    grade,
    sandbox_form,
    unpinned_for_tests,
    workflow_digest,
)
from platform_api.orchestration.approval_control import ApprovalControl
from platform_api.orchestration.deploy_approvals import DeployApprovals, DeployAsk, SetUpRequest
from platform_api.orchestration.n8n import N8nError, N8nWorkflow
from platform_api.orchestration.n8n_calls import Recorded
from platform_api.orchestration.people_store import People
from platform_api.orchestration.teams import SUMMARY_LIMIT
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, RunId
from platform_api.wiring import BuilderTrials, BuilderTries
from tests.conftest import PostgresUrls
from tests.held_connections import tracked
from tests.support import (
    BOB,
    PRESSES_AT_ONCE,
    RESENT,
    TEAM_ZONE,
    approval_off,
    card_lines,
    deploy_requests,
    deploys_of,
    line_text,
    pressed_at_once,
    stopped_before_it_was_kept,
)
from tests.test_checks_before_deploy import REPO, UNFIT, FakePlaces, fitting, unfit
from tests.test_deploy_approvals import Channel
from tests.test_drafted_layout import ERROR_WORKFLOW, ZONE, checked, hacker_news
from tests.test_drafted_simulations import READER_CARD, Cards, Driver, case, simulated
from tests.test_drafted_workflows import HELD, Channels, Drafter, Editors, Facts, N8n, Sandbox
from tests.test_fix_deploy import fields_set_first, record_the_run
from tests.test_n8n_lifecycle import MONDAY_NINE, made, version_row
from tests.test_n8n_versions import DAVE_IN_N8N, Versions, at_seven_thirty, lab, v, without_yes

pytestmark = pytest.mark.anyio

__all__ = ["lab", "v"]


class Trials(BuilderTrials):
    """The builder's own test run and turn on, with how the deploy's test run ended set by the
    test: None while it runs."""

    answer: Passed | Stop | None = None

    async def outcome(self, run_id: str) -> Passed | Stop | None:
        return self.answer


@dataclass
class Gated:
    """A simulation that runs until the test lets it end."""

    let_go: asyncio.Event = field(default_factory=asyncio.Event)

    async def run(
        self, version: Mapping[str, Any], never_propose: frozenset[str] = frozenset()
    ) -> NotSimulated:
        await self.let_go.wait()
        return NotSimulated("Nothing to try here.", again=False)


OLDER_GRADE = {"rule": KNOWN_WRITES_RULE, "grade": "2026-12-06", "agents": [], "never_propose": []}
"""What a result was graded on, by the grade before this one."""
NOTHING_TRIED = {
    "tried": 0,
    "passed": 0,
    "cases": [],
    "not_tried": [],
    "not_reached": [],
    "failed": [],
}


@dataclass
class ChangeLab:
    v: Versions
    changes: Changes
    approvals: DeployApprovals
    sandbox: Sandbox
    trials: Trials
    channel: Channel
    simulations: Simulations
    deploys: Deploys
    control: ApprovalControl

    async def call(self, user: str, method: str, path: str, body: Any = None) -> Any:
        return await self.v.call(user, method, path, body)

    async def live(self) -> tuple[str, str]:
        """A workflow on in the platform's n8n, which the lab deploys with approval off, and
        approval back on."""
        made_on = await made(self.v.own, on=True)
        await self.control.always_ask(BOB)
        return made_on

    async def open(self, use_case_id: str, user: str = "alice") -> dict[str, Any]:
        r = await self.call(user, "POST", f"/api/v1/use-cases/{use_case_id}/changes")
        assert r.status_code == 200, r.text
        return r.json()

    def edit(self, change: Mapping[str, Any], how: Callable[[dict[str, Any]], None]) -> None:
        """The person changes their copy in the sandbox n8n's editor."""
        copy_id = change["editor_url"].rsplit("/", 1)[-1]
        how(self.sandbox.held[copy_id])

    async def done(self, change: Mapping[str, Any], user: str = "alice") -> dict[str, Any]:
        r = await self.call(user, "POST", f"/api/v1/changes/{change['change_id']}/done")
        assert r.status_code == 200, r.text
        return r.json()

    async def deploy(self, change: Mapping[str, Any], user: str = "alice") -> dict[str, Any]:
        r = await self.press(change, user)
        assert r.status_code == 200, r.text
        return r.json()

    async def press(self, change: Mapping[str, Any], user: str = "alice") -> Any:
        return await self.call(user, "POST", f"/api/v1/changes/{change['change_id']}/deploy")

    async def sent(self, how: Callable[[dict[str, Any]], None] = at_seven_thirty) -> Any:
        """A change Alice made and deployed to live, waiting for an Approver."""
        use_case_id, workflow_id = await self.live()
        change = await self.open(use_case_id)
        self.edit(change, how)
        await self.done(change)
        return use_case_id, workflow_id, await self.deploy(change)

    async def work(self) -> None:
        """The approvals' jobs, the deploys' steps and the changes' worker, until nothing is
        due, with the clock on by the time a deploy waits to look at its test run again."""
        for _ in range(6):
            await self.approvals.work_once()
            await self.deploys.work_once()
            await self.changes.work_once()
            self.v.own.lab.h.advance(POLL)

    async def deploy_of(self, change_id: str) -> Any:
        deploy = await self.deploys.of_subject(change_id)
        assert deploy is not None
        return deploy

    async def page(self, approval_id: str, user: str) -> dict[str, Any]:
        r = await self.call(user, "GET", f"/api/v1/deploy-approvals/{approval_id}")
        assert r.status_code == 200, r.text
        return r.json()

    async def decide(self, approval_id: str, user: str, verdict: str = "approve") -> Any:
        page = await self.page(approval_id, user)
        body = {"verdict": verdict, "digest": page["digest"]}
        if verdict == "decline":
            body["reason"] = "Not needed"
        return await self.call(
            user, "POST", f"/api/v1/deploy-approvals/{approval_id}/decisions", body
        )

    def copy_of(self, change_id: str) -> str | None:
        """The copy the gateway holds for the change, under the change as its owner."""
        owner = copy_owner("change", change_id)
        held = (wf for (o, _), wf in self.sandbox.index.items() if o == owner)
        return next((wf for wf in held if wf in self.sandbox.n8n), None)

    async def change(self, change_id: str, user: str = "alice") -> dict[str, Any]:
        r = await self.call(user, "GET", f"/api/v1/changes/{change_id}")
        assert r.status_code == 200, r.text
        return r.json()


def lab_of(
    v: Versions,
    sandbox: Sandbox | None,
    driver: Simulating | None = None,
    places: FakePlaces | None = None,
) -> ChangeLab:
    lab = v.own.lab
    db = lab.h.db
    people: People = lab.app.state.people
    channel = Channel()
    approvals = DeployApprovals(db, channel, people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db,
        Drafter(),
        approvals,
        Facts(),
        N8n(),
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        Editors(offered=sandbox is not None),
        sandbox=sandbox,
    )
    approvals.serve(drafted)
    control = ApprovalControl(db, people)
    trials = Trials(lab.builder, lab.h.orchestrator)
    deploys = Deploys(db, approvals, control, people, trials, lab.builder, HeldNow(HELD))
    drafted.serve_deploys(deploys)
    lab.builder.serve_going_back(deploys)
    simulations = Simulations(db, driver)
    changes = Changes(
        db,
        approvals,
        Editors(offered=sandbox is not None),
        sandbox,
        simulations,
        lab.builder,
        deploys,
        TEAM_TIME_ZONE.key,
        places=places,
        schedules=ScheduleBook(db),
    )
    drafted.serve_side(changes)
    BesideDeploys(db, changes, BuilderTries(lab.builder), deploys)
    lab.app.state.drafted = drafted
    lab.app.state.changes = changes
    lab.app.state.approval_control = control
    return ChangeLab(
        v, changes, approvals, sandbox or Sandbox(), trials, channel, simulations, deploys, control
    )


@pytest.fixture
async def c(v: Versions) -> AsyncIterator[ChangeLab]:
    assert {p.id for p in DEV_PEOPLE} >= {"alice", "bob", "carol"}
    yield lab_of(v, Sandbox())


async def test_a_copy_refused_for_a_key_says_where_the_key_is(c: ChangeLab):
    use_case_id, _ = await c.live()
    key_in = "A value in “Call it” looks like a key. Put keys on Settings, Systems, not in a block."
    c.sandbox.refuses = [(key_in,)]

    r = await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/changes")

    assert r.status_code == 409, r.text
    assert r.json()["detail"] == f"{COPY_REFUSED} {key_in}"


async def test_a_copy_of_the_version_in_use_opens_in_the_person_s_own_sandbox_space(c: ChangeLab):
    use_case_id, workflow_id = await c.live()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    first = await version_row(c.v.own, use_case_id, 1)

    change = await c.open(use_case_id)

    assert (change["state"], change["base_version"]) == ("open", 1)
    assert change["said"] == (
        "It’s open in n8n. The live version keeps running until you deploy the copy."
    )
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    assert c.sandbox.held[copy_id] == sandbox_form(first["document"]), "the live version, no keys"
    assert c.sandbox.spaces[copy_id] == "alice@example.test"
    assert c.copy_of(change["change_id"]) == copy_id
    assert c.sandbox.n8n[copy_id] == workflow_digest(first["document"]), "the live version's"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live, "the live one keeps running"
    assert await c.open(use_case_id) == change, "opening it again answers the same change"

    carol = await c.call("carol", "POST", f"/api/v1/use-cases/{use_case_id}/changes")
    assert carol.status_code == 409
    assert carol.json()["detail"].startswith("Alice is changing it in n8n since ")
    shown = (await c.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()
    assert (shown["can_change"], shown["change"]["editor_url"]) == (False, None)
    bob = await c.call("bob", "POST", f"/api/v1/use-cases/{use_case_id}/changes")
    assert bob.status_code == 403, "an Approver never changes a workflow"


async def test_someone_without_n8n_access_reads_who_has_a_change_open_and_since_when(
    c: ChangeLab,
):
    """Walk Z1, W1: Alice has no n8n access, and Carol has a change open. Alice reads whose it is
    and since when, before the line about access, and may still discard it, as any Operator
    may."""
    use_case_id, _ = await c.live()
    opened = await c.open(use_case_id, "carol")
    cast(Editors, c.changes._editors).with_access = frozenset({"carol"})
    c.v.own.lab.h.advance(timedelta(days=2))

    shown = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()

    since = datetime.fromisoformat(opened["opened_at"]).astimezone(TEAM_TIME_ZONE)
    assert shown["why_not"] == (
        f"Carol is changing it in n8n since {since:%a} {since.day} {since:%b}, {since:%H:%M}."
    )
    assert (shown["can_change"], shown["change"]["can_discard"]) == (False, True)


async def test_where_there_is_no_sandbox_nothing_is_offered(v: Versions):
    c = lab_of(v, None)
    use_case_id, _ = await c.live()
    shown = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()
    assert (shown["can_change"], shown["why_not"], shown["change"]) == (False, NO_SANDBOX, None)
    opened = await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/changes")
    assert (opened.status_code, opened.json()["detail"]) == (409, NO_SANDBOX)


def newer_saved_by_the_editor(workflow: dict[str, Any]) -> None:
    """Newer? as n8n's editor saves it once someone changed it and put it back as it was: the
    same condition, with the empty left value the editor writes in, which n8n fills in anyway."""
    for node in workflow["nodes"]:
        if node["name"] == NEWER:
            node["parameters"]["conditions"]["options"]["leftValue"] = ""


async def test_a_copy_put_back_as_it_was_is_not_sent_as_a_change(c: ChangeLab):
    """Walk, 12 Dec 2026: a copy changed and put back by hand is no change to approve. Done
    compares it with the live version as n8n runs it, and when nothing differs it says so and
    sends nothing, as for a copy nobody touched (principle 7)."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, newer_saved_by_the_editor)

    done = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert (done.status_code, done.json().get("changes")) == (409, None), "sent as a change"
    assert done.json()["detail"] == NOTHING_CHANGED
    assert (await c.change(change["change_id"]))["state"] == "open", "she can go on changing it"


async def test_done_reads_the_copy_back_checks_it_and_says_what_changed(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    unchanged = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")
    assert (unchanged.status_code, unchanged.json()["detail"]) == (409, NOTHING_CHANGED)
    c.edit(change, at_seven_thirty)
    carol = await c.call("carol", "POST", f"/api/v1/changes/{change['change_id']}/done")
    assert (carol.status_code, carol.json()["detail"]) == (403, only_the_opener("Alice"))

    done = await c.done(change)

    assert (done["state"], done["grade"], done["editor_url"]) == ("checked", "can_run", None)
    assert done["changes"] == ["Now runs every day at 7:30."]
    assert (done["can_deploy"], done["why_not_deploy"], done["approval_off"]) == (
        True,
        None,
        False,
    )
    reopened = await c.open(use_case_id)
    assert (reopened["state"], reopened["changes"]) == ("open", []), "Alice changes it more"


async def test_i3_a_done_with_nothing_changed_says_so_in_the_team_lead_s_words_and_offers_no_deploy(
    c: ChangeLab,
):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    unchanged = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")
    assert (unchanged.status_code, unchanged.json()["detail"]) == (409, "Nothing changed yet.")
    after = await c.change(change["change_id"])
    assert (after["state"], after["can_deploy"], after["changes"]) == ("open", False, [])


async def test_done_takes_the_copy_out_of_the_person_s_space_so_no_later_edit_goes_unseen(
    c: ChangeLab,
):
    use_case_id, _ = await c.live()
    base = workflow_digest((await version_row(c.v.own, use_case_id, 1))["document"])
    change = await c.open(use_case_id)
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    c.edit(change, at_seven_thirty)

    await c.done(change)

    assert c.sandbox.returns == [(base, copy_id)], "only the change's own copy goes back"
    assert c.sandbox.spaces.get(copy_id) is None, "Alice can no longer change what she sends"
    sent = await c.deploy(change)
    assert sent["state"] == "sent" and c.sandbox.spaces.get(copy_id) is None
    reopened = await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/changes")
    assert (reopened.status_code, reopened.json()["detail"]) == (409, WAITS_NOW)
    assert c.sandbox.spaces.get(copy_id) is None, "a change on its way stays out of her space"


async def test_edit_in_the_sandbox_after_done_puts_the_copy_back_as_done_left_it(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    c.edit(change, at_seven_thirty)
    await c.done(change)

    reopened = await c.open(use_case_id)

    assert reopened["editor_url"].rsplit("/", 1)[-1] == copy_id
    assert c.sandbox.spaces[copy_id] == "alice@example.test"
    again = await c.done(reopened)
    assert again["changes"] == ["Now runs every day at 7:30."], "her change came back with it"
    assert c.sandbox.spaces.get(copy_id) is None and c.sandbox.adopted == []

    c.sandbox.index.clear()
    after_restart = await c.open(use_case_id)
    assert after_restart["editor_url"].rsplit("/", 1)[-1] == copy_id, "the gateway took it back"
    assert c.sandbox.spaces[copy_id] == "alice@example.test"
    assert (await c.done(after_restart))["changes"] == ["Now runs every day at 7:30."]


async def test_a_done_that_keeps_nothing_leaves_the_copy_in_the_person_s_space(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    c.sandbox.index.clear()

    unchanged = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert (unchanged.status_code, unchanged.json()["detail"]) == (409, NOTHING_CHANGED)
    assert c.sandbox.spaces[copy_id] == "alice@example.test", "she puts it right there"
    c.sandbox.keeps_in_spaces = True
    c.edit(change, at_seven_thirty)
    stuck = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")
    assert stuck.status_code == 503 and (await c.change(change["change_id"]))["state"] == "open"


def wrote_a_sticky_note(document: dict[str, Any]) -> None:
    document["nodes"].append(
        {
            "id": "note-ask-bob",
            "name": "Note",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "position": [0, -200],
            "parameters": {"content": "Ask Bob first."},
        }
    )


def moved_a_block(document: dict[str, Any]) -> None:
    node = next(n for n in document["nodes"] if n["type"] != "n8n-nodes-base.stickyNote")
    node["position"] = [node["position"][0] + 200, node["position"][1] + 100]


@pytest.mark.parametrize(
    ("edits", "said"),
    [
        ((wrote_a_sticky_note,), "Nothing to save. Sticky notes aren’t kept."),
        ((moved_a_block,), "Nothing to save. Where blocks sit isn’t kept."),
        (
            (wrote_a_sticky_note, moved_a_block),
            "Nothing to save. Sticky notes and where blocks sit aren’t kept.",
        ),
    ],
)
async def test_a_done_with_only_what_a_change_doesn_t_keep_names_it(
    c: ChangeLab, edits: tuple[Callable[[dict[str, Any]], None], ...], said: str
):
    """I28: a live change's Done said a bare "Nothing changed yet." for an edit to sticky notes or
    where blocks sit. It names what isn't kept, in a draft's words (principles 4 and 7)."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    for edit in edits:
        c.edit(change, edit)

    done = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert (done.status_code, done.json()["detail"]) == (409, said)
    assert (await c.change(change["change_id"]))["state"] == "open"


async def test_its_scenarios_run_before_it_can_be_deployed(v: Versions):
    driver = Gated()
    c = lab_of(v, Sandbox(), driver)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    early = await c.press(change)
    assert (early.status_code, early.json()["detail"]) == (409, DONE_FIRST)
    c.edit(change, at_seven_thirty)

    done = await c.done(change)
    assert (done["state"], done["can_deploy"], done["why_not_deploy"]) == (
        "read_back",
        False,
        SIMULATING,
    )
    refused = await c.press(change)
    assert (refused.status_code, refused.json()["detail"]) == (409, SIMULATING)

    driver.let_go.set()
    await c.simulations.settle()
    assert (await c.change(change["change_id"]))["state"] == "checked"


async def test_a_result_an_older_grade_graded_is_tried_again_and_deploy_waits_for_it(
    v: Versions,
):
    """Browser check of d39c9c2ae: a change checked before GRADE_RULE changed counted its result
    as never tried, still read "Checked on practice systems", offered Deploy to live, and nothing
    tried it again, since only Done claims a try. Its first read, or a press, tries it again, and
    until then the change reads as a fresh one does while its practice runs."""
    driver = Gated()
    c = lab_of(v, Sandbox(), driver)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    driver.let_go.set()
    await c.simulations.settle()
    change_id = change["change_id"]
    assert (await c.change(change_id))["state"] == "checked"
    db = c.v.own.lab.h.db
    async with db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.simulations SET state = 'done', finished_at = started_at, said = NULL,"
            " result = %s WHERE digest = (SELECT digest FROM builder.changes"
            " WHERE change_id = %s)",
            (json({**NOTHING_TRIED, "graded_on": OLDER_GRADE}), change_id),
        )
    driver.let_go.clear()

    refused = await c.press(change)
    assert (refused.status_code, refused.json()["detail"]) == (409, SIMULATING)
    shown = await c.change(change_id)
    assert (shown["state"], shown["simulation"]["state"]) == ("read_back", "running")
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, SIMULATING)
    assert CHECKED_ONLY not in shown["said"]

    driver.let_go.set()
    await c.simulations.settle()
    after = await c.change(change_id)
    assert (after["state"], after["simulation"]["state"]) == ("checked", "not_run")


async def test_a_result_whose_facts_can_t_be_read_now_says_so_and_deploy_waits(v: Versions):
    """I27: when the platform couldn't read a workflow's details, a change read "Trying it on
    practice systems." with nothing running, and Deploy to live was refused. It says why now, and
    Deploy to live still waits until the details can be read again."""
    driver = Gated()
    c = lab_of(v, Sandbox(), driver)
    cards = Cards(fails=True)
    c.simulations.knows_agents_from(cards.known)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    driver.let_go.set()
    await c.simulations.settle()
    change_id = change["change_id"]
    agents = {"agents": [READER_CARD], "never_propose": [READER_CARD]}
    graded_on = {**OLDER_GRADE, "grade": GRADE_RULE, **agents}
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.simulations SET state = 'done', finished_at = started_at, said = NULL,"
            " result = %s WHERE digest = (SELECT digest FROM builder.changes"
            " WHERE change_id = %s)",
            (json({**NOTHING_TRIED, "graded_on": graded_on}), change_id),
        )

    shown = await c.change(change_id)
    assert (shown["state"], shown["simulation"]["state"]) == ("read_back", "not_started")
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, CANT_READ_DETAILS)
    assert SIMULATING not in shown["said"] and CHECKED_ONLY not in shown["said"]
    refused = await c.press(change)
    assert (refused.status_code, refused.json()["detail"]) == (409, CANT_READ_DETAILS)

    cards.fails = False
    after = await c.change(change_id)
    assert (after["state"], after["simulation"]["state"]) == ("checked", "done")
    assert after["why_not_deploy"] != CANT_READ_DETAILS


async def test_the_words_follow_what_its_scenarios_found_on_practice_systems(v: Versions):
    """Walk 11, major 3: a change whose only case failed read "Checked on practice systems.
    Deploy it to live when it’s ready." The words lead with what failed, the cases show with
    their marks, and Deploy to live stays, since the Approver reads the result too."""
    failed = simulated(case("happy_path", "failed", "It failed at “Edit Fields”."))
    passed = simulated(case("happy_path", "passed"))
    c = lab_of(v, Sandbox(), Driver(answers=[failed, passed]))
    use_case_id, _ = await c.live()

    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    await c.simulations.settle()
    shown = await c.change(change["change_id"])

    assert shown["said"] == "Some cases failed."
    assert [(x["kind"], x["verdict"]) for x in shown["simulation"]["cases"]] == [
        ("happy_path", "failed")
    ]
    assert (shown["can_deploy"], shown["why_not_deploy"]) == (True, None)

    def renamed_too(workflow: dict[str, Any]) -> None:
        """A candidate of its own, since a digest is tried once."""
        at_seven_thirty(workflow)
        workflow["name"] = "Release check, again"

    await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/discard")
    again = await c.open(use_case_id)
    c.edit(again, renamed_too)
    await c.done(again)
    await c.simulations.settle()
    assert (await c.change(again["change_id"]))["said"] == (
        "Checked on practice copies. Deploy it to live when it’s ready."
    )


def held_off(workflow: dict[str, Any]) -> None:
    """Adds a block the platform holds off, which can't run here whatever anyone approves."""
    workflow["nodes"].append(
        {
            "name": "Run another workflow",
            "type": "n8n-nodes-base.executeWorkflow",
            "typeVersion": 1.2,
            "parameters": {},
            "position": [0, 400],
        }
    )


async def test_a_change_with_a_stop_can_t_be_deployed(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, held_off)
    done = await c.done(change)
    assert done["grade"] == "cant_run" and done["findings"]
    refused = await c.press(change)
    assert (refused.status_code, refused.json()["detail"]) == (409, done["why_not_deploy"])
    assert await c.deploys.of_subject(change["change_id"]) is None


async def test_a_change_with_a_stop_says_why_and_the_next_step_for_whoever_reads_it(c: ChangeLab):
    """Walk 11, major 2: the page said only that it can't run, and to make a sandbox copy, while
    the copy was already open. The checker's words for each stop say why, and a risk note isn't
    one. Only the person who made the copy can edit it in the sandbox."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)

    def stopped_and_risky(workflow: dict[str, Any]) -> None:
        held_off(workflow)
        without_yes(workflow)

    c.edit(change, stopped_and_risky)
    done = await c.done(change)
    note = "“Create ticket” makes its changes with no approval on each run."
    stops = [f for f in done["findings"] if f != note]
    assert note in done["findings"] and any("“Run another workflow”" in f for f in stops)

    assert done["why_not_deploy"] == " ".join([FLAGGED, *stops, EDIT_TO_FIX])
    assert note not in done["why_not_deploy"], "a risk note never stops it"
    carol = (await c.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}/change")).json()
    assert carol["change"]["why_not_deploy"] == " ".join(
        [FLAGGED, *stops, "Only Alice can edit it in n8n."]
    ), "not her copy, so she reads who can fix it"


async def test_a_change_that_can_t_run_leads_with_why_and_its_practice_result_follows(
    v: Versions,
):
    """Walk 12, minor 4: NW11's change led with "Some practice cases failed.",
    and why it can't be deployed sat below Discard. That it can't run decides what the person
    can do, so it leads, and the cases on practice systems follow."""
    failed = simulated(case("happy_path", "failed", "It failed at “Edit Fields”."))
    c = lab_of(v, Sandbox(), Driver(answers=[failed]))
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, held_off)
    await c.done(change)
    await c.simulations.settle()

    shown = await c.change(change["change_id"])

    assert shown["said"].startswith(FLAGGED), shown["said"]
    assert shown["said"] == shown["why_not_deploy"], "one reason, said once"
    assert [(x["kind"], x["verdict"]) for x in shown["simulation"]["cases"]] == [
        ("happy_path", "failed")
    ]


async def test_a_change_that_takes_the_yes_away_runs_with_a_risk_note(c: ChangeLab):
    """The write runs with no approval on each run, which the change's findings name, and it
    can still be deployed (ADR 0061, section 5)."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, without_yes)
    done = await c.done(change)
    assert done["grade"] == "can_run"
    assert done["findings"] == ["“Create ticket” makes its changes with no approval on each run."]
    assert "Deleted “Ask an Approver”." in done["changes"]
    assert (done["can_deploy"], done["why_not_deploy"]) == (True, None)
    pressed = await c.press(change)
    assert pressed.status_code == 200, pressed.text
    assert await c.deploys.of_subject(change["change_id"]) is not None


async def test_its_maker_and_presser_can_t_approve_and_the_page_leads_with_what_changed(
    c: ChangeLab,
):
    _, _, sent = await c.sent()
    assert sent["state"] == "sent"
    approval_id = sent["approval_id"]

    page = await c.page(approval_id, "bob")
    assert page["you_can_decide"] is True
    assert page["drafted_id"] == sent["change_id"] and page["revision"] == 2
    assert page["change"]["changes"] == ["Now runs every day at 7:30."]
    assert page["change"]["made_by"] == "Alice"
    assert page["report"]["approval"] == APPROVAL_LINE
    assert page["approvers"] == 1, "walk 9, m2: who approves each run shows on a change's page too"
    own = await c.page(approval_id, "alice")
    assert own["you_can_decide"] is False, "Alice made it and pressed Deploy to live"
    refused = await c.decide(approval_id, "alice")
    assert refused.status_code == 403
    await c.approvals.work_once()
    title = line_text(c.channel.posted[-1].card.model_dump()["title"])
    assert title == "Deploy to live: a change to LangGraph release check"


async def test_the_teams_card_leads_with_what_changed_as_the_approval_page_does(c: ChangeLab):
    """Walkthrough 3, H-03: the card said only "A change to a live workflow, made in the
    sandbox", while the page led with "Now runs every Monday at 11:00"."""
    _, _, sent = await c.sent()
    page = await c.page(sent["approval_id"], "bob")
    await c.approvals.work_once()

    assert page["change"]["changes"] == ["Now runs every day at 7:30."]
    assert page["compared"]["changes"] == ["Now runs every day at 7:30."]
    assert card_lines(page, "changed") == [
        "No version of this workflow was approved before, so read all of it.",
        "Version 1 went live without an Approver. 1 difference from version 1 is on the page.",
    ]
    assert c.channel.posted[-1].card.model_dump(mode="json") == page["card"]
    assert card_lines(page, "asked_by")[1] == "Alice made the change in n8n."


def test_the_card_names_what_changed_as_far_as_it_fits_and_says_how_many_more():
    tail = "Open the request to see them all."
    short = [f"Added “Step {n}”." for n in range(5)]
    assert changes_module.in_short_of(short) == f"{' '.join(short[:3])} And 2 more. {tail}"
    name = "Read the latest releases of the project on GitHub every week, number"
    long = [f"Changed “{name} {n}”." for n in range(4)]
    said = changes_module.in_short_of(long)
    assert len(said) <= SUMMARY_LIMIT and "…" not in said
    assert said.startswith(long[0]) and said.endswith(tail)
    shown = sum(line in said for line in long)
    assert 0 < shown < len(long) and f"And {len(long) - shown} more." in said


async def test_only_a_setting_the_sandbox_copy_changed_says_it_was_set_there(c: ChangeLab):
    """Walkthrough 3, F-07: the change approval said Set in the sandbox under every setting,
    though only the run time had changed."""
    _, _, sent = await c.sent()

    settings = (await c.page(sent["approval_id"], "bob"))["report"]["settings"]

    said = {"".join(part["text"] for part in s["label"]): s["said"] for s in settings}
    assert said.pop("Run time") == "Set in n8n"
    assert said, "the workflow has settings the change left alone"
    assert set(said.values()) == {"Not changed"}, said


async def test_the_yes_tries_it_beside_the_live_version_and_puts_it_live_once_its_test_passes(
    c: ChangeLab,
):
    use_case_id, workflow_id, sent = await c.sent()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201

    await c.work()
    tried = await c.change(sent["change_id"])
    assert tried["state"] == "tried"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live, "still the old one live"
    deploy = await c.deploy_of(sent["change_id"])
    assert deploy.state == "moved", "its check hasn't ended"
    run = await c.v.own.lab.h.orchestrator.get_run(RunId(deploy.test_run_id))
    assert run is not None and (run.record.spec.test, run.record.spec.beside) == (True, True)
    assert (await c.v.view(use_case_id))["version"] == 1

    c.trials.answer = Passed()
    await c.work()

    after = await c.change(sent["change_id"])
    assert (after["state"], after["live_version"]) == ("live", 2)
    second = await version_row(c.v.own, use_case_id, 2)
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == second["n8n_version_id"]
    assert changes_between(
        (await version_row(c.v.own, use_case_id, 1))["document"], second["document"]
    ) == ["Now runs every day at 7:30."]
    made_row = await c.v.own.row(
        "SELECT made FROM builder.use_case_versions WHERE use_case_id = %s AND version = 2",
        use_case_id,
    )
    assert made_row == {"made": "changed"}
    assert c.sandbox.removed and c.copy_of(sent["change_id"]) is None, "its copy went"
    assert {"alice"} <= await c.v.parties(use_case_id, 2, workflow_id)
    deploy = await c.deploy_of(sent["change_id"])
    assert (deploy.state, deploy.version, deploy.n8n_version_id) == (
        "on",
        2,
        second["n8n_version_id"],
    )
    assert await c.deploys.record_of(workflow_id, second["n8n_version_id"]) == deploy


async def carol_moves_the_time(c: ChangeLab) -> tuple[str, str]:
    """Alice's live workflow, whose time Carol moves to 7:30 in a change she deploys to live,
    and Bob approves. Its id and the approval's."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")
    sent = await c.deploy(change, "carol")
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    return use_case_id, sent["change_id"]


async def test_a_live_change_that_moves_the_time_names_its_maker_under_when(c: ChangeLab):
    """Walk, 12 Dec 2026: once a change that moved the time went live, When still said "Set by
    Alice", who set the old time. A time moved by a change is saved as a time saved on the page
    is, by whoever made the change, once it is the version in use (principle 7)."""
    use_case_id, _ = await carol_moves_the_time(c)
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"

    await c.work()

    schedule = (await c.v.view(use_case_id))["schedule"]
    assert (schedule["at"], schedule["owner_name"]) == ("07:30", "Carol")


async def test_a_maker_no_longer_an_operator_leaves_the_schedule_with_its_owner(c: ChangeLab):
    """A schedule whose owner is no longer an Operator stops until someone takes it over. So a
    change Carol made, which Alice deployed to live after Carol lost the role, keeps the owner
    it had, and its runs go on at the new time (review, 12 Dec 2026). Carol stays a party as an
    author."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id, "carol")
    c.edit(change, at_seven_thirty)
    await c.done(change, "carol")
    sent = await c.deploy(change, "alice")
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    change_id = sent["change_id"]
    async with c.v.own.lab.h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_operator = false WHERE id = 'carol'"
        )

    await c.work()

    assert (await c.change(change_id))["state"] == "live"
    view = await c.v.view(use_case_id)
    schedule = view["schedule"]
    assert (schedule["at"], schedule["owner_name"], schedule["held"]) == ("07:30", "Alice", None)
    assert view["next_run_at"] is not None, "it still runs on its schedule"


async def test_a_live_change_that_keeps_the_time_keeps_whoever_set_it(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id, "carol")
    c.edit(change, renamed_read)
    await c.done(change, "carol")
    sent = await c.deploy(change, "carol")
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()

    await c.work()

    assert (await c.change(sent["change_id"]))["state"] == "live"
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Alice"


async def test_a_time_a_live_change_can_t_save_is_saved_on_the_next_try(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch
):
    """A save that fails is never dropped: the change isn't live until it is saved, and the
    deploys' worker tries again (review, 12 Dec 2026)."""
    use_case_id, change_id = await carol_moves_the_time(c)

    async def down(*_: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(ScheduleBook, "save", down)
    await c.work()
    assert (await c.change(change_id))["state"] != "live"
    monkeypatch.undo()

    await c.work()

    assert (await c.change(change_id))["state"] == "live"
    assert (await c.v.view(use_case_id))["schedule"]["owner_name"] == "Carol"


async def test_a_time_a_change_moved_is_not_saved_once_a_newer_version_is_in_use(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch
):
    """Alice rolls back to her first version after Carol's version went in use, and before
    Carol's change is marked live. The roll back is the version in use, so When keeps naming its
    time and Alice: a change's time is saved only while its version is still the version in use
    (#462)."""
    use_case_id, change_id = await carol_moves_the_time(c)
    before = (await c.v.view(use_case_id))["schedule"]
    went_live = Changes.went_live
    rolled_back: list[int] = []

    async def after_a_roll_back(changes: Changes, subject_id: str, went: WentLive) -> None:
        if not rolled_back:
            rolled = await c.v.rollback("alice", use_case_id, 1, in_use=went.version)
            assert rolled.status_code == 200, rolled.text
            rolled_back.append(rolled.json()["version"])
        await went_live(changes, subject_id, went)

    monkeypatch.setattr(Changes, "went_live", after_a_roll_back)

    await c.work()

    assert (await c.change(change_id))["state"] == "live"
    view = await c.v.view(use_case_id)
    schedule = view["schedule"]
    assert (view["version"], schedule["day"], schedule["at"], schedule["owner_name"]) == (
        rolled_back[0],
        before["day"],
        before["at"],
        "Alice",
    )


@contextmanager
def marking_live_fails(postgres: PostgresUrls) -> Iterator[None]:
    """The database refuses to mark any change live, as a connection lost at that step would."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "CREATE FUNCTION builder.refuse_live() RETURNS trigger LANGUAGE plpgsql"
            " AS $$ BEGIN RAISE EXCEPTION 'marking the change live failed'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER refuse_live BEFORE UPDATE OF live_at ON builder.changes"
            " FOR EACH ROW EXECUTE FUNCTION builder.refuse_live()"
        )
    try:
        yield
    finally:
        with psycopg.connect(postgres.owner, autocommit=True) as conn:
            conn.execute("DROP TRIGGER refuse_live ON builder.changes")
            conn.execute("DROP FUNCTION builder.refuse_live()")


async def test_a_retry_after_the_time_was_saved_but_the_change_not_marked_live_converges(
    c: ChangeLab, postgres: PostgresUrls
):
    """Carol's time is saved as hers, then marking her change live fails. The deploys' worker
    tries again and the change goes live, with the same time and owner (#462)."""
    use_case_id, change_id = await carol_moves_the_time(c)
    with marking_live_fails(postgres):
        await c.work()
    assert (await c.change(change_id))["state"] != "live"
    saved = (await c.v.view(use_case_id))["schedule"]
    assert (saved["at"], saved["owner_name"]) == ("07:30", "Carol"), "the save went through"

    await c.work()

    assert (await c.change(change_id))["state"] == "live"
    schedule = (await c.v.view(use_case_id))["schedule"]
    assert (schedule["day"], schedule["at"], schedule["owner_name"], schedule["held"]) == (
        saved["day"],
        "07:30",
        "Carol",
        None,
    )


async def test_a_version_a_change_put_live_says_what_it_changed_as_its_approval_did(
    c: ChangeLab,
):
    """Walkthrough 2, F-08: a version 2 that only moved the run time read "A change to what it
    checks.", since its version listed no changes. It lists the same words its approval page led
    with, so the Versions row can say them."""
    use_case_id, _, sent = await c.sent()
    page = await c.page(sent["approval_id"], "bob")
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()

    versions = (await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")).json()

    newest = versions["versions"][0]
    assert (newest["version"], newest["made"], newest["by"]) == (2, "changed", "alice")
    assert newest["changes"] == page["change"]["changes"] == ["Now runs every day at 7:30."]


async def test_the_test_run_of_an_approved_change_passes_the_version_check(c: ChangeLab):
    """The walkthrough's blocker: the yes came, and its test run stopped at its first block with
    "This version failed the check.", so the change never went live."""
    use_case_id, workflow_id, sent = await c.sent(lambda copy: copy.update(fields_set_first(copy)))
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    await c.work()
    deploy = await c.deploy_of(sent["change_id"])
    candidate = await c.v.own.row(
        "SELECT document FROM builder.changes WHERE change_id = %s", sent["change_id"]
    )
    assert candidate is not None and deploy.n8n_version_id is not None
    assert RECORD in {node["name"] for node in candidate["document"]["nodes"]}

    answer = await record_the_run(c.v, workflow_id, deploy.test_run_id, deploy.n8n_version_id)

    assert answer == Recorded(goes_on=True)
    assert (await c.v.view(use_case_id))["version"] == 1, "the live version still runs"
    kept = await c.v.own.row(
        "SELECT document, digest FROM builder.tried_versions WHERE n8n_version_id = %s",
        deploy.n8n_version_id,
    )
    approved = (await c.page(sent["approval_id"], "bob"))["digest"]
    assert kept == {"document": candidate["document"], "digest": approved}, "exactly the approved"


async def test_the_yes_is_tried_again_after_n8n_did_not_answer_once_it_kept_the_draft(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch
):
    """The safety review's M1: n8n keeps a draft's version id when the same document is written
    over it, so the set-up job's second try met the first try's record and failed on it, and
    the approved change was never tried. The deploy's move tries again on its own delays."""
    _, workflow_id, sent = await c.sent()
    await c.decide(sent["approval_id"], "bob")
    n8n = c.v.builder._n8n  # pyright: ignore[reportPrivateUsage]
    assert n8n is not None
    look = n8n.look

    async def unanswered(workflow_id: str) -> N8nWorkflow | None:
        raise N8nError(f"n8n did not answer for {workflow_id}")

    monkeypatch.setattr(n8n, "look", unanswered)
    await c.deploys.work_once()
    draft = c.v.n8n.workflows[workflow_id]["versionId"]
    assert (await c.deploy_of(sent["change_id"])).state == "approved", "it tries again"

    monkeypatch.setattr(n8n, "look", look)
    await c.deploys.work_once(c.v.own.lab.h.db.clock() + timedelta(minutes=10))

    assert (await c.change(sent["change_id"]))["state"] == "tried"
    deploy = await c.deploy_of(sent["change_id"])
    assert deploy.n8n_version_id == draft, "n8n kept the draft's id"


async def test_a_failed_test_run_leaves_the_live_version_and_marks_the_change(c: ChangeLab):
    use_case_id, workflow_id, sent = await c.sent()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    await c.decide(sent["approval_id"], "bob")
    await c.work()

    c.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await c.work()

    after = await c.change(sent["change_id"])
    assert (after["state"], after["can_deploy"], after["why_not_deploy"]) == (
        "test_failed",
        False,
        None,
    )
    assert after["said"] == f"{TEST_FAILED} Version 1 keeps running."
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live
    assert (await c.v.view(use_case_id))["version"] == 1
    again = await c.open(use_case_id)
    assert again["change_id"] != sent["change_id"], "a new change can start"


@pytest.mark.parametrize(
    ("outcome", "settled", "words"),
    [
        (Stop(DEPLOY_TEST_FAILED), "test_failed", f"{TEST_FAILED} Version 1 keeps running."),
        (Passed(), "live", LIVE.format(live=2)),
    ],
    ids=["failed", "passed"],
)
async def test_the_approval_page_says_where_the_change_stands_after_the_yes_as_its_workflow_does(
    c: ChangeLab, outcome: Passed | Stop, settled: str, words: str
):
    """The walkthrough's E-11: Bob's page said "Setting it up in n8n." after the test run failed,
    and kept saying it."""
    _, _, sent = await c.sent()
    approval_id, change_id = sent["approval_id"], sent["change_id"]

    async def stands() -> tuple[Any, str]:
        page = await c.page(approval_id, "bob")
        return page["after_yes"], (await c.change(change_id))["said"]

    assert (await stands())[0] is None, "nothing to say before the yes"
    await c.decide(approval_id, "bob")
    assert (await stands())[0] == {"state": "approved", "words": APPROVED}

    await c.work()
    page, said = await stands()
    assert page == {"state": "testing", "words": said}

    c.trials.answer = outcome
    await c.work()
    assert await stands() == ({"state": settled, "words": words}, words)


async def test_a_failed_change_s_page_stops_saying_the_old_version_runs_once_a_newer_one_is_live(
    c: ChangeLab,
):
    """The Fable review of D4, m1. A change whose test run failed said "Version 1 keeps
    running." on its approval page after a newer version, such as its fix, went live. The page
    says what the change's own view says (one wording per fact)."""
    use_case_id, _, sent = await c.sent()
    await c.decide(sent["approval_id"], "bob")
    await c.work()
    c.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await c.work()
    page = await c.page(sent["approval_id"], "bob")
    assert page["after_yes"]["words"] == f"{TEST_FAILED} Version 1 keeps running."

    second = await c.open(use_case_id)
    c.edit(second, at_seven_thirty)
    await c.done(second)
    deployed = await c.deploy(second)
    c.trials.answer = Passed()
    await c.decide(deployed["approval_id"], "bob")
    await c.work()
    assert (await c.v.view(use_case_id))["version"] == 2

    page = await c.page(sent["approval_id"], "bob")
    assert page["after_yes"] == {"state": "test_failed", "words": TEST_FAILED}
    assert (await c.change(sent["change_id"]))["said"] == TEST_FAILED


async def test_its_words_say_the_live_version_keeps_running_only_while_the_workflow_is_on(
    c: ChangeLab,
):
    use_case_id, _, sent = await c.sent()
    assert (
        sent["said"]
        == "Waiting for an Approver. Version 1 keeps running until an Approver says yes."
    )

    assert (await c.v.own.lab.move("alice", "pause", use_case_id)).status_code == 200
    shown = await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/change")
    assert shown.json()["change"]["said"] == "Waiting for an Approver. The workflow stays paused."
    await c.decide(sent["approval_id"], "bob")
    await c.work()
    c.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await c.work()
    failed = "The check stopped, so the change didn’t go live."
    assert (await c.change(sent["change_id"]))["said"] == f"{failed} The workflow stays paused."

    assert (await c.v.own.lab.move("alice", "resume", use_case_id)).status_code == 200
    assert (await c.change(sent["change_id"]))["said"] == f"{failed} Version 1 keeps running."


async def test_a_no_keeps_the_live_version_with_the_approver_s_reason(c: ChangeLab):
    use_case_id, workflow_id, sent = await c.sent()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    assert (await c.decide(sent["approval_id"], "bob", "decline")).status_code == 201

    await c.work()

    after = await c.change(sent["change_id"])
    assert (after["state"], after["reason"]) == ("declined", "Not needed")
    assert (await c.deploy_of(sent["change_id"])).state == "declined"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live
    assert (await c.v.view(use_case_id))["version"] == 1
    assert c.sandbox.removed and c.copy_of(sent["change_id"]) is None, "its copy went"


async def test_pause_never_waits_for_a_change_and_keeps_it(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    db = c.v.own.lab.h.db
    async with db.transaction("builder") as uow:
        # A change holds only its own lock, never the workflow's.
        await hold_workflow(uow.conn, f"change:{use_case_id}", alone=True)
        paused = await asyncio.wait_for(c.v.own.lab.move("alice", "pause", use_case_id), 5)
    assert paused.status_code == 200, paused.text

    done = await c.done(change)
    assert done["state"] == "checked", "the pause left the change as it was"
    sent = await c.deploy(done)
    await c.decide(sent["approval_id"], "bob")
    c.trials.answer = Passed()
    await c.work()

    after = await c.change(change["change_id"])
    assert after["state"] == "live" and after["said"].startswith("Version 2 is saved.")
    view = await c.v.view(use_case_id)
    assert (view["state"], view["version"]) == ("paused", 2)


async def test_a_new_version_drops_an_open_change(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"
    body = {**MONDAY_NINE, "expected_version": 1}
    assert (await c.call("carol", "PUT", path, body)).status_code == 200

    after = await c.change(change["change_id"])
    assert (after["state"], after["said"]) == ("abandoned", STALE)


async def test_a_sent_change_can_be_discarded_until_someone_decides(c: ChangeLab):
    use_case_id, _, sent = await c.sent()
    discarded = await c.call("carol", "POST", f"/api/v1/changes/{sent['change_id']}/discard")
    assert discarded.status_code == 200 and discarded.json()["state"] == "abandoned"
    state = await c.approvals.get(ApprovalId(sent["approval_id"]))
    assert state is not None and state.request.ended is not None
    assert (await c.deploy_of(sent["change_id"])).state == "withdrawn"
    assert await c.deploys.going(use_case_id) is None, "the workflow is free for a new one"

    _, _, other = await c.sent()
    await c.decide(other["approval_id"], "bob", "decline")
    late = await c.call("carol", "POST", f"/api/v1/changes/{other['change_id']}/discard")
    assert late.json()["state"] == "declined", "a no is kept as it is"


async def test_a_change_s_copy_is_its_own_beside_a_drafted_copy_of_the_same_digest(c: ChangeLab):
    use_case_id, _ = await c.live()
    first = await version_row(c.v.own, use_case_id, 1)
    digest = workflow_digest(first["document"])
    drafted = await c.sandbox.make_draft_copy(owner_of("dw_same"), digest, first["document"])
    assert isinstance(drafted, DraftCopyOut)

    change = await c.open(use_case_id)

    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    assert copy_id != drafted.workflow_id, "never the drafted workflow's copy"
    assert c.sandbox.n8n[copy_id] == c.sandbox.n8n[drafted.workflow_id] == digest
    assert c.sandbox.spaces.get(drafted.workflow_id) is None, "only the change's copy moved"

    discarded = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/discard")
    assert discarded.json()["state"] == "abandoned"
    await c.changes.work_once()

    assert c.copy_of(change["change_id"]) is None, "the change's copy went"
    held = await c.sandbox.draft_copy(owner_of("dw_same"), digest)
    assert isinstance(held, HeldCopyOut) and held.workflow_id == drafted.workflow_id, "it stays"


async def test_a_copy_the_sandbox_lost_drops_the_change(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    del c.sandbox.n8n[copy_id]
    lost = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")
    assert (lost.status_code, lost.json()["detail"]) == (409, COPY_GONE)
    assert (await c.change(change["change_id"]))["state"] == "abandoned"


async def test_a_change_to_who_can_use_a_system_needs_one_approver(c: ChangeLab):
    """ADR 0061, the team lead's answer 2: two Approvers come only through an Ask an Approver step
    inside a workflow, never at deploy."""
    _, _, sent = await c.sent()
    approval_id = sent["approval_id"]

    assert (await c.decide(approval_id, "bob")).status_code == 201

    assert (await c.page(approval_id, "bob"))["approval"]["status"] == "approved"


SCHEDULE, NO_OP = "n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.noOp"


def test_the_candidate_keeps_the_live_settings_and_pins_and_says_each_change():
    live = {
        "name": "Release check",
        "nodes": [
            {"name": "Every day", "type": SCHEDULE, "typeVersion": 1.2, "parameters": {}},
            {"name": "Notify", "type": NO_OP, "typeVersion": 1, "parameters": {"a": 1}},
            {"name": "Gone", "type": NO_OP, "typeVersion": 1, "parameters": {}},
        ],
        "connections": {},
        "settings": {"timezone": "Asia/Singapore", "errorWorkflow": "wfError", "callers": "x"},
        "pinData": {"Notify": [{"json": {"ok": True}}], "Gone": [{"json": {}}]},
    }
    copy = sandbox_form(live)
    copy["nodes"] = [n for n in copy["nodes"] if n["name"] != "Gone"]
    copy["nodes"][1]["parameters"] = {"a": 2}
    copy["nodes"].append({"name": "Added", "type": NO_OP, "typeVersion": 1, "parameters": {}})
    copy["settings"]["timezone"] = "Europe/London"

    candidate = candidate_of(copy, live, {}, "uc1")

    assert candidate["settings"]["errorWorkflow"] == "wfError", "the platform's settings stay"
    assert candidate["pinData"] == {"Notify": [{"json": {"ok": True}}]}
    assert changes_between(live, candidate) == [
        "Deleted “Gone”.",
        "Changed “Notify”: a changed.",
        "Added “Added”.",
        "Changed its settings: the time zone.",
    ]


def _note_of(document: Mapping[str, Any]) -> str:
    [note] = [n for n in document["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
    return note["parameters"]["content"]


def _with_note(document: dict[str, Any], content: str) -> dict[str, Any]:
    for node in document["nodes"]:
        if node["type"] == "n8n-nodes-base.stickyNote":
            node["parameters"]["content"] = content
    return document


def test_a_change_s_note_says_who_made_the_workflow_and_who_changed_it():
    """Walk 10, minor 5: NW7 was built in the sandbox editor by a person, but its note, laid out
    before the note named its maker, said the Workflow drafter drafted it, and a change kept that
    line. Neither said who changed it."""
    live = checked(hacker_news())
    assert _note_of(live).split("\n")[1] == "Drafted by the Workflow drafter."
    copy = sandbox_form(live)
    _with_note(copy, _note_of(copy) + "\n\nWalk 10 note edit.")

    candidate = candidate_of(copy, live, {}, "uc1", NoteLine("person", "Carol Lim"))

    lines = _note_of(candidate).split("\n")
    assert lines[1] == ("Built by hand in n8n. Changed by Carol Lim in n8n.")
    assert lines[-1] == "Walk 10 note edit.", "the person's own words stay"
    assert changes_between(live, candidate) == ["Changed the note."]


def test_a_change_s_note_keeps_who_made_it_as_it_says_when_the_platform_doesn_t_know():
    live = _with_note(checked(hacker_news()), "## Digest\nLaid out by the Planner.\n\nOurs.")
    copy = sandbox_form(live)
    copy["nodes"][-1]["parameters"] = {"edited": True}

    candidate = candidate_of(copy, live, {}, "uc1", NoteLine(None, "Carol Lim"))

    assert _note_of(candidate) == (
        "## Digest\nLaid out by the Planner. Changed by Carol Lim in n8n.\n\nOurs."
    )
    assert "Changed the note." not in changes_between(live, candidate)


def test_a_note_with_no_line_saying_who_made_it_stays_as_the_person_wrote_it():
    live = _with_note(checked(hacker_news()), "## Digest\nReads the top stories.")
    copy = sandbox_form(live)

    candidate = candidate_of(copy, live, {}, "uc1", NoteLine("drafter", "Carol Lim"))

    assert _note_of(candidate) == "## Digest\nReads the top stories."


def test_the_candidate_pins_each_block_a_test_run_would_run_for_real_before_it_is_approved():
    """DG-PIN: a change that adds one of n8n's blocks that would post, write or call out gets
    its pin in the candidate, so the approval binds it and the deploy's test run writes it to n8n
    with the version. A pin the live version had is kept."""
    live = {
        "name": "Release check",
        "nodes": [
            {"name": "Every day", "type": SCHEDULE, "typeVersion": 1.2, "parameters": {}},
            {"name": "Tell", "type": "CUSTOM.wabTell", "parameters": {}},
            {"name": "Hook", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2},
        ],
        "connections": {"Every day": {"main": [[{"node": "Tell", "type": "main", "index": 0}]]}},
        "settings": {},
        "pinData": {"Hook": [{"json": {"kept": True}}]},
    }
    copy = sandbox_form(live)
    copy["nodes"].append({"name": "Run code", "type": "n8n-nodes-base.code", "typeVersion": 2})

    candidate = candidate_of(copy, live, {}, "uc1")

    assert candidate["pinData"] == {
        "Hook": [{"json": {"kept": True}}],
        "Run code": [{"json": {"skipped": "Run code skipped in the check."}}],
    }
    assert unpinned_for_tests(candidate) == []


def test_a_candidate_with_n8n_s_own_block_first_gets_record_the_run_before_it():
    live = {
        "name": "Hacker News digest",
        "nodes": [
            {"name": "Every day", "type": "n8n-nodes-base.scheduleTrigger", "parameters": {}},
            {"name": "Tell", "type": "CUSTOM.wabTell", "parameters": {}},
        ],
        "connections": {"Every day": {"main": [[{"node": "Tell", "type": "main", "index": 0}]]}},
        "settings": {},
    }
    copy = sandbox_form(live)
    copy["nodes"].append(
        {"name": "Top stories", "type": "n8n-nodes-base.hackerNews", "parameters": {}}
    )
    copy["connections"] = {
        "Every day": {"main": [[{"node": "Top stories", "type": "main", "index": 0}]]},
        "Top stories": {"main": [[{"node": "Tell", "type": "main", "index": 0}]]},
    }

    candidate = candidate_of(copy, live, {}, "uc1")

    assert candidate["connections"]["Every day"]["main"] == [
        [{"node": "Record the run", "type": "main", "index": 0}]
    ]
    assert candidate["connections"]["Record the run"]["main"] == [
        [{"node": "Top stories", "type": "main", "index": 0}]
    ]
    assert candidate_of(live, live, {}, "uc1")["nodes"] == live["nodes"], "ours already first"


GOES_ON = [
    ({"alwaysOutputData": True}, "alwaysOutputData", "Always Output Data"),
    ({"onError": "continueRegularOutput"}, "onError", "On Error"),
    ({"continueOnFail": True}, "continueOnFail", "Continue On Fail"),
]
"""What lets a block of ours go on when the platform says no, as n8n's editor sets each."""


@pytest.mark.parametrize(("options", "field", "label"), GOES_ON)
async def test_safety_done_refuses_one_of_ours_set_to_go_on_and_the_copy_stays_open(
    c: ChangeLab, options: dict[str, Any], field: str, label: str
):
    """A refusal from the platform, such as for a paused workflow or a version that failed the
    check, must stop the blocks after ours. The draft's read-back refuses the same."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)

    def go_on(copy: dict[str, Any]) -> None:
        next(n for n in copy["nodes"] if n["name"] == READ_RELEASE).update(options)

    c.edit(change, go_on)
    refused = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")

    assert refused.status_code == 409, "read back and graded"
    assert refused.json()["detail"] == (
        f"“{READ_RELEASE}” has {field} set in n8n, which the platform can’t read back yet. "
        "Undo it in n8n, then press Done in n8n again."
    )
    assert (await c.open(use_case_id))["state"] == "open"


@pytest.mark.parametrize(("options", "field", "label"), GOES_ON)
def test_safety_record_the_run_set_to_go_on_is_flagged_and_named_as_a_change(
    options: dict[str, Any], field: str, label: str
):
    """The safety review's probe: the setting on Record the run in the copy of a live version
    whose first block is n8n's own. It must never read as safe or as no change."""
    live = checked(hacker_news())
    copy = sandbox_form(live)
    next(n for n in copy["nodes"] if n["name"] == RECORD).update(options)

    candidate = candidate_of(copy, live, {}, "uc1")

    graded = grade(candidate, ERROR_WORKFLOW, ZONE)
    assert graded.grade == "cant_run"
    assert [(f.rule, f.block) for f in graded.findings] == [("ours_set_to_go_on", RECORD)]
    assert changes_between(live, candidate) == [f"Changed {label} on “{RECORD}”."]


async def test_a_candidate_that_isn_t_what_the_approver_saw_is_never_tried(c: ChangeLab):
    use_case_id, workflow_id, sent = await c.sent()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    await c.decide(sent["approval_id"], "bob")
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET document = jsonb_set(document, '{name}', '\"Other\"')"
            " WHERE change_id = %s",
            (sent["change_id"],),
        )

    await c.work()

    after = await c.change(sent["change_id"])
    assert after["state"] == "test_failed"
    assert after["said"] == f"{NOT_AS_PRESSED} Version 1 keeps running."
    assert (await c.deploy_of(sent["change_id"])).state == "failed"
    assert c.v.n8n.workflows[workflow_id]["versionId"] == live, "nothing was written beside it"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live
    assert (await c.v.view(use_case_id))["version"] == 1


async def live_through(
    c: ChangeLab, how: Callable[[dict[str, Any]], None]
) -> tuple[str, str, dict[str, Any]]:
    """Version 2 put live by a change through a sandbox copy, once Bob said yes and it passed."""
    use_case_id, workflow_id, sent = await c.sent(how)
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()
    assert (await c.change(sent["change_id"]))["state"] == "live"
    return use_case_id, workflow_id, sent


async def test_a_workflow_changed_outside_goes_back_on_only_through_a_change_from_the_approved_one(
    c: ChangeLab,
):
    use_case_id, workflow_id = await c.live()
    first = await version_row(c.v.own, use_case_id, 1)
    c.v.n8n.publish_as(workflow_id, DAVE_IN_N8N, without_yes)
    sweep = c.v.builder.sweep
    assert sweep is not None
    [drifted] = await sweep.sweep()
    assert isinstance(drifted, Drifted)

    change = await c.open(use_case_id)
    copy_id = change["editor_url"].rsplit("/", 1)[-1]
    assert c.sandbox.held[copy_id] == sandbox_form(first["document"]), "the approved version"
    c.edit(change, at_seven_thirty)
    done = await c.done(change)
    assert done["changes"] == ["Now runs every day at 7:30."], "from the approved version"
    sent = await c.deploy(done)
    assert sent["said"] == "Waiting for an Approver. The workflow stays turned off."
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 201
    await c.work()
    assert (await c.v.view(use_case_id))["state"] == "changed_outside", "off until it passes"
    c.trials.answer = Passed()
    await c.work()

    view = await c.v.view(use_case_id)
    assert (view["state"], view["changed_outside"], view["version"]) == ("on", [], 2)
    second = await version_row(c.v.own, use_case_id, 2)
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == second["n8n_version_id"]
    assert await sweep.sweep() == [], "the platform put it there"


async def test_the_platform_s_own_draft_beside_the_live_version_is_never_flagged(c: ChangeLab):
    """While a change is tried, its draft sits beside the live version, and n8n runs the live one
    with the draft's settings. Those are the platform's, so only someone else's save is a change."""
    use_case_id, workflow_id, sent = await c.sent()
    await c.decide(sent["approval_id"], "bob")
    await c.work()
    assert (await c.change(sent["change_id"]))["state"] == "tried"
    held = c.v.n8n.workflows[workflow_id]
    assert held["versionId"] != held["activeVersionId"], "the change's draft beside the live one"
    held["settings"] = {**held["settings"], "saveManualExecutions": False}
    assert await c.v.sweep() == 0

    c.v.n8n.save_settings(workflow_id, lambda s: s.update(saveExecutionProgress=False))
    assert c.v.builder.sweep is not None
    [drifted] = await c.v.builder.sweep.sweep()
    assert isinstance(drifted, Drifted) and drifted.use_case_id == use_case_id


def renamed_read(workflow: dict[str, Any]) -> None:
    """Renames the read in the sandbox's editor, which a layout from the cards never would."""
    new = "Read the LangGraph release"
    for node in workflow["nodes"]:
        if node["name"] == READ_RELEASE:
            node["name"] = new
    connections = workflow["connections"]
    connections[new] = connections.pop(READ_RELEASE)
    for outputs in connections.values():
        for targets in outputs["main"]:
            for target in targets:
                if target["node"] == READ_RELEASE:
                    target["node"] = new


async def test_save_schedule_keeps_a_change_approved_through_the_sandbox_and_undo_puts_it_back(
    c: ChangeLab,
):
    use_case_id, workflow_id, _ = await live_through(c, renamed_read)
    second = await version_row(c.v.own, use_case_id, 2)
    path = f"/api/v1/use-cases/{use_case_id}/schedule"

    saved = await c.call("carol", "PUT", path, {**MONDAY_NINE, "expected_version": 2})

    assert saved.status_code == 200, saved.text
    schedule = saved.json()["schedule"]
    assert (schedule["day"], schedule["at"]) == ("monday", "09:00")
    third = await version_row(c.v.own, use_case_id, 3)
    names = {n["name"] for n in third["document"]["nodes"]}
    assert "Read the LangGraph release" in names, "the approved step stays"
    monday = when_label(Schedule("monday", "09:00", TEAM_ZONE))
    assert names - {n["name"] for n in second["document"]["nodes"]} == {monday}
    assert changes_between(second["document"], third["document"])[0] == (
        "Now runs every Monday at 9:00."
    )
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == third["n8n_version_id"]
    assert await c.v.sweep() == 0, "the platform's own save is never flagged"

    undo = f"/api/v1/use-cases/{use_case_id}/versions/3/undo"
    undone = await c.call("carol", "POST", undo, {"via": "page"})

    assert undone.status_code == 200, undone.text
    fourth = await version_row(c.v.own, use_case_id, 4)
    assert run_digest(fourth["document"]) == run_digest(second["document"]), "version 2 again"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == fourth["n8n_version_id"]
    assert await c.v.sweep() == 0


def at_nine_on_monday(workflow: dict[str, Any]) -> None:
    for node in workflow["nodes"]:
        if node["type"] == "n8n-nodes-base.scheduleTrigger":
            node["parameters"] = schedule_rule(Schedule("monday", "09:00", TEAM_ZONE))


async def waits_for_a_lock_or_ends(c: ChangeLab, task: asyncio.Task[Any]) -> None:
    """Returns once the task ended, or once it waits for a lock this database holds."""
    for _ in range(500):
        if task.done():
            return
        waiting = await c.v.own.row(
            "SELECT count(*) AS n FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        )
        if waiting is not None and waiting["n"] > 0:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the task neither ended nor waited for a lock")


async def test_safety_a_reopen_and_done_while_it_is_sent_never_bind_the_yes_to_another_candidate(
    c: ChangeLab, monkeypatch: pytest.MonkeyPatch
):
    """Alice opens her checked change again and presses Done while her Deploy to live is asking
    for the approval. The request names the candidate the change holds as it is pressed, so a yes
    is never taken on a candidate nobody saw."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    send = c.approvals.send
    raced: list[asyncio.Task[int]] = []

    async def reopened_and_done() -> int:
        opened = await c.call("alice", "POST", f"/api/v1/use-cases/{use_case_id}/changes")
        if opened.status_code != 200:
            return opened.status_code
        c.edit(opened.json(), at_nine_on_monday)
        done = await c.call("alice", "POST", f"/api/v1/changes/{change['change_id']}/done")
        return done.status_code

    async def asked_while_racing(ask: DeployAsk, press: str) -> SetUpRequest:
        raced.append(asyncio.ensure_future(reopened_and_done()))
        await waits_for_a_lock_or_ends(c, raced[0])
        return await send(ask, press)

    monkeypatch.setattr(c.approvals, "send", asked_while_racing)
    sent = await c.deploy(change)
    assert await asyncio.wait_for(raced[0], 10) == 409, "Open waited, then found it sent"

    request = await c.approvals.get(ApprovalId(sent["approval_id"]))
    held = await c.v.own.row(
        "SELECT digest FROM builder.changes WHERE change_id = %s", change["change_id"]
    )
    assert request is not None and held is not None
    assert held["digest"] == request.request.digest, "the request names the candidate it holds"
    after = await c.change(change["change_id"])
    assert (after["state"], after["changes"]) == ("sent", ["Now runs every day at 7:30."])


async def test_a_change_whose_request_names_another_candidate_is_never_approved_or_tried(
    c: ChangeLab,
):
    """A change holds the candidate it was pressed with: Deploy to live takes the change's lock
    and names that candidate, and Open and Done refuse once it is sent. If the two ever differ,
    as for a request sent before Send took its lock, no yes is taken on it, its deploy never
    moves it, and a discard frees the workflow."""
    use_case_id, _, sent = await c.sent()
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET digest = 'another candidate' WHERE change_id = %s",
            (sent["change_id"],),
        )
    page = await c.page(sent["approval_id"], "bob")
    assert (page["you_can_decide"], page["why_not"]) == (False, STALE)
    assert (await c.decide(sent["approval_id"], "bob")).status_code == 403
    await c.work()
    assert (await c.deploy_of(sent["change_id"])).state == "waiting", "never approved"

    discarded = await c.call("alice", "POST", f"/api/v1/changes/{sent['change_id']}/discard")

    assert discarded.json()["state"] == "abandoned"
    again = await c.open(use_case_id)
    assert again["change_id"] != sent["change_id"], "a new change can start"


async def test_with_approval_off_one_press_puts_the_change_live_in_the_presser_s_name(
    c: ChangeLab,
):
    use_case_id, workflow_id = await c.live()
    await approval_off(c.control)
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    done = await c.done(change)
    assert (done["approval_off"], done["can_deploy"]) == (True, True)

    pressed = await c.deploy(done, user="carol")

    assert (pressed["state"], pressed["said"], pressed["approval_id"]) == (
        "approved",
        APPROVAL_OFF,
        None,
    )
    assert await c.approvals.latest(change["change_id"]) is None, "no Approver is asked"
    c.trials.answer = Passed()
    await c.work()
    after = await c.change(change["change_id"])
    assert (after["state"], after["live_version"]) == ("live", 2)
    second = await version_row(c.v.own, use_case_id, 2)
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == second["n8n_version_id"]
    deploy = await c.deploy_of(change["change_id"])
    assert (deploy.state, deploy.approval, deploy.approval_off_by, deploy.approved_by) == (
        "on",
        "off",
        "bob",
        None,
    )
    assert await c.deploys.steps(deploy.deploy_id) == [
        ("pressed", "carol"),
        ("approval_off", "carol"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]
    assert {"alice", "carol"} <= await c.v.parties(use_case_id, 2, workflow_id)


async def test_the_person_who_made_it_and_the_person_who_pressed_can_t_approve_it(c: ChangeLab):
    use_case_id, _ = await c.live()
    made_by_alice = await c.open(use_case_id)
    c.edit(made_by_alice, at_seven_thirty)
    await c.done(made_by_alice)
    sent = await c.deploy(made_by_alice, user="carol")
    state = await c.approvals.latest(made_by_alice["change_id"])
    assert state is not None and state.request.parties == {"alice", "carol"}
    maker = await c.decide(sent["approval_id"], "alice")
    assert (maker.status_code, maker.json()["detail"].startswith("You can’t approve it.")) == (
        403,
        True,
    )
    assert (await c.decide(sent["approval_id"], "bob", "decline")).status_code == 201

    made_by_carol = await c.open(use_case_id, user="carol")
    c.edit(made_by_carol, at_nine_on_monday)
    await c.done(made_by_carol, user="carol")
    pressed = await c.deploy(made_by_carol, user="alice")
    presser = await c.decide(pressed["approval_id"], "alice")
    assert presser.status_code == 403, "Alice pressed Deploy to live, so she is a party"
    assert (await c.page(pressed["approval_id"], "alice"))["you_can_decide"] is False
    assert (await c.decide(pressed["approval_id"], "bob")).status_code == 201
    assert (await c.deploy_of(made_by_carol["change_id"])).approved_by == "bob"


async def test_a_press_while_another_version_of_it_is_being_deployed_is_refused(c: ChangeLab):
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)
    async with c.v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest,"
            " state, pressed_by, pressed_at, approval, approved_by)"
            " VALUES ('dep_elsewhere', %s, 'fix_elsewhere', 2, 'd', 'approved', 'carol', %s,"
            " 'asked', 'bob')",
            (use_case_id, uow.now),
        )

    shown = await c.change(change["change_id"])
    refused = await c.press(change)

    assert (shown["can_deploy"], shown["why_not_deploy"]) == (False, ANOTHER_GOING)
    assert (refused.status_code, refused.json()["detail"]) == (409, ANOTHER_GOING)
    assert await c.deploys.of_subject(change["change_id"]) is None


async def test_deploy_to_live_on_a_change_waits_until_every_check_passes(v: Versions):
    """Checks before deploy, with the draft card's rules and words (DG15), once it was read back
    and passes the safety check. The press reads them again."""
    places = FakePlaces()
    c = lab_of(v, Sandbox(), places=places)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    assert change["checks"] == [], "nothing to check while it is open"
    c.edit(change, at_seven_thirty)
    places.places[("repository", REPO)] = None

    done = await c.done(change)

    assert [(x["state"], x["words"]) for x in done["checks"]] == [
        ("not_found", f"GitHub repository {REPO} not found."),
        ("passed", "Jira project MOCK found"),
    ]
    assert (done["can_deploy"], done["why_not_deploy"]) == (False, "Fix 1 check first")
    assert done["said"] == "Checked on practice copies.", "not ready while a check fails"
    refused = await c.press(change)
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert await c.deploys.of_subject(change["change_id"]) is None

    places.places[("repository", REPO)] = Named(REPO, REPO)
    ready = await c.change(change["change_id"])
    assert ready["can_deploy"] is True
    assert ready["said"] == "Checked on practice copies. Deploy it to live when it’s ready."
    assert (await c.press(change)).status_code == 200


@pytest.mark.parametrize("decided", RESENT)
async def test_a_change_s_deploy_cut_off_after_its_send_goes_live_on_its_one_request(
    c: ChangeLab, decided: str
):
    _, _, sent = await c.sent()
    db, approval_id = c.v.own.lab.h.db, sent["approval_id"]
    await stopped_before_it_was_kept(db, approval_id)
    if decided == "after the resend":
        await c.work()

    assert (await c.decide(approval_id, "bob")).status_code == 201
    c.trials.answer = Passed()
    await c.work()

    assert await deploy_requests(db, sent["change_id"]) == [(approval_id, None)]
    deploy = await c.deploy_of(sent["change_id"])
    assert (deploy.state, deploy.approval_id, deploy.approved_by) == ("on", approval_id, "bob")


async def test_presses_at_the_same_moment_are_each_answered_and_make_one_request(c: ChangeLab):
    """I20: seven presses at the same moment used up the platform's database connections, and
    some failed after 30 seconds."""
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    await c.done(change)

    codes = await pressed_at_once(lambda: c.press(change))

    assert sorted(codes) == [200] + [409] * (PRESSES_AT_ONCE - 1)
    db = c.v.own.lab.h.db
    assert len(await deploy_requests(db, change["change_id"])) == 1
    assert await deploys_of(db, change["change_id"]) == 1


async def test_deploy_to_live_on_a_change_waits_while_a_write_doesn_t_fit(v: Versions):
    """ADR 0067, section 7: the changed version's write gets a line, asked before the press
    takes the change's lock or a connection (#495)."""
    places = FakePlaces()
    c = lab_of(v, Sandbox(), places=places)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    asked = unfit(places)

    with tracked():
        done = await c.done(change)
        refused = await c.press(change)

    assert (done["checks"][-1]["state"], done["checks"][-1]["words"]) == ("doesnt_fit", UNFIT.words)
    assert (done["can_deploy"], done["why_not_deploy"]) == (False, "Fix 1 check first")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert await c.deploys.of_subject(change["change_id"]) is None
    assert asked.asked


async def test_a_press_with_approval_off_while_a_change_waits_runs_its_write_lines(v: Versions):
    """A press that replaces the Approver's yes withdraws the request and goes (`ends_at_a_press`),
    so it runs the checks a first press runs. Here a field became required while the request
    waited, and the press waits with the line that names it."""
    places = FakePlaces()
    c = lab_of(v, Sandbox(), places=places)
    fitting(places)
    _, _, sent = await c.sent()
    asked = unfit(places)
    await approval_off(c.control)

    with tracked():
        shown = await c.change(sent["change_id"])
        refused = await c.press(sent)

    assert (shown["checks"][-1]["state"], shown["checks"][-1]["words"]) == (
        "doesnt_fit",
        UNFIT.words,
    )
    assert (shown["state"], shown["can_deploy"], shown["why_not_deploy"]) == (
        "sent",
        False,
        "Fix 1 check first",
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")
    assert (await c.deploy_of(sent["change_id"])).state == "waiting", "the request stays"
    assert asked.asked


async def test_a_done_that_waited_for_another_draws_the_change_with_its_write_lines(v: Versions):
    """Two Dones at the same moment. The one that waits for the change's lock finds it read back,
    and draws its page once it lets go of the lock, so its checks ask about its write (#495)
    rather than say the workflow changed while they were checked."""
    places = FakePlaces()
    c = lab_of(v, Sandbox(), places=places)
    use_case_id, _ = await c.live()
    change = await c.open(use_case_id)
    c.edit(change, at_seven_thirty)
    unfit(places)
    path = f"/api/v1/changes/{change['change_id']}/done"

    with tracked():
        answers = await asyncio.gather(*(c.call("alice", "POST", path) for _ in range(2)))

    for answer in answers:
        assert answer.status_code == 200, answer.text
        shown = answer.json()
        assert shown["state"] == "checked"
        assert [(x["state"], x["words"]) for x in shown["checks"]][-1:] == [
            ("doesnt_fit", UNFIT.words)
        ]
