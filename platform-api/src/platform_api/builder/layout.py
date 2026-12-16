"""The Planner lays out each use case as an n8n workflow of its own, from our node pack
(ENGINE-PLAN 2.5).

The layout is code, not a model call: the model chooses the cards and their values (ADR 0023),
and this places the blocks. Block names are the sketch's words, so the run line, the build
canvas and n8n read the same. The Planner lays out an Ask an Approver step before each write it
lays out, which the build panel shows ("I added an approval step. Before each ticket is made, an
Approver must approve it in the Portal."). The Operator may remove it, and code never adds it on its
own (ADR 0061, section 2).

A layout may also place one of n8n's own blocks that the class file classes to read or post a
notice, with the key the platform made for it (ADR 0045). The Planner proposes none yet.

Pure. Ids come from the use case's id, so the same use case always gets the same document.
"""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from platform_api.legacy_words import BUILT_IN_N8N_BEFORE, MADE_BY_A_PERSON_BEFORE
from platform_api.orchestration import (
    ASK_EXITS,
    CALLS,
    GITHUB_RELEASES,
    KEYS,
    NODE_TYPES,
    NOTHING_TO_CHANGE_BLOCK,
    REPO_INPUT,
    RULES,
    TYPE_OF,
    VERSION_CHECKER_ID,
    WATCHLIST_CHECKER,
    WATCHLIST_PLACE,
    Above,
    BlockKind,
    Day,
    Document,
    KeySpec,
    PlanBlock,
    PlanWire,
    Schedule,
    Unreadable,
    WorkflowPlan,
    block_id,
    face,
    free_name,
    guarded_by_asks,
    name_in_n8n,
    pin_for_tests,
    read_flow,
    starts,
    starts_runs,
    zone_words,
)

READ_RELEASE = "Read release"
COMPARE = "Compare"
NEWER = "Newer?"
CREATE_TICKET = "Create ticket"
MAKE_CHANGES = "Make the approved changes"
ASK = "Ask an Approver"
YES = ASK_EXITS.index("Yes")
NOTHING_LEFT = ASK_EXITS.index("Nothing to change")
START = "Start from the Portal"
RECORD = "Record the run"
ABOUT = "About this workflow"
JIRA = ("Jira",)
"""What a Planner layout's own writes change: tickets in Jira."""
READ_WATCHLIST = "Read the watchlist"
CHECK_WATCHLIST = "Check the watchlist"
PROJECT_INPUT = "Jira project"

STICKY_NOTE = "n8n-nodes-base.stickyNote"
STEP = 220
ROW = 200
TYPE_VERSIONS: Mapping[BlockKind, float] = {"schedule": 1.2, "branch": 2}
RETRY = {"retryOnFail": True, "maxTries": 3, "waitBetweenTries": 2000}
SETTINGS = {
    "saveManualExecutions": True,
    "saveExecutionProgress": True,
    "executionOrder": "v1",
}

DAY_LABELS: Mapping[Day, str] = {
    "every_day": "Daily",
    "weekdays": "Weekdays",
    "monday": "Mon",
    "tuesday": "Tue",
    "wednesday": "Wed",
    "thursday": "Thu",
    "friday": "Fri",
    "saturday": "Sat",
    "sunday": "Sun",
}
CRON_DAYS: Mapping[Day, list[int]] = {
    "weekdays": [1, 2, 3, 4, 5],
    "monday": [1],
    "tuesday": [2],
    "wednesday": [3],
    "thursday": [4],
    "friday": [5],
    "saturday": [6],
    "sunday": [0],
}
"""n8n counts the days of the week as cron does, from Sunday, 0."""


@dataclass(frozen=True)
class PlannedAgent:
    card_id: str
    name: str
    values: Sequence[tuple[str, str]]
    """The card's inputs and their values, in the card's order."""
    writes: bool
    """The card has a write tool, so the workflow makes changes after a yes."""


@dataclass(frozen=True)
class N8nBlock:
    """One of n8n's own blocks, as a layout places it, with the platform's key it runs with."""

    name: str
    node_type: str
    version: float
    parameters: Mapping[str, Any]
    key: KeySpec
    slot: str
    """The n8n credential type the block asks for its key by, as its parameters pick it."""


def slack_notice(name: str, channel: str, text: str) -> N8nBlock:
    """n8n's Slack block posting to one channel, written in the block (the Tell rule)."""
    parameters = {
        "select": "channel",
        "channelId": {"__rl": True, "value": channel, "mode": "id"},
        "text": text,
        "otherOptions": {},
    }
    return N8nBlock(name, KEYS["slack"].node_type, 2.7, parameters, KEYS["slack"], "slackApi")


