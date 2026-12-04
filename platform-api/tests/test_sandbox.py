"""Drafts built in the sandbox n8n (ADR 0058). A revision's copy is made once for its digest, for
editing: it keeps every block n8n loads, names no key and gets no pinned output. It is read back and
compared in sandbox form, and removed again when n8n kept something else. Nothing runs it. An
Operator's account there is made when needed, keyed by email, and made again after the sandbox
n8n restarts, since its database is in memory."""

import json
import logging
import secrets
from copy import deepcopy
from dataclasses import replace
from typing import Any

import httpx
import pytest

from platform_api.orchestration.key_shapes import HIDDEN
from platform_api.orchestration.mock_setup import KEY_IN, KEY_IN_THE_WORKFLOW, MockSetup, plan_copy
from platform_api.orchestration.n8n import N8nApi
from platform_api.orchestration.sandbox import (
    NOT_KEPT,
    CopyMade,
    DraftCopies,
    DraftCopy,
    DraftRefused,
    NoAccount,
    NotMade,
    SandboxAccount,
    SandboxAccounts,
    copy_owner,
    hidden_back,
    sandbox_digest,
    sandbox_form,
)
from platform_api.orchestration.version_digest import workflow_digest
from platform_api.settings import N8nOwner
from tests.fake_n8n import OWNER_EMAIL, OWNER_PASSWORD, OWNER_PROJECT, FakeN8n
from tests.test_mock_setup import REAL, http_request, keys, node, version

pytestmark = pytest.mark.anyio

ALICE = "alice@example.com"
BOB = "bob@example.com"
RUN_CODE = node("Run code", "n8n-nodes-base.code", 2, {"jsCode": "return items;"})
REAL_RUN = {"Read releases": [{"json": {"tag_name": "read by a real run"}}]}


def drafted() -> dict[str, Any]:
    """A revision with HTTP Request and Code, and pinned output a real run read."""
    return {**version(http_request(), RUN_CODE), "pinData": REAL_RUN}


DIGEST = workflow_digest(drafted())
OTHER = workflow_digest(version())
MINE = copy_owner("drafted", "dw_01JZ0000000000000000000001")
THEIRS = copy_owner("drafted", "dw_01JZ0000000000000000000002")


class Sandbox:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.n8n = FakeN8n()
        owner = N8nOwner(OWNER_EMAIL, OWNER_PASSWORD)
        self.api = N8nApi("http://n8n", owner, client or self.n8n.client())
        self.accounts = SandboxAccounts(self.api, OWNER_EMAIL)
        self.drafts = DraftCopies(self.api, self.accounts)

    async def made(self, digest: str = DIGEST, given: dict[str, Any] | None = None) -> DraftCopy:
        done = await self.drafts.make(MINE, digest, drafted() if given is None else given)
        assert isinstance(done, CopyMade), done
        return done.copy

    def restart(self) -> None:
        """The sandbox n8n's database is in memory, so it starts again with no workflow, account,
        API key or session."""
        n8n = self.n8n
        for held in (n8n.workflows, n8n.history, n8n.users, n8n.credentials):
            held.clear()
        n8n.projects.clear()
        n8n.keys.clear()
        n8n.listed_keys.clear()
        n8n.session_ends = True

    def asked(self, call: str) -> int:
        return self.n8n.calls.count(call)


def names(document: dict[str, Any]) -> list[str]:
    return [n["name"] for n in document["nodes"]]


# The sandbox form


def test_the_sandbox_form_names_no_key_and_keeps_every_block() -> None:
    given = drafted()
    before = json.dumps(given, sort_keys=True)
    form = sandbox_form(given)
    assert names(form) == names(given)
    assert {"Call anything", "Run code"} <= set(names(form))
    assert all("credentials" not in n for n in form["nodes"])
    assert not any(real in json.dumps(form) for real in REAL)
    assert form["settings"] == {"executionOrder": "v1", "timezone": "Asia/Singapore"}
    assert set(form) == {"name", "nodes", "connections", "settings"}
    assert form["connections"] == given["connections"]
    assert form["nodes"][0]["position"] == given["nodes"][0]["position"]
    assert json.dumps(given, sort_keys=True) == before


