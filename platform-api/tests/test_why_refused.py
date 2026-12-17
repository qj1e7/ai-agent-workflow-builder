"""Which of the two it was (ADR 0071, build step 5). n8n says a sign-in expired whenever Confluence
answers 401, for a missing access too. So platform-api tries the sign-in itself, only by reading,
and the stopped run says what it found. A stand-in answers for Atlassian."""

import secrets
from typing import Any

import httpx
import pytest

from platform_api.orchestration.keys_in_use import KeyRefusal
from platform_api.orchestration.n8n_calls import FailedExecution
from platform_api.orchestration.runs import Failed
from platform_api.shared import N8nExecutionId
from tests.conftest import PostgresUrls
from tests.fake_atlassian import READ, SIGN_IN, FakeAtlassian
from tests.fake_n8n import FakeN8n
from tests.test_confluence_cloud import atlassian, saved
from tests.test_lent_tokens import KIND
from tests.test_n8n_api import failures_for
from tests.test_n8n_failures import READ as READ_CALL
from tests.test_n8n_failures import Reports, reports_for
from tests.test_orchestrator import open_harness
from tests.test_system_keys import Lab, sk

__all__ = ["atlassian", "sk"]

pytestmark = pytest.mark.anyio

EXPIRED = "OAuth access token expired and no refresh token is available"
KEY = "a-key-in-n8n"


def block(operation: str = "update", resource: str = "page") -> dict[str, Any]:
    return {
        "name": "Update the page",
        "type": "n8n-nodes-base.confluence",
        "typeVersion": 1,
        "parameters": {"resource": resource, "operation": operation},
        "credentials": {KIND: {"id": KEY, "name": "Confluence"}},
    }


def http(version: float = 4.2, **parameters: str) -> dict[str, Any]:
    ran = {**block(), "type": "n8n-nodes-base.httpRequest", "typeVersion": version}
    return {**ran, "parameters": parameters}


async def failure_of(error: dict[str, Any], ran: dict[str, Any] | None = None) -> FailedExecution:
    ran = ran or block()
    n8n = FakeN8n()
    n8n.execution("45", "error", failed=(ran["name"], ""))
    held = n8n.executions["45"]
    held["workflowData"] = {"nodes": [ran], "connections": {}}
    held["data"]["resultData"]["error"] |= error
    failed = await failures_for(n8n).failure(N8nExecutionId("45"))
    assert isinstance(failed, FailedExecution)
    return failed


# What n8n's record says


@pytest.mark.parametrize(
    ("error", "keys"),
    [
        ({"message": EXPIRED}, (KEY,)),
        ({"message": "The request failed", "description": EXPIRED}, (KEY,)),
        ({"message": "Authorization failed", "httpCode": "401"}, (KEY,)),
        ({"message": "Forbidden", "httpCode": "403"}, ()),
        ({"message": "The resource could not be found", "httpCode": "404"}, ()),
    ],
)
async def test_a_refused_key_is_named_from_n8n_s_record(
    error: dict[str, Any], keys: tuple[str, ...]
):
    assert (await failure_of(error)).refused_keys == keys


# What the platform finds


async def lent_key(sk: Lab, atlassian: FakeAtlassian) -> str:
    await saved(sk, atlassian.fields)
    [key] = sk.n8n.credentials
    atlassian.seen.clear()
    return key


async def test_a_sign_in_that_is_over_is_found_and_the_card_says_so(
    sk: Lab, atlassian: FakeAtlassian
):
    key = await lent_key(sk, atlassian)
    atlassian.client_secret = f"made-up-{secrets.token_hex(8)}"

    assert await sk.keys.why_refused((key,)) == KeyRefusal("Confluence", "over")
    row = await sk.row("confluence")
    assert row is not None and row["state"] == "not_working"


@pytest.mark.parametrize(
    ("scopes", "may_change"), [(READ, False), (f"{READ} write:page:confluence", True)]
)
async def test_a_sign_in_that_works_says_if_it_may_change_anything_and_only_reads(
    sk: Lab, atlassian: FakeAtlassian, scopes: str, may_change: bool
):
    atlassian.scopes = scopes
    key = await lent_key(sk, atlassian)

    assert await sk.keys.why_refused((key,)) == KeyRefusal("Confluence", "works", may_change)
    assert {r.method for r in atlassian.seen if str(r.url) != SIGN_IN} == {"GET"}


