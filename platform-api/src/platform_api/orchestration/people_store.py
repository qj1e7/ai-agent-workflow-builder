import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from platform_api.db import Database, UnitOfWork
from platform_api.orchestration import people as rules
from platform_api.orchestration.approval_control import close_choice_asked_by
from platform_api.orchestration.confirmations import (
    LOCK_PEOPLE,
    ROLE_KINDS,
    Confirmation,
    ConfirmationDecision,
    ConfirmationId,
    ConfirmationKind,
    ConfirmationStore,
    DecideRefusal,
    DecideRefused,
    SettingsChange,
    decide,
    digest_of,
    role_change_words,
    why_not,
)
from platform_api.orchestration.model_settings import close_address_asked_by
from platform_api.orchestration.people import ROLE_NAMES, Asked, Changed, Person, Refused, a_role
from platform_api.settings import FirstPeople
from platform_api.shared import (
    DevIdentity,
    ExternalIdentity,
    Identity,
    Principal,
    Role,
    SeedPerson,
    UserId,
    acting_name,
    new_id,
    real_of,
)

log = logging.getLogger(__name__)

A_COLLEAGUE = "a colleague"
"""Who someone is when the platform can't name them, as a user id means nothing to anyone."""

_COLUMNS = (
    "id, entra_oid, email, display, is_operator, is_approver, is_admin, added_by, added_at, "
    "bound_at, removed_at, n8n_access, is_backup"
)


def _person(row: Mapping[str, Any]) -> Person:
    return Person(
        id=UserId(row["id"]),
        email=row["email"],
        display=row["display"],
        is_operator=row["is_operator"],
        is_approver=row["is_approver"],
        is_admin=row["is_admin"],
        added_by=UserId(row["added_by"]),
        added_at=row["added_at"],
        entra_oid=row["entra_oid"],
        bound_at=row["bound_at"],
        removed_at=row["removed_at"],
        n8n_access=row["n8n_access"],
        is_backup=row["is_backup"],
    )


def _operator_on_list(person: Person) -> bool:
    """An Operator on the People list. Each time someone becomes one, by a role given or a return
    to the list, `operator_since` keeps when: a schedule of theirs held until then starts its
    count of missed runs there."""
    return person.is_operator and person.removed_at is None


def new_person_id() -> UserId:
    return UserId(new_id("per"))


