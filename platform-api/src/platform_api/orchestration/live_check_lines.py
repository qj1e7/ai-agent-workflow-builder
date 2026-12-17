"""A version's write lines: each write its n8n document makes, as the live check asks about it
(ADR 0067, section 2).

- Our Propose a change, made by Make the approved changes, is a new Jira ticket in the project
  its place names, of the issue type the platform's settings name (JIRA_ISSUE_TYPE), asked by
  name as the writer account. It sends the project, summary, issue type and labels, and the
  description when its details aren't empty, as the write does (jira_rest.create_issue).
- Our Agent, made by Make the approved changes, is the same new Jira ticket in the project its
  Jira project input names, where the card's write lands (cards.card_bindings). The agent writes
  its details while the run runs, so the description is that part. Which card writes isn't in the
  document, so each agent counts as one that may, and one that names no Jira project is Not
  checked.
- n8n's Jira block creating an issue is a new Jira ticket in the project and of the issue type it
  names by id, asked with Jira's System key. Its settings map to Jira's field ids.
- n8n's Confluence block updating or appending to a page names the page by its id, and creating a
  page names its space.
- Every other change of n8n's Jira or Confluence block, a write to any other system, and HTTP
  Request sending anything but a read, say Not checked. Reads and notices make no line.

A value set while the run runs can't be checked first. In the project, the issue type, the page
or the space, it makes the whole line Not checked. Anywhere else only that part is.

A deploy record keeps its version's lines as JSON (`lines_json`, builder.deploys.live_lines), so
every later check reads the set its press had (`line_of`).

Pure."""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, cast, get_args

from platform_api.jira_format import json_list, json_object
from platform_api.orchestration import live_check_words as words
from platform_api.orchestration.node_classes import NODE_CLASSES, Off, OnType, Runs
from platform_api.orchestration.system_catalogue import CATALOGUE, CONFLUENCE_CLOUD
from platform_api.orchestration.workflow_check import Block, read_flow

PROPOSE: Final = "CUSTOM.wabProposeChange"
AGENT: Final = "CUSTOM.wabAgent"
PROJECT_INPUT: Final = "Jira project"
"""The agent's input that names where its new tickets go, as a card's Jira tool names it."""
MAKE: Final = "CUSTOM.wabMakeApprovedChanges"
JIRA: Final = "n8n-nodes-base.jira"
CONFLUENCE: Final = "n8n-nodes-base.confluence"
CONFLUENCES: Final = frozenset({CONFLUENCE, f"{CONFLUENCE}Tool"})
"""n8n's own Confluence blocks, the one its agent uses as a tool included."""
HTTP_REQUEST: Final = "n8n-nodes-base.httpRequest"
HTTP_REQUESTS: Final = frozenset({HTTP_REQUEST, f"{HTTP_REQUEST}Tool"})
"""n8n's HTTP Request, the one its agent uses as a tool included."""
NEW_TICKET: Final = "jira.create_ticket"
ANY_CUSTOM_FIELD: Final = "customfield_*"
"""In `maybe`: a custom field whose id is set while the run runs, so it may be any of them."""

OURS_SENDS: Final = frozenset({"project", "issuetype", "summary", "labels"})
"""What our block always sends (jira_rest.create_issue): labels carry the write label."""
N8N_SENDS: Final = frozenset({"project", "issuetype", "summary"})
N8N_FIELDS: Final[Mapping[str, str]] = {
    "assignee": "assignee",
    "description": "description",
    "componentIds": "components",
    "labels": "labels",
    "serverLabels": "labels",
    "parentIssueKey": "parent",
    "priority": "priority",
    "reporter": "reporter",
}
"""n8n's Jira block's additional fields, by the Jira field each one sets."""
READS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
CONFLUENCE_DEFAULTS: Final[Mapping[str, str]] = {
    "page": "create",
    "attachment": "getMany",
    "search": "query",
    "space": "getMany",
}
"""n8n's Confluence block's operation for each resource when it leaves it out."""
CONFLUENCE_READS: Final = frozenset(
    {
        ("page", "get"),
        ("page", "getComments"),
        ("page", "getLabels"),
        ("page", "getManyByLabel"),
        ("attachment", "getMany"),
        ("search", "query"),
        ("space", "get"),
        ("space", "getMany"),
    }
)
ADDS_AND_EDITS_PAGES: Final = "write:page:confluence"
CONFLUENCE_NEEDS: Final[Mapping[tuple[str, str], str]] = {
    ("page", "create"): ADDS_AND_EDITS_PAGES,
    ("page", "update"): ADDS_AND_EDITS_PAGES,
    ("page", "append"): ADDS_AND_EDITS_PAGES,
    ("page", "delete"): "delete:page:confluence",
    ("page", "addComment"): "write:comment:confluence",
    ("page", "deleteComment"): "delete:comment:confluence",
    ("page", "addLabels"): "write:label:confluence",
    ("page", "removeLabel"): "write:label:confluence",
    ("attachment", "upload"): "write:attachment:confluence",
    ("attachment", "delete"): "delete:attachment:confluence",
}
"""The access Atlassian asks for each change n8n's Confluence block makes, by its docs and the
scopes n8n's own sign-in asks for (n8n 2.42.6)."""
PAGE_IN_LINK: Final = re.compile(r"/pages/(?:edit-v2/)?([0-9]{1,20})(?:[/?#]|$)")
DIGITS: Final = re.compile(r"[0-9]{1,20}")
SYSTEM_OF: Final[Mapping[str, str]] = {
    node_type: system.name for system in CATALOGUE.values() for node_type in system.blocks
}

