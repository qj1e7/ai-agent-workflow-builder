"""The safety checker (ADR 0061, section 5): what a version of an n8n workflow can't run with, and
what looks risky in it.

Each finding is a stop or a risk note, as its rule's row in FLAG_RULES says. A stop guards the
platform, or names what can't run as written, and limits nothing a workflow may do. Fixed for you
is a stop that code puts right whenever it lays a version out. A note never stops building,
deploying or running: the Approver reads it on Deploy to live's page. A version with a stop grades
`cant_run`, and every other `can_run`. Grading `can_run` never makes a version deployed: only a
deploy record does (DEPLOY-GATE-PLAN, "Hold one meaning of deployed version").

n8n's own blocks never call our API, so n8n runs them whatever the platform says. Our first call
checks the version before anything after it runs, so a stop that `runs_anyway` is one n8n would run
past that call or before it, or with a key it shouldn't use. The key sweep, Turn on, a test run's
start and the legacy drain keep a version with one of those off (`platform_stops`).

Pure. A document is the n8n workflow JSON as the public API takes it.
"""

import hashlib
import ipaddress
import json
import re
import unicodedata
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

from platform_api.key_shapes import KEY_SHAPE, all_texts
from platform_api.orchestration import n8n_blocks, n8n_schedule, node_classes, pack_defaults
from platform_api.orchestration.agents import CardInput
from platform_api.orchestration.block_sources import written_host
from platform_api.orchestration.n8n_calls import (
    WRITE_TARGETS,
    Grade,
    WriteEntry,
)
from platform_api.orchestration.n8n_schedule import interval_problem, schedule_intervals
from platform_api.orchestration.node_classes import (
    CLASS_FILE,
    NODE_CLASSES,
    OURS,
    BlockKind,
    Off,
    OffBecause,
    OnType,
    Runs,
    Use,
)
from platform_api.orchestration.platform_addresses import PlatformAddresses, host_of
from platform_api.orchestration.platform_keys import NO_KEY, MadeKey, picks_of
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    Form,
    SignInForm,
    sign_in_of,
    system_called,
)
from platform_api.orchestration.version_digest import STICKY_NOTE
from platform_api.shared import named as quoted_names

type Document = dict[str, Any]

NO_ADDRESSES: Final = PlatformAddresses(frozenset())
"""Where no settings are read: the machine's own names, loopback, link-local and the cloud's
metadata addresses still count as the platform's."""


@dataclass(frozen=True)
class NodeType:
    kind: BlockKind
    retried: bool = False
    """The Planner sets retryOnFail, 3 tries 2 s apart (ENGINE-PLAN 2.2). Never on Ask for a
    yes, because a retried ask would send a second request."""


RETRIED: frozenset[BlockKind] = frozenset({"record", "read", "agent", "propose", "write", "tell"})

NODE_TYPES: Mapping[str, NodeType] = {
    name: NodeType(kind, retried=kind in RETRIED) for name, kind in NODE_CLASSES.blocks().items()
}
"""Every type the class file turns on: our node pack, as n8n names a custom extension's nodes
(`CUSTOM.<name>`, P7 Q11), n8n's three triggers, IF, Merge, No Op, Sticky Note and its data
nodes. Whether one block may run also depends on its version and what it does."""

GRADING_RULES = hashlib.sha256(
    b"".join(
        Path(f).read_bytes()
        for f in (
            __file__,
            node_classes.__file__,
            CLASS_FILE,
            n8n_blocks.__file__,
            n8n_blocks.TYPES_FILE,
            n8n_schedule.__file__,
            pack_defaults.__file__,
        )
    )
).hexdigest()[:16]
"""The rules a grade is made under: this checker, the class file, the blocks n8n loads and holds,
the types the image serves and starts runs at, the schedule rules and our blocks' defaults, as
this release holds them. The versions sweep grades
again a version graded under others."""

TYPE_OF: Mapping[BlockKind, str] = {
    spec.kind: name for name, spec in NODE_TYPES.items() if spec.kind != "shape"
}

ASK_EXITS = ("No answer", "Yes", "No", "Nothing to change")
"""Ask for a yes's exits in n8n's order. Output 0 is No answer, so an error path that n8n sends
out of output 0 never writes (P7 Q14)."""
YES = ASK_EXITS.index("Yes")
NOTHING_TO_CHANGE = ASK_EXITS.index("Nothing to change")
NOTHING_TO_CHANGE_BLOCK = "Nothing to change"
"""The No Op a layout ends a quiet branch with. A yes the checker adds sends its own Nothing to
change exit there too."""

TELL_WHERE = frozenset({"channel", "email", "both"})


type RuleId = Literal[
    "unreadable",
    "block_off",
    "block_held",
    "version_off",
    "picked_by_expression",
    "operation_off",
    "address_by_expression",
    "platform_address",
    "nothing_starts",
    "no_error_workflow",
    "other_time_zone",
    "test_runs_not_kept",
    "progress_not_saved",
    "tell_place",
    "notice_place_expression",
    "notice_words_expression",
    "notice_words_unreadable",
    "calls_everyone",
    "no_platform_key",
    "not_platform_key",
    "key_not_made",
    "key_for_other_block",
    "key_shaped",
    "runs_before_ours",
    "ours_set_to_go_on",
    "no_run_time",
    "run_time_unshowable",
    "unknown_agent",
    "unknown_agent_input",
    "write_place_not_allowed",
    "change_not_allowed",
    "no_yes_before_write",
    "second_yes",
    "yes_leads_nowhere",
    "block_not_connected",
    "proposed_after_the_step",
    "reads_before_the_step",
    "agent_never_proposes",
    "not_checked_in_practice",
]
"""Each rule the checker grades a workflow by (ADR 0051). FLAG_RULES has a row for each."""
type PlatformRule = Literal["platform_shape", "platform_setting", "not_platform_workflow"]
"""The rules only the platform's own n8n workflows are held to, which no report shows."""


@dataclass(frozen=True)
class Finding:
    rule: RuleId | PlatformRule
    block: str | None
    text: str
    runs_anyway: bool = False
    """A stop that n8n would run whatever the platform's first call says, or before it: a block it
    holds, one at the platform's own address, one before our first step or past one of ours set
    to go on, or one with a key the platform did not make or bound elsewhere. A note never is
    one."""
    clears: Clears | None = None
    """Who clears this one, when its block decides that rather than its rule: a change the
    platform can't make at all is cleared by nobody in the app."""

    @property
    def stops(self) -> bool:
        """It stops the version, as every finding but a risk note does. A rule only the
        platform's own workflows are held to has no row, and stops."""
        row = FLAG_RULES.get(cast(RuleId, self.rule))
        return not isinstance(self.clears or (row and row.clears), Note)


@dataclass(frozen=True)
class Graded:
    findings: tuple[Finding, ...]

    @property
    def stops(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.stops)

    @property
    def notes(self) -> tuple[Finding, ...]:
        """The risk notes, which Deploy to live's page lists under What looks risky."""
        return tuple(f for f in self.findings if not f.stops)

    @property
    def grade(self) -> Grade:
        return "cant_run" if self.stops else "can_run"


@dataclass(frozen=True)
class KnownOptions:
    """What the editor's lists hold now, so a block that names anything else needs a fix."""

    agents: frozenset[str]
    writes: Mapping[str, frozenset[str]]
    """Propose a change places by change."""
    inputs: Mapping[str, Mapping[str, frozenset[str] | None]]
    """Each agent's inputs, and for an input that names where a write lands, the places allowed.
    None allows any value."""
    keys: Mapping[str, MadeKey] = field(default_factory=dict[str, MadeKey])
    """The keys the platform made in n8n, by their id."""
    addresses: PlatformAddresses = field(default_factory=lambda: NO_ADDRESSES)
    """The platform's own addresses, which no block may call (DG-NET)."""
    proposes: frozenset[str] | None = None
    """The agents that can add a change to a run's proposal: the Watchlist checker and each card
    with a write tool. None when that isn't known, so no step is said to wait on an agent that
    never proposes."""


def known_options(
    agents: Mapping[str, Sequence[CardInput]],
    writes: Sequence[WriteEntry],
    keys: Mapping[str, MadeKey] | None = None,
    addresses: PlatformAddresses | None = None,
    proposes: Iterable[str] | None = None,
) -> KnownOptions:
    """The editor's lists as one snapshot, with the same write targets the node calls check."""
    by_connector: dict[str, set[str]] = {}
    for entry in writes:
        by_connector.setdefault(entry.connector, set()).update(o.id for o in entry.places)
    inputs = {
        agent: {
            item.name: (
                None
                if (connector := WRITE_TARGETS.get(item.kind)) is None
                else frozenset(by_connector.get(connector, set()))
            )
            for item in items
        }
        for agent, items in agents.items()
    }
    return KnownOptions(
        frozenset(agents),
        {entry.id: frozenset(o.id for o in entry.places) for entry in writes},
        inputs,
        dict(keys or {}),
        NO_ADDRESSES if addresses is None else addresses,
        None if proposes is None else frozenset(proposes),
    )


class _Target(BaseModel):
    model_config = ConfigDict(extra="allow")
    node: str
    type: str = "main"
    index: int = 0


class _Outputs(BaseModel):
    model_config = ConfigDict(extra="allow")
    main: list[list[_Target] | None] = Field(default_factory=list[list[_Target] | None])


class _Node(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    type: str = ""
    typeVersion: JsonValue = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    position: list[float] = Field(default_factory=lambda: [0.0, 0.0])
    credentials: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    disabled: bool = False


class N8nDocument(BaseModel):
    """An n8n workflow as the public API takes it. Fields this module does not read are kept."""

    model_config = ConfigDict(extra="allow")
    nodes: list[_Node]
    connections: dict[str, _Outputs]
    settings: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])


@dataclass(frozen=True)
class Block:
    name: str
    type: str
    parameters: Mapping[str, JsonValue]
    version: JsonValue = None
    credentials: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """The keys it names, by the n8n credential type each is for."""
    disabled: bool = False
    """Turned off in n8n's editor. n8n passes items straight through it (ADR 0051)."""
    options: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """n8n's options on it beyond what it does, as its editor's Settings tab sets them, such as
    its retries or going on past a failure: every field but n8n's own ids."""
    id: str | None = None
    """n8n's own id for it, which stays when its editor renames it."""

    @property
    def spec(self) -> NodeType | None:
        return NODE_TYPES.get(self.type)


@dataclass(frozen=True)
class Edge:
    source: str
    exit: int
    target: str


@dataclass(frozen=True)
class Flow:
    """A document read as blocks and the edges between their exits."""

    blocks: Mapping[str, Block]
    edges: tuple[Edge, ...]
    settings: Mapping[str, JsonValue]
    run_by: tuple[tuple[str, str], ...] = ()
    """Each block n8n runs from inside another, with that block: a tool, a model or a memory,
    which n8n links to the agent it serves by an ai_ link out of itself."""

    def after(self, name: str) -> list[Edge]:
        return [edge for edge in self.edges if edge.source == name]

    def of_kind(self, *kinds: BlockKind) -> list[Block]:
        return [b for b in self.blocks.values() if b.spec is not None and b.spec.kind in kinds]


class Unreadable(ValueError):
    pass


