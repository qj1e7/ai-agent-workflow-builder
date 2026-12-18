"""Confluence Cloud in a workflow (ADR 0071, build steps 4 and 7): a run stops at its first call
when the sign-in is over, and our own reads, n8n's block and the live check use the one sign-in. A
stand-in answers for Atlassian."""

from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from platform_api.builder.changes import ChangeRow, what_changes
from platform_api.builder.live_check_rows import LiveCheckRows
from platform_api.builder.versions import NO_CHANGE
from platform_api.db import json
from platform_api.orchestration import live_check_words as words
from platform_api.orchestration.confluence_rest import (
    ConfluenceGone,
    ConfluenceKeyRefused,
    ConfluenceNoAnswer,
    ConfluencePages,
    ConfluenceRefused,
    ConfluenceUnavailable,
    PageFound,
    SpaceFound,
)
from platform_api.orchestration.connections import confluence_probe, system_identity
from platform_api.orchestration.dispatch import Identity
from platform_api.orchestration.keys_in_use import SignInOver
from platform_api.orchestration.live_check_lines import (
    ADDS_AND_EDITS_PAGES,
    ConfluencePage,
    ConfluenceSpace,
    NotCheckedLine,
    WriteLine,
    lines_json,
)
from platform_api.orchestration.live_check_run_start import RunStartChecks, Stopping
from platform_api.orchestration.live_checks import DoesntFit, Fits, KeyRefused
from platform_api.orchestration.n8n_calls import CONFLUENCE_PAGE, NodeOption, Refused
from platform_api.orchestration.platform_keys import attach_keys, made_key
from platform_api.orchestration.runs import FailureReason
from platform_api.orchestration.signed_in_sites import sites_we_set
from tests.fake_atlassian import API, CLOUD_ID, READ, SIGN_IN, FakeAtlassian
from tests.held_connections import tracked
from tests.practice import PracticeKit
from tests.test_confluence_cloud import SITE, a_token, atlassian, saved
from tests.test_home import Lab as HomeLab
from tests.test_home import lab, workflow
from tests.test_lent_tokens import KIND, time_passes
from tests.test_live_check_daily import Asked, live_record
from tests.test_live_check_run_start import Records, failure_of
from tests.test_live_checks import OURS, checks
from tests.test_n8n_calls import Calls, t
from tests.test_system_keys import Lab, sk

__all__ = ["atlassian", "lab", "sk", "t"]

pytestmark = pytest.mark.anyio

WIKI_API = f"{API}/ex/confluence/{CLOUD_ID}/wiki"
CONFLUENCE = ("Confluence",)
REFUSED = "Confluence refused the key. An Admin checks it on Settings, Systems."


def a_page(id_: str = "4821", title: str = "Release notes") -> dict[str, Any]:
    return {
        "id": id_,
        "title": title,
        "version": {"number": 7},
        "body": {"storage": {"value": "<p>LangGraph 1.2</p>"}},
        "operations": {"results": [{"operation": "update", "targetType": "page"}]},
    }


def pages(sk: Lab) -> ConfluencePages:
    return ConfluencePages((), None, keys=sk.keys, vetted=sk.outside.client())


# When the sign-in is over


async def test_a_sign_in_that_works_and_its_lent_token_stop_nothing(
    sk: Lab, atlassian: FakeAtlassian
):
    assert await sk.keys.over(CONFLUENCE) is None
    await saved(sk, atlassian.fields)
    assert await sk.keys.over(CONFLUENCE) is None


