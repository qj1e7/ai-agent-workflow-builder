"""The mock setup (ADR 0054, section 4): the copy of one workflow version that a simulation runs
in the simulation n8n. Code builds it from the class file (node_classes.json), never the model.

Each block of the version gets one mode, which the setup records, so the results can say what a
simulation tried and what it did not:

- `ours`: one of our blocks. It calls the simulation gateway, which answers it from the scenario.
- `runs`: one of n8n's own blocks that starts a run, or moves or reshapes items, or HTTP Request or
  Code. It runs as it is.
- `mock`: one of n8n's own blocks for an outside system with a mock here. It runs against the
  mock, with a mock key of a type the platform's own key for that system has.
- `pinned`: any other block, such as one for a system with no mock here, or one doing what no mock
  answers. Its output is pinned, so it never runs, and its "not found" and "timeout" are never
  tried (ADR 0054, Upkeep). The pin is the scenario's own, or an item that says it was pinned. The
  version's own pinned output is never used, since it may be what a real run read. n8n keeps pins
  only until a run waits: once an Ask an Approver step is answered, it runs each block as it is
  (spiked on n8n 2.42.6, W16h A4). So in the copy each pinned block that isn't a start is a
  stand-in, a Code block that answers its pin and calls nothing. A start runs only before any
  wait, so it stays itself, with its pin.

Every block n8n could load gets a mode, so no block is refused (ADR 0061, DG12). The setup refuses
only a version it can't copy as it is: two blocks with one name, or pins for a block that runs.

HTTP Request runs only when its address is written out and its host is one of the simulation's
mocks, with no proxy and no pagination to send it on, so it can't call out even where the
simulation n8n has a way out. Any other is pinned. Code runs: it has no fetch, environment or files
in the external task runner, which holds no secret, and its one way out is n8n's request helper.
That rests on the runner and on the simulation's internal networks, which
scripts/simulation_isolation.py checks have no route out, beside n8n's SSRF protection, which
refuses a list of address ranges and lets the mocks' and the gateway's host names past (spike
DG-S2).

The copy names no key the version names. A block that runs against a mock names the mock key the
setup made in the simulation n8n, and every other block names none. Whatever a block's mode, what
the copy keeps of it goes to the simulation n8n, so it keeps only what n8n runs a block by, and
hides every key it can find there (P2): anything shaped like a key, anywhere; in n8n's own blocks,
a field, a header, a query or a body value under a name for a key, JSON written in a string
included; and, whole, a value sent with a request that it can't read, such as an expression other
than one plain reference. A version with a block named like a key is refused.

The setup reaches only the simulation n8n it is given, through that n8n's own API key. The
simulation gateway gives it the one it holds, at an address only the simulation's network has.
"""

import asyncio
import json
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, cast
from urllib.parse import urlsplit

from platform_api.orchestration.block_sources import CODE, HTTP_REQUEST
from platform_api.orchestration.key_shapes import HIDDEN, KEY_SHAPE
from platform_api.orchestration.n8n import N8nCredential, N8nWorkflow
from platform_api.orchestration.n8n_blocks import starts_runs
from platform_api.orchestration.node_classes import (
    NODE_CLASSES,
    OURS,
    Mock,
    Mocked,
    OnType,
    Pinned,
    Runs,
)
from platform_api.orchestration.platform_keys import KEYS
from platform_api.orchestration.workflow_check import PLAIN_REFERENCE

type Mode = Literal["ours", "runs", "mock", "pinned"]
type Items = Sequence[Mapping[str, Any]]

