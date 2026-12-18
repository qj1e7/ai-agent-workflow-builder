"""ADR 0065, amended 18 Dec 2026: a repository that moved on GitHub stays in Needs you with one
action. "Use react/react" makes a new version that differs from the one in use only in the
repository's name, and it goes live only through Deploy to live, with approval as usual."""

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb

from platform_api.builder.deploys import Passed
from platform_api.builder.repository_renames import (
    CHANGE_OPEN_FIRST,
    NOTHING_MOVED,
    moved_again,
    renamed,
)
from platform_api.orchestration import RepositoryPin, Verdict
from platform_api.shared import ApprovalId, Digest
from tests.conftest import PostgresUrls
from tests.support import BOB
from tests.test_builder_lifecycle import VALUES
from tests.test_changes import ChangeLab, c, lab, v
from tests.test_n8n_lifecycle import version_row
from tests.test_repository_pins import Ids

pytestmark = pytest.mark.anyio

__all__ = ["c", "lab", "v"]

REPO = VALUES["GitHub repository"]
NEW = "langchain-ai/langgraph-next"


def moved(postgres: PostgresUrls, use_case_id: str, to: str = NEW) -> None:
    """A run read the approved repository by its id and found it under a new name."""
    with psycopg.connect(postgres.owner) as conn:
        conn.execute(
            "UPDATE builder.deploys SET repositories = %s WHERE use_case_id = %s",
            (Jsonb({REPO.casefold(): {"id": 677277, "moved_to": to}}), use_case_id),
        )


