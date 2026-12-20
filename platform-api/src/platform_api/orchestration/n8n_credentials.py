"""The keys in the platform's n8n, which are the System keys, and the credential sweep (ADR 0045,
ADR 0061 section 4, ENGINE-PLAN E16, E17, DG9).

n8n's own blocks for an outside system run with a key from n8n's credential store. Only the
platform makes one, in its own n8n project, one a system on Settings, Systems. A key Key Vault
gives through the platform's settings is made from there, and one an Operator added from the
fields they filled in, which the platform keeps sealed (`Vault`). Since ADR 0061 a key may do
whatever its account may: the guard is that only a deployed version runs in the platform's
project, and every key may reach only its own system's host (spike DG-S1, Q6). Each key has a
fixed id, so a key made again keeps every workflow that names it working. A key never leaves the
platform's project (ADR 0045, as amended).

A key is the platform's while n8n holds it exactly as the platform made it: with the id, the type
and the made and changed times n8n gave the platform's own create, in the platform's project. The
record is never moved on from what n8n says later. A key that differs in any of these was
changed, moved, or deleted and made again by someone else, and is deleted and made anew. No key
n8n refreshes by itself is made (spike DG-S1, Q5).

A system that signs in (`sign_ins`, ADR 0071) has a key in n8n too, which holds only a lent token
that ends within the hour. That key alone is ever changed in place (`_Held.replace_lent_token`), so
no run finds it missing as a token is swapped. The sweep lends each new token under the key lock
and records what n8n answers, and it judges the key as strictly as any other. What the platform
signs in with is sealed in a row of its own and never goes into n8n.

A key of the platform's own (`stays_here`) is kept here too and never goes into n8n: our own
blocks alone call its system, from platform-api (ADR 0078).

The sweep lists every key in n8n as its owner every minute, and deletes each one the platform
did not make: n8n loads every built-in block (ADR 0051), so a key of anyone else's could run with
another operation, which no grade sees. The one kind it keeps is a member's key that n8n moved
into the platform's project as their staff account ended, before nobody worked in the platform's
n8n (ADR 0058), which the platform noted then and never treats as its own (quarantined).
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast
from urllib.parse import quote, quote_plus

import httpx
import psycopg

from platform_api.db import Connection, Database, UnitOfWork
from platform_api.orchestration import sign_ins
from platform_api.orchestration.confirmations import ConfirmationStore
from platform_api.orchestration.key_tests import (
    CERTIFICATE,
    CERTIFICATE_ENDED,
    OWN_TESTS,
    WHOSE_KEY,
    Account,
    NoTest,
    NotPassed,
    Passed,
    Tested,
    TryLater,
    run_own_test,
)
from platform_api.orchestration.keys_in_use import (
    KeyInUse,
    KeyRefusal,
    KeyUnusable,
    SignedInAt,
    SignInOver,
    TokenEnd,
)
from platform_api.orchestration.n8n import LentToken, N8nCredential, N8nError, platform_project
from platform_api.orchestration.people import DEPLOY
from platform_api.orchestration.platform_addresses import PlatformAddresses, host_of
from platform_api.orchestration.platform_keys import MadeKey, made_key, name_in_n8n
from platform_api.orchestration.sign_in_provider import (
    Found,
    PersonSignIn,
    ServiceAccount,
    Token,
    Way,
)
from platform_api.orchestration.sign_ins import SignedIn, SignIns, app_kept, signing_in_at
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    host_in,
    outside_ssrf,
    platform_fields,
    signs_in_with,
    stays_here,
)
from platform_api.orchestration.systems_history import (
    SETTINGS_KEY_AGAIN,
    LineKind,
    PointsTo,
    signed_in_to,
    systems_line,
)
from platform_api.settings import KeySystem, N8nKey
from platform_api.shared import UserId

log = logging.getLogger(__name__)

PLANTED_KIND = "slackApi"
PLANTED_NAME = "Platform self-test: a key the platform did not make"
PLANT_FAILED = "the daily self-test could not plant its key ({why}), so the sweep is not tested"
TEST_EVERY = timedelta(days=1)
GONE_WITHIN = timedelta(minutes=2)
"""The sweep runs every minute, so a planted key is gone within one, and a second covers a slow
look."""
MAKE_AGAIN = timedelta(hours=1)
"""A key n8n would not take is tried again this often, with the same data."""
TEST_DAILY = timedelta(days=1)
"""How often the sweep tests each key again, so Settings, Systems says whether it still works."""
NO_LONGER_GIVEN: Final = "The platform’s settings no longer give this key."
"""Why the platform holds none, from the start that finds it until the next sweep."""
TEST_AGAIN = timedelta(hours=1)
WHY_REFUSED_SECONDS: Final = 20.0
"""How long a run that stopped waits to hear why its key was refused. Report a failure waits 60
seconds for the platform (n8n-node-pack/src/api.ts)."""
"""How soon the sweep tests a key again when its last test found nothing out, so a system that
goes on giving an answer the platform can't read isn't asked every minute."""
TRYING = "wab-t-"
"""The id a key under test starts with, for the moment it exists. The sweep never runs then."""
TRY_AGAIN_SAID: Final = ("Expression timed out", "EAI_AGAIN")
"""What n8n says when it couldn't test a key now, which says nothing of the key (spike DG-S1,
change 6): its 5-second limit to work out the key's address, and a lookup that failed for now."""
ENDED_SAID: Final = "CERT_HAS_EXPIRED"
NOT_TRUSTED_SAID: Final = (
    "UNABLE_TO_VERIFY_LEAF_SIGNATURE",
    "UNABLE_TO_GET_ISSUER_CERT",
    "SELF_SIGNED_CERT",
    "CERT_NOT_YET_VALID",
    "ERR_TLS_CERT_ALTNAME_INVALID",
)
"""Node's codes for a certificate it refuses, which n8n gives as what the system said. The key was
never sent, so they say nothing of it (scripts/company-certificates/check.py)."""
CANT_TEST_NOW: Final = "n8n couldn’t test it just now. Try again in a minute."
CANT_OPEN: Final = "The platform can’t open the key it keeps, so it can’t test it. Add it again."
COULDNT_TEST: Final = "n8n couldn’t test {name} with what was filled in, so check each field."
DATABASE_DIDNT_CONNECT: Final = (
    "{name} didn’t take these details, or couldn’t be reached with them, so check each one."
)
"""What a failed test of a system n8n reaches outside its SSRF protection says, whatever n8n said,
so no answer tells whether a port is open or a password works (the Fable review of DG9, M2)."""
CANT_KEEP_SIGN_IN: Final = TryLater(
    "Sign-ins can’t be kept yet. Ask whoever runs the platform to set its settings key."
)
NOTHING_CHANGED: Final = (
    "The platform couldn’t finish just now, so nothing changed. Try again in a minute."
)
AGREES: Final = 3
"""How many moves one save asks about before it gives up, as another save keeps coming between."""
SILENT_FOR = timedelta(minutes=1)
"""How long PostgreSQL leaves the key lock with a copy it hears nothing from, twice as long as n8n
has to answer a call. A copy slower than that loses the lock and changes nothing more."""

ANSWERS_WITHIN = timedelta(seconds=10)
"""How long the connection that holds the key lock has to say it still does, and to let it go. A
network that drops the connection without a word answers nothing, ever. Cut off here, psycopg
gives PostgreSQL up to ten seconds more and then closes the connection."""


class Vault(Protocol):
    """Where an Operator's System key is kept. Today's adapter seals it in the platform's
    database under SETTINGS_ENCRYPTION_KEY, which Key Vault holds, as a model key is (ADR 0022)."""

    def seal(self, key: str) -> str: ...

    def open(self, sealed: str) -> str | None: ...

    def mark(self, text: str) -> str:
        """An HMAC of `text` under a key derived from SETTINGS_ENCRYPTION_KEY."""
        ...


type KeyState = Literal["working", "not_working", "not_tested"]


def state_of(tested: Tested) -> tuple[KeyState, str | None] | None:
    """What a test says of the key, or None when it says nothing of it."""
    match tested:
        case Passed(words=words):
            return "working", words
        case NotPassed(words=words):
            return "not_working", words
        case NoTest():
            return "not_tested", None
        case TryLater():
            return None


type Mark = Callable[[str], str]


def fingerprint(kind: str, data: Mapping[str, Any], salt: str, mark: Mark) -> str:
    """Says whether there is new data for a key, without keeping the secret. After the salt come
    three HMACs under a key derived from SETTINGS_ENCRYPTION_KEY, so someone who reads the
    database can't check a guessed password against them (the Fable review of DG9, minor 7): of
    all the data, of its secrets alone, and of nothing, which says whose key made the others."""
    body = json.dumps({"kind": kind, "data": dict(data)}, sort_keys=True)
    alone = json.dumps(secrets_in(data))
    return ":".join((salt, mark(salt + body), mark(salt + alone), mark(salt)))


