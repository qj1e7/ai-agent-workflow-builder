"""Settings, Systems (ADR 0061, section 4, DG9): any Admin adds, renews or fixes a system's key,
with no approval.

The form is n8n's own description of the system's credential type, cached for the n8n version the
last bootstrap read. What a person fills in is held to it, and the address it names must be no
address of the platform's own, read as written and as it resolves now, before n8n is asked to
test anything (DG-NET). Our own calls must be ready to reach it too, so it goes over https and is
on no private network PRIVATE_SYSTEM_HOSTS doesn't name (`PlatformAddresses.refusal`).

n8n then tries the key under an id of its own, and only a key that passes, or one nothing can test,
becomes the system's key (`PlatformKeys.put`). For a system n8n has no test for, or too loose a
one, our API tests it instead (orchestration/key_tests.py). The key is never shown back. A
Confluence the company hosts has a form of our own, and its token never goes into n8n (ADR 0078).
One at atlassian.net signs in with a service account that only platform-api holds (ADR 0071).
Jira's address picks its form too: a Jira the company hosts takes a personal access token, which
n8n holds, and our API asks whose it is (ADR 0079).

`places` is each system's address and account as its key holds them, which deploy records keep.
A change to either pauses the live workflows that use the system (builder/sweep.py), and their
runs stop at the first call until they are deployed again (builder/n8n_facts.py). A renewal that
keeps both pauses nothing, so `renewals` says who renewed each key last and when, for the deploy
card, each workflow that uses the system and its runs' logs (ADR 0061, section 4)."""

import hmac
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Final, Literal, Protocol, cast
from zoneinfo import ZoneInfo

import httpx

from platform_api.company_certificates import CompanyCertificate, end_warnings
from platform_api.db import Connection, Database
from platform_api.orchestration.asks_first import (
    Asking,
    AskingToRemove,
    AsksFirst,
    AsksToRemove,
    LiveUses,
)
from platform_api.orchestration.connections import ends_soon, noon_of
from platform_api.orchestration.key_tests import NoTest, NotPassed, Passed, TryLater
from platform_api.orchestration.keys_in_use import TokenEnd
from platform_api.orchestration.n8n import N8nError
from platform_api.orchestration.n8n_credentials import (
    KeyState,
    PlatformKeys,
    Put,
    Putting,
    Removing,
    SigningIn,
)
from platform_api.orchestration.platform_addresses import PlatformAddresses, host_of
from platform_api.orchestration.service import RolesNow
from platform_api.orchestration.sign_in_provider import ServiceAccount
from platform_api.orchestration.sign_ins import signing_in_at
from platform_api.orchestration.signed_in_sites import SignedInSite
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    TOKEN_ENDS,
    TOKEN_ENDS_ON,
    NeedsSetup,
    OurForm,
    Place,
    Refused,
    SignInForm,
    System,
    SystemForm,
    SystemId,
    Tenant,
    UrlField,
    Uses,
    Value,
    at_its_address,
    day_of,
    form_of,
    host_in,
    hosted_with,
    place_of,
    platform_fields,
    signs_in_with,
    site_of,
    stays_here,
    uses_of,
    values_of,
)
from platform_api.orchestration.system_catalogue import (
    Database as DatabaseAddress,
)
from platform_api.shared import TEAM_TIME_ZONE, Principal, UserId, may_change_settings, real_of

log = logging.getLogger(__name__)

