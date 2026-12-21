"""What our n8n node pack may ask of our API, and how an n8n execution becomes a run
(ENGINE-PLAN 2.2 to 2.4, ADRs 0026 and 0027).

The node pack's blocks call our API, and our API alone reads, runs agents and proposes. An
execution joins a run on its first call, in the order 2.3 states: a retry joins its original's
run, then a start our API issued links the run it was issued for, then a run started by hand in
n8n is refused, as is a webhook with no start, and only the Schedule Trigger's is a new run of
the version's publisher. The version the execution ran must be deployed, or tested by its
own deploy, and must have passed the safety check first.

Pure, apart from the ports. The service that runs the calls is in n8n_call_service.py.
"""

import hashlib
import hmac
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from platform_api.key_shapes import KEY_SHAPE, keys_hidden, shaped_like_a_key
from platform_api.monitoring import (
    NOTHING_READ_YET,
    CannotRetry,
    limited_words,
    missing_field_words,
    no_answer_words,
    not_found_words,
    our_block_words,
    stop_words,
)
from platform_api.orchestration.agents import CardInput, CardSpec, InputKind
from platform_api.orchestration.approvals import (
    ApprovalRequest,
    Approved,
    Decision,
    approval_status,
)
from platform_api.orchestration.block_sources import OURS, source_stop
from platform_api.orchestration.cards import TOOL_RULES
from platform_api.orchestration.missing_fields import MissingField
from platform_api.orchestration.repository_pins import RepositoryPins
from platform_api.orchestration.runs import (
    NO_ANSWER,
    TEST_PASSED,
    Acting,
    AwaitingApproval,
    ByCount,
    Counted,
    Expired,
    Failed,
    Failure,
    FailureReason,
    Lost,
    Moved,
    Outcome,
    Pending,
    Proof,
    Proposed,
    Rejected,
    ResumeAct,
    ResumeWork,
    RunState,
    Skipped,
    Succeeded,
    Working,
    deadline,
    execution_linked,
    holder_of,
    may_have_changed,
    sentence,
    state_name,
    working_on,
    write_done,
)
from platform_api.orchestration.spec import CardRun, RunSpec
from platform_api.orchestration.tell import TellWhat, TellWhere, Told
from platform_api.orchestration.write_actions import (
    NOT_TRIED,
    ActionResult,
    Carried,
    DenyReason,
    Json,
    Made,
    MadeBefore,
    NotMade,
    describe,
    one_line,
)
from platform_api.shared import (
    DELETED_BEFORE_WORDS,
    JIRA_SITE_CHANGED,
    JIRA_SITE_CHANGED_UNASKED,
    UNKNOWN_PUBLISHER_WORDS,
    VERSION_FAILED_CHECK,
    VERSION_NOT_DEPLOYED,
    WRITE_STOP_ADVICE,
    WRITE_STOP_ADVICE_UNASKED,
    ApprovalId,
    Digest,
    N8nExecutionId,
    RunId,
    UserId,
)
from platform_api.wire import OwnError, Trigger

type NodeKind = Literal["record", "read", "agent", "propose", "ask", "write", "tell"]
type StartKind = Literal["run_now", "test", "retry"]
type OptionKind = Literal["places", "agents", "agent_inputs", "write_actions"]
type Grade = Literal["can_run", "cant_run"]
"""The safety checker's grade of a version (ADR 0061, section 5): `cant_run` when it has a stop.
Neither makes a version deployed."""

START_LIFETIME = timedelta(seconds=240)
"""The node allows 60 s of clock skew and at most 300 s, so a start our API signs lives 240 s."""
CLOCKS_DIFFER = timedelta(seconds=60)
"""How far our API's clock and n8n's may differ, as Start from the Portal allows
(n8n-node-pack/src/nodes/StartFromPortal.node.ts)."""
N8N_BEHIND_AT_MOST = timedelta(seconds=120)
"""How far n8n's clock may run behind ours for Start from the Portal to take a start we send: it
refuses one that lives longer than 300 s and CLOCKS_DIFFER, and ours live 240 s. So the sweep
looks back that far for a start's execution, by n8n's clock, and looks for it until CLOCKS_DIFFER
past its expiry by a clock that far behind."""
GITHUB_RELEASES = "github_releases"
JIRA_TICKETS = "jira_tickets"
CONFLUENCE_PAGE = "confluence_page"
"""The Read block's three sources, as its `source` names them."""
READ_SOURCES = (GITHUB_RELEASES, JIRA_TICKETS, CONFLUENCE_PAGE)
READ_LIMIT = 100
"""The most items one Read passes on (ADR 0027, long lists). It says when it stopped there."""


@dataclass(frozen=True)
class NodeOption:
    id: str
    name: str


type ListedBy = Literal["source", "action", "agent"]
"""What a query of the editor's lists names, other than the workflow it has open."""


@dataclass(frozen=True)
class EditorList:
    """What n8n's editor lists for one query of our blocks, as the catalog answers it."""

    kind: OptionKind
    of: Mapping[str, str]
    """By what it is listed, each key a ListedBy."""
    options: tuple[NodeOption, ...]


WATCHLIST_PLACE = NodeOption("watchlist", "Software watchlist")
"""The GitHub releases place that stands for every watched software (D11). Its Read lists the
software the run checks."""
WATCHLIST_CHECKER = NodeOption("watchlist_checker", "Watchlist checker")
"""The platform's own agent that checks every watched software at once and proposes the upgrade
tickets, with the same review as before the move (D11)."""
VERSION_CHECKER_ID = "crd_version_checker"
REPO_INPUT = "GitHub repository"


def release_of(agent: str, inputs: Mapping[str, str]) -> str | None:
    """The repository whose newest release each change the agent proposes is about: the Version
    checker's own. None for any other agent."""
    return inputs.get(REPO_INPUT) if agent == VERSION_CHECKER_ID else None


def release_compared(
    found: Mapping[str, Json], *, newer: bool, version: str | None
) -> dict[str, Json]:
    """The Version checker's answer, as the release check's Newer? block reads it: newer when the
    agent proposed a change, with the newest release our API read, never one from its words. The
    simulation gateway answers the same, so a simulation plays the release check's branch."""
    return {**found, "newer": newer, "version": version}


@dataclass(frozen=True)
class ExecutionFacts:
    """What n8n's own record of an execution says, read on its first call."""

    workflow_id: str
    mode: str
    retry_of: N8nExecutionId | None
    start_nonce: str | None
    """The nonce in the Start from the Portal item, when the execution has one."""
    version_id: str | None
    """n8n's workflowVersionId: the published version, or a draft run by hand. A retry has none
    and runs its original's."""
    settings: Mapping[str, Json] | None = None
    """The settings the execution runs with, from its workflowData. n8n runs a change to a
    workflow's settings alone at once, under the same version id (spike DG-S2), so the first
    call compares them with the deployed version's. None when n8n gave none, which matches no
    deployed version."""
    running: str | None = None
    """The block n8n runs now: the head of the execution stack n8n saved as the block before it
    ended, since every deployed version saves its progress (workflow_check, its settings). None
    when n8n gave none."""
    started_at: datetime | None = None
    """When n8n started it, by n8n's own clock, which says whether its start came in time. None
    when n8n gave none."""
    missing: tuple[MissingField, ...] = ()
    """The fields its blocks named so far that their data didn't have, the running block's own
    included."""
    changed: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which it ran so far, as for a
    failure. None when n8n's record holds no workflow for it, so nobody can tell."""


class N8nReads(Protocol):
    """n8n's records, through its public API with the owner's key."""

    async def execution(self, execution_id: N8nExecutionId) -> ExecutionFacts | None: ...


@dataclass(frozen=True)
class Publisher:
    person: UserId | None
    """None when an n8n user published it whom our People list cannot match (D5)."""


@dataclass(frozen=True)
class GuardedStep:
    """A block that runs only after an Ask an Approver step's Yes exit, as the Approver reads it
    (DG-ASK)."""

    block: str
    words: str
    """What it does, in code's words, such as "Could change data in GitLab"."""
    system: str | None
    """The system it reaches, when code can tell."""
    changes: bool
    """One of n8n's own blocks that could change something, deny by default. Our Make the
    approved changes is not one: it makes only what an Approver approved."""


@dataclass(frozen=True)
class NotCounted:
    """Why a step with a number asks every time anyway: the block, and what it does, as a phrase
    that follows its name."""

    block: str
    why: str


@dataclass(frozen=True)
class EveryTime:
    """The step asks on each run. `because` is set when it has a number that can't be used."""

    because: NotCounted | None = None
    asks: Literal["every_time"] = "every_time"


type IdField = tuple[str, ...]
"""A field of an item the step passes on, by the names that lead to it."""


@dataclass(frozen=True)
class Above:
    """The step asks only a run that holds more than this many records, or one with an id our API
    can't check."""

    records: int
    ids: tuple[IdField, ...] = ()
    """The fields whose values n8n puts in a web address after the step. Each must be a plain id
    (`one_record.plain_id`), since n8n doesn't escape it."""
    asks: Literal["above"] = "above"


type AsksWhen = EveryTime | Above
EVERY_TIME: Final = EveryTime()
"""What a step with no number does, and one whose record doesn't say."""


@dataclass(frozen=True)
class AskStep:
    approvers: int
    """How many Approvers decide, one after the other: 1 or 2."""
    guards: tuple[GuardedStep, ...]
    after_a_proposal: bool = False
    """Every path to the step passes one of our blocks that adds to a run's proposal, as the
    version's document lays it out (`workflow_check.after_a_proposal`). False for a record that
    doesn't say, so its step asks (walk 9, major M1)."""
    when: AsksWhen = EVERY_TIME
    """On each run, or only above a number of records. A record that doesn't say asks on each run
    (ADR 0070, section 5)."""

    @property
    def asks_with_nothing_proposed(self) -> bool:
        """A run that proposed nothing gives a step after a proposal nothing to ask about, unless
        one of n8n's own blocks that could change something comes after its Yes exit. Any other
        step asks about the items it holds."""
        return not self.after_a_proposal or any(step.changes for step in self.guards)