type Compared = Literal["same", "renewed", "other_data", "cant_tell", "never_given"]


def _compared(kind: str, data: Mapping[str, Any], kept: str | None, mark: Mark) -> Compared:
    """A key's data beside what n8n was given last. It can't tell a new secret when another
    sealing key made the fingerprint, or when it is from before the secrets had a part of their
    own."""
    if kept is None:
        return "never_given"
    salt, _, parts = kept.partition(":")
    whole, *told_apart = parts.split(":")
    _, now, *now_apart = fingerprint(kind, data, salt, mark).split(":")
    if secrets.compare_digest(now, whole):
        return "same"
    if told_apart[1:] != now_apart[1:]:
        return "cant_tell"
    return "other_data" if told_apart == now_apart else "renewed"


_PROCESS_KEY = secrets.token_bytes(32)


def _process_mark(text: str) -> str:
    """With no SETTINGS_ENCRYPTION_KEY, a key of this process alone, so each start makes the keys
    from the settings again."""
    return hmac.new(_PROCESS_KEY, text.encode(), hashlib.sha256).hexdigest()


def key_id() -> str:
    """A new System key's id: 16 characters, the most n8n takes, and no system's name, since
    some names would not fit (spike DG-S1, change 5)."""
    return f"wab-s-{secrets.token_hex(5)}"


@dataclass(frozen=True)
class KeyRemoved:
    """A key the sweep deleted."""

    id: str
    project: str | None
    """Where it sat, so the platform can say whose space a key was added in."""
    changed: bool
    """It was one of the platform's own keys, changed, moved, or made again by someone else."""


class KeyApi(Protocol):
    async def credentials(self) -> list[N8nCredential]: ...

    async def create_credential(
        self, credential_id: str, name: str, kind: str, data: Mapping[str, Any], project_id: str
    ) -> N8nCredential: ...

    async def replace_lent_token(self, credential_id: str, lent: LentToken) -> N8nCredential: ...

    async def test_credential(self, credential_id: str) -> tuple[bool, str]: ...

    async def delete_credential(self, credential_id: str) -> None: ...

    async def credential_fields(self, kind: str) -> frozenset[str]: ...


@dataclass(frozen=True)
class Putting:
    """An Operator's key for a system, as the form gave it and the platform checked it."""

    system: str
    name: str
    kind: str
    data: Mapping[str, Any]
    address: str
    account: str | None
    """Who the form says the key signs in as. For a key of our own, its test says it instead."""
    by: str
    by_real: UserId | None = None
    """The person really signed in while they acted as by (ADR 0069, section 5)."""
    account_name: str | None = None
    ends: TokenEnd | None = None


@dataclass(frozen=True)
class SigningIn:
    """A sign-in an Admin makes to a system (ADR 0071)."""

    system: str
    name: str
    kind: str
    address: str
    by: str
    by_real: UserId | None = None


@dataclass(frozen=True)
class WasUsed:
    """What a save takes the place of."""

    points: PointsTo
    changes: frozenset[str] = frozenset()
    """What its sign-in could do beyond reading, in the provider's words."""


@dataclass(frozen=True)
class Moves:
    """A tested save that another place, another account or less access would come with. Nothing is
    saved until someone says yes to it (`MayMove`)."""

    was: WasUsed | None
    """None when Settings, Systems had no key for the system."""
    now: PointsTo
    gives: frozenset[str] | None
    """What the new sign-in may do. None for a key, whose access nobody tells the platform."""

    @property
    def less(self) -> bool:
        """The system's sign-in could do something this one can't."""
        had = frozenset[str]() if self.was is None else self.was.changes
        return self.gives is not None and not had <= self.gives


@dataclass(frozen=True)
class Put:
    tested: Tested
    asks: Moves | None = None
    """It passed, and nothing was saved, as nobody has said yes to this move."""
    kept: bool = True
    """False when nothing could test the key and nobody said to keep it untested, so nothing
    changed."""


@dataclass(frozen=True)
class Removing:
    """A key about to be removed (ADR 0080). Nothing goes until someone says yes to it."""

    was: WasUsed
    way: Way | None
    """How its sign-in connects. None for a key."""
    saved_at: datetime
    """When the key in use was saved, so a yes never removes another one."""


type MayRemove = Callable[[Removing], Awaitable[bool]]
type MayMove = Callable[[Moves], Awaitable[bool]]
"""Whether the save may go on: the Admin said yes to this very move, or it pauses nothing."""
type UseUp = Callable[[UnitOfWork], Awaitable[bool]]
"""Ends the attempt a person's sign-in comes from, in the transaction that saves it. False when the
attempt is gone already."""


@dataclass(frozen=True)
class _Keeping:
    """A tested key as its row keeps it."""

    source: Literal["operator", "sign_in"]
    kind: str
    fingerprint: str | None
    sealed: str | None
    address: str
    account: str | None
    account_name: str | None
    bound: bool
    by: str
    by_real: UserId | None
    state: KeyState
    state_words: str | None
    stamps: tuple[datetime | None, datetime | None] = (None, None)
    """When n8n made and last changed the key this row names, while n8n still holds it."""
    ends: TokenEnd | None = None


_ROW = (
    "SELECT id, system, kind, fingerprint, n8n_created_at, n8n_updated_at, refused, checked_at,"
    " source, sealed, address, account, account_name, tested_at, bound, state, state_words,"
    " token_ends_on FROM orchestration.system_keys"
)
_SIGN_INS = (
    "SELECT k.id, k.system, k.address, k.account, k.account_name, k.state, k.state_words,"
    " k.checked_at, k.tested_at, s.sealed AS signs_in_with, s.sign_in_id, s.renewing_at"
    " FROM orchestration.system_keys k"
    " JOIN orchestration.system_sign_ins s ON s.key_id = k.id"
)


class LockLost(Exception):
    """The connection that took the key lock is gone or silent, so another copy may hold the lock
    by now."""


@dataclass(frozen=True)
class _Held:
    """The key lock, held. A change to a key in n8n, or to the platform's record of one, goes
    through here, so it first asks the connection that took the lock whether it is still there.
    The next sweep puts right what a call already on its way to n8n changes after that."""

    _lock: Connection
    _db: Database
    _api: KeyApi

    async def still(self) -> None:
        try:
            async with asyncio.timeout(ANSWERS_WITHIN.total_seconds()):
                await self._lock.execute("SELECT 1")
        except (psycopg.Error, TimeoutError) as error:
            raise LockLost from error

    async def create_credential(
        self, key: str, name: str, kind: str, data: Mapping[str, Any], home: str
    ) -> N8nCredential:
        await self.still()
        return await self._api.create_credential(key, name, kind, data, home)

    async def replace_lent_token(self, row: Mapping[str, Any], lent: LentToken) -> N8nCredential:
        """The one change of a key in place (ADR 0071, the team lead's answer). Every key but a
        sign-in's is deleted and made again."""
        if row["source"] != "sign_in":
            raise ValueError("only a key that holds a lent token is changed in place")
        await self.still()
        return await self._api.replace_lent_token(row["id"], lent)

    async def delete_credential(self, key: str) -> None:
        await self.still()
        await self._api.delete_credential(key)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[UnitOfWork]:
        await self.still()
        async with self._db.transaction("orchestration") as uow:
            yield uow


