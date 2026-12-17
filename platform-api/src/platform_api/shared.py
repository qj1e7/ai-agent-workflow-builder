import re
import secrets
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as clock_time
from enum import Enum
from typing import Final, Literal, NewType
from zoneinfo import ZoneInfo

RunId = NewType("RunId", str)
ApprovalId = NewType("ApprovalId", str)
ProposalId = NewType("ProposalId", str)
CountId = NewType("CountId", str)
UseCaseId = NewType("UseCaseId", str)
UserId = NewType("UserId", str)
Digest = NewType("Digest", str)
N8nExecutionId = NewType("N8nExecutionId", str)
TaskId = NewType("TaskId", str)
SoftwareId = NewType("SoftwareId", str)

JIRA_PROJECT_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,254}\Z")
"""A Jira project key as Jira allows it: a capital letter, then at least one more capital letter,
digit or underscore, such as MOCK or AB_1. Data Center allows 255 characters at most (ADR 0035)."""
type TicketStatus = Literal["To Do", "Done"]
"""A Jira ticket's status as the platform reads it: Done is Jira's status category done, and
every other status counts as To Do, not done yet."""
STORED_JIRA_PROJECT_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,254}\Z")
"""A project key as the platform once allowed it, one letter included. Values saved then keep
working when read or run. Only a key being entered must take JIRA_PROJECT_PATTERN."""
JIRA_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,254}-[1-9][0-9]{0,8}\Z")
"""A ticket key: a project key, a dash and the ticket's number, such as AB_1-12."""
STORED_JIRA_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,254}-[1-9][0-9]{0,8}\Z")
"""A ticket key in a project of the older shape, such as A-12."""

TEAM_TIME_ZONE = ZoneInfo("Asia/Singapore")
"""The zone the team works in, unless the TEAM_TIME_ZONE setting names another. The agents'
today, a run's day and every plain day an agent sends are days in it."""


def day_start(day: date, zone: ZoneInfo) -> datetime:
    """The first moment of a plain day in a zone. A day ends where the next day starts."""
    return datetime.combine(day, clock_time(), zone)


ASK_WHO_RUNS_IT: Final = "Ask an Admin to contact whoever runs the platform."
"""For a fault no Admin can fix in the app: a template in git, a record, a deployment setting."""

WRITE_STOP_ADVICE = (
    "Check whether the approved change was made, for example a Jira ticket with this run’s "
    "label. If it was, the work is done and no new run is needed. If it wasn’t, report it to "
    "support, and start a new run only once the cause is fixed."
)
"""What to do after a stop at the write step that retrying cannot fix. A new run does not look
for what this run made, so it can make it twice. The run's failure summary, the retry refusal and
the AI troubleshooter all use this one text (ADR 0035). The approved change may be n8n's own
step's, not only a ticket the platform makes."""
WRITE_STOP_ADVICE_UNASKED = WRITE_STOP_ADVICE.replace("the approved change", "the change")
"""The same, for a run at or under its Ask an Approver step's number, which nobody was asked about
(ADR 0070, section 5)."""
NO_START_BLOCK = "the workflow has no Start from the Portal block to start it"
"""Why n8n can't take a start from the Portal. The run stops at once, since trying again can't
start it, and the troubleshooter names the block."""
DRAFT_CHANGED = (
    "The workflow changed in n8n after the platform checked it, so the check didn’t start."
)
"""A test run runs only the draft the platform checked (ADR 0045, as amended). A retry would
compare the same check again, so the run stops at once and a new test run checks it anew."""
WOULD_RUN_FOR_REAL = "would run for real in a check, so the check did not start."
GONE_FROM_N8N = "n8n no longer has the workflow, so the check didn’t start."
FINISHED_WITHOUT_THE_CHANGE = (
    "n8n finished the run, but no step made the change it was waiting for."
)
"""Why a run that waited for its change ended: n8n's execution finished, so the change can't
come, and a retry can't run an execution n8n finished (walk 4, minor 4). A run waits so with an
approval or without one, so the words name none (the Fable review of walk 4's fixes, minor 6)."""


def sentence(text: str) -> str:
    """text with one closing full stop. A model's summary often brings its own."""
    return text if text.endswith((".", "!", "?", "…")) else f"{text}."


_ADDRESS = re.compile(r"[a-z0-9+.-]{0,20}(?::|\[:\])//", re.IGNORECASE | re.ASCII)
"""Where an address starts, also as a Teams card breaks it (`teams.inert`)."""
_USER = re.compile(r"[^\s/\\?#]*@")
"""What comes before the last @ is a user, never the host."""
_HOST = re.compile(
    r"(?:(?:[a-z0-9-]|\.|\[\.\])+|\[(?:[0-9a-f:]|\.|\[\.\]){2,}\])(?::[0-9]{1,5})?(?=[/?#\s]|$)",
    re.IGNORECASE | re.ASCII,
)
"""A host whose end is certain. After any other character it goes on, or names no one place: n8n
would call api.github.com;attacker.example as one host."""
_TOKEN = re.compile(r"\S*")
LEFT_OUT: Final = "(address left out)…"