ASKED_ITEMS_LIMIT: Final = 100
"""The most items an Ask an Approver step shows its Approvers, in full, and passes on, as many as
a Read returns."""
ASKED_BYTES_LIMIT: Final = 128 * 1024
"""The most bytes of them, written as compact JSON."""
FIELDS_ON_THE_CARD: Final = 8
VALUE_ON_THE_CARD: Final = 80
ITEM_ON_THE_CARD: Final = 300


type ValueKind = Literal["text", "number", "true_or_false", "empty", "list", "fields"]
"""What a field's value is, so the page tells the number 5 from the text "5" (the Fable review of
DG-ASK, minor 5)."""


@dataclass(frozen=True)
class ShownRow:
    """One row of a list or fields the run read: a plain label and the exact value, or no label
    for a value that is an entry of a list on its own. A list or fields inside the row stays
    compact JSON. `name` is the field's own name, None for an entry on its own, and `as_written`
    says the label is that name as it is written, since it would read like another label."""

    label: str | None
    value: str
    kind: ValueKind
    name: str | None = None
    as_written: bool = False


@dataclass(frozen=True)
class ShownField:
    """One field of an item the run read, as the approval page shows it: whole, since an item
    with anything the page couldn't show stops the run before anyone is asked (`not_shown`).
    Its name reads as plain words (`label`), and a list or fields with something in them read
    as rows, one group per entry (`parts`), so people read them, not JSON (team lead, 11 Dec).
    `value` keeps the whole value as the platform writes it. `as_written` says the label is the
    name as it is written, since plain words would read like another label there."""

    name: str
    value: str
    kind: ValueKind
    label: str
    parts: tuple[tuple[ShownRow, ...], ...] = ()
    as_written: bool = False


@dataclass(frozen=True)
class Asked:
    """What an Ask an Approver step showed its Approvers beside the proposal, kept with the
    request (DG-ASK): the steps it guards, and what the run brought to it. The approval page
    shows every field of every item in full, and Yes passes on exactly these items."""

    guards: tuple[GuardedStep, ...] = ()
    items: tuple[Mapping[str, Json], ...] = ()
    counted: Counted | None = None
    """None for a step that asks every time, and for a request from before ADR 0070's number."""

    @property
    def shown(self) -> tuple[tuple[ShownField, ...], ...]:
        return tuple(shown_fields(item) for item in self.items)

    @property
    def digest(self) -> Digest:
        """What a request with nothing proposed binds, so a decision names what its Approver saw:
        the steps the step guards and the items Yes passes on (the Fable review of DG-ASK, minor
        2). A request with a proposal binds the proposal's, which the gateway checks at the
        write."""
        seen = {"guards": [asdict(step) for step in self.guards], "items": list(self.items)}
        text = json.dumps(seen, separators=(",", ":"), ensure_ascii=False)
        return Digest("sha256:" + hashlib.sha256(text.encode()).hexdigest())

    @property
    def item_lines(self) -> tuple[str, ...]:
        """Each item cut to one line, for the Teams card, which sends the Approver to the page
        to see them all."""
        return tuple(_card_line(fields) for fields in self.shown)


def shown_fields(item: Mapping[str, Json]) -> tuple[ShownField, ...]:
    """Each field by its name, with its whole value as text: a string as it is, anything else as
    compact JSON. The values are the run's data, so a reader shows them as data."""
    return tuple(
        ShownField(name, _text_of(value), _kind_of(value), label, _parts_of(value), label != plain)
        for (name, value), label, plain in zip(
            item.items(), labels_of(list(item)), map(plain_label, item), strict=True
        )
    )


def _text_of(value: Json) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _rows_of(fields: Mapping[str, Json]) -> tuple[ShownRow, ...]:
    return tuple(
        ShownRow(label, _text_of(value), _kind_of(value), name, label != plain)
        for (name, value), label, plain in zip(
            fields.items(), labels_of(list(fields)), map(plain_label, fields), strict=True
        )
    )


def _parts_of(value: Json) -> tuple[tuple[ShownRow, ...], ...]:
    """A list or fields with something in them as groups of rows: fields are one group, and each
    entry of a list is its own, its fields as rows, or one row with no label for anything else.
    Anything else has none, and is shown as its value."""
    match value:
        case dict() if value:
            return (_rows_of(value),)
        case list() if value:
            return tuple(
                _rows_of(entry)
                if isinstance(entry, dict) and entry
                else (ShownRow(None, _text_of(entry), _kind_of(entry)),)
                for entry in value
            )
        case _:
            return ()


_WORD_BREAKS: Final = (
    re.compile(r"(?<=[a-z0-9])(?=[A-Z])"),
    re.compile(r"(?<=[A-Z])(?=[A-Z][a-z])"),
)


def labels_of(names: Sequence[str]) -> list[str]:
    """The labels of fields shown side by side, in one item or one group of rows: each name in
    plain words, unless that would read like another label there (`as_read`). Then the field
    shows its own name as it is written (`as_written`), so no two labels look alike and each one
    leads back to its field. Plain words lose what tells software_id from softwareId, and the
    run's data may come from outside, so two fields with different values must never read as one
    (the security review of the rows, and the Fable review's minor 3). A name with a character
    that hides (`hides`), such as a bidi control, always shows as written, since its plain words
    could read as something else even alone."""
    written = [any(map(hides, name)) for name in names]
    shown = [
        as_written(name) if hidden else plain_label(name)
        for name, hidden in zip(names, written, strict=True)
    ]
    while True:
        seen = Counter(as_read(label) for label in shown)
        clashing = [
            at for at, label in enumerate(shown) if not written[at] and seen[as_read(label)] > 1
        ]
        if not clashing:
            return shown
        for at in clashing:
            shown[at], written[at] = as_written(names[at]), True


_LOOK_ALIKE: Final = str.maketrans(
    (
        "\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420"
        "\u0421\u0422\u0425\u0423\u0405\u0406\u0408\u051a"
        "\u051c\u04ae\u0430\u0435\u043e\u0440\u0441\u0443"
        "\u0445\u0455\u0456\u0458\u0501\u04bb\u04cf\u051b"
        "\u051d\u04af\u0391\u0392\u0395\u0396\u0397\u0399"
        "\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7"
        "\u03bf\u03bd\u03b9\u03ba\u03c1\u03c5\u03b1\u0131"
        "\u0237\u0251\u0261\u0585\u057d"
    ),
    ("ABEKMHOPCTXYSIJQWYaeopcyxsijdhlqwyABEZHIKMNOPTYXovikpuaijagou"),
)
"""Letters from other scripts that look like a Latin one, as their Latin twin: Cyrillic, Greek,
Armenian and a few Latin ones."""

_HIDDEN: Final = frozenset("\u115f\u1160\u3164\uffa0\u2800")
"""Letters that draw as nothing, beside the format characters, marks and controls `hides` finds
by their category."""


def hides(c: str) -> bool:
    """Whether a character draws as nothing, or only as a mark on another, so a reader can't see
    it: a format character such as a zero-width space or a bidi control, a control, a combining
    mark, or one of `_HIDDEN`."""
    return c in _HIDDEN or unicodedata.category(c) in {"Cf", "Cc", "Mn", "Me"}


def as_read(label: str) -> str:
    """A label as the eye reads it, to tell whether two look alike: in Unicode's compatible form,
    letters from other scripts that look Latin as their twin, case folded, with characters that
    draw as nothing or as a mark on another dropped, and spaces collapsed."""
    folded = unicodedata.normalize("NFKC", label).translate(_LOOK_ALIKE).casefold()
    kept = "".join(c for c in unicodedata.normalize("NFD", folded) if not hides(c))
    return " ".join(kept.split())


def as_written(name: str) -> str:
    """A name as it is written, quoted, so it can't look like another: every character outside
    plain ASCII as its code (a zero-width space reads \\u200b, a Cyrillic o \\u043e), a space
    at either end or next to another as its code too, and a backslash doubled."""
    said: list[str] = []
    for at, c in enumerate(name):
        alone = 0 < at < len(name) - 1 and name[at - 1] != " " and name[at + 1] != " "
        if c == "\\":
            said.append("\\\\")
        elif "!" <= c <= "~" or (c == " " and alone):
            said.append(c)
        else:
            point = ord(c)
            said.append(f"\\u{point:04x}" if point <= 0xFFFF else f"\\U{point:08x}")
    return "“" + "".join(said) + "”"


def plain_label(name: str) -> str:
    """A field's name in plain words, as a label: `software_id` reads "Software id" and
    `userPrincipalName` "User principal name". A word in capitals, such as ID, stays as it is.
    A name with no letter or digit in it stays as it is."""
    spaced = name
    for breaks in _WORD_BREAKS:
        spaced = breaks.sub(" ", spaced)
    words = [w for w in re.split(r"[\s_.\-]+", spaced) if w]
    if not words:
        return name
    said = " ".join(w if len(w) > 1 and w.isupper() else w.lower() for w in words)
    return said[0].upper() + said[1:]


def _kind_of(value: Json) -> ValueKind:
    match value:
        case str():
            return "text"
        case bool():
            return "true_or_false"
        case int() | float():
            return "number"
        case None:
            return "empty"
        case list():
            return "list"
        case _:
            return "fields"


def not_shown(items: Sequence[Mapping[str, Json]]) -> Refused | None:
    """Why an Ask an Approver step can't ask about the items the run brought it, or None when it
    can. The Approvers see every item whole on the approval page, and Yes passes on exactly those
    items, so nothing is ever hidden or cut: broken text, anything shaped like a key, and more than
    the page shows in full each stop the run before anyone is asked or anything is kept (the Fable
    review of DG-ASK, major 1)."""
    for number, item in enumerate(items, 1):
        if _written(item) is None:
            return Refused(
                422,
                f"Item {number} holds broken text that can’t be shown, so the run stops here and "
                "nobody is asked. Fix or leave out that field before the step.",
            )
        where = _key_in(item)
        if where is not None:
            return Refused(
                422,
                f"Item {number} holds something shaped like a key {where}. An Approver must see "
                "every item in full, and a key is never shown, so the run stops here and nobody "
                "is asked. Leave it out before the step.",
            )
    size = len(_written(items) or b"")
    if len(items) > ASKED_ITEMS_LIMIT or size > ASKED_BYTES_LIMIT:
        return Refused(413, too_much_to_show(items))
    return None