@dataclass(frozen=True)
class LayoutPlan:
    """What the set-up answer carries: the rows Watch, When and Then, as the cards and their
    values, and the schedule."""

    use_case_id: str
    name: str
    portal_link: str
    schedule: Schedule | None
    agents: Sequence[PlannedAgent]
    error_workflow: str
    time_zone: str
    """The team time zone, which the workflow and its Schedule Trigger run on."""
    ask_before_writes: bool = True
    """Whether an Ask an Approver step stands before each write. The Planner lays one out, and
    the Operator may remove it on the set-up card (ADR 0061, section 6)."""


def lay_out(plan: LayoutPlan) -> Document:
    """The release check when the only agent is the Version checker, else one Agent block per
    card."""
    match plan.agents:
        case [PlannedAgent(card_id=card_id, values=values)] if card_id == VERSION_CHECKER_ID:
            given = dict(values)
            return release_check(plan, given[REPO_INPUT], given[PROJECT_INPUT])
        case _:
            return agent_cards(plan)


class _Canvas:
    def __init__(self, key: str) -> None:
        self.key = key
        self.nodes: list[dict[str, Any]] = []
        self.connections: dict[str, dict[str, list[list[dict[str, Any]]]]] = {}

    def node(
        self,
        name: str,
        kind: BlockKind,
        column: int,
        row: int,
        parameters: Mapping[str, Any] | None = None,
        **extra: Any,
    ) -> str:
        node: dict[str, Any] = {
            "id": block_id(self.key, name),
            "name": name,
            "type": TYPE_OF[kind],
            "typeVersion": TYPE_VERSIONS.get(kind, 1),
            "position": [column * STEP, row * ROW],
            "parameters": dict(parameters or {}),
        }
        if NODE_TYPES[TYPE_OF[kind]].retried:
            node.update(RETRY)
        node.update(extra)
        self.nodes.append(node)
        return name

    def n8n_block(self, block: N8nBlock, column: int, row: int) -> str:
        """Only a block the class file lets read or post, so a layout never names one that is
        off, and never one without the platform's key."""
        seen = face(block.node_type, block.version, dict(block.parameters))
        if seen.kind != "system" or seen.tag is None:
            raise ValueError(f"{block.node_type} does not read or post as its parameters say")
        self.nodes.append(
            {
                "id": block_id(self.key, block.name),
                "name": block.name,
                "type": block.node_type,
                "typeVersion": block.version,
                "position": [column * STEP, row * ROW],
                "parameters": dict(block.parameters),
                "credentials": {
                    block.slot: {"id": block.key.id, "name": name_in_n8n(block.key.system)}
                },
            }
        )
        return block.name

    def drafted(
        self, block: PlanBlock, column: int, row: int, parameters: Mapping[str, Any]
    ) -> str:
        """One block of a drafted plan, as the drafter chose it. Our blocks get the retries every
        layout gives them."""
        version = int(block.version) if block.version.is_integer() else block.version
        node: dict[str, Any] = {
            "id": block_id(self.key, block.name),
            "name": block.name,
            "type": block.type,
            "typeVersion": version,
            "position": [column * STEP, row * ROW],
            "parameters": dict(parameters),
        }
        spec = NODE_TYPES.get(block.type)
        if spec is not None and spec.retried:
            node.update(RETRY)
        self.nodes.append(node)
        return block.name

    def link(self, source: str, target: str, exit_index: int = 0, input_index: int = 0) -> None:
        outputs = self.connections.setdefault(source, {"main": []})["main"]
        while len(outputs) <= exit_index:
            outputs.append([])
        outputs[exit_index].append({"node": target, "type": "main", "index": input_index})

    def document(self, plan: LayoutPlan | DraftedLayout) -> Document:
        """With pinned output for each block a test run would run for real, so it runs none of
        them (ADR 0051, section 4), and Deploy to live writes the pins with the version. The
        pins are in the version before any approval binds its digest."""
        laid: Document = {
            "name": plan.name,
            "nodes": self.nodes,
            "connections": self.connections,
            "settings": {
                "timezone": plan.time_zone,
                **SETTINGS,
                "errorWorkflow": plan.error_workflow,
            },
        }
        return pin_for_tests(with_approval_line(record_runs(laid, self.key)))


def _starts(canvas: _Canvas, plan: LayoutPlan) -> list[str]:
    """The schedule, when it has one, and Start from the Portal, which Run now and a test run
    use."""
    starts: list[str] = []
    if plan.schedule is not None:
        starts.append(
            canvas.node(when_label(plan.schedule), "schedule", 0, 0, schedule_rule(plan.schedule))
        )
    starts.append(
        canvas.node(START, "start", 0, 1, webhookId=block_id(plan.use_case_id, "webhook/start"))
    )
    return starts


