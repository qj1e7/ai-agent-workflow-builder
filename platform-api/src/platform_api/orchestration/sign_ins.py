"""The sign-ins platform-api keeps for systems that give no plain key (ADR 0071). Today that is
Confluence Cloud with an Atlassian service account (build step 2). n8n is lent the newest token and
gets nothing else of a sign-in (`PlatformKeys`, build step 3).

platform-api holds what it signs in with, sealed, and is the only one that gets an access token
with it. `SignIns.token` is the one way to a token, and it keeps the newest. Only Atlassian's own
two fixed hosts are ever called: the secret goes to its sign-in host alone, and a token to its API
host alone. Both are called through the client that vets each address as it connects
(`VettedTransport`), and no redirect is followed, so neither is ever carried on to another place.
The address an Admin types is never called. It only names which of the account's sites to use.

The test of a sign-in makes three reads (ADR 0071, section 5): the sites it reaches, the account,
and one space. No words here quote an error or an answer, except the names of sites and of access
Atlassian gave, each held to its own form."""

import asyncio
import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, cast

import httpx

from platform_api.db import Database, UnitOfWork
from platform_api.jira_format import json_list, json_object
from platform_api.orchestration.key_tests import (
    CERTIFICATE,
    LONGEST_NAME,
    WAITS_SECONDS,
    Account,
    NotPassed,
    TryLater,
    json_of,
    untrusted,
)
from platform_api.orchestration.platform_addresses import host_of

log = logging.getLogger(__name__)

TOKENS: Final = "https://auth.atlassian.com/oauth/token"
API: Final = "https://api.atlassian.com"

READS: Final = frozenset(
    {"read:page:confluence", "read:space:confluence", "read:content-details:confluence"}
)
"""The access every sign-in needs (ADR 0071, section 6)."""
CHANGES: Final = "write:page:confluence"

NO_ANSWER: Final = "Atlassian didn’t answer just now. Try again in a minute."
UNCLEAR: Final = (
    "Atlassian’s answer didn’t say if the sign-in works, so nothing was changed. Try again in a "
    "few minutes."
)
CANT_OPEN: Final = TryLater(
    "The platform can’t open the sign-in it keeps, so it can’t test it. Add it again."
)
PAIR_REFUSED: Final = (
    "Atlassian didn’t accept this client ID with this client secret, and it doesn’t say which is "
    "wrong. Copy both again from the service account’s OAuth 2.0 credentials."
)
NOT_A_SERVICE_ACCOUNT: Final = (
    "This client ID can’t sign in without a person, so it isn’t a service account’s. Use the "
    "service account’s own OAuth 2.0 credentials."
)
NO_ACCESS_GIVEN: Final = (
    "Atlassian gave these credentials none of the access they ask for. Make new ones for the "
    "service account, with the access workflows need."
)
NO_SUCH_SITE: Final = (
    "The service account can’t reach {host}{others} Check the address, or give the account access "
    "to this site."
)
ACCESS_MISSING: Final = (
    "The service account’s credentials lack {missing}. Make new ones at Atlassian with that "
    "access too."
)
NOT_LET_IN: Final = (
    "Confluence at {host} doesn’t let the service account in. Give the account access to "
    "Confluence there, then test again."
)
NO_SPACE: Final = (
    "The service account sees no space at {host}. Give it the spaces workflows need, then test "
    "again."
)
_REFUSALS: Final[Mapping[str, str]] = {
    "invalid_client": PAIR_REFUSED,
    "access_denied": PAIR_REFUSED,
    "unauthorized_client": NOT_A_SERVICE_ACCOUNT,
    "invalid_scope": NO_ACCESS_GIVEN,
}
"""RFC 6749, section 5.2, and the `access_denied` Atlassian's sign-in host gives. Atlassian's own
docs name none, so a person checks them against a real account."""
_SITE_ID: Final = re.compile(r"[A-Za-z0-9-]{1,64}")
_SCOPE: Final = re.compile(r"[a-z][a-z0-9.:_-]{0,79}")
_NAMES_SAID: Final = 3
SILENT_FOR: Final = timedelta(minutes=1)
"""How long PostgreSQL leaves a sign-in's row with a copy it hears nothing from."""


