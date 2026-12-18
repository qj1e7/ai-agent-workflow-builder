"""A Google service account added on Settings, Systems for Google Sheets (ADR 0078, section 2): what
the form asks, what n8n is given and what it never is, that the private key shows nowhere, and that
another account pauses the workflows that use it. The key is made up as the tests run. No test
reaches Google: scripts/google-sheets-key.sh runs the block itself against a stand-in."""

import logging
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest

from platform_api.builder.deploys import Described, SystemPlace, moved_places, place_json
from platform_api.builder.sweep import Drifted, what_moved
from platform_api.db import json as jsonb
from platform_api.orchestration import attach_keys
from platform_api.orchestration.google_key import (
    NOT_A_KEY,
    NOT_A_SERVICE_ACCOUNT,
    THE_WHOLE_FILE,
)
from platform_api.orchestration.system_catalogue import CATALOGUE, Form, System, form_of
from platform_api.wiring import SystemsHeld
from tests.google_account import EMAIL, body_of, key_file, made_up_key
from tests.test_n8n_lifecycle import made
from tests.test_n8n_versions import Versions, lab
from tests.test_sweep_takes_off import moving, sweep_of
from tests.test_system_keys import Lab, sk

__all__ = ["lab", "moving", "sk"]

pytestmark = pytest.mark.anyio

SHEETS_HOST = "https://sheets.googleapis.com"
ANOTHER = "another@made-up-project.iam.gserviceaccount.com"


def fields(key: str | None = None, email: str = EMAIL) -> dict[str, Any]:
    return {"email": email, "privateKey": made_up_key() if key is None else key}


def in_n8n(sk: Lab) -> dict[str, Any]:
    [key] = [k for k in sk.n8n.credentials.values() if k["type"] == "googleApi"]
    return key


def none_of_the_key(text: str, key: str) -> None:
    for line in body_of(key):
        assert line not in text


async def held(sk: Lab) -> Mapping[str, SystemPlace]:
    return await SystemsHeld(sk.systems, {}).held()


async def test_the_form_asks_for_the_account_s_email_and_key_alone_and_says_what_to_know(sk: Lab):
    form = (await sk.call("bob", "GET", "/api/v1/settings/systems/sheets/form")).json()

    assert [(f["name"], f["label"], f["kind"], f["required"]) for f in form["fields"]] == [
        ("email", "Service account email", "text", True),
        ("privateKey", "Private key", "secret", True),
    ]
    assert form["notes"] == [
        "Make a service account for this alone. Give it no roles and no domain-wide delegation. "
        "Its key has no end date, and can do all the account can.",
        "Share only the sheets workflows need with its email. Viewer lets them read a sheet, and "
        "Editor lets them change it.",
        "Workflows can use any sheet shared with this account, for anyone who builds them.",
        "The test only signs in. It opens no sheet.",
        "Tested against a stand-in, not yet a real Google account.",
    ]


async def test_a_new_n8n_that_renames_a_field_the_form_asks_for_draws_no_form(sk: Lab):
    types = {t["name"]: t for t in sk.n8n.credential_types}
    google = types["googleApi"]
    renamed = [p for p in google["properties"] if p["name"] != "privateKey"]

    assert form_of(CATALOGUE["sheets"], types) is not None
    assert (
        form_of(CATALOGUE["sheets"], {**types, "googleApi": {**google, "properties": renamed}})
        is None
    )


async def test_the_key_goes_to_n8n_held_to_sheets_acting_as_the_account_and_shut_to_http_request(
    sk: Lab,
):
    added = await sk.put("sheets", fields())

    assert (added.status_code, added.json().get("test")) == (200, "passed"), added.text
    assert in_n8n(sk)["data"] == {
        "email": EMAIL,
        "privateKey": made_up_key(),
        "inpersonate": False,
        "httpNode": False,
        "allowedHttpRequestDomains": "domains",
        "allowedDomains": "sheets.googleapis.com",
    }
    row = await sk.row("sheets")
    assert row is not None
    assert (row["address"], row["account"], row["state"]) == (SHEETS_HOST, EMAIL, "working")
    assert await sk.history() == [
        ("alice", f"Google Sheets was added at {SHEETS_HOST}, as {EMAIL}.")
    ]


