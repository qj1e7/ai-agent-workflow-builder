"""What a connection test of a System key finds, and the platform's own tests for the systems n8n
has none for (issue #514).

n8n tests a key itself for most systems (orchestration/n8n_credentials.py). For the rest, our API
makes the one call `OWN_TESTS` names, at the address the key was saved for, and reads the answer
into the same results. A new system n8n can't test needs a row there, or
tests/test_key_tests.py fails.

The client that makes the call vets the address as it connects (`VettedTransport`). The key goes
to that address alone, since no redirect is followed. No words here quote the system's answer or
an error, so none can hold the key."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, cast

import httpx

from platform_api.orchestration.system_catalogue import SystemId

WAITS_SECONDS: Final = 10.0
"""The longest one of our own tests takes, from looking the host up to the last byte."""
NO_ANSWER: Final = "{name} didn’t answer just now. Try again in a minute."
NOT_THE_SYSTEM: Final = (
    "Something other than {name} answered at {address}, so the key wasn’t checked."
)


@dataclass(frozen=True)
class Passed:
    words: str | None = None
    """What the test did and didn't check, when the platform can say."""


@dataclass(frozen=True)
class NotPassed:
    """The system, or n8n, didn't take the key. Words n8n gave have any secret taken out."""

    words: str


@dataclass(frozen=True)
class TryLater:
    """Nothing was found out about the key."""

    words: str


@dataclass(frozen=True)
class NoTest:
    """n8n has no connection test for the type, and neither has the platform."""


type Tested = Passed | NotPassed | TryLater | NoTest


@dataclass(frozen=True)
class OwnTest:
    """One read that proves a system's key works. It is always a GET, so no row can ask a system
    to change anything."""

    path: str
    headers: Mapping[str, str]
    """What is sent, with the key's own fields named in braces. The key goes here and never in
    the path, since the HTTP client logs each address it asks."""
    read_holds: str
    """The field a 200 holds when the system itself answers."""
    forbidden_holds: str
    """The field the system's own 403 holds, for a key it knows but doesn't let read this."""
    worked: str
    narrower: str
    """Said of a key the system knows but doesn't let read this, which is no fault of the key."""
    refused: str


OWN_TESTS: Final[Mapping[SystemId, OwnTest]] = {
    "pagerduty": OwnTest(
        path="/abilities",
        headers={
            "Authorization": "Token token={apiToken}",
            "Accept": "application/vnd.pagerduty+json;version=2",
        },
        read_holds="abilities",
        forbidden_holds="error",
        worked="The check only reads, so it can’t say if this key may also make changes.",
        narrower="PagerDuty knows this key but didn’t let it read the account’s features. What "
        "else it can do wasn’t checked.",
        refused="PagerDuty didn’t accept it. Workflows need a REST API key. It wasn’t tried as an "
        "Events API key, since that would send an event.",
    ),
}


async def run_own_test(
    client: httpx.AsyncClient, test: OwnTest, name: str, address: str, key: Mapping[str, Any]
) -> Tested:
    headers = {header: value.format_map(key) for header, value in test.headers.items()}
    if not all(value.isascii() and value.isprintable() for value in headers.values()):
        return NotPassed(test.refused)
    try:
        async with asyncio.timeout(WAITS_SECONDS):
            answer = await client.get(
                f"{address.rstrip('/')}{test.path}", headers=headers, follow_redirects=False
            )
    except TimeoutError, httpx.HTTPError:
        return TryLater(NO_ANSWER.format(name=name))
    match answer.status_code:
        case 200 if _holds(answer, test.read_holds):
            return Passed(test.worked)
        case 403 if _holds(answer, test.forbidden_holds):
            return Passed(test.narrower)
        case 401:
            return NotPassed(test.refused)
        case status if status == 429 or status >= 500:
            return TryLater(NO_ANSWER.format(name=name))
        case _:
            return NotPassed(NOT_THE_SYSTEM.format(name=name, address=address))


def _holds(answer: httpx.Response, field: str) -> bool:
    try:
        body: object = answer.json()
    except ValueError:
        return False
    return isinstance(body, dict) and field in cast(dict[str, object], body)