KEPT_SETTINGS = ("executionOrder", "timezone")
"""The version's settings the copy keeps. Its error workflow is the platform n8n's, and n8n runs
none for a run by hand anyway (ADR 0054, spike S3)."""
SIMULATION_SETTINGS = {"saveManualExecutions": True, "saveExecutionProgress": True}
"""So n8n keeps each block's run, which the grader reads (ADR 0054, spike S7)."""
MOCK_EMAIL = "simulation@simulation.example"
NOT_PINNABLE = "A scenario may pin only a block with no mock."
NO_SUCH_BLOCK = "The version has no block by this name."
NO_MOCK = "No practice system stands in for it, so practice used a stand-in answer."
NOT_ANSWERED = (
    "Its practice system can’t answer what it is set to do, so practice used a stand-in answer."
)
CALLS_OUT = "It calls a real address, so practice used a stand-in answer."
WRITTEN_OUT = re.compile(r"https?://([a-z0-9.-]+)(?::\d{1,5})?(?:[/?][^\s\\@#]*)?", re.IGNORECASE)
"""An address written out in full, with nothing in it that could read as another host to n8n."""
SENT_ON = ("proxy", "pagination")
"""HTTP Request's options that send it to an address other than the one written out."""
SLACK_HOST = "slack.com"
NAMED_LIKE_A_KEY = re.compile(
    r"token|secret|passw|pwd|api[-_]?key|authori[sz]ation|cookie|credential|signature|private"
    r"|(?:^|[-_.\s])(?:auth|key|sig|session|bearer)(?:$|[-_.\s])",
    re.IGNORECASE,
)
"""A parameter, pair or JSON field name whose value is a key, after camelCase is split."""
NO_KEY_FIELDS: Mapping[str, frozenset[str]] = {
    "n8n-nodes-base.jira": frozenset({"issueKey"}),
    "n8n-nodes-base.elasticSecurity": frozenset({"projectKey"}),
}
"""Text fields at the top of a block's parameters that the rule above reads as a key's but that
name a Jira ticket or project, by block type (contracts/n8n/catalogue.json). A copy keeps their
text with only what is shaped like a key hidden. Nowhere else, so the same name on a pair or a
JSON field a block sends still hides its value, in the scrubber and in the backstop."""
SENT = re.compile(r"header|query|body|^json", re.IGNORECASE)
"""A parameter of one of n8n's blocks that holds what it sends with a request."""
KEPT_ON_A_BLOCK = (
    "id",
    "name",
    "type",
    "typeVersion",
    "position",
    "parameters",
    "disabled",
    "webhookId",
    "onError",
    "continueOnFail",
    "alwaysOutputData",
    "executeOnce",
    "retryOnFail",
    "maxTries",
    "waitBetweenTries",
)
"""What the copy keeps of a block: what n8n runs it by. Notes, pinned output and the rest go."""
KEY_IN = "A value in “{block}” looks like a key. Put keys on Settings, Systems, not in a block."
KEY_IN_THE_WORKFLOW = (
    "A value in this workflow looks like a key. Put keys on Settings, Systems, not in a block."
)


@dataclass(frozen=True)
class MockKey:
    """A key the setup makes in the simulation n8n, of one credential type, for one mock."""

    kind: str
    """n8n's credential type, such as githubApi."""
    id: str
    """At most 16 characters, as n8n's public API takes one."""
    name: str
    data: Mapping[str, str] = field(repr=False)
    host: str
    """The host name its mock answers at in the simulation's network."""


@dataclass(frozen=True)
class BlockMode:
    """How the copy runs one block of the version."""

    block: str
    node_type: str
    mode: Mode
    mock: Mock | None = None
    """For a block that runs against a mock, which one."""
    why: str | None = None
    """For a pinned block, why no mock stands in for it."""


@dataclass(frozen=True)
class RefusedBlock:
    block: str
    node_type: str
    why: str
    kind: Literal["copy", "key"] = "copy"
    """`key` when the block holds a key, so the person is told in `why`'s own words."""


@dataclass(frozen=True)
class SetupRefused:
    """Every block the setup refused. It made nothing."""

    blocks: tuple[RefusedBlock, ...]


def _not_tried(blocks: Sequence[BlockMode]) -> tuple[str, ...]:
    return tuple(block.block for block in blocks if block.mode == "pinned")