OWN_ADDRESS: Final = (
    "That address is one of the platform’s own, so no workflow may use it. Use the system’s own "
    "address."
)
NOT_FOUND: Final = (
    "The platform can’t find {host}, or it leads to one of the platform’s own addresses. Check "
    "the address."
)
PAUSES_WHAT_READS_IT: Final = (
    "The platform’s settings name a {name} already. Adding one here pauses the live workflows "
    "that read it, until they are deployed again."
)
SET_IN_SETTINGS: Final = (
    "{name}’s key is set in the platform’s settings, so it can’t be removed here."
)
KEY_STILL_WORKS: Final = "The key still works at {name} until someone revokes it there."
SETTINGS_TOO: Final = (
    "The platform’s settings give {name} a key too. It is used again once this one is removed."
)
DAY_PASSED: Final = "That day has passed. Give the day this token ends."
SIGN_IN_AS_A_PERSON: Final = "{name} connects when you sign in, so press the sign-in button."
ONLY_ADMINS: Final = "Only an Admin can change Settings."
NOT_DESCRIBED: Final = "n8n doesn’t describe {name}, so it can’t be added here."
N8N_DOWN: Final = "The platform can’t read what n8n asks for now. Try again in a minute."
CANT_KEEP: Final = (
    "Systems can’t be saved yet. Ask whoever runs the platform to set its settings key."
)
WRITER_TOKEN: Final = (
    "That token belongs to the Jira account that makes approved changes, and every Jira block in "
    "n8n could use it. Give a Jira account that can only read."
)


class CredentialTypes(Protocol):
    async def credential_types(self) -> list[dict[str, Any]]: ...

    async def credential_fields(self, kind: str) -> frozenset[str]: ...


@dataclass(frozen=True)
class SystemRow:
    system: System
    address: str | None
    account: str | None
    account_name: str | None
    """What people call the account, where `account` is only its id."""
    from_settings: bool
    """Key Vault gives it through the platform's settings, so no person added it."""
    state: KeyState
    state_words: str | None
    tested_at: datetime | None
    added_by: UserId | None
    added_by_name: str | None
    added_at: datetime
    updated_by: UserId | None
    updated_by_name: str | None
    updated_at: datetime | None
    uses: Uses
    notes: tuple[str, ...]
    ours_only: bool
    """Only our own blocks use it, since its key never goes into n8n (ADR 0078)."""
    ends: TokenEnd | None = None
    """When an Admin said its token ends. None where the form doesn't ask, or didn't yet."""
    ends_soon: bool = False
    gives: frozenset[str] | None = None
    """What its sign-in may do, in the provider's words. None for a key."""
    site: SignedInSite | None = None
    """The one site its sign-in is for, at a provider whose accounts have several."""
    hosted: bool = False
    """The company hosts it, so its key is of another type than its provider's (ADR 0079)."""


@dataclass(frozen=True)
class Offered:
    system: System
    added: bool
    needs_setup: str | None


@dataclass(frozen=True)
class ApprovedChanges:
    """Where our Make the approved changes block writes: the write connector's Jira account, set
    in the platform's settings, so everyone sees it and nobody changes it on Settings, Systems
    (walk 4, minor 9)."""

    name: str
    address: str
    account: str | None


@dataclass(frozen=True)
class SystemsNow:
    added: tuple[SystemRow, ...]
    offered: tuple[Offered, ...]
    approved_changes: ApprovedChanges | None
    certificate_warnings: tuple[str, ...] = ()


UNTESTED = (
    "This system can’t be tested, so the key is not saved yet. Save the key anyway? "
    "It shows as Not tested."
)


@dataclass(frozen=True)
class Untested:
    """Nothing could test the key, and nobody said to keep it untested, so nothing changed (F13)."""

    words: str = UNTESTED


@dataclass(frozen=True)
class Saved:
    row: SystemRow
    tested: Literal["passed", "not_available"]


@dataclass(frozen=True)
class Removed:
    """Neither the platform nor n8n holds the key any more."""


@dataclass(frozen=True)
class AsksAboutRemoving:
    asks: AsksToRemove
    notes: tuple[str, ...]
    """What to know before saying yes, one plain line each."""


@dataclass(frozen=True)
class NotAnAdmin:
    words: str = ONLY_ADMINS


@dataclass(frozen=True)
class CantRead:
    words: str = N8N_DOWN


@dataclass(frozen=True)
class CantKeep:
    words: str = CANT_KEEP


type Saving = (
    Saved
    | AsksFirst
    | Untested
    | Refused
    | NotPassed
    | TryLater
    | NotAnAdmin
    | CantRead
    | CantKeep
    | None
)