def test_the_simulation_runs_what_a_drafts_copy_keeps_with_no_real_key() -> None:
    setup = plan_copy(drafted(), keys(), {})
    assert isinstance(setup, MockSetup)
    modes = {b.block: b.mode for b in setup.blocks}
    assert (modes["Call anything"], modes["Run code"]) == ("runs", "runs")
    assert not any(real in json.dumps(setup.document) for real in REAL)


def test_the_sandbox_digest_counts_what_the_copy_keeps_and_nothing_else() -> None:
    keyless = {**drafted(), "settings": {"executionOrder": "v1", "timezone": "Asia/Singapore"}}
    for n in keyless["nodes"]:
        n.pop("credentials", None)
    assert sandbox_digest(drafted()) == sandbox_digest(keyless)
    assert workflow_digest(drafted()) != workflow_digest(keyless)
    changed = drafted()
    changed["nodes"][3]["parameters"] = {"conditions": "changed"}
    assert sandbox_digest(changed) != sandbox_digest(drafted())


TYPED = "typed-by-hand-" + secrets.token_hex(8)
GITHUB_SHAPED = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"


def typed_in() -> dict[str, Any]:
    """A revision whose HTTP Request sends a key that has no key's shape, under names for one,
    and whose Code block carries a note."""
    given = deepcopy(drafted())
    calls = given["nodes"][-2]
    calls["parameters"] |= {
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Authorization", "value": f"Basic {TYPED}"},
                {"name": "Accept", "value": "application/json"},
            ]
        },
        "sendQuery": True,
        "queryParameters": {"parameters": [{"name": "api_key", "value": TYPED}]},
    }
    given["nodes"][-1] |= {"notes": f"Ask Alice for {TYPED}", "notesInFlow": True}
    return given


def test_the_sandbox_form_hides_a_key_typed_into_one_of_n8ns_blocks() -> None:
    """The copy for Edit in n8n keeps only what n8n runs a block by, as a simulation's copy does,
    and hides a value under a name for a key."""
    form = sandbox_form(typed_in())
    assert TYPED not in json.dumps(form)
    calls = form["nodes"][-2]["parameters"]
    headers = {h["name"]: h["value"] for h in calls["headerParameters"]["parameters"]}
    assert headers == {"Authorization": HIDDEN, "Accept": "application/json"}
    assert calls["queryParameters"]["parameters"] == [{"name": "api_key", "value": HIDDEN}]
    assert "notes" not in form["nodes"][-1]
    assert form["nodes"][0] == {k: v for k, v in drafted()["nodes"][0].items()}, "ours as written"


async def test_a_copy_with_a_value_shaped_like_a_key_is_refused_with_where_it_is() -> None:
    sb = Sandbox()
    given = deepcopy(drafted())
    given["nodes"][-1]["parameters"]["jsCode"] = f'const k = "{GITHUB_SHAPED}";'

    refused = await sb.drafts.make(MINE, DIGEST, given)

    assert refused == DraftRefused((KEY_IN.format(block="Run code"),))
    assert sb.asked("POST /api/v1/workflows") == 0, "nothing reached the sandbox n8n"


async def test_a_copy_taken_over_for_a_revision_shaped_like_a_key_is_refused_and_unchanged() -> (
    None
):
    sb = Sandbox()
    copy = await sb.made()
    given = drafted()
    given["name"] = f"Release check {GITHUB_SHAPED}"

    refused = await sb.drafts.make(MINE, NEXT, given, copy.workflow_id, adopt=True)

    assert refused == DraftRefused((KEY_IN_THE_WORKFLOW,))
    assert GITHUB_SHAPED not in json.dumps(sb.n8n.workflows[copy.workflow_id])