type AsksAs = Literal["writer", "system_key"]
type AskedBy = Literal["name", "id"]


@dataclass(frozen=True)
class JiraNewTicket:
    """A new Jira ticket, as one block or more create it."""

    blocks: tuple[str, ...]
    asks_as: AsksAs
    """The account that makes the write: the writer for our block, Jira's System key for n8n's."""
    project: str
    """A project key for our block, an id for n8n's."""
    issue_type: str
    by: AskedBy
    sends: frozenset[str]
    """The Jira field ids the write sends."""
    maybe: frozenset[str] = frozenset()
    """Fields the write sends or not as the run decides, which are neither missing nor extra."""
    not_checked: tuple[str, ...] = ()
    """Those parts, in words."""
    system: str = field(default="Jira", init=False)


@dataclass(frozen=True)
class ConfluencePage:
    """A Confluence page a block updates or appends to, by its id."""

    blocks: tuple[str, ...]
    page_id: str
    system: str = field(default="Confluence", init=False)


@dataclass(frozen=True)
class ConfluenceSpace:
    """A Confluence space a block adds pages to."""

    blocks: tuple[str, ...]
    space: str
    system: str = field(default="Confluence", init=False)


@dataclass(frozen=True)
class NotCheckedLine:
    blocks: tuple[str, ...]
    system: str
    words: str
    needs: tuple[str, ...] = ()
    """The access at the system's provider the change needs, for a system that signs in."""


type WriteLine = JiraNewTicket | ConfluencePage | ConfluenceSpace | NotCheckedLine


def write_lines(document: Mapping[str, Any], issue_type: str) -> tuple[WriteLine, ...]:
    """Each write of the document, in its blocks' order, with the same write of two blocks as one
    line. `issue_type` is JIRA_ISSUE_TYPE. Raises workflow_check.Unreadable for a document that
    isn't an n8n workflow's shape."""
    flow = read_flow(document)
    on = [block for block in flow.blocks.values() if not block.disabled]
    made = any(block.type == MAKE for block in on)
    found: dict[WriteLine, list[str]] = {}
    for block in on:
        for line in _lines(block, issue_type, made):
            found.setdefault(_named(line, ()), []).extend(line.blocks)
    return tuple(_named(line, tuple(names)) for line, names in found.items())


def _named(line: WriteLine, blocks: tuple[str, ...]) -> WriteLine:
    match line:
        case JiraNewTicket():
            return JiraNewTicket(
                blocks,
                line.asks_as,
                line.project,
                line.issue_type,
                line.by,
                line.sends,
                line.maybe,
                line.not_checked,
            )
        case ConfluencePage():
            return ConfluencePage(blocks, line.page_id)
        case ConfluenceSpace():
            return ConfluenceSpace(blocks, line.space)
        case NotCheckedLine():
            return replace(line, blocks=blocks)


def _lines(block: Block, issue_type: str, made: bool) -> Iterable[WriteLine]:
    """A block's own line, and one for Confluence when it carries the sign-in's key and isn't
    n8n's own Confluence block. That one takes the place of an own line nobody checks."""
    line = _line(block, issue_type, made)
    needs = () if block.type in CONFLUENCES else tuple(sorted(_block_needs(block)))
    if line is not None and not (needs and isinstance(line, NotCheckedLine)):
        yield line
    if needs:
        carried = _not_checked(block, "Confluence", words.MAY_CHANGE_CONFLUENCE)
        yield replace(carried, needs=needs)


