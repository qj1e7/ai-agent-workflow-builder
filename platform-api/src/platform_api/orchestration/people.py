"""People and their roles (ADR 0029). The rules are pure; the store applies them under a lock."""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from platform_api.shared import Principal, Role, SeedPerson, UserId, may_change_settings

DEPLOY = UserId("deploy")
MIN_OPERATORS = 1
MIN_APPROVERS = 2
MIN_ADMINS = 2
MAX_EMAIL_CHARS = 254
MAX_DISPLAY_CHARS = 120


def roles_from(is_operator: bool, is_approver: bool, is_admin: bool = False) -> frozenset[Role]:
    """The roles that a person's flags on the People list give them."""
    flags = ((Role.OPERATOR, is_operator), (Role.APPROVER, is_approver), (Role.ADMIN, is_admin))
    return frozenset(role for role, on in flags if on)


@dataclass(frozen=True)
class Person:
    id: UserId
    email: str
    display: str
    is_operator: bool
    is_approver: bool
    added_by: UserId
    added_at: datetime
    entra_oid: str | None = None
    bound_at: datetime | None = None
    removed_at: datetime | None = None
    n8n_access: bool = False
    """Only an Operator who is no Approver holds it (ENGINE-PLAN 2.9)."""
    is_admin: bool = False

    @property
    def on_list(self) -> bool:
        return self.removed_at is None

    @property
    def roles(self) -> frozenset[Role]:
        return roles_from(self.is_operator, self.is_approver, self.is_admin)

    @property
    def principal(self) -> Principal:
        return Principal(self.id, self.roles, self.display, self.n8n_access)


class PeopleRefusal(Enum):
    NOT_AN_OPERATOR = "not_an_operator"
    BAD_EMAIL = "bad_email"
    ALREADY_ON_THE_LIST = "already_on_the_list"
    NO_ROLE = "no_role"
    OWN_OPERATOR_ROLE = "own_operator_role"
    LAST_OPERATOR = "last_operator"
    TWO_APPROVERS = "two_approvers"
    TWO_ADMINS = "two_admins"
    ALREADY_AN_APPROVER = "already_an_approver"
    ALREADY_ASKED = "already_asked"
    CONFIRMATION_WAITING = "confirmation_waiting"
    YOURSELF = "yourself"
    N8N_OPERATORS_ONLY = "n8n_operators_only"


REFUSAL_MESSAGES: dict[PeopleRefusal, str] = {
    PeopleRefusal.NOT_AN_OPERATOR: "Only an Operator can change people and roles.",
    PeopleRefusal.BAD_EMAIL: "Enter a work email address.",
    PeopleRefusal.ALREADY_ON_THE_LIST: "Someone with this email is already on the list.",
    PeopleRefusal.NO_ROLE: "Everyone needs at least one role.",
    PeopleRefusal.OWN_OPERATOR_ROLE: "You cannot remove your own Operator role.",
    PeopleRefusal.LAST_OPERATOR: "At least one person must stay an Operator.",
    PeopleRefusal.TWO_APPROVERS: (
        "At least two people must stay Approvers, so nobody approves their own work."
    ),
    PeopleRefusal.TWO_ADMINS: "At least two people must stay Admins.",
    PeopleRefusal.ALREADY_AN_APPROVER: "This person is already an Approver.",
    PeopleRefusal.ALREADY_ASKED: "An Approver has already been asked to confirm this person.",
    PeopleRefusal.CONFIRMATION_WAITING: (
        "An Approver is still deciding this person’s Approver role. Ask them to say not now first."
    ),
    PeopleRefusal.YOURSELF: "You cannot remove yourself from the list.",
    PeopleRefusal.N8N_OPERATORS_ONLY: (
        "Only Operators can have n8n access, and Approvers never can."
    ),
}


@dataclass(frozen=True)
class Refused:
    reason: PeopleRefusal

    @property
    def message(self) -> str:
        return REFUSAL_MESSAGES[self.reason]


