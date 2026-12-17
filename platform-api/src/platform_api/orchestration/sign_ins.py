"""The sign-ins platform-api keeps for systems that give no plain key (ADR 0071). Today that is
Confluence Cloud, with an Atlassian service account (build step 2) or a person's sign-in (step 8,
`sign_in_attempts`). n8n is lent the newest token and gets nothing else of a sign-in
(`PlatformKeys`, build step 3).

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
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast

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
from platform_api.orchestration.live_check_lines import ADDS_AND_EDITS_PAGES
from platform_api.orchestration.platform_addresses import host_of

log = logging.getLogger(__name__)

TOKENS: Final = "https://auth.atlassian.com/oauth/token"
API: Final = "https://api.atlassian.com"
ATLASSIAN: Final[Literal["atlassian"]] = "atlassian"
"""The provider's id, as the app set up there is kept under it (`sign_in_attempts`)."""

READS: Final = frozenset(
    {"read:page:confluence", "read:space:confluence", "read:content-details:confluence"}
)
"""The access every sign-in needs (ADR 0071, section 6)."""
CHANGES: Final = ADDS_AND_EDITS_PAGES
"""What Read and change adds. A person's sign-in asks for no other."""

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
SIGN_IN_AGAIN: Final = "The sign-in has ended. Sign in again."
WHOSE: Final = (
    "Atlassian didn’t say which account signed in, so nothing was changed. Try again in a few "
    "minutes."
)
CODE_REFUSED: Final = "Atlassian didn’t take this sign-in. Start again."
APP_REFUSED: Final = (
    "Atlassian didn’t accept the app’s client ID with its client secret. Copy both again from the "
    "app’s Settings page there."
)


@dataclass(frozen=True)
class Way:
    """How a sign-in connects, and the words its test says when it finds something wrong."""

    said: str
    """As the settings history names it (`systems_history`)."""
    no_such_site: str
    access_missing: str
    not_let_in: str
    no_space: str
    ends_there: str
    """Where a person ends it at the provider, since nothing here can (ADR 0080)."""


BY_SERVICE_ACCOUNT: Final = Way(
    "with a service account",
    "The service account can’t reach {host}{others} Check the address, or give the account access "
    "to this site.",
    "The service account’s credentials lack {missing}. Make new ones at Atlassian with that "
    "access too.",
    "Confluence at {host} doesn’t let the service account in. Give the account access to "
    "Confluence there, then test again.",
    "The service account sees no space at {host}. Give it the spaces workflows need, then test "
    "again.",
    "The service account’s credential still works at Atlassian. An Atlassian admin revokes it "
    "under Service accounts.",
)
BY_PERSON: Final = Way(
    "with a person’s sign-in",
    "The account you signed in with can’t reach {host}{others} Check the address, or sign in with "
    "another account.",
    "The sign-in lacks {missing}. Add that access to the app at Atlassian, then sign in again.",
    "Confluence at {host} doesn’t let this account in. Sign in with an account that can use it.",
    "This account sees no space at {host}. Give it the spaces workflows need, then sign in again.",
    "Atlassian still lists our app. The person who signed in as {account} removes it under "
    "Connected apps in their Atlassian account.",
)
_REFUSALS: Final[Mapping[str, str]] = {
    "invalid_client": PAIR_REFUSED,
    "access_denied": PAIR_REFUSED,
    "unauthorized_client": NOT_A_SERVICE_ACCOUNT,
    "invalid_scope": NO_ACCESS_GIVEN,
}
"""RFC 6749, section 5.2, and the `access_denied` Atlassian's sign-in host gives. Atlassian's own
docs name none, so a person checks them against a real account."""
_CODE_REFUSALS: Final[Mapping[str, str]] = {
    "invalid_grant": CODE_REFUSED,
    "invalid_client": APP_REFUSED,
    "access_denied": APP_REFUSED,
    "unauthorized_client": APP_REFUSED,
}
_REFRESH_REFUSALS: Final[Mapping[str, str]] = {**_CODE_REFUSALS, "invalid_grant": SIGN_IN_AGAIN}
"""Only `invalid_grant` says the sign-in is over. Any other says the app's secret is wrong, and the
sign-in works again once an Admin puts that right."""
STAYS_SIGNED_IN: Final = "offline_access"
"""What Atlassian calls the right to a refresh token. It opens nothing in Confluence."""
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
class PersonSignIn:
    """A person signed in, as a shared account should (ADR 0071, section 2)."""

    refresh_token: str = field(repr=False)
    may_change: bool = False
    """The Admin picked Read and change. Whatever else the provider gives counts for nothing."""

    @property
    def asks(self) -> frozenset[str]:
        return READS | {CHANGES} if self.may_change else READS