_ROWS = """
    SELECT k.system, k.kind, k.address, k.account, k.account_name, k.source, k.state, k.state_words,
        k.tested_at, k.added_by, a.display AS added_by_name, k.added_at, k.updated_by,
        u.display AS updated_by_name, k.updated_at, s.scopes, s.site_id,
        k.token_ends, k.token_ends_on
    FROM orchestration.system_keys k
    LEFT JOIN orchestration.system_sign_ins s ON s.key_id = k.id
    LEFT JOIN orchestration.people a ON a.id = k.added_by
    LEFT JOIN orchestration.people u ON u.id = k.updated_by
"""


def who_tried(person: Principal) -> str:
    """Who a log says made a try, with who was really acting (ADR 0069)."""
    real = real_of(person)
    return person.user_id if real is None else f"{real}, acting as {person.user_id},"


class SystemKeys:
    def __init__(
        self,
        db: Database,
        keys: PlatformKeys,
        n8n: CredentialTypes | None,
        addresses: PlatformAddresses,
        people: RolesNow,
        pin: Callable[[], Awaitable[str | None]],
        approved_changes: ApprovedChanges | None = None,
        jira_writer_token: str | None = None,
        *,
        named_in_settings: frozenset[SystemId] = frozenset(),
        time_zone: ZoneInfo = TEAM_TIME_ZONE,
        uses: LiveUses | None = None,
        company_certificates: tuple[CompanyCertificate, ...] = (),
    ) -> None:
        self._uses = uses
        self._time_zone = time_zone
        self._db = db
        self._approved_changes = approved_changes
        self._jira_writer_token = jira_writer_token
        """The token the write connector signs in to Jira with, which no Jira key in n8n may hold,
        as the settings refuse it for N8N_KEY_JIRA_TOKEN (the Fable review of walk 4's fixes,
        minor 2)."""
        self._named_in_settings = named_in_settings
        """The systems of our own form (`OurForm`) that the platform's settings connect. A key
        added here is another account's, so it pauses the live workflows that read there."""
        self._keys = keys
        self._n8n = n8n
        self._addresses = addresses
        self._people = people
        self._pin = pin
        self._company_certificates = company_certificates
        self._types: tuple[str | None, Mapping[str, Mapping[str, Any]]] | None = None
        """n8n's descriptions, and the n8n version they were read from."""

    async def view(self) -> SystemsNow:
        rows = await self._rows()
        added = {row.system.id for row in rows}
        offered = tuple(
            Offered(system, system.id in added, self._needs_setup(system))
            for system in CATALOGUE.values()
        )
        warnings = end_warnings(self._company_certificates, self._db.clock(), self._time_zone)
        return SystemsNow(tuple(rows), offered, self._approved_changes, warnings)

    async def places(self) -> dict[str, tuple[str | None, str | None]]:
        """Each added system's address and account, by the name the workflow report gives it."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute("SELECT system, address, account FROM orchestration.system_keys")
            ).fetchall()
        return {
            CATALOGUE[row["system"]].said: (row["address"], row["account"])
            for row in rows
            if row["system"] in CATALOGUE
        }

    async def removals(self) -> dict[str, int]:
        """How many times an Admin removed each system's key, by the name the workflow report gives
        the system. One never removed isn't named."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute("SELECT system, removals FROM orchestration.system_keys_removed")
            ).fetchall()
        return {
            CATALOGUE[row["system"]].said: row["removals"]
            for row in rows
            if row["system"] in CATALOGUE
        }

    async def access(self) -> dict[str, frozenset[str]]:
        """What each system's sign-in may do, by the name the workflow report gives the system."""
        return {row.system.said: row.gives for row in await self._rows() if row.gives is not None}

    async def account_names(self) -> dict[str, str]:
        """What people call the account of each system that names it by an id, by the name the
        workflow report gives the system."""
        return {
            row.system.said: row.account_name
            for row in await self._rows()
            if row.account_name is not None
        }

    async def savers(self) -> dict[str, UserId]:
        """Each system whose key a person saved, by the name the workflow report gives it, with
        who saved it last. A key Key Vault gave through the settings has none."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT system, coalesce(updated_by, added_by) AS by"
                    " FROM orchestration.system_keys"
                    " WHERE coalesce(updated_by, added_by) IS NOT NULL"
                )
            ).fetchall()
        return {
            CATALOGUE[row["system"]].said: UserId(row["by"])
            for row in rows
            if row["system"] in CATALOGUE
        }

    async def connectors(self) -> dict[str, frozenset[UserId]]:
        """Each system a person connected, by the name the workflow report gives it, with everyone
        who saved its key since its address or account last changed. So a renewal by somebody else
        never hides who chose the place (ADR 0070, section 2). A key not saved since that was kept
        names who added it and who saved it last."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT system, coalesce(connected_by,"
                    " array_remove(ARRAY[added_by, updated_by], NULL)) AS people"
                    " FROM orchestration.system_keys"
                )
            ).fetchall()
        return {
            CATALOGUE[row["system"]].said: frozenset(UserId(p) for p in row["people"])
            for row in rows
            if row["system"] in CATALOGUE and row["people"]
        }

    async def renewals(self) -> dict[str, tuple[str, datetime]]:
        """Each system whose key an Operator renewed, by the name the workflow report gives it,
        with who renewed it last and when."""
        async with self._db.connection("orchestration") as conn:
            return await renewals_in(conn)

    async def form(self, system_id: str) -> SystemForm | Refused | CantRead | None:
        system = CATALOGUE.get(cast(SystemId, system_id))
        if system is None:
            return None
        if (why := self._needs_setup(system)) is not None:
            return Refused(why)
        if isinstance(system.setup, OurForm | SignInForm):
            return form_of(system, {})
        types = await self._described()
        if types is None:
            return CantRead()
        drawn = form_of(system, types)
        return Refused(NOT_DESCRIBED.format(name=system.name)) if drawn is None else drawn

    async def form_to_fill(self, system_id: str) -> SystemForm | Refused | CantRead | None:
        """The form, starting from the address and account the system's key has now, so an
        update keeps them unless the person changes them. A secret is never filled in."""
        drawn = await self.form(system_id)
        row = await self.row(system_id) if isinstance(drawn, SystemForm) else None
        if not isinstance(drawn, SystemForm):
            return drawn
        if row is None:
            if drawn.system.id not in self._named_in_settings:
                return drawn
            first = PAUSES_WHAT_READS_IT.format(name=drawn.system.name)
            return replace(drawn, first=(first,))
        now: dict[str, str] = {}
        if isinstance(drawn.form.address, UrlField | Tenant) and row.address:
            now[drawn.form.address.name] = row.address
        names_it = at_its_address(drawn, now).form.account
        if names_it is not None and row.account:
            now[names_it] = row.account
        fields = tuple(replace(f, default=now.get(f.name, f.default)) for f in drawn.fields)
        return replace(drawn, fields=fields)

    async def used_by(self, system: System) -> list[str]:
        """The live workflows that use the system."""
        return [] if self._uses is None else await self._uses.using(system.said)

    async def save(
        self,
        system_id: str,
        given: Mapping[str, object],
        person: Principal,
        yes: str | None = None,
        keep_untested: bool = False,
    ) -> Saving:
        """The key a person filled in becomes the system's, once its test passes, or, when
        nothing can test it, once `keep_untested` says to keep it as Not tested. A person
        who is no Operator now, by the People list, is refused (ADR 0029). Each try that changes
        nothing is logged with who made it. One that would pause live workflows asks first, with
        nothing changed, and `yes` is the answer to that question."""
        saving = await self._save(system_id, given, person, yes, keep_untested)
        match saving:
            case Saved() | AsksFirst() | None:
                pass
            case not_saved:
                log.warning(
                    "%s tried to save %s's key, and nothing changed: %s",
                    who_tried(person),
                    system_id,
                    not_saved.words,
                )
        return saving

    async def remove(
        self, system_id: str, person: Principal, yes: str | None = None
    ) -> Removed | AsksAboutRemoving | Refused | TryLater | NotAnAdmin | None:
        """An Admin removes a system's key (ADR 0080). It always asks first, with the live
        workflows that pause, and `yes` is the answer to that question. None for a system with no
        key. Each try that changes nothing is logged with who made it."""
        removing = await self._remove(system_id, person, yes)
        if isinstance(removing, Refused | TryLater | NotAnAdmin):
            log.warning(
                "%s tried to remove %s's key, and nothing changed: %s",
                who_tried(person),
                system_id,
                removing.words,
            )
        return removing

    async def _remove(
        self, system_id: str, person: Principal, yes: str | None
    ) -> Removed | AsksAboutRemoving | Refused | TryLater | NotAnAdmin | None:
        if not await self._is_admin(person):
            return NotAnAdmin()
        system = CATALOGUE.get(cast(SystemId, system_id))
        if system is None:
            return None
        asking = AskingToRemove(self._uses, system, yes)
        settings_too = (
            self._keys.given(system.id) is not None or system.id in self._named_in_settings
        )
        notes: tuple[str, ...] = ()

        async def may_remove(removing: Removing) -> bool:
            nonlocal notes
            notes = _before_removing(system, removing, settings_too=settings_too)
            return await asking.may_remove(removing)

        match await self._keys.remove(
            system.id,
            system.name,
            person.user_id,
            real_of(person),
            may_remove,
            settings_too=settings_too,
        ):
            case "removed":
                return Removed()
            case "asked":
                assert asking.asks is not None
                return AsksAboutRemoving(asking.asks, notes)
            case "from_settings":
                return Refused(SET_IN_SETTINGS.format(name=system.name))
            case not_removed:
                return not_removed

    async def _is_admin(self, person: Principal) -> bool:
        async with self._db.transaction("orchestration") as uow:
            roles = await self._people.roles_now(uow, person.user_id)
        return roles is not None and may_change_settings(roles)

    def _holds_the_writer_s_token(self, values: Iterable[object]) -> bool:
        writer = self._jira_writer_token
        return writer is not None and any(
            isinstance(value, str) and hmac.compare_digest(value.encode(), writer.encode())
            for value in values
        )

    async def _save(
        self,
        system_id: str,
        given: Mapping[str, object],
        person: Principal,
        yes: str | None,
        keep_untested: bool = False,
    ) -> Saving:
        if not await self._is_admin(person):
            return NotAnAdmin()
        if not self._keys.keeps_keys:
            return CantKeep()
        drawn = await self.form(system_id)
        if not isinstance(drawn, SystemForm):
            return drawn
        drawn = at_its_address(drawn, given)
        values = values_of(drawn, given)
        if isinstance(values, Refused):
            return values
        if drawn.system.id == "jira" and self._holds_the_writer_s_token(values.values()):
            return Refused(WRITER_TOKEN)
        place = place_of(drawn, values)
        if isinstance(place, Refused):
            return place
        if isinstance(drawn.form, SignInForm):
            return await self._signs_in(drawn, drawn.form, place, values, person, yes)
        ours = isinstance(drawn.form, OurForm)
        ends = token_end_of(values)
        if ends is not None and ends.on is not None and ends.on < self._today():
            return Refused(DAY_PASSED)
        data: dict[str, Any] = {k: v for k, v in values.items() if k not in _NOT_THE_KEY}
        reached_at = place.host
        field = drawn.form.address
        kept = self._kept(drawn.system, field, place) if isinstance(field, UrlField) else None
        if isinstance(field, UrlField) and kept is not None:
            data[field.name], reached_at = kept
        else:
            if self._addresses.named(place.address) or self._addresses.named(place.host):
                return Refused(OWN_ADDRESS)
            found = await self._addresses.vetted(place.host)
            if not found:
                return Refused(NOT_FOUND.format(host=place.host))
            if why := self._addresses.refusal(place.address, place.host, found):
                return Refused(why)
            if isinstance(field, UrlField):
                data[field.name] = place.address
            if isinstance(field, DatabaseAddress):
                # n8n looks a database host up again as it connects, outside its SSRF protection,
                # so the key holds the address checked here (DG-NET).
                data[field.host] = str(min(found, key=lambda ip: (ip.version, int(ip))))
        if not ours:
            assert self._n8n is not None
            try:
                sendable = await self._n8n.credential_fields(drawn.form.kind)
            except N8nError, httpx.HTTPError:
                return CantRead()
            data |= platform_fields(drawn.form, reached_at, sendable)
        asking = Asking(self._uses, drawn.system, yes)
        put = await self._keys.put(
            Putting(
                system_id,
                drawn.system.name,
                drawn.form.kind,
                data,
                place.address,
                place.account,
                person.user_id,
                real_of(person),
                ends=ends,
            ),
            asking.may_move,
            keep_untested,
        )
        return asking.asks or await self._saved(system_id, put)

    def _today(self) -> date:
        return self._db.clock().astimezone(self._time_zone).date()

    async def _signs_in(
        self,
        drawn: SystemForm,
        form: SignInForm,
        place: Place,
        values: Mapping[str, Value],
        person: Principal,
        yes: str | None,
    ) -> Saving:
        if not form.fields:
            return Refused(SIGN_IN_AS_A_PERSON.format(name=drawn.system.name))
        site = site_of(drawn, place)
        if isinstance(site, Refused):
            return site
        signing = SigningIn(
            drawn.system.id,
            drawn.system.name,
            form.kind,
            site.address,
            person.user_id,
            real_of(person),
        )
        who = ServiceAccount(str(values["clientId"]), str(values["clientSecret"]))
        asking = Asking(self._uses, drawn.system, yes)
        put = await self._keys.sign_in(signing, who, asking.may_move)
        return asking.asks or await self._saved(drawn.system.id, put)

    async def _saved(self, system_id: str, put: Put) -> Saving:
        match put.tested:
            case NotPassed() | TryLater() as not_saved:
                return not_saved
            case NoTest() if not put.kept:
                return Untested()
            case Passed() | NoTest() as tested:
                row = await self.row(system_id)
                assert row is not None
                return Saved(row, "passed" if isinstance(tested, Passed) else "not_available")

    async def check(self, system_id: str) -> SystemRow | TryLater | None:
        """A test of the key a system has now. It only reads."""
        tested = await self._keys.check(system_id)
        if tested is None:
            return None
        if isinstance(tested, TryLater):
            return tested
        return await self.row(system_id)

    def _kept(self, system: System, field: UrlField, place: Place) -> tuple[str, str] | None:
        """Where n8n reaches the system, and that place's host, when the person keeps the address
        the platform's settings give the system, as the practice Jira's on platform-api (walk 4,
        minor 9). The platform team chose it, so it is not judged as an address, and n8n reaches
        it where the settings' own key does. Any other system, or any other address, is."""
        given = self._keys.given(system.id)
        if given is None or place.address != given.asks:
            return None
        door = str(given.data.get(field.name) or "")
        host = host_in(system, given.data)
        return None if not door or host is None else (door, host)

    @staticmethod
    def _needs_setup(system: System) -> str | None:
        """Why the system can't be added yet, or None when it can."""
        return system.setup.why if isinstance(system.setup, NeedsSetup) else None

    async def _described(self) -> Mapping[str, Mapping[str, Any]] | None:
        """n8n's descriptions, read again only when the n8n version changes."""
        if self._n8n is None:
            return None
        pin = await self._pin()
        if self._types is not None and self._types[0] == pin:
            return self._types[1]
        try:
            listed = await self._n8n.credential_types()
        except N8nError, httpx.HTTPError:
            return None
        types = {str(t["name"]): t for t in listed if "name" in t}
        self._types = (pin, types)
        return types

    async def row(self, system_id: str) -> SystemRow | None:
        found = [row for row in await self._rows() if row.system.id == system_id]
        return found[0] if found else None

    async def _rows(self) -> list[SystemRow]:
        async with self._db.connection("orchestration") as conn:
            rows = await (await conn.execute(_ROWS + " ORDER BY k.added_at, k.system")).fetchall()
        found = [_row(row) for row in rows if row["system"] in CATALOGUE]
        return [replace(row, ends_soon=self._ends_soon(row.ends)) for row in found]

    def _ends_soon(self, ends: TokenEnd | None) -> bool:
        if ends is None or ends.on is None:
            return False
        return ends_soon(noon_of(ends.on, self._time_zone), self._db.clock())