class Vault(Protocol):
    def seal(self, key: str) -> str: ...

    def open(self, sealed: str) -> str | None: ...


@dataclass(frozen=True)
class ServiceAccount:
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class Token:
    access: str = field(repr=False)
    scopes: frozenset[str]
    """What Atlassian says it may do. Empty when the answer doesn't say."""
    got_at: datetime
    ends_at: datetime

    def lasts(self, now: datetime) -> bool:
        """Less than half its time is gone (ADR 0071, section 1, point 3)."""
        return self.ends_at - now > (self.ends_at - self.got_at) / 2


@dataclass(frozen=True)
class Found:
    """What the test of a sign-in found at the site."""

    account: Account | None
    """None when Atlassian doesn't say whose sign-in it is."""
    scopes: frozenset[str]
    words: str
    site_id: str
    """Atlassian's own id of the site, which its API addresses name."""


@dataclass(frozen=True)
class SignedIn:
    """A sign-in that passed its test and isn't kept yet."""

    who: ServiceAccount
    token: Token
    found: Found


class SignIns:
    def __init__(self, db: Database, vault: Vault | None, outside: httpx.AsyncClient) -> None:
        self._db = db
        self._vault = vault
        self._outside = outside

    async def connect(self, who: ServiceAccount, address: str) -> SignedIn | NotPassed | TryLater:
        """Signs in with what an Admin filled in, and tests it. It keeps nothing."""
        token = await self._signed_in(who)
        if not isinstance(token, Token):
            return token
        found = await self.test(token, address)
        return SignedIn(who, token, found) if isinstance(found, Found) else found

    async def keep(self, uow: UnitOfWork, key: str, signed: SignedIn) -> None:
        assert self._vault is not None
        who = {"clientId": signed.who.client_id, "clientSecret": signed.who.client_secret}
        token = signed.token
        await uow.conn.execute(
            "INSERT INTO orchestration.system_sign_ins"
            " (key_id, sealed, scopes, token_sealed, token_got_at, token_ends_at, site_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (key_id) DO UPDATE SET sealed = EXCLUDED.sealed,"
            " scopes = EXCLUDED.scopes, token_sealed = EXCLUDED.token_sealed,"
            " token_got_at = EXCLUDED.token_got_at, token_ends_at = EXCLUDED.token_ends_at,"
            " refused = NULL, site_id = EXCLUDED.site_id",
            (
                key,
                self._vault.seal(json.dumps(who)),
                sorted(signed.found.scopes),
                self._vault.seal(token.access),
                token.got_at,
                token.ends_at,
                signed.found.site_id,
            ),
        )

    async def token(self, key: str, *, anew: bool = False) -> Token | NotPassed | TryLater | None:
        """The sign-in's access token, a new one once half its time has passed, or always with
        `anew`, which finds out if the sign-in still works. None when there is no such sign-in.

        While Atlassian doesn't answer, the kept token serves until it ends. Once Atlassian has
        refused the sign-in, only an answer to `anew` gives a token again: someone may have
        withdrawn the sign-in on purpose (ADR 0071, section 7).

        The sign-in's own row is locked while Atlassian is asked, so the copies of platform-api
        never ask at once, and the one that waited finds the token the other got. Never call this
        while holding the key lock: no copy holds both (ADR 0071, section 1, point 4)."""
        if self._vault is None:
            return CANT_OPEN
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
                (f"{SILENT_FOR // timedelta(milliseconds=1)}ms",),
            )
            row = await (
                await uow.conn.execute(
                    "SELECT * FROM orchestration.system_sign_ins WHERE key_id = %s FOR UPDATE",
                    (key,),
                )
            ).fetchone()
            if row is None:
                return None
            sealed, access = self._vault.open(row["sealed"]), self._vault.open(row["token_sealed"])
            if sealed is None or access is None:
                return CANT_OPEN
            kept = _token(access, row)
            if not anew and row["refused"] is not None:
                return NotPassed(row["refused"])
            if not anew and kept.lasts(self._db.clock()):
                return kept
            who = json.loads(sealed)
            got = await self._signed_in(ServiceAccount(who["clientId"], who["clientSecret"]))
            match got:
                case Token():
                    await uow.conn.execute(
                        "UPDATE orchestration.system_sign_ins SET token_sealed = %s,"
                        " token_got_at = %s, token_ends_at = %s, scopes = %s, refused = NULL"
                        " WHERE key_id = %s",
                        (
                            self._vault.seal(got.access),
                            got.got_at,
                            got.ends_at,
                            sorted(got.scopes or kept.scopes),
                            key,
                        ),
                    )
                case NotPassed(words=words):
                    await uow.conn.execute(
                        "UPDATE orchestration.system_sign_ins SET refused = %s WHERE key_id = %s",
                        (words, key),
                    )
                case TryLater():
                    if not anew and kept.ends_at > self._db.clock():
                        return kept
            return got

    async def api_of(self, key: str) -> str | None:
        """Where Confluence is called with the sign-in's token, or None before its first test."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT site_id FROM orchestration.system_sign_ins WHERE key_id = %s", (key,)
                )
            ).fetchone()
        return None if row is None or row["site_id"] is None else f"{API}{_wiki(row['site_id'])}"

    def client_of(self, sealed: str) -> str | None:
        """The client ID in what the platform signs in with, or None when it can't be opened."""
        opened = None if self._vault is None else self._vault.open(sealed)
        return None if opened is None else json.loads(opened)["clientId"]

    async def kept(self, key: str) -> Token | None:
        """The newest token the platform keeps, whether or not it still works, or None when there
        is none it can open. It asks nobody and waits for no lock, so it may be read under the
        key lock."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT * FROM orchestration.system_sign_ins WHERE key_id = %s", (key,)
                )
            ).fetchone()
        if row is None or self._vault is None:
            return None
        access = self._vault.open(row["token_sealed"])
        return None if access is None else _token(access, row)

    async def test(self, token: Token, address: str) -> Found | NotPassed | TryLater:
        """Whether the token reads Confluence at the one site `address` names."""
        host = host_of(address) or ""
        try:
            async with asyncio.timeout(WAITS_SECONDS):
                return await self._tested(token, host)
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(error)

    async def _tested(self, token: Token, host: str) -> Found | NotPassed | TryLater:
        status, said = await self._read(token, "/oauth/token/accessible-resources")
        if status != 200 or not isinstance(said, list):
            return _untold(status, "the sites")
        sites = [json_object(site) for site in json_list(cast(object, said))]
        reached = {found: site for site in sites if (found := host_of(str(site.get("url"))))}
        others = sorted(reached.keys() - {host})
        if host not in reached:
            also = f". It can reach {_listed(others)}." if others else " or any other site."
            return NotPassed(NO_SUCH_SITE.format(host=host, others=also))
        # Atlassian may list a site once for each product, with that product's access.
        here = [site for site in sites if host_of(str(site.get("url"))) == host]
        scopes = token.scopes or _scopes(
            name for site in here for name in json_list(site.get("scopes"))
        )
        if missing := sorted(READS - scopes):
            return NotPassed(ACCESS_MISSING.format(missing=_listed(missing)))
        site_id = str(reached[host].get("id"))
        if not _SITE_ID.fullmatch(site_id):
            return _untold(status, "the id of the site")
        wiki = _wiki(site_id)
        status, whose = await self._read(token, f"{wiki}/rest/api/user/current")
        if status not in (200, 401, 403, 404):
            return _untold(status, "the account")
        # Nobody has checked yet whether a service account may read its own name, so an account
        # Atlassian doesn't tell is no refusal. The read below says if Confluence lets it in.
        account = _account(whose) if status == 200 else None
        status, spaces = await self._read(token, f"{wiki}/api/v2/spaces?limit=1")
        if status in (401, 403, 404):
            return NotPassed(NOT_LET_IN.format(host=host))
        listed = json_object(spaces).get("results")
        if status != 200 or not isinstance(listed, list):
            return _untold(status, "a space")
        if not listed:
            return NotPassed(NO_SPACE.format(host=host))
        also = f" It also reaches {_listed(others)}." if others else ""
        return Found(account, scopes, _may(scopes) + also, site_id)

    async def _signed_in(self, who: ServiceAccount) -> Token | NotPassed | TryLater:
        asked_at = self._db.clock()
        form = {
            "grant_type": "client_credentials",
            "client_id": who.client_id,
            "client_secret": who.client_secret,
        }
        try:
            async with asyncio.timeout(WAITS_SECONDS):
                status, said = await self._send(
                    self._outside.build_request("POST", TOKENS, data=form, headers=_PLAIN)
                )
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(error)
        told = json_object(said)
        if status in (400, 401, 403) and (why := _REFUSALS.get(str(told.get("error")))) is not None:
            return NotPassed(why)
        access, lives = told.get("access_token"), told.get("expires_in")
        bearer = str(told.get("token_type")).lower() == "bearer"
        usable = isinstance(access, str) and access.isascii() and access.isprintable() and access
        timed = isinstance(lives, int) and not isinstance(lives, bool) and 0 < lives <= _LONGEST
        if status != 200 or not (bearer and usable and timed):
            return _untold(status, "a token")
        return Token(
            cast(str, access),
            _scopes(str(told.get("scope") or "").split()),
            asked_at,
            asked_at + timedelta(seconds=cast(int, lives)),
        )

    async def _read(self, token: Token, path: str) -> tuple[int, object]:
        headers = {**_PLAIN, "Authorization": f"Bearer {token.access}"}
        return await self._send(self._outside.build_request("GET", f"{API}{path}", headers=headers))

    async def _send(self, request: httpx.Request) -> tuple[int, object]:
        answer = await self._outside.send(request, stream=True, follow_redirects=False)
        try:
            return answer.status_code, await json_of(answer)
        finally:
            await answer.aclose()


def _wiki(site_id: str) -> str:
    return f"/ex/confluence/{site_id}/wiki"


def _token(access: str, row: Mapping[str, Any]) -> Token:
    return Token(access, frozenset(row["scopes"]), row["token_got_at"], row["token_ends_at"])


_PLAIN: Final[Mapping[str, str]] = {"Accept": "application/json", "Accept-Encoding": "identity"}
_LONGEST: Final = 24 * 60 * 60
"""The longest an access token may say it lasts, in seconds."""


def can(scopes: Iterable[str]) -> str:
    """What a sign-in with this access may do, in plain words, for the settings history."""
    return "read pages and spaces" + (", and add or edit a page" if CHANGES in scopes else "")


def _may(scopes: frozenset[str]) -> str:
    more = sorted(s for s in scopes - READS - {CHANGES} if not s.startswith("read:"))
    words = f"Can {can(scopes)}."
    if more:
        return f"{words} Atlassian also gave it {_listed(more)}, which no workflow needs."
    return words if CHANGES in scopes else f"{words} Can’t change anything."


def _scopes(named: Iterable[object]) -> frozenset[str]:
    return frozenset(s for s in named if isinstance(s, str) and _SCOPE.fullmatch(s))


def _listed(names: list[str]) -> str:
    said = names[:_NAMES_SAID]
    if (left := len(names) - len(said)) > 0:
        said = [*said, f"{left} more"]
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def _account(said: object) -> Account | None:
    told = json_object(said)
    id_, name = told.get("accountId"), told.get("displayName") or told.get("publicName")
    if told.get("type") == "anonymous" or not isinstance(id_, str) or not id_:
        return None
    shown = " ".join(name.split())[:LONGEST_NAME] if isinstance(name, str) else ""
    return Account(id_, shown or None)


def _no_answer(error: Exception) -> TryLater:
    return TryLater(CERTIFICATE.format(name="Atlassian") if untrusted(error) else NO_ANSWER)


def _untold(status: int, what: str) -> TryLater:
    if status in (408, 429) or status >= 500:
        return TryLater(NO_ANSWER)
    log.warning("Atlassian's answer about %s can't be read, with status %s", what, status)
    return TryLater(UNCLEAR)
