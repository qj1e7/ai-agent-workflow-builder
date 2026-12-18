"""What a connection test of a System key finds, and the platform's own tests for the systems n8n
tests not at all, or too loosely to tell a dead key (issue #514).

n8n tests a key itself for most systems (orchestration/n8n_credentials.py). For the rest, our API
makes the calls `OWN_TESTS` names, at the address the key was saved for. Each row says which
answers mean the key works and which mean the system refused it, as the system's own docs do
(tests/test_key_tests.py names them). Any other answer says nothing of the key, so it connects
nothing new and leaves a key that worked as it was: a key wrongly shown as Not working would stop
Deploy to live for every workflow that uses it. A new system needs a row there, or someone to read
n8n's test for it, or tests/test_key_tests.py fails.

The client that makes the calls vets the address as it connects (`VettedTransport`). The key goes
to that address alone, since no redirect is followed. No words here quote the system's answer or
an error, so none can hold the key."""

import asyncio
import json
import logging
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Final, cast

import httpx

from platform_api.orchestration.system_catalogue import HOSTED_JIRA, SystemId

log = logging.getLogger(__name__)

WAITS_SECONDS: Final = 10.0
"""The longest one of our own tests takes, from looking the host up to the last byte."""
LONGEST_ANSWER: Final = 64 * 1024
"""The most of an answer that is read, in bytes. Each answer a row names is far shorter."""
LONGEST_NAME: Final = 100
"""The most of an account's name that is kept, in characters."""
NO_ANSWER: Final = "{name} didn’t answer just now. Try again in a minute."
UNCLEAR: Final = (
    "The answer from {address} didn’t say if the key works, so nothing was changed. Try again in a "
    "few minutes. If it happens again, check that {name} is up and that the address is right."
)
CERTIFICATE: Final = (
    "{name} answered with a certificate the platform doesn’t trust, so the key wasn’t sent. If "
    "your company makes its own certificates, ask the team that runs the platform to add them to "
    "COMPANY_CERTIFICATES in the platform’s settings."
)
CERTIFICATE_ENDED: Final = (
    "{name}’s certificate, or the company certificate behind it, has ended, so the key wasn’t "
    "sent. Ask the team that runs {name} to renew it. If the company’s is the one that ended, ask "
    "the team that runs the platform to replace it in COMPANY_CERTIFICATES."
)
PART_MISSING: Final = "The key kept for {name} lacks a part, so it can’t be tested. Add it again."
ODD_CHARACTER: Final = (
    "{name}’s key holds a character no key has, such as a line break. Copy it again."
)


@dataclass(frozen=True)
class Account:
    """Who a key belongs to, as the system said when the key was tested."""

    id: str
    """The system's own id for the account. A name can change or pass to someone else, and an id
    can't, so only the id says whether a key is still the same account's."""
    name: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Passed:
    words: str | None = None
    """What the test did and didn't check, when the platform can say."""
    account: Account | None = None
    """Whose key it is, for a system whose form names no account and whose test does."""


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
class Get:
    path: str


class FixedPost(Enum):
    """The only POSTs a test makes, each a read whose system takes it as nothing else: Slack's docs
    give auth.test as a POST, which changes nothing, and Linear's API is GraphQL, where a read is a
    POST too. Each is whole here, its body included, so a row or a caller can name one and never
    send another path or body."""

    SLACK_AUTH_TEST = ("/auth.test", None)
    LINEAR_VIEWER = ("/graphql", "query { viewer { id } }")

    def __init__(self, path: str, query: str | None) -> None:
        self.path = path
        self.query = query


@dataclass(frozen=True)
class Says:
    """One answer the system's docs describe, and what it says of the key."""

    means: Passed | NotPassed | TryLater
    status: tuple[int, ...] = ()
    """The statuses it comes with. None named means any."""
    at: tuple[str | int, ...] = ()
    """Where in the answer's JSON the deciding value sits."""
    holds: tuple[str | int | bool, ...] | type[list[Any]] | type[str] | None = None
    """The values it may have there, or the kind it must be."""
    whose: tuple[str, str] | None = None
    """For a key that works, the fields of the answer's JSON that hold its account's id and its
    name."""