def _about(
    canvas: _Canvas, plan: LayoutPlan, what: str, changes: Sequence[str] = (), asked: bool = True
) -> None:
    _note(canvas, plan.name, plan.portal_link, what, changes, asked)


def _note(
    canvas: _Canvas,
    name: str,
    portal_link: str,
    what: str,
    changes: Sequence[str],
    asked: bool | None,
) -> None:
    """`changes` names each system the workflow's own writes change, and `asked` whether an Ask
    an Approver step stands before each of them, or None when that is the layout's own to say
    write by write. A workflow that changes nothing there gets no such line."""
    systems = " and ".join(changes)
    waits = (
        ""
        if not changes
        else f" Each change to {systems} {WAITS[False]}"
        if asked
        else f" Changes to {systems} are made with no approval on each run."
        if asked is False
        else f" A change to {systems} {WAITS_AT_A_STEP[False]}"
    )
    content = (
        f"## {name}\n{what}\n\nSet up in the Portal: {portal_link}\n\n"
        f"Safe to change here: when it runs, and the words in a block.{waits}"
    )
    canvas.node(ABOUT, "note", 0, -2, {"content": content, "height": 260, "width": 460})


WAITS: Final[Mapping[bool, str]] = {
    False: "waits for an Approver in the Portal before it is made.",
    True: "waits for an Approver in the Portal before it is made, when the run holds more records "
    "than the step’s number.",
}
WAITS_AT_A_STEP: Final[Mapping[bool, str]] = {
    False: "waits for an Approver in the Portal only where an Ask an Approver step stands before "
    "it.",
    True: "waits for an Approver in the Portal only where an Ask an Approver step stands before it "
    "and the run holds more records than the step’s number.",
}
"""How the note's line on approval ends, by whether a step of the version asks only above a number
of records (ADR 0070, section 5). It doesn't say the number, which the step itself shows."""


def with_approval_line(document: Document) -> Document:
    """The document with its note's line on approval true of its own steps, as a change may give a
    step a number or take it away. A line a person rewrote stays as it is."""
    try:
        numbered = any(isinstance(g.when, Above) for g in guarded_by_asks(document))
    except Unreadable:
        return document
    result: Document = deepcopy(document)
    for node in cast(list[dict[str, Any]], result.get("nodes") or []):
        if (content := _note_content(node)) is not None:
            node["parameters"]["content"] = _approval_line(content, numbered)
    return result


def _approval_line(content: str, numbered: bool) -> str:
    for ends in (WAITS, WAITS_AT_A_STEP):
        content = content.replace(ends[not numbered], ends[numbered])
    return content


def release_check(plan: LayoutPlan, repo: str, project: str) -> Document:
    """The sketch's release check: read the newest release, the Version checker compares it with
    the tickets, and only a newer one goes on to a ticket. A quiet run ends at Nothing to
    change."""
    canvas = _Canvas(plan.use_case_id)
    _about(
        canvas,
        plan,
        f"Checks {repo} for a new release and raises a ticket in {project}.",
        JIRA,
        plan.ask_before_writes,
    )
    starts = _starts(canvas, plan)
    read = canvas.node(READ_RELEASE, "read", 1, 0, {"source": "github_releases", "place": repo})
    for start in starts:
        canvas.link(start, read)
    compare = canvas.node(
        COMPARE,
        "agent",
        2,
        0,
        _agent_parameters(VERSION_CHECKER_ID, [(REPO_INPUT, repo), (PROJECT_INPUT, project)]),
    )
    newer = canvas.node(NEWER, "branch", 3, 0, _is_true(plan.use_case_id, "newer"))
    if plan.ask_before_writes:
        ask = _asked_write(canvas, CREATE_TICKET, 4, {CREATE_TICKET})
    else:
        ask = _unasked_write(canvas, CREATE_TICKET, 4)
        canvas.node(NOTHING_TO_CHANGE_BLOCK, "end", 4, 1)
    canvas.link(read, compare)
    canvas.link(compare, newer)
    canvas.link(newer, ask, 0)
    canvas.link(newer, NOTHING_TO_CHANGE_BLOCK, 1)
    return canvas.document(plan)


def release_notice(plan: LayoutPlan, repo: str, project: str, notice: N8nBlock) -> Document:
    """The release check that tells, in place of raising a ticket: a newer release goes on to
    one of n8n's own notice blocks, such as a post in a Slack channel. It changes no data, so it
    needs no yes (the Tell rule)."""
    canvas = _Canvas(plan.use_case_id)
    _about(canvas, plan, f"Checks {repo} for a new release and tells the team.")
    starts = _starts(canvas, plan)
    read = canvas.node(READ_RELEASE, "read", 1, 0, {"source": "github_releases", "place": repo})
    for start in starts:
        canvas.link(start, read)
    compare = canvas.node(
        COMPARE,
        "agent",
        2,
        0,
        _agent_parameters(VERSION_CHECKER_ID, [(REPO_INPUT, repo), (PROJECT_INPUT, project)]),
    )
    newer = canvas.node(NEWER, "branch", 3, 0, _is_true(plan.use_case_id, "newer"))
    told = canvas.n8n_block(notice, 4, 0)
    quiet = canvas.node(NOTHING_TO_CHANGE_BLOCK, "end", 4, 1)
    canvas.link(read, compare)
    canvas.link(compare, newer)
    canvas.link(newer, told, 0)
    canvas.link(newer, quiet, 1)
    return canvas.document(plan)