def _line(block: Block, issue_type: str, made: bool) -> WriteLine | None:
    if block.type == PROPOSE:
        return _ours(block, issue_type) if made else None
    if block.type == AGENT:
        return _agent(block, issue_type) if made else None
    if block.type == JIRA:
        return _n8n_jira(block)
    if block.type in CONFLUENCES:
        line = _confluence(block)
        if isinstance(line, NotCheckedLine):
            return replace(line, needs=tuple(sorted(_block_needs(block))))
        return line
    if block.type == HTTP_REQUEST:
        if _call_changes(block.version, block.parameters) is False:
            return None
        return _not_checked(block, "the address it calls", words.OTHER_SYSTEM)
    return _other_system(block)


def _ours(block: Block, issue_type: str) -> WriteLine:
    action = block.parameters.get("action")
    if action != NEW_TICKET:
        system = "Jira" if isinstance(action, str) and action.startswith("jira.") else "a system"
        template = words.OTHER_JIRA_CHANGE if system == "Jira" else words.OTHER_SYSTEM
        return _not_checked(block, system, template)
    project = block.parameters.get("place")
    if not isinstance(project, str) or not project or _expression(project):
        return _set_while_running(block, "Jira", "Jira project")
    body = block.parameters.get("body")
    sends, maybe, parts = set(OURS_SENDS), set[str](), list[str]()
    if isinstance(body, str) and _expression(body):
        maybe.add("description")
        parts.append(_part(words.SHOWN_NAMES["description"]))
    elif isinstance(body, str) and body:
        sends.add("description")
    return JiraNewTicket(
        (block.name,),
        "writer",
        project,
        issue_type,
        "name",
        frozenset(sends),
        frozenset(maybe),
        tuple(parts),
    )


def _agent(block: Block, issue_type: str) -> WriteLine:
    projects = [
        found.get("value")
        for row in json_list(json_object(block.parameters.get("inputs")).get("input"))
        if (found := json_object(row)).get("name") == PROJECT_INPUT
    ]
    if len(projects) != 1:
        return _not_checked(block, "Jira", words.NO_PROJECT_NAMED)
    project = projects[0]
    if not isinstance(project, str) or not project or _expression(project):
        return _set_while_running(block, "Jira", "Jira project")
    return JiraNewTicket(
        (block.name,),
        "writer",
        project,
        issue_type,
        "name",
        OURS_SENDS,
        frozenset({"description"}),
        (_part(words.SHOWN_NAMES["description"]),),
    )


def _n8n_jira(block: Block) -> WriteLine | None:
    verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    match verdict:
        case Runs(on="read" | "notice"):
            return None
        case Off(because="expression"):
            return _set_while_running(block, "Jira", "change")
        case Off(because="operation", value=what):
            doing = what
        case _:
            done = NODE_CLASSES.doing(block.type, block.version, block.parameters)
            doing = None if done is None else done[0]
    if doing != "issue create":
        return _not_checked(block, "Jira", words.OTHER_JIRA_CHANGE)
    project = _located(block.parameters.get("project"))
    if project is None:
        return _set_while_running(block, "Jira", "Jira project")
    issue_type = _located(block.parameters.get("issueType"))
    if issue_type is None:
        return _set_while_running(block, "Jira", "issue type")
    sends, maybe, parts = set(N8N_SENDS), set[str](), list[str]()
    extra = block.parameters.get("additionalFields")
    if isinstance(extra, str) and _expression(extra):
        maybe.add(ANY_CUSTOM_FIELD)
        maybe.update(N8N_FIELDS.values())
        parts.append(_part("its additional fields"))
    elif isinstance(extra, Mapping):
        for name, value in extra.items():
            if name in N8N_FIELDS:
                sends.add(N8N_FIELDS[name])
            elif name == "customFieldsUi":
                for field_id in _custom_fields(value):
                    if field_id is None:
                        maybe.add(ANY_CUSTOM_FIELD)
                        if _part("a custom field") not in parts:
                            parts.append(_part("a custom field"))
                    else:
                        sends.add(field_id)
    return JiraNewTicket(
        (block.name,),
        "system_key",
        project,
        issue_type,
        "id",
        frozenset(sends),
        frozenset(maybe),
        tuple(parts),
    )


def _custom_fields(value: object) -> Iterable[str | None]:
    """Each custom field's id, or None for one set while the run runs."""
    rows = json_object(value).get("customFieldsValues")
    if isinstance(rows, str):
        yield None
        return
    for row in json_list(rows):
        if found := json_object(row):
            yield _located(found.get("fieldId"))