class PlatformKeys:
    """The System keys in n8n, and the sweep of every other key."""

    def __init__(
        self,
        db: Database,
        api: KeyApi | None,
        keys: Mapping[KeySystem, N8nKey],
        vault: Vault | None = None,
        home: Callable[[], Awaitable[str | None]] | None = None,
        *,
        outside: httpx.AsyncClient,
        addresses: PlatformAddresses,
    ) -> None:
        self._db = db
        self._api = api
        self._keys = dict(keys)
        self._vault = vault
        self._mark: Mark = _process_mark if vault is None else vault.mark
        self._home = home or (lambda: platform_project(db))
        self._turn = asyncio.Lock()
        self._plant_failed: str | None = None
        """Why the last try to plant the daily key failed, until one succeeds."""
        self._sendable: dict[str, frozenset[str]] = {}
        self._outside = outside
        """Where our own connection tests call a system from, so it must vet each address as it
        connects (`VettedTransport`)."""
        self._addresses = addresses
        self._sign_ins = SignIns(db, vault, outside)

    @property
    def sign_ins(self) -> SignIns:
        return self._sign_ins

    async def close(self) -> None:
        await self._outside.aclose()

    @property
    def keeps_keys(self) -> bool:
        """An Operator's key can be kept, sealed, so it can be made again."""
        return self._vault is not None

    def given(self, system: str) -> N8nKey | None:
        """The key Key Vault gives the system through the platform's settings, if any."""
        return self._keys.get(cast(KeySystem, system))

    @asynccontextmanager
    async def _alone(self) -> AsyncGenerator[UnitOfWork]:
        """A transaction that holds the key lock, which every copy of platform-api on this
        database shares: an Azure deploy runs two for a moment. One look at n8n's keys at a time,
        so a sweep never deletes a key another is making or trying before it is recorded.

        Callers wait their turn in this process before they take a connection, so a copy has one
        at most that waits for the lock or holds it, whatever n8n takes to answer. PostgreSQL
        frees the lock as soon as that connection ends, and after SILENT_FOR when a copy hangs or
        its network goes. Letting go takes at most ANSWERS_WITHIN, so a silent network never keeps
        the turn."""
        async with (
            self._turn,
            asyncio.timeout(None) as limit,
            self._db.transaction("orchestration") as uow,
        ):
            await uow.conn.execute(
                "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
                (f"{SILENT_FOR // timedelta(milliseconds=1)}ms",),
            )
            await uow.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('n8n-keys', 0))")
            try:
                yield uow
            finally:
                now = asyncio.get_running_loop().time()
                limit.reschedule(now + ANSWERS_WITHIN.total_seconds())

    @asynccontextmanager
    async def _holding(self) -> AsyncGenerator[_Held]:
        """The key lock for work on n8n's keys. Raises LockLost before the first change that
        would go on without it."""
        assert self._api is not None
        done = False
        try:
            async with self._alone() as uow:
                yield _Held(uow.conn, self._db, self._api)
                done = True
        except psycopg.Error, TimeoutError:
            if not done:
                raise
            log.warning("the key lock was lost after the last change made under it")

    async def made(self) -> dict[str, MadeKey]:
        """Each key the platform made and n8n holds as it was made, by id. Only these pass the
        checker."""
        return _by_id(row for row in await self._not_refused() if _in_n8n(row))

    async def ours(self) -> dict[str, MadeKey]:
        """The keys `made` gives, and each one the platform has yet to put in n8n, by id. n8n is
        without a key while a save renews it, and until a sweep makes it when the platform or n8n
        stopped halfway. It is still the platform's, so no live workflow goes off for it. One n8n
        refused, or whose data the platform can't open, is not on its way, and neither is one n8n
        never gets (`stays_here`)."""
        return _by_id(
            [
                row
                for row in await self._not_refused()
                if not stays_here(row["system"], row["kind"])
                and (_in_n8n(row) or await self._can_make(row))
            ]
        )

    async def _can_make(self, row: Mapping[str, Any]) -> bool:
        if row["source"] == "sign_in":
            return await self._sign_ins.kept(row["id"]) is not None
        return self._data_of(row) is not None

    async def _not_refused(self) -> list[dict[str, Any]]:
        async with self._db.connection("orchestration") as conn:
            return await (await conn.execute(_ROW + " WHERE refused IS NULL")).fetchall()

    async def sweep(self) -> list[KeyRemoved]:
        """One look at every key in n8n: deletes each the platform did not make, or no longer
        holds as it made it, then makes again each of its own that is gone."""
        if self._api is None:
            return []
        async with self._holding() as held:
            home = await self._home()
            if home is None:
                log.warning(
                    "no bootstrap has recorded the platform's n8n project, so no key is swept"
                )
                return []
            listed = await self._api.credentials()
            removed = await self._remove_foreign(held, listed, home)
            gone = {r.id for r in removed}
            await self._ensure(held, home, [c for c in listed if c.id not in gone])
        await self._refresh_sign_ins()
        return removed

    async def put(
        self, putting: Putting, may_move: MayMove | None = None, keep_untested: bool = True
    ) -> Put:
        """An Operator's key for a system, tried first under a key of its own, which is deleted
        after. Only a key that passes, or one nothing can test when `keep_untested` says so,
        takes the system's place: the old
        key is deleted and the new one made with the system's fixed id, so every workflow that
        names it keeps working. One that fails changes nothing, and so does one that moves the
        system to another place or account when `may_move` says no."""
        if self._api is None or self._vault is None:
            return Put(TryLater(CANT_TEST_NOW))
        try:
            async with self._holding() as held:
                return await self._put(held, self._vault, putting, may_move, keep_untested)
        except LockLost:
            return Put(TryLater(NOTHING_CHANGED))

    async def _put(
        self,
        held: _Held,
        vault: Vault,
        putting: Putting,
        may_move: MayMove | None,
        keep_untested: bool = True,
    ) -> Put:
        home = await self._home()
        if home is None:
            return Put(TryLater(CANT_TEST_NOW))
        tried = await self._try(held, putting, home)
        if isinstance(tried, NotPassed | TryLater):
            return Put(tried)
        if isinstance(tried, NoTest) and not keep_untested:
            return Put(tried, kept=False)
        if isinstance(tried, Passed) and (whose := tried.account) is not None:
            putting = replace(putting, account=whose.id, account_name=whose.name)
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(_ROW + " WHERE system = %s", (putting.system,))
            ).fetchone()
            key = row["id"] if row is not None else await _id_before(conn, putting.system)
        points = PointsTo(putting.address, putting.account, putting.account_name)
        was = None if row is None else WasUsed(_points_to(row))
        if may_move is not None and (was is None or was.points != points):
            moves = Moves(was, points, None)
            if not await may_move(moves):
                return Put(tried, moves)
            await held.still()
        stays = stays_here(putting.system, putting.kind)
        state, words = state_of(tried) or ("not_tested", None)
        print_ = fingerprint(putting.kind, putting.data, secrets.token_hex(8), self._mark)
        keeping = _Keeping(
            "operator",
            putting.kind,
            print_,
            vault.seal(json.dumps(dict(putting.data))),
            putting.address,
            putting.account,
            putting.account_name,
            not stays and self._bound(putting.name, putting.data),
            putting.by,
            putting.by_real,
            state,
            words,
            ends=putting.ends,
        )
        async with held.transaction() as uow:
            await _keep(uow, key, putting.system, keeping)
            await uow.conn.execute(
                "DELETE FROM orchestration.system_sign_ins WHERE key_id = %s", (key,)
            )
            verb = "added" if row is None else "updated"
            now = PointsTo(putting.address, putting.account, putting.account_name).words
            line = (
                systems_line(LineKind.KEY_ADDED, system=putting.name, now=now)
                if row is None
                else systems_line(
                    LineKind.KEY_RENEWED,
                    system=putting.name,
                    was=PointsTo(row["address"], row["account"], row["account_name"]).words,
                    now=now,
                )
            )
            await _history.record_systems_change(
                uow, UserId(putting.by), line, changed_by_real=putting.by_real
            )
        if stays:
            log.info("an Admin %s %s's key, which stays in platform-api", verb, putting.name)
            if row is not None and _in_n8n(row):
                try:
                    await held.delete_credential(key)
                except (N8nError, httpx.HTTPError, LockLost) as error:
                    log.warning(
                        "n8n still holds %s's key from before, so the next sweep deletes it: %s",
                        putting.name,
                        answered(error),
                    )
            return Put(tried)
        # The record comes first, with n8n's stamps empty, so n8n never holds the new key
        # under the record of the old (the Fable review of DG9, minor 5). Until it is stamped,
        # no check counts the key as made, a sweep makes it again from the record, and no live
        # workflow goes off for want of it (`ours`).
        try:
            await held.delete_credential(key)
            made = await held.create_credential(key, putting.name, putting.kind, putting.data, home)
            async with held.transaction() as uow:
                await uow.conn.execute(
                    "UPDATE orchestration.system_keys SET n8n_created_at = %s,"
                    " n8n_updated_at = %s WHERE id = %s AND fingerprint = %s",
                    (made.created_at, made.updated_at, key, print_),
                )
        except (N8nError, httpx.HTTPError, LockLost) as error:
            log.warning(
                "%s's key was saved and not put in n8n, so the next sweep makes it: %s",
                putting.name,
                answered(error),
            )
            return Put(tried)
        log.info("an Operator %s %s's key in n8n", verb, putting.name)
        return Put(tried)

    async def sign_in(
        self, signing: SigningIn, who: ServiceAccount, may_move: MayMove | None = None
    ) -> Put:
        """A service account for a system that signs in, tested first, with nothing kept until it
        passes. The provider is asked before the key lock is taken, so a slow answer keeps no other
        key work waiting."""
        if self._api is None or self._vault is None:
            return Put(CANT_KEEP_SIGN_IN)
        provider = signing_in_at(signing.system)
        signed = await self._sign_ins.connect(provider, who, signing.address)
        if not isinstance(signed, SignedIn):
            if isinstance(signed, NotPassed):
                await self.sign_in_refused(signing, provider.way_of(who))
            return Put(signed)
        kept = await self.keep_signed_in(signing, signed, may_move)
        assert kept is not None
        if isinstance(kept, Moves):
            return Put(Passed(signed.found.words, signed.found.account), kept)
        return Put(kept)

    async def keep_signed_in(
        self,
        signing: SigningIn,
        signed: SignedIn,
        may_move: MayMove | None = None,
        use_up: UseUp | None = None,
    ) -> Passed | TryLater | Moves | None:
        """Puts a sign-in that passed its test in use, and lends n8n its token. `Moves` when
        `may_move` says no to what that changes. None when the attempt it comes from ended
        meanwhile."""
        if self._api is None or self._vault is None:
            return CANT_KEEP_SIGN_IN
        agreed: Moves | None = None
        taken_out: str | None = None
        try:
            async with self._holding() as held:
                # A test of the sign-in in use may tell its account meanwhile, without the key
                # lock, so a yes holds only for what the save finds in place.
                for _ in range(AGREES):
                    kept = await self._keep_sign_in(held, signing, signed, agreed, use_up)
                    if not isinstance(kept, Moves):
                        break
                    if may_move is not None and not await may_move(kept):
                        break
                    if kept.was is not None:
                        taken_out = await self._take_out(held, signing.system)
                    agreed = kept
                else:
                    kept = TryLater(NOTHING_CHANGED)
                if (lends := kept if isinstance(kept, str) else taken_out) is not None:
                    await self._lend_now(held, lends)
                if not isinstance(kept, str):
                    return kept
        except LockLost:
            return TryLater(NOTHING_CHANGED)
        except (N8nError, httpx.HTTPError) as error:
            log.warning("n8n kept %s's key from before: %s", signing.name, answered(error))
            return TryLater(NOTHING_CHANGED)
        log.info(
            "an Admin connected %s %s",
            signing.name,
            signing_in_at(signing.system).way_of(signed.who).said,
        )
        return Passed(signed.found.words, signed.found.account)

    async def remove(
        self,
        system: str,
        name: str,
        by: UserId,
        by_real: UserId | None,
        may_remove: MayRemove,
        *,
        settings_too: bool,
    ) -> Literal["removed", "asked", "from_settings"] | TryLater | None:
        """Takes a system's key out of n8n, then out of our database, with all a sign-in holds
        (ADR 0080). When either one fails the platform still holds it, and the next sweep puts it
        back in n8n. With `settings_too`, the platform's settings connect the system as well, and
        that connection is used again at once. None for a system with no key."""
        if self._api is None:
            return TryLater(NOTHING_CHANGED)
        try:
            async with self._holding() as held:
                async with self._db.connection("orchestration") as conn:
                    row = await (
                        await conn.execute(
                            "SELECT k.id, k.source, k.address, k.account, k.account_name,"
                            " coalesce(k.updated_at, k.added_at) AS saved_at, s.scopes,"
                            " s.sealed AS signs_in_with FROM orchestration.system_keys k"
                            " LEFT JOIN orchestration.system_sign_ins s ON s.key_id = k.id"
                            " WHERE k.system = %s",
                            (system,),
                        )
                    ).fetchone()
                if row is None:
                    return None
                if row["source"] == "settings":
                    return "from_settings"
                sealed = row["signs_in_with"]
                changes = frozenset[str]()
                way = None
                if sealed is not None:
                    provider = signing_in_at(system)
                    changes = provider.changes_in(row["scopes"] or ())
                    way = provider.way_of(self._sign_ins.who_kept(sealed))
                was = WasUsed(_points_to(row), changes)
                if not await may_remove(Removing(was, way, row["saved_at"])):
                    return "asked"
                await self._take_out(held, system)
                async with held.transaction() as uow:
                    await uow.conn.execute(
                        "DELETE FROM orchestration.system_keys WHERE id = %s", (row["id"],)
                    )
                    await uow.conn.execute(
                        "INSERT INTO orchestration.system_keys_removed AS r"
                        " (system, key_id, removals) VALUES (%s, %s, 1) ON CONFLICT (system)"
                        " DO UPDATE SET key_id = EXCLUDED.key_id, removals = r.removals + 1",
                        (system, row["id"]),
                    )
                    if system in self._keys:
                        await self._seed(uow, system)
                    line = systems_line(
                        LineKind.KEY_REMOVED_BY_ADMIN,
                        system=name,
                        was=was.points.words,
                        then=SETTINGS_KEY_AGAIN if settings_too else "",
                    )
                    await _history.record_systems_change(uow, by, line, changed_by_real=by_real)
        except (LockLost, N8nError, httpx.HTTPError, psycopg.Error) as error:
            log.warning("%s's key was not removed: %s", system, type(error).__name__)
            return TryLater(NOTHING_CHANGED)
        log.info("an Admin removed %s's key", system)
        return "removed"

    async def _take_out(self, held: _Held, system: str) -> str | None:
        """Takes a key out of n8n before another place, account or less access is saved, so no save
        says it is done while n8n can still use the old one. The next lend or sweep puts back what
        the platform holds then."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT id FROM orchestration.system_keys WHERE system = %s", (system,)
                )
            ).fetchone()
        if row is None:
            return None
        await held.delete_credential(row["id"])
        return row["id"]

    async def _lend_now(self, held: _Held, key: str) -> None:
        """Lends a sign-in just saved its token, so n8n needn't wait for the next sweep."""
        assert self._api is not None
        try:
            if (home := await self._home()) is None:
                return
            listed = [c for c in await self._api.credentials() if c.id == key]
            gone = {r.id for r in await self._remove_foreign(held, listed, home)}
            await self._ensure(held, home, [c for c in listed if c.id not in gone], only=key)
        except (N8nError, httpx.HTTPError, LockLost) as error:
            log.warning("n8n is lent key %s at the next sweep: %s", key, answered(error))

    async def _keep_sign_in(
        self,
        held: _Held,
        signing: SigningIn,
        signed: SignedIn,
        agreed: Moves | None,
        use_up: UseUp | None,
    ) -> str | Moves | None:
        assert self._vault is not None
        provider = signing_in_at(signing.system)
        async with held.transaction() as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT k.id, k.source, k.address, k.account, k.account_name, k.fingerprint,"
                    " k.n8n_created_at, k.n8n_updated_at, s.scopes, s.sealed AS signs_in_with"
                    " FROM orchestration.system_keys k"
                    " LEFT JOIN orchestration.system_sign_ins s ON s.key_id = k.id"
                    " WHERE k.system = %s",
                    (signing.system,),
                )
            ).fetchone()
            key = row["id"] if row is not None else await _id_before(uow.conn, signing.system)
            client = signed.who.client_id if isinstance(signed.who, ServiceAccount) else None
            told = signed.found.account
            # A person's sign-in is never kept without its account (`SignIns.swap`).
            whose = told or Account(cast(str, client))
            mine = row is not None and row["source"] == "sign_in"
            if (
                row is not None
                and mine
                and row["address"] == signing.address
                and self._sign_ins.client_of(row["signs_in_with"]) == client
            ):
                whose = _same_account(row, client, told)
            now = PointsTo(signing.address, whose.id, whose.name)
            was = None
            if row is not None:
                was = WasUsed(_points_to(row), provider.changes_in(row["scopes"] or ()))
            moves = Moves(was, now, signed.found.scopes)
            same = was is not None and was.points == now and not moves.less
            # The token of another account, or of more access, goes with its key, so n8n never
            # holds it under this record.
            lent = mine and same
            if not same and (agreed is None or agreed.was != was):
                return moves
            if use_up is not None and not await use_up(uow):
                return None
            # A person's sign-in works only as long as the secret of the app it went through.
            by_person = isinstance(signed.who, PersonSignIn)
            app = await app_kept(uow, self._vault, provider.id) if by_person else None
            keeping = _Keeping(
                "sign_in",
                signing.kind,
                row["fingerprint"] if row is not None and lent else None,
                None,
                signing.address,
                whose.id,
                whose.name,
                False,
                signing.by,
                signing.by_real,
                "working",
                signed.found.words,
                (row["n8n_created_at"], row["n8n_updated_at"])
                if row is not None and lent
                else (None, None),
                ends=None if app is None else app.ends,
            )
            await _keep(uow, key, signing.system, keeping)
            await self._sign_ins.keep(uow, key, signed)
            access = signed_in_to(
                provider.way_of(signed.who).said, provider.can(signed.found.scopes)
            )
            if row is None:
                line = systems_line(
                    LineKind.SIGN_IN_ADDED, system=signing.name, now=now.words, access=access
                )
            else:
                line = systems_line(
                    LineKind.SIGN_IN_RENEWED,
                    system=signing.name,
                    was=_points_to(row).words,
                    had=""
                    if row["scopes"] is None
                    else signed_in_to(
                        provider.way_of(self._sign_ins.who_kept(row["signs_in_with"])).said,
                        provider.can(row["scopes"]),
                    ),
                    now=now.words,
                    access=access,
                )
            await _history.record_systems_change(
                uow, UserId(signing.by), line, changed_by_real=signing.by_real
            )
        return key

    async def sign_in_refused(self, signing: SigningIn, way: Way) -> None:
        """The line names no client ID, as a secret may have been pasted there by mistake."""
        line = systems_line(
            LineKind.SIGN_IN_REFUSED, system=signing.name, now=signing.address, way=way.said
        )
        async with self._db.transaction("orchestration") as uow:
            await _history.record_systems_change(
                uow, UserId(signing.by), line, changed_by_real=signing.by_real
            )

    async def _refresh_sign_ins(self) -> None:
        """Keeps a token with at least half its time left for each sign-in, whether or not a
        workflow runs, so a sign-in that is over shows within the hour. It holds no key lock: the
        next sweep lends n8n what it finds here."""
        async with self._db.connection("orchestration") as conn:
            rows = await (await conn.execute(_SIGN_INS)).fetchall()
        for row in rows:
            # A renewal that brought no answer is asked about again while it still can be.
            again = (
                row["renewing_at"] is not None or self._db.clock() - row["checked_at"] >= TEST_AGAIN
            )
            if self._due(row) or (row["state"] == "not_working" and again):
                await self._test_sign_in(row)
                continue
            token = await self._sign_ins.token(row["id"])
            if isinstance(token, NotPassed) and row["state"] != "not_working":
                await self._found(row, token)
            elif isinstance(token, Token) and self._answers_anew(row, token):
                await self._test_sign_in(row)

    def _answers_anew(self, row: Mapping[str, Any], token: Token) -> bool:
        """Whether the provider's answer names other access than before, so the card says it."""
        was = self._sign_ins.who_kept(row["signs_in_with"])
        return isinstance(was, PersonSignIn) and was.answered != token.answered

    async def _test_sign_in(self, row: Mapping[str, Any]) -> Tested:
        """Signs in anew and reads once more, and keeps what it found, unless an Admin saved
        another sign-in meanwhile. It holds no key lock, as no key in n8n is touched."""
        token = await self._sign_ins.token(row["id"], anew=True)
        if token is None:
            return TryLater(NOTHING_CHANGED)
        found = (
            await self._sign_ins.test(
                signing_in_at(row["system"]),
                token,
                row["address"],
                self._sign_ins.who_kept(row["signs_in_with"]),
            )
            if isinstance(token, Token)
            else token
        )
        if not isinstance(found, Found):
            return await self._found(row, found)
        return await self._found(row, Passed(found.words, found.account), found.site_id)

    async def _found(
        self, row: Mapping[str, Any], tested: Tested, site_id: str | None = None
    ) -> Tested:
        state = state_of(tested)
        told = tested.account if isinstance(tested, Passed) else None
        whose = _same_account(row, self._sign_ins.client_of(row["signs_in_with"]), told)
        async with self._db.transaction("orchestration") as uow:
            # Two copies may find the same at once, and the history says an ended sign-in once.
            was = await (
                await uow.conn.execute(
                    "SELECT state FROM orchestration.system_keys WHERE id = %s FOR UPDATE",
                    (row["id"],),
                )
            ).fetchone()
            kept = await uow.conn.execute(
                "UPDATE orchestration.system_keys SET checked_at = %s, state = %s,"
                " state_words = %s, tested_at = %s, account = %s, account_name = %s"
                " WHERE id = %s AND EXISTS (SELECT 1 FROM orchestration.system_sign_ins"
                " WHERE key_id = system_keys.id AND sign_in_id = %s)",
                (
                    uow.now,
                    *(state or (row["state"], row["state_words"])),
                    row["tested_at"] if state is None else uow.now,
                    whose.id,
                    whose.name,
                    row["id"],
                    row["sign_in_id"],
                ),
            )
            if was is None or kept.rowcount == 0:
                return TryLater(NOTHING_CHANGED)
            if site_id is not None:
                await uow.conn.execute(
                    "UPDATE orchestration.system_sign_ins SET site_id = %s WHERE key_id = %s",
                    (site_id, row["id"]),
                )
            if isinstance(tested, NotPassed) and was["state"] == "working":
                line = systems_line(
                    LineKind.SIGN_IN_ENDED,
                    system=name_in_n8n(row["system"]),
                    now=_points_to(row).words,
                    way=signing_in_at(row["system"])
                    .way_of(self._sign_ins.who_kept(row["signs_in_with"]))
                    .said,
                )
                await _history.record_systems_change(uow, DEPLOY, line, changed_by_real=None)
        return tested

    async def check(self, system: str) -> Tested | None:
        """A test of the key the system has now, kept as its state. None when it has none."""
        if self._api is None:
            return None
        async with self._db.connection("orchestration") as conn:
            signs_in = await (
                await conn.execute(_SIGN_INS + " WHERE k.system = %s", (system,))
            ).fetchone()
        if signs_in is not None:
            return await self._test_sign_in(signs_in)
        try:
            async with self._holding() as held:
                async with self._db.connection("orchestration") as conn:
                    row = await (
                        await conn.execute(_ROW + " WHERE system = %s", (system,))
                    ).fetchone()
                if row is None or not (_in_n8n(row) or stays_here(system, row["kind"])):
                    return None
                return await self._test_again(held, row)
        except LockLost:
            return TryLater(NOTHING_CHANGED)

    async def _try(self, held: _Held, putting: Putting, home: str) -> Tested:
        assert self._api is not None
        if stays_here(putting.system, putting.kind):
            return await self._tested(
                "", putting.system, putting.kind, putting.address, putting.data
            )
        trial = f"{TRYING}{secrets.token_hex(5)}"
        try:
            await held.create_credential(trial, putting.name, putting.kind, putting.data, home)
        except N8nError as error:
            if error.status == 400:
                return NotPassed(
                    _scrubbed(
                        f"n8n didn’t take what was filled in: {error}", secrets_in(putting.data)
                    )
                )
            return TryLater(CANT_TEST_NOW)
        except httpx.HTTPError:
            return TryLater(CANT_TEST_NOW)
        try:
            tested = await self._tested(
                trial, putting.system, putting.kind, putting.address, putting.data
            )
            await held.still()
            return tested
        finally:
            # No other copy makes a key with this id, so it goes with or without the lock.
            try:
                await self._api.delete_credential(trial)
            except (N8nError, httpx.HTTPError) as error:
                log.warning("could not delete the key tried for %s: %s", putting.name, error)

    async def _tested(
        self,
        key: str,
        system_id: str,
        kind: str,
        address: str | None,
        data: Mapping[str, Any] | None,
        *,
        from_settings: bool = False,
    ) -> Tested:
        """Our own connection test for a system that has one, and n8n's for any other. From
        n8n, a 500, its 5-second limit and a lookup that failed for now are its own trouble, not
        the key's (spike DG-S1, change 6)."""
        assert self._api is not None
        system = CATALOGUE.get(cast(Any, system_id))
        name = system_id if system is None else system.name
        if (own := OWN_TESTS.get(cast(Any, system_id))) is not None:
            if address is None or data is None:
                return TryLater(CANT_OPEN)
            return await run_own_test(self._outside, own, name, address, data)
        found = Passed()
        # A key the settings give names no account, or every workflow that uses it would pause.
        # The platform's own address, the practice Jira's, is one our guarded client never calls.
        if (
            not from_settings
            and address is not None
            and (whose := WHOSE_KEY.get(kind)) is not None
            and not self._addresses.named(address)
        ):
            if data is None:
                return TryLater(CANT_OPEN)
            said_whose = await run_own_test(self._outside, whose, name, address, data)
            if not isinstance(said_whose, Passed):
                return said_whose
            found = said_whose
        try:
            works, said = await self._api.test_credential(key)
        except N8nError as error:
            if error.status is not None and error.status >= 500:
                return TryLater(CANT_TEST_NOW)
            log.warning("n8n's test of %s's key answered %s", name, answered(error))
            return NotPassed(COULDNT_TEST.format(name=name))
        except httpx.HTTPError:
            return TryLater(CANT_TEST_NOW)
        if works:
            return found
        if any(trouble in said for trouble in TRY_AGAIN_SAID):
            return TryLater(CANT_TEST_NOW)
        if ENDED_SAID in said:
            return TryLater(CERTIFICATE_ENDED.format(name=name))
        if any(code in said for code in NOT_TRUSTED_SAID):
            return TryLater(CERTIFICATE.format(name=name))
        if "No testing function found" in said:
            return NoTest()
        if outside_ssrf(system_id):
            return NotPassed(DATABASE_DIDNT_CONNECT.format(name=name))
        hidden = () if data is None else secrets_in(data)
        return NotPassed(_scrubbed(f"{name} didn’t accept it. n8n said: {said}", hidden))

    async def _test_again(self, held: _Held, row: Mapping[str, Any]) -> Tested:
        try:
            tested = await self._refused_now(row) or await self._tested(
                row["id"],
                row["system"],
                row["kind"],
                row["address"],
                self._data_of(row),
                from_settings=row["source"] == "settings",
            )
        except (N8nError, httpx.HTTPError) as error:
            tested = TryLater(f"{CANT_TEST_NOW} ({answered(error)})")
        found = state_of(tested)
        whose = tested.account if isinstance(tested, Passed) else None
        async with held.transaction() as uow:
            if found is None:
                await uow.conn.execute(
                    "UPDATE orchestration.system_keys SET checked_at = %s WHERE id = %s",
                    (uow.now, row["id"]),
                )
            else:
                await uow.conn.execute(
                    "UPDATE orchestration.system_keys SET state = %s, state_words = %s,"
                    " tested_at = %s, account = %s, account_name = %s WHERE id = %s",
                    (
                        *found,
                        uow.now,
                        row["account"] if whose is None else whose.id,
                        row["account_name"] if whose is None else whose.name,
                        row["id"],
                    ),
                )
        return tested

    async def _refused_now(self, row: Mapping[str, Any]) -> NotPassed | None:
        """Why Settings, Systems would refuse a kept key's address today, for a name that leads
        elsewhere since the save, or a key saved before the rule. The platform team chose an
        address the settings give, and a database's key holds the address that was checked."""
        address, given = row["address"], self.given(row["system"])
        chosen = row["source"] == "settings" or (given is not None and given.asks == address)
        if address is None or chosen or outside_ssrf(row["system"]):
            return None
        host = host_of(address)
        if host is None:
            return None
        why = self._addresses.refusal(address, host, await self._addresses.vetted(host))
        return None if why is None else NotPassed(why)

    async def adopt(self) -> None:
        """Each key Key Vault gives through the platform's settings becomes its system's System
        key, with its fixed id from before, unless an Operator has added that system: theirs is
        the one in use. Its address is where platform-api reads the system with it. One the
        settings no longer give keeps its record until the next sweep deletes it from n8n, so
        nothing reads the system at another place while the record still names this one.

        The settings history says each key that came or went, once. Some systems are read at the
        same address with no key, so nothing else would show it."""
        async with self._alone() as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT system, source, refused FROM orchestration.system_keys"
                )
            ).fetchall()
            going = {row["system"] for row in rows if row["refused"] == NO_LONGER_GIVEN}
            for row in rows:
                system = row["system"]
                if row["source"] == "settings" and system not in {*self._keys, *going}:
                    await uow.conn.execute(
                        "UPDATE orchestration.system_keys SET refused = %s, n8n_created_at = NULL,"
                        " n8n_updated_at = NULL WHERE system = %s",
                        (NO_LONGER_GIVEN, system),
                    )
                    await _note(uow, LineKind.KEY_REMOVED, system)
            had = {row["system"] for row in rows} - going
            for system in self._keys:
                await self._seed(uow, system)
                if system not in had:
                    await _note(uow, LineKind.KEY_GIVEN, system)

    async def in_use(self, system: str) -> KeyInUse | None:
        """The key our own blocks call the system with now: the one its row names, so the place
        a deploy record names is the place they call (DG13)."""
        key = await self.key_now(system)
        return key if isinstance(key, KeyInUse) else None

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        """For a system that signs in this may ask its provider for a token, so call it with no
        database connection or key lock held."""
        async with self._db.connection("orchestration") as conn:
            row = await (await conn.execute(_ROW + " WHERE system = %s", (system,))).fetchone()
        if row is None:
            return None
        if row["source"] == "sign_in":
            return await self._signed_in(row)
        data = self._data_of(row)
        if row["address"] is None or data is None:
            return KeyUnusable(system)
        from_settings = row["source"] == "settings"
        return KeyInUse(
            row["system"],
            row["kind"],
            data,
            row["address"],
            row["account"],
            from_settings,
            ends_on=row["token_ends_on"],
        )

    async def _signed_in(self, row: Mapping[str, Any]) -> KeyInUse | KeyUnusable:
        system = row["system"]
        api = await self._sign_ins.api_of(row["id"])
        match await self._sign_ins.token(row["id"]):
            case Token() as token if api is not None:
                return KeyInUse(
                    system,
                    row["kind"],
                    {"accessToken": token.access},
                    row["address"],
                    row["account"],
                    from_settings=False,
                    signs_in=SignedInAt(api, token.scopes),
                )
            case NotPassed():
                return KeyUnusable(system, "refused")
            case TryLater() as later if later is not sign_ins.CANT_OPEN:
                return KeyUnusable(system, "no_answer")
            case _:
                return KeyUnusable(system)

    async def over(self, systems: Collection[str]) -> tuple[str, SignInOver] | None:
        """The first of these systems, by the names a deploy record gives them, whose steps in n8n
        would find no key that works: its sign-in is over, or n8n's token ended (ADR 0071, section
        7). It reads our own database and asks nobody."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT k.system, k.state, k.lent_ends_at, s.refused, s.token_ends_at"
                    " FROM orchestration.system_keys k"
                    " JOIN orchestration.system_sign_ins s ON s.key_id = k.id ORDER BY k.system"
                )
            ).fetchall()
        now = self._db.clock()
        for row in rows:
            name = CATALOGUE[row["system"]].said
            if name not in systems:
                continue
            if row["state"] == "not_working" or row["refused"] is not None:
                return name, "refused"
            if row["lent_ends_at"] is None or row["lent_ends_at"] <= now:
                return name, "not_lent" if row["token_ends_at"] > now else "no_answer"
        return None

    async def why_refused(self, keys: Collection[str]) -> KeyRefusal | None:
        """Tries the sign-in one of these keys was lent from, as Check now does, so the card and
        Needs you say what the run says. It only reads."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(_SIGN_INS + " WHERE k.id = ANY(%s)", (list(keys),))
            ).fetchone()
        if row is None:
            return None
        system = CATALOGUE[row["system"]].said
        try:
            async with asyncio.timeout(WHY_REFUSED_SECONDS):
                tested = await self._test_sign_in(row)
        except TimeoutError:
            return KeyRefusal(system, "cant_tell")
        match tested:
            case NotPassed():
                return KeyRefusal(system, "over")
            case Passed():
                token = await self._sign_ins.kept(row["id"])
                if token is None:
                    return KeyRefusal(system, "cant_tell")
                return KeyRefusal(
                    system, "works", may_change=signing_in_at(row["system"]).changes in token.scopes
                )
            case _:
                return KeyRefusal(system, "cant_tell")

    async def _seed(self, uow: UnitOfWork, system: KeySystem) -> None:
        key = self._keys[system]
        address = key.asks
        account = key.data.get("email") or key.data.get("user") or None
        await uow.conn.execute(
            "INSERT INTO orchestration.system_keys (id, system, kind, checked_at, source,"
            " address, account, added_at) VALUES (%s, %s, %s, %s, 'settings', %s, %s, %s)"
            " ON CONFLICT (system) DO UPDATE SET kind = EXCLUDED.kind,"
            " address = EXCLUDED.address, account = EXCLUDED.account,"
            " refused = nullif(system_keys.refused, %s)"
            " WHERE system_keys.source = 'settings'",
            (
                await _id_before(uow.conn, system, SETTINGS_IDS[system]),
                system,
                self._keys[system].kind,
                uow.now,
                address,
                account,
                uow.now,
                NO_LONGER_GIVEN,
            ),
        )

    async def _remove_foreign(
        self, held: _Held, listed: Sequence[N8nCredential], home: str
    ) -> list[KeyRemoved]:
        async with self._db.connection("orchestration") as conn:
            ours = {r["id"]: r for r in await (await conn.execute(_ROW)).fetchall()}
            quarantined = {
                row["key_id"]
                for row in await (
                    await conn.execute("SELECT key_id FROM orchestration.n8n_quarantined_keys")
                ).fetchall()
            }
        removed: list[KeyRemoved] = []
        for credential in listed:
            record = ours.get(credential.id)
            if record is not None and _vouched(record, credential, home):
                continue
            if credential.id in quarantined and credential.project == home:
                continue
            await held.delete_credential(credential.id)
            changed = record is not None and record["n8n_created_at"] is not None
            removed.append(KeyRemoved(credential.id, credential.project, changed))
            log.warning(
                "deleted %s key %s from n8n project %s",
                "a changed platform" if changed else "a",
                credential.id,
                credential.project,
            )
        async with held.transaction() as uow:
            for gone in removed:
                if gone.changed:
                    await uow.conn.execute(
                        "UPDATE orchestration.system_keys SET n8n_created_at = NULL,"
                        " n8n_updated_at = NULL WHERE id = %s",
                        (gone.id,),
                    )
                await uow.conn.execute(
                    "UPDATE orchestration.n8n_key_tests SET gone_at = coalesce(gone_at, %s)"
                    " WHERE key_id = %s",
                    (uow.now, gone.id),
                )
        return removed

    async def _ensure(
        self, held: _Held, home: str, listed: Sequence[N8nCredential], *, only: str | None = None
    ) -> None:
        """Makes each System key n8n does not hold, and makes anew one with new data or another
        name. A key Key Vault no longer gives through the settings is deleted, with its record.
        `only` looks at one key."""
        there = {c.id: c.name for c in listed}
        async with self._db.connection("orchestration") as conn:
            rows = await (await conn.execute(_ROW + " ORDER BY system")).fetchall()
        for row in rows:
            if only not in (None, row["id"]):
                continue
            if row["source"] == "settings" and row["system"] not in self._keys:
                if row["id"] in there:
                    await held.delete_credential(row["id"])
                await self._forget(held, row["id"])
                continue
            try:
                if row["source"] == "sign_in":
                    await self._lend(held, row, home, there)
                    continue
                if stays_here(row["system"], row["kind"]):
                    await self._test_if_due(held, row)
                    continue
                data = await self._full_data(row)
                if data is None:
                    log.warning("the platform can't open %s's key, so it is not made", row["id"])
                    continue
                named = there.get(row["id"]) == name_in_n8n(row["system"])
                present = named and row["n8n_created_at"] is not None
                compared = _compared(row["kind"], data, row["fingerprint"], self._mark)
                same = compared == "same"
                if same and present:
                    await self._tell_apart(held, row, data)
                    await self._test_if_due(held, row)
                    continue
                if (
                    same
                    and row["refused"] is not None
                    and self._db.clock() - row["checked_at"] < MAKE_AGAIN
                ):
                    continue
                if row["id"] in there:
                    await held.delete_credential(row["id"])
                noted = _RENEWALS.get(compared) if row["source"] == "settings" else None
                await self._make(held, row, data, home, noted)
            except (N8nError, httpx.HTTPError) as error:
                log.warning("could not make %s's key in n8n: %s", row["system"], answered(error))

    async def _lend(
        self, held: _Held, row: Mapping[str, Any], home: str, there: Mapping[str, str]
    ) -> None:
        """Lends n8n the newest token the platform keeps, unless n8n holds it already. The token
        is read under the key lock, so a copy never puts an older one back."""
        form = signs_in_with(CATALOGUE[row["system"]], row["kind"])
        token = await self._sign_ins.kept(row["id"])
        if form is None or token is None:
            log.warning("the platform can't open %s's sign-in, so n8n is lent nothing", row["id"])
            return
        lent, name = LentToken(token.access, token.ends_at, form.api), name_in_n8n(row["system"])
        present = there.get(row["id"]) == name and _in_n8n(row)
        if present and _compared(row["kind"], lent.data, row["fingerprint"], self._mark) == "same":
            return
        if present:
            now = await held.replace_lent_token(row, lent)
        else:
            if row["id"] in there:
                await held.delete_credential(row["id"])
            now = await held.create_credential(row["id"], name, row["kind"], lent.data, home)
        print_ = fingerprint(row["kind"], lent.data, secrets.token_hex(8), self._mark)
        async with held.transaction() as uow:
            await uow.conn.execute(
                "UPDATE orchestration.system_keys SET fingerprint = %s, n8n_created_at = %s,"
                " n8n_updated_at = %s, refused = NULL, bound = true, lent_ends_at = %s"
                " WHERE id = %s",
                (print_, now.created_at, now.updated_at, token.ends_at, row["id"]),
            )
        log.info("lent n8n the use of %s until %s", name, token.ends_at.isoformat())

    async def _test_if_due(self, held: _Held, row: Mapping[str, Any]) -> None:
        if self._due(row):
            await self._test_again(held, row)

    def _due(self, row: Mapping[str, Any]) -> bool:
        now, last = self._db.clock(), row["tested_at"]
        due = last is None or now - last >= TEST_DAILY
        return due and now - row["checked_at"] >= TEST_AGAIN

    async def _full_data(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        """What n8n is given for the key. A key from the settings gains what the platform sets in
        every key, as an Operator's did when it was put."""
        data = self._data_of(row)
        if data is None or row["source"] != "settings":
            return data
        system = CATALOGUE.get(row["system"])
        host = None if system is None else host_in(system, data)
        if system is None or host is None:
            return data
        return {**data, **platform_fields(system.setup, host, await self._fields(row["kind"]))}

    def _data_of(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        if row["source"] == "settings":
            key = self._keys.get(row["system"])
            return None if key is None else dict(key.data)
        if row["source"] == "sign_in":
            return None
        opened = None if self._vault is None else self._vault.open(row["sealed"])
        return None if opened is None else cast(dict[str, Any], json.loads(opened))

    async def _fields(self, kind: str) -> frozenset[str]:
        assert self._api is not None
        if kind not in self._sendable:
            self._sendable[kind] = await self._api.credential_fields(kind)
        return self._sendable[kind]

    async def _tell_apart(
        self, held: _Held, row: Mapping[str, Any], data: Mapping[str, Any]
    ) -> None:
        """Brings a fingerprint from before its secrets had a part of their own up to date, so the
        next new secret can be told from other new data."""
        if row["fingerprint"].count(":") > 1:
            return
        print_ = fingerprint(row["kind"], data, secrets.token_hex(8), self._mark)
        async with held.transaction() as uow:
            await uow.conn.execute(
                "UPDATE orchestration.system_keys SET fingerprint = %s"
                " WHERE id = %s AND fingerprint = %s",
                (print_, row["id"], row["fingerprint"]),
            )

    async def _make(
        self,
        held: _Held,
        row: Mapping[str, Any],
        data: Mapping[str, Any],
        home: str,
        noted: LineKind | None,
    ) -> None:
        """Makes the key, then has n8n test it. What n8n answers this create is the record, for
        good. A key n8n won't take is tried again within the hour. One whose test fails stays,
        and Settings, Systems says it isn't working. `noted` is what the settings history says of
        it, in the transaction that keeps its fingerprint, so it is said once."""
        name = name_in_n8n(row["system"])
        print_ = fingerprint(row["kind"], data, secrets.token_hex(8), self._mark)
        try:
            made = await held.create_credential(row["id"], name, row["kind"], data, home)
        except N8nError as error:
            if error.status != 400:
                raise
            async with held.transaction() as uow:
                await uow.conn.execute(
                    "UPDATE orchestration.system_keys SET fingerprint = %s, n8n_created_at = NULL,"
                    " n8n_updated_at = NULL, refused = %s, checked_at = %s WHERE id = %s",
                    (print_, f"n8n didn’t take the key: {answered(error)}", uow.now, row["id"]),
                )
                if noted is not None:
                    await _note(uow, noted, row["system"])
            log.warning("n8n didn't take %s's key: %s", name, answered(error))
            return
        async with held.transaction() as uow:
            await uow.conn.execute(
                "UPDATE orchestration.system_keys SET fingerprint = %s, n8n_created_at = %s,"
                " n8n_updated_at = %s, refused = NULL, checked_at = %s, bound = %s WHERE id = %s",
                (
                    print_,
                    made.created_at,
                    made.updated_at,
                    # Due now, so the next sweep tests the key if the test below is cut off.
                    uow.now - TEST_AGAIN,
                    self._bound(name, data),
                    row["id"],
                ),
            )
            if noted is not None:
                await _note(uow, noted, row["system"])
        log.info("made %s's key in n8n", name)
        await self._test_again(held, {**row, "n8n_created_at": made.created_at})

    @staticmethod
    def _bound(name: str, data: Mapping[str, Any]) -> bool:
        """n8n holds the key to one host, by the allowed domains the platform set in it. Where
        n8n's type has no such fields, or the platform found no host, it is unbound, and only its
        own system's blocks get it (the Fable review of DG9, M3)."""
        bound = data.get("allowedHttpRequestDomains") == "domains" and bool(
            data.get("allowedDomains")
        )
        if not bound:
            log.warning("%s's key can't be held to its host, so only its own blocks get it", name)
        return bound

    async def _forget(self, held: _Held, key: str) -> None:
        async with held.transaction() as uow:
            await uow.conn.execute("DELETE FROM orchestration.system_keys WHERE id = %s", (key,))

    async def plant(self) -> str | None:
        """The daily self-test: a key the platform does not record as its own, in its own
        project, which the next sweep must delete within a minute. None when one was planted
        within the day."""
        if self._api is None:
            return None
        home = await self._home()
        if home is None:
            return None
        async with self._db.connection("orchestration") as conn:
            last = await (
                await conn.execute("SELECT max(planted_at) AS at FROM orchestration.n8n_key_tests")
            ).fetchone()
        if (
            last is not None
            and last["at"] is not None
            and self._db.clock() - last["at"] < TEST_EVERY
        ):
            return None
        key = f"wab-test-{secrets.token_hex(3)}"
        data = {"accessToken": f"not-a-key-{secrets.token_hex(8)}"}
        async with self._holding() as held:
            try:
                await held.create_credential(key, PLANTED_NAME, PLANTED_KIND, data, home)
            except (N8nError, httpx.HTTPError) as error:
                self._plant_failed = answered(error)
                raise
            self._plant_failed = None
            async with held.transaction() as uow:
                await uow.conn.execute(
                    "INSERT INTO orchestration.n8n_key_tests (key_id, planted_at) VALUES (%s, %s)",
                    (key, uow.now),
                )
        log.info("planted key %s for the credential sweep's daily self-test", key)
        return key

    async def tested(self) -> tuple[bool, str]:
        """The /healthz/ready line: whether the last planted key was gone within GONE_WITHIN, or
        why the last try to plant one failed."""
        if self._plant_failed is not None:
            return False, PLANT_FAILED.format(why=self._plant_failed)
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT planted_at, gone_at FROM orchestration.n8n_key_tests"
                    " ORDER BY planted_at DESC LIMIT 1"
                )
            ).fetchone()
        now = self._db.clock()
        return key_test_line(None if row is None else (row["planted_at"], row["gone_at"]), now)


