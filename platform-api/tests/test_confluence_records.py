"""A deploy record names Confluence for a workflow with n8n's own Confluence block (ADR 0061,
section 4, and ADR 0071, section 7), so a run stops once the sign-in is over, and a changed site or
account pauses it. Each record here is made by a real Deploy to live."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import httpx
import pytest
from psycopg.types.json import Jsonb

from platform_api.app import create_app
from platform_api.builder.deploys import Deploy, place_json, still_in_place
from platform_api.builder.explain import view_of
from platform_api.builder.live_check_rows import LiveCheckRows
from platform_api.builder.live_uses import DeployUses
from platform_api.builder.n8n_facts import BuilderWorkflowFacts
from platform_api.builder.risk_since import (
    KeySaves,
    SystemsThen,
    Was,
    comparison,
    read_version,
    risk_since,
)
from platform_api.builder.sweep import moved_systems, moved_words
from platform_api.orchestration import ADDS_AND_EDITS_PAGES, RanWith, WorkflowPlan, risks_of_blocks
from platform_api.orchestration.live_check_lines import write_lines
from platform_api.orchestration.live_check_run_start import RunStartChecks
from platform_api.orchestration.n8n_calls import Publisher, RanVersion, Refused
from platform_api.orchestration.people_store import People
from platform_api.orchestration.platform_keys import attach_keys, systems_keyed
from platform_api.orchestration.since_it_worked import SinceItWorked
from platform_api.shared import UserId
from platform_api.wiring import SystemsHeld
from tests import test_n8n_calls
from tests.fake_atlassian import READ, FakeAtlassian, a_site
from tests.held_connections import tracked
from tests.practice import PracticeKit
from tests.support import LOCAL_ENV
from tests.test_cloud_in_workflows import pages
from tests.test_confluence_cloud import SITE, atlassian, saved
from tests.test_drafted_layout import block, release_check, wire
from tests.test_drafted_workflows import HELD, drafted, lab
from tests.test_drafted_workflows import Lab as DraftLab
from tests.test_lent_tokens import KIND, lent, time_passes
from tests.test_live_check_daily import Asked
from tests.test_live_checks import checks
from tests.test_n8n_calls import Calls, t
from tests.test_own_confluence import USER, WIKI, a_token, add
from tests.test_removed_keys import held_by, removed
from tests.test_system_keys import Lab, Outside, system_keys_lab

__all__ = ["atlassian", "lab", "t"]

pytestmark = pytest.mark.anyio

REFUSED = "Confluence refused the key. An Admin checks it on Settings, Systems."


@pytest.fixture
async def sk(lab: DraftLab) -> AsyncIterator[Lab]:
    """Settings, Systems over the database the workflow deploys in, whose people are seeded."""
    people, outside = People(lab.db), Outside()
    systems, keys, n8n = system_keys_lab(lab.db, people, outside)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.system_keys = systems
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield Lab(lab.db, n8n, keys, systems, client, app, outside)


def reads_confluence(then_changes: bool = False) -> WorkflowPlan:
    """The release check, with n8n's own Confluence block after its read."""
    plan = release_check().model_dump()
    page = {"__rl": True, "mode": "id", "value": "4821"}
    plan["blocks"].append(
        block(
            "Read the page",
            "n8n-nodes-base.confluence",
            1,
            resource="page",
            operation="get",
            pageId=page,
        )
    )
    plan["wires"].append(wire("Read new releases", "Read the page"))
    if then_changes:
        adds = {"resource": "page", "operation": "append", "page": page}
        plan["blocks"].append(block("Change the page", "n8n-nodes-base.confluence", 1, **adds))
        plan["wires"].append(wire("Read the page", "Change the page"))
    return WorkflowPlan.model_validate(plan)


async def deployed(lab: DraftLab, sk: Lab, then_changes: bool = False) -> Deploy:
    """Deployed to live with the systems as Settings, Systems holds them, by a press and a yes."""
    assert lab.deploys is not None
    lab.deploys._systems = SystemsHeld(sk.systems, HELD)  # pyright: ignore[reportPrivateUsage]
    lab.facts.keys = dict(await sk.keys.made())
    lab.drafter.answers = [drafted(reads_confluence(then_changes))]
    after = await lab.deployed(await lab.start())
    assert after["state"] == "deployed", after
    record = await lab.deploys.get(after["deploy"]["deploy_id"])
    assert record is not None and record.described is not None
    return record


def facts_of(lab: DraftLab, sk: Lab) -> BuilderWorkflowFacts:
    return BuilderWorkflowFacts(
        lab.db, cast(Any, None), None, (), systems=SystemsHeld(sk.systems, HELD)
    )