def differences(before: Any, after: Any, at: str = "") -> Iterator[tuple[str, Any, Any]]:
    """Each place two JSON documents differ, with the value on each side."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            yield from differences(before.get(key), after.get(key), f"{at}/{key}")
    elif isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for i, (b, a) in enumerate(zip(before, after, strict=True)):
            yield from differences(b, a, f"{at}/{i}")
    elif before != after:
        yield at, before, after


async def rename(c: ChangeLab, use_case_id: str, user: str = "alice") -> Any:
    return await c.call(user, "POST", f"/api/v1/use-cases/{use_case_id}/repository-renames")


async def use_case(c: ChangeLab, use_case_id: str) -> dict[str, Any]:
    r = await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_use_the_new_name_makes_a_version_that_differs_only_in_the_name(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, workflow_id = await c.live()
    live = c.v.n8n.workflows[workflow_id]["activeVersionId"]
    moved(postgres, use_case_id)
    page = await use_case(c, use_case_id)
    assert page["repository_moves"] == [{"repository": REPO.casefold(), "moved_to": NEW}]
    assert page["renaming"] is None

    opened = await rename(c, use_case_id)
    assert opened.status_code == 200, opened.text
    change = opened.json()
    assert change["renames"] == [{"repository": REPO.casefold(), "moved_to": NEW}]
    assert change["editor_url"] is None, "it needs no sandbox copy"
    assert change["changes"][0] == f"Reads {NEW}, the new name of {REPO.casefold()} on GitHub."
    assert (await rename(c, use_case_id)).json()["change_id"] == change["change_id"]
    names = [{"repository": REPO.casefold(), "moved_to": NEW}]
    assert (await use_case(c, use_case_id))["renaming"] == {
        "change_id": change["change_id"],
        "renames": names,
        "stage": "to_deploy",
        "moved_again": False,
    }

    in_use = (await version_row(c.v.own, use_case_id, 1))["document"]
    with psycopg.connect(postgres.owner) as conn:
        row = conn.execute(
            "SELECT document FROM builder.changes WHERE change_id = %s", (change["change_id"],)
        ).fetchone()
    assert row is not None
    candidate = row[0]
    assert [(at, was, now) for at, was, now in differences(in_use, candidate)] == [
        (at, REPO, NEW) for at, _, _ in differences(in_use, candidate)
    ], "only the repository's name differs"
    assert list(differences(in_use, candidate)), "and it does differ there"
    assert c.v.n8n.workflows[workflow_id]["activeVersionId"] == live, "nothing went live yet"

    sent = await c.deploy(change)
    assert sent["state"] == "sent", "Deploy to live asks an Approver, as for any change"
    assert (await use_case(c, use_case_id))["renaming"]["stage"] == "waiting"
    approval = ApprovalId((await c.deploy_of(change["change_id"])).approval_id)
    state = await c.approvals.get(approval)
    assert state is not None
    decided = await c.approvals.decide(
        approval, BOB, Verdict.APPROVE, Digest(state.request.digest), None
    )
    assert getattr(decided, "status", None) is not None, decided
    c.trials.answer = Passed()
    await c.work()

    after = await c.change(change["change_id"])
    assert (after["state"], after["live_version"]) == ("live", 2)
    listed = await c.call("alice", "GET", f"/api/v1/use-cases/{use_case_id}/versions")
    second = next(x for x in listed.json()["versions"] if x["version"] == 2)
    assert second["made"] == "repository_renamed"
    page = await use_case(c, use_case_id)
    assert (page["repository_moves"], page["renaming"]) == ([], None), "the row clears"


async def test_only_an_operator_may_and_only_for_a_repository_that_moved(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await c.live()
    nothing = await rename(c, use_case_id)
    assert (nothing.status_code, nothing.json()["detail"]) == (409, NOTHING_MOVED)

    moved(postgres, use_case_id)
    assert (await rename(c, use_case_id, user="bob")).status_code == 403


async def test_another_change_open_is_said_and_left_alone(c: ChangeLab, postgres: PostgresUrls):
    use_case_id, _ = await c.live()
    open_one = await c.open(use_case_id)
    moved(postgres, use_case_id)

    refused = await rename(c, use_case_id)

    assert (refused.status_code, refused.json()["detail"]) == (409, CHANGE_OPEN_FIRST)
    assert (await c.change(open_one["change_id"]))["state"] == "open"


async def test_opened_in_n8n_it_is_a_change_like_any_other(c: ChangeLab, postgres: PostgresUrls):
    use_case_id, _ = await c.live()
    moved(postgres, use_case_id)
    first = (await rename(c, use_case_id)).json()

    opened = await c.open(use_case_id)

    assert (opened["change_id"], opened["renames"]) == (first["change_id"], [])


async def approve(c: ChangeLab, change_id: str) -> None:
    approval = ApprovalId((await c.deploy_of(change_id)).approval_id)
    state = await c.approvals.get(approval)
    assert state is not None
    decided = await c.approvals.decide(
        approval, BOB, Verdict.APPROVE, Digest(state.request.digest), None
    )
    assert getattr(decided, "status", None) is not None, decided
    c.trials.answer = Passed()
    await c.work()


async def test_a_name_that_moved_again_is_refused_before_anyone_approves_it(
    c: ChangeLab, postgres: PostgresUrls
):
    """The review of #622: a rename made for langgraph-next is never sent once the record says
    the repository moved on, since someone else may hold langgraph-next now."""
    use_case_id, _ = await c.live()
    moved(postgres, use_case_id)
    change = (await rename(c, use_case_id)).json()
    moved(postgres, use_case_id, to="someone/else")
    words = moved_again(REPO.casefold())
    page = await use_case(c, use_case_id)
    assert page["renaming"]["moved_again"] is True, "the row says it, from the change's own names"
    assert page["renaming"]["renames"] == [{"repository": REPO.casefold(), "moved_to": NEW}]

    again = await rename(c, use_case_id)
    assert (again.status_code, again.json()["detail"]) == (409, words)
    pressed = await c.press(change)
    assert (pressed.status_code, pressed.json()["detail"]) == (409, words)
    assert (await c.change(change["change_id"]))["state"] != "sent"


async def test_the_new_name_must_lead_to_the_repository_approved_or_nothing_is_read(
    c: ChangeLab, postgres: PostgresUrls
):
    """At the press the worker pins the id the new name leads to. One that isn't the id approved
    for the old name is pinned as no repository, so a run reads nothing from it."""
    use_case_id, _ = await c.live()
    moved(postgres, use_case_id)
    change = (await rename(c, use_case_id)).json()
    ids = Ids(now={NEW: RepositoryPin(4242)})
    c.deploys._repository_ids = ids  # pyright: ignore[reportPrivateUsage]

    await c.deploy(change)
    await approve(c, change["change_id"])

    deploy = await c.deploy_of(change["change_id"])
    assert deploy.repositories == {NEW: RepositoryPin(None)}, "someone else's repository"


async def test_the_new_name_that_leads_to_the_approved_repository_is_pinned_to_it(
    c: ChangeLab, postgres: PostgresUrls
):
    use_case_id, _ = await c.live()
    moved(postgres, use_case_id)
    change = (await rename(c, use_case_id)).json()
    c.deploys._repository_ids = Ids(now={NEW: RepositoryPin(677277)})  # pyright: ignore[reportPrivateUsage]

    await c.deploy(change)
    await approve(c, change["change_id"])

    assert (await c.deploy_of(change["change_id"])).repositories == {NEW: RepositoryPin(677277)}


def test_only_a_block_that_reads_the_repository_gets_the_new_name():
    """The review of #622: a write's text that happens to be the name stays as it was."""
    document = {
        "nodes": [
            {"name": "Read", "parameters": {"place": "facebook/react"}},
            {"name": "Ticket", "parameters": {"summary": "facebook/react"}},
        ]
    }

    after = renamed(document, {"facebook/react": "react/react"}, frozenset({"Read"}))

    assert [n["parameters"] for n in after["nodes"]] == [
        {"place": "react/react"},
        {"summary": "facebook/react"},
    ]