_NOT_THE_KEY: Final = frozenset({TOKEN_ENDS, TOKEN_ENDS_ON})


def token_end_of(values: Mapping[str, Value]) -> TokenEnd | None:
    """What the form's answers say. A day left from another answer doesn't count."""
    match values.get(TOKEN_ENDS):
        case "day":
            return TokenEnd("day", day_of(str(values[TOKEN_ENDS_ON])))
        case "never" | "unknown" as said:
            return TokenEnd(said)
        case _:
            return None


def _before_removing(system: System, removing: Removing, *, settings_too: bool) -> tuple[str, ...]:
    points = removing.was.points
    still = (
        KEY_STILL_WORKS.format(name=system.name)
        if removing.way is None
        else removing.way.ends_there.format(account=points.account_name or points.account)
    )
    return (still, SETTINGS_TOO.format(name=system.name)) if settings_too else (still,)


async def renewals_in(conn: Connection) -> dict[str, tuple[str, datetime]]:
    """A renewal is an Operator's save to a system that already had a key, which pauses nothing
    (ADR 0061, section 4), so the deploy card, the workflow and the run log say it instead."""
    rows = await (
        await conn.execute(
            "SELECT k.system, p.display, k.updated_at FROM orchestration.system_keys k"
            " LEFT JOIN orchestration.people p ON p.id = k.updated_by"
            " WHERE k.updated_by IS NOT NULL AND k.updated_at IS NOT NULL"
        )
    ).fetchall()
    return {
        CATALOGUE[row["system"]].said: (row["display"] or "Someone", row["updated_at"])
        for row in rows
        if row["system"] in CATALOGUE
    }