async def test_a_key_made_anew_by_the_sweep_is_set_the_same_way(sk: Lab):
    """A key changed in n8n to act as somebody is put right at the next sweep."""
    await sk.put("sheets", fields())
    key = in_n8n(sk)
    made_first = dict(key["data"])
    key["data"] |= {"inpersonate": True, "delegatedEmail": "director@example.test"}
    key["updatedAt"] = "2036-01-01T00:00:00.000Z"

    await sk.keys.sweep()

    assert in_n8n(sk)["data"] == made_first


@pytest.mark.parametrize(
    "named",
    [
        {"inpersonate": True},
        {"delegatedEmail": "director@example.test"},
        {"httpNode": True},
        {"scopes": "https://www.googleapis.com/auth/drive"},
        {"region": "global"},
        {"allowedDomains": "*"},
        {"allowedHttpRequestDomains": "all"},
    ],
    ids=lambda named: next(iter(named)),
)
async def test_a_request_that_names_what_the_platform_sets_is_refused(
    sk: Lab, named: dict[str, Any]
):
    refused = await sk.put("sheets", {**fields(), **named})

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == (
        "The form for Google Sheets doesn’t ask for a field you sent."
    )
    assert sk.creates() == []
    assert await sk.row("sheets") is None


@pytest.mark.parametrize(
    ("pasted", "said"),
    [
        (fields(key_file(made_up_key())), THE_WHOLE_FILE),
        (fields(made_up_key()[:-60]), NOT_A_KEY),
        (fields(email=key_file(made_up_key())), NOT_A_SERVICE_ACCOUNT),
        (fields(email="someone@example.test"), NOT_A_SERVICE_ACCOUNT),
    ],
    ids=["the-whole-file", "a-cut-key", "the-file-as-the-email", "a-person-s-email"],
)
async def test_a_wrong_paste_is_refused_in_words_before_n8n_sees_it(
    sk: Lab, pasted: dict[str, Any], said: str, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)

    refused = await sk.put("sheets", pasted)

    assert (refused.status_code, refused.json()["detail"]) == (422, said)
    assert sk.creates() == []
    none_of_the_key(refused.text + caplog.text, made_up_key())


async def test_the_key_shows_in_no_answer_log_row_or_history(
    sk: Lab, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    key = made_up_key()

    added = await sk.put("sheets", fields(key))
    checked = await sk.call("alice", "POST", "/api/v1/settings/systems/sheets/check")
    await sk.keys.sweep()
    listed = await sk.call("bob", "GET", "/api/v1/settings/systems")
    async with sk.db.connection("orchestration") as conn:
        row = await (await conn.execute("SELECT * FROM orchestration.system_keys")).fetchone()

    assert row is not None
    seen = [added.text, checked.text, listed.text, str(dict(row)), str(await sk.history())]
    none_of_the_key("\n".join([*seen, caplog.text]), key)


@pytest.mark.parametrize(
    "repeated",
    [
        made_up_key(),
        made_up_key().replace("\n", "\\n"),
        made_up_key().replace("\n", " "),
        body_of(made_up_key())[4],
    ],
    ids=["as-it-is", "with-backslash-n", "on-one-line", "one-line-of-it"],
)
async def test_n8n_s_words_about_a_failed_test_come_without_the_key(
    sk: Lab, repeated: str, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    sk.n8n.test_answer = lambda data: ("Error", f"Private key validation failed: {repeated}")

    refused = await sk.put("sheets", fields())

    assert refused.status_code == 422
    assert refused.json()["detail"].startswith(
        "Google Sheets didn’t accept it. n8n said: Private key validation failed"
    )
    none_of_the_key(refused.text + caplog.text, made_up_key())


async def test_a_body_of_the_wrong_shape_is_refused_without_what_it_held(sk: Lab):
    key = made_up_key()
    refused = await sk.call(
        "alice", "PUT", "/api/v1/settings/systems/sheets", {"fields": {"privateKey": [key]}}
    )

    assert refused.status_code == 422
    none_of_the_key(refused.text, key)


async def test_a_key_pasted_as_a_field_s_name_never_comes_back(
    sk: Lab, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.DEBUG)
    key = made_up_key()
    path = "/api/v1/settings/systems/sheets"

    named = await sk.put("sheets", {**fields(), key: "x"})
    of_the_wrong_kind = await sk.call("alice", "PUT", path, {"fields": {key: ["x"]}})
    beside_the_fields = await sk.call("alice", "PUT", path, {"fields": {}, key: "x"})

    refused = [named, of_the_wrong_kind, beside_the_fields]
    assert [r.status_code for r in refused] == [422, 422, 422]
    assert of_the_wrong_kind.json()["detail"][0]["loc"] == ["body", "fields"]
    none_of_the_key("\n".join([*(r.text for r in refused), caplog.text]), key)
    assert sk.creates() == []


async def test_a_body_without_its_fields_is_told_they_are_missing(sk: Lab):
    refused = await sk.call("alice", "PUT", "/api/v1/settings/systems/sheets", {})

    assert refused.json()["detail"] == [
        {"type": "missing", "loc": ["body", "fields"], "msg": "This field is missing."}
    ]


async def test_another_account_pauses_what_uses_it_and_a_new_key_of_the_same_one_does_not(sk: Lab):
    await sk.put("sheets", fields())
    place = (await held(sk))["Google Sheets"]
    assert (place.address, place.account) == (SHEETS_HOST, EMAIL)
    deployed = Described((place,), ())

    await sk.put("sheets", fields(made_up_key(1), EMAIL.upper()))
    assert moved_places(deployed, await held(sk)) == []

    await sk.put("sheets", fields(email=ANOTHER))
    [(was, now)] = moved_places(deployed, await held(sk))
    assert (was.account, now.account) == (EMAIL, ANOTHER)


def reads_a_sheet(operation: str) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "name": "Use the sheet",
                "type": "n8n-nodes-base.googleSheets",
                "typeVersion": 4.7,
                "position": [0, 0],
                "parameters": {"operation": operation},
            }
        ],
        "connections": {},
    }