@dataclass(frozen=True)
class Read:
    """One call that only reads, and the answers that say something of the key. The first that
    fits counts."""

    asks: Get | FixedPost
    headers: Mapping[str, str]
    """What is sent, with the key's own fields named in braces. The key goes here and never in
    the path, since the HTTP client logs each address it asks."""
    answers: tuple[Says, ...]


@dataclass(frozen=True)
class OwnTest:
    reads: tuple[Read, ...]
    """Made in order. The test passes when each does, and stops at the first that doesn't, so a key
    of two parts can be refused by the part at fault."""
    worked: str
    """What the test did and didn't check, said when every read passed."""


_WORKS: Final = Passed()
_PAGERDUTY_ACCESS_DENIED: Final = 2010
_SLACK_REFUSED: Final = NotPassed(
    "Slack didn’t accept this token. It is wrong, has expired or was turned off. Copy a new one "
    "from your app’s settings in Slack."
)
_CONFLUENCE_REFUSED: Final = NotPassed(
    "Confluence didn’t accept this token. It is wrong, has expired or was turned off. Make a new "
    "one in Confluence, in the account’s profile."
)
_JIRA_REFUSED: Final = NotPassed(
    "Jira didn’t accept this token. It is wrong, has expired or was turned off. Make a new one in "
    "Jira, in the account’s profile."
)
_LINEAR_REFUSED: Final = NotPassed(
    "Linear didn’t accept this key. Workflows need a personal API key, which a person makes under "
    "Security & access in Linear’s settings."
)