type Who = ServiceAccount | PersonSignIn


@dataclass(frozen=True)
class SignInApp:
    """The app an Admin registered at the provider (ADR 0071, section 3)."""

    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class Returned:
    """What the provider's answer is swapped for tokens with."""

    code: str = field(repr=False)
    verifier: str = field(repr=False)
    returns_to: str
    may_change: bool = False
    """The Admin picked Read and change for this sign-in."""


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

    who: Who
    token: Token
    found: Found


@dataclass(frozen=True)
class Renewed:
    """A new token, or why there is none to use, with what the platform signs in with next time."""

    token: Token | TryLater
    who: Who


async def app_kept(uow: UnitOfWork, vault: Vault, provider: str) -> SignInApp | None:
    """The app set up at the provider, or None when there is none or it can't be opened."""
    row = await (
        await uow.conn.execute(
            "SELECT sealed FROM orchestration.sign_in_apps WHERE provider = %s", (provider,)
        )
    ).fetchone()
    opened = None if row is None else vault.open(row["sealed"])
    return None if opened is None else SignInApp(*json.loads(opened))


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
        return await self._passing(who, token, address)

    async def swap(
        self, app: SignInApp, returned: Returned, address: str
    ) -> SignedIn | NotPassed | TryLater:
        """Swaps a code for tokens, once, and tests them. It keeps nothing."""
        asked_at = self._db.clock()
        told = await self._asked(
            self._outside.build_request(
                "POST",
                TOKENS,
                json={
                    "grant_type": "authorization_code",
                    "client_id": app.client_id,
                    "client_secret": app.client_secret,
                    "code": returned.code,
                    "redirect_uri": returned.returns_to,
                    "code_verifier": returned.verifier,
                },
                headers=_PLAIN,
            ),
            _CODE_REFUSALS,
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        token, refresh = _token_told(told, asked_at), told.get("refresh_token")
        if token is None or not _sendable(refresh):
            return _untold(200, "the tokens")
        who = PersonSignIn(cast(str, refresh), returned.may_change)
        return await self._passing(who, token, address)

    async def _passing(
        self, who: Who, token: Token, address: str
    ) -> SignedIn | NotPassed | TryLater:
        found = await self.test(token, address, who)
        if isinstance(found, Found) and isinstance(who, PersonSignIn):
            if found.account is None:
                return TryLater(WHOSE)
            if missing := sorted(who.asks - found.scopes):
                return NotPassed(way_of(who).access_missing.format(missing=_listed(missing)))
        return SignedIn(who, token, found) if isinstance(found, Found) else found

    async def keep(self, uow: UnitOfWork, key: str, signed: SignedIn) -> None:
        assert self._vault is not None
        token = signed.token
        await uow.conn.execute(
            "INSERT INTO orchestration.system_sign_ins"
            " (key_id, sealed, scopes, token_sealed, token_got_at, token_ends_at, site_id,"
            " sign_in_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (key_id) DO UPDATE SET sealed = EXCLUDED.sealed,"
            " scopes = EXCLUDED.scopes, token_sealed = EXCLUDED.token_sealed,"
            " token_got_at = EXCLUDED.token_got_at, token_ends_at = EXCLUDED.token_ends_at,"
            " refused = NULL, site_id = EXCLUDED.site_id, sign_in_id = EXCLUDED.sign_in_id,"
            " renewing_at = NULL",
            (
                key,
                self._vault.seal(_written(signed.who)),
                sorted(signed.found.scopes),
                self._vault.seal(token.access),
                token.got_at,
                token.ends_at,
                signed.found.site_id,
                secrets.token_hex(8),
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
        while holding the key lock: no copy holds both (ADR 0071, section 1, point 4).

        Asking for a person's sign-in uses its refresh token up, and the answer holds the next
        one, which Atlassian tells once. The old one works for 10 more minutes. So `renewing_at`
        is kept before Atlassian is asked, and the old token is kept until the new one is saved
        over it. When the answer is lost, by a silence or a stop, the next call asks again with
        the old one, however fresh the access token is."""
        if self._vault is None:
            return CANT_OPEN
        for noted in (False, True):
            async with self._db.transaction("orchestration") as uow:
                row = await self._locked(uow, key)
                if row is None:
                    return None
                held = self._vault.open(row["sealed"])
                access = self._vault.open(row["token_sealed"])
                if held is None or access is None:
                    return CANT_OPEN
                who, kept = _read_back(held), _token(access, row)
                renewing = row["renewing_at"] is not None
                if not renewing and (noted or not anew):
                    if row["refused"] is not None:
                        return NotPassed(row["refused"])
                    if noted or kept.lasts(self._db.clock()):
                        return kept
                if isinstance(who, PersonSignIn) and not renewing:
                    await uow.conn.execute(
                        "UPDATE orchestration.system_sign_ins SET renewing_at = %s"
                        " WHERE key_id = %s",
                        (uow.now, key),
                    )
                    continue
                got = await self._anew(uow, who)
                match got:
                    case Renewed(token=Token() as token, who=who):
                        token = replace(token, scopes=_counted(who, token.scopes or kept.scopes))
                        await self._renewed(uow, key, token, who)
                        return token
                    case NotPassed(words=words):
                        await uow.conn.execute(
                            "UPDATE orchestration.system_sign_ins SET refused = %s,"
                            " renewing_at = NULL WHERE key_id = %s",
                            (words, key),
                        )
                    case Renewed(who=who):
                        await uow.conn.execute(
                            "UPDATE orchestration.system_sign_ins SET sealed = %s"
                            " WHERE key_id = %s",
                            (self._vault.seal(_written(who)), key),
                        )
                    case TryLater():
                        pass
                told = got.token if isinstance(got, Renewed) else got
                usable = row["refused"] is None and kept.ends_at > self._db.clock()
                if isinstance(told, TryLater) and usable and not anew:
                    return kept
                return told
        raise AssertionError("the second turn always answers")

    async def _locked(self, uow: UnitOfWork, key: str) -> dict[str, Any] | None:
        await uow.conn.execute(
            "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
            (f"{SILENT_FOR // timedelta(milliseconds=1)}ms",),
        )
        return await (
            await uow.conn.execute(
                "SELECT * FROM orchestration.system_sign_ins WHERE key_id = %s FOR UPDATE", (key,)
            )
        ).fetchone()

    async def _anew(self, uow: UnitOfWork, who: Who) -> Renewed | NotPassed | TryLater:
        match who:
            case ServiceAccount():
                got = await self._signed_in(who)
                return Renewed(got, who) if isinstance(got, Token) else got
            case PersonSignIn():
                assert self._vault is not None
                app = await app_kept(uow, self._vault, ATLASSIAN)
                return CANT_OPEN if app is None else await self._refreshed(app, who)

    async def _refreshed(self, app: SignInApp, who: PersonSignIn) -> Renewed | NotPassed | TryLater:
        asked_at = self._db.clock()
        told = await self._asked(
            self._outside.build_request(
                "POST",
                TOKENS,
                json={
                    "grant_type": "refresh_token",
                    "client_id": app.client_id,
                    "client_secret": app.client_secret,
                    "refresh_token": who.refresh_token,
                },
                headers=_PLAIN,
            ),
            _REFRESH_REFUSALS,
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        # RFC 6749, section 6: an answer that names no new refresh token leaves the old one good.
        token, refresh = _token_told(told, asked_at), told.get("refresh_token", who.refresh_token)
        if not _sendable(refresh):
            return _untold(200, "the new tokens")
        # The old refresh token is used up even when the access token beside the new one can't be
        # used, so the new one is kept all the same.
        usable = token or _untold(200, "the new token")
        return Renewed(usable, replace(who, refresh_token=cast(str, refresh)))

    async def _renewed(self, uow: UnitOfWork, key: str, token: Token, who: Who) -> None:
        assert self._vault is not None
        await uow.conn.execute(
            "UPDATE orchestration.system_sign_ins SET sealed = %s, token_sealed = %s,"
            " token_got_at = %s, token_ends_at = %s, scopes = %s, refused = NULL,"
            " renewing_at = NULL WHERE key_id = %s",
            (
                self._vault.seal(_written(who)),
                self._vault.seal(token.access),
                token.got_at,
                token.ends_at,
                sorted(token.scopes),
                key,
            ),
        )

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
        """The client ID in what the platform signs in with, or None when a person signed in or it
        can't be opened."""
        who = self.who_kept(sealed)
        return who.client_id if isinstance(who, ServiceAccount) else None

    def way_kept(self, sealed: str) -> Way:
        return way_of(self.who_kept(sealed))

    def who_kept(self, sealed: str) -> Who | None:
        opened = None if self._vault is None else self._vault.open(sealed)
        return None if opened is None else _read_back(opened)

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

    async def test(
        self, token: Token, address: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        """Whether the token reads Confluence at the one site `address` names."""
        host = host_of(address) or ""
        try:
            async with asyncio.timeout(WAITS_SECONDS):
                return await self._tested(token, host, who)
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(error)

    async def _tested(
        self, token: Token, host: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        way = way_of(who)
        status, said = await self._read(token, "/oauth/token/accessible-resources")
        if status != 200 or not isinstance(said, list):
            return _untold(status, "the sites")
        sites = [json_object(site) for site in json_list(cast(object, said))]
        reached = {found: site for site in sites if (found := host_of(str(site.get("url"))))}
        others = sorted(reached.keys() - {host})
        if host not in reached:
            also = f". It can reach {_listed(others)}." if others else " or any other site."
            return NotPassed(way.no_such_site.format(host=host, others=also))
        # Atlassian may list a site once for each product, with that product's access.
        here = [site for site in sites if host_of(str(site.get("url"))) == host]
        given = token.scopes or _scopes(
            name for site in here for name in json_list(site.get("scopes"))
        )
        scopes = _counted(who, given)
        if missing := sorted(READS - scopes):
            return NotPassed(way.access_missing.format(missing=_listed(missing)))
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
            return NotPassed(way.not_let_in.format(host=host))
        listed = json_object(spaces).get("results")
        if status != 200 or not isinstance(listed, list):
            return _untold(status, "a space")
        if not listed:
            return NotPassed(way.no_space.format(host=host))
        also = f" It also reaches {_listed(others)}." if others else ""
        return Found(account, scopes, _may(scopes, given) + also, site_id)

    async def _signed_in(self, who: ServiceAccount) -> Token | NotPassed | TryLater:
        asked_at = self._db.clock()
        form = {
            "grant_type": "client_credentials",
            "client_id": who.client_id,
            "client_secret": who.client_secret,
        }
        told = await self._asked(
            self._outside.build_request("POST", TOKENS, data=form, headers=_PLAIN), _REFUSALS
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        return _token_told(told, asked_at) or _untold(200, "a token")

    async def _asked(
        self, request: httpx.Request, refusals: Mapping[str, str]
    ) -> Mapping[str, object] | NotPassed | TryLater:
        try:
            async with asyncio.timeout(WAITS_SECONDS):
                status, said = await self._send(request)
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(error)
        told = json_object(said)
        if status in (400, 401, 403) and (why := refusals.get(str(told.get("error")))) is not None:
            return NotPassed(why)
        return told if status == 200 else _untold(status, "a token")

    async def _read(self, token: Token, path: str) -> tuple[int, object]:
        headers = {**_PLAIN, "Authorization": f"Bearer {token.access}"}
        return await self._send(self._outside.build_request("GET", f"{API}{path}", headers=headers))

    async def _send(self, request: httpx.Request) -> tuple[int, object]:
        answer = await self._outside.send(request, stream=True, follow_redirects=False)
        try:
            return answer.status_code, await json_of(answer)
        finally:
            await answer.aclose()


def way_of(who: Who | None) -> Way:
    return BY_PERSON if isinstance(who, PersonSignIn) else BY_SERVICE_ACCOUNT


def _counted(who: Who | None, given: frozenset[str]) -> frozenset[str]:
    """The access of a sign-in the platform counts on: for a person's, only what the Admin picked,
    and for a service account, all its provider gave."""
    return given & who.asks if isinstance(who, PersonSignIn) else given


def changes_in(scopes: Iterable[str]) -> frozenset[str]:
    """The access that does more than read."""
    return frozenset(s for s in scopes if not s.startswith("read:"))


def _written(who: Who) -> str:
    match who:
        case ServiceAccount(client_id, client_secret):
            return json.dumps({"clientId": client_id, "clientSecret": client_secret})
        case PersonSignIn(refresh_token, may_change):
            return json.dumps({"refreshToken": refresh_token, "mayChange": may_change})


def _read_back(opened: str) -> Who:
    held = json.loads(opened)
    if "refreshToken" in held:
        return PersonSignIn(held["refreshToken"], held.get("mayChange", False))
    return ServiceAccount(held["clientId"], held["clientSecret"])


def _sendable(value: object) -> bool:
    return isinstance(value, str) and value != "" and value.isascii() and value.isprintable()


def _token_told(told: Mapping[str, object], asked_at: datetime) -> Token | None:
    access, lives = told.get("access_token"), told.get("expires_in")
    bearer = str(told.get("token_type")).lower() == "bearer"
    timed = isinstance(lives, int) and not isinstance(lives, bool) and 0 < lives <= _LONGEST
    if not (bearer and _sendable(access) and timed):
        return None
    return Token(
        cast(str, access),
        _scopes(str(told.get("scope") or "").split()) - {STAYS_SIGNED_IN},
        asked_at,
        asked_at + timedelta(seconds=cast(int, lives)),
    )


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


def _may(scopes: frozenset[str], given: frozenset[str]) -> str:
    more = sorted(changes_in(given) - {CHANGES}.intersection(scopes))
    words = f"Can {can(scopes)}."
    if more:
        unused = "" if changes_in(given) <= scopes else ", which no workflow may use"
        return f"{words} Atlassian also gave it {_listed(more)}{unused}."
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