class PeopleStore:
    async def lock(self, uow: UnitOfWork) -> None:
        """Serializes changes to people and roles. Plain reads, such as sign-in, are not held up."""
        await uow.conn.execute(LOCK_PEOPLE)

    async def all(self, uow: UnitOfWork) -> list[Person]:
        rows = await (
            await uow.conn.execute(
                f"SELECT {_COLUMNS} FROM orchestration.people ORDER BY added_at, id"
            )
        ).fetchall()
        return [_person(r) for r in rows]

    async def count(self, uow: UnitOfWork) -> int:
        row = await (await uow.conn.execute("SELECT count(*) FROM orchestration.people")).fetchone()
        assert row is not None
        return int(row["count"])

    async def get(self, uow: UnitOfWork, person_id: str) -> Person | None:
        row = await (
            await uow.conn.execute(
                f"SELECT {_COLUMNS} FROM orchestration.people WHERE id = %s", (person_id,)
            )
        ).fetchone()
        return _person(row) if row is not None else None

    async def by_oid(self, uow: UnitOfWork, oid: str) -> Person | None:
        row = await (
            await uow.conn.execute(
                f"SELECT {_COLUMNS} FROM orchestration.people "
                "WHERE entra_oid = %s AND removed_at IS NULL",
                (oid,),
            )
        ).fetchone()
        return _person(row) if row is not None else None

    async def insert(self, uow: UnitOfWork, person: Person) -> None:
        await uow.conn.execute(
            "INSERT INTO orchestration.people (id, entra_oid, email, display, is_operator, "
            "is_approver, is_admin, added_by, added_at, bound_at, removed_at, n8n_access, "
            "is_backup, operator_since) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                person.id,
                person.entra_oid,
                person.email,
                person.display,
                person.is_operator,
                person.is_approver,
                person.is_admin,
                person.added_by,
                person.added_at,
                person.bound_at,
                person.removed_at,
                person.n8n_access,
                person.is_backup,
                uow.now if _operator_on_list(person) else None,
            ),
        )

    async def save(self, uow: UnitOfWork, person: Person) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.people SET email = %s, display = %s, is_operator = %s, "
            "is_approver = %s, is_admin = %s, added_by = %s, added_at = %s, entra_oid = %s, "
            "bound_at = %s, removed_at = %s, n8n_access = %s, is_backup = %s, "
            "operator_since = CASE WHEN %s AND NOT (is_operator AND removed_at IS NULL) "
            "THEN %s ELSE operator_since END WHERE id = %s",
            (
                person.email,
                person.display,
                person.is_operator,
                person.is_approver,
                person.is_admin,
                person.added_by,
                person.added_at,
                person.entra_oid,
                person.bound_at,
                person.removed_at,
                person.n8n_access,
                person.is_backup,
                _operator_on_list(person),
                uow.now,
                person.id,
            ),
        )

    async def bind(self, uow: UnitOfWork, identity: ExternalIdentity) -> Person | None:
        """First sign-in: binds the one unbound record whose email is the token's user name,
        ignoring case, or returns the record another request bound a moment ago. A bound record
        is never rebound, and the name the Operator entered stays (ADR 0029)."""
        try:
            async with uow.conn.transaction():
                row = await (
                    await uow.conn.execute(
                        "UPDATE orchestration.people SET entra_oid = %s, bound_at = %s "
                        "WHERE lower(email) = lower(%s) AND entra_oid IS NULL "
                        f"AND removed_at IS NULL RETURNING {_COLUMNS}",
                        (identity.subject, uow.now, identity.user_name),
                    )
                ).fetchone()
        except psycopg.errors.UniqueViolation:
            row = None
        return _person(row) if row is not None else await self.by_oid(uow, identity.subject)

    async def mark_signed_in(self, uow: UnitOfWork, person_id: UserId) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.people SET bound_at = %s WHERE id = %s AND bound_at IS NULL",
            (uow.now, person_id),
        )

    async def roles_now(self, uow: UnitOfWork, person_id: UserId) -> frozenset[Role] | None:
        """The person's roles at this moment, held against a change until the transaction ends.
        None when they are not on the list."""
        row = await (
            await uow.conn.execute(
                "SELECT is_operator, is_approver, is_admin FROM orchestration.people "
                "WHERE id = %s AND removed_at IS NULL FOR SHARE",
                (person_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return rules.roles_from(row["is_operator"], row["is_approver"], row["is_admin"])


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class ModelAddress:
    """The confirmation is about the AI model's address, which ModelSettings decides."""

    confirmation: Confirmation


@dataclass(frozen=True)
class ChoiceAsked:
    """The confirmation asks for a lower choice of the approval control, which ApprovalControl
    decides."""

    confirmation: Confirmation


@dataclass(frozen=True)
class PersonRow:
    person: Person
    waiting: tuple[Confirmation, ...] = ()
    """The changes to this person's roles that wait for a second Admin."""


@dataclass(frozen=True)
class ConfirmationRow:
    confirmation: Confirmation
    asked_by_name: str
    about: Person | None
    why_not: DecideRefusal | None


@dataclass(frozen=True)
class Decided:
    confirmation: Confirmation
    person: Person


@dataclass(frozen=True)
class HistoryLine:
    change: SettingsChange
    changed_by_name: str | None
    confirmed_by_name: str | None


type Pending = frozenset[tuple[Role, UserId]]
type ChangeResult = PersonRow | Refused | NotFound
type Rule = Callable[[Person, Sequence[Person], Person, Pending], Changed | Asked | Refused]
type DecideResult = Decided | DecideRefused | ModelAddress | ChoiceAsked | NotFound


class People:
    """The People list: who may sign in, and who holds which role (ADR 0029, ADR 0069)."""

    def __init__(self, db: Database, changed: Callable[[], None] | None = None) -> None:
        self._db = db
        self._store = PeopleStore()
        self._confirmations = ConfirmationStore()
        self.changed = changed or (lambda: None)
        """Told after a change commits, so n8n accounts follow it soon."""

    async def resolve(self, identity: Identity) -> Principal | None:
        async with self._db.transaction("orchestration") as uow:
            match identity:
                case DevIdentity(person_id):
                    person = await self._store.get(uow, person_id)
                    if person is None or not person.on_list:
                        return None
                    if person.bound_at is None:
                        await self._store.mark_signed_in(uow, person.id)
                    return person.principal
                case ExternalIdentity():
                    person = await self._store.by_oid(uow, identity.subject)
                    if person is None and identity.user_name:
                        person = await self._store.bind(uow, identity)
                    if person is None or not person.on_list:
                        return None
                    return person.principal

    async def person(self, person_id: UserId) -> Principal | None:
        async with self._db.transaction("orchestration") as uow:
            person = await self._store.get(uow, person_id)
        return person.principal if person is not None and person.on_list else None

    async def display_of(self, person: UserId) -> str:
        """Their name, also once they are off the People list, as a past record names them."""
        async with self._db.connection("orchestration") as conn:
            row = await (
                await conn.execute(
                    "SELECT display FROM orchestration.people WHERE id = %s", (person,)
                )
            ).fetchone()
        return A_COLLEAGUE if row is None else str(row["display"])

    async def listed(self) -> list[Principal]:
        async with self._db.transaction("orchestration") as uow:
            return [p.principal for p in rules.on_list(await self._store.all(uow))]

    async def roles_now(self, uow: UnitOfWork, person_id: UserId) -> frozenset[Role] | None:
        return await self._store.roles_now(uow, person_id)

    async def seed_dev(self, seed: Sequence[SeedPerson]) -> bool:
        """Seeds an empty list. A list seeded before the Admin role gets the seed's Admins too,
        so a local stack still starts after a pull. True only when it seeded the list."""
        seeded = await self._seed(lambda now: rules.seed_people(seed, now))
        await self._make_admins(lambda people, _: rules.dev_admins(people, seed))
        return seeded

    async def seed_first(self, first: FirstPeople | None) -> bool:
        if first is None:
            async with self._db.transaction("orchestration") as uow:
                empty = await self._store.count(uow) == 0
            if empty:
                log.warning(
                    "The People list is empty and FIRST_OPERATOR and FIRST_APPROVERS are not "
                    "set. Nobody can sign in until they are set and platform-api restarts."
                )
            return False
        return await self._seed(
            lambda now: rules.first_people(first.operator, first.approvers, now, new_person_id)
        )

    async def seed_admins(self, first_admins: tuple[str, str] | None) -> bool:
        """FIRST_ADMINS (ADR 0069, section 6), applied only while nobody on the list is an Admin.
        True when it made them Admins."""
        if first_admins is None:
            return False
        return await self._make_admins(
            lambda people, now: rules.first_admins(people, first_admins, now, new_person_id)
        )

    async def empty(self) -> bool:
        async with self._db.transaction("orchestration") as uow:
            return await self._store.count(uow) == 0

    async def has_admin(self) -> bool:
        async with self._db.transaction("orchestration") as uow:
            return bool(rules.admins(await self._store.all(uow)))

    async def _make_admins(
        self, build: Callable[[list[Person], datetime], rules.MadeAdmins | None]
    ) -> bool:
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            people = await self._store.all(uow)
            made = build(people, uow.now)
            if made is None:
                return False
            known = {p.id for p in people}
            for person in made.people:
                if person.id in known:
                    await self._store.save(uow, person)
                else:
                    await self._store.insert(uow, person)
            await self._confirmations.record_change(
                uow, "people", rules.DEPLOY, made.summary, changed_by_real=None
            )
            log.info("The deploy made %d people Admins", len(made.people))
            return True

    async def _seed(self, build: Callable[[datetime], list[Person]]) -> bool:
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            if await self._store.count(uow) > 0:
                return False
            people = build(uow.now)
            for person in people:
                await self._store.insert(uow, person)
            await self._confirmations.record_change(
                uow, "people", rules.DEPLOY, rules.seed_summary(people), changed_by_real=None
            )
            log.info("Seeded the People list with %d people", len(people))
            return True

    async def list_people(self) -> list[PersonRow]:
        async with self._db.transaction("orchestration") as uow:
            people = rules.on_list(await self._store.all(uow))
            waiting = await self._waiting(uow)
        return [PersonRow(p, waiting.get(p.id, ())) for p in people]

    async def add(
        self,
        actor: Principal,
        email: str,
        display: str,
        operator: bool,
        approver: bool,
        admin: bool = False,
    ) -> PersonRow | Refused:
        """The Operator role starts at once. The Approver and Admin roles each wait for a second
        Admin, with a line of their own in the settings history."""
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            people = await self._store.all(uow)
            me = _actor(people, actor)
            outcome = rules.add_person(
                me, people, email, display, operator, approver, uow.now, new_person_id, admin
            )
            if isinstance(outcome, Refused):
                return outcome
            person = outcome.person
            if any(p.id == person.id for p in people):
                await self._store.save(uow, person)
            else:
                await self._store.insert(uow, person)
            await self._confirmations.record_change(
                uow, "people", me.id, outcome.summary, changed_by_real=real_of(actor)
            )
            for role in outcome.ask:
                asked = Asked(person, role, True, rules.asked_words(me, person, role, True))
                await self._record_ask(uow, me, actor, asked)
            return PersonRow(person, (await self._waiting(uow)).get(person.id, ()))

    async def set_operator(self, actor: Principal, person_id: str, on: bool) -> ChangeResult:
        return await self._change(
            actor,
            person_id,
            lambda me, people, person, pending: rules.set_operator(me, people, person, on, pending),
        )

    async def ask_approver(self, actor: Principal, person_id: str) -> ChangeResult:
        return await self._change(actor, person_id, rules.ask_approver)

    async def remove_approver(self, actor: Principal, person_id: str) -> ChangeResult:
        return await self._change(actor, person_id, rules.remove_approver)

    async def ask_admin(self, actor: Principal, person_id: str) -> ChangeResult:
        return await self._change(actor, person_id, rules.ask_admin)

    async def remove_admin(self, actor: Principal, person_id: str) -> ChangeResult:
        return await self._change(actor, person_id, rules.remove_admin)

    async def set_n8n_access(self, actor: Principal, person_id: str, on: bool) -> ChangeResult:
        """The sandbox n8n account itself is made or ended by SandboxStaff, which follows this
        flag."""
        return await self._change(
            actor,
            person_id,
            lambda me, _, person, __: rules.set_n8n_access(me, person, on),
        )

    async def remove(self, actor: Principal, person_id: str) -> Person | Refused | NotFound:
        removed = await self._remove(actor, person_id)
        self.changed()
        return removed

    async def _remove(self, actor: Principal, person_id: str) -> Person | Refused | NotFound:
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            people = await self._store.all(uow)
            me = _actor(people, actor)
            person = _target(people, person_id)
            if person is None:
                return NotFound()
            outcome = rules.remove_person(me, people, person, uow.now)
            if isinstance(outcome, Refused):
                return outcome
            assert outcome.summary is not None
            await self._store.save(uow, outcome.person)
            await self._close_stale(uow, me, real_of(actor), people, person, removed=True)
            await self._confirmations.record_change(
                uow, "people", me.id, outcome.summary, changed_by_real=real_of(actor)
            )
            return outcome.person

    async def _change(self, actor: Principal, person_id: str, rule: Rule) -> ChangeResult:
        changed = await self._apply(actor, person_id, rule)
        self.changed()
        return changed

    async def _apply(self, actor: Principal, person_id: str, rule: Rule) -> ChangeResult:
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            people = await self._store.all(uow)
            me = _actor(people, actor)
            person = _target(people, person_id)
            if person is None:
                return NotFound()
            outcome = rule(me, people, person, await self._pending(uow))
            match outcome:
                case Refused():
                    return outcome
                case Asked():
                    await self._record_ask(uow, me, actor, outcome)
                case Changed(changed, summary):
                    if summary is not None:
                        await self._store.save(uow, changed)
                        if person.is_admin and not changed.is_admin:
                            await self._close_stale(uow, me, real_of(actor), people, person, False)
                        await self._confirmations.record_change(
                            uow, "people", me.id, summary, changed_by_real=real_of(actor)
                        )
                        person = changed
            return PersonRow(person, (await self._waiting(uow)).get(person.id, ()))

    async def _close_stale(
        self,
        uow: UnitOfWork,
        me: Person,
        me_real: UserId | None,
        people: Sequence[Person],
        left: Person,
        removed: bool,
    ) -> None:
        """Closes what the person who left the list, or stopped being an Admin, asked for, and
        every role change about someone who left: nobody then confirms a change whose asker can
        no longer ask (ADR 0069, sections 3 and 4). me_real is the person really signed in while
        they act as me."""
        why = "left the list" if removed else "is no longer an Admin"
        for c in await self._confirmations.open_ones(uow):
            role = c.role
            if role is None or c.about is None:
                continue
            about = _target(people, c.about)
            about_name = about.display if about is not None else "someone"
            if removed and c.about == left.id:
                summary = (
                    f"The request to {_lower(role_change_words(role, c.gives, left.display))} "
                    f"was closed, because {left.display} left the list."
                )
            elif c.asked_by == left.id:
                summary = (
                    f"{left.display}’s request to "
                    f"{_lower(role_change_words(role, c.gives, about_name))} was closed, because "
                    f"{left.display} {why}."
                )
            else:
                continue
            await self._confirmations.close(uow, c.id, me.id)
            await self._confirmations.record_change(
                uow, "people", me.id, summary, confirmation_id=c.id, changed_by_real=me_real
            )
            if about is not None and about.id != left.id:
                await self._drop_if_roleless(uow, me.id, me_real, about)
        await close_address_asked_by(uow, left.id, left.display, me.id, me_real, why)
        await close_choice_asked_by(uow, left.id, left.display, me.id, me_real, why)

    async def _drop_if_roleless(
        self, uow: UnitOfWork, by: UserId, by_real: UserId | None, person: Person
    ) -> None:
        dropped = rules.drop_if_roleless(person, await self._pending(uow), uow.now)
        if dropped is None:
            return
        assert dropped.summary is not None
        await self._store.save(uow, dropped.person)
        await self._confirmations.record_change(
            uow, "people", by, dropped.summary, changed_by_real=by_real
        )

    async def _pending(self, uow: UnitOfWork) -> Pending:
        """Each role change that waits, as the rules read it: the role, and whose it is."""
        return frozenset(
            (role, c.about)
            for c in await self._confirmations.open_ones(uow)
            if (role := c.role) is not None and c.about is not None
        )

    async def _waiting(self, uow: UnitOfWork) -> dict[UserId, tuple[Confirmation, ...]]:
        waiting: dict[UserId, tuple[Confirmation, ...]] = {}
        for c in await self._confirmations.open_ones(uow):
            if c.role is not None and c.about is not None:
                waiting[c.about] = (*waiting.get(c.about, ()), c)
        return waiting

    async def _record_ask(
        self, uow: UnitOfWork, asker: Person, actor: Principal, asked: Asked
    ) -> Confirmation:
        """Opens the confirmation and writes its line, which names who asked."""
        about = asked.person
        kind = ROLE_KINDS[asked.role]
        change = {
            "person_id": about.id,
            "email": about.email,
            "display": about.display,
            "role": asked.role.value,
            "on": asked.on,
            "added_at": about.added_at.isoformat(),
        }
        confirmation = await self._confirmations.ask(
            uow,
            Confirmation(
                id=ConfirmationId(new_id("cfm")),
                kind=kind,
                about=about.id,
                change=change,
                digest=digest_of(kind, about.id, asker.id, uow.now, change),
                asked_by=asker.id,
                asked_at=uow.now,
            ),
        )
        await self._confirmations.record_change(
            uow,
            "people",
            asker.id,
            asked.summary,
            confirmation_id=confirmation.id,
            changed_by_real=real_of(actor),
        )
        return confirmation

    async def confirmations(self, viewer: Principal) -> list[ConfirmationRow]:
        """Every setup change waiting for a second Admin, and why the viewer may not decide each.
        A request for Ask by risk or Off that ended after 24 hours is left out."""
        async with self._db.transaction("orchestration") as uow:
            people = {p.id: p for p in await self._store.all(uow)}
            open_ones = await self._confirmations.open_ones(uow)
            now = uow.now
        rows: list[ConfirmationRow] = []
        for c in open_ones:
            if c.ended(now):
                continue
            about = people.get(c.about) if c.about is not None else None
            if c.about is not None and (about is None or not about.on_list):
                continue
            reason = why_not(
                c,
                viewer,
                now,
                about_added_at=about.added_at if about is not None else None,
                asker_is_admin=_asker_is_admin(people, c),
            )
            rows.append(ConfirmationRow(c, _name(people, c.asked_by), about, reason))
        return rows

    async def confirmation(self, confirmation_id: str) -> Confirmation | None:
        async with self._db.transaction("orchestration") as uow:
            return await self._confirmations.load(uow, confirmation_id)

    async def decide(
        self,
        decider: Principal,
        confirmation_id: str,
        decision: ConfirmationDecision,
        seen_digest: str,
    ) -> DecideResult:
        decided = await self._decide(decider, confirmation_id, decision, seen_digest)
        self.changed()
        return decided

    async def _decide(
        self,
        decider: Principal,
        confirmation_id: str,
        decision: ConfirmationDecision,
        seen_digest: str,
    ) -> DecideResult:
        async with self._db.transaction("orchestration") as uow:
            await self._store.lock(uow)
            confirmation = await self._confirmations.load(uow, confirmation_id, lock=True)
            if confirmation is None:
                return NotFound()
            if confirmation.kind is ConfirmationKind.MODEL_ADDRESS:
                return ModelAddress(confirmation)
            if confirmation.kind is ConfirmationKind.APPROVAL:
                return ChoiceAsked(confirmation)
            role = confirmation.role
            assert role is not None
            people = await self._store.all(uow)
            me = _target(people, decider.user_id)
            fresh = (
                me.principal
                if me is not None
                else Principal(decider.user_id, frozenset(), decider.display)
            )
            about = next((p for p in people if p.id == confirmation.about), None)
            outcome = decide(
                confirmation,
                fresh,
                decision,
                seen_digest,
                uow.now,
                about_on_list=about is not None and about.on_list,
                about_added_at=about.added_at if about is not None else None,
                asker_is_admin=_asker_is_admin({p.id: p for p in people}, confirmation),
            )
            if isinstance(outcome, DecideRefused):
                return outcome
            assert about is not None and me is not None
            confirm = decision is ConfirmationDecision.CONFIRMED
            gives = confirmation.gives
            if confirm and not gives and role in about.roles:
                # The minimums are read again now, as other changes may have landed meanwhile.
                broken = rules.ending_refused(people, about, role)
                if broken is not None:
                    return DecideRefused(DecideRefusal.BREAKS_A_RULE, broken.reason)
            if not await self._confirmations.record_decision(uow, outcome):
                return DecideRefused(DecideRefusal.ALREADY_DECIDED)
            asked_by = _name({p.id: p for p in people}, confirmation.asked_by)
            if confirm:
                was = about
                ended = ""
                if (role in about.roles) != gives:
                    about, ended = rules.with_role(about, role, gives)
                    await self._store.save(uow, about)
                if was.is_admin and not about.is_admin:
                    await self._close_stale(uow, me, real_of(decider), people, was, False)
                if gives:
                    summary = (
                        f"{fresh.display} confirmed {about.display} as {a_role(role)}, "
                        f"as {asked_by} asked.{ended}"
                    )
                else:
                    summary = (
                        f"{fresh.display} confirmed the end of {about.display}’s "
                        f"{ROLE_NAMES[role]} role, as {asked_by} asked.{ended}"
                    )
            elif gives:
                summary = (
                    f"{fresh.display} said not now to making {about.display} {a_role(role)}, "
                    f"as {asked_by} asked."
                )
            else:
                summary = (
                    f"{fresh.display} said not now to ending {about.display}’s "
                    f"{ROLE_NAMES[role]} role, as {asked_by} asked."
                )
            await self._confirmations.record_change(
                uow,
                "people",
                confirmation.asked_by,
                summary,
                confirmed_by=fresh.user_id,
                confirmation_id=confirmation.id,
                changed_by_real=await self._confirmations.asked_real(uow, confirmation),
                confirmed_by_real=real_of(decider),
            )
            await self._drop_if_roleless(uow, fresh.user_id, real_of(decider), about)
            return Decided(outcome, about)

    async def history(self, limit: int) -> list[HistoryLine]:
        """Each line names its people as they are on the list now, and while someone acted as
        one of them, the person really signed in too: "Alice, acting as Carol"."""
        async with self._db.transaction("orchestration") as uow:
            people = {p.id: p for p in await self._store.all(uow)}
            changes = await self._confirmations.changes(uow, limit=limit)

        def named(who: UserId | None, real: UserId | None) -> str | None:
            if who is None or who not in people:
                return None
            shown = people[real].display if real is not None and real in people else real
            return acting_name(people[who].display, shown)

        return [
            HistoryLine(
                c,
                named(c.changed_by, c.changed_by_real),
                named(c.confirmed_by, c.confirmed_by_real),
            )
            for c in changes
        ]


def _lower(words: str) -> str:
    """A request's words in the middle of a sentence: "make Dave an Approver"."""
    return words[:1].lower() + words[1:]


def _actor(people: Sequence[Person], actor: Principal) -> Person:
    """The actor's row as it is now, so a role lost a moment ago counts. Someone no longer on the
    list is treated as having no role."""
    me = next((p for p in people if p.id == actor.user_id and p.on_list), None)
    if me is not None:
        return me
    return Person(
        id=actor.user_id,
        email="",
        display=actor.display,
        is_operator=False,
        is_approver=False,
        added_by=actor.user_id,
        added_at=datetime.min,
    )


def _target(people: Sequence[Person], person_id: str) -> Person | None:
    return next((p for p in people if p.id == person_id and p.on_list), None)


def _asker_is_admin(people: Mapping[UserId, Person], confirmation: Confirmation) -> bool:
    """The asker must still be an Admin when a second Admin confirms (ADR 0069, section 3)."""
    asker = people.get(confirmation.asked_by)
    return asker is not None and asker.on_list and asker.is_admin


def _name(people: Mapping[UserId, Person], person_id: UserId) -> str:
    if person_id == rules.DEPLOY:
        return "the deploy"
    person = people.get(person_id)
    return person.display if person is not None else person_id
