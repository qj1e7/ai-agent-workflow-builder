import base64
import hashlib
import hmac
import logging
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal, Protocol, cast
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration import confirmations
from platform_api.orchestration.agents import (
    AgentRejected,
    AgentUnavailable,
    ConnectRequest,
    ConnectResult,
    ModelAccess,
    ModelProblem,
    ModelStyle,
    ModelTestPassed,
    ModelTestResult,
)
from platform_api.orchestration.service import RolesNow
from platform_api.shared import Principal, UserId, may_change_settings, new_id, real_of

log = logging.getLogger(__name__)

type Slot = Literal["active", "pending"]
type KnownProviderId = Literal["aisg", "openai", "anthropic", "gemini"]
CHANGES_SHOWN = 20


@dataclass(frozen=True)
class KnownProvider:
    id: KnownProviderId
    name: str
    base_url: str


# Reviewed in PRs, so a model at one of these hosts needs no second Admin to confirm it (ADR 0022,
# ADR 0069).
KNOWN_PROVIDERS: tuple[KnownProvider, ...] = (
    KnownProvider("aisg", "AI Singapore gateway", "https://llm-gateway.aisg.sg"),
    KnownProvider("openai", "OpenAI", "https://api.openai.com/v1"),
    KnownProvider("anthropic", "Anthropic", "https://api.anthropic.com"),
    KnownProvider(
        "gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai"
    ),
)


def host_of(base_url: str) -> str:
    return (urlsplit(base_url).hostname or "").lower()


KNOWN_HOSTS = {host_of(p.base_url): p for p in KNOWN_PROVIDERS}