SETTINGS_IDS: Final[Mapping[KeySystem, str]] = {
    "jira": "wab-jira-read",
    "github": "wab-github-read",
    "slack": "wab-slack-send",
}
"""The ids the keys Key Vault gives through the settings had before System keys, kept so every
workflow that names one keeps working (Appendix E)."""
_SECRET_NAMES: Final = ("token", "secret", "password", "key")


def secrets_in(data: Mapping[str, Any]) -> tuple[str, ...]:
    """The values of a key's fields whose names say they are secret: the one list a save and
    every test after hide from n8n's words. It covers each field n8n marks a password on every
    form Settings, Systems draws (tests/test_system_keys.py)."""
    return tuple(
        value
        for name, value in data.items()
        if isinstance(value, str) and value and any(s in name.lower() for s in _SECRET_NAMES)
    )


def _scrubbed(words: str, hidden: Sequence[str]) -> str:
    """n8n's words with every secret taken out, as written, URL-encoded or in base64, short and on
    one line. A secret of many lines, such as a private key, also goes line by line."""
    lines = {line for value in hidden if "\n" in value for line in value.splitlines()}
    forms = {form for value in {*hidden, *lines} if len(value) >= 4 for form in _written(value)}
    for form in sorted(forms, key=len, reverse=True):
        words = words.replace(form, "…")
    return " ".join(words.split())[:400]