async def runs(lab: DraftLab, sk: Lab, record: Deploy) -> bool:
    """Whether n8n may run the version, as a run's first call asks."""
    assert record.n8n_workflow_id is not None and record.n8n_version_id is not None
    ran = await facts_of(lab, sk).version(
        record.n8n_workflow_id, record.n8n_version_id, RanWith(record.settings or {})
    )
    return ran is not None and ran.deployed is not None


async def moved(sk: Lab, record: Deploy) -> list[str]:
    held = await SystemsHeld(sk.systems, HELD).held()
    assert still_in_place(record.described, held) == (not moved_systems(record.described, held))
    return moved_systems(record.described, held)


async def test_an_ended_sign_in_stops_a_deployed_workflow_s_run_before_any_block(
    t: Calls, lab: DraftLab, sk: Lab, atlassian: FakeAtlassian, monkeypatch: pytest.MonkeyPatch
):
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk)
    document = lab.n8n.saved[0]
    [its_key] = [n["credentials"] for n in document["nodes"] if n["name"] == "Read the page"]
    assert list(its_key) == [KIND], "deployed with the lent key"
    live = RunStartChecks(
        Asked(checks(t.h.db, PracticeKit(t.h.db))),
        LiveCheckRows(lab.db, lab.deploys),
        lab.db.clock,
        sign_ins=sk.keys,
    )
    monkeypatch.setattr(test_n8n_calls, "WORKFLOW", record.n8n_workflow_id)
    t.calls.check_writes_with(live)
    facts = facts_of(lab, sk)

    async def published(*asked: Any) -> RanVersion | None:
        ran = await facts.version(*asked)
        return None if ran is None else replace(ran, publisher=Publisher(UserId("carol")))

    # The lab's turn on is a stand-in, so it names no publisher as the real one does.
    monkeypatch.setattr(t.workflows, "version", published)
    assert (await live.check(record.deploy_id)).stop is None

    atlassian.client_secret = a_token()
    await time_passes(lab.db, timedelta(minutes=31))
    await sk.keys.sweep()
    t.started("101", version=record.n8n_version_id, workflow=str(record.n8n_workflow_id))
    t.n8n.executions["101"] = replace(t.n8n.executions["101"], settings=record.settings)

    with tracked():
        assert await t.call("101") == Refused(409, f"Stopped by the live check. {REFUSED}")
    assert t.sources.reads == []


async def test_another_site_or_account_pauses_a_workflow_with_n8n_s_block(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab
):
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk)
    assert record.described is not None
    [place] = [p for p in record.described.systems if p.system == "Confluence"]
    assert (place.address, place.account) == (SITE, "712020:made-up-account")

    atlassian.client_secret = a_token()
    await saved(sk, atlassian.fields)
    assert await moved(sk, record) == [] and await runs(lab, sk, record), "a renewal"

    atlassian.account["accountId"] = "712020:another-account"
    await saved(sk, atlassian.fields)
    assert await moved(sk, record) == ["Confluence"] and not await runs(lab, sk, record)

    atlassian.account["accountId"] = "712020:made-up-account"
    atlassian.sites.append(a_site("another"))
    await saved(sk, atlassian.fields)
    assert await runs(lab, sk, record)
    await saved(sk, {**atlassian.fields, "address": "https://another.atlassian.net"})
    assert await moved(sk, record) == ["Confluence"] and not await runs(lab, sk, record)


@pytest.mark.parametrize("then_changes", [True, False])
async def test_going_down_to_read_pauses_only_a_workflow_that_changes_confluence(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab, then_changes: bool
):
    atlassian.scopes = f"{READ} {ADDS_AND_EDITS_PAGES}"
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk, then_changes)
    assert record.described is not None
    [place] = [p for p in record.described.systems if p.system == "Confluence"]
    assert place.needs == ({ADDS_AND_EDITS_PAGES} if then_changes else frozenset())
    sites = [
        n["parameters"]["site"]["value"]
        for n in lab.n8n.saved[0]["nodes"]
        if n["type"] == "n8n-nodes-base.confluence"
    ]
    assert sites == [SITE] * (1 + then_changes), "Deploy to live writes the one site in"
    assert await moved(sk, record) == [] and await runs(lab, sk, record)
    assert lab.deploys is not None
    said = view_of(await lab.deploys.report_of(lab.n8n.saved[0]), "uc", "Check").set_for_you
    told = f"The platform set the Site in Read the page to {SITE}."
    assert told in ["".join(part.text for part in line) for line in said]

    atlassian.scopes = READ
    await saved(sk, atlassian.fields)
    held = await SystemsHeld(sk.systems, HELD).held()
    if then_changes:
        assert await moved(sk, record) == ["Confluence"] and not await runs(lab, sk, record)
        less = "Confluence’s sign-in can do less now than this workflow needs."
        assert moved_words(record.described, held) == less
    else:
        assert await moved(sk, record) == [] and await runs(lab, sk, record)