def parse(document: Mapping[str, Any]) -> N8nDocument:
    """Raises Unreadable when the document is not an n8n workflow's shape."""
    try:
        parsed = N8nDocument.model_validate(document)
    except ValidationError:
        raise Unreadable("It is not an n8n workflow the platform can read.") from None
    names = {node.name for node in parsed.nodes}
    if len(names) != len(parsed.nodes):
        raise Unreadable("Two blocks have the same name.")
    for source, outputs in parsed.connections.items():
        for targets in outputs.main:
            if any(target.node not in names for target in targets or []):
                raise Unreadable(f"“{source}” connects to a block that is not there.")
    return parsed


N8N_IDS = frozenset({"id", "webhookId"})
"""The ids n8n keeps on a block of its own, which say nothing about how it runs."""


def read_flow(document: Mapping[str, Any]) -> Flow:
    """Each of our blocks reads with its parameters as n8n runs it, since n8n's editor leaves a
    default out as it saves. Raises Unreadable when the document is not an n8n workflow's shape."""
    parsed = parse(document)
    blocks = {
        node.name: Block(
            node.name,
            node.type,
            pack_defaults.parameters_as_n8n_runs(node.type, node.parameters),
            node.typeVersion,
            node.credentials,
            node.disabled,
            {k: v for k, v in (node.model_extra or {}).items() if k not in N8N_IDS},
            _n8n_id(node),
        )
        for node in parsed.nodes
    }
    edges = tuple(
        Edge(source, exit_index, target.node)
        for source, outputs in parsed.connections.items()
        for exit_index, targets in enumerate(outputs.main)
        for target in targets or []
    )
    run_by = tuple(
        (target.node, source)
        for source, outputs in parsed.connections.items()
        for kind, links in (outputs.model_extra or {}).items()
        if kind.startswith("ai_")
        for targets in _ai_links(links)
        for target in targets or []
        if target.node in blocks
    )
    return Flow(blocks, edges, parsed.settings, run_by)


def _n8n_id(node: _Node) -> str | None:
    found = (node.model_extra or {}).get("id")
    return found if isinstance(found, str) else None


_AI_LINKS = TypeAdapter(list[list[_Target] | None])


def _ai_links(links: object) -> list[list[_Target] | None]:
    """n8n's ai_ links out of a block, read as its main links are. Links in another shape make the
    document unreadable, as main links in it do, since n8n may still read them (the Fable review
    of DG10, minor 1)."""
    try:
        return _AI_LINKS.validate_python(links)
    except ValidationError:
        raise Unreadable("It is not an n8n workflow the platform can read.") from None


def writes(document: Mapping[str, Any]) -> list[str]:
    """The names of the blocks that make changes."""
    return [block.name for block in read_flow(document).of_kind("write")]


def grade(
    document: Mapping[str, Any],
    error_workflow: str | None,
    time_zone: str,
    known: KnownOptions | None = None,
    *,
    kept_zone: str | None = None,
) -> Graded:
    """Every stop and risk note in the version. `time_zone` is the team time zone, which every
    workflow runs on. A fix keeps `kept_zone`, the one the version it fixes runs on, so that zone
    is a risk note, not a stop (ADR 0055, amended 5 Dec 2026). With no `known`, no key counts as
    the platform's and no list is checked."""
    try:
        flow = read_flow(document)
    except Unreadable as unreadable:
        return Graded((_found("unreadable", None, str(unreadable), runs_anyway=True),))
    keys: Mapping[str, MadeKey] = {} if known is None else known.keys
    findings: list[Finding] = [
        *_guarding(flow, keys, NO_ADDRESSES if known is None else known.addresses),
        *_triggers(flow),
        *_settings(flow, error_workflow, time_zone, kept_zone),
        *_parameters(flow),
        *_places(flow),
        *_words(flow),
        *_key_shaped(flow),
        *_key_shaped_beside(document),
        *_schedules(flow),
        *(() if known is None else _options(flow, known)),
        *_yes_before_writes(flow),
        *_yes_leads_nowhere(flow),
        *_not_connected(flow),
        *_proposed_after_the_step(flow),
        *_reads_before_the_step(flow),
        *(() if known is None or known.proposes is None else _never_proposed(flow, known)),
        *_not_checked_in_practice(flow, never_proposes(known)),
    ]
    return Graded(tuple(findings))


def platform_stops(
    document: Mapping[str, Any],
    keys: Mapping[str, MadeKey],
    addresses: PlatformAddresses = NO_ADDRESSES,
) -> tuple[Finding, ...]:
    """The stops in the version that n8n would run past the platform's first call or before it,
    with the keys the platform holds now, by id: the ones `grade` finds that run anyway. A deployed
    version has none when it is deployed, but keys change while it is live, so the key sweep takes
    off a live version that gains one, and Turn on, a test run's start and the legacy drain check
    again just before n8n runs it. A document the checker can't read counts, since n8n may still
    run it."""
    try:
        flow = read_flow(document)
    except Unreadable as unreadable:
        return (_found("unreadable", None, str(unreadable), runs_anyway=True),)
    return tuple(f for f in _guarding(flow, keys, addresses) if f.runs_anyway)


def _guarding(
    flow: Flow, keys: Mapping[str, MadeKey], addresses: PlatformAddresses
) -> Iterable[Finding]:
    """The rules that hold what n8n would run whatever the platform says, among their notes."""
    yield from _off_blocks(flow)
    yield from _addresses(flow, addresses)
    yield from _keys(flow, keys)
    yield from _ours_first(flow)
    yield from _ours_go_on(flow)


ERROR_WORKFLOW = "run_failure_reporter"
SELF_TEST = "self_test_failure"
PLATFORM_WORKFLOWS_DIR = Path(__file__).parent / "workflows"
"""Where bootstrap reads the platform's own n8n workflows, one `<name>.n8n.json` each."""


@dataclass(frozen=True)
class PlatformShape:
    """The one shape one of the platform's own n8n workflows may have."""

    chain: tuple[BlockKind, ...]
    """Its blocks, from the trigger on, each leading to the next by its first exit."""
    said: str
    kept: Mapping[str, JsonValue]
    """Settings it must keep as they are."""
    reports_failures: bool
    """Its failures go to the error workflow."""
    scheduled: bool = False
    """Its Schedule Trigger runs on the team time zone, as every workflow's does."""


PLATFORM_SHAPES: Mapping[str, PlatformShape] = {
    ERROR_WORKFLOW: PlatformShape(
        ("error", "report"),
        "an Error Trigger, then Report a failure",
        # Without it n8n refuses to report for a workflow held in a member's project (P7 Q13).
        {"callerPolicy": "any"},
        reports_failures=False,
    ),
    SELF_TEST: PlatformShape(
        ("schedule", "read"),
        "a Schedule Trigger, then a Read",
        {},
        reports_failures=True,
        scheduled=True,
    ),
}
"""The platform's own n8n workflows, which bootstrap loads and checks (ENGINE-PLAN 2.8): the
error workflow, and the daily self-test that fails on purpose to prove it reports."""


def platform_document(name: str, error_workflow: str | None, time_zone: str) -> Document:
    """One of the platform's own n8n workflows as bootstrap loads it: its failures go to the error
    workflow, and a scheduled one runs on the team time zone."""
    document: Document = json.loads((PLATFORM_WORKFLOWS_DIR / f"{name}.n8n.json").read_text())
    shape = PLATFORM_SHAPES[name]
    settings = document.setdefault("settings", {})
    if shape.reports_failures and error_workflow is not None:
        settings["errorWorkflow"] = error_workflow
    if shape.scheduled:
        settings["timezone"] = time_zone
    return document


def check_platform(
    document: Mapping[str, Any], error_workflow: str | None, time_zone: str
) -> tuple[Finding, ...]:
    """Every way the document differs from its platform shape, none for a document in shape."""
    name = str(document.get("name"))
    shape = PLATFORM_SHAPES.get(name)
    if shape is None:
        return (
            _found(
                "not_platform_workflow",
                None,
                f"“{name}” is not one of the platform’s own workflows.",
            ),
        )
    try:
        flow = read_flow(document)
    except Unreadable as unreadable:
        return (_found("unreadable", None, str(unreadable)),)
    kept = {**shape.kept, **({"timezone": time_zone} if shape.scheduled else {})}
    findings = [*_chain(flow, shape), *_kept(flow, kept), *_off_blocks(flow)]
    findings += _schedules(flow)
    reported = error_workflow is not None and flow.settings.get("errorWorkflow") == error_workflow
    if shape.reports_failures and not reported:
        findings.append(_found("no_error_workflow", None, NOT_REPORTED))
    return tuple(findings)


def _chain(flow: Flow, shape: PlatformShape) -> Iterable[Finding]:
    names = [block.name for kind in shape.chain for block in flow.of_kind(kind)]
    edges = {Edge(source, 0, target) for source, target in pairwise(names)}
    if len(names) != len(shape.chain) or len(flow.blocks) != len(names) or set(flow.edges) != edges:
        yield _found("platform_shape", None, f"It must be {shape.said}, and nothing else.")


def _kept(flow: Flow, kept: Mapping[str, JsonValue]) -> Iterable[Finding]:
    for key, value in kept.items():
        if flow.settings.get(key) != value:
            yield _found("platform_setting", None, f"Its setting {key} must be {value!r}.")


def _found(
    rule: RuleId | PlatformRule, block: str | None, text: str, runs_anyway: bool = False
) -> Finding:
    return Finding(rule, block, text, runs_anyway)


_UTC_NAMES = frozenset(
    {"UTC", "Etc/UTC", "GMT", "Etc/GMT", "GMT0", "Etc/GMT0", "GMT+0", "GMT-0", "Etc/UCT", "UCT"}
    | {"Universal", "Etc/Universal", "Zulu", "Etc/Zulu", "Greenwich", "Etc/Greenwich"}
)
_FIXED = re.compile(r"Etc/GMT([+-])(\d+)")
_CITY = re.compile(r"(?!Etc/)[A-Z][A-Za-z]+/(?:[A-Za-z_-]+/)?([A-Z][A-Za-z_-]+)")


def zone_words(time_zone: str) -> str:
    """A zone named as the Portal names it: "London time", "UTC", or "GMT+8" for Etc/GMT-8, whose
    sign is the other way round. A zone with no city shows its id: "EST5EDT time"."""
    if time_zone in _UTC_NAMES:
        return "UTC"
    if fixed := _FIXED.fullmatch(time_zone):
        hours = int(fixed[2])
        return "UTC" if hours == 0 else f"GMT{'-' if fixed[1] == '+' else '+'}{hours}"
    city = _CITY.fullmatch(time_zone)
    place = time_zone if city is None else re.sub(r"[_-]", " ", city[1])
    return f"{place} time"


OFF_RULES: Mapping[OffBecause, RuleId] = {
    "type": "block_off",
    "version": "version_off",
    "expression": "picked_by_expression",
    "operation": "operation_off",
    "address": "address_by_expression",
}


def _plain(block: Block) -> str:
    """The block's type in plain words, for the notes a person reads."""
    return n8n_blocks.plain_type(block.type)


def _off_blocks(flow: Flow) -> Iterable[Finding]:
    """A block n8n holds off here, or never loads, stops the version: only a type the image
    serves loads (the Fable review of DG10, minor 6). One the class file can't describe by its
    type, its version or what it was asked to do is a risk note: n8n runs it as it is, once the
    version is deployed (ADR 0061, section 5). The address a block calls is `_addresses`'s."""
    for block in flow.blocks.values():
        if (hold := n8n_blocks.held(block.type)) is not None:
            yield _found(
                "block_held",
                block.name,
                f"“{block.name}” uses the {_plain(block)} block, which can’t run on this platform. "
                f"{hold.because} It waits for {hold.waits_for}.",
                _runs_anyway(block),
            )
            continue
        verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
        if not isinstance(verdict, Off) or verdict.because == "address":
            continue
        if verdict.because == "type" and block.type in n8n_blocks.SERVED:
            yield _found(
                "operation_off",
                block.name,
                f"“{block.name}” uses the {_plain(block)} block, which the checker can’t describe.",
            )
            continue
        yield _found(OFF_RULES[verdict.because], block.name, _off_words(block, verdict))