def _written(value: str) -> set[str]:
    raw = value.encode()
    encoded = {base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode()}
    return {
        value,
        quote(value, safe=""),
        quote(value),
        quote_plus(value),
        *encoded,
        *(e.rstrip("=") for e in encoded),
    }


async def _keep(uow: UnitOfWork, key: str, system: str, keeping: _Keeping) -> None:
    await uow.conn.execute(
        "INSERT INTO orchestration.system_keys (id, system, kind, fingerprint,"
        " n8n_created_at, n8n_updated_at, refused, checked_at, source, sealed,"
        " address, account, added_by, connected_by, added_at, state, state_words,"
        " tested_at, bound, account_name, token_ends, token_ends_on)"
        " VALUES (%s, %s, %s, %s, %s, %s, NULL, %s, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO UPDATE SET kind = EXCLUDED.kind, bound = EXCLUDED.bound,"
        " fingerprint = EXCLUDED.fingerprint, n8n_created_at = EXCLUDED.n8n_created_at,"
        " n8n_updated_at = EXCLUDED.n8n_updated_at, refused = NULL,"
        " checked_at = EXCLUDED.checked_at, source = EXCLUDED.source,"
        " sealed = EXCLUDED.sealed, address = EXCLUDED.address,"
        " account = EXCLUDED.account, account_name = EXCLUDED.account_name,"
        " updated_by = EXCLUDED.added_by,"
        # A new place starts the list again. At the same one, whoever saves the key
        # joins those before: the platform can't always see whose account a key is.
        " connected_by = CASE WHEN (system_keys.address, system_keys.account)"
        " IS DISTINCT FROM (EXCLUDED.address, EXCLUDED.account)"
        " THEN EXCLUDED.connected_by"
        " ELSE coalesce(system_keys.connected_by, array_remove("
        "ARRAY[system_keys.added_by, system_keys.updated_by], NULL))"
        " || EXCLUDED.connected_by END,"
        " updated_at = EXCLUDED.added_at, state = EXCLUDED.state,"
        " state_words = EXCLUDED.state_words, tested_at = EXCLUDED.tested_at,"
        " token_ends = EXCLUDED.token_ends, token_ends_on = EXCLUDED.token_ends_on",
        (
            key,
            system,
            keeping.kind,
            keeping.fingerprint,
            *keeping.stamps,
            uow.now,
            keeping.source,
            keeping.sealed,
            keeping.address,
            keeping.account,
            keeping.by,
            [keeping.by],
            uow.now,
            keeping.state,
            keeping.state_words,
            uow.now,
            keeping.bound,
            keeping.account_name,
            None if keeping.ends is None else keeping.ends.said,
            None if keeping.ends is None else keeping.ends.on,
        ),
    )