def too_much_to_show(items: Sequence[Mapping[str, Json]]) -> str:
    """Why an Ask an Approver step can't ask: the Approver must see every item in full."""
    size = len(_written(items) or b"")
    count = len(items)
    return (
        f"This run brings {count} item{'' if count == 1 else 's'} to the step, and an Approver "
        f"can be shown at most {ASKED_ITEMS_LIMIT} items and {ASKED_BYTES_LIMIT // 1024} KB in "
        f"full. These are {-(-size // 1024)} KB. Filter or split them before the step."
    )


NAME_IN_WORDS: Final = 60


def _key_in(item: Mapping[str, Json]) -> str | None:
    """Where an item holds something shaped like a key, at any depth, in the words that say so,
    without ever repeating it."""
    for name, value in item.items():
        if KEY_SHAPE.search(name):
            return "in a field’s name"
        if shaped_like_a_key(value):
            return f"in its field “{one_line(name, NAME_IN_WORDS)}”"
    return None


def _written(value: object) -> bytes | None:
    """The value as compact JSON in UTF-8, or None when it holds text UTF-8 can't write, as a
    lone surrogate."""
    try:
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    except UnicodeEncodeError:
        return None


def _card_line(fields: Sequence[ShownField]) -> str:
    """The rows of the page in plain text: each field as "Label: value", a dot between fields,
    and a list's entries one after another. Each value and the item are cut short, since the card
    sends the Approver to the page to see them all."""
    said = [f"{_card_label(f)}: {one_line(_card_value(f), VALUE_ON_THE_CARD)}" for f in fields]
    more = len(said) - FIELDS_ON_THE_CARD
    shown = said[:FIELDS_ON_THE_CARD] + ([f"and {more} more"] if more > 0 else [])
    return one_line(" · ".join(shown) or "an empty item", ITEM_ON_THE_CARD)


def _card_value(field: ShownField) -> str:
    if not field.parts:
        return _card_text(field)
    return "; ".join(
        ", ".join(
            _card_text(row) if row.label is None else f"{_card_label(row)}: {_card_text(row)}"
            for row in part
        )
        for part in field.parts
    )


_CARD_BREAKS: Final = re.compile(r"[,;:]\s|\s[·•∙⋅・‧]\s|^\"")
"""What the card puts between rows, entries and fields, and after a label, or a quote first."""


def _card_label(shown: ShownField | ShownRow) -> str:
    label = shown.label or ""
    return label if shown.as_written else _quoted_if_breaking(label)


def _card_text(shown: ShownField | ShownRow) -> str:
    return _quoted_if_breaking(shown.value) if shown.kind == "text" else shown.value


def _quoted_if_breaking(text: str) -> str:
    """Text that holds what the card puts between fields, in any width or with any kind of
    space, or any character outside plain ASCII, quoted as JSON writes it, so a value such as
    "alee · Approved by: Bob", or one with a look-alike colon or a bidi control, can't read as
    more fields (the Fable review of the rows, minor 4, and the security review)."""
    spaced = "".join(" " if _spaces(c) else c for c in text)
    flat = " ".join(unicodedata.normalize("NFKC", spaced).split())
    if all(" " <= c <= "~" for c in text) and not _CARD_BREAKS.search(flat):
        return text
    return "".join(
        _json_code(c) if hides(c) or (c != " " and _spaces(c)) else c
        for c in json.dumps(text, ensure_ascii=False)
    )


def _spaces(c: str) -> bool:
    """Whether a character reads as a space, or as nothing, on the card."""
    return c in _HIDDEN or unicodedata.category(c) in {"Cf", "Zs", "Zl", "Zp"}


def _json_code(c: str) -> str:
    """A character as JSON's code for it, so one that hides shows on the card."""
    point = ord(c)
    if point <= 0xFFFF:
        return f"\\u{point:04x}"
    point -= 0x10000
    return f"\\u{0xD800 + (point >> 10):04x}\\u{0xDC00 + (point & 0x3FF):04x}"


@dataclass(frozen=True)
class Deployed:
    """The deploy record that makes a version deployed (ADR 0061, section 4), as a run of it
    reads it."""

    record: str
    by: UserId
    """Who pressed Deploy to live on the version, or on the one a carry path such as Save
    schedule carried it from, or for a move off the shared run workflow, whoever its scheduled
    runs ran for there. A write the record doesn't ask an Approver for runs in their name."""
    unasked: Mapping[str, frozenset[str]]
    """Our writes, by block name, that some path reaches with no Ask an Approver step before
    it, each with the blocks whose proposals it may make with no approved request: those on its
    paths that feed no write an Approver is asked for. Any other write needs a request, a write
    the record doesn't name included, and a proposal from any other block is never made here."""
    approvers: tuple[UserId, ...] = ()
    """Each Approver who approved that deploy. Empty when approval was off, or for a version
    that went live before Deploy to live."""
    systems: tuple[str, ...] = ()
    """The systems the record names, as the workflow report names them."""
    pressed_at: datetime | None = None
    """When Deploy to live was pressed on what it deploys, through every carry, which is when the
    record took each system's address and account. A key renewed after it is one the record
    never saw, and the run's log says so."""
    asks: Mapping[str, AskStep] | None = None
    """Each Ask an Approver step, by block name, with its Approver count and what it guards. None
    until the deploys' worker works them out, for a record from before DG-ASK or one builder 0050
    cleared: until then each of its steps stops the run, and nobody is asked. A step the record
    doesn't name stops the run too (`step_of`)."""
    repositories: RepositoryPins | None = None
    """GitHub's id for each repository the version reads, which its reads keep to (ADR 0065).
    None for a record the deploys' worker hasn't recorded them on yet, which reads by name as
    before."""


@dataclass(frozen=True)
class RanVersion:
    grade: Grade
    publisher: Publisher | None
    """None for a draft that nobody published, which runs only by hand."""
    also: tuple[Publisher, ...] = ()
    """Every other author of the workflow it runs: whoever published that same n8n version
    before, and the authors of a workflow a roll back, an Undo or the yes put back published
    again. A run of it is their work too (ADR 0026)."""
    deployed: Deployed | None = None
    """The record that makes it deployed. None for a version that runs only as its own deploy's
    test run: one Deploy to live moved into the platform's n8n and is testing, or one tried
    beside the version in use. The version check counts it for a test run only
    (`counted_for`)."""
    trial: Deployed | None = None
    """For a version that runs only as its deploy's test run, that deploy read as its record will
    be once it is on: what a write would make with no request, which the test counts. It never
    lets anything run or write."""

    @property
    def parties(self) -> tuple[UserId, ...]:
        """Whose work a run of this version is, as far as our People list knows them."""
        everyone = (self.publisher, *self.also)
        return tuple(dict.fromkeys(p.person for p in everyone if p is not None and p.person))

    @property
    def unknown(self) -> bool:
        """Someone our People list can't match published it, or authored what it republishes."""
        return any(p is not None and p.person is None for p in (self.publisher, *self.also))


@dataclass(frozen=True)
class OwnWorkflow:
    """A use case that n8n carries in a workflow of its own."""

    spec: RunSpec
    on: bool = True
    """Turned on, and neither paused nor a draft, so its schedule may start runs. Our records
    decide this, whatever n8n has live."""


@dataclass(frozen=True)
class NothingToRun:
    """A workflow of ours with nothing to run now, such as an empty watchlist. Its slot ends
    quietly: no run is made, and nothing fails in n8n."""

    why: str


@dataclass(frozen=True)
class AgentToRun:
    card_run: CardRun
    release_of: str | None = None
    """A repository whose newest release each change the agent proposes is about. Our API reads
    that release itself and names it as the change's subject, so the same change is never made
    twice across runs (ENGINE-PLAN 2.3.8)."""


@dataclass(frozen=True)
class CannotRun:
    """The agent is known, but the block left out something it needs, such as where its write
    lands. Nothing is filled in for it."""

    detail: str


@dataclass(frozen=True)
class Linked:
    """The deploy record an execution's first call found, which the execution is linked to:
    the ask, write and retry checks ask again only whether that record still makes the version
    deployed, never which record does, so a run is judged by one record from its first call to
    its write. None when the first call found none, as for a test run of a version on its way to
    live."""

    record: str | None
    test_run: RunId | None = None
    """The test run the execution is linked to, for a run by hand that is no retry. A version no
    record makes deployed counts only for the one test run bound to it (ADR 0061, amended 6 Dec
    2026)."""


@dataclass(frozen=True)
class RanWith:
    """The settings an execution runs with, as its workflowData holds them, which its first call
    compares with the deploy record's. None when n8n gave none, which matches no version, not
    even one deployed with no settings."""

    settings: Mapping[str, Json] | None
    linked: Linked | None = None
    """For a retry of a linked execution, the record its run is linked to: the retry runs under
    that record or none."""
    test_run: RunId | None = None
    """The test run the execution's start item binds it to (`bound_test`). None for any other
    execution, n8n's retry of a test run included."""


type SettingsCheck = RanWith | Linked


