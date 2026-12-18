"""The sign-ins platform-api keeps for systems that give no plain key (ADR 0071): Confluence Cloud,
with an Atlassian service account (build step 2) or a person's sign-in (step 8,
`sign_in_attempts`), and n8n's own Teams block, with a person's (step 13). n8n is lent the newest
token and gets nothing else of a sign-in (`PlatformKeys`, build step 3).

platform-api holds what it signs in with, sealed, and is the only one that gets an access token
with it. `SignIns.token` is the one way to a token, and it keeps the newest. Where to ask, what to
ask for and what the answers mean is each `Provider`'s own. Both of its hosts are called through
the client that vets each address as it connects (`VettedTransport`), and no redirect is followed,
so neither the secret nor a token is ever carried on to another place."""

import asyncio
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, cast

import httpx

from platform_api.db import Database, UnitOfWork
from platform_api.jira_format import json_object
from platform_api.orchestration.key_tests import (
    WAITS_SECONDS,
    NotPassed,
    TryLater,
    json_of,
    untrusted,
)
from platform_api.orchestration.keys_in_use import TokenEnd
from platform_api.orchestration.sign_in_atlassian import ATLASSIAN, wiki_of
from platform_api.orchestration.sign_in_microsoft import MICROSOFT
from platform_api.orchestration.sign_in_provider import (
    Found,
    PersonSignIn,
    Provider,
    ServiceAccount,
    SignInApp,
    Token,
    Who,
    listed,
)
from platform_api.orchestration.system_catalogue import day_of

PROVIDERS: Final[Mapping[str, Provider]] = {p.id: p for p in (ATLASSIAN, MICROSOFT)}

CANT_OPEN: Final = TryLater(
    "The platform can’t open the sign-in it keeps, so it can’t test it. Add it again."
)
SILENT_FOR: Final = timedelta(minutes=1)
"""How long PostgreSQL leaves a sign-in's row with a copy it hears nothing from."""


def provider_of(system: str) -> Provider | None:
    return next((p for p in PROVIDERS.values() if p.system == system), None)


def signing_in_at(system: str) -> Provider:
    """The provider of a system whose key is a sign-in."""
    provider = provider_of(system)
    assert provider is not None
    return provider


class Vault(Protocol):
    def seal(self, key: str) -> str: ...

    def open(self, sealed: str) -> str | None: ...


@dataclass(frozen=True)
class Returned:
    """What the provider's answer is swapped for tokens with."""

    code: str = field(repr=False)
    verifier: str = field(repr=False)
    returns_to: str
    may_change: bool = False
    """The Admin picked Read and change for this sign-in."""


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
    return None if opened is None else read_app(opened)


def written_app(app: SignInApp) -> str:
    ends = None if app.ends is None else [app.ends.said, app.ends.on and app.ends.on.isoformat()]
    return json.dumps([app.client_id, app.client_secret, ends])


def read_app(opened: str) -> SignInApp:
    """One kept before its secret's end was asked for holds only the pair."""
    client_id, client_secret, *more = json.loads(opened)
    said, on = more[0] if more and more[0] else (None, None)
    ends = None if said is None else TokenEnd(said, None if on is None else day_of(on))
    return SignInApp(client_id, client_secret, ends)