def agent_cards(plan: LayoutPlan) -> Document:
    """One Agent block per card, in order. When a card writes, the changes are made at the end,
    and a run with nothing to change ends at Nothing to change."""
    canvas = _Canvas(plan.use_case_id)
    names = ", ".join(agent.name for agent in plan.agents)
    writes = JIRA if any(a.writes for a in plan.agents) else ()
    _about(canvas, plan, f"Runs {names}.", writes, plan.ask_before_writes)
    previous = _starts(canvas, plan)
    taken: set[str] = {START, ABOUT, *previous}
    for column, agent in enumerate(plan.agents, start=1):
        name = free_name(agent.name, taken)
        taken.add(name)
        canvas.node(name, "agent", column, 0, _agent_parameters(agent.card_id, agent.values))
        for source in previous:
            canvas.link(source, name)
        previous = [name]
    if any(agent.writes for agent in plan.agents):
        write = free_name(CREATE_TICKET, taken)
        column = len(plan.agents) + 1
        ask = (
            _asked_write(canvas, write, column, taken | {write})
            if plan.ask_before_writes
            else _unasked_write(canvas, write, column)
        )
        canvas.link(previous[0], ask)
    return canvas.document(plan)


def watchlist(plan: LayoutPlan) -> Document:
    """The Software watchlist (D11): read the watchlist, check every watched software at once,
    and raise one upgrade ticket for each that is behind. The tickets go to the watchlist's own
    Jira project, so the block does not name it again."""
    canvas = _Canvas(plan.use_case_id)
    _about(
        canvas,
        plan,
        "Checks every watched software and raises a ticket for each one behind.",
        JIRA,
    )
    starts = _starts(canvas, plan)
    read = canvas.node(
        READ_WATCHLIST, "read", 1, 0, {"source": GITHUB_RELEASES, "place": WATCHLIST_PLACE.id}
    )
    for start in starts:
        canvas.link(start, read)
    check = canvas.node(CHECK_WATCHLIST, "agent", 2, 0, _agent_parameters(WATCHLIST_CHECKER.id, []))
    ask = _asked_write(canvas, "Create tickets", 3, {"Create tickets"})
    canvas.link(read, check)
    canvas.link(check, ask)
    return canvas.document(plan)


def _asked_write(canvas: _Canvas, write: str, column: int, taken: set[str]) -> str:
    """The Ask an Approver step, the write on its Yes exit, and Nothing to change below it for a
    run with nothing to write. The step stands where the write's column starts and the write one
    column on, as the checker placed it when it added the step, so a layout laid out before ADR
    0061 and one laid out now are the same document. Returns the step, which the blocks before
    the write lead to."""
    ask = canvas.node(free_name(ASK, taken), "ask", column, 0)
    canvas.node(write, "write", column + 1, 0)
    canvas.node(NOTHING_TO_CHANGE_BLOCK, "end", column, 1)
    canvas.link(ask, write, YES)
    canvas.link(ask, NOTHING_TO_CHANGE_BLOCK, NOTHING_LEFT)
    return ask


def _unasked_write(canvas: _Canvas, write: str, column: int) -> str:
    """The write where `_asked_write` puts it, with no Ask an Approver step before it, as the
    Operator removed the step. Returns the write, which the blocks before it lead to."""
    return canvas.node(write, "write", column + 1, 0)


def _agent_parameters(agent: str, values: Sequence[tuple[str, str]]) -> dict[str, Any]:
    rows = [{"name": name, "value": value} for name, value in values]
    return {"agent": agent, "inputs": {"input": rows}}