async def test_a_key_hidden_in_the_copy_is_put_back_where_the_person_left_it() -> None:
    sb = Sandbox()
    given = typed_in()
    copy = await sb.made(given=given)
    held = sb.n8n.workflows[copy.workflow_id]
    assert TYPED not in json.dumps(held)
    held["nodes"][-2]["parameters"]["url"] = "http://mock-github:8200/repos/redis/redis/releases"
    held["nodes"][-2]["parameters"]["queryParameters"]["parameters"][0]["value"] = "typed-again"

    back = hidden_back(held, given)

    calls = back["nodes"][-2]["parameters"]
    assert calls["url"].endswith("/redis/redis/releases"), "what the person changed stays"
    assert calls["headerParameters"] == given["nodes"][-2]["parameters"]["headerParameters"]
    assert calls["queryParameters"]["parameters"] == [{"name": "api_key", "value": "typed-again"}]
    assert back["nodes"][-1]["notes"] == f"Ask Alice for {TYPED}", "a note it never sent"
    assert all("credentials" not in n for n in back["nodes"]), "attach_keys puts keys back"
    assert sandbox_digest(back) == sandbox_digest(held)


# Making a draft's copy


async def test_a_drafts_copy_is_made_once_for_its_digest_and_never_run() -> None:
    sb = Sandbox()
    first = await sb.drafts.make(MINE, DIGEST, drafted())
    assert isinstance(first, CopyMade)
    assert first.made
    assert first.copy == DraftCopy(MINE, DIGEST, first.copy.workflow_id, None)
    again = await sb.drafts.make(MINE, DIGEST, drafted())
    assert again == CopyMade(first.copy, made=False)
    assert sb.asked("POST /api/v1/workflows") == 1
    stored = sb.n8n.workflows[first.copy.workflow_id]
    assert stored["active"] is False
    assert sb.n8n.draft_runs == []
    assert not any("publish" in c or "activate" in c for c in sb.n8n.calls)
    assert sandbox_digest(stored) == sandbox_digest(drafted())


async def test_a_drafts_copy_keeps_the_blocks_a_simulation_refuses_and_no_key_or_pin() -> None:
    sb = Sandbox()
    copy = await sb.made()
    stored = json.dumps(sb.n8n.workflows[copy.workflow_id])
    assert {"Call anything", "Run code"} <= set(names(sb.n8n.workflows[copy.workflow_id]))
    assert not any(real in stored for real in REAL)
    assert "read by a real run" not in stored
    assert "the-real-error-workflow" not in stored
    assert sb.n8n.credentials == {}


async def test_another_revision_gets_a_copy_of_its_own() -> None:
    sb = Sandbox()
    first, second = await sb.made(), await sb.made(OTHER, version())
    assert first.workflow_id != second.workflow_id


async def test_a_copy_deleted_behind_the_gateways_back_is_made_again() -> None:
    sb = Sandbox()
    first = await sb.made()
    del sb.n8n.workflows[first.workflow_id]
    again = await sb.drafts.make(MINE, DIGEST, drafted())
    assert isinstance(again, CopyMade)
    assert again.made
    assert again.copy.workflow_id != first.workflow_id
    assert await sb.drafts.make(MINE, DIGEST, drafted()) == CopyMade(again.copy, made=False)


async def test_after_the_sandbox_restarts_each_copy_is_made_again_from_its_revision() -> None:
    sb = Sandbox()
    first = await sb.made()
    sb.restart()
    assert await sb.drafts.read(MINE, DIGEST) is None
    again = await sb.made()
    assert again.workflow_id != first.workflow_id
    assert again.workflow_id in sb.n8n.workflows