@dataclass(frozen=True)
class MockSetup:
    document: dict[str, Any]
    """The copy, as n8n's public API takes a workflow."""
    blocks: tuple[BlockMode, ...]
    """Each block's mode, in the version's order."""
    keys: tuple[MockKey, ...]
    """The mock keys the copy names."""

    @property
    def not_tried(self) -> tuple[str, ...]:
        """The pinned blocks, whose failures no scenario can play."""
        return _not_tried(self.blocks)


@dataclass(frozen=True)
class Copied:
    """A copy the simulation n8n holds."""

    workflow_id: str
    blocks: tuple[BlockMode, ...]

    @property
    def not_tried(self) -> tuple[str, ...]:
        return _not_tried(self.blocks)


def mock_keys(
    github_url: str | None,
    jira_url: str | None,
    slack_token: str | None,
    made_up: Callable[[], str] = lambda: secrets.token_hex(20),
) -> dict[str, MockKey]:
    """The mock keys, by credential type, for each mock this simulation n8n reaches. A mock with
    no address here gets none, so its blocks are pinned. Every secret in them is made up here,
    but mock Slack's, which takes only the key its stack made up at its start. Mock Slack has no
    address field: n8n's Slack block always calls slack.com, which the simulation's network names
    mock Slack (ADR 0054, spike S2)."""
    keys: list[MockKey] = []
    if github_url:
        github = {"server": github_url, "accessToken": made_up()}
        host = _host(github_url)
        keys.append(MockKey("githubApi", "sim-mock-github", "Mock GitHub", github, host))
    if jira_url:
        cloud = {"domain": jira_url, "email": MOCK_EMAIL, "apiToken": made_up()}
        host = _host(jira_url)
        keys.append(MockKey("jiraSoftwareCloudApi", "sim-mock-jira", "Mock Jira", cloud, host))
        pat = {"domain": jira_url, "personalAccessToken": made_up()}
        keys.append(MockKey("jiraSoftwareServerPatApi", "sim-mock-jirapat", "Mock Jira", pat, host))
    if slack_token:
        slack = {"accessToken": slack_token}
        keys.append(MockKey("slackApi", "sim-mock-slack", "Mock Slack", slack, SLACK_HOST))
    return {key.kind: key for key in keys}


def practice_hosts(keys: Mapping[str, MockKey]) -> tuple[str, ...]:
    """The hosts the mocks answer at that only the simulation's network has, which a block that
    goes live can't reach: every mock key's, but mock Slack's, which that network gives Slack's
    own name. The one list of the sandbox's practice addresses."""
    return tuple(sorted({key.host for key in keys.values() if key.host != SLACK_HOST}))


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def plan_copy(
    version: Mapping[str, Any], keys: Mapping[str, MockKey], pins: Mapping[str, Items]
) -> MockSetup | SetupRefused:
    """The copy of a version, as n8n's public API keeps a workflow, with a mode for each block.
    `pins` is a scenario's own output for blocks with no mock, by block name (PR 5 fills it). The
    version is left as it is."""
    blocks: list[BlockMode] = []
    nodes: list[dict[str, Any]] = []
    refused: list[RefusedBlock] = []
    used: dict[str, MockKey] = {}
    hosts = frozenset(key.host for key in keys.values())
    for node in cast(list[Mapping[str, Any]], version.get("nodes") or []):
        name, node_type = str(node.get("name")), str(node.get("type"))
        if KEY_SHAPE.search(name):
            refused.append(RefusedBlock(HIDDEN, node_type, KEY_IN_THE_WORKFLOW, "key"))
            continue
        if any(block.block == name for block in blocks):
            refused.append(RefusedBlock(name, node_type, f"Two blocks share the name “{name}”."))
            continue
        mode, key = _mode(name, node_type, node, keys, hosts)
        blocks.append(mode)
        nodes.append(_copied(node, mode, key))
        if key is not None:
            used[key.kind] = key
    modes = {block.block: block for block in blocks}
    for name in pins:
        found = modes.get(name)
        if found is None:
            refused.append(RefusedBlock(name, "", NO_SUCH_BLOCK))
        elif found.mode != "pinned":
            refused.append(RefusedBlock(name, found.node_type, NOT_PINNABLE))
    if refused:
        return SetupRefused(tuple(refused))
    settings = cast(Mapping[str, Any], version.get("settings") or {})
    document: dict[str, Any] = {
        "name": _hidden(version.get("name"), by_name=False),
        "nodes": nodes,
        "connections": deepcopy(cast(Mapping[str, Any], version.get("connections") or {})),
        "settings": {
            **{
                key: _hidden(settings[key], by_name=False)
                for key in KEPT_SETTINGS
                if key in settings
            },
            **SIMULATION_SETTINGS,
        },
    }
    left = keys_left(document)
    if left:
        return SetupRefused(left)
    pinned: dict[str, Any] = _hidden(_pins(blocks, pins), by_name=False)
    if pinned:
        document["pinData"] = pinned
        linked = _linked_into(document["connections"])
        stood_in = {
            b.block
            for b in blocks
            if b.mode == "pinned" and (b.block in linked or not starts_runs(b.node_type))
        }
        document["nodes"] = [
            _stand_in(n, pinned[n["name"]]) if n["name"] in stood_in else n for n in nodes
        ]
    return MockSetup(document, tuple(blocks), tuple(used.values()))