class WorkflowFacts(Protocol):
    """What node calls need from the use case builder, which orchestration may not import."""

    async def workflow(self, n8n_workflow_id: str) -> OwnWorkflow | NothingToRun | None: ...

    async def version(
        self, n8n_workflow_id: str, version_id: str, settings: SettingsCheck
    ) -> RanVersion | None:
        """The version, if it may run: one a deploy record makes deployed, with each system it
        names still in place, or one that runs only as its deploy's test run. With RanWith, the
        record is the newest one whose settings the execution runs with, as a run's first call
        finds it. With Linked, it is that record only. None for any other."""
        ...

    async def test_starting(self, n8n_workflow_id: str) -> bool:
        """A deploy or an Operator's test run of the workflow has started a test run whose id
        it hasn't kept yet, so a first call bound to a test run is told to try again shortly,
        never counted (ADR 0061, amended 6 Dec 2026)."""
        ...

    async def agents(self) -> Sequence[NodeOption]: ...

    async def agent_inputs(self, agent_id: str) -> Sequence[CardInput]: ...

    async def deleted(self, n8n_workflow_id: str) -> bool:
        """The workflow carries a use case that was deleted."""
        ...

    async def in_use(self, n8n_workflow_id: str) -> Mapping[str, Any] | None:
        """The n8n workflow of the version in use, which a run started again runs. None when the
        platform keeps none for it."""
        ...

    async def watchlist(self, n8n_workflow_id: str) -> bool:
        """The workflow is the Software watchlist's own."""
        ...

    async def agent_run(
        self, agent_id: str, values: Mapping[str, str], pinned: CardSpec | None = None
    ) -> AgentToRun | CannotRun | None:
        """`pinned` is the card as the use case's version pinned it, which runs in place of the
        card's newest version (ENGINE-PLAN 2.3)."""
        ...


@dataclass(frozen=True)
class ReadFailed:
    """A read with no usable answer this time, as from a source that is down. n8n tries again,
    and the block shows these words, so they are plain ones."""

    detail: str


@dataclass(frozen=True)
class NotFoundAtSource:
    """The source has no such place, as a repository GitHub doesn't have. Trying again finds
    none, so the Read block is refused in words that name the source and the place (ADR 0056)."""

    source: str
    place: str


@dataclass(frozen=True)
class ReadRefused:
    """The source refused the read itself, as Jira refuses a query it can't run (400). Trying
    again is refused the same way, so the Read block is refused in these words."""

    detail: str


def refuses(status: int | None) -> bool:
    """Whether a source's answer refused the request itself: a 4xx other than 408 (it waited too
    long) and 429 (asked too often), so every try is refused the same way. Each reader makes its
    read a ReadRefused by this one rule, and anything else a ReadFailed."""
    return status is not None and 400 <= status < 500 and status not in (408, 429)


def not_read(source: str, status: int | None, said: str | None = None) -> ReadFailed:
    """Why a read its source didn't refuse gave nothing, in the words the block shows. A source
    that is down, slow or out of reach didn't answer. `said` is the reader's own plain words when
    the cause was something else, such as a key the platform can't use, and is never the source's.
    Any other status is an answer the reader couldn't use, such as a sign-in page elsewhere."""
    if status == 429:
        return ReadFailed(limited_words(source))
    if status is None:
        return ReadFailed(said or no_answer_words(source))
    if status == 408 or status >= 500:
        return ReadFailed(no_answer_words(source))
    return ReadFailed(f"{source} sent an answer that could not be read.")


type ReadItems = Sequence[Mapping[str, Json]]


@dataclass(frozen=True)
class CutOff:
    """The first items of more than the source sent, as a Jira search that has more."""

    items: ReadItems


type SourceRead = ReadItems | CutOff | ReadFailed | ReadRefused | NotFoundAtSource


class SourceReads(Protocol):
    """Where a Read block reads. A source lists only the places the Portal allows."""

    async def places(self, source: str) -> Sequence[NodeOption]: ...

    async def read(self, source: str, place: str, query: str | None) -> SourceRead: ...


class PinnedReads(Protocol):
    """GitHub read by the id a deploy record keeps for a repository (ADR 0065)."""

    async def read_pinned(self, repo: str, pinned: int) -> tuple[SourceRead, str | None]:
        """The approved repository's releases, as `SourceReads.read` gives them, while the name
        still leads to it, with the name GitHub answers for now when it moved. Refused when the
        name leads to another repository, so nothing is read from it."""
        ...

    async def note_moved(self, record: str, repo: str, now: str) -> None:
        """Keeps on the record that `repo` moved to `now`, for its workflow's page and Needs you."""
        ...


class ReadSources:
    """The Read block's sources: each named one answered by its own reader, any other by the
    rest, so the editor's options and the check at run time ask the same reader."""

    def __init__(self, own: Mapping[str, SourceReads], rest: SourceReads) -> None:
        self._own = dict(own)
        self._rest = rest

    async def places(self, source: str) -> Sequence[NodeOption]:
        return await self._own.get(source, self._rest).places(source)

    async def read(self, source: str, place: str, query: str | None) -> SourceRead:
        return await self._own.get(source, self._rest).read(source, place, query)


@dataclass(frozen=True)
class WriteEntry:
    """A write a Propose a change block may name: the registry's connector and operation, and
    the places the Portal allows for it."""

    id: str
    name: str
    connector: str
    operation: str
    target_key: str
    places: tuple[NodeOption, ...] = ()


NODE_WRITES = (
    WriteEntry("jira.create_ticket", "Create a Jira ticket", "jira", "create_ticket", "project"),
)
"""The writes a Propose a change block may name, before the places the Portal allows: the
registry's one ready write. n8n's editor lists them (`getWriteActions`), and so does the block
catalogue the workflow drafter reads (`platform_api.n8n_catalogue`)."""


@dataclass(frozen=True)
class RecordCall:
    """Record the run's one call (ADR 0051, section 3). It asks for nothing: like the first call
    of any of our blocks, it links the run and checks its version, and that is all it does."""


@dataclass(frozen=True)
class ReadCall:
    source: str
    place: str
    query: str | None


@dataclass(frozen=True)
class AgentCall:
    agent: str
    inputs: Mapping[str, str]


@dataclass(frozen=True)
class ProposeCall:
    action: str
    place: str
    title: str
    body: str
    subject: str | None


@dataclass(frozen=True)
class AskCall:
    resume_url: str
    """$execution.resumeUrl, which n8n signs. It is kept sealed and never shown."""
    items: tuple[Mapping[str, Json], ...] = ()
    """What the run brings to the step, each item's data as n8n holds it: the Approver reads it,
    and Yes passes it on to the steps after."""


@dataclass(frozen=True)
class WriteCall:
    """Make the approved changes. It names nothing: the gateway makes the run's own approved
    proposal, from our records alone."""


@dataclass(frozen=True)
class TellCall:
    """A choice of the fixed recipients and of when to tell. It carries no address and no text:
    our API composes the notice from what the run read (the Tell rule)."""

    where: TellWhere
    what: TellWhat


type Work = RecordCall | ReadCall | AgentCall | ProposeCall | AskCall | WriteCall | TellCall

KIND_OF: Mapping[type[Work], NodeKind] = {
    RecordCall: "record",
    ReadCall: "read",
    AgentCall: "agent",
    ProposeCall: "propose",
    AskCall: "ask",
    WriteCall: "write",
    TellCall: "tell",
}