async def test_a_refused_sign_in_is_over_for_a_record_that_names_its_system_alone(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.client_secret = a_token()
    await time_passes(sk.db, timedelta(minutes=31))
    await sk.keys.sweep()

    assert await sk.keys.over(("Jira", "Confluence")) == ("Confluence", "refused")
    assert await sk.keys.over(("Jira",)) is None


async def test_with_no_new_token_runs_go_on_until_the_lent_one_ends(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    atlassian.instead[SIGN_IN] = httpx.Response(502)
    await time_passes(sk.db, timedelta(minutes=45))
    await sk.keys.sweep()
    assert await sk.keys.over(CONFLUENCE) is None

    await time_passes(sk.db, timedelta(minutes=15))
    await sk.keys.sweep()
    assert await sk.keys.over(CONFLUENCE) == ("Confluence", "no_answer")

    del atlassian.instead[SIGN_IN]
    await sk.keys._refresh_sign_ins()  # pyright: ignore[reportPrivateUsage]
    assert await sk.keys.over(CONFLUENCE) == ("Confluence", "not_lent"), "n8n doesn't have it yet"
    await sk.keys.sweep()
    assert await sk.keys.over(CONFLUENCE) is None


class Over:
    def __init__(self, why: SignInOver | None) -> None:
        self.why: SignInOver | None = why
        self.asked: list[tuple[str, ...]] = []

    async def over(self, systems: Any) -> tuple[str, SignInOver] | None:
        self.asked.append(tuple(systems))
        return None if self.why is None else ("Confluence", self.why)


@pytest.mark.parametrize(
    ("why", "stop"),
    [
        ("refused", Stopping("key_refused", REFUSED, system="Confluence")),
        (
            "no_answer",
            Stopping("no_answer", "Confluence didn’t answer, so nothing ran.", system="Confluence"),
        ),
        ("not_lent", Stopping("no_answer", words.CHECK_FAILED)),
    ],
)
async def test_a_run_that_only_reads_stops_at_its_first_call_before_any_block(
    t: Calls, why: SignInOver, stop: Stopping
):
    kit = PracticeKit(t.h.db)
    over = Over(why)
    live = RunStartChecks(
        Asked(checks(t.h.db, kit)), Records({"dep_v1": []}), t.h.db.clock, sign_ins=over
    )
    t.calls.check_writes_with(live)
    assert (await live.check("dep_v1")).stop == stop

    t.started("101")
    with tracked():
        assert await t.call("101") == Refused(409, f"Stopped by the live check. {stop.words}")
    failure = await failure_of(t)
    assert (failure.reason, failure.message) == (FailureReason.LIVE_CHECK, stop.words)
    assert t.sources.reads == [], "our first block read nothing"

    over.why = None
    assert (await live.check("dep_v1")).stop is None


async def test_no_system_is_asked_about_a_write_once_a_sign_in_is_over(t: Calls):
    kit = PracticeKit(t.h.db)
    asked = Asked(checks(t.h.db, kit))
    records = Records({"dep_v1": lines_json((OURS,))})
    over = Over("refused")
    checked = await RunStartChecks(asked, records, t.h.db.clock, sign_ins=over).check("dep_v1")

    assert checked.stop is not None and not kit.store.calls
    assert over.asked == [("Jira", "Confluence")], "as the record names them"
    assert words.yes_not_taken("key_refused", REFUSED, "Confluence") == (
        "Confluence refused the key, so your yes wasn’t taken. An Admin checks it on Settings, "
        "Systems."
    )


async def test_the_systems_a_record_names_are_read_from_it(lab: HomeLab):
    record = await live_record(lab, await workflow(lab))
    rows = LiveCheckRows(lab.h.db)
    assert await rows.systems(record) == () == await rows.systems("dep_gone")
    places = [{"system": "Confluence", "address": SITE, "account": None}]
    async with lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET systems = %s WHERE deploy_id = %s", (json(places), record)
        )
    assert await rows.systems(record) == ("Confluence",)


# Our own reads


async def test_our_read_block_and_the_pick_list_read_the_site_through_the_sign_in(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.pages = {"4821": a_page(), "4822": a_page("4822", "Runbook")}
    await saved(sk, atlassian.fields)
    asked = len(atlassian.seen)
    reads = pages(sk)

    [read] = await reads.read(CONFLUENCE_PAGE, "4821", None)  # type: ignore[misc]
    assert read["text"] == "LangGraph 1.2"
    assert read["url"] == f"{SITE}/wiki/pages/viewpage.action?pageId=4821", "a person can open it"
    assert await reads.places(CONFLUENCE_PAGE) == [
        NodeOption("4821", "Release notes"),
        NodeOption("4822", "Runbook"),
    ]
    assert await reads.read_page("9") is None
    called = {str(r.url.copy_with(query=None)) for r in atlassian.seen[asked:]}
    assert all(url.startswith(f"{WIKI_API}/api/v2/pages") for url in called), called


async def test_a_sign_in_that_is_over_reads_nothing_and_says_which_it_is(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    reads = pages(sk)
    probe = confluence_probe(reads, None, lambda _: "the end")
    working = await probe()
    assert (working.state, working.key_ends_in) == ("working", None)

    atlassian.instead[SIGN_IN] = httpx.Response(502)
    await time_passes(sk.db, timedelta(minutes=61))
    with pytest.raises(ConfluenceUnavailable):
        await reads.read_page("4821")
    down = await probe()
    assert (down.state, down.problem) == ("not_answering", "Confluence is not answering.")
    assert isinstance(await reads.page_access("4821"), ConfluenceNoAnswer)

    del atlassian.instead[SIGN_IN]
    atlassian.client_secret = a_token()
    with pytest.raises(ConfluenceRefused, match="An Admin checks it on Settings, Systems"):
        await reads.read_page("4821")
    ended = await probe()
    assert (ended.state, ended.problem) == (
        "needs_attention",
        "Confluence does not accept the key.",
    )
    assert await reads.page_access("4821") == ConfluenceKeyRefused(on_settings=True)


async def test_a_new_token_is_the_same_connection_and_another_account_is_not(
    sk: Lab, atlassian: FakeAtlassian
):
    await saved(sk, atlassian.fields)
    now = system_identity("confluence", pages(sk), Identity("confluence"), None)
    first = await now()
    await time_passes(sk.db, timedelta(minutes=31))
    await sk.keys.sweep()
    assert await now() == first
    atlassian.account["accountId"] = "712020:another-account"
    await saved(sk, atlassian.fields)
    assert await now() != first


# Writes


async def test_the_live_check_asks_as_the_sign_in_and_says_when_it_may_only_read(
    sk: Lab, atlassian: FakeAtlassian
):
    atlassian.pages = {"4821": a_page()}
    await saved(sk, atlassian.fields)
    reads = pages(sk)
    assert await reads.page_access("4821") == PageFound(may_update=True)
    gives = await reads.gives()
    assert gives is not None and ADDS_AND_EDITS_PAGES not in gives

    atlassian.scopes = f"{READ} write:page:confluence"
    await saved(sk, atlassian.fields)
    assert await reads.page_access("4821") == PageFound(may_update=True)
    gives = await reads.gives()
    assert gives is not None and ADDS_AND_EDITS_PAGES in gives
    assert await reads.page_access("9") == ConfluenceGone(404)
    assert await reads.space_access("SUP") == SpaceFound()


async def test_a_write_line_is_judged_with_the_sign_in_s_answer(sk: Lab, atlassian: FakeAtlassian):
    atlassian.scopes = f"{READ} write:page:confluence"
    atlassian.pages = {"4821": a_page()}
    await saved(sk, atlassian.fields)
    live = checks(sk.db, PracticeKit(sk.db), confluence=pages(sk))  # type: ignore[arg-type]
    page = ConfluencePage(("Update the page",), "4821")
    [(_, result)] = (await live.check([page])).readings
    assert result == Fits()

    atlassian.client_secret = a_token()
    await time_passes(sk.db, timedelta(minutes=31))
    [(_, result)] = (await live.check([page], fresh=True)).readings
    assert result == KeyRefused(REFUSED)


@pytest.mark.parametrize(
    "line",
    [
        ConfluencePage(("Change it",), "4821"),
        ConfluenceSpace(("Change it",), "SUP"),
        NotCheckedLine(("Change it",), "Confluence", "Not checked.", (ADDS_AND_EDITS_PAGES,)),
    ],
)
async def test_a_sign_in_that_only_reads_stops_every_change_with_what_to_do(
    sk: Lab, atlassian: FakeAtlassian, line: WriteLine
):
    atlassian.pages = {"4821": a_page()}
    await saved(sk, atlassian.fields)
    live = checks(sk.db, PracticeKit(sk.db), confluence=pages(sk))  # type: ignore[arg-type]
    stop = (await live.check([line])).stop
    assert isinstance(stop, DoesntFit)
    assert stop.words == (
        "Confluence can only be read with this sign-in. An Admin can give it more access on "
        "Settings, Systems."
    )
    atlassian.scopes = f"{READ} write:page:confluence"
    await saved(sk, atlassian.fields)
    assert (await live.check([line], fresh=True)).stop is None


async def test_a_change_that_needs_other_access_names_it(sk: Lab, atlassian: FakeAtlassian):
    atlassian.scopes = f"{READ} write:page:confluence"
    await saved(sk, atlassian.fields)
    live = checks(sk.db, PracticeKit(sk.db), confluence=pages(sk))  # type: ignore[arg-type]
    line = NotCheckedLine(("Tidy up",), "Confluence", "Not checked.", ("delete:page:confluence",))
    stop = (await live.check([line])).stop
    assert stop is not None and "delete:page:confluence at Atlassian" in stop.words


# n8n's own block


@pytest.mark.parametrize("kind", ["confluence", "confluenceTool"])
@pytest.mark.parametrize("named", [{}, {"confluenceCloudServiceAccountApi": {"id": "x"}}])
def test_n8n_s_confluence_block_gets_the_lent_key_with_nobody_opening_n8n(
    kind: str, named: dict[str, Any]
):
    block = {
        "type": f"n8n-nodes-base.{kind}",
        "parameters": {"authentication": "serviceAccount", "operation": "get"},
        "credentials": named,
    }
    made = {"wab-s-0123456789": made_key("confluence", KIND, bound=True)}
    [attached] = attach_keys({"nodes": [block]}, made)["nodes"]
    assert attached["credentials"] == {KIND: {"id": "wab-s-0123456789", "name": "Confluence"}}
    assert attached["parameters"] == {"authentication": "cloudOAuth2", "operation": "get"}

    [without] = attach_keys({"nodes": [block]}, {})["nodes"]
    assert "credentials" not in without, "a Confluence the company hosts is never in n8n"


def test_the_block_s_empty_site_becomes_the_one_on_the_card_and_a_picked_one_stays():
    on_site = {"wab-s-1": made_key("confluence", KIND, bound=False, site=SITE)}
    block = {"type": "n8n-nodes-base.confluence", "parameters": {"operation": "get"}}

    def attached(**more: Any) -> Any:
        given = {**block, "parameters": {**block["parameters"], **more}}
        [node] = attach_keys({"nodes": [given]}, on_site)["nodes"]
        return node["parameters"].get("site")

    def ours(site: Any) -> list[tuple[str, str]]:
        node = {**block, "name": "Read the page", "parameters": {"site": site}}
        return sites_we_set({"nodes": [node]})

    another = {"mode": "url", "value": "https://another.atlassian.net"}
    written = attached()
    assert written == attached(site={"mode": "list", "value": ""})
    assert (written["__rl"], written["mode"], written["value"]) == (True, "url", SITE)
    assert attached(site=another) == another
    assert ours(written) == [("Read the page", SITE)], "and it is told as code's own change"
    by_hand = {"__rl": True, "mode": "url", "value": SITE}
    assert ours(by_hand) == ours(another) == ours(None) == []


def test_a_change_names_the_site_the_platform_filled_in_and_says_so_once():
    on_site = {"wab-s-1": made_key("confluence", KIND, bound=False, site=SITE)}
    block = {"name": "Read the page", "type": "n8n-nodes-base.confluence", "typeVersion": 1}
    live = {"name": "Check", "nodes": [], "connections": {}}
    candidate = attach_keys({**live, "nodes": [{**block, "parameters": {}}]}, on_site)
    row = cast(ChangeRow, SimpleNamespace(document=candidate, back_to=None, renames=()))
    told = f"The platform set the Site in “Read the page” to {SITE}."
    assert what_changes(row, live) == ["Added “Read the page”.", told]
    assert what_changes(row, candidate) == [NO_CHANGE]


# The card


async def test_the_card_says_what_workflows_can_do_with_it(sk: Lab, atlassian: FakeAtlassian):
    row = await saved(sk, atlassian.fields)
    assert (row["reads"], row["changes"]) == (["Read Confluence pages"], [])
    atlassian.scopes = f"{READ} write:page:confluence"
    row = await saved(sk, atlassian.fields)
    assert row["changes"] == ["Add or edit Confluence pages"]