def _linked_into(connections: Mapping[str, Any]) -> frozenset[str]:
    """Every block a link of any kind leads into. A pinned block with one is a stand-in, a start
    too: n8n polls a poll block wherever it sits, so only a start no link leads into runs before
    any wait, while its pin holds (Fable m4)."""
    found: set[str] = set()
    for outputs in connections.values():
        if not isinstance(outputs, dict):
            continue
        for lists in cast(Mapping[str, object], outputs).values():
            for links in cast(list[object], lists) if isinstance(lists, list) else ():
                for link in cast(list[object], links) if isinstance(links, list) else ():
                    target = (
                        cast(Mapping[str, object], link).get("node")
                        if isinstance(link, dict)
                        else None
                    )
                    if isinstance(target, str):
                        found.add(target)
    return frozenset(found)


STAND_IN_KEEPS = ("id", "name", "position", "disabled")
"""What a stand-in keeps of the block it stands in for: what places it, and whether it is off, as
n8n passes a run's items through a block that is off."""


def _stand_in(copied: Mapping[str, Any], items: object) -> dict[str, Any]:
    """A Code block in the place of a pinned block, which returns the pin's items: none of the
    block's own settings, address or key, so it calls nothing even where n8n drops the pin."""
    kept = {name: copied[name] for name in STAND_IN_KEEPS if name in copied}
    answer = json.dumps(items, ensure_ascii=True)
    return {**kept, "type": CODE, "typeVersion": 2, "parameters": {"jsCode": f"return {answer};"}}


def _mode(
    name: str,
    node_type: str,
    node: Mapping[str, Any],
    keys: Mapping[str, MockKey],
    hosts: frozenset[str],
) -> tuple[BlockMode, MockKey | None]:
    parameters = cast(Mapping[str, object], node.get("parameters") or {})
    if node_type == CODE:
        return BlockMode(name, node_type, "runs"), None
    if node_type == HTTP_REQUEST:
        if _calls_a_mock(parameters, hosts):
            return BlockMode(name, node_type, "runs"), None
        return BlockMode(name, node_type, "pinned", why=CALLS_OUT), None
    entry = NODE_CLASSES.entry(node_type)
    if not isinstance(entry, OnType):
        return BlockMode(name, node_type, "pinned", why=NO_MOCK), None
    runs = isinstance(NODE_CLASSES.verdict(node_type, node.get("typeVersion"), parameters), Runs)
    match entry.simulated:
        case Pinned(why=why):
            return BlockMode(name, node_type, "pinned", why=why), None
        case Mocked() if not runs:
            return BlockMode(name, node_type, "pinned", why=NOT_ANSWERED), None
        case None if not runs:
            return BlockMode(name, node_type, "pinned", why=NO_MOCK), None
        case None:
            mode: Mode = "ours" if node_type.startswith(OURS) else "runs"
            return BlockMode(name, node_type, mode), None
        case Mocked(mock=mock):
            key = _mock_key(mock, parameters, keys)
            if key is None:
                said = KEYS[mock].said
                why = f"The practice {said} isn’t running here, so practice used a stand-in answer."
                return BlockMode(name, node_type, "pinned", why=why), None
            return BlockMode(name, node_type, "mock", mock=mock), key