async def test_after_the_gateway_restarts_it_takes_back_the_copy_the_builder_kept() -> None:
    sb = Sandbox()
    first = await sb.made()
    restarted = DraftCopies(sb.api, sb.accounts)
    again = await restarted.make(MINE, DIGEST, drafted(), first.workflow_id)
    assert again == CopyMade(DraftCopy(MINE, DIGEST, first.workflow_id), made=False)
    assert sb.asked("POST /api/v1/workflows") == 1
    held = await restarted.read(MINE, DIGEST)
    assert held is not None and held.copy.workflow_id == first.workflow_id


async def test_a_kept_copy_is_not_taken_back_when_it_is_gone_changed_or_another_s() -> None:
    sb = Sandbox()
    first = await sb.made()
    restarted = DraftCopies(sb.api, sb.accounts)
    other = await restarted.make(MINE, OTHER, version(), first.workflow_id)
    assert isinstance(other, CopyMade) and other.made, "another revision's copy is its own"
    assert other.copy.workflow_id != first.workflow_id
    taken = await restarted.make(MINE, DIGEST, drafted(), other.copy.workflow_id)
    assert isinstance(taken, CopyMade) and taken.made, "never a copy another digest holds"
    sb.n8n.workflows[first.workflow_id]["nodes"][0]["parameters"] = {"changed": "in n8n"}
    third = DraftCopies(sb.api, sb.accounts)
    changed = await third.make(MINE, DIGEST, drafted(), first.workflow_id)
    assert isinstance(changed, CopyMade) and changed.made
    assert changed.copy.workflow_id not in (first.workflow_id, taken.copy.workflow_id)
    sb.restart()
    gone = await DraftCopies(sb.api, sb.accounts).make(MINE, DIGEST, drafted(), first.workflow_id)
    assert isinstance(gone, CopyMade) and gone.made


async def test_a_copy_n8n_did_not_keep_as_sent_is_removed_and_named() -> None:
    sb = Sandbox()

    def changes_a_block(document: dict[str, Any]) -> dict[str, Any]:
        for n in document["nodes"]:
            if n["name"] == "Is it new":
                n["parameters"] = {"added by n8n": True}
        return document

    sb.n8n.keeps = changes_a_block
    refused = await sb.drafts.make(MINE, DIGEST, drafted())
    assert refused == DraftRefused(
        (f"{NOT_KEPT[:-1]}: it changed the block “Is it new”.",),
    )
    assert sb.n8n.workflows == {}
    assert await sb.drafts.read(MINE, DIGEST) is None
    sb.n8n.keeps = lambda document: document
    assert (await sb.made()).workflow_id in sb.n8n.workflows


async def test_a_copy_n8n_changed_the_settings_of_is_refused_too() -> None:
    sb = Sandbox()
    sb.n8n.keeps = lambda document: {**document, "settings": {"executionOrder": "v0"}}
    refused = await sb.drafts.make(MINE, DIGEST, drafted())
    assert refused == DraftRefused((f"{NOT_KEPT[:-1]}: it changed its settings.",))
    assert sb.n8n.workflows == {}