@pytest.mark.parametrize("operation", ["read", "append"])
async def test_the_deploy_record_names_the_account_whatever_the_block_does_and_a_new_one_pauses_it(
    sk: Lab, moving: tuple[Versions, dict[str, SystemPlace]], operation: str
):
    """A step that adds rows is one the platform can't describe, so only its key says it goes to
    Google Sheets."""
    v, places = moving
    await sk.put("sheets", fields())
    places["Google Sheets"] = (await held(sk))["Google Sheets"]
    document = attach_keys(reads_a_sheet(operation), await sk.keys.made())

    described = await v.own.planner.deploys._describe(document)  # pyright: ignore[reportPrivateUsage]

    assert described.systems == (places["Google Sheets"],)
    use_case_id, workflow_id = await made(v.own, on=True)
    async with v.own.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET systems = systems || %s WHERE systems IS NOT NULL",
            (jsonb([place_json(place) for place in described.systems]),),
        )
    assert await sweep_of(v.builder.sweep).sweep() == []

    places["Google Sheets"] = replace(places["Google Sheets"], account=ANOTHER)

    assert await sweep_of(v.builder.sweep).sweep() == [
        Drifted(use_case_id, (what_moved(["Google Sheets"]),))
    ]
    assert v.n8n.workflows[workflow_id]["activeVersionId"] is None


@pytest.mark.parametrize(
    "system",
    [s for s in CATALOGUE.values() if isinstance(s.setup, Form) and s.blocks],
    ids=lambda s: s.id,
)
async def test_the_deploy_record_names_every_system_whose_key_a_step_carries(
    moving: tuple[Versions, dict[str, SystemPlace]], system: System
):
    """The step does what the class file doesn't know, so the report names no system for it. Its
    key still does, so a changed account of any system pauses the workflow (ADR 0078)."""
    v, places = moving
    assert isinstance(system.setup, Form)
    places[system.said] = SystemPlace(system.said, "https://made-up.example.test", "ops")
    carries = {system.setup.kind: {"id": "wab-s-made-up", "name": system.name}}
    step = {
        "name": "Use it",
        "type": system.blocks[0],
        "typeVersion": 1,
        "position": [0, 0],
        "parameters": {"operation": "made-up-operation"},
        "credentials": carries,
    }

    described = await v.own.planner.deploys._describe(  # pyright: ignore[reportPrivateUsage]
        {"nodes": [step], "connections": {}}
    )

    assert described.systems == (places[system.said],)


async def test_a_drafted_sheets_block_is_switched_to_the_service_account(sk: Lab):
    await sk.put("sheets", fields())
    drafted = reads_a_sheet("read")
    drafted["nodes"][0]["parameters"]["authentication"] = "oAuth2"
    drafted["nodes"][0]["credentials"] = {"googleSheetsOAuth2Api": {"id": "x", "name": "Mine"}}

    for document in (drafted, reads_a_sheet("read")):
        [block] = attach_keys(document, await sk.keys.made())["nodes"]

        assert block["parameters"]["authentication"] == "serviceAccount"
        assert list(block["credentials"]) == ["googleApi"]