class KeyBox:
    """Seals model keys at rest under a key derived from SETTINGS_ENCRYPTION_KEY."""

    def __init__(self, secret: str) -> None:
        derived = hashlib.sha256(secret.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(derived))
        self._marks = hashlib.sha256(b"system key fingerprints\0" + secret.encode()).digest()

    def seal(self, key: str) -> str:
        return self._fernet.encrypt(key.encode()).decode()

    def open(self, sealed: str) -> str | None:
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken:
            return None

    def mark(self, text: str) -> str:
        """An HMAC of `text`, under a key apart from the sealing key."""
        return hmac.new(self._marks, text.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class StoredModel:
    provider: str
    style: ModelStyle
    base_url: str
    model: str
    sealed_key: str
    key_hint: str
    test_seconds: float
    by: UserId
    by_name: str
    at: datetime

    @property
    def digest(self) -> str:
        """Names exactly this entry. An Admin's decision quotes it, as with ADR 0008's digest."""
        seen = "|".join((self.style, self.base_url, self.model, self.key_hint, self.at.isoformat()))
        return "sha256:" + hashlib.sha256(seen.encode()).hexdigest()


@dataclass(frozen=True)
class ModelChange:
    at: datetime
    by: UserId
    summary: str
    confirmed_by: UserId | None = None
    by_real: UserId | None = None
    """The person really signed in while they acted as by (ADR 0069, section 5)."""
    confirmed_by_real: UserId | None = None


@dataclass(frozen=True)
class SettingsState:
    available: bool
    active: StoredModel | None
    pending: StoredModel | None
    changes: list[ModelChange]


@dataclass(frozen=True)
class SettingsOff:
    message: str = (
        "AI model settings are off. Ask whoever runs the platform to set its settings key."
    )


@dataclass(frozen=True)
class KeyNeeded:
    message: str


@dataclass(frozen=True)
class RuntimeDown:
    message: str = "The agent runtime did not answer, so nothing was checked. Try again shortly."


@dataclass(frozen=True)
class Saved:
    test: ModelTestPassed
    awaiting_confirmation: bool


@dataclass(frozen=True)
class NothingPending:
    pass


@dataclass(frozen=True)
class OwnAddress:
    message: str = "You entered this address, so another Admin must confirm it."


@dataclass(frozen=True)
class PendingChanged:
    message: str = "The waiting address changed after you looked at it. Look again before deciding."


@dataclass(frozen=True)
class NotAnAdmin:
    message: str = "Only an Admin can confirm an address. Ask an Admin."


@dataclass(frozen=True)
class AskerGone:
    message: str = confirmations.DECIDE_MESSAGES[confirmations.DecideRefusal.ASKER_GONE]


@dataclass(frozen=True)
class NoLongerAnAdmin:
    message: str = "You are no longer an Admin, so the AI model was not changed. Ask an Admin."


@dataclass(frozen=True)
class AddressDecided:
    confirmed: bool


type ChecksAnswer[T] = T | AgentUnavailable | AgentRejected
type AddressAnswer = (
    AddressDecided
    | NothingPending
    | OwnAddress
    | PendingChanged
    | NotAnAdmin
    | AskerGone
    | SettingsOff
)


class ModelChecks(Protocol):
    async def connect_model(self, request: ConnectRequest) -> ChecksAnswer[ConnectResult]: ...

    async def test_model(self, access: ModelAccess) -> ChecksAnswer[ModelTestResult]: ...


class ModelStore:
    async def load(self, uow: UnitOfWork, slot: Slot, lock: bool = False) -> StoredModel | None:
        query = "SELECT * FROM orchestration.model_setting WHERE slot = %s"
        row = await (
            await uow.conn.execute(query + (" FOR UPDATE" if lock else ""), (slot,))
        ).fetchone()
        if row is None:
            return None
        return StoredModel(
            provider=row["provider"],
            style=cast(ModelStyle, row["style"]),
            base_url=row["base_url"],
            model=row["model"],
            sealed_key=row["sealed_key"],
            key_hint=row["key_hint"],
            test_seconds=float(row["test_seconds"]),
            by=UserId(row["saved_by"]),
            by_name=row["saved_by_name"],
            at=row["saved_at"],
        )

    async def put(self, uow: UnitOfWork, slot: Slot, model: StoredModel) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.model_setting (slot, provider, style, base_url, model, "
            "sealed_key, key_hint, test_seconds, saved_by, saved_by_name, saved_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (slot) DO UPDATE SET provider = EXCLUDED.provider, "
            "style = EXCLUDED.style, base_url = EXCLUDED.base_url, model = EXCLUDED.model, "
            "sealed_key = EXCLUDED.sealed_key, key_hint = EXCLUDED.key_hint, "
            "test_seconds = EXCLUDED.test_seconds, saved_by = EXCLUDED.saved_by, "
            "saved_by_name = EXCLUDED.saved_by_name, saved_at = EXCLUDED.saved_at",
            (
                slot,
                model.provider,
                model.style,
                model.base_url,
                model.model,
                model.sealed_key,
                model.key_hint,
                model.test_seconds,
                model.by,
                model.by_name,
                model.at,
            ),
        )

    async def remove(self, uow: UnitOfWork, slot: Slot) -> None:
        await uow.conn.execute("DELETE FROM orchestration.model_setting WHERE slot = %s", (slot,))

    async def confirmed(self, uow: UnitOfWork, host: str) -> bool:
        row = await (
            await uow.conn.execute(
                "SELECT 1 FROM orchestration.model_hosts WHERE host = %s", (host,)
            )
        ).fetchone()
        return row is not None

    async def confirm(self, uow: UnitOfWork, host: str, by: UserId) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.model_hosts (host, confirmed_by, confirmed_at) "
            "VALUES (%s, %s, %s) ON CONFLICT (host) DO NOTHING",
            (host, by, uow.now),
        )

    async def changes(self, uow: UnitOfWork) -> list[ModelChange]:
        return [
            ModelChange(
                c.at,
                c.changed_by,
                c.summary,
                c.confirmed_by,
                c.changed_by_real,
                c.confirmed_by_real,
            )
            for c in await _history.changes(uow, "model", CHANGES_SHOWN)
        ]


_history = confirmations.ConfirmationStore()