INSIDE = frozenset({"internal", "local", "localhost"})
"""Parts of a host name that mark a private network, as in metadata.google.internal, a printer's
.local name, or Azure's names under internal.cloudapp.net."""
NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
"""A last part that makes a host an IPv4 address to a web address parser, so 127.1 and 0x7f.1
read as 127.0.0.1 (the WHATWG URL standard's "ends in a number")."""
NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
"""IPv6 addresses that carry an IPv4 one, for a network that translates between the two."""
GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")
"""The only IPv6 addresses the internet routes. Others, such as site-local fec0::/10 or the old
forms that carry an IPv4 address in ::/96 and ::ffff:0:0:0/96, can lead inside."""
CLOUD = frozenset({ipaddress.ip_address("168.63.129.16"), ipaddress.ip_address("169.254.169.254")})
"""The cloud's own services: Azure's platform address, which sits in a public range, and the
metadata service."""


type AddressName = Literal["calls", "address"]
"""What a parameter's name says of the values under it: `calls`, an address a block may call, so
each is judged; `address` alone, maybe a street or an email address, so each is judged but clear
free text (`_free_text`)."""
ADDRESS_WORDS: Final = ("url", "uri", "endpoint", "host", "server", "address", "proxy", "domain")
"""A parameter whose name holds one of these anywhere, in any case, holds an address a block may
call, as nextURL, feedUrl, sseEndpoint and websiteurl do, wherever it sits in its parameters and
whatever the class file says (the security review of DG10 and the Fable review of DG10, M1, deny
by default)."""
BENIGN_WORDS: Final = ("hourly", "security", "observer", "serverside")
"""Words that hold an address word but name no address, which a name is read without first (the
team lead's call after the security review of the DG10 polish): url in Harvest's hourly_rate, uri
in AWS's securityGroups, server in Freshservice's observers and in S3's serverSideEncryption. Each
is from the catalogue scan, and test_workflow_check.py names its parameters."""
DOES_NO_CALL: Final[frozenset[BlockKind]] = frozenset(
    {"schedule", "manual", "error", "branch", "merge", "end", "note", "shape"}
)
"""n8n's triggers, routing and data blocks, which call no address, when the class file
describes them."""
type Called = Literal["platform", "unknown", "run"]
"""How a block's address reads: one of the platform's own, an expression the checker can't read,
or one plain reference to earlier data, which the run's data picks."""
WRITE_IT_OUT: Final = (
    "Write the address out, or take it whole from earlier data, so the platform can check it."
)


def _addresses(flow: Flow, addresses: PlatformAddresses) -> Iterable[Finding]:
    """Every address a block that isn't ours calls (ADR 0061, section 5). One of the platform's
    own, or a cloud metadata one, stops the version, and so does an expression the checker can't
    read: n8n would call either whatever the platform says. The check reads the address as
    written and never looks a name up: n8n's SSRF protection then holds every other private
    range for a web address, and lets through by name only the host our blocks' calls go to,
    which answers nothing without the step key, so a redirect there gains nothing (the Fable
    review of DG9, minor 12). Any other address works, a DevNet one on a private address
    included. One plain reference to earlier data is a risk note: the run's data picks it, and
    DG-NET's door and n8n's SSRF protection judge it when it runs.

    Deny by default (the security review of DG10): the paths the class file names, and every
    parameter named like an address, are read as addresses. A block the class file can't
    describe is also read for one of the platform's hosts in any of its strings, where a host
    stands."""
    for block in flow.blocks.values():
        if _ours(block.type):
            continue
        described = isinstance(
            NODE_CLASSES.verdict(block.type, block.version, block.parameters), Runs
        )
        if described and block.spec is not None and block.spec.kind in DOES_NO_CALL:
            continue
        called: set[Called | None] = {_called(v, addresses) for v in _address_values(block)}
        if not described and any(
            addresses.mentioned(text) for text in all_texts([block.parameters, block.options])
        ):
            called.add("platform")
        if "platform" in called or "unknown" in called:
            yield _found(
                "platform_address",
                block.name,
                _platform_words(block.name, called),
                runs_anyway=_runs_anyway(block),
            )
        elif "run" in called:
            yield _found(
                "address_by_expression",
                block.name,
                f"“{block.name}” calls an address the run’s data picks.",
            )