def _calls_a_mock(parameters: Mapping[str, object], hosts: frozenset[str]) -> bool:
    url = parameters.get("url")
    written = WRITTEN_OUT.fullmatch(url) if isinstance(url, str) else None
    options = parameters.get("options")
    sent_on = isinstance(options, Mapping) and any(o in options for o in SENT_ON)
    return written is not None and written.group(1).lower() in hosts and not sent_on


def _mock_key(
    mock: Mock, parameters: Mapping[str, object], keys: Mapping[str, MockKey]
) -> MockKey | None:
    """The mock key of the type the block asks for, else of the type n8n asks for by default, as
    the platform's own key goes on the block (platform_keys.attach_keys)."""
    spec = KEYS[mock]
    kinds = [kind for kind in spec.by_kind if kind in keys]
    for wanted in (parameters.get(spec.picks, spec.picked), spec.picked):
        for kind in kinds:
            if spec.by_kind[kind] == wanted:
                return keys[kind]
    return keys[kinds[0]] if kinds else None


def kept_of(node: Mapping[str, Any]) -> dict[str, Any]:
    """What a copy keeps of a block, for a simulation or for editing in the sandbox: the fields
    n8n runs it by, with every key the scrubber finds hidden."""
    ours = str(node.get("type")).startswith(OURS)
    kept = {
        field_name: _hidden(node[field_name], by_name=field_name == "parameters" and not ours)
        for field_name in KEPT_ON_A_BLOCK
        if field_name in node
    }
    for name, text in _no_key_fields(node).items():
        kept["parameters"][name] = KEY_SHAPE.sub(HIDDEN, text)
    return kept


def _no_key_fields(node: Mapping[str, Any]) -> dict[str, str]:
    """The block's text fields that NO_KEY_FIELDS names, as written."""
    parameters = node.get("parameters")
    if not isinstance(parameters, Mapping):
        return {}
    named = cast(Mapping[str, object], parameters)
    fields = NO_KEY_FIELDS.get(str(node.get("type")), frozenset())
    return {name: text for name in fields if isinstance(text := named.get(name), str)}


def _copied(node: Mapping[str, Any], mode: BlockMode, key: MockKey | None) -> dict[str, Any]:
    copied = kept_of(node)
    if key is None or mode.mock is None:
        return copied
    spec = KEYS[mode.mock]
    copied["credentials"] = {key.kind: {"id": key.id, "name": key.name}}
    parameters = copied.setdefault("parameters", {})
    # It picks only which credential type the block asks for. What the block does was classed
    # above and stays as it is.
    if parameters.get(spec.picks, spec.picked) != spec.by_kind[key.kind]:
        parameters[spec.picks] = spec.by_kind[key.kind]
    return copied


def _hidden(value: object, *, by_name: bool, sent: bool = False, in_json: bool = False) -> Any:
    """The value with every key it holds hidden. Anything shaped like a key, always. With
    `by_name`, for one of n8n's blocks: a field whose name is one for a key, the value of a name
    and value pair or of a JSON field whose name is one, and, when `sent` with a request, a value
    it can't read. Our blocks' own names, such as an Agent's inputs, are left as they are."""
    match value:
        case str() if by_name:
            return _hidden_text(value, sent=sent)
        case str():
            return KEY_SHAPE.sub(HIDDEN, value)
        case Mapping():
            pairs = cast(Mapping[object, object], value)
            hidden: dict[object, object] = {}
            for name, inner in pairs.items():
                plain = not isinstance(inner, Mapping | list)
                named = isinstance(name, str) and _named_like_a_key(name)
                within = sent or (isinstance(name, str) and SENT.search(name) is not None)
                if by_name and plain and named:
                    hidden[name] = HIDDEN
                else:
                    nested = cast(object, inner)
                    hidden[name] = _hidden(nested, by_name=by_name, sent=within, in_json=in_json)
            if by_name and _a_pair(pairs) and not _read_as_written(pairs["name"]):
                hidden["value"] = HIDDEN
            return hidden
        case list():
            items = cast(list[object], value)
            return [_hidden(v, by_name=by_name, sent=sent, in_json=in_json) for v in items]
        case _:
            return value