def access_needed(document: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """The access at its provider each change of the document needs, beyond reading, by the system
    as the workflow report names it. Confluence is the one system that signs in (ADR 0071)."""
    nodes = (json_object(node) for node in json_list(document.get("nodes")))
    needed = [
        _needs(
            str(node.get("type")),
            node.get("typeVersion"),
            json_object(node.get("parameters")),
            json_object(node.get("credentials")),
        )
        for node in nodes
        if not node.get("disabled")
    ]
    confluence = frozenset[str]().union(*needed)
    return {"Confluence": confluence} if confluence else {}


def needed_by(line: WriteLine) -> frozenset[str]:
    """The access at its system's provider a write line's change needs, empty for a system that
    doesn't sign in."""
    match line:
        case ConfluencePage() | ConfluenceSpace():
            return frozenset({ADDS_AND_EDITS_PAGES})
        case NotCheckedLine(needs=needs):
            return frozenset(needs)
        case _:
            return frozenset()


def _block_needs(block: Block) -> frozenset[str]:
    return _needs(block.type, block.version, block.parameters, block.credentials)


def _needs(
    node_type: str, version: object, parameters: Mapping[str, Any], credentials: Mapping[str, Any]
) -> frozenset[str]:
    """What a block needs at Confluence beyond reading. Any other block than n8n's own that names
    the sign-in's key, whatever its kind, may add or edit a page unless it shows it only reads, and
    so may n8n's own when the run picks its change or n8n added it since. This is the one answer
    the checks before deploy, the live check, a deploy record and Settings go by."""
    if node_type not in CONFLUENCES:
        if CONFLUENCE_CLOUD.kind not in credentials:
            return frozenset()
        if node_type in HTTP_REQUESTS and _call_changes(version, parameters) is False:
            return frozenset()
        return frozenset({ADDS_AND_EDITS_PAGES})
    resource = parameters.get("resource", "page")
    operation = parameters.get("operation", CONFLUENCE_DEFAULTS.get(str(resource)))
    if (resource, operation) in CONFLUENCE_READS:
        return frozenset()
    return frozenset({CONFLUENCE_NEEDS.get((str(resource), str(operation)), ADDS_AND_EDITS_PAGES)})


def changes_confluence(block: Mapping[str, Any]) -> bool | None:
    """Whether a block that called Confluence changes something as it is written: n8n's own by its
    operation, and HTTP Request by its method. None for any other block, or when the run picks
    what it does."""
    parameters = json_object(block.get("parameters"))
    if block.get("type") in HTTP_REQUESTS:
        return _call_changes(block.get("typeVersion"), parameters)
    if block.get("type") not in CONFLUENCES:
        return None
    resource = parameters.get("resource", "page")
    if not isinstance(resource, str) or _expression(resource):
        return None
    operation = parameters.get("operation", CONFLUENCE_DEFAULTS.get(resource))
    if not isinstance(operation, str) or _expression(operation):
        return None
    return (resource, operation) not in CONFLUENCE_READS


def _call_changes(version: object, parameters: Mapping[str, Any]) -> bool | None:
    """Whether an HTTP Request changes something, by its method. None when the run picks it."""
    version = version or 1
    old = isinstance(version, int | float) and version < 3
    method = parameters.get("requestMethod" if old else "method", "GET")
    if not isinstance(method, str) or _expression(method):
        return None
    return method.upper() not in READS


def _confluence(block: Block) -> WriteLine | None:
    resource = block.parameters.get("resource", "page")
    if not isinstance(resource, str):
        return _set_while_running(block, "Confluence", "change")
    operation = block.parameters.get("operation", CONFLUENCE_DEFAULTS.get(resource))
    if not isinstance(operation, str) or _expression(resource) or _expression(operation):
        return _set_while_running(block, "Confluence", "change")
    if (resource, operation) in CONFLUENCE_READS:
        return None
    if resource == "page" and operation in ("update", "append"):
        return _page(block)
    if resource == "page" and operation == "create":
        space = _located(block.parameters.get("space"))
        if space is None:
            return _set_while_running(block, "Confluence", "Confluence space")
        return ConfluenceSpace((block.name,), space)
    return _not_checked(block, "Confluence", words.OTHER_CONFLUENCE_CHANGE)


def _page(block: Block) -> WriteLine:
    page = block.parameters.get("page")
    mode = page.get("mode") if isinstance(page, Mapping) else None
    value = _located(page)
    if value is None:
        return _set_while_running(block, "Confluence", "Confluence page")
    if mode == "title":
        return NotCheckedLine(
            (block.name,), "Confluence", words.NAMED_BY_TITLE.format(block=block.name)
        )
    if mode == "url":
        linked = PAGE_IN_LINK.search(value)
        if linked is None:
            return NotCheckedLine(
                (block.name,), "Confluence", words.NAMED_BY_TITLE.format(block=block.name)
            )
        value = linked[1]
    if not DIGITS.fullmatch(value):
        return NotCheckedLine(
            (block.name,), "Confluence", words.NAMED_BY_TITLE.format(block=block.name)
        )
    return ConfluencePage((block.name,), value)


def _other_system(block: Block) -> WriteLine | None:
    """One of n8n's own blocks for another system: no line for a read or a notice, else Not
    checked. A block the class file doesn't class may write, so it says Not checked too."""
    if block.type.startswith("CUSTOM."):
        return None
    entry = NODE_CLASSES.entry(block.type)
    system = SYSTEM_OF.get(block.type) or (entry.system if isinstance(entry, OnType) else None)
    if system is None:
        return None
    verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    if isinstance(verdict, Runs) and verdict.on in ("read", "notice"):
        return None
    return _not_checked(block, system, words.OTHER_SYSTEM)


def _not_checked(block: Block, system: str, template: str) -> NotCheckedLine:
    return NotCheckedLine((block.name,), system, template.format(block=block.name, system=system))


def _set_while_running(block: Block, system: str, part: str) -> NotCheckedLine:
    said = words.SET_WHILE_RUNNING.format(block=block.name, part=part)
    return NotCheckedLine((block.name,), system, said)


def _part(name: str) -> str:
    return words.PART_SET_WHILE_RUNNING.format(part=name)


def _located(value: object) -> str | None:
    """A resource locator's value, or a plain value, written out. None when it is empty or set
    while the run runs."""
    if located := json_object(value):
        value = located.get("value")
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not value.strip() or _expression(value):
        return None
    return value.strip()


def _expression(value: str) -> bool:
    return value.startswith("=") or "{{" in value


def lines_json(lines: Sequence[WriteLine]) -> list[dict[str, Any]]:
    """The lines as a deploy record keeps them. Each names its system, the one part the use case
    builder reads."""
    return [line_json(line) for line in lines]


def line_json(line: WriteLine) -> dict[str, Any]:
    kept: dict[str, Any] = {"system": line.system, "blocks": list(line.blocks)}
    match line:
        case JiraNewTicket():
            return {
                "kind": "jira_new_ticket",
                **kept,
                "asks_as": line.asks_as,
                "project": line.project,
                "issue_type": line.issue_type,
                "by": line.by,
                "sends": sorted(line.sends),
                "maybe": sorted(line.maybe),
                "not_checked": list(line.not_checked),
            }
        case ConfluencePage():
            return {"kind": "confluence_page", **kept, "page_id": line.page_id}
        case ConfluenceSpace():
            return {"kind": "confluence_space", **kept, "space": line.space}
        case NotCheckedLine():
            needs = {"needs": list(line.needs)} if line.needs else {}
            return {"kind": "not_checked", **kept, "words": line.words, **needs}


def line_of(kept: Mapping[str, Any]) -> WriteLine:
    """A line as a deploy record keeps it. Raises ValueError for a shape this release doesn't
    know, so no line is ever read as another."""
    blocks = tuple(_texts(kept.get("blocks")))
    match kept.get("kind"):
        case "jira_new_ticket":
            return JiraNewTicket(
                blocks,
                _one_of(kept.get("asks_as"), get_args(AsksAs.__value__)),
                _text(kept.get("project")),
                _text(kept.get("issue_type")),
                _one_of(kept.get("by"), get_args(AskedBy.__value__)),
                frozenset(_texts(kept.get("sends"))),
                frozenset(_texts(kept.get("maybe"))),
                tuple(_texts(kept.get("not_checked"))),
            )
        case "confluence_page":
            return ConfluencePage(blocks, _text(kept.get("page_id")))
        case "confluence_space":
            return ConfluenceSpace(blocks, _text(kept.get("space")))
        case "not_checked":
            return NotCheckedLine(
                blocks,
                _text(kept.get("system")),
                _text(kept.get("words")),
                tuple(_texts(kept.get("needs", []))),
            )
        case other:
            raise ValueError(f"no write line of kind {other!r}")


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("a write line’s part isn’t text")
    return value


def _texts(value: object) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("a write line’s list isn’t a list")
    return [_text(item) for item in cast(list[object], value)]


def _one_of[T: str](value: object, allowed: tuple[T, ...]) -> T:
    found = next((a for a in allowed if a == value), None)
    if found is None:
        raise ValueError(f"a write line names {value!r}")
    return found