def called_hosts(document: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Each host an address written out in one of n8n's own blocks names, with the block, as the
    checker reads a block's addresses. Empty for a document it can't read."""
    try:
        flow = read_flow(document)
    except Unreadable:
        return []
    return [
        (block.name, host)
        for block in flow.blocks.values()
        if not _ours(block.type)
        for value in _address_values(block)
        if (host := written_host(value)) is not None
    ]


def _platform_words(name: str, called: set[Called | None]) -> str:
    said = (
        f"“{name}” calls one of the platform’s own addresses."
        if "platform" in called
        else f"“{name}” calls an address the checker can’t read."
    )
    return f"{said} {WRITE_IT_OUT}" if "unknown" in called else said


def _address_values(block: Block) -> list[JsonValue]:
    """The values at the paths the class file names, and every value under a key named like an
    address anywhere in the block's parameters, but clear free text under the word address."""
    listed = [_at_path(block.parameters, path) for path in NODE_CLASSES.addresses(block.type)]
    keyed = _keyed(dict(block.parameters))
    return [*listed, *(v for v, named in keyed if named == "calls" or not _free_text(v))]


def _address_name(key: str) -> AddressName | None:
    lowered = key.lower()
    for benign in BENIGN_WORDS:
        lowered = lowered.replace(benign, " ")
    found = {word for word in ADDRESS_WORDS if word in lowered}
    if found - {"address"}:
        return "calls"
    return "address" if found else None


def _keyed(
    value: JsonValue, named: AddressName | None = None
) -> Iterable[tuple[JsonValue, AddressName]]:
    """Every value under a key named like an address, with what the nearest such name says, or
    `calls` once any name above it calls: each one inside a mapping or a list, and a resource
    locator whole. Fail closed (the security review of the DG10 fix): a number is read too, since
    2130706433 is 127.0.0.1."""
    match value:
        case dict() if named and value.get("__rl") is True:
            yield value, named
        case dict():
            for key, inner in value.items():
                yield from _keyed(
                    inner, "calls" if named == "calls" else _address_name(key) or named
                )
        case list():
            for inner in value:
                yield from _keyed(inner, named)
        case _ if named:
            yield value, named
        case _:
            return


URL_MARK: Final = re.compile(r"[/\\]{2}|:[/\\]")
"""What a web address holds and free text doesn't: two slashes, or a colon before a slash."""


def _free_text(value: JsonValue) -> bool:
    """Whether a value under the word address is clearly a street or an email address, so no
    block calls it (the team lead's call after the security review of the DG10 polish): written
    out, with a space inside it or an @, and nothing a web address holds. An expression, a number
    and a single word, such as platform-api, are judged."""
    if isinstance(value, dict) and value.get("__rl") is True:
        value = value.get("value")
    if not isinstance(value, str) or value.startswith("=") or URL_MARK.search(value):
        return False
    return "@" in value or any(c.isspace() for c in value.strip())


def _called(value: JsonValue, addresses: PlatformAddresses) -> Called | None:
    """How one address value reads (the security review of DG10). Written out, it is judged as
    written. As an expression it is the run's data only when it is one plain reference to
    earlier data and nothing else. The checker works no JavaScript out, so any other expression,
    a literal or a function in it included, can't be checked and fails closed. A number or
    anything else that isn't text is judged as the text it reads as: one of the platform's own
    stops as that, and any other that isn't a public web address can't be checked. A flag names
    no place, so it is no address (the team lead's call after the DG10 fix). A resource locator
    holds the value in its value."""
    if isinstance(value, dict) and value.get("__rl") is True:
        value = value.get("value")
    if value is None or value == "" or isinstance(value, bool):
        return None
    if not isinstance(value, str):
        written = str(value)
        if host_of(written) is not None and addresses.named(written):
            return "platform"
        return None if public_address(written) else "unknown"
    if not value.startswith("="):
        return "platform" if addresses.named(value) else None
    return "run" if PLAIN_REFERENCE.fullmatch(value) else "unknown"


_KEY = r"""(?:\.[A-Za-z_][A-Za-z0-9_]*|\[\s*(?:'[A-Za-z0-9_ .-]+'|"[A-Za-z0-9_ .-]+")\s*\])"""
_NAME = r"""(?:'[^'"\\{}$`\n]+'|"[^'"\\{}$`\n]+")"""
_SOURCE = (
    r"""(?:\$json|\$input\.item\.json|\$response\.body|\$response\.headers"""
    rf"""|\$\(\s*{_NAME}\s*\)\.item\.json|\$node\[\s*{_NAME}\s*\]\.json)"""
)
PLAIN_REFERENCE: Final = re.compile(rf"=\{{\{{\s*{_SOURCE}{_KEY}+\s*\}}\}}")
"""An n8n expression that is one plain reference to earlier data and nothing else: $json,
$input.item.json, $('Block').item.json, $node["Block"].json, or the body or headers of the
response HTTP Request's pagination just had, then one key or more, each a name or a quoted name
with no escape. No literal, no joining, no call, no escape."""


def public_address(value: object) -> bool:
    """Whether an address, as it is written, is http or https to a host on the public internet:
    an IP address in a public range that isn't the cloud's own, or a name of two parts or more
    with no part that marks a private network. An IPv6 address that carries an IPv4 one is judged
    by that, and any other is public only inside 2000::/3. A name is never looked up."""
    host = written_host(value)
    if host is None:
        return False
    labels = host.split(".")
    if ":" in host or NUMBER.fullmatch(labels[-1]):
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        if isinstance(address, ipaddress.IPv6Address):
            carried = _carried(address)
            if carried is None and address not in GLOBAL_UNICAST:
                return False
            address = carried or address
        return address.is_global and not address.is_multicast and address not in CLOUD
    return len(labels) > 1 and not INSIDE & set(labels) and labels[-1] != "arpa"


def _carried(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address an IPv6 one carries, which is the one it reaches."""
    if address in NAT64:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address.ipv4_mapped or address.sixtofour


SHAPES = "Shapes the data"
"""The tag of one of n8n's data blocks (ADR 0045, section 3)."""


@dataclass(frozen=True)
class Face:
    """What a block is to a person: what it does, whether it is one of ours or n8n's own, and the
    tag its class gives it, such as Reads Jira or Posts in Slack."""

    kind: BlockKind | None
    """None for a block that is off: its type, its version or what it was asked to do."""
    ours: bool
    tag: str | None
    notice: bool = False
    """One of n8n's own blocks that posts a notice, which a test run must skip."""


def face(node_type: str, version: JsonValue, parameters: Mapping[str, JsonValue]) -> Face:
    ours = node_type.startswith(OURS)
    spec = NODE_TYPES.get(node_type)
    if spec is None:
        return Face(None, ours, None)
    if spec.kind not in ("shape", "system"):
        return Face(spec.kind, ours, None)
    verdict = NODE_CLASSES.verdict(node_type, version, parameters)
    if isinstance(verdict, Off):
        return Face(None, ours, None)
    tag = SHAPES if spec.kind == "shape" else None if verdict.use is None else verdict.use.tag
    return Face(spec.kind, ours, tag, verdict.on == "notice")


QUIET_IN_TESTS: Final[frozenset[BlockKind]] = frozenset(
    {"schedule", "manual", "error", "branch", "merge", "end", "note", "shape"}
)
"""The kinds of n8n's own blocks a test run may run as they are, when the class file lets them run:
its triggers, which a run by hand from Start from the Portal never starts, and its blocks that
only route or reshape items. A read the class file names may run too (`_quiet`)."""
KEEPS_WHAT_IT_SAW: Final = frozenset(
    {("n8n-nodes-base.removeDuplicates", "removeItemsSeenInPreviousExecutions")}
)
"""Data blocks that record what they saw in n8n's store for later runs, in a run by hand too
(n8n 2.42.6's deduplication helpers have no check of the mode), so a test run would change what
the next live run drops. Each needs a pin."""


def _skipped(block: str) -> str:
    """What a block's pinned output says, in place of what it would do, in a test run."""
    return f"{block} skipped in the check."


def unpinned_for_tests(document: Mapping[str, Any]) -> list[str]:
    """Each block a test run, a run by hand, would run for real, as it has no pinned output. That
    is any block but one of ours, one of n8n's triggers or data blocks, or a read the class file
    names, so a block nobody classed is one too. n8n uses a block's pinned output in place of
    running it only in a run by hand, so a pin changes no other run. A block that runs others
    inside it, as an AI Agent runs its model and tools, needs a pin whatever it is, and the
    blocks it runs need none, since n8n never reads their pins (spike DG-S1, R1)."""
    pins = _pins(document)
    return [name for name in _run_for_real(document) if not _pinned(pins.get(name))]


def pin_for_tests(document: Mapping[str, Any]) -> dict[str, Any]:
    """The document with pinned output, saying it was skipped, for each block
    `unpinned_for_tests` names, so a test run runs none of them. A pin already there is kept, and
    a document that needs none comes back as it was."""
    unpinned = unpinned_for_tests(document)
    if not unpinned:
        return dict(document)
    skipped = {name: [{"json": {"skipped": _skipped(name)}}] for name in unpinned}
    return {**document, "pinData": {**_pins(document), **skipped}}


def skipped_in_tests(document: Mapping[str, Any]) -> list[str]:
    """Each block a test run skips by its pin, in the document's order."""
    return _run_for_real(document)


def may_have_read(document: Mapping[str, Any], ran: Collection[str]) -> bool:
    """Whether one of n8n's own blocks in `ran` may have read something: any but its triggers and
    the blocks that only route or reshape what they are given. The answer is yes for a block the
    class file doesn't know, so a stop never says nothing was read when something may have been."""
    nodes = document.get("nodes")
    for node in cast(list[object], nodes if isinstance(nodes, list) else []):
        if not isinstance(node, Mapping):
            continue
        block = cast(Mapping[str, Any], node)
        node_type = str(block.get("type"))
        if block.get("name") not in ran or _ours(node_type):
            continue
        entry = NODE_CLASSES.entry(node_type)
        if not isinstance(entry, OnType) or entry.block not in QUIET_IN_TESTS:
            return True
    return False


def _run_for_real(document: Mapping[str, Any]) -> list[str]:
    """Each block a test run would run for real were it not pinned, in the document's order. A
    block turned off runs nothing, as n8n reads `disabled` only when it is true. A block runs only
    inside the one it serves when its links out are all ai_ links and no main link leads to or
    from it. A document this can't read as a workflow has none such, so every block but ours
    needs a pin."""
    nodes = document.get("nodes")
    raw = [
        cast(Mapping[str, Any], node)
        for node in cast(list[object], nodes if isinstance(nodes, list) else [])
        if isinstance(node, Mapping)
    ]
    off = {str(node.get("name")) for node in raw if node.get("disabled") is True}
    try:
        flow = read_flow(document)
    except Unreadable:
        named = ((str(node.get("name")), str(node.get("type"))) for node in raw)
        return [name for name, node_type in named if name not in off and not _ours(node_type)]
    steps = {edge.source for edge in flow.edges} | {edge.target for edge in flow.edges}
    inside = {runs for _, runs in flow.run_by} - steps
    served = {by for by, _ in flow.run_by}
    return [
        block.name
        for block in flow.blocks.values()
        if block.name not in off | inside
        and not _ours(block.type)
        and (block.name in served or not _quiet(block))
    ]


def _ours(node_type: str) -> bool:
    return node_type.startswith(OURS) and node_type in NODE_TYPES


def _quiet(block: Block) -> bool:
    """One of n8n's own blocks a test run may run as it is: a trigger, a data block or a read,
    as the class file lets it run with its version and parameters, and a read that calls an
    address written in it only when that is a public web address, as the checker holds it."""
    if block.spec is None:
        return False
    verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    if not isinstance(verdict, Runs):
        return False
    if block.spec.kind in QUIET_IN_TESTS:
        doing = NODE_CLASSES.doing(block.type, block.version, block.parameters)
        return doing is None or (block.type, doing[0]) not in KEEPS_WHAT_IT_SAW
    addresses = () if verdict.use is None else verdict.use.address
    return (
        block.spec.kind == "system"
        and verdict.on == "read"
        and all(public_address(_at_path(block.parameters, path)) for path in addresses)
    )


def pins_digest(pins: object) -> str:
    """A digest of a draft's pinned output, which n8n changes without a new version id. It takes
    the pins alone, as `N8nWorkflow.pins` and n8n's `pinData` hold them, never a whole document:
    one read keeps them apart from the document and the other inside it (walk 4, major 3)."""
    held = dict(cast(Mapping[str, Any], pins)) if isinstance(pins, Mapping) else {}
    canonical = json.dumps(held, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _pins(document: Mapping[str, Any]) -> dict[str, Any]:
    pins = document.get("pinData")
    return dict(cast(Mapping[str, Any], pins)) if isinstance(pins, Mapping) else {}


def _pinned(pin: object) -> bool:
    """n8n's pinned output is a list of items. An empty one is taken as none."""
    return isinstance(pin, list) and len(cast(list[object], pin)) > 0


def _runs_anyway(block: Block) -> bool:
    """n8n loads the type, so it runs the block, and it is not one of ours, so it never asks."""
    return n8n_blocks.loads(block.type) and not block.type.startswith(OURS)


CALLS: frozenset[BlockKind] = frozenset(
    {"record", "read", "agent", "propose", "ask", "write", "tell"}
)
"""Our blocks that call the platform, so a run that meets one is linked and its version checked
before anything after it runs."""
OURS_FIRST = "Add one of our steps first, so each run is recorded."


CANT_DESCRIBE: Final = "Does something the checker can’t describe"
"""The tag of one of n8n's own blocks the class file can't describe, which runs once deployed."""


def runs_here(node_type: str) -> bool:
    """The image serves the type and the platform doesn't hold it, so a deployed version runs
    it."""
    return node_type in n8n_blocks.SERVED and n8n_blocks.held(node_type) is None


def calls_platform(node_type: str) -> bool:
    spec = NODE_TYPES.get(node_type)
    return spec is not None and spec.kind in CALLS


def makes_approved_changes(node_type: str) -> bool:
    spec = NODE_TYPES.get(node_type)
    return spec is not None and spec.kind == "write"


def _ours_first(flow: Flow) -> Iterable[Finding]:
    """On every way from where a run starts, one of our blocks that calls the platform comes
    before any other block: n8n's own, HTTP Request, Code, a data block, or one the class file
    doesn't class. That call links the run, so it is recorded and shown, and checks the version
    first, so a version that is not deployed stops there before n8n reads, posts or changes
    anything. The block a run starts from is a trigger, which n8n runs to start it, so it is left
    out of its own runs but counts on another way that reaches it first, and one turned off
    starts nothing, as n8n never starts a run there. One of ours turned
    off calls nothing, so it counts as absent, but one of n8n's turned off still counts (ADR
    0051). Code puts Record the run after each trigger (`layout.record_runs`), so this never limits
    a workflow."""
    early: dict[str, None] = {}
    seen: set[tuple[str, bool, bool]] = set()
    stack = [(name, False, True) for name in _starts(flow) if not flow.blocks[name].disabled]
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        name, called, first = state
        block = flow.blocks[name]
        if not (first or called or _ours(block.type)):
            early[name] = None
        called = called or (_kind(flow, name) in CALLS and not block.disabled)
        stack.extend((inside, called, False) for by, inside in flow.run_by if by == name)
        stack.extend((edge.target, called, False) for edge in flow.after(name))
    for name in early:
        yield _found(
            "runs_before_ours",
            name,
            f"“{name}” runs before any of our steps. {OURS_FIRST}",
            runs_anyway=True,
        )


def _starts(flow: Flow) -> list[str]:
    """Every block a run can start from: each of a type n8n starts runs at, wherever it sits and
    whatever links into it, a type the image doesn't serve included (`n8n_blocks.starts_runs`),
    and any other block no link leads to. A block n8n runs from inside another, such as an
    agent's tool, starts nothing unless its type does."""
    led_to = {edge.target for edge in flow.edges}
    run_inside = {block for _, block in flow.run_by}
    return [
        b.name
        for b in flow.blocks.values()
        if n8n_blocks.starts_runs(b.type) or b.name not in led_to | run_inside
    ]


def starts(document: Mapping[str, Any]) -> list[str]:
    """The blocks a run of the document can start from, as the checker reads them. Raises
    Unreadable for a document that is not an n8n workflow's shape."""
    return _starts(read_flow(document))


BLOCK_OPTIONS: Mapping[str, str] = {
    "alwaysOutputData": "Always Output Data",
    "executeOnce": "Execute Once",
    "retryOnFail": "Retry On Fail",
    "maxTries": "Max. Tries",
    "waitBetweenTries": "Wait Between Tries",
    "onError": "On Error",
    "continueOnFail": "Continue On Fail",
    "notes": "Notes",
    "notesInFlow": "Display Note in Flow",
}
"""A block's options, by the names n8n's editor shows them under."""
GOES_ON = ("alwaysOutputData", "onError", "continueOnFail")
"""The options that let the blocks after one run when it fails or answers nothing (ADR 0051,
section 3). n8n 2.42.6 passes an empty answer on as one empty item with alwaysOutputData, and a
thrown error on as items with onError or continueOnFail. Execute Once is not one: a refused call
still throws."""
STOPS = (None, False, "stopWorkflow")
"""What each of those options holds when it is off, as n8n runs a block that leaves it out."""


def _ours_go_on(flow: Flow) -> Iterable[Finding]:
    """Each of our blocks that calls the platform stops the run when the platform says no, as for
    a paused workflow or a version that failed the check. One set to go on lets n8n run the
    blocks after it whatever the platform says, so the finding runs anyway."""
    for block in flow.of_kind(*CALLS):
        if set_on := [BLOCK_OPTIONS[key] for key in GOES_ON if block.options.get(key) not in STOPS]:
            yield _found(
                "ours_set_to_go_on",
                block.name,
                f"“{block.name}” has {', '.join(set_on)} on, so the steps after it run even when "
                "the platform says stop. Turn it off in n8n.",
                runs_anyway=True,
            )


def _places(flow: Flow) -> Iterable[Finding]:
    """The Tell rule for n8n's own notice blocks (ADR 0045, section 4): a notice posts only to a
    place written in the block, never to one an expression picks from what a run read."""
    for block in flow.blocks.values():
        verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
        if not isinstance(verdict, Runs) or verdict.on != "notice" or verdict.use is None:
            continue
        if not all(_literal(_at_path(block.parameters, path)) for path in verdict.use.target):
            yield _found(
                "notice_place_expression",
                block.name,
                f"“{block.name}” posts to a place an expression picks.",
            )


MASS_MENTION = re.compile(r"<!(?:channel|here|everyone)\b|<!subteam\^|@(?:channel|here|everyone)\b")
"""Slack's words that call out everyone in a channel, a workspace or a user group, matched on text
in NFKC and case-folded."""
SAYS_WHAT_A_RUN_READ = "writes its message with an expression"
UNREADABLE_WORDS = "has a message the checker can’t read"
CALLS_EVERYONE = "calls out a whole channel"
type NoticeWordsRule = Literal[
    "notice_words_expression", "notice_words_unreadable", "calls_everyone"
]
SAID: Mapping[NoticeWordsRule, str] = {
    "notice_words_expression": SAYS_WHAT_A_RUN_READ,
    "notice_words_unreadable": UNREADABLE_WORDS,
    "calls_everyone": CALLS_EVERYONE,
}


def _words(flow: Flow) -> Iterable[Finding]:
    """The Tell rule for what a notice says (ADR 0045, as amended): in this release n8n's own
    notice text is written out in the block, never an expression, so the checker reads all of it
    before anything runs, and a notice that says what a run read goes through our Tell. It never
    calls out a whole channel, in its words or by a switch such as Slack's link_names."""
    for block in flow.blocks.values():
        verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
        if not isinstance(verdict, Runs) or verdict.on != "notice" or verdict.use is None:
            continue
        rule = _said(block.parameters, verdict.use)
        if rule is not None:
            yield _found(rule, block.name, f"“{block.name}” {SAID[rule]}.")


def _said(parameters: Mapping[str, JsonValue], use: Use) -> NoticeWordsRule | None:
    said: list[str] = []
    for path in use.text:
        value = _at_path(parameters, path)
        texts = list(_texts(value))
        if any(text.startswith("=") for text in texts):
            return "notice_words_expression"
        if path in use.encoded and isinstance(value, str):
            try:
                texts = list(_texts(json.loads(value)))
            except ValueError:
                return "notice_words_unreadable"
        said += texts
    if any(MASS_MENTION.search(unicodedata.normalize("NFKC", text).casefold()) for text in said):
        return "calls_everyone"
    if any(_at_path(parameters, path) not in (None, False) for path in use.quiet):
        return "calls_everyone"
    return None


def _texts(value: JsonValue) -> Iterable[str]:
    match value:
        case str():
            yield value
        case dict():
            for inner in value.values():
                yield from _texts(inner)
        case list():
            for inner in value:
                yield from _texts(inner)
        case _:
            return


def _at_path(parameters: Mapping[str, JsonValue], path: str) -> JsonValue:
    value: JsonValue = dict(parameters)
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _literal(value: JsonValue) -> bool:
    """n8n reads a string that starts with = as an expression. A resource locator holds the
    place in its value."""
    match value:
        case str():
            return not value.startswith("=")
        case {"__rl": True, **rest}:
            return _literal(rest.get("value"))
        case dict():
            return all(_literal(v) for v in value.values())
        case list():
            return all(_literal(v) for v in value)
        case _:
            return True


OPEN_AND_DONE: Final = (
    "Open it in n8n and press Done, and the platform sets it to sign in with the key on Settings, "
    "Systems."
)
"""For a block laid out before its system's key was added, or set to sign in as a person. Done lays
the workflow out again, which puts the key on."""


def _next(words: str, then: str | None) -> str:
    return words if then is None else f"{words} {then}"


def _keys(flow: Flow, keys: Mapping[str, MadeKey]) -> Iterable[Finding]:
    """Only the platform makes keys in n8n (ADR 0045). A block that names any other key would
    run with it, and in the platform's own n8n project n8n lets a workflow use every key there
    is, a member's too. A block for a system names the platform's key for it, or it cannot run:
    Teams, Outlook, Gmail and Google Drive have none. A block that reaches its system with no key
    at all, such as Hacker News, names none. One for a system on Settings, Systems is asked for
    its key whatever it does, since n8n fails at it without one, also where the class file can't
    say what it does, as Zendesk's (ADR 0061, section 5)."""
    for block in flow.blocks.values():
        picks = picks_of(block.type)
        then = None if picks is None else picks.then
        if _asked_for_its_key(block):
            takes = () if picks is None else tuple(picks.by_kind)
            ours = {key for key, made in keys.items() if made.kind in takes}
            if not ours:
                added = added_on_settings(block.type)
                yield Finding(
                    "no_platform_key",
                    block.name,
                    f"“{block.name}” has no key: the platform has none for it.",
                    clears=None
                    if added is None
                    else NeedsASetting(_next(f"An Admin adds {added} on Settings, Systems.", then)),
                )
            elif not any(
                isinstance(named, dict) and named.get("id") in ours
                for named in block.credentials.values()
            ):
                yield Finding(
                    "not_platform_key",
                    block.name,
                    f"“{block.name}” does not use the platform’s key.",
                    clears=None if then is None else NeedsASetting(_next(OPEN_AND_DONE, then)),
                )
        for kind, named in block.credentials.items():
            key = named.get("id") if isinstance(named, dict) else None
            if not isinstance(key, str) or key not in keys:
                yield _found(
                    "key_not_made",
                    block.name,
                    f"“{block.name}” uses a key the platform did not make.",
                    runs_anyway=True,
                )
            elif keys[key].kind != kind:
                yield _found(
                    "key_for_other_block",
                    block.name,
                    f"“{block.name}” uses a platform key made for another block.",
                )
            elif not keys[key].goes_to(block.type):
                # n8n would send a key its allowed domains don't hold to its host wherever this
                # block points (the Fable review of DG9, M3).
                yield _found(
                    "key_for_other_block",
                    block.name,
                    f"“{block.name}” uses a platform key made for another block.",
                    runs_anyway=True,
                )


def _asked_for_its_key(block: Block) -> bool:
    if picks_of(block.type) is not None or system_called(block.type) is not None:
        return True
    runs = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    system = block.spec is not None and block.spec.kind == "system"
    return system and block.type not in NO_KEY and isinstance(runs, Runs)


def keys_not_checked(flow: Flow) -> list[str]:
    """Each block that can't run without a key, names none, and is for a system the platform
    makes no key for, so no rule speaks of it. It says what the platform can't check, and stops
    nothing."""
    return [
        block.name
        for block in flow.blocks.values()
        if block.type in n8n_blocks.NEEDS_KEY
        and not (block.disabled or block.credentials or _asked_for_its_key(block))
    ]


def _off_words(block: Block, off: Off) -> str:
    match off.because:
        case "type":
            return f"“{block.name}” uses the {_plain(block)} block, which our n8n doesn’t load."
        case "version":
            return (
                f"“{block.name}” uses version {off.value} of the {_plain(block)} block, "
                "which nobody here has checked."
            )
        case "expression":
            return f"“{block.name}” picks what it does with an expression."
        case "operation":
            return f"“{block.name}” does something the checker can’t describe: {off.value}."
        case "address":
            return f"“{block.name}” calls an address the run’s data picks."


def _triggers(flow: Flow) -> Iterable[Finding]:
    if not flow.of_kind("schedule", "start"):
        yield _found(
            "nothing_starts",
            None,
            "Nothing starts it: it has no Schedule and no Start from the Portal.",
        )


NOT_REPORTED = "Its failures do not go to the platform’s error workflow."


def _settings(
    flow: Flow, error_workflow: str | None, time_zone: str, kept_zone: str | None
) -> Iterable[Finding]:
    settings = flow.settings
    if error_workflow is None or settings.get("errorWorkflow") != error_workflow:
        yield _found("no_error_workflow", None, NOT_REPORTED)
    zone = settings.get("timezone")
    if zone != time_zone:
        yield Finding(
            "other_time_zone",
            None,
            f"It does not run on {zone_words(time_zone)}. "
            "Save its schedule again, or change its time zone in n8n.",
            clears=Note() if kept_zone is not None and zone == kept_zone else None,
        )
    if settings.get("saveManualExecutions") is not True:
        yield _found("test_runs_not_kept", None, "n8n does not keep its checks.")
    if settings.get("saveExecutionProgress") is not True:
        yield _found(
            "progress_not_saved", None, "n8n does not save its progress, so a run cannot be linked."
        )


def _parameters(flow: Flow) -> Iterable[Finding]:
    for block in flow.of_kind("tell"):
        if block.parameters.get("where") not in TELL_WHERE:
            yield _found(
                "tell_place",
                block.name,
                f"“{block.name}” tells somewhere other than the fixed places.",
            )


def _schedules(flow: Flow) -> Iterable[Finding]:
    """n8n picks a missing hour or minute itself, and runs "every 2 days" or "every 5 hours" by
    state it keeps, so the next run could not be shown to the minute (P7 Q12)."""
    for block in flow.of_kind("schedule"):
        intervals = schedule_intervals(block.parameters)
        if not intervals:
            yield _found("no_run_time", block.name, f"“{block.name}” has no time to run.")
        for interval in intervals:
            problem = interval_problem(interval)
            if problem is not None:
                yield _found("run_time_unshowable", block.name, f"“{block.name}” {problem}")


def _options(flow: Flow, known: KnownOptions) -> Iterable[Finding]:
    for block in flow.of_kind("agent"):
        agent = block.parameters.get("agent")
        if not isinstance(agent, str) or agent not in known.agents:
            yield _found(
                "unknown_agent",
                block.name,
                f"“{block.name}” names an agent the platform does not know.",
            )
            continue
        allowed = known.inputs.get(agent, {})
        for name, value in _input_rows(block):
            if name not in allowed:
                yield _found(
                    "unknown_agent_input",
                    block.name,
                    f"“{block.name}” gives its agent an input it does not have.",
                )
            elif (places := allowed[name]) is not None and value not in places:
                yield _found(
                    "write_place_not_allowed",
                    block.name,
                    f"“{block.name}” writes to a place the platform does not allow.",
                )
    for block in flow.of_kind("propose"):
        places = known.writes.get(str(block.parameters.get("action")))
        if places is None or block.parameters.get("place") not in places:
            yield Finding(
                "change_not_allowed",
                block.name,
                f"“{block.name}” proposes a change the platform does not allow.",
                clears=CantRun() if places is None else None,
            )


def _input_rows(block: Block) -> list[tuple[str, JsonValue]]:
    """An Agent block's inputs, as its fixed collection holds them."""
    inputs = block.parameters.get("inputs")
    rows = inputs.get("input") if isinstance(inputs, dict) else None
    if not isinstance(rows, list):
        return []
    return [(str(row.get("name")), row.get("value")) for row in rows if isinstance(row, dict)]


def _key_shaped(flow: Flow) -> Iterable[Finding]:
    """Real keys never go into a version, since the sandbox holds none (ADR 0061, section 5): a
    block whose name, parameters or options hold anything shaped like a key stops the version.
    The finding never shows the value."""
    for block in flow.blocks.values():
        if any(
            KEY_SHAPE.search(text)
            for text in all_texts([block.name, block.parameters, block.options])
        ):
            yield _found(
                "key_shaped",
                block.name,
                f"“{block.name}” holds something shaped like a key. Take it out, and add the "
                "key on Settings, Systems.",
            )


BESIDE_THE_BLOCKS: Final = ("pinData", "settings", "staticData")
"""What a version keeps beside its blocks: their pinned output, the workflow's settings, and what
its triggers saved between runs."""


def _key_shaped_beside(document: Mapping[str, Any]) -> Iterable[Finding]:
    """The same stop for what a version keeps beside its blocks (the Fable review of DG10, minor
    5)."""
    if any(KEY_SHAPE.search(text) for text in all_texts(_beside(document))):
        yield _found(
            "key_shaped",
            None,
            "Its pinned output, settings or saved state hold something shaped like a key. Take it "
            "out, and add the key on Settings, Systems.",
        )


def _beside(document: Mapping[str, Any]) -> list[object]:
    return [document.get(field) for field in BESIDE_THE_BLOCKS]


def holds_a_key(document: Mapping[str, Any]) -> bool:
    """Whether anything a read-back could keep is shaped like a key: the workflow's name, any
    string anywhere in a block, its name and parameters, expressions and code included, and what
    the version keeps beside its blocks."""
    kept = [document.get("name"), document.get("nodes"), *_beside(document)]
    return any(KEY_SHAPE.search(text) for text in all_texts(kept))


@dataclass(frozen=True)
class _Walked:
    reached: frozenset[str]
    unapproved: tuple[str, ...]
    """The writes some path reaches with no yes, in the order the walk met them."""
    approved: frozenset[str]
    """The blocks some path reaches with a yes."""
    doubled: tuple[str, ...]


def _walk(flow: Flow, writes: frozenset[str]) -> _Walked:
    """Walks every path from every block a run can start from (`_starts`). A block n8n runs from
    inside another, as an agent's tool, is on every path its agent is on. A path has a yes only
    once it leaves an Ask for a yes by its Yes exit. An Ask for a yes turned off asks nobody, so
    it counts as absent, but a write turned off still counts as a write (ADR 0051)."""
    unapproved: dict[str, None] = {}
    doubled: dict[str, None] = {}
    seen: set[tuple[str, bool, bool]] = set()
    stack = [(name, False, False) for name in _starts(flow)]
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        name, approved, asked = state
        asks = _kind(flow, name) == "ask" and not flow.blocks[name].disabled
        if name in writes and not approved:
            unapproved[name] = None
        if asks and asked:
            doubled[name] = None
        stack.extend((inside, approved, asked) for by, inside in flow.run_by if by == name)
        for edge in flow.after(name):
            if asks:
                stack.append((edge.target, edge.exit == YES, True))
            else:
                stack.append((edge.target, approved, asked))
    return _Walked(
        frozenset(name for name, _, _ in seen),
        tuple(unapproved),
        frozenset(name for name, approved, _ in seen if approved),
        tuple(doubled),
    )


def _ours_writes(flow: Flow) -> frozenset[str]:
    return frozenset(block.name for block in flow.of_kind("write"))


def _n8ns_changes(flow: Flow) -> frozenset[str]:
    """n8n's own blocks that could change something, deny by default: every block but ours, a
    trigger or data block, or a read the class file names at a public address (`_quiet`). A
    trigger counts unless it changes nothing outside n8n (`n8n_blocks.LISTENS`), since one such
    as a Jira Trigger registers a webhook in its system as the workflow goes on. Any other block
    a run starts from runs nothing a run read. An agent's tool is one too."""
    started = set(_starts(flow))
    return frozenset(
        block.name
        for block in flow.blocks.values()
        if not _ours(block.type)
        and not _quiet(block)
        and (block.name not in started or n8n_blocks.registers_in(block.type) is not None)
    )


def _yes_before_writes(flow: Flow) -> Iterable[Finding]:
    """Each of our writes some path reaches with no Ask an Approver step is a risk note: it
    makes its changes with no approval on each run, or on the paths that skip the step (ADR 0061,
    section 4). n8n's own writes are noted as what the checker can't describe, and the deploy
    record names each with whether it is asked (`asked_before_writes`)."""
    walked = _walk(flow, _ours_writes(flow))
    for name in walked.unapproved:
        yield _found(
            "no_yes_before_write",
            name,
            f"“{name}”: some paths skip the Ask an Approver step."
            if name in walked.approved
            else f"“{name}” makes its changes with no approval on each run.",
        )
    for name in walked.doubled:
        yield _found(
            "second_yes", name, f"“{name}” asks for approval a second time on the same path."
        )


def _yes_leads_nowhere(flow: Flow) -> Iterable[Finding]:
    """An Ask an Approver step with nothing on its Yes exit: an Approver's yes would end the run
    there with nothing done, while the run waits for a change that never comes (walk 4, minor
    4)."""
    for name in (n for n in flow.blocks if asks(flow, n)):
        if not any(edge.exit == YES for edge in flow.after(name)):
            yield _found(
                "yes_leads_nowhere",
                name,
                f"“{name}”: its Yes exit leads nowhere, so when an Approver approves, the run "
                "ends with nothing done. Join the Yes exit to the step it guards.",
            )


def asks(flow: Flow, name: str) -> bool:
    """The block is an Ask an Approver step that is turned on."""
    return _kind(flow, name) == "ask" and not flow.blocks[name].disabled


def after_yes(flow: Flow, ask: str) -> frozenset[str]:
    """Every block reached from the step's Yes exit before another enabled step, a block n8n runs
    from inside one of them included, as an agent's tool."""
    reached: set[str] = set()
    stack = [edge.target for edge in flow.after(ask) if edge.exit == YES]
    while stack:
        name = stack.pop()
        if name in reached or asks(flow, name):
            continue
        reached.add(name)
        stack.extend(edge.target for edge in flow.after(name))
        stack.extend(inside for by, inside in flow.run_by if by == name)
    return frozenset(reached)


def unconnected(flow: Flow) -> tuple[str, ...]:
    """The blocks no path from a block n8n starts runs at reaches, in the document's order. A
    block turned off and a Sticky Note do nothing either way, so they are left out. Empty when
    nothing starts the workflow, which `nothing_starts` already says."""
    reached: set[str] = set()
    stack = [name for name, b in flow.blocks.items() if n8n_blocks.starts_runs(b.type)]
    if not stack:
        return ()
    while stack:
        name = stack.pop()
        if name in reached:
            continue
        reached.add(name)
        stack.extend(edge.target for edge in flow.after(name))
        stack.extend(inside for by, inside in flow.run_by if by == name)
    return tuple(
        name
        for name, block in flow.blocks.items()
        if name not in reached and not block.disabled and block.type != STICKY_NOTE
    )


def _not_connected(flow: Flow) -> Iterable[Finding]:
    """A block nothing connects to never runs, though the pages that describe the workflow would
    list it as a step (walk 7, S2-05)."""
    for name in unconnected(flow):
        yield _found(
            "block_not_connected",
            name,
            f"“{name}” is not connected to anything a run starts from, so it never runs. "
            "Connect it, or remove it.",
        )


def _proposed_after_the_step(flow: Flow) -> Iterable[Finding]:
    """A Propose a change after a step's Yes exit that reaches one of our writes before another
    step adds its change after the Approvers decided. They never see it, and the gateway refuses
    the write, so it fails closed: a risk note (DG-ASK, open point 4)."""
    writes = _ours_writes(flow)
    for ask in (name for name in flow.blocks if asks(flow, name)):
        after = after_yes(flow, ask)
        for name in (n for n in flow.blocks if n in after and _kind(flow, n) == "propose"):
            if writes & _reached_before_a_step(flow, name):
                yield _found(
                    "proposed_after_the_step",
                    name,
                    f"“{name}” proposes its change after “{ask}”, so the Approvers never see it "
                    "and the change is refused. Put it before the step.",
                )


def _reached_before_a_step(flow: Flow, start: str) -> frozenset[str]:
    reached: set[str] = set()
    stack = [edge.target for edge in flow.after(start)]
    while stack:
        name = stack.pop()
        if name in reached or asks(flow, name):
            continue
        reached.add(name)
        stack.extend(edge.target for edge in flow.after(name))
    return frozenset(reached)


_STRING = r"""(?:'([^'\\\n]*)'|"([^"\\\n]*)"|`([^`\\$\n]*)`)"""
READS_A_BLOCK: Final = re.compile(
    r"(?<![\w$])[$_](?:\(|node\b|items\b)|\$evaluateExpression\b|\$getWorkflowStaticData\b"
)
"""Where an expression or a Code block reads data that isn't its own input: another block's
output by name, in n8n's JavaScript ($) or Python (_), an expression built at run time, or what
the workflow saved between runs."""
BLOCK_NAMED: Final = re.compile(
    rf"[$_]\(\s*{_STRING}\s*\)"
    rf"|[$_]node\s*\[\s*{_STRING}\s*\]"
    r"|[$_]node\.([A-Za-z_$][\w$]*)"
    rf"|[$_]items\(\s*(?:{_STRING}\s*[,)]|\))"
)
"""One of those that names its block written out: $('Block'), $node["Block"], $node.Block or
$items('Block'), or $items() for the block's own input."""


def _blocks_read(text: str) -> Iterable[str | None]:
    """Each block the text reads by name, or None where the checker can't tell which. The
    checker works no JavaScript out, so a name built from parts reads as unknown."""
    for found in READS_A_BLOCK.finditer(text):
        named = BLOCK_NAMED.match(text, found.start())
        if named is None:
            yield None
        elif (name := next((g for g in named.groups() if g is not None), None)) is not None:
            yield name


def _reads_before_the_step(flow: Flow) -> Iterable[Finding]:
    """Yes passes on the items the Approvers saw, so a block after it acts on them only when it
    reads its own input, the step's, or a block's between them. One that reads a block from
    before the step, or one the checker can't name, would act on what nobody approved, so it
    stops the version (the Fable review of DG-ASK, major 2)."""
    readers: dict[str, None] = {}
    for ask in (name for name in flow.blocks if asks(flow, name)):
        after = after_yes(flow, ask)
        for name in after:
            texts = all_texts(flow.blocks[name].parameters)
            if any(read not in after | {ask} for text in texts for read in _blocks_read(text)):
                readers[name] = None
    for name in (name for name in flow.blocks if name in readers):
        yield _found(
            "reads_before_the_step",
            name,
            f"“{name}” reads data from before the approval step, so the Approvers wouldn’t see "
            "what it acts on. Take it from the step’s items instead.",
        )


def some_paths_skip(flow: Flow) -> frozenset[str]:
    """Our writes that some path reaches after an Ask an Approver step and another without it."""
    walked = _walk(flow, _ours_writes(flow))
    return frozenset(walked.unapproved) & walked.approved


@dataclass(frozen=True)
class WriteAsked:
    block: str
    asked: bool
    """Every path to it leaves an Ask an Approver step by its Yes exit."""
    ours: bool
    """Our Make the approved changes, whose writes the gateway checks. n8n's own write blocks
    never call our API, so the record names them for people only."""
    registers_in: str | None = None
    """For a trigger that registers itself in its system as the workflow goes on, that system
    (`n8n_blocks.registers_in`). Nothing asks before a run starts, so it is never asked."""


def asked_before_writes(document: Mapping[str, Any]) -> tuple[WriteAsked, ...]:
    """Each write in the document's order, ours and n8n's own (`_n8ns_changes`), and whether every
    path to it leaves an Ask an Approver step by its Yes exit, as a deploy record keeps it (ADR
    0061, section 4). Deny by default: a write is asked only when the walk reached it and no path
    reached it without a yes. Raises Unreadable for a document that is not an n8n workflow's
    shape."""
    flow = read_flow(document)
    ours, n8ns = _ours_writes(flow), _n8ns_changes(flow)
    walked = _walk(flow, ours | n8ns)
    return tuple(
        WriteAsked(
            block.name,
            block.name in walked.reached and block.name not in walked.unapproved,
            block.name in ours,
            None if block.name in ours else n8n_blocks.registers_in(block.type),
        )
        for block in flow.blocks.values()
        if block.name in ours | n8ns
    )


KNOWN_WRITES_RULE: Final = "0055-2026-12-06"
"""The rule `known_writes` follows, which a practice result keeps with the facts it was graded on.
Change it whenever that rule changes, so each result an older rule graded is tried again."""
LET_THROUGH_TYPES: Final = frozenset({"n8n-nodes-base.httpRequest", "n8n-nodes-base.code"})
"""n8n's HTTP Request and Code, by their exact types in any version. HTTP Request Tool and Code
Tool are other types."""


def known_writes(
    document: Mapping[str, Any], never_propose: frozenset[str] = frozenset()
) -> frozenset[str]:
    """The version's known write steps (ADR 0055, amended 6 Dec 2026): our Make the approved
    changes, our Propose a change, each Agent block unless its agent is one of `never_propose`,
    and every other block the deploy record names as a change (`asked_before_writes`) but those
    the amendment lets through (`_let_through`). A version with an Ask an Approver step and one
    of these is graded strictly. Where the agents that never propose aren't to hand, every Agent
    counts. Raises Unreadable for a document that is not an n8n workflow's shape."""
    return _known_writes(read_flow(document), never_propose)


def _known_writes(flow: Flow, never_propose: frozenset[str]) -> frozenset[str]:
    changes = _ours_writes(flow) | _n8ns_changes(flow)
    proposers = frozenset(name for name in flow.blocks if _proposes(flow, name, never_propose))
    return (changes - _let_through(flow, changes)) | proposers


def _not_checked_in_practice(flow: Flow, never_propose: frozenset[str]) -> Iterable[Finding]:
    """In a version graded as no write, a practice case passes a run that never reaches an Ask an
    Approver step, so one risk note names each block the amendment of 6 Dec 2026 lets through
    that a step guards. With no known write step, every change the deploy record names is let
    through. It reads the grader's own function, so the two never disagree."""
    if _known_writes(flow, never_propose):
        return
    guarded = {name for ask in flow.blocks if asks(flow, ask) for name in after_yes(flow, ask)}
    changes = _n8ns_changes(flow)
    names = [name for name in flow.blocks if name in changes and name in guarded]
    if names:
        wait = "waits" if len(names) == 1 else "wait"
        said = f"Practice doesn’t check that {quoted_names(names)} {wait} for approval."
        yield _found("not_checked_in_practice", None, said)


def _let_through(flow: Flow, changes: frozenset[str]) -> frozenset[str]:
    """Those of n8n's changes that are no known write step: HTTP Request, Code, a post with its
    place and words written out, and a trigger the record names only because it registers as the
    workflow goes on. A block turned off counts as the record counts it, whatever its type, so it
    is never let through. A type the image doesn't serve reads as a trigger only so the record
    fails closed, so it is never let through either."""
    started = set(_starts(flow))
    return frozenset(
        block.name
        for block in flow.blocks.values()
        if block.name in changes
        and not _ours(block.type)
        and not block.disabled
        and (block.type in LET_THROUGH_TYPES or _written_post(block) or _registers(block, started))
    )


def _registers(block: Block, started: set[str]) -> bool:
    """A trigger n8n serves, which the deploy record names only because it registers in its
    system as the workflow goes on, such as a Jira Trigger."""
    return (
        block.name in started
        and block.type in n8n_blocks.STARTS
        and n8n_blocks.registers_in(block.type) is not None
    )


CARRIES_FILES: Final = ("options.attachmentsUi", "additionalFields.attachments")
"""Where Gmail's and Outlook's sends take the run's files to attach."""
SELECTS: Final = frozenset({"select"})
"""A place parameter that only picks which other one names the place, as Slack's select picks
channelId or user."""


def _written_post(block: Block) -> bool:
    """One of n8n's own blocks set to an operation the class file classes as a post, with where
    it posts and what it says written out in the block, as the checker's notes on a post read
    them (`notice_place_expression`, `notice_words_expression`, `notice_words_unreadable`). A row
    that names no place or no words is one the checker can't read. Stricter than those notes (the
    Fable review of D3, minors 1 and 2): no parameter in the block holds an expression, it attaches
    none of the run's files, and it names a place and has words."""
    verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    if not isinstance(verdict, Runs) or verdict.on != "notice" or verdict.use is None:
        return False
    use = verdict.use
    parameters = block.parameters
    if not use.target or not use.text or not _literal(dict(parameters)):
        return False
    if any(_at_path(parameters, path) is not None for path in CARRIES_FILES):
        return False
    if not any(_filled(_at_path(parameters, p)) for p in use.target if p not in SELECTS):
        return False
    if not any(_filled(_words_at(parameters, path, use)) for path in use.text):
        return False
    return _said(parameters, use) not in (
        "notice_words_expression",
        "notice_words_unreadable",
    )


def _words_at(parameters: Mapping[str, JsonValue], path: str, use: Use) -> JsonValue:
    """What a post's words parameter says, decoded where it holds JSON in a string. Words that
    don't decode read as none."""
    value = _at_path(parameters, path)
    if path in use.encoded and isinstance(value, str):
        try:
            return cast(JsonValue, json.loads(value))
        except ValueError:
            return None
    return value


def _filled(value: JsonValue) -> bool:
    """Whether a parameter holds something: text that isn't blank, a number, or a resource
    locator, a list or an object with one of those in it."""
    match value:
        case bool() | None:
            return False
        case str():
            return bool(value.strip())
        case {"__rl": True, **rest}:
            return _filled(rest.get("value"))
        case dict():
            return any(_filled(v) for v in value.values())
        case list():
            return any(_filled(v) for v in value)
        case _:
            return True


def agents_named(document: Mapping[str, Any]) -> frozenset[str]:
    """The agents the version's Agent blocks name in plain strings: the only ones whose cards can
    change its grade, since every other Agent counts as one that may propose. None for a document
    that is not an n8n workflow's shape, which practice never grades."""
    try:
        flow = read_flow(document)
    except Unreadable:
        return frozenset()
    return frozenset(
        agent
        for name, block in flow.blocks.items()
        if _kind(flow, name) == "agent" and isinstance(agent := block.parameters.get("agent"), str)
    )


def never_proposes(known: KnownOptions | None) -> frozenset[str]:
    """The agents the platform knows and that never propose a change, from the checker's known
    options. Empty where that isn't known, so every Agent counts as one that may."""
    if known is None or known.proposes is None:
        return frozenset()
    return known.agents - known.proposes


PROPOSES: Final[frozenset[BlockKind]] = frozenset({"propose", "agent"})
"""Our blocks whose answers add changes to a run's proposal."""


def after_a_proposal(flow: Flow, never: frozenset[str] = frozenset()) -> frozenset[str]:
    """The enabled Ask an Approver steps that every path to them passes one of our blocks that
    adds to a run's proposal, turned on. A run that proposed nothing gives such a step nothing to
    ask about, as the release check's Version checker finding no new release. Deny by default: a
    step that some path reaches with no such block before it, or that no path reaches, is not one
    (walk 9, major M1). An Agent block whose agent is one of `never` doesn't count, as the
    safety checker's note asks. The deploy record counts every one."""
    seen: set[tuple[str, bool]] = set()
    stack = [(name, False) for name in _starts(flow)]
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        name, proposed = state
        onward = proposed or (_proposes(flow, name, never) and not flow.blocks[name].disabled)
        stack.extend((inside, onward) for by, inside in flow.run_by if by == name)
        stack.extend((edge.target, onward) for edge in flow.after(name))
    return frozenset(
        name
        for name in flow.blocks
        if asks(flow, name) and (name, True) in seen and (name, False) not in seen
    )


def _proposes(flow: Flow, name: str, never: frozenset[str]) -> bool:
    """An agent that isn't named by a plain string, such as a list or an object, counts as one
    that may propose (the Fable review of D3, minor 3)."""
    kind = _kind(flow, name)
    agent = flow.blocks[name].parameters.get("agent")
    return kind in PROPOSES and (
        kind != "agent" or not isinstance(agent, str) or agent not in never
    )


def _never_proposed(flow: Flow, known: KnownOptions) -> Iterable[Finding]:
    """A step the deploy record counts as after a proposal only for an Agent block whose agent the
    platform knows and never proposes a change. A run that comes that way proposes nothing, so
    the step asks nobody and its Yes exit never runs. A step that guards one of n8n's own changes
    asks on each run, so it is not one. It fails closed: a risk note (the Fable review of W11b,
    minor 5)."""
    changes = _n8ns_changes(flow)
    unasked = after_a_proposal(flow) - after_a_proposal(flow, never_proposes(known))
    for ask in (name for name in flow.blocks if name in unasked):
        if not after_yes(flow, ask) & changes:
            yield _found(
                "agent_never_proposes",
                ask,
                f"“{ask}” asks only when a run proposes a change, but the agents before it never "
                "do. So nobody is asked and the steps after Yes never run. Use an agent that "
                "proposes changes, or move the Agent block after this step.",
            )


def fed_by(document: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """Each of our writes by name, with each of our blocks that adds to a run's proposal on some
    path to it, in the document's order, as a deploy record keeps it (DG7). A write the record
    doesn't ask an Approver for makes only what these proposed."""
    flow = read_flow(document)
    into: dict[str, list[str]] = {}
    for edge in flow.edges:
        into.setdefault(edge.target, []).append(edge.source)
    for by, inside in flow.run_by:
        into.setdefault(inside, []).append(by)
    fed: dict[str, tuple[str, ...]] = {}
    for write in flow.of_kind("write"):
        before: set[str] = set()
        stack = list(into.get(write.name, ()))
        while stack:
            name = stack.pop()
            if name not in before:
                before.add(name)
                stack.extend(into.get(name, ()))
        fed[write.name] = tuple(
            b.name
            for b in flow.blocks.values()
            if b.name in before and _kind(flow, b.name) in PROPOSES
        )
    return fed


def _kind(flow: Flow, name: str) -> BlockKind | None:
    spec = flow.blocks[name].spec
    return None if spec is None else spec.kind


def block_id(key: str, name: str) -> str:
    """A block's id, the same every time for the same workflow and name."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"wab:{key}/{name}"))


def free_name(wanted: str, taken: set[str]) -> str:
    if wanted not in taken:
        return wanted
    number = 2
    while f"{wanted} {number}" in taken:
        number += 1
    return f"{wanted} {number}"


@dataclass(frozen=True)
class FixedForYou:
    """Code puts it right whenever it lays a workflow out."""

    added: str
    """What code made sure of, as the report's "Added by the platform" lists it."""


@dataclass(frozen=True)
class NeedsAnAnswer:
    """The person setting the workflow up answers it, in the chat or in n8n."""


@dataclass(frozen=True)
class NeedsASetting:
    """Someone allows it outside the workflow, where `where` says. Our API refuses it at run
    time whatever an approval says."""

    where: str


@dataclass(frozen=True)
class CantRun:
    """Nobody can clear it in the app. It needs a new ADR, or what its hold waits for."""


@dataclass(frozen=True)
class Note:
    """A risk note, not a stop: the version runs as it is, and the Approver reads it on Deploy to
    live's page under What looks risky (ADR 0061, section 5)."""


type Clears = FixedForYou | NeedsAnAnswer | NeedsASetting | CantRun | Note
"""Who clears a finding, which is also its fate: a Note runs, FixedForYou is put right whenever
code lays a version out and stops one that still breaks it, and every other stops."""


def added_on_settings(block_type: str) -> str | None:
    """The system an Admin adds on Settings, Systems for a block of this type, by the name the
    page gives it, or None when nobody can there, as for a system that signs in through an app
    the platform doesn't have yet (walk 4, minor 8)."""
    for system in CATALOGUE.values():
        if block_type.removesuffix("Tool") not in system.blocks:
            continue
        if isinstance(system.setup, Form | SignInForm):
            return system.name
        if sign_in_of(system) is not None:
            return f"{system.name} with a service account"
    return None


def _only_in_settings(kind: str) -> NeedsASetting:
    return NeedsASetting(
        f"Only the platform’s settings allow {kind}, and nobody can change them in the app. "
        "Ask the team that runs the platform."
    )


IN_THE_AGENT_LIBRARY = NeedsASetting("An Operator fixes it in the agent library.")
JIRA_PROJECTS = _only_in_settings("a Jira project")
"""Where a write may land (`wiring.jira_projects`). A Read reads any place its source's key
reaches (DG13)."""


@dataclass(frozen=True)
class FlagRow:
    what: str
    why: str
    """Why it matters."""
    passed: str
    """What the report says when no block breaks the rule."""
    clears: Clears
    passed_above: str | None = None
    """What it says in its place where an Ask an Approver step asks only above a number of
    records (ADR 0070, section 5), since `passed` would promise an Approver on every run."""


FLAG_RULES: Mapping[RuleId, FlagRow] = {
    "unreadable": FlagRow(
        "The checker can’t read it",
        "Nothing in it can be checked, so nobody can say what it does.",
        "The checker read the whole workflow.",
        NeedsAnAnswer(),
    ),
    "block_off": FlagRow(
        "Uses a block our n8n doesn’t load",
        "n8n can’t run a block it doesn’t load, so the workflow can’t run as it is.",
        "Every block loads in our n8n.",
        CantRun(),
    ),
    "block_held": FlagRow(
        "Uses a block that can’t run on this platform",
        "n8n loads it, but it could reach n8n’s own secrets or run a workflow nobody approved, "
        "so no approval lets it run here.",
        "No block is one this platform holds off.",
        CantRun(),
    ),
    "version_off": FlagRow(
        "Uses a version of a block nobody here has checked",
        "Nobody has checked what this version of the block does, and n8n runs it as it is.",
        "Every block is a version the platform has classed.",
        Note(),
    ),
    "picked_by_expression": FlagRow(
        "Does whatever the run’s data picks",
        "What the block does is known only when it runs, so nobody can check it first.",
        "Every block does one thing, written in the block.",
        Note(),
    ),
    "operation_off": FlagRow(
        "Does something the checker can’t describe",
        "It could change data, and n8n runs it as it is on every run. HTTP Request, Code and "
        "every block the checker doesn’t know meet this.",
        "The checker can describe what each block does.",
        Note(),
    ),
    "address_by_expression": FlagRow(
        "Reads an address the run’s data picks",
        "The run picks where it calls, so it could send what it read to any address. n8n still "
        "refuses the platform’s own addresses and private ones.",
        "Every address a block calls is written out in the block.",
        Note(),
    ),
    "platform_address": FlagRow(
        "Calls one of the platform’s own addresses",
        "It could reach the platform’s own services, such as its database, n8n or the cloud’s "
        "metadata, so no workflow may call them. Any other address works, a private one too.",
        "No block calls one of the platform’s own addresses.",
        CantRun(),
    ),
    "nothing_starts": FlagRow(
        "Nothing starts it",
        "It has no schedule and no Start from the Portal, so it never runs.",
        "A schedule or Start from the Portal starts it.",
        NeedsAnAnswer(),
    ),
    "no_error_workflow": FlagRow(
        "A stopped run isn’t reported",
        "Its failures don’t go to the platform’s error workflow, so a stopped run wouldn’t show.",
        "A stopped run is reported in the Portal.",
        FixedForYou("Added our error workflow, so a stopped run shows in the Portal."),
    ),
    "other_time_zone": FlagRow(
        "Runs on another time zone",
        "Its run times wouldn’t match the times the Portal shows.",
        "Runs on the team’s time zone.",
        FixedForYou("Set the team’s time zone."),
    ),
    "test_runs_not_kept": FlagRow(
        "checks aren’t kept",
        "n8n wouldn’t keep its checks, so nobody could look at one afterwards.",
        "n8n keeps its checks.",
        FixedForYou("Turned on keeping checks."),
    ),
    "progress_not_saved": FlagRow(
        "Progress isn’t saved",
        "n8n wouldn’t save each step, so a run couldn’t be linked to its record.",
        "n8n saves each step of a run.",
        FixedForYou("Turned on saved progress."),
    ),
    "tell_place": FlagRow(
        "Tells a place that isn’t one of the fixed ones",
        "Our Tell posts only to the team’s Teams channel, its email list, or both.",
        "Every Tell goes to one of the fixed places.",
        NeedsAnAnswer(),
    ),
    "notice_place_expression": FlagRow(
        "Posts wherever the run’s data says",
        "Where it posts is known only when it runs, so a run could post anywhere the key reaches.",
        "Every post goes to a place written in the block.",
        Note(),
    ),
    "notice_words_expression": FlagRow(
        "Posts words from what the run read",
        "The words are known only when it runs, and what a run reads could say anything.",
        "Every post’s words are written in the block.",
        Note(),
    ),
    "notice_words_unreadable": FlagRow(
        "Has words the checker can’t read",
        "Nobody can check what it would post.",
        "The checker read every post’s words.",
        Note(),
    ),
    "calls_everyone": FlagRow(
        "Calls out a whole channel",
        "Everyone in the channel is told, not only the people it is for.",
        "No post calls out a whole channel.",
        Note(),
    ),
    "no_platform_key": FlagRow(
        "Uses a system the platform has no key for",
        "The block runs only with a key the platform made, and there is none for this system.",
        "The platform has a key for every system a block uses.",
        CantRun(),
    ),
    "not_platform_key": FlagRow(
        "Doesn’t use the platform’s key",
        "Each of n8n’s blocks for a system runs with the key the platform made for that system.",
        "Every block uses the platform’s key for its system.",
        FixedForYou("Put the platform’s key on each of n8n’s blocks."),
    ),
    "key_not_made": FlagRow(
        "Uses a key the platform didn’t make",
        "In the platform’s n8n project a workflow could use any key kept there, a member’s too.",
        "No block uses a key the platform didn’t make.",
        FixedForYou("Put no other key on any block."),
    ),
    "key_for_other_block": FlagRow(
        "Uses a platform key made for another block",
        "A key goes only on the kind of block it was made for.",
        "Each key is on the kind of block it was made for.",
        FixedForYou("Put each key only on the kind of block it was made for."),
    ),
    "key_shaped": FlagRow(
        "Holds something shaped like a key",
        "Real keys never go into a workflow, since n8n holds none. A key goes on "
        "Settings, Systems.",
        "No block holds anything shaped like a key.",
        NeedsAnAnswer(),
    ),
    "runs_before_ours": FlagRow(
        "Runs before any of our steps",
        "Our first step records the run and checks its version. Before it, nothing is checked.",
        "One of our steps comes first, so every run is recorded.",
        FixedForYou("Added Record the run after each trigger, so every run is recorded."),
    ),
    "ours_set_to_go_on": FlagRow(
        "Goes on when one of our steps says stop",
        "Our steps stop the run when the platform says no, as for a paused workflow or a version "
        "that failed the check. Set to go on, the steps after it run anyway.",
        "Each of our steps stops the run when the platform says no.",
        NeedsAnAnswer(),
    ),
    "no_run_time": FlagRow(
        "Has no time to run",
        "Its schedule names no time, so it never runs on its own.",
        "Its schedule names a time.",
        NeedsAnAnswer(),
    ),
    "run_time_unshowable": FlagRow(
        "Runs at times the Portal can’t show",
        "n8n would pick part of the time itself, so nobody can see the next run to the minute.",
        "The Portal can show each next run.",
        Note(),
    ),
    "unknown_agent": FlagRow(
        "Names an agent card nobody saved",
        "Our platform refuses to run an agent it doesn’t know, whatever an approval says.",
        "Every agent is a saved card.",
        IN_THE_AGENT_LIBRARY,
    ),
    "unknown_agent_input": FlagRow(
        "Gives its agent an input the card doesn’t have",
        "Our platform refuses an input the card doesn’t have, whatever an approval says.",
        "Every agent gets only its own inputs.",
        IN_THE_AGENT_LIBRARY,
    ),
    "write_place_not_allowed": FlagRow(
        "Writes to a place the team hasn’t allowed",
        "Our platform refuses a write to a place that isn’t on the team’s list.",
        "Writes only to places the team allows.",
        JIRA_PROJECTS,
    ),
    "change_not_allowed": FlagRow(
        "Proposes a change the team hasn’t allowed",
        "Our platform refuses a change, or a place for it, that isn’t on the team’s list.",
        "Proposes only changes the team allows.",
        JIRA_PROJECTS,
    ),
    "no_yes_before_write": FlagRow(
        "Creates each ticket with no approval on each run",
        "Without Ask an Approver before it, nobody sees a ticket before it is made.",
        "An Approver is asked before each ticket is made.",
        Note(),
        "An Approver is asked before each ticket is made when a run holds more than {records}.",
    ),
    "second_yes": FlagRow(
        "Asks for approval twice on one path",
        "A path needs one approval before its write, and this one asks twice.",
        "No path asks for approval twice.",
        Note(),
    ),
    "yes_leads_nowhere": FlagRow(
        "An approval’s Yes leads nowhere",
        "After an Approver says yes, the run has no step to go on to, so it ends with nothing "
        "done.",
        "Each approval step’s Yes leads to the steps it guards.",
        NeedsAnAnswer(),
    ),
    "block_not_connected": FlagRow(
        "A block nothing connects to",
        "A block no path from a start reaches never runs, so the workflow does less than its "
        "steps say. Connect it, or remove it.",
        "Every block is connected to a start.",
        NeedsAnAnswer(),
    ),
    "proposed_after_the_step": FlagRow(
        "Proposes a change after the approval step",
        "The Approvers see only what was proposed before Ask an Approver. A change proposed after "
        "it is refused, so the run stops there.",
        "Each change is proposed before the approval step.",
        Note(),
    ),
    "reads_before_the_step": FlagRow(
        "Acts on data from before the approval step",
        "The Approvers see only the items that reach Ask an Approver. A step after it that reads "
        "an earlier block could act on what nobody approved.",
        "Each step after an approval takes its data from the items the Approvers saw.",
        NeedsAnAnswer(),
        "Each step after an approval step takes its data from that step’s own items.",
    ),
    "agent_never_proposes": FlagRow(
        "An approval step after an agent that never proposes",
        "This step asks only when a run proposes a change. The agent before it never does, so "
        "nobody approves and the steps after Yes never run.",
        "Every agent before an approval step can propose a change.",
        Note(),
    ),
    "not_checked_in_practice": FlagRow(
        "Practice doesn’t check that a step waits for approval",
        "A case passes even when the run never reaches the approval step.",
        "Practice checks that each step waits for approval.",
        Note(),
    ),
}
"""What each rule is, why it matters and who can clear it, in plain words (ADR 0051, section 2).
The workflow report reads it."""