def _host_end(text: str, start: int) -> int:
    """Where the host ends of the address whose scheme ends at `start`. An address no reader can be
    sure of ends at the next white space."""
    user = _USER.match(text, start)
    found = _HOST.match(text, user.end() if user else start) or _TOKEN.match(text, start)
    assert found is not None
    return found.end()


def shortened(text: str, limit: int) -> str:
    """text in at most `limit` characters, ending in "…" when it was cut. A cut never ends inside a
    host or just after one, since the start of a host names another place: only the end of
    api.github.com.attacker.example says whose it is. Such an address is left out, and the text
    says so. A long user before an @ is left out first, to keep the host."""
    if len(text) <= limit:
        return text
    kept = len(text[: limit - 1].rstrip())
    hosts: list[tuple[int, int]] = []
    for address in _ADDRESS.finditer(text):
        start, after = address.span()
        if start >= kept:
            break
        end = _host_end(text, after)
        hosts.append((start, end))
        user = _USER.match(text, after)
        host = _HOST.match(text, user.end()) if user else None
        if end >= kept and host is not None and not any(start < past for _, past in hosts[:-1]):
            rest = f"{text[end]}…" if end < len(text) else ""
            real = f"{text[:start]}{address[0]}…@{host[0]}{rest}"
            if len(real) <= limit and not rest[:1].isspace():
                return real
    stem = text[:kept]
    for start, end in reversed(hosts):
        if start < len(stem) <= end:
            stem = text[:start].rstrip()
    if len(stem) == kept:
        return stem if stem.endswith("…") else f"{stem}…"
    if not stem:
        return LEFT_OUT if len(LEFT_OUT) <= limit else "…"
    room = limit - len(LEFT_OUT) - 1
    return f"{shortened(stem, room)} {LEFT_OUT}" if room > 0 else f"{stem}…"


def shortened_apart(text: str, each: int, room: int | None = None) -> str:
    """text with each address, and each stretch between two, cut alone at `each` characters, so a
    long name never hides the address after it. The whole is then cut at `room`, if there is one.
    An address gets twice as much, as breaking its dots for Teams makes it longer."""
    said, at = "", 0
    for address in _ADDRESS.finditer(text):
        start = address.start()
        if start < at:
            continue  # It is inside the one before it.
        token = _TOKEN.match(text, start)
        assert token is not None
        between = shortened(text[at:start], each)
        if between != text[at:start]:
            between += " "
        said += between + shortened(token[0], 2 * each)
        at = token.end()
    said += shortened(text[at:], each)
    return said if room is None else shortened(said, room)


def listed(items: Sequence[str]) -> str:
    """Items as English reads them: "a", "a and b", "a, b and c"."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def would_run_for_real(blocks: list[str]) -> str:
    """Why a test run did not start: these blocks have no pinned output, so n8n would run them
    for real. The platform pins each in every version it lays out or reads back, before it is
    approved, so only an edit in n8n, or a version from before DG-PIN, leaves one with none."""
    names = ", ".join(f"“{name}”" for name in blocks)
    return f"{names} {WOULD_RUN_FOR_REAL} Pin the output of each in n8n."


def named(blocks: Sequence[str]) -> str:
    """Block names as a person reads them in a sentence: “A”, “A” and “B”, “A”, “B” and “C”."""
    quoted = [f"“{block}”" for block in blocks]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


def as_said_now(words: str) -> str:
    """Stored words as the platform says them now. Until 4 Dec 2026 it wrote an apostrophe
    straight, so a message stored before then still matches the words that made it."""
    return words.replace("'", "’")


JIRA_SITE_CHANGED = (
    "Jira’s settings changed after the Approvers approved, so the platform did not make the "
    "ticket in a Jira they did not approve."
)
"""Why the safety checker stopped a write approved for another Jira site (ADR 0041). The run's
failure, the retry refusal and the AI troubleshooter give it, then WRITE_STOP_ADVICE."""
JIRA_SITE_CHANGED_UNASKED = (
    "Jira’s settings changed after the run proposed the ticket, so the platform did not make it "
    "in another Jira."
)
"""The same stop, for a run at or under its Ask an Approver step's number, which nobody was asked
about (ADR 0070, section 5)."""
VERSION_FAILED_CHECK = "This version failed the check."
VERSION_NOT_DEPLOYED = "This version isn’t live."
OLD_VERSION_NOT_DEPLOYED = "This version isn’t deployed to live."
"""The words runs were refused with before 6 Dec 2026, which the AI troubleshooter still reads."""
UNKNOWN_PUBLISHER_WORDS = "Published by someone we don’t know."
"""Why a version may not run (D5), refused at the first call of its run's execution, which
stops the run as it starts. None is about a write. A version no deploy record counts for, and
no deploy is testing, isn't deployed, which says nothing about the checker's grade."""
DELETED_BEFORE_WORDS = "This workflow was deleted. Nothing was written."
CANNOT_SEAL = "The platform isn’t fully set up, so it can’t ask an Approver."
"""Why a run stops at its Ask an Approver, before it asks anyone and before any write. The platform
has no settings key, so it can't keep the address n8n goes on from safe."""
OLD_CANNOT_SEAL = (
    "This platform cannot keep n8n’s resume address safe, because SETTINGS_ENCRYPTION_KEY is not "
    "set."
)
"""The words runs stopped with before 17 Dec 2026, which the AI troubleshooter still reads."""
BEFORE_WRITE_STOP_ADVICE = "Start a new run."
"""What to do after a stop before the write step that retrying cannot fix: nothing was written."""