async def _lock_waiting(
    uow: UnitOfWork, store: ModelStore
) -> tuple[confirmations.Confirmation | None, StoredModel | None]:
    waiting = await _history.open_one(
        uow, confirmations.ConfirmationKind.MODEL_ADDRESS, None, lock=True
    )
    return waiting, await store.load(uow, "pending", lock=True)


async def close_address_asked_by(
    uow: UnitOfWork,
    asker: UserId,
    asker_name: str,
    closed_by: UserId,
    closed_by_real: UserId | None,
    why: str,
) -> None:
    """Closes the waiting address if the asker saved it, and deletes its key, when the asker
    leaves the list or stops being an Admin. Nobody then confirms a change whose author is gone
    (#59), as with a role request (ADR 0069, section 3)."""
    store = ModelStore()
    waiting, _ = await _lock_waiting(uow, store)
    if waiting is None or waiting.asked_by != asker:
        return
    await _history.close(uow, waiting.id, closed_by)
    await store.remove(uow, "pending")
    model, host = waiting.change.get("model"), waiting.change.get("host")
    await _history.record_change(
        uow,
        "model",
        closed_by,
        f"{asker_name}’s request to use {model} at {host} was closed, because {asker_name} "
        f"{why}. Its key was deleted.",
        confirmation_id=waiting.id,
        changed_by_real=closed_by_real,
    )


def _address_change(stored: StoredModel) -> dict[str, str]:
    return {
        "host": host_of(stored.base_url),
        "base_url": stored.base_url,
        "model": stored.model,
        "style": stored.style,
        "key_hint": stored.key_hint,
    }