async def test_a_record_from_before_access_was_kept_counts_as_changing_confluence(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab
):
    atlassian.scopes = f"{READ} {ADDS_AND_EDITS_PAGES}"
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk)
    assert lab.deploys is not None
    async with lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET systems = (SELECT jsonb_agg(s - 'needs')"
            " FROM jsonb_array_elements(systems) s)"
        )
    older = await lab.deploys.get(record.deploy_id)
    assert older is not None
    assert await moved(sk, older) == [] and await runs(lab, sk, older)
    atlassian.scopes = READ
    await saved(sk, atlassian.fields)
    assert await moved(sk, older) == ["Confluence"] and not await runs(lab, sk, older)


@pytest.mark.parametrize(
    ("method", "pauses"),
    [("GET", False), ("POST", True), ("={{ $json.method }}", True)],
)
async def test_a_call_with_the_sign_in_s_key_pauses_as_n8n_s_own_block_does(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab, method: str, pauses: bool
):
    """An HTTP Request gets the lent key, since n8n holds it to one host."""
    atlassian.scopes = f"{READ} {ADDS_AND_EDITS_PAGES}"
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk)
    assert lab.deploys is not None
    calls = {
        "name": "Call it",
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "parameters": {"method": method, "nodeCredentialType": KIND},
        "credentials": {KIND: {"id": "a-mock", "name": "Confluence"}},
        "position": [0, 0],
    }
    document = lab.n8n.saved[0]
    keyed = attach_keys({**document, "nodes": [*document["nodes"], calls]}, await sk.keys.made())
    assert KIND in keyed["nodes"][-1]["credentials"], "the key goes to it"
    described = await lab.deploys._describe(keyed)  # pyright: ignore[reportPrivateUsage]
    async with lab.db.transaction("builder") as uow:
        kept = [place_json(place) for place in described.systems]
        await uow.conn.execute("UPDATE builder.deploys SET systems = %s", (Jsonb(kept),))
        await uow.conn.execute("UPDATE builder.use_cases SET draft = false")
    record = await lab.deploys.get(record.deploy_id)
    assert record is not None

    same = ("Confluence", SITE, "712020:made-up-account")
    named = await DeployUses(lab.db).would_pause(*same, frozenset(READ.split()))
    assert bool(named) == pauses
    atlassian.scopes = READ
    await saved(sk, atlassian.fields)
    assert await moved(sk, record) == (["Confluence"] if pauses else [])
    assert await runs(lab, sk, record) == (not pauses)
    live = checks(lab.db, PracticeKit(lab.db), confluence=pages(sk))
    stop = (await live.check(write_lines(keyed, "Task"))).stop
    assert (stop is not None) == pauses


async def confluence_s_risk(lab: DraftLab, sk: Lab, approved: Deploy) -> list[Was]:
    """What the decision card says of each risk of the Confluence step, for a change to another
    step sent now."""
    assert lab.deploys is not None and approved.described is not None
    before = lab.n8n.saved[0]
    after = {**before, "nodes": [dict(node) for node in before["nodes"]]}
    [step] = [n for n in after["nodes"] if n["name"] == "Read the page"]
    step["parameters"] = {**step["parameters"], "pageId": {"mode": "id", "value": "4822"}}
    held = SystemsHeld(sk.systems, HELD)
    saves = KeySaves(
        await SinceItWorked(lab.db, None).saves(approved.pressed_at),
        await held.settings_only(),
        await held.without_key(),
    )
    places = SystemsThen(
        approved.described,
        await lab.deploys._describe(after),  # pyright: ignore[reportPrivateUsage]
        saves,
    )
    old = view_of(await lab.deploys.report_of(before), "any", "any")
    new = view_of(await lab.deploys.report_of(after), "any", "any")
    compared = comparison(
        read_version(before, old.touches, approved.described),
        read_version(after, new.touches, places.now),
        places,
        approved,
    )
    reasons = [r for r in risks_of_blocks(after) if r.about == "Read the page"]
    notes = [flag for flag in new.flags if flag.block == "Read the page"]
    found = risk_since(compared, before, old.flags, reasons, notes)
    said = [each for each in (*found.reasons, *found.notes) if isinstance(each, Was)]
    assert reasons and len(said) == len(reasons) + len(notes)
    return said


