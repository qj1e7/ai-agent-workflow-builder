"""An Admin signs in to a system in our app (ADR 0071, sections 3 and 4, build step 8).

The shape is one attempt, a row named by a hash of its random `state`:

    open       waits for the provider's answer, and holds the sealed PKCE verifier
    finishing  one finish took it, so it holds nothing
    asking     signed in, and waits for a yes to move the system, holding the sealed tokens

Every other end deletes the row: saved, refused, cancelled, started again, or its 10 minutes
passed. `_TAKE` is the one statement that uses an attempt up. It works only for the person who
started it, with the same person really acting, at the same provider, and in time, so of two
finishes at once one wins. The save deletes the row in its own transaction, so an attempt that
ended meanwhile saves nothing.

The provider's addresses and the address it sends people back to come from PROVIDERS and
PUBLIC_BASE_URL, never from a request. A code, a state, a verifier, a token or the app's secret is
never in an answer, a log line, an error or the settings history."""

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Final, Literal, cast
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration.asks_first import Asking, AsksFirst, LiveUses
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.key_tests import Account, NotPassed, Passed, TryLater
from platform_api.orchestration.n8n_credentials import PlatformKeys, SigningIn
from platform_api.orchestration.service import RolesNow
from platform_api.orchestration.sign_in_provider import (
    STAYS_SIGNED_IN,
    Found,
    PersonSignIn,
    Provider,
    SignInApp,
    Token,
)
from platform_api.orchestration.sign_ins import (
    Returned,
    SignedIn,
    Vault,
    app_kept,
    written_app,
)
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    Place,
    Refused,
    SignInForm,
    SystemId,
    at_its_address,
    form_of,
    place_of,
    sign_in_of,
    site_of,
)
from platform_api.orchestration.system_keys import DAY_PASSED, CantKeep, NotAnAdmin
from platform_api.orchestration.systems_history import LineKind, systems_line
from platform_api.shared import TEAM_TIME_ZONE, Principal, may_change_settings, real_of

log = logging.getLogger(__name__)

OFFERED: Final = True
"""Whether the form offers signing in at all. While it doesn't, the routes refuse it too
(`sign_in_http`)."""
LASTS: Final = timedelta(minutes=10)
SWEEP_EVERY: Final = timedelta(minutes=1)

CANT_USE: Final = "This sign-in can’t be used. Start again."
"""All a refused finish ever says. The log has the reason."""
NO_APP: Final = "Set up the app at {provider} first."
NOT_HERE: Final = "Signing in with {provider} works only for an address at {at}."
NOT_AN_APP: Final = "Fill in the app’s client ID and client secret, each as one line."

NO_SECRET_END: Final = "Say when the client secret ends first."


@dataclass(frozen=True)
class AppNow:
    set_by: str
    set_at: datetime


@dataclass(frozen=True)
class Started:
    address: str = field(repr=False)
    """The provider's page the person signs in on. It carries the state."""


@dataclass(frozen=True)
class Connected:
    system: SystemId


@dataclass(frozen=True)
class CantUse:
    words: str = CANT_USE


@dataclass(frozen=True)
class _Taken:
    provider: Provider
    state_hash: str
    system: SystemId
    address: str
    may_change: bool
    held: str = field(repr=False)


_TAKE: Final = """
    UPDATE orchestration.sign_in_attempts t SET state = 'finishing', sealed = NULL
    FROM (
        SELECT state_hash, sealed FROM orchestration.sign_in_attempts
        WHERE state_hash = %(state_hash)s AND state = %(state)s AND provider = %(provider)s
          AND started_by = %(by)s AND started_by_real IS NOT DISTINCT FROM %(by_real)s
          AND ends_at > %(now)s
        FOR UPDATE
    ) was
    WHERE t.state_hash = was.state_hash
    RETURNING t.system, t.address, t.may_change, was.sealed
"""