@dataclass(frozen=True)
class Changed:
    person: Person
    summary: str | None
    """None when nothing changed, so the history gets no line."""


@dataclass(frozen=True)
class Added:
    person: Person
    summary: str
    ask_approver: bool


@dataclass(frozen=True)
class MadeAdmins:
    people: list[Person]
    """Each to write: already on the list, back on it under its old id, or new."""
    summary: str


def on_list(people: Iterable[Person]) -> list[Person]:
    return [p for p in people if p.on_list]


def operators(people: Iterable[Person]) -> list[Person]:
    return [p for p in on_list(people) if p.is_operator]


def approvers(people: Iterable[Person]) -> list[Person]:
    return [p for p in on_list(people) if p.is_approver]


def admins(people: Iterable[Person]) -> list[Person]:
    return [p for p in on_list(people) if p.is_admin]


def valid_email(email: str) -> bool:
    local, at, domain = email.partition("@")
    return (
        bool(at)
        and bool(local)
        and "." in domain
        and not domain.startswith(".")
        and not domain.endswith(".")
        and " " not in email
        and len(email) <= MAX_EMAIL_CHARS
    )


def _same_email(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _an_operator(actor: Person) -> Refused | None:
    if not (actor.on_list and may_change_settings(actor.roles)):
        return Refused(PeopleRefusal.NOT_AN_OPERATOR)
    return None


ROLE_NAMES: dict[Role, str] = {
    Role.OPERATOR: "Operator",
    Role.APPROVER: "Approver",
    Role.ADMIN: "Admin",
}


def role_words(roles: Collection[Role]) -> str:
    """A mix of roles in one order, such as "Operator, Approver and Admin"."""
    return _listed([ROLE_NAMES[role] for role in Role if role in roles])


def _listed(words: Sequence[str]) -> str:
    """Words as a sentence lists them: "a", "a and b", "a, b and c"."""
    if not words:
        return ""
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def add_person(
    actor: Person,
    people: Sequence[Person],
    email: str,
    display: str,
    operator: bool,
    approver: bool,
    now: datetime,
    new_person_id: Callable[[], UserId],
) -> Added | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    email = email.strip()
    display = display.strip()[:MAX_DISPLAY_CHARS]
    if not valid_email(email):
        return Refused(PeopleRefusal.BAD_EMAIL)
    if not display or not (operator or approver):
        return Refused(PeopleRefusal.NO_ROLE)
    existing = next((p for p in people if _same_email(p.email, email)), None)
    if existing is not None and existing.on_list:
        return Refused(PeopleRefusal.ALREADY_ON_THE_LIST)
    if existing is not None:
        person = _restored(existing, email, display, operator, actor.id, now)
    else:
        person = Person(
            id=new_person_id(),
            email=email,
            display=display,
            is_operator=operator,
            is_approver=False,
            added_by=actor.id,
            added_at=now,
        )
    summary = f"{actor.display} added {display} ({email})"
    if operator:
        summary += " as an Operator"
    if approver:
        summary += (
            f"{' and' if operator else ','} asked to make {display} an Approver. "
            "Another Approver must confirm."
        )
    else:
        summary += "."
    return Added(person, summary, ask_approver=approver)


def _restored(
    removed: Person, email: str, display: str, operator: bool, by: UserId, now: datetime
) -> Person:
    """A removed person back on the list under the same id, unbound, so they sign in afresh."""
    return replace(
        removed,
        email=email,
        display=display,
        is_operator=operator,
        is_approver=False,
        is_admin=False,
        added_by=by,
        added_at=now,
        entra_oid=None,
        bound_at=None,
        removed_at=None,
        n8n_access=False,
    )


def set_operator(
    actor: Person, people: Sequence[Person], person: Person, on: bool
) -> Changed | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    if on:
        if person.is_operator:
            return Changed(person, None)
        return Changed(
            replace(person, is_operator=True), f"{actor.display} made {person.display} an Operator."
        )
    if person.id == actor.id:
        return Refused(PeopleRefusal.OWN_OPERATOR_ROLE)
    if not person.is_operator:
        return Changed(person, None)
    if len(operators(people)) - 1 < MIN_OPERATORS:
        return Refused(PeopleRefusal.LAST_OPERATOR)
    if not person.roles - {Role.OPERATOR}:
        return Refused(PeopleRefusal.NO_ROLE)
    return Changed(
        replace(person, is_operator=False, n8n_access=False),
        f"{actor.display} removed {person.display}’s Operator role."
        + _access_ended(person, "only Operators can have it"),
    )


def ask_approver(
    actor: Person, people: Sequence[Person], person: Person, pending: Iterable[UserId]
) -> Changed | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    if person.is_approver:
        return Refused(PeopleRefusal.ALREADY_AN_APPROVER)
    if person.id in set(pending):
        return Refused(PeopleRefusal.ALREADY_ASKED)
    return Changed(
        person,
        f"{actor.display} asked to make {person.display} an Approver. "
        "Another Approver must confirm.",
    )


def remove_approver(
    actor: Person, people: Sequence[Person], person: Person, pending: Iterable[UserId]
) -> Changed | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    if person.id in set(pending):
        return Refused(PeopleRefusal.CONFIRMATION_WAITING)
    if not person.is_approver:
        return Changed(person, None)
    if len(approvers(people)) - 1 < MIN_APPROVERS:
        return Refused(PeopleRefusal.TWO_APPROVERS)
    if not person.roles - {Role.APPROVER}:
        return Refused(PeopleRefusal.NO_ROLE)
    return Changed(
        replace(person, is_approver=False),
        f"{actor.display} removed {person.display}’s Approver role.",
    )


def set_n8n_access(actor: Person, person: Person, on: bool) -> Changed | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    if on == person.n8n_access:
        return Changed(person, None)
    if not on:
        return Changed(
            replace(person, n8n_access=False),
            f"{actor.display} removed {person.display}’s n8n access.",
        )
    if not person.is_operator or person.is_approver:
        return Refused(PeopleRefusal.N8N_OPERATORS_ONLY)
    return Changed(
        replace(person, n8n_access=True), f"{actor.display} gave {person.display} n8n access."
    )


def _access_ended(person: Person, because: str) -> str:
    if not person.n8n_access:
        return ""
    return f" {person.display}’s n8n access ended, because {because}."


def remove_person(
    actor: Person, people: Sequence[Person], person: Person, now: datetime
) -> Changed | Refused:
    if (refused := _an_operator(actor)) is not None:
        return refused
    if person.id == actor.id:
        return Refused(PeopleRefusal.YOURSELF)
    if person.is_operator and len(operators(people)) - 1 < MIN_OPERATORS:
        return Refused(PeopleRefusal.LAST_OPERATOR)
    if person.is_approver and len(approvers(people)) - 1 < MIN_APPROVERS:
        return Refused(PeopleRefusal.TWO_APPROVERS)
    if person.is_admin and len(admins(people)) - 1 < MIN_ADMINS:
        return Refused(PeopleRefusal.TWO_ADMINS)
    return Changed(
        _removed(person, now), f"{actor.display} removed {person.display} from the list."
    )


def drop_if_roleless(person: Person, pending: Iterable[UserId], now: datetime) -> Changed | None:
    if person.roles or not person.on_list or person.id in set(pending):
        return None
    return Changed(
        _removed(person, now),
        f"{person.display} was removed from the list, because {person.display} has no other role.",
    )


def _removed(person: Person, now: datetime) -> Person:
    return replace(
        person,
        is_operator=False,
        is_approver=False,
        is_admin=False,
        n8n_access=False,
        entra_oid=None,
        bound_at=None,
        removed_at=now,
    )


def grant_approver(person: Person) -> tuple[Person, str]:
    """An Approver never holds n8n access, so gaining the role ends it, and the sentence says
    so."""
    return (
        replace(person, is_approver=True, n8n_access=False),
        _access_ended(person, "Approvers can’t have it"),
    )


def seed_people(seed: Iterable[SeedPerson], now: datetime) -> list[Person]:
    return [
        Person(
            id=s.id,
            email=s.email,
            display=s.display,
            is_operator=Role.OPERATOR in s.roles,
            is_approver=Role.APPROVER in s.roles,
            is_admin=Role.ADMIN in s.roles,
            added_by=DEPLOY,
            added_at=now,
        )
        for s in seed
    ]


def first_admins(
    people: Sequence[Person],
    emails: tuple[str, str],
    now: datetime,
    new_person_id: Callable[[], UserId],
) -> MadeAdmins | None:
    """FIRST_ADMINS (ADR 0069, section 6): while nobody on the list is an Admin, the two named
    people become Admins. Someone not on the list is added with that role alone, under their
    old id when they were removed, as the email stays unique. None once anyone is an Admin, so a
    later deploy can't hand the role out."""
    if admins(people):
        return None
    made: list[Person] = []
    added: list[Person] = []
    for email in (e.strip() for e in emails):
        existing = next((p for p in people if _same_email(p.email, email)), None)
        if existing is not None and existing.on_list:
            made.append(replace(existing, is_admin=True))
            continue
        if existing is not None:
            person = _restored(existing, email, existing.display, False, DEPLOY, now)
        else:
            person = Person(
                id=new_person_id(),
                email=email,
                display=display_from_email(email),
                is_operator=False,
                is_approver=False,
                added_by=DEPLOY,
                added_at=now,
            )
        person = replace(person, is_admin=True)
        made.append(person)
        added.append(person)
    return MadeAdmins(made, _made_admins_summary(made, added))


def dev_admins(people: Sequence[Person], seed: Iterable[SeedPerson]) -> MadeAdmins | None:
    """A dev list seeded before the Admin role: the seed's Admins who are on it become Admins,
    so a local stack still starts. None once anyone is an Admin."""
    if admins(people):
        return None
    ids = {s.id for s in seed if Role.ADMIN in s.roles}
    made = [replace(p, is_admin=True) for p in on_list(people) if p.id in ids]
    return MadeAdmins(made, _made_admins_summary(made, [])) if made else None


def _made_admins_summary(made: Sequence[Person], added: Sequence[Person]) -> str:
    named = _listed([f"{p.display} ({p.email})" for p in made])
    role = "Admins" if len(made) > 1 else "an Admin"
    also = f", and added {_listed([p.display for p in added])} to the list" if added else ""
    return f"The deploy made {named} {role}{also}."


def first_people(
    operator: str,
    approvers_named: Sequence[str],
    now: datetime,
    new_person_id: Callable[[], UserId],
) -> list[Person]:
    """The first deploy's people (ADR 0030): one Operator and two different Approvers."""
    emails: list[str] = []
    for email in (operator, *approvers_named):
        if not any(_same_email(email, seen) for seen in emails):
            emails.append(email.strip())
    return [
        Person(
            id=new_person_id(),
            email=email,
            display=display_from_email(email),
            is_operator=_same_email(email, operator),
            is_approver=any(_same_email(email, a) for a in approvers_named),
            added_by=DEPLOY,
            added_at=now,
        )
        for email in emails
    ]


def display_from_email(email: str) -> str:
    local = email.split("@", 1)[0]
    words = [w for w in local.replace(".", " ").replace("_", " ").replace("-", " ").split() if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or email


def seed_summary(people: Sequence[Person]) -> str:
    named = [f"{p.display} ({p.email}, {role_words(p.roles)})" for p in people]
    return f"The deploy put {_listed(named)} on the list."