class ModelSettings:
    """The AI model Admins set in the Portal, and the one each run's task carries (ADR 0022)."""

    def __init__(
        self,
        db: Database,
        checks: ModelChecks,
        box: KeyBox | None,
        people: RolesNow | None = None,
    ) -> None:
        self._db = db
        self._checks = checks
        self._box = box
        self._people = people
        self._store = ModelStore()

    async def view(self) -> SettingsState:
        async with self._db.transaction("orchestration") as uow:
            return SettingsState(
                available=self._box is not None,
                active=await self._store.load(uow, "active"),
                pending=await self._store.load(uow, "pending"),
                changes=await self._store.changes(uow),
            )

    async def access(self, uow: UnitOfWork) -> ModelAccess | None:
        if self._box is None:
            return None
        active = await self._store.load(uow, "active")
        if active is None:
            return None
        key = self._box.open(active.sealed_key)
        if key is None:
            log.warning("the saved model key no longer opens, so runs use the template")
            return None
        return ModelAccess(
            style=active.style, base_url=active.base_url, model=active.model, api_key=key
        )

    async def in_use(self, access: ModelAccess) -> StoredModel | None:
        """The saved model, when `access` is exactly the one runs use now: its call style,
        address, model and key. A call made with any other, as a test of a new address, is not
        the one Settings shows."""
        if self._box is None:
            return None
        async with self._db.transaction("orchestration") as uow:
            active = await self._store.load(uow, "active")
        if active is None:
            return None
        key = self._box.open(active.sealed_key)
        same = (active.style, active.base_url, active.model) == (
            access.style,
            access.base_url,
            access.model,
        )
        if key is None or not same or not hmac.compare_digest(key, access.api_key):
            return None
        return active

    async def connect(
        self,
        principal: Principal,
        provider_id: KnownProviderId | None,
        base_url: str | None,
        api_key: str | None,
        use_saved_key: bool,
    ) -> ConnectResult | SettingsOff | KeyNeeded | RuntimeDown:
        if self._box is None:
            return SettingsOff()
        url = (
            next(p.base_url for p in KNOWN_PROVIDERS if p.id == provider_id)
            if provider_id
            else base_url or ""
        )
        async with self._db.transaction("orchestration") as uow:
            key = await self._key_for(uow, self._box, url, api_key, use_saved_key)
        if isinstance(key, KeyNeeded):
            return key
        answer = await self._checks.connect_model(ConnectRequest(base_url=url, api_key=key))
        if isinstance(answer, AgentUnavailable | AgentRejected):
            return RuntimeDown()
        return answer

    async def save(
        self,
        principal: Principal,
        style: ModelStyle,
        base_url: str,
        model: str,
        api_key: str | None,
        use_saved_key: bool,
    ) -> Saved | ModelProblem | SettingsOff | KeyNeeded | RuntimeDown | NoLongerAnAdmin:
        box = self._box
        if box is None:
            return SettingsOff()
        async with self._db.transaction("orchestration") as uow:
            key = await self._key_for(uow, box, base_url, api_key, use_saved_key)
        if isinstance(key, KeyNeeded):
            return key
        access = ModelAccess(style=style, base_url=base_url, model=model, api_key=key)
        answer = await self._checks.test_model(access)
        if isinstance(answer, AgentUnavailable | AgentRejected):
            return RuntimeDown()
        if isinstance(answer, ModelProblem):
            return answer
        host = host_of(base_url)
        known = KNOWN_HOSTS.get(host)
        async with self._db.transaction("orchestration") as uow:
            stored = StoredModel(
                provider=known.name if known else host,
                style=style,
                base_url=base_url,
                model=model,
                sealed_key=box.seal(key),
                key_hint=key[-2:],
                test_seconds=answer.seconds,
                by=principal.user_id,
                by_name=principal.display,
                at=uow.now,
            )
            # The same order as a person leaving, who closes the address they saved (#59):
            # People, then the confirmation, then the pending or active model. The role is read
            # again here, at the moment of writing, because the model test above can take
            # seconds (ADR 0069).
            if not await self._admin_now(uow, principal):
                return NoLongerAnAdmin()
            if known is None and not await self._store.confirmed(uow, host):
                await self._lock_confirmation_then_pending(uow)
                await self._store.put(uow, "pending", stored)
                asked = await _history.ask(
                    uow,
                    confirmations.Confirmation(
                        id=confirmations.ConfirmationId(new_id("cfm")),
                        kind=confirmations.ConfirmationKind.MODEL_ADDRESS,
                        about=None,
                        change=_address_change(stored),
                        digest=stored.digest,
                        asked_by=principal.user_id,
                        asked_at=uow.now,
                    ),
                )
                await _history.record_change(
                    uow,
                    "model",
                    principal.user_id,
                    f"{principal.display} asked to use {model} at {host}. "
                    "Another Admin must confirm the new address.",
                    confirmation_id=asked.id,
                    changed_by_real=real_of(principal),
                )
                return Saved(answer, awaiting_confirmation=True)
            before = await self._store.load(uow, "active", lock=True)
            await self._store.put(uow, "active", stored)
            summary = _change_summary(principal.display, before, stored, not use_saved_key)
            if summary is not None:
                await _history.record_change(
                    uow, "model", principal.user_id, summary, changed_by_real=real_of(principal)
                )
            return Saved(answer, awaiting_confirmation=False)

    async def turn_off(self, principal: Principal) -> SettingsOff | NoLongerAnAdmin | None:
        if self._box is None:
            return SettingsOff()
        async with self._db.transaction("orchestration") as uow:
            if not await self._admin_now(uow, principal):
                return NoLongerAnAdmin()
            if await self._store.load(uow, "active", lock=True) is None:
                return None
            await self._store.remove(uow, "active")
            await _history.record_change(
                uow,
                "model",
                principal.user_id,
                f"{principal.display} turned the AI model off, and the saved key was deleted.",
                changed_by_real=real_of(principal),
            )
        return None

    async def _admin_now(self, uow: UnitOfWork, principal: Principal) -> bool:
        """Takes the People lock and reads the person's roles at this moment, so a change to the
        model is written only by someone who is an Admin when it is written (ADR 0069)."""
        await uow.conn.execute(confirmations.LOCK_PEOPLE)
        if self._people is None:
            return may_change_settings(principal.roles)
        roles = await self._people.roles_now(uow, principal.user_id)
        return roles is not None and may_change_settings(roles)

    async def decide(
        self,
        principal: Principal,
        confirm: bool,
        digest: str,
        confirmation_id: str | None = None,
    ) -> AddressAnswer:
        """Decides the address waiting now, or only the confirmation named, when one is."""
        if self._box is None:
            return SettingsOff()
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(confirmations.LOCK_PEOPLE)
            waiting, pending = await self._lock_confirmation_then_pending(uow)
            if waiting is None or pending is None:
                return NothingPending()
            if confirmation_id is not None and waiting.id != confirmation_id:
                return NothingPending()
            asker_is_admin = True
            if self._people is not None:
                roles = await self._people.roles_now(uow, principal.user_id)
                principal = replace(principal, roles=roles or frozenset())
                asker = await self._people.roles_now(uow, waiting.asked_by)
                asker_is_admin = asker is not None and may_change_settings(asker)
            decision = (
                confirmations.ConfirmationDecision.CONFIRMED
                if confirm
                else confirmations.ConfirmationDecision.NOT_NOW
            )
            decided = confirmations.decide(
                waiting, principal, decision, digest, uow.now, asker_is_admin=asker_is_admin
            )
            match decided:
                case confirmations.DecideRefused(confirmations.DecideRefusal.NOT_AN_ADMIN):
                    return NotAnAdmin()
                case confirmations.DecideRefused(confirmations.DecideRefusal.ASKER_GONE):
                    return AskerGone()
                case confirmations.DecideRefused(confirmations.DecideRefusal.DIGEST_CHANGED):
                    return PendingChanged()
                case confirmations.DecideRefused(confirmations.DecideRefusal.ALREADY_DECIDED):
                    return NothingPending()
                case confirmations.DecideRefused():
                    return OwnAddress()
                case _:
                    pass
            if not await _history.record_decision(uow, decided):
                return NothingPending()
            host = host_of(pending.base_url)
            await self._store.remove(uow, "pending")
            if confirm:
                await self._store.confirm(uow, host, principal.user_id)
                await self._store.put(uow, "active", pending)
                summary = f"{principal.display} confirmed {host}. Runs now use {pending.model}."
            else:
                summary = f"{principal.display} declined {host}, and its key was deleted."
            await _history.record_change(
                uow,
                "model",
                waiting.asked_by,
                summary,
                confirmed_by=principal.user_id,
                confirmation_id=waiting.id,
                changed_by_real=await _history.asked_real(uow, waiting),
                confirmed_by_real=real_of(principal),
            )
            return AddressDecided(confirmed=confirm)

    async def _lock_confirmation_then_pending(
        self, uow: UnitOfWork
    ) -> tuple[confirmations.Confirmation | None, StoredModel | None]:
        return await _lock_waiting(uow, self._store)

    async def _key_for(
        self, uow: UnitOfWork, box: KeyBox, base_url: str, api_key: str | None, use_saved_key: bool
    ) -> str | KeyNeeded:
        if not use_saved_key:
            return api_key or ""
        active = await self._store.load(uow, "active")
        if active is None or host_of(active.base_url) != host_of(base_url):
            return KeyNeeded(
                "The saved key belongs to another address. Paste the key for this one."
            )
        key = box.open(active.sealed_key)
        if key is None:
            return KeyNeeded("The saved key can no longer be read. Paste it again.")
        return key


def _change_summary(
    name: str, before: StoredModel | None, after: StoredModel, key_replaced: bool
) -> str | None:
    if before is None:
        return (
            f"{name} turned on {after.model} ({after.provider}), with a key ending in "
            f"{after.key_hint}."
        )
    switched = (before.style, before.base_url, before.model) != (
        after.style,
        after.base_url,
        after.model,
    )
    if switched and key_replaced:
        return (
            f"{name} switched to {after.model} ({after.provider}) and replaced the key, now "
            f"ending in {after.key_hint}."
        )
    if switched:
        return f"{name} switched to {after.model} ({after.provider})."
    if key_replaced:
        return f"{name} replaced the key, now ending in {after.key_hint}."
    return None