async def _id_before(conn: Connection, system: str, otherwise: str | None = None) -> str:
    """The id a removed key had in n8n, so the versions that name it work once they are deployed
    again (ADR 0080), or a new one."""
    row = await (
        await conn.execute(
            "SELECT key_id FROM orchestration.system_keys_removed WHERE system = %s", (system,)
        )
    ).fetchone()
    return otherwise or key_id() if row is None else row["key_id"]


def _points_to(row: Mapping[str, Any]) -> PointsTo:
    return PointsTo(row["address"], row["account"], row["account_name"])


def _same_account(row: Mapping[str, Any], client: str | None, told: Account | None) -> Account:
    """The account of a sign-in the platform knows already, as its test told it now. One saved
    under its client ID, since Atlassian gave no id then, keeps that: an id told later is the
    same account's, and a moved place would pause its workflows."""
    if told is None:
        return Account(row["account"], row["account_name"])
    return Account(client, told.name) if row["account"] == client and client else told


_history = ConfirmationStore()
_RENEWALS: Final[Mapping[Compared, LineKind]] = {
    "renewed": LineKind.KEY_RENEWED_IN_SETTINGS,
    "cant_tell": LineKind.KEY_UNSURE,
}


async def _note(uow: UnitOfWork, kind: LineKind, system: str) -> None:
    """A line of the settings history about a key the platform's settings give. It names no
    person, since a restart takes new settings."""
    line = systems_line(kind, system=name_in_n8n(system))
    await _history.record_systems_change(uow, DEPLOY, line, changed_by_real=None)