class SignInAttempts:
    def __init__(
        self,
        db: Database,
        keys: PlatformKeys,
        vault: Vault | None,
        people: RolesNow,
        public_base_url: str,
        uses: LiveUses,
        *,
        offered: bool = OFFERED,
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
    ) -> None:
        self._db = db
        self._keys = keys
        self._vault = vault
        self._people = people
        self._base = public_base_url.rstrip("/")
        self._uses = uses
        self.offered = offered
        self._time_zone = time_zone

    def returns_to(self, provider: Provider) -> str:
        return f"{self._base}{provider.returns_to}"

    async def app_now(self, provider: Provider) -> AppNow | None:
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT a.set_at, p.display FROM orchestration.sign_in_apps a"
                    " LEFT JOIN orchestration.people p ON p.id = a.set_by WHERE a.provider = %s",
                    (provider.id,),
                )
            ).fetchone()
        return None if row is None else AppNow(row["display"] or "Someone", row["set_at"])

    async def set_app(
        self, provider: Provider, given: SignInApp, person: Principal
    ) -> AppNow | Refused | NotAnAdmin | CantKeep:
        """Keeps the app the team registered. Only a sign-in can test it. The history names no
        client ID, as a secret may have been pasted there by mistake."""
        if self._vault is None:
            return CantKeep()
        ends = given.ends if provider.secret_ends else None
        app = SignInApp(given.client_id.strip(), given.client_secret.strip(), ends)
        pair = (app.client_id, app.client_secret)
        if not all(v and v.isascii() and v.isprintable() for v in pair):
            return Refused(NOT_AN_APP)
        if provider.secret_ends and (ends is None or (ends.said == "day") != (ends.on is not None)):
            return Refused(NO_SECRET_END)
        today = self._db.clock().astimezone(self._time_zone).date()
        if ends is not None and ends.on is not None and ends.on < today:
            return Refused(DAY_PASSED)
        async with self._db.transaction("orchestration") as uow:
            if not await self._is_admin(uow, person):
                return NotAnAdmin()
            kept = await (
                await uow.conn.execute(
                    "INSERT INTO orchestration.sign_in_apps (provider, sealed, set_by, set_at)"
                    " VALUES (%s, %s, %s, %s)"
                    " ON CONFLICT (provider) DO UPDATE SET sealed = EXCLUDED.sealed,"
                    " set_by = EXCLUDED.set_by, set_at = EXCLUDED.set_at"
                    " RETURNING (xmax = 0) AS added",
                    (provider.id, self._vault.seal(written_app(app)), person.user_id, uow.now),
                )
            ).fetchone()
            # The provider gave each code on its way to the app from before.
            await uow.conn.execute(
                "DELETE FROM orchestration.sign_in_attempts WHERE provider = %s", (provider.id,)
            )
            # A sign-in this app's old secret stopped is tried again with the new one.
            await uow.conn.execute(
                "UPDATE orchestration.system_sign_ins SET renewing_at = %s WHERE refused = %s",
                (uow.now, provider.app_refused),
            )
            if ends is not None:
                await uow.conn.execute(
                    "UPDATE orchestration.system_keys SET token_ends = %s, token_ends_on = %s"
                    " WHERE system = %s AND source = 'sign_in'",
                    (ends.said, ends.on, provider.system),
                )
            added = kept is not None and kept["added"]
            line = systems_line(
                LineKind.SIGN_IN_APP_SET_UP if added else LineKind.SIGN_IN_APP_CHANGED,
                system=CATALOGUE[provider.system].name,
            )
            await _history.record_systems_change(
                uow, person.user_id, line, changed_by_real=real_of(person)
            )
            now = uow.now
        log.info("%s set the app for signing in at %s", _named(person), provider.name)
        return AppNow(person.display, now)

    async def start(
        self, provider: Provider, address: str, person: Principal, *, may_change: bool = False
    ) -> Started | Refused | NotAnAdmin | CantKeep:
        """`may_change` is the Admin's choice of Read and change over Read, and the provider is
        asked for no more than that (ADR 0071, section 6)."""
        if self._vault is None:
            return CantKeep()
        site = _site(provider, address)
        if isinstance(site, Refused):
            return site
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        async with self._db.transaction("orchestration") as uow:
            if not await self._is_admin(uow, person):
                return NotAnAdmin()
            app = await self._app(uow, provider)
            if app is None:
                return Refused(NO_APP.format(provider=provider.name))
            await uow.conn.execute(
                "INSERT INTO orchestration.sign_in_attempts (state_hash, provider, system,"
                " address, may_change, started_by, started_by_real, state, sealed, ends_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', %s, %s)"
                " ON CONFLICT (system, started_by) DO UPDATE SET"
                " state_hash = EXCLUDED.state_hash, provider = EXCLUDED.provider,"
                " address = EXCLUDED.address, may_change = EXCLUDED.may_change,"
                " started_by_real = EXCLUDED.started_by_real,"
                " state = EXCLUDED.state, sealed = EXCLUDED.sealed, ends_at = EXCLUDED.ends_at",
                (
                    _hash(state),
                    provider.id,
                    provider.system,
                    site.address,
                    may_change,
                    person.user_id,
                    real_of(person),
                    self._vault.seal(verifier),
                    uow.now + LASTS,
                ),
            )
        log.info("%s started to sign in at %s", _named(person), provider.name)
        wants = sorted(provider.asks(may_change=may_change))
        asks = {
            **provider.asks_there,
            "client_id": app.client_id,
            "scope": " ".join((*wants, STAYS_SIGNED_IN)),
            "redirect_uri": self.returns_to(provider),
            "state": state,
            "response_type": "code",
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
        }
        return Started(f"{provider.page(site.address)}?{urlencode(asks)}")

    async def finish(
        self, provider: Provider, state: str, code: str, person: Principal
    ) -> Connected | AsksFirst | CantUse | NotPassed | TryLater | NotAnAdmin:
        async with self._db.transaction("orchestration") as uow:
            if not await self._is_admin(uow, person):
                return NotAnAdmin()
            taken = await self._take(uow, provider, state, "open", person)
            app = await self._app(uow, provider)
        verifier = None if taken is None else self._opened(taken.held)
        if taken is None or app is None or verifier is None:
            return CantUse()
        returned = Returned(code, verifier, self.returns_to(provider), taken.may_change)
        signed = await self._keys.sign_ins.swap(provider, app, returned, taken.address)
        if isinstance(signed, NotPassed):
            await self._keys.sign_in_refused(_signing(taken, person), provider.person)
        if not isinstance(signed, SignedIn):
            await self._end(taken)
            return signed
        return await self._save(taken, signed, None, person)

    async def move(
        self, provider: Provider, state: str, person: Principal
    ) -> Connected | AsksFirst | CantUse | NotPassed | TryLater | NotAnAdmin:
        """The Admin's yes to the question `finish` asked. It is asked again when its answer changed
        meanwhile: someone moved the system, or other live workflows would pause."""
        async with self._db.transaction("orchestration") as uow:
            if not await self._is_admin(uow, person):
                return NotAnAdmin()
            taken = await self._take(uow, provider, state, "asking", person)
        held = None if taken is None else self._opened(taken.held)
        if taken is None or held is None:
            return CantUse()
        signed, yes = _read_back(held)
        return await self._save(taken, signed, yes, person)

    async def cancel(self, provider: Provider, state: str, person: Principal) -> None:
        async with self._db.transaction("orchestration") as uow:
            ended = await uow.conn.execute(
                "DELETE FROM orchestration.sign_in_attempts WHERE state_hash = %s"
                " AND provider = %s AND started_by = %s"
                " AND started_by_real IS NOT DISTINCT FROM %s",
                (_hash(state), provider.id, person.user_id, real_of(person)),
            )
        if ended.rowcount:
            log.info("%s cancelled the sign-in at %s", _named(person), provider.name)

    async def end_old(self) -> int:
        """Ends each attempt whose time passed, with the tokens it holds, whoever left it and
        whichever copy stopped halfway. Atlassian names no call that withdraws them, and Microsoft's
        would end every sign-in the person has (ADR 0071, section 4)."""
        async with self._db.transaction("orchestration") as uow:
            ended = await uow.conn.execute(
                "DELETE FROM orchestration.sign_in_attempts WHERE ends_at <= %s", (uow.now,)
            )
        if ended.rowcount:
            log.info("%s sign-ins nobody finished have ended", ended.rowcount)
        return ended.rowcount

    async def sweep_forever(self, stop: asyncio.Event, every: timedelta = SWEEP_EVERY) -> None:
        while not stop.is_set():
            try:
                await self.end_old()
            except Exception:
                log.exception("could not end the sign-ins nobody finished")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every.total_seconds())

    async def _save(
        self, taken: _Taken, signed: SignedIn, yes: str | None, person: Principal
    ) -> Connected | AsksFirst | CantUse | NotPassed | TryLater:
        async def use_up(uow: UnitOfWork) -> bool:
            ended = await uow.conn.execute(
                "DELETE FROM orchestration.sign_in_attempts"
                " WHERE state_hash = %s AND state = 'finishing' AND ends_at > %s",
                (taken.state_hash, uow.now),
            )
            return ended.rowcount == 1

        asking = Asking(self._uses, CATALOGUE[taken.system], yes, any_move=True)
        kept = await self._keys.keep_signed_in(
            _signing(taken, person), signed, asking.may_move, use_up
        )
        if asking.asks is not None:
            return await self._ask(taken, signed, asking.asks)
        match kept:
            case Passed():
                return Connected(taken.system)
            case TryLater():
                await self._end(taken)
                return kept
            case _:
                log.warning("%s's sign-in ended before it was saved", _named(person))
                return CantUse()

    async def _ask(self, taken: _Taken, signed: SignedIn, asks: AsksFirst) -> AsksFirst | CantUse:
        assert self._vault is not None
        async with self._db.transaction("orchestration") as uow:
            held = await uow.conn.execute(
                "UPDATE orchestration.sign_in_attempts SET state = 'asking', sealed = %s"
                " WHERE state_hash = %s AND state = 'finishing' AND ends_at > %s",
                (self._vault.seal(_written(signed, asks.yes)), taken.state_hash, uow.now),
            )
        return CantUse() if held.rowcount == 0 else asks

    async def _take(
        self,
        uow: UnitOfWork,
        provider: Provider,
        state: str,
        stage: Literal["open", "asking"],
        person: Principal,
    ) -> _Taken | None:
        asked = {
            "state_hash": _hash(state),
            "state": stage,
            "provider": provider.id,
            "by": person.user_id,
            "by_real": real_of(person),
            "now": uow.now,
        }
        row = await (await uow.conn.execute(_TAKE, asked)).fetchone()
        if row is None:
            why = await self._why_not(uow, asked)
            log.warning("%s can't use a sign-in at %s: %s", _named(person), provider.name, why)
            return None
        return _Taken(
            provider,
            _hash(state),
            row["system"],
            row["address"],
            row["may_change"],
            row["sealed"],
        )

    async def _why_not(self, uow: UnitOfWork, asked: Mapping[str, Any]) -> str:
        row = await (
            await uow.conn.execute(
                "SELECT provider, started_by, started_by_real, state, ends_at"
                " FROM orchestration.sign_in_attempts WHERE state_hash = %s",
                (asked["state_hash"],),
            )
        ).fetchone()
        if row is None:
            return "there is no such attempt now"
        if row["provider"] != asked["provider"]:
            return "it is for another provider"
        if (row["started_by"], row["started_by_real"]) != (asked["by"], asked["by_real"]):
            return f"{_said(row['started_by'], row['started_by_real'])} started it"
        return "its time passed" if row["ends_at"] <= asked["now"] else "it was used already"

    async def _end(self, taken: _Taken) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "DELETE FROM orchestration.sign_in_attempts WHERE state_hash = %s",
                (taken.state_hash,),
            )

    async def _app(self, uow: UnitOfWork, provider: Provider) -> SignInApp | None:
        return None if self._vault is None else await app_kept(uow, self._vault, provider.id)

    async def _is_admin(self, uow: UnitOfWork, person: Principal) -> bool:
        roles = await self._people.roles_now(uow, person.user_id)
        return roles is not None and may_change_settings(roles)

    def _opened(self, sealed: str) -> str | None:
        return None if self._vault is None else self._vault.open(sealed)