OWN_TESTS: Final[Mapping[SystemId, OwnTest]] = {
    "pagerduty": OwnTest(
        reads=(
            Read(
                Get("/abilities"),
                {
                    "Authorization": "Token token={apiToken}",
                    "Accept": "application/vnd.pagerduty+json;version=2",
                },
                (
                    Says(_WORKS, (200,), ("abilities",), list),
                    Says(
                        NotPassed(
                            "PagerDuty didn’t accept it. Workflows need a REST API key. It wasn’t "
                            "tried as an Events API key, since that would send an event."
                        ),
                        (401,),
                    ),
                    Says(
                        Passed(
                            "PagerDuty knows this key but didn’t let it read the account’s "
                            "features. What else it can do wasn’t checked."
                        ),
                        (403,),
                        ("error", "code"),
                        (_PAGERDUTY_ACCESS_DENIED,),
                    ),
                ),
            ),
        ),
        worked="The check only reads, so it can’t say if this key may also make changes.",
    ),
    "slack": OwnTest(
        reads=(
            Read(
                FixedPost.SLACK_AUTH_TEST,
                {"Authorization": "Bearer {accessToken}"},
                (
                    Says(_WORKS, (200,), ("ok",), (True,)),
                    # Slack's docs give a failed call's code and not its status.
                    Says(
                        _SLACK_REFUSED,
                        at=("error",),
                        holds=(
                            "invalid_auth",
                            "account_inactive",
                            "token_revoked",
                            "token_expired",
                        ),
                    ),
                ),
            ),
        ),
        worked="Slack knows this token. What it may do, such as post in a channel, wasn’t checked.",
    ),
    "datadog": OwnTest(
        reads=(
            Read(
                Get("/api/v1/validate"),
                {"DD-API-KEY": "{apiKey}", "Accept": "application/json"},
                (
                    Says(_WORKS, (200,), ("valid",), (True,)),
                    Says(
                        NotPassed(
                            "Datadog didn’t accept the API Key. Check it, and that the URL is the "
                            "one for your Datadog site."
                        ),
                        (403,),
                        ("errors",),
                        list,
                    ),
                ),
            ),
            Read(
                Get("/api/v2/validate_keys"),
                {
                    "DD-API-KEY": "{apiKey}",
                    "DD-APPLICATION-KEY": "{appKey}",
                    "Accept": "application/json",
                },
                (
                    Says(_WORKS, (200,), ("status",), ("ok",)),
                    Says(
                        NotPassed(
                            "Datadog accepted the API Key but not the APP Key. Check the APP Key, "
                            "and that it comes from the same Datadog account."
                        ),
                        (401, 403),
                        ("errors",),
                        list,
                    ),
                ),
            ),
        ),
        worked="Datadog accepted both keys. What the APP Key may read wasn’t checked.",
    ),
    "confluence": OwnTest(
        reads=(
            Read(
                Get("/rest/api/user/current"),
                {"Authorization": "Bearer {accessToken}", "Accept": "application/json"},
                (
                    # Confluence answers a token it doesn't take as the anonymous user.
                    Says(_CONFLUENCE_REFUSED, (200,), ("type",), ("anonymous",)),
                    Says(_WORKS, (200,), ("userKey",), str, whose=("userKey", "displayName")),
                    Says(
                        NotPassed(
                            "Confluence took the token but didn’t give its user’s id, so it can’t "
                            "be connected here."
                        ),
                        (200,),
                        ("type",),
                        ("known",),
                    ),
                    Says(_CONFLUENCE_REFUSED, (401,)),
                    Says(
                        NotPassed(
                            "Confluence doesn’t let this token’s user in. Give the account access "
                            "to Confluence, then test again."
                        ),
                        (403,),
                        ("statusCode",),
                        (403,),
                    ),
                ),
            ),
        ),
        worked="Confluence knows this token. Which pages it can read wasn’t checked.",
    ),
    "linear": OwnTest(
        reads=(
            Read(
                FixedPost.LINEAR_VIEWER,
                {"Authorization": "{apiKey}"},
                (
                    # n8n's own block reads the code, and Linear's own SDK the type.
                    Says(
                        _LINEAR_REFUSED,
                        at=("errors", 0, "extensions", "code"),
                        holds=("AUTHENTICATION_ERROR",),
                    ),
                    Says(
                        _LINEAR_REFUSED,
                        at=("errors", 0, "extensions", "type"),
                        holds=("authentication error",),
                    ),
                    Says(_WORKS, (200,), ("data", "viewer", "id"), str),
                    Says(
                        TryLater(
                            "Linear didn’t let this key read whose it is, so this test can’t say "
                            "if the key works, and nothing was changed. If the key’s permissions "
                            "are limited in Linear, add a key that has Read."
                        ),
                        at=("errors", 0, "extensions", "type"),
                        holds=("forbidden",),
                    ),
                ),
            ),
        ),
        worked="Linear knows this key. What it may change and which teams it sees weren’t checked.",
    ),
}


WHOSE_KEY: Final[Mapping[str, OwnTest]] = {
    HOSTED_JIRA.form.kind: OwnTest(
        reads=(
            Read(
                Get("/rest/api/2/myself"),
                {"Authorization": "Bearer {personalAccessToken}", "Accept": "application/json"},
                (
                    Says(_WORKS, (200,), ("key",), str, whose=("key", "displayName")),
                    Says(
                        NotPassed(
                            "Jira took the token but didn’t give its user’s key, so it can’t be "
                            "connected here."
                        ),
                        (200,),
                        ("name",),
                        str,
                    ),
                    Says(_JIRA_REFUSED, (401,)),
                ),
            ),
        ),
        worked="Jira knows this token. Which projects it can use wasn’t checked.",
    ),
}
"""For an n8n credential type whose form names no account, the read that says whose key it is
(ADR 0079, section 5). n8n's own test runs as well, as n8n must reach the system too."""