async def test_a_draft_n8n_refuses_comes_back_with_n8ns_words_and_leaves_nothing() -> None:
    fake = FakeN8n()
    words = "request/body/nodes/0 must have required property 'type'"

    def refuses(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", "/api/v1/workflows"):
            fake.calls.append("refused")
            return httpx.Response(400, json={"message": words})
        return fake.handle(request)

    sb = Sandbox(httpx.AsyncClient(transport=httpx.MockTransport(refuses), base_url="http://n8n"))
    sb.n8n = fake
    assert await sb.drafts.make(MINE, DIGEST, drafted()) == DraftRefused((words,))
    assert fake.calls.count("refused") == 1
    assert fake.workflows == {}


# Reading, removing and moving a copy


async def test_a_copy_is_read_back_as_the_sandbox_holds_it_now() -> None:
    sb = Sandbox()
    copy = await sb.made()
    sb.n8n.save_draft(copy.workflow_id, lambda w: w["nodes"][3].update(notes="changed by Alice"))
    held = await sb.drafts.read(MINE, DIGEST)
    assert held is not None
    assert held.copy == copy
    assert held.version_id == sb.n8n.workflows[copy.workflow_id]["versionId"]
    assert held.document["nodes"][3]["notes"] == "changed by Alice"
    assert set(held.document) == {"name", "nodes", "connections", "settings"}
    assert await sb.drafts.read(MINE, OTHER) is None


async def test_a_copy_is_removed_even_when_someone_published_it() -> None:
    sb = Sandbox()
    copy = await sb.made()
    stored = sb.n8n.workflows[copy.workflow_id]
    stored.update(active=True, activeVersionId=stored["versionId"])
    await sb.drafts.remove(MINE, DIGEST)
    assert copy.workflow_id not in sb.n8n.workflows
    assert copy.workflow_id in sb.n8n.archived
    assert await sb.drafts.read(MINE, DIGEST) is None
    await sb.drafts.remove(MINE, DIGEST)
    assert (await sb.made()).workflow_id != copy.workflow_id


async def test_the_copy_the_builder_kept_is_read_and_removed_by_its_id_after_a_restart() -> None:
    sb = Sandbox()
    copy = await sb.made()
    sb.n8n.save_draft(copy.workflow_id, lambda w: w["nodes"][3].update(notes="changed by Alice"))
    restarted = DraftCopies(sb.api, sb.accounts)
    assert await restarted.read(MINE, DIGEST) is None, "it knows no copy"
    held = await restarted.read(MINE, DIGEST, copy.workflow_id)
    assert held is not None and held.copy == copy
    assert held.document["nodes"][3]["notes"] == "changed by Alice"
    await restarted.remove(MINE, DIGEST, copy.workflow_id)
    assert copy.workflow_id not in sb.n8n.workflows
    assert await restarted.read(MINE, DIGEST, copy.workflow_id) is None
    await restarted.remove(MINE, DIGEST, copy.workflow_id)


# A copy a person edited becomes the next revision's


READ_BACK = {**drafted(), "name": "Release check, read back"}
NEXT = workflow_digest(READ_BACK)


async def test_the_copy_a_person_edited_becomes_the_next_revisions_changed_in_place() -> None:
    sb = Sandbox()
    copy = await sb.made()
    assert isinstance(await sb.accounts.ensure(ALICE), SandboxAccount)
    assert await sb.drafts.move(MINE, DIGEST, ALICE) is not None
    sb.n8n.save_draft(copy.workflow_id, lambda w: w["nodes"][3].update(notes="moved by Alice"))

    adopted = await sb.drafts.make(MINE, NEXT, READ_BACK, copy.workflow_id, adopt=True)

    assert adopted == CopyMade(DraftCopy(MINE, NEXT, copy.workflow_id, ALICE), made=False)
    stored = sb.n8n.workflows[copy.workflow_id]
    assert sandbox_digest(stored) == sandbox_digest(READ_BACK)
    assert "notes" not in stored["nodes"][3]
    assert sb.asked("POST /api/v1/workflows") == 1, "one copy for the drafted workflow"
    assert await sb.drafts.read(MINE, DIGEST) is None
    held = await sb.drafts.read(MINE, NEXT)
    assert held is not None and held.copy.workflow_id == copy.workflow_id
    assert await sb.drafts.make(MINE, NEXT, READ_BACK) == adopted


async def test_a_copy_already_as_the_revision_is_adopted_without_a_write() -> None:
    sb = Sandbox()
    copy = await sb.made()
    restarted = DraftCopies(sb.api, sb.accounts)
    again = await restarted.make(MINE, DIGEST, drafted(), copy.workflow_id, adopt=True)
    assert again == CopyMade(copy, made=False)
    assert sb.asked(f"PUT /api/v1/workflows/{copy.workflow_id}") == 0


async def test_a_copy_gone_before_it_is_adopted_is_made_again() -> None:
    sb = Sandbox()
    copy = await sb.made()
    del sb.n8n.workflows[copy.workflow_id]
    again = await sb.drafts.make(MINE, NEXT, READ_BACK, copy.workflow_id, adopt=True)
    assert isinstance(again, CopyMade) and again.made
    assert again.copy.workflow_id != copy.workflow_id


async def test_a_copy_n8n_won_t_take_the_next_revision_into_is_refused_with_its_words() -> None:
    sb = Sandbox()
    copy = await sb.made()
    sb.n8n.keeps = lambda document: {**document, "connections": {}}
    refused = await sb.drafts.make(MINE, NEXT, READ_BACK, copy.workflow_id, adopt=True)
    assert refused == DraftRefused((f"{NOT_KEPT[:-1]}: it changed its connections.",))
    assert copy.workflow_id in sb.n8n.workflows, "the builder removes the copy it kept"
    assert await sb.drafts.read(MINE, NEXT) is None


async def test_a_copy_moves_into_an_operators_own_space_once() -> None:
    sb = Sandbox()
    copy = await sb.made()
    assert await sb.drafts.move(MINE, DIGEST, ALICE) == NoAccount()
    account = await sb.accounts.ensure(ALICE)
    assert isinstance(account, SandboxAccount)
    moved = await sb.drafts.move(MINE, DIGEST, ALICE)
    assert moved == DraftCopy(MINE, DIGEST, copy.workflow_id, ALICE)
    space = sb.n8n.personal_project(account.n8n_user_id)
    assert sb.n8n.home_of(copy.workflow_id) == space
    assert await sb.drafts.move(MINE, DIGEST, ALICE) == moved
    assert sb.asked(f"PUT /api/v1/workflows/{copy.workflow_id}/transfer") == 1
    held = await sb.drafts.read(MINE, DIGEST)
    assert held is not None and held.copy.person == ALICE
    assert await sb.drafts.move(MINE, OTHER, ALICE) is None


async def test_a_copy_moves_from_one_operators_space_to_anothers() -> None:
    sb = Sandbox()
    copy = await sb.made()
    for person in (ALICE, BOB):
        assert isinstance(await sb.accounts.ensure(person), SandboxAccount)
        assert await sb.drafts.move(MINE, DIGEST, person) == DraftCopy(
            MINE, DIGEST, copy.workflow_id, person
        )
    bob = await sb.accounts.find(BOB)
    assert bob is not None
    assert sb.n8n.home_of(copy.workflow_id) == sb.n8n.personal_project(bob)


# Two owners of one digest


async def test_two_owners_of_one_digest_get_two_copies_and_never_touch_each_other() -> None:
    """Two drafted workflows with the same plan and settings share a digest. Each gets its own
    copy, and one's Edit, Done, move back and removal leave the other's copy as it was."""
    sb = Sandbox()
    mine = await sb.made()
    made = await sb.drafts.make(THEIRS, DIGEST, drafted())
    assert isinstance(made, CopyMade) and made.made
    theirs = made.copy
    assert theirs == DraftCopy(THEIRS, DIGEST, theirs.workflow_id)
    assert mine.workflow_id != theirs.workflow_id
    assert sb.asked("POST /api/v1/workflows") == 2
    before = json.dumps(sb.n8n.workflows[theirs.workflow_id], sort_keys=True)

    account = await sb.accounts.ensure(ALICE)
    assert isinstance(account, SandboxAccount)
    assert await sb.drafts.move(MINE, DIGEST, ALICE, theirs.workflow_id) is None
    assert await sb.drafts.move(MINE, DIGEST, ALICE) == replace(mine, person=ALICE)
    sb.n8n.save_draft(mine.workflow_id, lambda w: w["nodes"][3].update(notes="Alice's edit"))
    adopted = await sb.drafts.make(MINE, NEXT, READ_BACK, mine.workflow_id, adopt=True)
    assert adopted == CopyMade(DraftCopy(MINE, NEXT, mine.workflow_id, ALICE), made=False)
    assert await sb.drafts.give_back(MINE, NEXT, theirs.workflow_id) is False
    assert await sb.drafts.give_back(MINE, NEXT, mine.workflow_id) is True
    assert sb.n8n.home_of(mine.workflow_id) == OWNER_PROJECT
    await sb.drafts.remove(MINE, NEXT)

    assert mine.workflow_id not in sb.n8n.workflows
    assert json.dumps(sb.n8n.workflows[theirs.workflow_id], sort_keys=True) == before
    held = await sb.drafts.read(THEIRS, DIGEST)
    assert held is not None and held.copy == theirs
    assert sb.asked(f"PUT /api/v1/workflows/{theirs.workflow_id}") == 0
    assert sb.asked(f"PUT /api/v1/workflows/{theirs.workflow_id}/transfer") == 0


async def test_an_owner_never_reads_adopts_returns_or_removes_anothers_copy_by_its_id() -> None:
    sb = Sandbox()
    mine = await sb.made()
    made = await sb.drafts.make(THEIRS, DIGEST, drafted())
    assert isinstance(made, CopyMade)
    theirs = made.copy.workflow_id

    assert await sb.drafts.read(MINE, DIGEST, theirs) is None
    assert await sb.drafts.give_back(MINE, DIGEST, theirs) is False
    await sb.drafts.remove(MINE, DIGEST, theirs)
    assert theirs in sb.n8n.workflows
    taken = await sb.drafts.make(MINE, NEXT, READ_BACK, theirs, adopt=True)
    assert isinstance(taken, CopyMade) and taken.made, "a copy of its own, never theirs"
    assert taken.copy.workflow_id not in (mine.workflow_id, theirs)
    assert sandbox_digest(sb.n8n.workflows[theirs]) == sandbox_digest(drafted())
    held = await sb.drafts.read(THEIRS, DIGEST)
    assert held is not None and held.copy.workflow_id == theirs


async def test_after_the_gateway_restarts_each_owner_takes_back_its_own_copy() -> None:
    sb = Sandbox()
    mine = await sb.made()
    made = await sb.drafts.make(THEIRS, DIGEST, drafted())
    assert isinstance(made, CopyMade)
    theirs = made.copy

    restarted = DraftCopies(sb.api, sb.accounts)
    again = await restarted.make(MINE, DIGEST, drafted(), mine.workflow_id)
    assert again == CopyMade(mine, made=False)
    also = await restarted.make(THEIRS, DIGEST, drafted(), theirs.workflow_id)
    assert also == CopyMade(theirs, made=False)
    assert sb.asked("POST /api/v1/workflows") == 2
    for owner, copy in ((MINE, mine), (THEIRS, theirs)):
        held = await restarted.read(owner, DIGEST)
        assert held is not None and held.copy == copy
    wrong = await restarted.make(MINE, DIGEST, drafted(), theirs.workflow_id, adopt=True)
    assert wrong == CopyMade(mine, made=False), "theirs is known now, so never taken over"


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("drafted", ""),
        ("drafted", "a/b"),
        ("drafted", "a:b"),
        ("drafted", "a%2F"),
        ("drafted", "a?b"),
        ("drafted", "x" * 65),
        ("", "dw_1"),
        ("Drafted", "dw_1"),
        ("k" * 17, "dw_1"),
    ],
)
def test_an_owner_key_holds_only_a_kind_and_an_id(kind: str, key: str) -> None:
    with pytest.raises(ValueError, match="owner key"):
        copy_owner(kind, key)


