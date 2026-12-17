"""P2. No real key is in the sandbox n8n. A draft's copy goes there with every credential taken
off its blocks, a copy for practice systems names only mock keys, the only credential the platform
makes there is a mock key with made-up values, nobody can add one by hand through its editor, and
a block that holds something shaped like a key stops the version before the platform keeps it. In
production the sandbox n8n and the simulation n8n are one n8n; the test harness keeps them apart
as `sandbox` and `simulation_n8n`."""

import ast
import json
import secrets
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import platform_api
from platform_api.builder.drafted_workflows import KEY_IN_N8N, KEY_PASTED
from platform_api.key_shapes import HIDDEN
from platform_api.orchestration.mock_setup import (
    KEY_IN,
    NO_KEY_FIELDS,
    MockSetup,
    MockSetups,
    keys_left,
    plan_copy,
)
from platform_api.orchestration.sandbox import CopyMade, DraftRefused, sandbox_form
from platform_api.orchestration.sandbox_editor import Refused, read_request
from tests.test_drafted_questions import TOKEN, copy_of, in_a_header, opened
from tests.test_drafted_sandbox import Gatewayed, gatewayed
from tests.test_drafted_workflows import Lab, lab
from tests.test_mock_setup import JIRA as PRACTICE_JIRA
from tests.test_mock_setup import REAL, FakeSimulationN8n, code, http_request, keys, version
from tests.test_mock_setup import node as block
from tests.test_sandbox import DIGEST, MINE, Sandbox, typed_in
from tests.test_sandbox import TYPED as SANDBOX_TYPED

pytestmark = pytest.mark.anyio

__all__ = ["gatewayed", "lab"]

PACKAGE = Path(platform_api.__file__).parent
CATALOGUE = Path(__file__).parents[3] / "contracts" / "n8n" / "catalogue.json"
TYPED = "typed-by-hand-" + secrets.token_hex(8)

MAKES_A_CREDENTIAL = {
    "orchestration/mock_setup.py:MockSetups.copy": "a mock key, in the sandbox n8n",
    "orchestration/n8n_credentials.py:_Held.create_credential": "what its callers below ask for, "
    "under the key lock",
    "orchestration/n8n_credentials.py:PlatformKeys._make": "a real key, in the platform's n8n",
    "orchestration/n8n_credentials.py:PlatformKeys._try": "an Operator's key under test, in the "
    "platform's n8n",
    "orchestration/n8n_credentials.py:PlatformKeys._put": "an Operator's System key, in the "
    "platform's n8n",
    "orchestration/n8n_credentials.py:_Held.replace_lent_token": "a lent token in place of the "
    "one before, in the platform's n8n, for its one caller below",
    "orchestration/n8n_credentials.py:PlatformKeys._lend": "a key with a lent token alone "
    "(ADR 0071), in the platform's n8n",
    "orchestration/n8n_credentials.py:PlatformKeys.plant": "the self-test's key, in the "
    "platform's n8n",
}
"""Every place that asks an n8n to make a credential, or to change one in place, and what it makes
where. Only the first reaches the sandbox: the simulation gateway, which alone talks to the sandbox
n8n, builds MockSetups and never PlatformKeys."""


def credential_refs(document: dict[str, Any]) -> list[str]:
    return [
        ref["id"] for node in document["nodes"] for ref in (node.get("credentials") or {}).values()
    ]


def test_a_draft_s_sandbox_form_takes_every_credential_off_its_blocks():
    drafted = {**version(), "pinData": {"Read releases": [{"json": {"real": "run"}}]}}
    assert credential_refs(drafted), "the draft names the platform's keys"

    form = sandbox_form(drafted)

    assert credential_refs(form) == []
    assert not any(real in json.dumps(form) for real in REAL)


async def test_a_copy_for_practice_systems_names_only_mock_keys_with_made_up_values():
    """Every block runs or is pinned there, HTTP Request and Code included, and none keeps the
    key the version gave it."""
    mocks = keys()
    given = version(http_request(), code())
    assert "staff-header-key" in credential_refs(given)
    planned = plan_copy(given, mocks, {})
    assert isinstance(planned, MockSetup), planned
    assert set(credential_refs(planned.document)) <= {key.id for key in mocks.values()}
    assert not any(real in json.dumps(planned.document) for real in REAL)

    n8n = FakeSimulationN8n()
    await MockSetups(n8n, mocks).copy(given, {})

    assert n8n.keys, "the copy made its mock keys"
    for key_id, (_, _, data, _) in n8n.keys.items():
        assert key_id.startswith("sim-mock-"), key_id
        assert not any(real in json.dumps(data) for real in REAL)


async def test_the_sandbox_holds_no_credential_after_a_draft_and_a_change(gatewayed: Gatewayed):
    lab, sandbox = gatewayed.lab, gatewayed.gateway.sandbox
    view = await lab.answer(await lab.start())
    changed = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/changes",
        {"words": "post on fridays instead", "revision": view["revision"]},
    )
    assert changed.status_code == 202, changed.text
    await lab.drafted.settle()

    assert sandbox.workflows, "the drafts were copied into the sandbox"
    assert sandbox.credentials == {}
    for copy in sandbox.workflows.values():
        assert credential_refs(copy) == []
        assert not any(real in json.dumps(copy) for real in REAL)