async def test_atlassian_silent_is_never_a_guess_and_leaves_the_card_as_it_was(
    sk: Lab, atlassian: FakeAtlassian
):
    key = await lent_key(sk, atlassian)
    atlassian.instead[SIGN_IN] = httpx.Response(502)

    assert await sk.keys.why_refused((key,)) == KeyRefusal("Confluence", "cant_tell")
    row = await sk.row("confluence")
    assert row is not None and row["state"] == "working"


async def test_a_key_that_is_no_sign_in_asks_nobody(sk: Lab, atlassian: FakeAtlassian):
    assert await sk.keys.why_refused((KEY,)) is None
    assert atlassian.seen == []


# What the stopped run says


class Refusals:
    def __init__(self, found: KeyRefusal | None) -> None:
        self.found = found
        self.asked: list[tuple[str, ...]] = []

    async def why_refused(self, keys: Any) -> KeyRefusal | None:
        self.asked.append(tuple(keys))
        return self.found


async def stopped(r: Reports, refusals: Refusals, ran: dict[str, Any]) -> str:
    r.calls._refusals = refusals  # pyright: ignore[reportPrivateUsage]
    r.started("101")
    await r.call("101", READ_CALL, "Read release")
    failed = await failure_of({"message": EXPIRED, "name": "NodeOperationError"}, ran)
    r.errored("101")
    facts = r.failures.failed["101"].facts
    r.failures.failed["101"] = FailedExecution(
        N8nExecutionId("101"),
        facts,
        failed.node,
        failed.message,
        failed.block,
        own_error=failed.own_error,
        refused_keys=failed.refused_keys,
    )
    await r.calls.sweep()
    state = await r.state()
    assert isinstance(state, Failed)
    assert state.failure.retryable
    blamed = state.failure.own_error
    assert refusals.found is None or blamed is None, "the workflow isn't what was wrong"
    return state.failure.message


OVER = "Confluence refused the key. An Admin checks it on Settings, Systems."
READ_ONLY = (
    "Confluence can only be read with this sign-in. An Admin can give it more access on Settings, "
    "Systems."
)
WORKS = (
    "Confluence refused the key, but the sign-in works now. If it happens again, an Admin checks "
    "it on Settings, Systems."
)
CANT_TELL = "Confluence refused the key. The platform couldn’t find out why."


@pytest.mark.parametrize(
    ("found", "ran", "words"),
    [
        (KeyRefusal("Confluence", "over"), block(), OVER),
        (KeyRefusal("Confluence", "works", may_change=False), block(), READ_ONLY),
        (KeyRefusal("Confluence", "works", may_change=False), block("get"), WORKS),
        (KeyRefusal("Confluence", "works", may_change=False), block("={{ $json.do }}"), WORKS),
        (KeyRefusal("Confluence", "works", may_change=False), http(method="PUT"), READ_ONLY),
        (
            KeyRefusal("Confluence", "works", may_change=False),
            http(2, requestMethod="POST"),
            READ_ONLY,
        ),
        (KeyRefusal("Confluence", "works", may_change=False), http(), WORKS),
        (
            KeyRefusal("Confluence", "works", may_change=False),
            http(method="={{ $json.how }}"),
            WORKS,
        ),
        (KeyRefusal("Confluence", "works", may_change=True), http(method="PUT"), WORKS),
        (KeyRefusal("Confluence", "works", may_change=True), block(), WORKS),
        (KeyRefusal("Confluence", "cant_tell"), block(), CANT_TELL),
    ],
)
async def test_the_stopped_run_names_the_step_and_what_was_found(
    postgres: PostgresUrls, found: KeyRefusal, ran: dict[str, Any], words: str
):
    async with open_harness(postgres) as h:
        refusals = Refusals(found)
        said = await stopped(reports_for(h), refusals, ran)

    assert said == f"In “Update the page”, {words}"
    assert refusals.asked == [(KEY,)]


async def test_a_key_that_is_no_sign_in_keeps_n8n_s_words(postgres: PostgresUrls):
    async with open_harness(postgres) as h:
        said = await stopped(reports_for(h), Refusals(None), block())
    assert said == f"“Update the page” failed in n8n: {EXPIRED}."