def test_an_owner_key_names_its_kind_and_id() -> None:
    assert copy_owner("change", "ch_01JZ-x") == "change:ch_01JZ-x"


# Operators' accounts


async def test_an_account_is_made_once_and_gives_a_link_while_it_waits_for_its_password() -> None:
    sb = Sandbox()
    first = await sb.accounts.ensure(ALICE)
    assert isinstance(first, SandboxAccount)
    assert first.set_password_url is not None
    assert first.set_password_url not in repr(first)
    again = await sb.accounts.ensure(ALICE)
    assert isinstance(again, SandboxAccount)
    assert again.n8n_user_id == first.n8n_user_id
    assert again.set_password_url is not None
    assert list(sb.n8n.users) == [first.n8n_user_id]
    sb.n8n.accept(first.n8n_user_id)
    ready = await sb.accounts.ensure(ALICE)
    assert ready == SandboxAccount(ALICE, first.n8n_user_id, None)
    assert sb.asked("POST /api/v1/users") == 2


async def test_an_account_is_made_again_after_the_sandbox_restarts() -> None:
    sb = Sandbox()
    first = await sb.accounts.ensure(ALICE)
    assert isinstance(first, SandboxAccount)
    sb.n8n.accept(first.n8n_user_id)
    sb.restart()
    again = await sb.accounts.ensure(ALICE)
    assert isinstance(again, SandboxAccount)
    assert again.set_password_url is not None
    assert [u["email"] for u in sb.n8n.users.values()] == [ALICE]