def answered(error: N8nError | httpx.HTTPError | LockLost) -> str:
    """What n8n answered, by its HTTP status alone, for a log or the health line."""
    status = error.status if isinstance(error, N8nError) else None
    return f"n8n answered {status}" if status is not None else type(error).__name__


def key_test_line(last: tuple[datetime, datetime | None] | None, now: datetime) -> tuple[bool, str]:
    if last is None:
        return False, "no key has been planted yet. The sweep plants one a day"
    planted, gone = last
    if gone is not None and gone - planted <= GONE_WITHIN:
        if now - planted > TEST_EVERY + timedelta(hours=2):
            return False, f"no key has been planted since {planted.isoformat()}"
        return True, f"the key planted at {planted.isoformat()} was removed within a minute"
    if gone is not None:
        return (
            False,
            f"the key planted at {planted.isoformat()} was removed late, at {gone.isoformat()}",
        )
    if now - planted <= GONE_WITHIN:
        return True, f"a key was planted at {planted.isoformat()}, and the sweep is due"
    return False, (
        f"the key planted at {planted.isoformat()} is still in n8n, so a key a member adds may "
        "stay too"
    )


def _in_n8n(record: Mapping[str, Any]) -> bool:
    """n8n took the platform's create, and no sweep has found the key changed since."""
    return record["n8n_created_at"] is not None