def _row(row: Mapping[str, Any]) -> SystemRow:
    system = CATALOGUE[row["system"]]
    signs_in = signs_in_with(system, row["kind"])
    hosted = hosted_with(system, row["kind"])
    added = SystemRow(
        system,
        row["address"],
        row["account"],
        row["account_name"],
        row["source"] == "settings",
        row["state"],
        row["state_words"],
        row["tested_at"],
        row["added_by"],
        row["added_by_name"] if row["added_by"] is not None else None,
        row["added_at"],
        row["updated_by"],
        row["updated_by_name"] if row["updated_by"] is not None else None,
        row["updated_at"],
        uses_of(system)
        if signs_in is None
        else Uses(
            signs_in.reads,
            signs_in.changes if signing_in_at(system.id).changes in row["scopes"] else (),
        ),
        signs_in.notes if signs_in else hosted.notes if hosted else system.notes,
        stays_here(system.id, row["kind"]),
        None if row["token_ends"] is None else TokenEnd(row["token_ends"], row["token_ends_on"]),
        gives=None if row["scopes"] is None else frozenset(row["scopes"]),
        site=None
        if row["scopes"] is None or signs_in is None or signs_in.at is None
        else SignedInSite(row["address"], host_of(row["address"]) or "", row["site_id"]),
        hosted=hosted is not None,
    )
    return replace(
        added,
        added_by_name=added.added_by_name or ("Someone" if added.added_by else None),
        updated_by_name=added.updated_by_name or ("Someone" if added.updated_by else None),
    )