def _calls_that_make_a_credential(path: Path) -> Iterator[str]:
    def visit(node: ast.AST, where: list[str]) -> Iterator[str]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                yield from visit(child, [*where, child.name])
                continue
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr
                in ("create_credential", "create_header_credential", "replace_lent_token")
            ):
                yield f"{path.relative_to(PACKAGE).as_posix()}:{'.'.join(where)}"
            yield from visit(child, where)

    yield from visit(ast.parse(path.read_text(encoding="utf-8")), [])


def test_the_only_credential_the_platform_makes_in_the_sandbox_is_a_mock_key():
    found = {
        where
        for path in PACKAGE.rglob("*.py")
        if "migrations" not in path.parts
        for where in _calls_that_make_a_credential(path)
    }
    assert found == set(MAKES_A_CREDENTIAL), "a new place makes a credential: say where it goes"
    gateway = (PACKAGE / "orchestration" / "simulation_gateway.py").read_text(encoding="utf-8")
    assert "MockSetups(" in gateway
    for platform_key in ("PlatformKeys", "SystemKeys", "n8n_keys", "attach_keys", "KeyVault"):
        assert platform_key not in gateway, f"the gateway reaches {platform_key}"


async def test_a_block_shaped_like_it_holds_a_key_stops_the_version_at_done(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id = view["drafted_id"]
    await opened(lab, view)
    in_a_header(copy_of(lab, view)["nodes"])

    done = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")

    assert done.status_code == 409, done.text
    assert done.json()["detail"] == KEY_IN_N8N
    async with lab.db.connection("builder") as conn:
        rows = await (await conn.execute("SELECT * FROM builder.drafted_revisions")).fetchall()
    assert all(TOKEN not in str(dict(row)) for row in rows), "the platform kept nothing of it"


async def test_words_shaped_like_a_key_stop_before_anything_is_drafted(lab: Lab):
    words = f"Draft a workflow that reads GitHub with {TOKEN}"

    answer = await lab.call("alice", "POST", "/api/v1/drafted-workflows", {"words": words})

    assert answer.status_code == 409, answer.text
    assert answer.json()["detail"] == KEY_PASTED
    assert lab.drafter.asked == []


def test_a_key_typed_into_a_block_never_reaches_a_copy_for_practice_systems():
    typed = http_request()
    typed["parameters"] |= {
        "sendHeaders": True,
        "headerParameters": {"parameters": [{"name": "Authorization", "value": f"Basic {TYPED}"}]},
        "jsonBody": json.dumps({"api_key": TYPED}),
    }
    planned = plan_copy(version(typed), keys(), {})
    assert isinstance(planned, MockSetup), planned
    assert TYPED not in json.dumps(planned.document)


async def test_a_key_typed_into_a_block_never_reaches_the_copy_for_editing_in_n8n():
    """Edit in n8n and Build it in the sandbox copy a revision as a simulation does: a value under
    a name for a key is hidden, and one shaped like a key refuses the copy."""
    sb = Sandbox()
    made = await sb.drafts.make(MINE, DIGEST, typed_in())
    assert isinstance(made, CopyMade), made
    assert SANDBOX_TYPED not in json.dumps(sb.n8n.workflows)

    shaped = typed_in()
    shaped["nodes"][-1]["parameters"]["jsCode"] = f'const k = "{TOKEN}";'
    refused = await Sandbox().drafts.make(MINE, DIGEST, shaped)
    assert refused == DraftRefused((KEY_IN.format(block="Run code"),))


NAMED_FOR_A_KEY = ("token", "apiKey", "password", "secret", "authorization")
JIRA = "n8n-nodes-base.jira"


def a_simulations_copy(given: dict[str, Any]) -> dict[str, Any]:
    """With the practice Jira running, so a Jira block keeps its parameters. A block with no
    practice system becomes a stand-in that holds only its answer (W16h A4), which
    `test_a_stand_in_holds_nothing_of_the_block_it_stands_in_for` checks."""
    planned = plan_copy(given, keys(jira=PRACTICE_JIRA), {})
    assert isinstance(planned, MockSetup), planned
    return planned.document


def test_a_stand_in_holds_nothing_of_the_block_it_stands_in_for() -> None:
    """W16h A4: a block practice can't run becomes a Code stand-in that returns its answer. It
    keeps none of the block's parameters, so no key typed into one reaches the sandbox."""
    jira = jira_get("Read the ticket", "WAB-12", **dict.fromkeys(NAMED_FOR_A_KEY, TYPED))
    planned = plan_copy(version(jira), keys(), {})
    assert isinstance(planned, MockSetup), planned

    [stood_in] = [n for n in planned.document["nodes"] if n["name"] == "Read the ticket"]

    assert stood_in["type"] == "n8n-nodes-base.code"
    assert set(stood_in["parameters"]) == {"jsCode"}
    assert TYPED not in json.dumps(stood_in) and "credentials" not in stood_in


def jira_get(name: str, issue_key: str, **more: str) -> dict[str, Any]:
    parameters = {"resource": "issue", "operation": "get", "issueKey": issue_key, **more}
    return block(name, JIRA, 1, parameters)


def sending(name: str, **parameters: Any) -> dict[str, Any]:
    called = http_request()
    called["name"] = name
    called["parameters"] |= parameters
    return called


def header(name: str, value: str) -> dict[str, Any]:
    return {
        "sendHeaders": True,
        "headerParameters": {"parameters": [{"name": name, "value": value}]},
    }


@pytest.mark.parametrize("copy", [a_simulations_copy, sandbox_form])
def test_jiras_issue_key_shows_and_every_name_for_a_key_still_hides(copy: Any):
    """Jira's Issue key names a ticket, not a key, so both copies keep it as written. Every name
    for a key on the same block is still hidden."""
    jira = jira_get("Read the ticket", "WAB-12", **dict.fromkeys(NAMED_FOR_A_KEY, TYPED))

    blocks = {n["name"]: n for n in copy(version(jira))["nodes"]}

    assert blocks["Read the ticket"]["parameters"] == {
        "resource": "issue",
        "operation": "get",
        "issueKey": "WAB-12",
        **dict.fromkeys(NAMED_FOR_A_KEY, HIDDEN),
    }


@pytest.mark.parametrize("copy", [a_simulations_copy, sandbox_form])
def test_a_jira_name_on_what_a_block_sends_still_hides_its_value(copy: Any):
    """Only the Jira block's own field is exempt. As a header, query or body pair's name, or a
    JSON field a block sends, issueKey and projectKey are names for a key."""
    called = sending(
        "Call anything",
        **header("projectKey", TYPED),
        sendQuery=True,
        queryParameters={"parameters": [{"name": "issueKey", "value": TYPED}]},
        sendBody=True,
        specifyBody="json",
        jsonBody=json.dumps({"issueKey": TYPED, "title": "New"}),
    )

    sent = {n["name"]: n for n in copy(version(called))["nodes"]}["Call anything"]["parameters"]

    assert TYPED not in json.dumps(sent)
    assert sent["headerParameters"]["parameters"] == [{"name": "projectKey", "value": HIDDEN}]
    assert sent["queryParameters"]["parameters"] == [{"name": "issueKey", "value": HIDDEN}]
    assert json.loads(sent["jsonBody"]) == {"issueKey": HIDDEN, "title": "New"}


def test_the_backstop_does_not_share_the_exemption_for_what_a_block_sends():
    """keys_left reads a copy again whole. Jira's own Issue key passes unless it is shaped like a
    key; a plain value under a header named projectKey, or a key-shaped one in a JSON field named
    issueKey, refuses the copy."""
    copy = {
        "name": "Release check",
        "nodes": [
            jira_get("Read the ticket", "WAB-12"),
            jira_get("Read a shaped ticket", TOKEN),
            sending("Send the header", **header("projectKey", TYPED)),
            sending("Send the body", jsonBody=json.dumps({"issueKey": TOKEN})),
        ],
        "connections": {},
    }

    refused = {found.block for found in keys_left(copy)}

    assert refused == {"Read a shaped ticket", "Send the header", "Send the body"}


def test_each_exempt_field_is_a_text_field_of_its_block_in_the_catalogue():
    blocks = json.loads(CATALOGUE.read_text())["blocks"]
    for node_type, names in NO_KEY_FIELDS.items():
        fields = {
            (p["name"], p["type"]) for v in blocks[node_type]["versions"] for p in v["parameters"]
        }
        assert {(name, "string") for name in names} <= fields, node_type


async def test_a_key_hidden_from_the_sandbox_editor_stays_in_the_revision_after_done(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id = view["drafted_id"]
    await opened(lab, view)
    nodes = copy_of(lab, view)["nodes"]
    in_a_header(nodes)
    nodes[-1]["parameters"]["headerParameters"]["parameters"][0]["value"] = f"Basic {TYPED}"
    first = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")
    assert first.status_code == 200, first.text

    read_back = await lab.mine(drafted_id)
    await opened(lab, read_back)
    assert TYPED not in json.dumps(copy_of(lab, read_back)), "the editor never shows it"
    for node in copy_of(lab, read_back)["nodes"]:
        if node["name"] == "Every Monday":
            node["parameters"]["rule"]["interval"][0]["triggerAtHour"] = 17
    again = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")

    assert again.status_code == 200, again.text
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions WHERE drafted_id = %s"
                " ORDER BY revision DESC LIMIT 1",
                (drafted_id,),
            )
        ).fetchone()
    assert row is not None
    assert f"Basic {TYPED}" in json.dumps(row["document"]), "Done put the hidden value back"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_nobody_can_add_a_key_through_the_sandbox_editor(method: str):
    host = "sandbox.localhost:5690"
    head = f"{method} /rest/credentials HTTP/1.1\r\nHost: {host}\r\nContent-Length: 0\r\n\r\n"
    with pytest.raises(Refused) as refused:
        read_request(head.encode(), host)
    assert refused.value.status == 403