def _by_id(records: Iterable[Mapping[str, Any]]) -> dict[str, MadeKey]:
    return {
        r["id"]: made_key(
            r["system"],
            r["kind"],
            r["bound"],
            r["address"] if r["source"] == "sign_in" else None,
        )
        for r in records
    }


def _vouched(record: Mapping[str, Any], credential: N8nCredential, home: str) -> bool:
    """n8n holds the key as the platform made it: made then, changed by nothing since, and in
    the platform's project, which it never leaves. Any change moves n8n's changed time, the
    allowed domains included. A key with a lent token is held to the same: using one never moves
    that time, and the platform records the time of each token it lends (ADR 0071)."""
    return (
        record["refused"] is None
        and record["n8n_created_at"] == credential.created_at
        and record["n8n_updated_at"] == credential.updated_at
        and record["kind"] == credential.kind
        and credential.project == home
    )


def credentials_named(document: Mapping[str, Any] | None) -> set[str]:
    """Every key id a workflow's blocks name."""
    found: set[str] = set()
    for node in cast(list[object], (document or {}).get("nodes") or []):
        if not isinstance(node, dict):
            continue
        named = cast(Mapping[str, Any], node).get("credentials")
        if not isinstance(named, dict):
            continue
        for ref in cast(Mapping[str, Any], named).values():
            if isinstance(ref, dict) and isinstance(
                key := cast(Mapping[str, Any], ref).get("id"), str
            ):
                found.add(key)
    return found