async def test_after_the_gateway_restarts_it_finds_each_account_by_its_email() -> None:
    sb = Sandbox()
    first = await sb.accounts.ensure(ALICE)
    assert isinstance(first, SandboxAccount)
    sb.n8n.accept(first.n8n_user_id)
    restarted = SandboxAccounts(sb.api, OWNER_EMAIL)
    assert await restarted.ensure(ALICE) == SandboxAccount(ALICE, first.n8n_user_id, None)
    assert await restarted.find(ALICE.upper()) == first.n8n_user_id
    assert sb.asked("POST /api/v1/users") == 1


async def test_the_owners_email_never_gets_an_account_or_loses_one() -> None:
    sb = Sandbox()
    assert await sb.accounts.ensure(OWNER_EMAIL) == NotMade()
    assert await sb.accounts.find(OWNER_EMAIL) is None
    assert await sb.accounts.end(OWNER_EMAIL) is False
    assert sb.n8n.users == {}
    assert not any(c.startswith("DELETE /api/v1/users") for c in sb.n8n.calls)


@pytest.mark.parametrize("email", ["a/../workflows@x.example", "a?b@x.example", "a%2F@x.example"])
async def test_an_email_that_could_reach_another_n8n_route_is_refused(email: str) -> None:
    sb = Sandbox()
    assert await sb.accounts.ensure(email) == NotMade()
    assert await sb.accounts.find(email) is None
    assert await sb.accounts.end(email) is False
    assert not any("/users" in c for c in sb.n8n.calls)


async def test_ending_an_account_moves_its_copies_to_the_gateways_own_space() -> None:
    sb = Sandbox()
    account = await sb.accounts.ensure(ALICE)
    assert isinstance(account, SandboxAccount)
    copy = await sb.made()
    assert await sb.drafts.move(MINE, DIGEST, ALICE) is not None
    assert await sb.accounts.end(ALICE) is True
    sb.drafts.returned(ALICE)
    assert sb.n8n.deleted_users == [(account.n8n_user_id, OWNER_PROJECT)]
    assert sb.n8n.home_of(copy.workflow_id) == OWNER_PROJECT
    held = await sb.drafts.read(MINE, DIGEST)
    assert held is not None and held.copy.person is None
    assert await sb.accounts.end(ALICE) is False
    assert await sb.drafts.move(MINE, DIGEST, ALICE) == NoAccount()


async def test_no_link_is_ever_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    sb = Sandbox()
    account = await sb.accounts.ensure(ALICE)
    assert isinstance(account, SandboxAccount) and account.set_password_url is not None
    await sb.accounts.end(ALICE)
    assert account.set_password_url not in caplog.text