class SignIns:
    def __init__(self, db: Database, vault: Vault | None, outside: httpx.AsyncClient) -> None:
        self._db = db
        self._vault = vault
        self._outside = outside

    async def connect(
        self, provider: Provider, who: ServiceAccount, address: str
    ) -> SignedIn | NotPassed | TryLater:
        """Signs in with what an Admin filled in, and tests it. It keeps nothing."""
        token = await self._signed_in(provider, who, address)
        if not isinstance(token, Token):
            return token
        return await self._passing(provider, who, token, address)

    async def swap(
        self, provider: Provider, app: SignInApp, returned: Returned, address: str
    ) -> SignedIn | NotPassed | TryLater:
        """Swaps a code for tokens, once, and tests them. It keeps nothing."""
        asked_at = self._db.clock()
        told = await self._asked(
            provider,
            address,
            {
                "grant_type": "authorization_code",
                "client_id": app.client_id,
                "client_secret": app.client_secret,
                "code": returned.code,
                "redirect_uri": returned.returns_to,
                "code_verifier": returned.verifier,
            },
            provider.code_refusals,
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        token, refresh = _token_told(provider, told, asked_at), told.get("refresh_token")
        if token is None or not _sendable(refresh):
            return provider.untold(200, "the tokens")
        who = PersonSignIn(cast(str, refresh), returned.may_change, token.answered)
        return await self._passing(provider, who, token, address)

    async def _passing(
        self, provider: Provider, who: Who, token: Token, address: str
    ) -> SignedIn | NotPassed | TryLater:
        found = await self.test(provider, token, address, who)
        if isinstance(found, Found) and isinstance(who, PersonSignIn):
            if found.account is None:
                return TryLater(provider.whose)
            if missing := sorted(provider.asks(may_change=who.may_change) - found.scopes):
                lacks = provider.way_of(who).access_missing
                return NotPassed(lacks.format(missing=listed(missing)))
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

        While the provider doesn't answer, the kept token serves until it ends. Once it has
        refused the sign-in, only an answer to `anew` gives a token again: someone may have
        withdrawn the sign-in on purpose (ADR 0071, section 7).

        The sign-in's own row is locked while the provider is asked, so the copies of platform-api
        never ask at once, and the one that waited finds the token the other got. Never call this
        while holding the key lock: no copy holds both (ADR 0071, section 1, point 4).

        The answer for a person's sign-in holds its next refresh token, told once. At Atlassian the
        old one works for 10 more minutes, and at Microsoft for longer. So `renewing_at` is kept
        before the provider is asked, and the old token is kept until the new one is saved over
        it. When the answer is lost, by a silence or a stop, the next call asks again with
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
                who = _read_back(held)
                kept = _token(access, row, who)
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
                provider, address = await self._at(uow, key)
                got = await self._anew(uow, provider, who, address)
                match got:
                    case Renewed(token=Token() as token, who=who):
                        token = replace(
                            token, scopes=provider.counted(who, token.scopes or kept.scopes)
                        )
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

    async def _at(self, uow: UnitOfWork, key: str) -> tuple[Provider, str]:
        """Read once the sign-in's row is locked, so it is the place saved with that sign-in."""
        row = await (
            await uow.conn.execute(
                "SELECT system, address FROM orchestration.system_keys WHERE id = %s", (key,)
            )
        ).fetchone()
        assert row is not None
        return signing_in_at(row["system"]), row["address"]

    async def _anew(
        self, uow: UnitOfWork, provider: Provider, who: Who, address: str
    ) -> Renewed | NotPassed | TryLater:
        match who:
            case ServiceAccount():
                got = await self._signed_in(provider, who, address)
                return Renewed(got, who) if isinstance(got, Token) else got
            case PersonSignIn():
                assert self._vault is not None
                app = await app_kept(uow, self._vault, provider.id)
                if app is None:
                    return CANT_OPEN
                return await self._refreshed(provider, app, who, address)

    async def _refreshed(
        self, provider: Provider, app: SignInApp, who: PersonSignIn, address: str
    ) -> Renewed | NotPassed | TryLater:
        asked_at = self._db.clock()
        told = await self._asked(
            provider,
            address,
            {
                "grant_type": "refresh_token",
                "client_id": app.client_id,
                "client_secret": app.client_secret,
                "refresh_token": who.refresh_token,
            },
            provider.refresh_refusals,
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        # RFC 6749, section 6: an answer that names no new refresh token leaves the old one good.
        token = _token_told(provider, told, asked_at)
        refresh = told.get("refresh_token", who.refresh_token)
        if not _sendable(refresh):
            return provider.untold(200, "the new tokens")
        # The old refresh token may be used up even when the access token beside the new one can't
        # be used, so the new one is kept all the same.
        renewed = replace(who, refresh_token=cast(str, refresh))
        if token is None:
            return Renewed(provider.untold(200, "the new token"), renewed)
        token = replace(token, answered=token.answered or who.answered)
        return Renewed(token, replace(renewed, answered=token.answered))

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
        if row is None or row["site_id"] is None:
            return None
        return f"{ATLASSIAN.api}{wiki_of(row['site_id'])}"

    def client_of(self, sealed: str) -> str | None:
        """The client ID in what the platform signs in with, or None when a person signed in or it
        can't be opened."""
        who = self.who_kept(sealed)
        return who.client_id if isinstance(who, ServiceAccount) else None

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
        access, who = self._vault.open(row["token_sealed"]), self.who_kept(row["sealed"])
        return None if access is None or who is None else _token(access, row, who)

    async def test(
        self, provider: Provider, token: Token, address: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        """Whether the token reads the system at `address`."""

        async def read(path: str) -> tuple[int, object]:
            headers = {**_PLAIN, "Authorization": f"Bearer {token.access}"}
            asked = self._outside.build_request("GET", f"{provider.api}{path}", headers=headers)
            return await self._send(asked)

        try:
            async with asyncio.timeout(WAITS_SECONDS):
                return await provider.tested(read, token, address, who)
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(provider, error)

    async def _signed_in(
        self, provider: Provider, who: ServiceAccount, address: str
    ) -> Token | NotPassed | TryLater:
        asked_at = self._db.clock()
        told = await self._asked(
            provider,
            address,
            {
                "grant_type": "client_credentials",
                "client_id": who.client_id,
                "client_secret": who.client_secret,
            },
            provider.refusals,
        )
        if isinstance(told, NotPassed | TryLater):
            return told
        return _token_told(provider, told, asked_at) or provider.untold(200, "a token")

    async def _asked(
        self,
        provider: Provider,
        address: str,
        asked: Mapping[str, str],
        refusals: Mapping[str, str],
    ) -> Mapping[str, object] | NotPassed | TryLater:
        request = self._outside.build_request(
            "POST", provider.tokens(address), headers=_PLAIN, **provider.body(asked)
        )
        try:
            async with asyncio.timeout(WAITS_SECONDS):
                status, said = await self._send(request)
        except (TimeoutError, httpx.HTTPError) as error:
            return _no_answer(provider, error)
        told = json_object(said)
        if status in (400, 401, 403) and (why := refusals.get(str(told.get("error")))) is not None:
            return NotPassed(why)
        return told if status == 200 else provider.untold(status, "a token")

    async def _send(self, request: httpx.Request) -> tuple[int, object]:
        answer = await self._outside.send(request, stream=True, follow_redirects=False)
        try:
            return answer.status_code, await json_of(answer)
        finally:
            await answer.aclose()


def _written(who: Who) -> str:
    match who:
        case ServiceAccount(client_id, client_secret):
            return json.dumps({"clientId": client_id, "clientSecret": client_secret})
        case PersonSignIn(refresh_token, may_change, answered):
            return json.dumps(
                {
                    "refreshToken": refresh_token,
                    "mayChange": may_change,
                    "answered": sorted(answered),
                }
            )


def _read_back(opened: str) -> Who:
    held = json.loads(opened)
    if "refreshToken" in held:
        return PersonSignIn(
            held["refreshToken"],
            held.get("mayChange", False),
            frozenset(held.get("answered", ())),
        )
    return ServiceAccount(held["clientId"], held["clientSecret"])


def _sendable(value: object) -> bool:
    return isinstance(value, str) and value != "" and value.isascii() and value.isprintable()


def _token_told(provider: Provider, told: Mapping[str, object], asked_at: datetime) -> Token | None:
    access, lives = told.get("access_token"), told.get("expires_in")
    bearer = str(told.get("token_type")).lower() == "bearer"
    timed = isinstance(lives, int) and not isinstance(lives, bool) and 0 < lives <= _LONGEST
    if not (bearer and _sendable(access) and timed):
        return None
    scopes = provider.scopes_in(told.get("scope"))
    ends_at = asked_at + timedelta(seconds=cast(int, lives))
    return Token(cast(str, access), scopes, asked_at, ends_at, answered=scopes)


def _token(access: str, row: Mapping[str, Any], who: Who) -> Token:
    answered = who.answered if isinstance(who, PersonSignIn) else frozenset[str]()
    scopes = frozenset[str](row["scopes"])
    return Token(access, scopes, row["token_got_at"], row["token_ends_at"], answered)


_PLAIN: Final[Mapping[str, str]] = {"Accept": "application/json", "Accept-Encoding": "identity"}
_LONGEST: Final = 24 * 60 * 60
"""The longest an access token may say it lasts, in seconds."""


def _no_answer(provider: Provider, error: Exception) -> TryLater:
    said = untrusted(error)
    return TryLater(provider.no_answer if said is None else said.format(name=provider.name))