def _hidden_text(text: str, *, sent: bool) -> str:
    """A string of one of n8n's blocks. JSON in it, also after the = of an expression, is read and
    its keys hidden. A value sent with a request that is any other expression than one plain
    reference, or JSON that doesn't parse, is hidden whole, since a key there may take a form no
    shape finds."""
    expression = text.startswith("=")
    if expression and PLAIN_REFERENCE.fullmatch(text):
        return text
    inner = text[1:] if expression else text
    parsed = _json(inner)
    if parsed is not None:
        read = json.dumps(_hidden(parsed, by_name=True, sent=True, in_json=True))
        return f"={read}" if expression else read
    unread = expression or inner.lstrip().startswith(("{", "["))
    return HIDDEN if sent and unread else KEY_SHAPE.sub(HIDDEN, text)


def _a_pair(pairs: Mapping[object, object]) -> bool:
    """A name and value pair, as a block's headers, query, body and fields hold them."""
    return "name" in pairs and "value" in pairs


def _read_as_written(name: object) -> bool:
    """A pair's name that is a plain literal and no name for a key, so its value may be kept."""
    return (
        isinstance(name, str)
        and not name.startswith("=")
        and KEY_SHAPE.search(name) is None
        and not _named_like_a_key(name)
    )


def keys_left(document: Mapping[str, Any], *, names: bool = True) -> tuple[RefusedBlock, ...]:
    """The backstop: the copy read again whole, after the scrubber, so any key it left refuses the
    version rather than reach the sandbox n8n. A key is anything shaped like one, in a name or a
    value, and with `names`, in one of n8n's blocks, a plain value under a name for a key."""
    left: list[RefusedBlock] = []
    for node in cast(list[Mapping[str, Any]], document["nodes"]):
        name, node_type = str(node.get("name")), str(node.get("type"))
        if KEY_SHAPE.search(name):
            left.append(RefusedBlock(HIDDEN, node_type, KEY_IN_THE_WORKFLOW, "key"))
        elif _block_holds_a_key(node, by_name=names and not node_type.startswith(OURS)):
            left.append(RefusedBlock(name, node_type, KEY_IN.format(block=name), "key"))
    links = cast(Mapping[str, object], document["connections"])
    for source, targets in links.items():
        if KEY_SHAPE.search(source):
            left.append(RefusedBlock(HIDDEN, "", KEY_IN_THE_WORKFLOW, "key"))
        elif _holds_a_key(targets, by_name=False):
            left.append(RefusedBlock(source, "", KEY_IN.format(block=source), "key"))
    if _holds_a_key({k: v for k, v in document.items() if k not in ("nodes", "connections")}):
        left.append(RefusedBlock(HIDDEN, "", KEY_IN_THE_WORKFLOW, "key"))
    return tuple(left)


def _block_holds_a_key(node: Mapping[str, Any], *, by_name: bool) -> bool:
    """`_holds_a_key` for a block, with each field NO_KEY_FIELDS names read by its shape alone."""
    fields = _no_key_fields(node)
    if not fields:
        return _holds_a_key(node, by_name=by_name)
    parameters = cast(Mapping[str, object], node["parameters"])
    rest = {**node, "parameters": {k: v for k, v in parameters.items() if k not in fields}}
    return _holds_a_key(rest, by_name=by_name) or _holds_a_key(list(fields.values()))