def stop_advice(at_write_step: bool, nobody_asked: bool = False) -> str:
    if not at_write_step:
        return BEFORE_WRITE_STOP_ADVICE
    return WRITE_STOP_ADVICE_UNASKED if nobody_asked else WRITE_STOP_ADVICE


class Role(Enum):
    OPERATOR = "operator"
    APPROVER = "approver"
    ADMIN = "admin"
    """Owns Settings (ADR 0069, section 2): people and roles, systems and their keys, the AI
    model, Teams posts, team defaults and the approval control. Where Act as is on, an Admin may
    act as someone."""


def may_change_settings(roles: Collection[Role]) -> bool:
    """Who may change Settings: an Admin (ADR 0069, section 2). Every Settings route, flag and
    re-check asks this one rule."""
    return Role.ADMIN in roles


def may_act_as(roles: Collection[Role]) -> bool:
    """Who may act as someone where Act as is on (ADR 0069, section 5): an Admin, read again on
    every request and every stream re-check."""
    return Role.ADMIN in roles


PERSON_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
"""A person's id as the platform makes it, new_id("per"), or as the dev seed names it, such as
alice. A value of another shape names nobody, so it is refused before any lookup."""


@dataclass(frozen=True)
class Principal:
    """A person on the People list: our id, their roles from our table, and their name."""

    user_id: UserId
    roles: frozenset[Role]
    display: str
    n8n_access: bool = False
    """Only an Operator who is no Approver holds it (ENGINE-PLAN 2.9)."""
    real: Principal | None = None
    """The person really signed in, while they act as this one (ADR 0069, section 5). The rules
    read the fields above, which are the chosen person's."""


def real_of(person: Principal) -> UserId | None:
    """The id of the person really signed in while they act as this one, else None. A record
    keeps it beside the chosen person's id (ADR 0069, section 5)."""
    return None if person.real is None else person.real.user_id


def acting_name(display: str, real_display: str | None) -> str:
    """A name as a record shows it: "Alice, acting as Carol" while Alice acts as Carol, else the
    name alone."""
    return display if real_display is None else f"{real_display}, acting as {display}"


@dataclass(frozen=True)
class DevIdentity:
    """Local mode: X-Dev-User carries our person id."""

    person_id: UserId


@dataclass(frozen=True)
class ExternalIdentity:
    """What a verified token says: the identity provider's subject, the user name it signs in
    with, and the name it shows. None of it grants a role."""

    subject: str
    user_name: str | None
    name: str | None

    @property
    def display(self) -> str:
        return self.name or self.user_name or self.subject


type Identity = DevIdentity | ExternalIdentity


@dataclass(frozen=True)
class SeedPerson:
    id: UserId
    email: str
    display: str
    roles: frozenset[Role]


_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id(prefix: str) -> str:
    value = int(time.time() * 1000)
    head = "".join(_CROCKFORD[(value >> (5 * i)) & 31] for i in range(9, -1, -1))
    tail = "".join(secrets.choice(_CROCKFORD) for _ in range(16))
    return f"{prefix}_{head}{tail}"


def has_id_shape(value: str, prefix: str) -> bool:
    """Whether value looks like new_id(prefix) made it: the prefix, _, and 26 characters."""
    head, underscore, body = value.partition("_")
    return (
        head == prefix
        and underscore == "_"
        and len(body) == 26
        and all(c in _CROCKFORD for c in body)
    )


ANSWERS_PER_MINUTE = 20
"""How many typed requests one person may send the Planner in a minute, unless
PLANNER_ANSWERS_PER_MINUTE says otherwise (ADR 0047)."""