def _is_true(key: str, field: str) -> dict[str, Any]:
    """IF on one true or false field of the item before it. Its exit 0 is true, 1 is false."""
    return {
        "conditions": {
            "options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
            "conditions": [
                {
                    "id": block_id(key, f"condition/{field}"),
                    "leftValue": f"={{{{ $json.{field} }}}}",
                    "rightValue": "",
                    "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                }
            ],
            "combinator": "and",
        },
        "options": {},
    }


def schedule_rule(schedule: Schedule) -> dict[str, Any]:
    """The Schedule Trigger's rule, always with its hour and minute, so n8n picks neither
    (P7 Q12)."""
    hour, minute = (int(part) for part in schedule.at.split(":"))
    at = {"triggerAtHour": hour, "triggerAtMinute": minute}
    if schedule.day == "every_day":
        return {"rule": {"interval": [{"field": "days", **at}]}}
    return {
        "rule": {"interval": [{"field": "weeks", "triggerAtDay": CRON_DAYS[schedule.day], **at}]}
    }


def when_label(schedule: Schedule) -> str:
    """The sketch's short words for when it runs, such as "Daily 8:00" or "Mon 9:00"."""
    hour, minute = schedule.at.split(":")
    return f"{DAY_LABELS[schedule.day]} {int(hour)}:{minute}"


@dataclass(frozen=True)
class DraftedLayout:
    """A drafted workflow's checked plan, and what the platform puts in every layout of it."""

    use_case_id: str
    """The id the workflow will have once it is set up, which its blocks' ids come from."""
    portal_link: str
    plan: WorkflowPlan
    error_workflow: str
    time_zone: str
    made: Maker = "drafter"
    """Who first made the workflow, which its note names."""

    @property
    def name(self) -> str:
        return self.plan.name


type Maker = Literal["drafter", "person", "planner"]
"""Who first made a workflow laid out from a plan: the Workflow drafter, a person in the sandbox
editor, or the Planner, whose layout a fix lays out again from its plan (ADR 0055)."""
BUILT_IN_SANDBOX: Final = "Built in n8n."
"""The words the first revision of a workflow built from nothing in the sandbox n8n keeps, and
so its use case's instruction."""
BUILT_BY_HAND: Final = "Built by hand in n8n."
"""A note laid out before ADR 0066 or before 6 Dec 2026 still says the maker in the old words
(`MADE_BY_A_PERSON_BEFORE`), and is read as the same maker."""
MADE_BY: Final[Mapping[Maker, str]] = {
    "drafter": "Drafted by the Workflow drafter.",
    "person": BUILT_BY_HAND,
    "planner": "Laid out by the Planner.",
}
"""Who made a workflow, as the line under its note's heading says it and its Portal page too."""
CHANGED_BY: Final = "Changed by {who} in n8n."


def made_words(instruction: str) -> str | None:
    """Who made a workflow, as its page says it, in its note's words: only for one a person built
    in the sandbox editor, where nobody asked for anything. One made from someone's words shows
    those instead."""
    return MADE_BY["person"] if instruction in (BUILT_IN_SANDBOX, BUILT_IN_N8N_BEFORE) else None


@dataclass(frozen=True)
class NoteLine:
    """What a change through a sandbox copy puts on the line under the note's heading: who made
    the workflow, None where the platform keeps no record of it, and who changed it."""

    made: Maker | None
    changed_by: str


def with_note_line(document: Document, line: NoteLine) -> Document:
    """The document with the line under its note's heading saying who made it and who changed it
    last (walk 10, minor 5). Only a line that says who made it is the platform's: a note with
    none, as a Planner layout's, or one a person rewrote, stays as it is. With no record of who
    made it, the line keeps the maker it names."""
    result: Document = deepcopy(document)
    for node in cast(list[dict[str, Any]], result.get("nodes") or []):
        content = _note_content(node)
        if content is None:
            continue
        heading, _, rest = content.partition("\n")
        said, newline, after = rest.partition("\n")
        named = next((words for words in MADE_BY.values() if said.startswith(words)), None)
        if named is None and said.startswith(MADE_BY_A_PERSON_BEFORE):
            named = BUILT_BY_HAND
        if named is None:
            continue
        made = named if line.made is None else MADE_BY[line.made]
        changed = CHANGED_BY.format(who=line.changed_by)
        node["parameters"]["content"] = f"{heading}\n{made} {changed}{newline}{after}"
    return result


def without_note_line(parameters: Mapping[str, Any]) -> dict[str, Any]:
    """A note's parameters with the line that says who made it and who changed it taken out, and
    its line on approval as for a step with no number, so a change compares only what a person
    wrote."""
    content = _note_content({"type": STICKY_NOTE, "parameters": parameters})
    if content is None:
        return dict(parameters)
    content = _approval_line(content, numbered=False)
    heading, _, rest = content.partition("\n")
    said, _, after = rest.partition("\n")
    if not any(said.startswith(words) for words in (*MADE_BY.values(), *MADE_BY_A_PERSON_BEFORE)):
        return {**parameters, "content": content}
    return {**parameters, "content": f"{heading}\n{after}"}


def _note_content(node: Mapping[str, Any]) -> str | None:
    """A Sticky Note's words, when they open with a heading as the platform's note does."""
    parameters = node.get("parameters")
    if node.get("type") != STICKY_NOTE or not isinstance(parameters, Mapping):
        return None
    content = cast(Mapping[str, Any], parameters).get("content")
    return content if isinstance(content, str) and content.startswith("## ") else None


def lay_out_drafted(drafted: DraftedLayout, values: Mapping[str, str]) -> Document:
    """The workflow drafter's plan as an n8n workflow (ADR 0051, flow step 3). Each setting's
    value goes where its placeholder stands, and a setting with no value keeps its placeholder, so
    the check reads it as still needed. Then it adds what every layout adds and the model never
    writes: the Sticky Note, Start from the Portal (`from_start`), Record the run after each
    trigger (`record_runs`), the team time zone, the error workflow, saved progress,
    retries on our blocks, and pinned output on n8n's own blocks that could change or send
    something. The keys go on after this, as for every layout (`attach_keys`). It keeps the Ask
    an Approver steps the plan has and adds none (ADR 0061, section 6)."""
    plan = drafted.plan
    canvas = _Canvas(drafted.use_case_id)
    _note(
        canvas,
        plan.name,
        drafted.portal_link,
        MADE_BY[drafted.made],
        _changes(plan),
        None,
    )
    placed = _placed(plan, values, drafted.time_zone)
    led = from_start(plan)
    columns = _columns(plan, led)
    rows: dict[int, int] = {}
    for block in plan.blocks:
        column = columns[block.name]
        rows[column] = rows.get(column, -1) + 1
        canvas.drafted(block, column, rows[column], placed[block.name])
    drawn = drawn_from_start(plan)
    for wire in plan.wires:
        if wire not in drawn:
            canvas.link(wire.from_block, wire.to_block, wire.exit_index, wire.input_index)
    start = free_name(START, {b.name for b in plan.blocks} | {ABOUT})
    canvas.node(
        start, "start", 0, rows.get(0, -1) + 1, webhookId=block_id(canvas.key, "webhook/start")
    )
    for target, input_index in led:
        canvas.link(start, target, 0, input_index)
    return canvas.document(drafted)


def from_start(plan: WorkflowPlan) -> list[tuple[str, int]]:
    """Each block and input Start from the Portal leads into: every block a trigger starts, so
    Run now and a test run can start it, and each block a person wired it to in the sandbox. A
    plan with neither, as the drafter hands in for a task a person only runs by hand, has it lead
    into each block no wire leads to, so a run starts where the plan does (walk 10, major 2)."""
    triggers = {b.name for b in plan.blocks if starts_runs(b.type)}
    led = [(w.to_block, w.input_index) for w in plan.wires if w.from_block in triggers]
    led += [(w.to_block, w.input_index) for w in drawn_from_start(plan)]
    if not triggers and not led:
        targets = {w.to_block for w in plan.wires}
        led = [(b.name, 0) for b in plan.blocks if b.name not in targets]
    return list(dict.fromkeys(led))


def drawn_from_start(plan: WorkflowPlan) -> list[PlanWire]:
    """The wires a person drew in the sandbox from Start from the Portal to a block no trigger
    starts. The plan holds each as a wire from `START`, never as a block, since the platform adds
    Start from the Portal to every layout and the drafter leaves it out."""
    if any(block.name == START for block in plan.blocks):
        return []
    return [wire for wire in plan.wires if wire.from_block == START]


def _changes(plan: WorkflowPlan) -> tuple[str, ...]:
    """Each system the plan's Propose a change blocks change, in the order the plan has them."""
    rules = (
        RULES.get(str(b.parameters.get("action")))
        for b in plan.blocks
        if b.type == TYPE_OF["propose"]
    )
    return tuple(dict.fromkeys(rule.system for rule in rules if rule is not None and rule.system))


def _placed(
    plan: WorkflowPlan, values: Mapping[str, str], time_zone: str
) -> dict[str, dict[str, Any]]:
    """Each block's parameters with every value that has one in place of its placeholder."""
    placed = {block.name: deepcopy(block.parameters) for block in plan.blocks}
    for setting in plan.settings:
        value = values.get(setting.id)
        if value is None:
            continue
        put: Any = value
        if setting.kind == "run_time":
            schedule = _schedule_of(value, time_zone)
            if schedule is None:
                continue
            put = schedule_rule(schedule)["rule"]
        for place in setting.fills:
            _put(placed[place.block], place.parameter, f"<<{setting.id}>>", put)
    return placed


def _schedule_of(value: str, time_zone: str) -> Schedule | None:
    """Code's reading of a run time, as "monday 09:00". The person's own words for one code
    can't read stay a placeholder, so the run time is still needed."""
    day, _, at = value.partition(" ")
    if day not in DAY_LABELS or len(at) != 5 or at[2] != ":":
        return None
    hour, minute = at.split(":")
    if not (hour.isdigit() and minute.isdigit() and int(hour) < 24 and int(minute) < 60):
        return None
    return Schedule(cast(Day, day), at, time_zone)


def _put(parameters: dict[str, Any], path: str, placeholder: str, value: Any) -> None:
    """The value at the path, only where the placeholder stands, so nothing else changes."""
    *parents, last = path.split(".")
    held: dict[str, Any] | None = parameters
    for part in parents:
        inner: object = None if held is None else held.get(part)
        held = cast(dict[str, Any], inner) if isinstance(inner, dict) else None
    if held is not None and held.get(last) == placeholder:
        held[last] = value


def _columns(plan: WorkflowPlan, led: Sequence[tuple[str, int]]) -> dict[str, int]:
    """Each block's column: how many wires a run crosses to reach it from the nearest trigger,
    or from Start from the Portal, which stands in the first column, for a block it leads into."""
    targets = {wire.to_block for wire in plan.wires}
    started = {name for name, _ in led}
    column = {b.name: 0 for b in plan.blocks if b.name not in targets | started}
    column |= {name: 1 for name in started if name not in column}
    queue = list(column)
    while queue:
        name = queue.pop(0)
        for wire in plan.wires:
            if wire.from_block == name and wire.to_block not in column:
                column[wire.to_block] = column[name] + 1
                queue.append(wire.to_block)
    return {b.name: column.get(b.name, 0) for b in plan.blocks}


def record_runs(document: Document, key: str) -> Document:
    """Record the run after each block a run starts from whose first block is not one of ours
    that calls the platform, with its way out led through it (ADR 0051, section 3): every trigger,
    wherever it sits, as n8n starts runs at it (`starts`). Its call links the run and checks
    the version before any other block runs, so every run is recorded and the checker's
    `runs_before_ours` never limits a workflow. Triggers that lead to the same blocks share one,
    as the schedule and Start from the Portal do. A trigger turned off starts nothing, and one
    already followed by one of ours is left as it is, so this never adds a second."""
    nodes = cast(list[dict[str, Any]], document["nodes"])
    connections = cast(dict[str, dict[str, list[list[dict[str, Any]]]]], document["connections"])
    by_name = {str(node["name"]): node for node in nodes}
    shared: dict[tuple[tuple[str, int], ...], list[str]] = {}
    try:
        starting = starts(document)
    except Unreadable:
        return document
    for name in starting:
        node = by_name[name]
        if node.get("disabled"):
            continue
        targets = (connections.get(name, {}).get("main") or [[]])[0] or []
        if not targets or all(_records(by_name.get(str(t["node"]))) for t in targets):
            continue
        led = tuple(sorted((str(t["node"]), int(t.get("index", 0))) for t in targets))
        shared.setdefault(led, []).append(name)
    if not shared:
        return document
    result: Document = deepcopy(document)
    nodes = cast(list[dict[str, Any]], result["nodes"])
    connections = cast(dict[str, dict[str, list[list[dict[str, Any]]]]], result["connections"])
    taken = set(by_name)
    for led, triggers in shared.items():
        name = free_name(RECORD, taken)
        taken.add(name)
        x, y = cast(list[float], by_name[triggers[0]].get("position") or [0, 0])
        nodes.append(
            {
                "id": block_id(key, name),
                "name": name,
                "type": TYPE_OF["record"],
                "typeVersion": 1,
                "position": _clear_spot(nodes, name, x, y),
                "parameters": {},
                **RETRY,
            }
        )
        connections[name] = {
            "main": [[{"node": node, "type": "main", "index": index} for node, index in led]]
        }
        for trigger in triggers:
            connections[trigger]["main"][0] = [{"node": name, "type": "main", "index": 0}]
    return result


type Rect = tuple[float, float, float, float]
"""Left, top, right and bottom, as n8n's editor draws it."""
NODE_SIZE = 100
LABEL_ROW = 50
"""A block's name is drawn under it, about this high, as wide as its words up to LABEL_MOST."""
LABEL_MOST = 180
STICKY_SIZE = (240, 160)
"""A sticky note's width and height when n8n's editor has not stored them."""


def footprint(node: Mapping[str, Any]) -> list[Rect]:
    """The room a block takes on n8n's canvas: its box and its name under it. A sticky note is
    one box of its own size."""
    x, y = cast(list[float], node.get("position") or [0, 0])
    if node.get("type") == STICKY_NOTE:
        parameters = cast(Mapping[str, float], node.get("parameters") or {})
        return [
            (
                x,
                y,
                x + parameters.get("width", STICKY_SIZE[0]),
                y + parameters.get("height", STICKY_SIZE[1]),
            )
        ]
    wide = max(NODE_SIZE, min(LABEL_MOST, 8 * len(str(node.get("name", "")))))
    middle = x + NODE_SIZE / 2
    return [
        (x, y, x + NODE_SIZE, y + NODE_SIZE),
        (middle - wide / 2, y + NODE_SIZE, middle + wide / 2, y + NODE_SIZE + LABEL_ROW),
    ]


def overlaps(one: Sequence[Rect], other: Sequence[Rect]) -> bool:
    return any(
        a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in one for b in other
    )


def _clear_spot(nodes: Sequence[Mapping[str, Any]], name: str, x: float, y: float) -> list[float]:
    """Where a block named `name` goes beside (x, y) without sitting over another block or its
    name: halfway across and down first, then up, then further down and across."""
    taken = [rect for node in nodes for rect in footprint(node)]
    for across in (STEP // 2, STEP * 3 // 2):
        for down in (ROW // 2, -ROW // 2, ROW, -ROW, ROW * 3 // 2, -ROW * 3 // 2):
            spot = [x + across, y + down]
            if not overlaps(footprint({"name": name, "position": spot}), taken):
                return spot
    return [x + STEP // 2, y + ROW // 2]


def _records(node: Mapping[str, Any] | None) -> bool:
    """One of ours that calls the platform, and so links the run and checks its version."""
    if node is None or node.get("disabled"):
        return False
    spec = NODE_TYPES.get(str(node.get("type")))
    return spec is not None and spec.kind in CALLS


FIXED_SETTINGS: Mapping[str, str] = {
    "errorWorkflow": "sends its failures to the platform’s error workflow",
    "timezone": "runs it on {zone}",
    "saveManualExecutions": "keeps its checks",
    "saveExecutionProgress": "saves its progress",
}
ADDS_START = "adds Start from the Portal for Run now"


@dataclass(frozen=True)
class FixedForYou:
    """A workflow made in n8n as Set up leaves it, with the platform's own plumbing put right,
    which is never its maker's job (ADR 0051, Fixed for you)."""

    document: Document
    fixed: tuple[str, ...]
    """What Set up changed, each in words that follow "Set up also"."""
    no_start: bool = False
    """It has a schedule, but no Start from the Portal, since no schedule that is on starts a
    block."""


def fixed_for_you(
    document: Mapping[str, Any], workflow_id: str, error_workflow: str | None, time_zone: str
) -> FixedForYou:
    """The settings every layout has, and Start from the Portal beside the schedule, joined to
    what the schedule starts, so Run now and a test run can start it."""
    try:
        read_flow(document)
    except Unreadable:
        return FixedForYou(dict(document), ())
    result: Document = deepcopy(dict(document))
    settings = dict(cast(dict[str, Any], result.get("settings") or {}))
    wanted = {
        "errorWorkflow": error_workflow,
        "timezone": time_zone,
        "saveManualExecutions": True,
        "saveExecutionProgress": True,
    }
    fixed: list[str] = []
    for setting, value in wanted.items():
        held = settings.get(setting)
        if value is not None and (type(held) is not type(value) or held != value):
            settings[setting] = value
            fixed.append(FIXED_SETTINGS[setting].format(zone=zone_words(time_zone)))
    result["settings"] = settings
    if _start_added(result, workflow_id):
        fixed.append(ADDS_START)
    nodes = cast(list[dict[str, Any]], result["nodes"])
    starts = any(n.get("type") == TYPE_OF["start"] and not n.get("disabled") for n in nodes)
    scheduled = any(n.get("type") == TYPE_OF["schedule"] for n in nodes)
    return FixedForYou(result, tuple(fixed), scheduled and not starts)


def _start_added(document: Document, workflow_id: str) -> bool:
    nodes = cast(list[dict[str, Any]], document["nodes"])
    on = [node for node in nodes if not node.get("disabled")]
    if any(node.get("type") == TYPE_OF["start"] for node in on):
        return False
    connections = cast(dict[str, dict[str, list[list[dict[str, Any]]]]], document["connections"])
    schedules = [node for node in on if node.get("type") == TYPE_OF["schedule"]]
    targets: dict[tuple[str, int], dict[str, Any]] = {}
    for schedule in schedules:
        for target in (connections.get(str(schedule["name"]), {}).get("main") or [[]])[0] or []:
            targets.setdefault((str(target["node"]), int(target.get("index", 0))), target)
    if not targets:
        return False
    name = free_name(START, {str(node["name"]) for node in nodes})
    x, y = cast(list[float], schedules[0].get("position") or [0, 0])
    nodes.append(
        {
            "id": block_id(workflow_id, START),
            "name": name,
            "type": TYPE_OF["start"],
            "typeVersion": 1,
            "position": [x, y + ROW],
            "parameters": {},
            "webhookId": block_id(workflow_id, "webhook/start"),
        }
    )
    connections[name] = {"main": [[dict(target) for target in targets.values()]]}
    return True