def _holds_a_key(value: object, *, by_name: bool = False) -> bool:
    match value:
        case str():
            return KEY_SHAPE.search(value) is not None
        case Mapping():
            pairs = cast(Mapping[object, object], value)
            for name, inner in pairs.items():
                if isinstance(name, str) and KEY_SHAPE.search(name):
                    return True
                named = by_name and isinstance(name, str) and _named_like_a_key(name)
                if (named and _plain(inner)) or _holds_a_key(inner, by_name=by_name):
                    return True
            unread = _a_pair(pairs) and not _read_as_written(pairs["name"])
            return by_name and unread and _plain(pairs["value"])
        case list():
            return any(_holds_a_key(v, by_name=by_name) for v in cast(list[object], value))
        case _:
            return False


def _plain(value: object) -> bool:
    """A value a key could be: written text other than the hidden mark, or a number."""
    if isinstance(value, str):
        return value not in ("", HIDDEN)
    return isinstance(value, int | float) and not isinstance(value, bool)


def _named_like_a_key(name: str) -> bool:
    return NAMED_LIKE_A_KEY.search(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)) is not None


def _json(text: str) -> object | None:
    """A JSON object or list written in a string, as HTTP Request's JSON headers, query and body
    hold one. None for anything else."""
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        parsed: object = json.loads(text)
    except ValueError:
        return None
    return cast(object, parsed) if isinstance(parsed, Mapping | list) else None


def _pins(blocks: Sequence[BlockMode], scenario: Mapping[str, Items]) -> dict[str, Any]:
    """Output for each pinned block: the scenario's, which comes from a scrubbed recorded sample
    (recorded_samples.py), else an item that says it was pinned. No pin the version holds is
    used, as it may be a real run's output, and each block with a mock runs."""
    pins: dict[str, Any] = {}
    for block in blocks:
        if block.mode != "pinned":
            continue
        if block.block in scenario:
            pins[block.block] = [{"json": dict(item)} for item in scenario[block.block]]
        else:
            pins[block.block] = [{"json": {"pinned": block.why}}]
    return pins


class SimulationN8n(Protocol):
    """The simulation n8n, as N8nApi reaches it with that n8n's own API key."""

    async def personal_project(self) -> str: ...

    async def delete_credential(self, credential_id: str) -> None: ...

    async def create_credential(
        self, credential_id: str, name: str, kind: str, data: Mapping[str, str], project_id: str
    ) -> N8nCredential: ...

    async def create(self, document: Mapping[str, Any]) -> N8nWorkflow: ...


class MockSetups:
    """Makes each version's copy in the simulation n8n. It makes each mock key there once a
    process, and first removes any key with its id, which an earlier process may have made with
    other made-up values."""

    def __init__(self, n8n: SimulationN8n, keys: Mapping[str, MockKey]) -> None:
        self._n8n = n8n
        self._keys = dict(keys)
        self._made: set[str] = set()
        self._lock = asyncio.Lock()

    @property
    def practice_hosts(self) -> tuple[str, ...]:
        return practice_hosts(self._keys)

    def modes(self, version: Mapping[str, Any]) -> tuple[BlockMode, ...] | SetupRefused:
        """How a copy would run each block of the version, without making anything."""
        setup = plan_copy(version, self._keys, {})
        return setup if isinstance(setup, SetupRefused) else setup.blocks

    async def copy(
        self, version: Mapping[str, Any], pins: Mapping[str, Items]
    ) -> Copied | SetupRefused:
        setup = plan_copy(version, self._keys, pins)
        if isinstance(setup, SetupRefused):
            return setup
        async with self._lock:
            missing = [key for key in setup.keys if key.id not in self._made]
            if missing:
                project = await self._n8n.personal_project()
                for key in missing:
                    await self._n8n.delete_credential(key.id)
                    await self._n8n.create_credential(key.id, key.name, key.kind, key.data, project)
                    self._made.add(key.id)
        made = await self._n8n.create(setup.document)
        return Copied(made.id, setup.blocks)