async def test_the_hourly_token_is_no_changed_key_and_no_doubt_on_the_card(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab
):
    await saved(sk, atlassian.fields)
    approved = await deployed(lab, sk)
    token = lent(sk.n8n.credentials)
    for _ in range(2):
        await time_passes(lab.db, timedelta(minutes=31))
        await sk.keys.sweep()
    assert lent(sk.n8n.credentials) != token

    for was in await confluence_s_risk(lab, sk, approved):
        assert (was.moved, was.unsure) == ((), ())

    await saved(sk, atlassian.fields)
    for was in await confluence_s_risk(lab, sk, approved):
        assert (was.moved, was.unsure) == ((("Confluence", "key"),), ())


async def test_a_confluence_the_company_hosts_pauses_one_with_n8n_s_block_the_same_way(
    sk: Lab, lab: DraftLab, monkeypatch: pytest.MonkeyPatch
):
    """n8n never gets this key, so Deploy to live refuses the block today. A record made before it
    did still names the place."""

    async def own_server(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=USER)

    sk.outside.answer = own_server
    await add(sk, a_token())
    with pytest.raises(AssertionError, match="has no key yet"):
        await deployed(lab, sk)
    with monkeypatch.context() as before:
        asked = "platform_api.orchestration.workflow_check._asked_for_its_key"
        before.setattr(asked, lambda block: False)  # pyright: ignore[reportUnknownLambdaType]
        record = await deployed(lab, sk)
    assert record.described is not None
    assert (WIKI, USER["userKey"]) in {(p.address, p.account) for p in record.described.systems}
    assert await moved(sk, record) == []
    await add(sk, a_token(), userKey="another-user")
    assert await moved(sk, record) == ["Confluence"] and not await runs(lab, sk, record)


@pytest.mark.parametrize("kind", ["confluence", "confluenceTool"])
def test_a_block_goes_to_its_system_by_its_key_or_by_what_it_is(kind: str):
    plain = {"name": "Read", "type": f"n8n-nodes-base.{kind}"}
    assert systems_keyed({"nodes": [plain]}) == ["Confluence"], "n8n holds no key for it"
    assert systems_keyed({"nodes": [{**plain, "disabled": True}]}) == []
    by_key = {"type": "n8n-nodes-base.httpRequest", "credentials": {KIND: {"id": "wab-s-1"}}}
    assert systems_keyed({"nodes": [by_key]}) == ["Confluence"]
    assert systems_keyed({"nodes": [{"type": "n8n-nodes-base.set"}]}) == []


@pytest.mark.parametrize("again", [False, True])
async def test_a_removed_key_pauses_its_workflows_also_once_the_same_key_is_back(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab, again: bool
):
    await saved(sk, atlassian.fields)
    record = await deployed(lab, sk)
    assert record.described is not None
    assert still_in_place(record.described, await held_by(sk).held())
    assert await runs(lab, sk, record)

    await removed(sk, "confluence")
    if again:
        await saved(sk, atlassian.fields)
        assert moved_words(record.described, await held_by(sk).held()) is not None
        lab.deploys._systems = held_by(sk)  # pyright: ignore
        since = await lab.deploys._describe(lab.n8n.saved[0])  # pyright: ignore
        assert still_in_place(since, await held_by(sk).held()), "deployed again, it is in place"
    held = await held_by(sk).held()
    assert not still_in_place(record.described, held) and not await runs(lab, sk, record)
    assert moved_words(record.described, held) == "Confluence’s key was removed."


async def test_a_deploy_that_waits_ends_after_a_yes_when_its_key_was_removed(
    sk: Lab, atlassian: FakeAtlassian, lab: DraftLab
):
    await saved(sk, atlassian.fields)
    assert lab.deploys is not None
    lab.deploys._systems = held_by(sk)  # pyright: ignore[reportPrivateUsage]
    lab.facts.keys = dict(await sk.keys.made())
    lab.drafter.answers = [drafted(reads_confluence())]
    view = await lab.start()
    pressed = (await lab.deploy(view["drafted_id"], view["revision"])).json()

    await removed(sk, "confluence")
    await saved(sk, atlassian.fields)
    assert (await lab.approve(pressed["approval"]["approval_id"])).status_code == 201
    await lab.work()

    deploy = (await lab.read(view["drafted_id"]))["deploy"]
    assert (deploy["state"], deploy["words"]) == (
        "failed",
        "Confluence’s key was removed after this was pressed. Press Deploy to live again.",
    )
    assert lab.n8n.saved == [], "nothing moved to n8n"