_history = ConfirmationStore()


def _site(provider: Provider, address: str) -> Place | Refused:
    given = {"address": address}
    drawn = form_of(CATALOGUE[provider.system], {})
    assert drawn is not None
    drawn = at_its_address(drawn, given)
    place = place_of(drawn, given)
    if isinstance(place, Refused):
        return place
    if not isinstance(drawn.form, SignInForm):
        signs_in = sign_in_of(drawn.system)
        assert signs_in is not None
        return Refused(NOT_HERE.format(provider=provider.name, at=signs_in.at))
    return site_of(drawn, place)


def _signing(taken: _Taken, person: Principal) -> SigningIn:
    system = CATALOGUE[taken.system]
    drawn = form_of(system, {})
    assert drawn is not None
    form = at_its_address(drawn, {"address": taken.address}).form
    return SigningIn(
        taken.system, system.name, form.kind, taken.address, person.user_id, real_of(person)
    )


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _named(person: Principal) -> str:
    return _said(person.user_id, real_of(person))


def _said(by: str, by_real: str | None) -> str:
    return by if by_real is None else f"{by_real}, acting as {by}"


def _written(signed: SignedIn, yes: str) -> str:
    assert isinstance(signed.who, PersonSignIn) and signed.found.account is not None
    return json.dumps(
        {
            "refresh": signed.who.refresh_token,
            "mayChange": signed.who.may_change,
            "access": signed.token.access,
            "tokenScopes": sorted(signed.token.scopes),
            "gotAt": signed.token.got_at.isoformat(),
            "endsAt": signed.token.ends_at.isoformat(),
            "account": [signed.found.account.id, signed.found.account.name],
            "scopes": sorted(signed.found.scopes),
            "words": signed.found.words,
            "siteId": signed.found.site_id,
            "yes": yes,
        }
    )


def _read_back(opened: str) -> tuple[SignedIn, str]:
    held = cast(dict[str, Any], json.loads(opened))
    answered = frozenset[str](held["tokenScopes"])
    token = Token(
        held["access"],
        answered,
        datetime.fromisoformat(held["gotAt"]),
        datetime.fromisoformat(held["endsAt"]),
        answered,
    )
    found = Found(
        Account(*held["account"]), frozenset(held["scopes"]), held["words"], held["siteId"]
    )
    # A question from before this code is asked again, as `was` answers none of its questions.
    who = PersonSignIn(held["refresh"], held.get("mayChange", False), answered)
    return SignedIn(who, token, found), held.get("yes", "")