@dataclass(frozen=True)
class NodeCall:
    execution_id: N8nExecutionId
    node_name: str
    work: Work

    @property
    def kind(self) -> NodeKind:
        return KIND_OF[type(self.work)]

    @property
    def content_hash(self) -> str:
        """What the block asked, so a repeat that asks something else is not taken for it."""
        content = json.dumps(
            {"kind": self.kind, **asdict(self.work)}, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(content.encode()).hexdigest()


@dataclass(frozen=True)
class Answer:
    items: tuple[Mapping[str, Json], ...]
    replayed: bool = False
    cut_off: bool = False


@dataclass(frozen=True)
class Recorded:
    """Record the run's answer. `goes_on` is False for a run that ends at its first call, such
    as a skipped one, so the block passes nothing on and none of n8n's own blocks after it runs."""

    goes_on: bool


@dataclass(frozen=True)
class Waiting:
    """Ask for a yes waits in n8n for this request of ours."""

    request_id: ApprovalId


@dataclass(frozen=True)
class NothingToChange:
    pass


@dataclass(frozen=True)
class NotAsked:
    """The run holds no more records than the step's number, so the block leaves by Yes with the
    items it has and nobody is asked (ADR 0070, section 5)."""


type AskAnswer = Waiting | NothingToChange | NotAsked

type ChangeStatus = Literal["made", "already_made", "not_made", "unconfirmed", "not_tried"]


@dataclass(frozen=True)
class ChangeResult:
    """One change of the proposal, as Make the approved changes passes it on."""

    change: str
    status: ChangeStatus
    reference: str | None = None
    url: str | None = None
    made_in: RunId | None = None
    """The run that made it first, when that was another run."""
    detail: str | None = None


@dataclass(frozen=True)
class WriteAnswer:
    """`made < of` fails the block with "2 of 3 made", so the error workflow reports the run."""

    made: int
    of: int
    results: tuple[ChangeResult, ...]


@dataclass(frozen=True)
class WouldMake:
    """A test run's first write: the test ends there, passed, having made nothing of the `of`
    changes it would make (spike DG-S2). Kept as the block's answer, so n8n's retries of the
    block get it again."""

    of: int


@dataclass(frozen=True)
class Refused:
    """A call our API will not do. n8n repeats a refused call with retryOnFail, so a repeat
    from the same execution and block gets this same answer and nothing else happens."""

    status: int
    detail: str


@dataclass(frozen=True)
class TryLater:
    detail: str
    shown: bool = False
    """Whether the block shows the detail. It shows only a 4xx answer's words, so a source that
    didn't answer says so there (424), and no outage reads as our platform's fault (#554)."""

    @property
    def status(self) -> int:
        return 424 if self.shown else 503


type CallResult = (
    Recorded | Answer | AskAnswer | WriteAnswer | WouldMake | Told | Refused | TryLater
)


def read_answer(read: SourceRead) -> Answer | Refused | TryLater:
    """What a Read block gets for its source's answer, in a real run and in a simulation alike,
    so the two can't disagree: the items up to READ_LIMIT, a try again, or a refusal in words
    that its stop names the source and the place with (`block_sources.source_stop`)."""
    match read:
        case ReadFailed(detail):
            return TryLater(detail, shown=True)
        case ReadRefused(detail):
            return Refused(422, detail)
        case NotFoundAtSource(source, place):
            return Refused(404, not_found_words(source, place))
        case CutOff(items):
            return Answer(tuple(items[:READ_LIMIT]), cut_off=True)
        case _:
            return Answer(tuple(read[:READ_LIMIT]), cut_off=len(read) > READ_LIMIT)


NOT_OURS = Refused(403, "This workflow is not one our platform runs.")
SELF_TEST_FAILS = Refused(
    409,
    "The daily self-test fails here on purpose, to prove that n8n’s error workflow reports to "
    "the platform. Nothing is wrong.",
)
BY_HAND = Refused(403, "Nobody runs a workflow by hand in the platform’s n8n.")
VERSION_FAILED = Refused(403, VERSION_FAILED_CHECK)
NOT_DEPLOYED_VERSION = Refused(403, VERSION_NOT_DEPLOYED)
"""A version no deploy record counts for, that no deploy is testing either: changed in n8n,
whose system moved since, or a draft whose deploy's test is over. Its grade may be can_run."""
UNKNOWN_PUBLISHER = Refused(403, UNKNOWN_PUBLISHER_WORDS)
DELETED_BEFORE = Refused(403, DELETED_BEFORE_WORDS)
"""A run of a deleted workflow never asks and never writes, whatever n8n still does (D7)."""
NOT_ON = Refused(409, "This workflow is not on, so its schedule does not run it.")
START_UNKNOWN = Refused(403, "This start is not one our platform made.")
START_USED = Refused(403, "This start was already used.")
TEST_START_NOT_BY_HAND = Refused(403, "This test start isn’t from a check.")
"""A test start item in an execution that isn't a run by hand, where pins don't hold."""
NOT_BOUND_YET = TryLater("Our platform is still starting this check.")
START_OTHER_WORKFLOW = Refused(403, "This start was made for another workflow.")
START_EXPIRED = Refused(403, "This start has expired.")
START_TOO_LATE = Refused(409, "The run this start was made for is no longer waiting to start.")
UNKNOWN_START = Refused(403, "This execution did not start from a trigger our platform knows.")
NO_EXECUTION = TryLater("n8n has no record of this execution yet.")
ANOTHER_EXECUTION = Refused(409, "Another execution of this run is live.")
CHANGED_CALL = Refused(409, "This block already called with other content in this execution.")
BUSY = TryLater("Our platform is still answering this block.")
STILL_CHECKING = TryLater("Our platform is still checking that this workflow’s writes fit.")
"""A first call whose execution would run under a deploy record the live check didn't ask about
before the call took its transaction, as when the record changed meanwhile. The call is asked
again, and checks again first (ADR 0067, section 5)."""
TEST_RUN_STOPS = Refused(409, TEST_PASSED)
"""A test run ends at Ask for a yes, with no exit taken (ENGINE-PLAN 2.3.3)."""
NO_YES = Refused(403, "No approval for this run.")
"""A write that its deploy record asks an Approver for on every path, or whose proposal has a
request, with no approved request (ADR 0061, section 4)."""
TEST_RUN_WRITES_NOTHING = Refused(403, "A check never writes.")
NOT_THE_RUNNING_BLOCK = Refused(
    403, "This block isn’t the one n8n is running, so our platform doesn’t answer it."
)
"""A write with no Ask is let through by its block's name, and makes what the blocks feeding it
proposed, so for those calls the name must be the block n8n's own record of the execution says
it runs now (DG7, the lead's security review)."""
NAMED_BY_N8N: Final[frozenset[NodeKind]] = frozenset({"propose", "agent", "ask"})
"""The calls that may add changes to a run's proposal, whose block n8n must name, and the ask,
whose name picks its step in the deploy record, and so its count of Approvers (DG-ASK)."""
STEP_NOT_IN_RECORD = Refused(
    403,
    "This block isn’t an Ask an Approver step of the version that was deployed, so the run stops "
    "and nobody is asked.",
)
STEPS_NOT_READ = TryLater("Our platform is still reading this version’s approval steps.")


def step_of(version: RanVersion, block: str) -> AskStep | Refused | TryLater | None:
    """The Ask an Approver step as the record of the version that runs names it, or as its
    deploy's record will name it, for a test run of a version on its way to live. The block's
    name is the one n8n's own record says runs (NAMED_BY_N8N). A step the record doesn't name has
    no count the platform trusts, so the run stops there: it never asks one Approver in its
    place, and never leaves by Nothing to change. None for a version with no record at all, one
    tried beside the version in use, which runs only as a test run, so the test stops at the
    step (the Fable review of DG-ASK, minor 4)."""
    record = version.deployed or version.trial
    if record is None:
        return None
    if record.asks is None:
        return STEPS_NOT_READ
    return record.asks.get(block, STEP_NOT_IN_RECORD)


DENIED: Mapping[DenyReason, str] = {
    DenyReason.RUN_MISMATCH: "This run’s records do not match its request.",
    DenyReason.NOT_APPROVED: NO_YES.detail,
    DenyReason.INVALID_DECISIONS: "The decisions on this run’s request break the approval rules.",
    DenyReason.DIGEST_MISMATCH: "These are not the changes the Approvers approved.",
    DenyReason.UNREGISTERED_ACTION: "A change is not one our platform can make.",
    DenyReason.TARGET_CHANGED: JIRA_SITE_CHANGED,
    DenyReason.EXPIRED: "The request expired before it was approved.",
    DenyReason.TEST_RUN: TEST_RUN_WRITES_NOTHING.detail,
    DenyReason.NOT_DEPLOYED: "This version was never deployed to live, so it writes nothing.",
    DenyReason.OVER_ITS_NUMBER: "This run holds more records than its Ask an Approver step lets "
    "through, so an Approver must approve them.",
    DenyReason.NOT_WHAT_WAS_COUNTED: "These are not the changes our platform counted at the Ask "
    "an Approver step.",
}


def denied_words(reason: DenyReason, proof: Proof) -> str:
    """What the safety checker's refusal says on the block, and in the run's failure. A run its
    count let go on had no Approver to name."""
    if reason is DenyReason.TARGET_CHANGED and isinstance(proof, ByCount):
        return JIRA_SITE_CHANGED_UNASKED
    return DENIED[reason]


NOT_OUR_ERROR_WORKFLOW = Refused(403, "Only our error workflow may report a failure.")
NOT_FAILED = Refused(409, "n8n does not say this execution failed.")
NOT_A_WATCHLIST_RUN = Refused(409, "Only the Software watchlist reads and checks the watchlist.")
NO_TEAMS = Refused(409, "Teams isn’t connected, so no notice was sent.")


def run_stopped(why: str) -> Refused:
    return Refused(409, f"This run has stopped: {why}")


def unknown(what: str, value: str) -> Refused:
    return Refused(422, f"Our platform does not know the {what} “{value}”.")


@dataclass(frozen=True)
class IssuedStart:
    nonce: str
    run_id: RunId
    kind: StartKind
    workflow_id: str
    expires_at: datetime
    used_by: N8nExecutionId | None


def start_signature(
    secret: str, workflow_id: str, webhook_id: str, nonce: str, kind: StartKind, expires: int
) -> str:
    """The X-Wab-Signature the Start from the Portal block checks: HMAC-SHA256 with
    WAB_START_SECRET over its own workflow id and webhook id, the nonce, the kind and the expiry
    in Unix seconds, one per line."""
    message = "\n".join((workflow_id, webhook_id, nonce, kind, str(expires)))
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def check_start(
    start: IssuedStart | None, workflow_id: str, started_at: datetime
) -> IssuedStart | Refused:
    """A start item is only as good as our own record of it. The block's check is a first
    filter that n8n forgets on a restart, and a test run's item never passes the block. It came
    in time when n8n started its execution by the start's expiry, however late the platform
    links it, as after an outage."""
    if start is None:
        return START_UNKNOWN
    if start.used_by is not None:
        return START_USED
    if start.workflow_id != workflow_id:
        return START_OTHER_WORKFLOW
    if started_at > start.expires_at:
        return START_EXPIRED
    return start


def bound_test(facts: ExecutionFacts, start: IssuedStart | None, now: datetime) -> RunId | None:
    """The test run a first call may count a version no record makes deployed for (ADR 0061,
    amended 6 Dec 2026): only a run by hand that is no retry of another execution, whose start
    item is a test start our API issued for this workflow and no execution used. n8n's retry
    copies its original's start item and runs blocks with pinned output for real, so it never
    counts one."""
    if facts.retry_of is not None or facts.mode != "manual":
        return None
    if start is None or start.kind != "test":
        return None
    checked = check_start(start, facts.workflow_id, facts.started_at or now)
    return checked.run_id if isinstance(checked, IssuedStart) else None


def counted_for(version: RanVersion | None, test: bool) -> RanVersion | None:
    """The version as the version check counts it for a start. One that isn't deployed, which
    runs only as its deploy's test run, is none of ours for any start but a test run."""
    return None if version is not None and version.deployed is None and not test else version


def version_problem(version: RanVersion | None) -> Refused | None:
    """A version that isn't ours to run, as `counted_for` reads it, isn't deployed. One the sweep
    has not graded yet, or graded with a stop, counts as failed: only a version that can run runs
    (ADR 0061, section 5). A risk note never stops it. A version published by someone we can't
    match stops every run of it, however it started (D5)."""
    if version is None:
        return NOT_DEPLOYED_VERSION
    if version.grade != "can_run":
        return VERSION_FAILED
    if version.unknown:
        return UNKNOWN_PUBLISHER
    return None


@dataclass(frozen=True)
class NewRun:
    started_by: UserId
    trigger: Trigger
    joined: tuple[UserId, ...] = ()
    """Whose work it also is: the version's publishers."""


@dataclass(frozen=True)
class ByStart:
    start: IssuedStart
    joined: tuple[UserId, ...] = ()
    """The version's publishers, whose work every run of it is (ADR 0026)."""


@dataclass(frozen=True)
class ByRetry:
    run_id: RunId


@dataclass(frozen=True)
class StopStart:
    """A start our API issued, for a version that may not run: its pending run stops."""

    start: IssuedStart
    why: Refused


type Link = NewRun | ByStart | ByRetry | StopStart | Refused


def decide_link(
    facts: ExecutionFacts,
    retried_run: RunId | None,
    start: IssuedStart | None,
    version: RanVersion | None,
    now: datetime,
    on: bool = True,
) -> Link:
    """Which run an execution belongs to, in 2.3's order. A retry copies its original's start
    item, so its used nonce is expected there. A start item that does not check out is refused,
    never taken as a trigger's run. Run now and our Start from the Portal arrive as webhook, so
    a webhook with no start item is refused: only the Schedule Trigger, trigger, makes a run
    credited to the publisher."""
    version = counted_for(version, bound_test(facts, start, now) is not None)
    problem = version_problem(version)
    joined = () if version is None else version.parties
    if facts.retry_of is not None and retried_run is not None:
        return problem or ByRetry(retried_run)
    if facts.start_nonce is not None:
        if start is not None and start.kind == "test" and facts.mode != "manual":
            return TEST_START_NOT_BY_HAND
        match check_start(start, facts.workflow_id, facts.started_at or now):
            case Refused() as refused:
                return refused
            case IssuedStart() as checked:
                if problem is not None:
                    return StopStart(checked, problem)
                return ByStart(checked, joined)
    if facts.mode == "manual":
        return BY_HAND
    if facts.mode == "trigger":
        if not on:
            return NOT_ON
        if problem is not None:
            return problem
        assert version is not None
        publisher = version.publisher
        if publisher is None or publisher.person is None:
            return UNKNOWN_PUBLISHER
        return NewRun(publisher.person, "schedule", _besides(publisher.person, joined))
    return UNKNOWN_START


@dataclass(frozen=True)
class FromTheStop:
    """n8n's own retry carries the run on at the block that stopped, one of ours that calls the
    platform. Its call is the retry's first, so it checks the version again before any block
    after it runs (2.3.10)."""

    changed: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which any execution of the run ran
    before it stopped. n8n's retry keeps the newest's as they ran. None when nobody can tell."""
    at_our_write: bool = False
    """The block is Make the approved changes, whose write finds what an earlier try made
    instead of making it again."""
    earlier: tuple[str, ...] | None = ()
    """Those an earlier execution of the run ran and the newest didn't, so n8n's retry of the
    newest may run them again. None when nobody can tell what an earlier one ran."""


@dataclass(frozen=True)
class FromTheTrigger:
    """The run starts again from its trigger, so its first call checks it before any of n8n's own
    blocks runs. n8n's retry keeps every block before the stop as it ran, Record the run too, so
    a stop at one of n8n's own blocks would run on with nothing checked."""

    changed: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which any execution of the run ran
    before it stopped. None when nobody can tell."""
    stopped_at: str | None = None
    """The block n8n's own retry would pick up at, from n8n's record. None when it doesn't say."""
    earlier: tuple[str, ...] | None = ()
    """Those an earlier execution of the run ran and the newest didn't, so n8n's retry of the
    newest may run them again. None when nobody can tell what an earlier one ran."""
    again: tuple[str, ...] | None = ()
    """Those a start again runs again that could change or send something. It runs the version in
    use, so only those of `changed` that version still has, and a Tell of it that would post
    again. None when nobody can tell."""

    def runs_again_in_n8n(self) -> tuple[str, ...] | None:
        """Those of `changed` that n8n's own retry runs again: the block it picks up at. None
        when nobody can tell which, since n8n's record doesn't say where it picks up or what
        ran."""
        if self.changed is None or (self.stopped_at is None and self.changed):
            return None
        return tuple(name for name in self.changed if name == self.stopped_at)


type RetryFrom = FromTheStop | FromTheTrigger

RETRY_DELETED = "This workflow was deleted, so the run can’t be retried."
RETRY_NOT_ON = "This workflow is not on, so the run can’t be retried."
RETRY_UNKNOWN_PUBLISHER = (
    "Someone we don’t know published this version, so the run can’t be retried."
)
RETRY_VERSION_FAILED = "This version failed the check, so the run can’t be retried."
RETRY_NOT_DEPLOYED = "This version isn’t live, so the run can’t be retried."
RETRY_UNREAD = "n8n can’t be read just now, so the run can’t be retried yet. Try again in a minute."
RETRY_NOTHING_TO_CARRY_ON = (
    "n8n has no failed step in this run to carry on from, so the run can’t be retried. "
    f"{WRITE_STOP_ADVICE}"
)
"""Why a run at its write step, which only n8n's own retry may carry on, can't be: n8n retries only
an execution that stopped, and this one finished or is gone, or was cancelled or crashed with no
step saved for n8n's retry to carry on at."""
RETRY_STILL_RUNNING = (
    "This run is still running in n8n, so it can’t be retried yet. Try again once it ends."
)
"""A retry would run beside an execution whose blocks may still change or send something. The
words send nobody to n8n: n8n's own Retry passes an Ask an Approver with nobody deciding."""
RETRY_WAITS_WITHOUT_LIMIT = (
    "This run is still waiting in n8n for an answer, with no time limit, so it can’t be retried."
)
"""n8n waits in the run's execution for an answer nobody sends a stopped run, so it never ends
and waiting for it is no next step. The words offer Report and send nobody to n8n."""
RETRY_PAST_A_WAIT = (
    "The run stopped while it waited for an answer, and n8n’s retry would go on without one, so "
    f"the run can’t be retried. {WRITE_STOP_ADVICE}"
)
"""n8n's own retry of an execution stopped while a block waited leaves that block by its first
exit, without running the block's code (n8n 2.42.6, spikes 4 Dec 2026). For our Ask an Approver
that is No answer, and the platform is never asked, so the run would report that nobody answered
and its No answer branch would run with nobody deciding. Only a run that can't start again from
its trigger meets it."""
RETRY_UNCOUNTED = (
    "Nobody was asked about this run’s changes, and a retry could make some of them again without "
    "counting them, so the run can’t be retried. Check what it already changed before you start a "
    "new run, which may make the same changes again."
)
"""n8n's own retry starts after the Ask an Approver step that let the run go on at its number, so
the step isn't called and what a block makes again is never counted (ADR 0070, section 5)."""


def retry_refusal(
    own: OwnWorkflow | NothingToRun | None, version: RanVersion | None, ran: bool, test: bool
) -> str | None:
    """Why a failed run may not carry on now: the checks a run's first call makes, made before n8n
    is asked for anything. Its workflow deleted, not on, or the version that ran graded failed or
    published by someone we don't know. `ran` is False for a run n8n never ran, whose new start's
    first call checks its version. A test run stops at the yes and writes nothing, so it carries
    on whether or not the workflow is on, as it started (ADR 0044)."""
    match own:
        case None:
            return RETRY_DELETED
        case NothingToRun(why=why):
            return why
        case OwnWorkflow(on=False) if not test:
            return RETRY_NOT_ON
        case _:
            pass
    match version_problem(counted_for(version, test)) if ran else None:
        case None:
            return None
        case problem if problem == UNKNOWN_PUBLISHER:
            return RETRY_UNKNOWN_PUBLISHER
        case problem if problem == NOT_DEPLOYED_VERSION:
            return RETRY_NOT_DEPLOYED
        case _:
            return RETRY_VERSION_FAILED


def unless_uncounted(
    state: RunState | None, found: RetryFrom | CannotRetry
) -> RetryFrom | CannotRetry:
    """Refuses n8n's own retry of a run its count let go on where a block that stopped could make
    its changes again. A run that starts again from its trigger calls the step, which counts. A
    refusal of such a run names no approval, since nobody was asked."""
    match state, found:
        case Failed(resume=ResumeAct(proof=ByCount())), CannotRetry(why=why):
            return replace(found, why=why.replace(WRITE_STOP_ADVICE, WRITE_STOP_ADVICE_UNASKED))
        case Failed(resume=ResumeAct(proof=ByCount())), FromTheTrigger() as carried if (
            carried.runs_again_in_n8n() != ()
        ):
            return CannotRetry(RETRY_UNCOUNTED, ran=carried.changed)
        case _:
            return found


def _besides(person: UserId, joined: tuple[UserId, ...]) -> tuple[UserId, ...]:
    return tuple(other for other in joined if other != person)


def rejoin(
    state: RunState, execution: N8nExecutionId, mode: str, now: datetime
) -> Moved[Working] | Moved[Acting] | Refused:
    """A retry of one of the run's executions carries the run on. A stop that cannot be retried
    stays stopped, so a retry never skips the check that stopped it. A retry after a part-done
    write carries the same approved proposal, and makes only what is still to make."""
    match state:
        case Pending() as pending:
            return pending.link(execution, mode, now)
        case Working(attempt=attempt):
            working = working_on(state.run_id, execution, attempt + 1, now)
            return Moved(working, (execution_linked(execution, mode),))
        case Failed(failure=failure, resume=ResumeWork(attempt)) if failure.retryable:
            working = working_on(state.run_id, execution, attempt, now)
            return Moved(working, (execution_linked(execution, mode),))
        case Failed(failure=failure, resume=ResumeAct() as act) if failure.retryable:
            acting = Acting(
                state.run_id,
                act.proposal_id,
                act.proof,
                act.attempt,
                execution,
                deadline(Acting, now),
                act.unread,
            )
            return Moved(acting, (execution_linked(execution, mode),))
        case Failed(failure=failure):
            return run_stopped(f"{sentence(failure.message)} It cannot be retried.")
        case _:
            return Refused(409, f"This run cannot take a retry while it is {state_name(state)}.")


MESSAGE_LIMIT = 500


@dataclass(frozen=True)
class FailedExecution:
    """An execution that ended other than at its end, in an error, cancelled or crashed, as Report
    a failure sends it or the sweep reads it from n8n (ENGINE-PLAN 2.8)."""

    execution_id: N8nExecutionId
    facts: ExecutionFacts
    """What it ran, from the same record: n8n no longer reads a failed execution as running."""
    node: str | None
    message: str | None
    block: Mapping[str, Any] | None = None
    """The block n8n's own retry picks up at, as the execution ran it, when n8n's record holds
    it: the block whose error ended the execution, or else the first of the blocks still to run
    in the progress n8n saved (n8n 2.42.6, spike 4 Dec 2026)."""
    changed: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which the execution ran. None when
    n8n's record holds no workflow for it, so nobody can tell."""
    waited: bool = False
    """`block` was waiting when the execution stopped. n8n's own retry then passes it by its first
    exit without running it, for our Ask an Approver No answer, with nobody deciding."""
    end: Literal["error", "canceled", "crashed"] = "error"
    """How n8n says the execution ended. One cancelled or crashed holds no error of its own."""
    own_error: OwnError | None = None
    """Where n8n says `block` stopped on its own error, in its code or in one of its settings,
    when it did (`own_error`)."""
    may_have_read: bool = False
    """Whether one of n8n's own blocks may have read something before the stop. Our own blocks'
    reads are in the platform's record of their calls."""
    refused_keys: tuple[str, ...] = ()
    """The ids of the keys in n8n on `block`, when the system it called refused its key."""


@dataclass(frozen=True)
class Finished:
    """n8n ran the execution to its end."""

    execution_id: N8nExecutionId
    changed: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which the execution ran, as for a
    failure. None when n8n's record holds no workflow for it, so nobody can tell."""
    missing: tuple[MissingField, ...] = ()
    """The fields its blocks named that their data didn't have."""


@dataclass(frozen=True)
class StillRunning:
    """n8n still runs the execution, or waits in it."""

    waits_without_limit: bool = False
    """n8n waits in it with no time limit, as our Ask an Approver waits, so it never ends by
    itself."""


type Ended = Finished | FailedExecution


@dataclass(frozen=True)
class StartedExecution:
    """The execution n8n started for one of our starts, found in n8n's own record by the nonce in
    its Start from the Portal item. A workflow whose start leads to no block of ours makes no
    first call, so this is how its run learns its execution."""

    execution_id: N8nExecutionId
    facts: ExecutionFacts


@dataclass(frozen=True)
class PlatformWorkflow:
    """One of the platform's own n8n workflows, as the last bootstrap that was ready recorded
    it."""

    id: str
    project: str | None
    """The project n8n held it in then. None for a record made before projects were kept."""


class N8nSwitch(Protocol):
    """Takes a workflow off in n8n, so none of its triggers runs it."""

    async def go_off(self, workflow_id: str) -> None: ...


class N8nFailures(Protocol):
    """n8n's record of how executions ended. A report is checked against it, and the sweep reads
    it for any end no call or report brought: a failure in a workflow held in a member's project
    or in a run by hand, which reaches no error workflow (P7 Q13 and Q22), and a run that ended
    without asking for a yes."""

    async def platform_workflows(self) -> Mapping[str, PlatformWorkflow]:
        """The platform's own workflows by name, from our records only: the error workflow, the
        only one whose executions may report, and the daily self-test."""
        ...

    async def in_place(self, workflow: PlatformWorkflow) -> bool | TryLater:
        """Whether n8n still holds it in the project bootstrap recorded, so a workflow a member
        made or was handed is never it. TryLater while n8n cannot be read."""
        ...

    async def ended(self, execution_id: N8nExecutionId) -> Ended | None:
        """How the execution ended, from n8n's own record. None while it runs or waits, or when
        n8n cannot be read."""
        ...

    async def started_by(
        self, workflow_id: str, nonce: str, since: datetime
    ) -> StartedExecution | TryLater | None:
        """The execution of the workflow that n8n started, at `since` or later by its own clock,
        from the start with this nonce, ended or not, from n8n's own record. None while n8n holds
        none. TryLater when n8n cannot be read."""
        ...

    async def stop(self, execution_id: N8nExecutionId) -> bool | TryLater:
        """Stops an execution n8n still runs or holds waiting: True. False for one that ended or
        n8n no longer holds, which is left as it is. TryLater when n8n could not be asked."""
        ...

    async def failure(
        self, execution_id: N8nExecutionId
    ) -> FailedExecution | StillRunning | TryLater | None:
        """The node that failed and its error text, from the execution's data, for an execution
        that ended other than at its end. StillRunning while n8n runs it or waits in it. None
        when n8n ran it to its end or no longer has it. TryLater while n8n cannot be read, so the
        block sends the report again: no sweep finds a failure no block linked."""
        ...


def failure_words(
    failed: FailedExecution, read_anything: bool, key_refused: str | None = None
) -> str:
    """A source that gave no usable answer is named with the block and the likely cause (ADR
    0056). One of our blocks that stopped on its own error stops in our platform's words, which
    it shows in n8n (W16c). Any other failure is the block and n8n's own words, with anything shaped
    like a key hidden, since n8n quotes values the run read. `key_refused` says why a sign-in was
    refused, as the platform found by trying it, and takes the place of n8n's words, which say it
    expired whatever the cause (ADR 0071, section 7)."""
    stop = source_stop(failed.node, failed.block, failed.message)
    if key_refused is not None and failed.node:
        words = our_block_words(failed.node, key_refused)
    elif stop is not None:
        words = stop_words(stop)
    elif failed.node and failed.message and speaks_for_us(failed):
        words = our_block_words(failed.node, one_line(failed.message, MESSAGE_LIMIT))
    else:
        node = f"“{failed.node}”" if failed.node else "A block"
        said = one_line(keys_hidden(failed.message or "n8n gave no reason"), MESSAGE_LIMIT)
        words = f"{node} failed in n8n: {sentence(said)}"
    return words if read_anything else f"{NOTHING_READ_YET} {words}"


def speaks_for_us(failed: FailedExecution) -> bool:
    """Whether the block's error is in our platform's words: one of our blocks, which throw only
    our API's answer or the node pack's own words, ending the execution on an error of its own
    that n8n found in none of its settings."""
    block = failed.block
    ours = block is not None and str(block.get("type")).startswith(OURS)
    return ours and failed.end == "error" and failed.own_error is None


def block_failure(
    failed: FailedExecution,
    read_anything: bool,
    refused_read: bool,
    key_refused: str | None = None,
) -> Failure:
    """How a failed block fails its run. A place its source doesn't have, or a read our platform
    refused (`refused_read`, as when the source refused the query), stops a retry the same way,
    so that run can't be retried, and every screen reads it from this one fact. Whether the
    cause is inside the workflow is n8n's account of the block's own error, apart from that: a
    block whose code or setting broke may still be retried."""
    stop = source_stop(failed.node, failed.block, failed.message) if key_refused is None else None
    retryable = not refused_read and (stop is None or stop.delay != "not_found")
    words = failure_words(failed, read_anything, key_refused)
    own = failed.own_error if stop is None and key_refused is None else None
    return Failure(FailureReason.WORKFLOW_NODE_ERROR, words, retryable, failed.node, own)


def missing_failure(missing: MissingField, changed: tuple[str, ...] | None) -> Failure:
    """How a field that isn't there fails its run, with the run's blocks that could change or send
    something. The data is the same on a retry, so the run can't be retried."""
    words = missing_field_words(missing.block, missing.field, missing.source)
    said = words if changed == () else f"{words} {may_have_changed(changed)}"
    return Failure(FailureReason.WORKFLOW_NODE_ERROR, said, False, missing.block)


def fail_by_report(
    state: RunState, execution: N8nExecutionId, failure: Failure, writing: bool
) -> Moved[Failed] | None:
    """A failed execution fails the run only while it carries the run. A run that has ended
    stays as it ended, so a test run that passed up to the yes is not failed by its stop at the
    gate. A run that moved on, to another execution or to an attempt nobody carries yet, is not
    failed by an earlier attempt's execution. An execution linked in the same call carries the
    run, so a run that stopped before reading is still failed. While the run's changes are being
    made, the write's own outcome decides, so the run never reads failed and retryable then."""
    match state:
        case Acting() if writing:
            return None
        case Pending() | Working() | Proposed() | Acting() if holder_of(state) == execution:
            return state.fail(failure)
        case _:
            return None


WRITE_TARGETS: Mapping[InputKind, str] = {
    rule.target_input: rule.connector
    for rule in TOOL_RULES
    if rule.kind == "write" and rule.target_input is not None and rule.connector is not None
}
"""An agent input of one of these kinds names where a write lands, such as a jira_project for
Jira, so its value must be a place the Portal allows for that connector."""


class NodeCatalog:
    """The one list of what a block may name: the editor's options, and the check at run time
    that refuses anything else (ENGINE-PLAN 2.2). A Read's place is the exception: the editor
    offers what its source lists, and the source's key decides what a run reads (DG13)."""

    def __init__(
        self, facts: WorkflowFacts, sources: SourceReads, writes: Sequence[WriteEntry]
    ) -> None:
        self._facts = facts
        self._sources = sources
        self._writes = {entry.id: entry for entry in writes}

    async def options(self, kind: OptionKind, of: Mapping[str, str]) -> list[NodeOption]:
        match kind:
            case "places":
                if "action" in of:
                    entry = self._writes.get(of["action"])
                    return [] if entry is None else list(entry.places)
                source = of.get("source", "")
                listed = list(await self._sources.places(source))
                if source == GITHUB_RELEASES and await self._in_watchlist(of):
                    return [WATCHLIST_PLACE, *listed]
                return listed
            case "agents":
                listed = list(await self._facts.agents())
                return [WATCHLIST_CHECKER, *listed] if await self._in_watchlist(of) else listed
            case "agent_inputs":
                inputs = await self._facts.agent_inputs(of.get("agent", ""))
                return [NodeOption(item.name, item.name) for item in inputs]
            case "write_actions":
                return [NodeOption(entry.id, entry.name) for entry in self._writes.values()]

    async def editor_lists(self) -> list[EditorList]:
        """The answer to each query n8n's editor can ask of our blocks, for an editor that is no
        workflow's in particular: the sandbox editor's, which the simulation gateway answers
        (DG12). So the watchlist's own place and checker are left out."""
        asked: list[tuple[OptionKind, dict[str, str]]] = [
            *(("places", {"source": source}) for source in READ_SOURCES),
            *(("places", {"action": action}) for action in self._writes),
            ("agents", {}),
            *(("agent_inputs", {"agent": a.id}) for a in await self._facts.agents()),
            ("write_actions", {}),
        ]
        return [EditorList(kind, of, tuple(await self.options(kind, of))) for kind, of in asked]

    async def _in_watchlist(self, of: Mapping[str, str]) -> bool:
        """The editor offers the watchlist's own blocks only in the watchlist's own workflow. A
        block anywhere else would be refused at run time."""
        workflow = of.get("workflow")
        return workflow is not None and await self._facts.watchlist(workflow)

    async def unknown_in(self, work: Work) -> Refused | None:
        """A Read names any place, since its source's key decides what it reaches (ADR 0061,
        section 4). The watchlist's checker is the platform's own and always known here, and a
        run of any other workflow refuses it and the watchlist's place when the block asks
        (NOT_A_WATCHLIST_RUN)."""
        match work:
            case ReadCall(source):
                if source not in READ_SOURCES:
                    return unknown("source", source)
            case AgentCall(agent, inputs) if agent == WATCHLIST_CHECKER.id:
                if inputs:
                    return unknown("input", next(iter(inputs)))
            case AgentCall(agent, inputs):
                if not await self._listed(self._facts.agents(), agent):
                    return unknown("agent", agent)
                inputs_of = await self._facts.agent_inputs(agent)
                kinds: dict[str, InputKind] = {item.name: item.kind for item in inputs_of}
                for name, value in inputs.items():
                    if name not in kinds:
                        return unknown("input", name)
                    connector = WRITE_TARGETS.get(kinds[name])
                    if connector is not None and value not in self._places_for(connector):
                        return unknown("place", value)
            case ProposeCall(action, place):
                entry = self._writes.get(action)
                if entry is None:
                    return unknown("change", action)
                if place not in {option.id for option in entry.places}:
                    return unknown("place", place)
            case RecordCall() | AskCall() | WriteCall() | TellCall():
                pass
        return None

    def _places_for(self, connector: str) -> set[str]:
        return {
            place.id
            for entry in self._writes.values()
            if entry.connector == connector
            for place in entry.places
        }

    def write(self, action: str) -> WriteEntry:
        return self._writes[action]

    @staticmethod
    async def _listed(listing: Awaitable[Sequence[NodeOption]], wanted: str) -> bool:
        return wanted in {option.id for option in await listing}


@dataclass(frozen=True)
class TheRequest:
    """Our records of the run's request, which the write reads and never n8n's."""

    request: ApprovalRequest
    decisions: tuple[Decision, ...]
    waiting: N8nExecutionId | None
    """The execution n8n holds the wait in, when n8n holds it."""

    def woke(self, execution: N8nExecutionId) -> bool:
        """This is the execution our records would wake with a yes."""
        approved = isinstance(approval_status(self.request, self.decisions), Approved)
        return approved and self.waiting == execution


@dataclass(frozen=True)
class Carry:
    """The run may make its approved changes now, from this execution."""

    acting: Acting
    took_yes: Moved[Acting] | None
    """How the run takes the yes here, when our record of n8n taking it is missing."""


@dataclass(frozen=True)
class StopRun:
    """A write with no yes in a run that never asked: the run stops (ENGINE-PLAN 2.3.11)."""

    refused: Refused
    moved: Moved[Failed]


@dataclass(frozen=True)
class Answered:
    answer: WriteAnswer


@dataclass(frozen=True)
class EndTest:
    """A test run reached its first write: it ends there, passed, and says what it would make."""

    working: Working


@dataclass(frozen=True)
class ActAsDeployed:
    """A write the deploy record doesn't ask an Approver for: the run makes its proposal now and
    makes it under the deploy, in the name of whoever deployed the version, from what `makes`,
    the blocks the record lets it make, proposed, and nothing else."""

    working: Working
    by: UserId
    makes: frozenset[str]


@dataclass(frozen=True)
class WritingAs:
    """Who calls Make the approved changes, beside the run's state: whether the run is a test,
    which never writes, and the record of the version it runs, as its first call found it."""

    block: str
    test: bool
    deployed: Deployed | None

    @property
    def unasked(self) -> bool:
        """The record says some path reaches this block with no Ask an Approver step. A block
        the record doesn't name counts as asked."""
        return self.deployed is not None and self.block in self.deployed.unasked

    @property
    def makes(self) -> frozenset[str]:
        """The blocks whose proposals this write may make with no request."""
        return (
            frozenset()
            if self.deployed is None
            else self.deployed.unasked.get(self.block, frozenset())
        )


type WriteAdmission = Carry | StopRun | Answered | EndTest | ActAsDeployed | Refused


def carries_on(
    state: RunState, execution: N8nExecutionId, held: TheRequest | None, now: datetime
) -> Moved[Working] | None:
    """A call from the execution that waits for an approved request to carry on means n8n took
    the yes, even when our record of the wake is missing: the run works again in it (DG-ASK). A
    lost run takes it only until its request would have expired, as a write does."""
    if held is None or not held.woke(execution):
        return None
    match state:
        case AwaitingApproval(on_yes="carry_on") as waiting:
            return waiting.carry_on(execution, now)
        case Lost(on_yes="carry_on") as lost if (
            held.request.expires_at is None or now <= held.request.expires_at
        ):
            return lost.carry_on(execution, now)
        case _:
            return None


def admit_write(
    state: RunState,
    execution: N8nExecutionId,
    held: TheRequest | None,
    now: datetime,
    writing: WritingAs,
) -> WriteAdmission:
    """What a call to make the approved changes may do in this state of its run.

    Only the run's own execution writes: the one the run acts in, or the one our records wait to
    wake with a yes. The second is how a lost wake heals. n8n took the yes, but our record of it
    was lost, or the wake met a 409 and marked the run lost. It holds for a lost run only until
    its request would have expired, because after that a person may already have redone the
    work. Every write still passes check() against the same records.

    A run still working when it reaches the write never asked. A test run ends there, passed. A
    write the deploy record doesn't ask an Approver for makes its proposal now, under the deploy
    (ADR 0061). Any other stops the run: it needed a yes it never asked for.
    """
    match state:
        case Acting(claimant=claimant) as acting if claimant == execution:
            return Carry(acting, None)
        case Acting():
            return ANOTHER_EXECUTION
        case AwaitingApproval(on_yes="act") as waiting if held is not None and held.woke(execution):
            took = waiting.woken(execution, now)
            return Carry(took.state, took)
        case Lost(on_yes="act") as lost if (
            held is not None
            and held.woke(execution)
            and (held.request.expires_at is None or now <= held.request.expires_at)
        ):
            took = lost.taken(execution, now)
            return Carry(took.state, took)
        case Working() as working if working.execution != execution:
            return ANOTHER_EXECUTION
        case Working() as working if writing.test:
            return EndTest(working)
        case Working() as working if writing.unasked and writing.deployed is not None:
            return ActAsDeployed(working, writing.deployed.by, writing.makes)
        case Working() as working:
            failure = Failure(FailureReason.SAFETY_DENIED, NO_YES.detail, retryable=False)
            return StopRun(NO_YES, working.fail(failure))
        case Succeeded(outcome=Outcome.TEST_PASSED):
            return TEST_RUN_WRITES_NOTHING
        case Succeeded(written=written):
            results = tuple(
                ChangeResult(f"{w.operation} on {w.connector}", "made", w.external_reference, w.url)
                for w in written
            )
            return Answered(WriteAnswer(len(results), len(results), results))
        case Failed(failure=failure):
            return run_stopped(failure.message)
        case Rejected():
            return Refused(403, "An Approver said no. Nothing was written.")
        case Expired():
            return Refused(403, NO_ANSWER)
        case Lost():
            return run_stopped("n8n lost it after the approval, and nothing was written.")
        case AwaitingApproval() | Pending() | Proposed() | Skipped():
            return NO_YES


def _change(result: ActionResult) -> ChangeResult:
    match result:
        case Made(action, done):
            return ChangeResult(describe(action).line, "made", done.external_reference, done.url)
        case MadeBefore(action, reference, url, run_id):
            detail = f"Already made in run {run_id}."
            return ChangeResult(
                describe(action).line, "already_made", reference, url, run_id, detail
            )
        case NotMade(action, why, unconfirmed):
            status: ChangeStatus = "unconfirmed" if unconfirmed else "not_made"
            if why == NOT_TRIED:
                status = "not_tried"
            return ChangeResult(describe(action).line, status, detail=why)


def write_answer(carried: Carried) -> WriteAnswer:
    return WriteAnswer(
        carried.made, len(carried.results), tuple(_change(r) for r in carried.results)
    )


def after_write(acting: Acting, carried: Carried) -> Moved[Succeeded] | Moved[Failed]:
    """The run once the gateway is done. A part-done write fails the run, retryable when the
    failure was, and says how many were made. What this try made is logged either way."""
    if carried.failure is None:
        return acting.made(carried.written, carried.fresh)
    of = len(carried.results)
    message = carried.failure.message
    if carried.failure.reason != FailureReason.WRITE_UNCONFIRMED:
        message = f"{carried.made} of {of} made. {sentence(message)}"
    failed = acting.fail(replace(carried.failure, message=message))
    return failed.preceded_by(*(write_done(w) for w in carried.fresh))