async def run_own_test(
    client: httpx.AsyncClient, test: OwnTest, name: str, address: str, key: Mapping[str, Any]
) -> Tested:
    account: Account | None = None
    try:
        async with asyncio.timeout(WAITS_SECONDS):
            for read in test.reads:
                said = await _asked(client, read, name, address, key)
                if not isinstance(said, Passed) or said.words is not None:
                    return said
                account = said.account or account
    except (TimeoutError, httpx.HTTPError, httpx.InvalidURL) as error:
        words = untrusted(error) or NO_ANSWER
        return TryLater(words.format(name=name))
    return Passed(test.worked, account)


X509_HAS_EXPIRED: Final = 10
"""OpenSSL's X509_V_ERR_CERT_HAS_EXPIRED."""


def untrusted(error: BaseException | None) -> str | None:
    """What to say when the server's certificate is why nothing answered, or None."""
    while error is not None:
        if isinstance(error, ssl.SSLCertVerificationError):
            ended = getattr(error, "verify_code", None) == X509_HAS_EXPIRED
            return CERTIFICATE_ENDED if ended else CERTIFICATE
        error = error.__cause__ or error.__context__
    return None


async def _asked(
    client: httpx.AsyncClient, read: Read, name: str, address: str, key: Mapping[str, Any]
) -> Tested:
    try:
        headers = {header: value.format_map(key) for header, value in read.headers.items()}
    except KeyError:
        return TryLater(PART_MISSING.format(name=name))
    if not all(value.isascii() and value.isprintable() for value in headers.values()):
        return NotPassed(ODD_CHARACTER.format(name=name))
    # Plain, since a short packed answer can unpack to more than the platform can hold.
    headers["Accept-Encoding"] = "identity"
    url = f"{address.rstrip('/')}{read.asks.path}"
    match read.asks:
        case Get():
            request = client.build_request("GET", url, headers=headers)
        case FixedPost(query=query):
            body = None if query is None else {"query": query}
            request = client.build_request("POST", url, headers=headers, json=body)
    answer = await client.send(request, stream=True, follow_redirects=False)
    try:
        said = await json_of(answer)
    finally:
        await answer.aclose()
    for documented in read.answers:
        if _fits(documented, answer.status_code, said):
            if documented.whose is None:
                return documented.means
            id_, shown = (_at(said, (at,)) for at in documented.whose)
            named = " ".join(shown.split())[:LONGEST_NAME] if isinstance(shown, str) else ""
            return Passed(account=Account(str(id_), named or None))
    if answer.status_code in (408, 429) or answer.status_code >= 500:
        return TryLater(NO_ANSWER.format(name=name))
    log.warning(
        "the test of %s's key got an answer its row doesn't name, with status %s",
        name,
        answer.status_code,
    )
    return TryLater(UNCLEAR.format(name=name, address=address))


async def json_of(answer: httpx.Response) -> object:
    """The answer's JSON, or None when it holds none, is packed, or is longer than any a row
    names."""
    if answer.headers.get("Content-Encoding", "identity").lower() != "identity":
        return None
    read = bytearray()
    async for part in answer.aiter_bytes():
        read += part
        if len(read) > LONGEST_ANSWER:
            return None
    try:
        return json.loads(read)
    except ValueError, RecursionError:
        return None


def _fits(documented: Says, status: int, said: object) -> bool:
    if documented.status and status not in documented.status:
        return False
    found = _at(said, documented.at)
    match documented.holds:
        case None:
            return True
        case tuple() as values:
            return found in values
        case kind:
            return isinstance(found, kind) and found != ""


def _at(said: object, path: tuple[str | int, ...]) -> object:
    for step in path:
        if isinstance(said, dict) and isinstance(step, str):
            said = cast(dict[str, object], said).get(step)
        elif isinstance(said, list) and isinstance(step, int):
            held = cast(list[object], said)
            said = held[step] if step < len(held) else None
        else:
            return None
    return said
