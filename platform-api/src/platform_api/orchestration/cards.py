"""What the platform decides about agent cards, apart from what the model drafts or says.

The runtime owns the tools' code and the schema the model sees. This file owns the rules for
writes (ADR 0023): which tools write, where a write lands, how many Approvers it needs, and how
the platform reads the agents' proposals. The model never sends a write's target or names an
Approver, so both come only from here and from the card's saved values.

Pure. The run itself is in service.py.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import get_args

from pydantic import TypeAdapter, ValidationError

from platform_api.orchestration.agents import (
    CardSpec,
    CardToolId,
    InputKind,
    ProposedIntentIn,
    ToolId,
    ToolKind,
)
from platform_api.orchestration.approvals import AnyApprover, ApprovalPolicy, ApprovalStep
from platform_api.orchestration.spec import CardsTask
from platform_api.orchestration.watch import Unusable
from platform_api.orchestration.write_actions import (
    Binding,
    ProposedIntent,
    UnboundIntent,
    WriteAction,
    bind,
)
from platform_api.shared import JIRA_PROJECT_PATTERN, STORED_JIRA_PROJECT_PATTERN
from platform_api.wire import RepoName

TEXT_LIMIT = 200
TITLE_LIMIT = 200
BODY_LIMIT = 5000
MAX_PROPOSED = 10
MAX_APPROVERS = 2
APPROVER_LABELS = ("Team approver", "Second approver")

_repo_name = TypeAdapter(RepoName)
CONFLUENCE_PAGE_ID = re.compile(r"[0-9]{1,20}")


@dataclass(frozen=True)
class ToolRule:
    id: ToolId
    kind: ToolKind
    name: str
    description: str
    target_input: InputKind | None = None
    """For a write: the kind of the card's one input that names where the write lands."""
    min_approvers: int | None = None
    connector: str | None = None
    operation: str | None = None
    target_key: str | None = None
    action_name: str | None = None
    """How the run line words the write, such as "Create Jira tickets"."""
    scope_input: InputKind | None = None
    """For a read: the kind of the card's one input that limits what the tool may read."""
    system: str = ""
    """What it reaches, in words, such as "Maven Central and npm"."""
    in_cards: bool = True
    """Whether an agent card can use it. False for a tool only the Software watchlist check runs."""


TOOL_RULES: tuple[ToolRule, ...] = (
    ToolRule(
        "github.read_releases",
        "read",
        "Read GitHub releases",
        "Reads the newest releases of a public GitHub repository.",
        system="GitHub",
    ),
    # ADR 0025. The Version checker runs these two itself on the Software watchlist, so they are
    # listed for people to see, and no agent card can use them.
    ToolRule(
        "packages.read_versions",
        "read",
        "Read Maven Central and npm",
        "Reads every version a package has on Maven Central or npm, so the Version checker can "
        "find the newest. Only the Maven and npm packages on the Software watchlist.",
        system="Maven Central and npm",
        in_cards=False,
    ),
    ToolRule(
        "packages.find_vulnerabilities",
        "read",
        "Look up known vulnerabilities in packages",
        "Finds known vulnerabilities in the version we run of each Maven or npm package in OSV, "
        "then reads each one’s official score from NVD. Only the Maven and npm packages on the "
        "Software watchlist, and only a version someone gave.",
        system="OSV and NVD",
        in_cards=False,
    ),
    ToolRule(
        "jira.search",
        "read",
        "Search Jira",
        (
            "Finds tickets in a Jira project by words, status, type, the day they were done, "
            "the day they were created or the day they were last updated. Each ticket comes "
            "with its type and assignee. "
            "A long list is cut at 50, and the agent says so."
        ),
        scope_input="jira_project",
        system="Jira",
    ),
    ToolRule(
        "jira.read_ticket",
        "read",
        "Read a Jira ticket",
        "Reads one Jira ticket.",
        scope_input="jira_project",
        system="Jira",
    ),
    ToolRule(
        "confluence.read_page",
        "read",
        "Read a Confluence page",
        "Reads one Confluence page the card names, as plain lines.",
        scope_input="confluence_page",
        system="Confluence",
    ),
    ToolRule(
        "jira.create_ticket",
        "write",
        "Create a Jira ticket",
        "Proposes a ticket, which Make the approved changes creates.",
        target_input="jira_project",
        min_approvers=1,
        connector="jira",
        operation="create_ticket",
        target_key="project",
        action_name="Create Jira tickets",
        system="Jira",
    ),
)
RULES: Mapping[str, ToolRule] = {rule.id: rule for rule in TOOL_RULES}
TOOL_IDS: tuple[str, ...] = get_args(ToolId.__value__)
INPUT_KINDS: tuple[str, ...] = get_args(InputKind.__value__)

KIND_EXAMPLES: Mapping[str, str] = {
    "github_repo": "owner/name, for example langchain-ai/langgraph",
    "jira_project": (
        "2 or more capital letters, digits or underscores, starting with a letter, for example "
        "MOCK or AB_1"
    ),
    "confluence_page": "the page’s id, the digits after /pages/ in its address, for example 123456",
    "text": f"one line of 1 to {TEXT_LIMIT} characters",
}


def check_value(kind: str, value: str) -> str | None:
    """Why value does not fit its input kind, in plain words, or None when it fits."""
    match kind:
        case "github_repo":
            try:
                _repo_name.validate_python(value)
            except ValidationError:
                return f"Use {KIND_EXAMPLES[kind]}."
        case "jira_project":
            if JIRA_PROJECT_PATTERN.match(value) is None:
                return f"Use {KIND_EXAMPLES[kind]}."
        case "confluence_page":
            if CONFLUENCE_PAGE_ID.fullmatch(value) is None:
                return f"Use {KIND_EXAMPLES[kind]}."
        case "text":
            if not 1 <= len(value) <= TEXT_LIMIT or not value.isprintable():
                return f"Use {KIND_EXAMPLES[kind]}."
        case _:
            return "This kind of input is not known."
    return None


def tools_used(card: CardSpec) -> tuple[CardToolId, ...]:
    """The card's tools, each once, in block order."""
    return tuple(dict.fromkeys(block.tool for block in card.blocks if block.tool is not None))


def write_tools_used(tools: Iterable[str | None]) -> tuple[ToolRule, ...]:
    """The write rules among tool ids, each once, in the order given. Unknown ids and None are
    skipped."""
    rules = (RULES.get(tool) for tool in dict.fromkeys(tool for tool in tools if tool))
    return tuple(rule for rule in rules if rule is not None and rule.kind == "write")


def _stored_value_fits(kind: str, value: str) -> bool:
    """Whether a saved value can still be used. A project key saved before ADR 0035 may have one
    letter, so it is checked against the older shape. New values go through check_value."""
    if kind == "jira_project":
        return STORED_JIRA_PROJECT_PATTERN.match(value) is not None
    return check_value(kind, value) is None


def card_bindings(card: CardSpec, values: Mapping[str, str]) -> Mapping[str, Binding]:
    """Where each of the card's write tools lands, from the tool rules and the card's values.

    Raises ValueError when the card cannot name a target. The builder checks values by kind
    before a run is made, so this is a second line of defence, not the first.
    """
    bindings: dict[str, Binding] = {}
    for rule in write_tools_used(tools_used(card)):
        assert rule.target_input and rule.connector and rule.operation and rule.target_key
        names = [i.name for i in card.inputs if i.kind == rule.target_input]
        if len(names) != 1:
            raise ValueError(f"{card.name} needs exactly one {rule.target_input} input")
        value = values.get(names[0])
        if value is None or not _stored_value_fits(rule.target_input, value):
            raise ValueError(f"{card.name} has no valid value for {names[0]}")
        bindings[rule.id] = Binding(rule.connector, rule.operation, {rule.target_key: value})
    return bindings


def approvers_needed(cards: Iterable[CardSpec], requested: int = 1) -> int:
    """Approvers one run needs: the most any write tool on its cards needs, and never fewer than
    the rules' minimum, at least 1 and at most 2."""
    needed = max(1, requested)
    for card in cards:
        for rule in write_tools_used(tools_used(card)):
            needed = max(needed, rule.min_approvers or 1)
    return min(MAX_APPROVERS, needed)


def cards_policy(cards: Iterable[CardSpec], requested: int = 1) -> ApprovalPolicy:
    count = approvers_needed(cards, requested)
    return ApprovalPolicy(
        tuple(ApprovalStep(label, AnyApprover()) for label in APPROVER_LABELS[:count])
    )


def with_approvers(policy: ApprovalPolicy, count: int) -> ApprovalPolicy:
    """The policy with a step for each Approver an Ask an Approver step asks for after its own,
    so a request never asks fewer than either (DG-ASK). Each is any Approver who is not a party,
    one after the other."""
    added = APPROVER_LABELS[len(policy.steps) : min(count, MAX_APPROVERS)]
    return ApprovalPolicy((*policy.steps, *(ApprovalStep(a, AnyApprover()) for a in added)))


@dataclass(frozen=True)
class CardIntent:
    card_id: str
    intent: ProposedIntent


@dataclass(frozen=True)
class ReviewedCards:
    intents: tuple[CardIntent, ...]


def _fields_problem(tool: str, fields: Mapping[str, object]) -> str | None:
    """Why fields are not the tool's argument shape, or None when they are."""
    match tool:
        case "jira.create_ticket":
            if set(fields) != {"title", "body"}:
                return "its fields are not exactly a title and a body"
            title, body = fields["title"], fields["body"]
            if not isinstance(title, str) or not isinstance(body, str):
                return "its title or body is not text"
            if not title.strip() or len(title) > TITLE_LIMIT:
                return f"its title is empty or longer than {TITLE_LIMIT} characters"
            if len(body) > BODY_LIMIT:
                return f"its body is longer than {BODY_LIMIT} characters"
            return None
        case _:
            return "the platform has no rule for its fields"


def review_cards(task: CardsTask, proposed: Sequence[ProposedIntentIn]) -> ReviewedCards | Unusable:
    """Reads the agents' proposals against the cards the run was given.

    The agents' words are untrusted input (ADR 0008), so nothing is kept until it fits: each
    proposal names a card in the run, is a write tool that card's blocks use, and has exactly
    the tool's fields. Where the write lands is not read from here at all. It comes from the
    card's binding.
    """
    if len(proposed) > MAX_PROPOSED:
        return Unusable(
            f"The agents proposed {len(proposed)} actions, and {MAX_PROPOSED} is the most"
        )
    cards = {run.card.id: run.card for run in task.agents}
    reviewed: list[CardIntent] = []
    for item in proposed:
        card = None if item.subject is None else cards.get(item.subject)
        if card is None:
            return Unusable("The agents proposed an action for an agent that is not in this run")
        rule = RULES.get(item.kind)
        if rule is None or rule.kind != "write" or item.kind not in tools_used(card):
            return Unusable(f"{card.name} proposed an action its card does not allow")
        problem = _fields_problem(item.kind, item.fields)
        if problem is not None:
            return Unusable(f"{card.name} proposed a {rule.name.lower()} but {problem}")
        reviewed.append(
            CardIntent(card.id, ProposedIntent(item.kind, dict(item.fields), item.reason))
        )
    return ReviewedCards(tuple(reviewed))


def bind_cards(task: CardsTask, reviewed: ReviewedCards) -> tuple[WriteAction, ...] | UnboundIntent:
    """Binds each proposal with its own card's bindings, in the order proposed, so two cards can
    write to two projects."""
    by_card = {run.card.id: run.bindings for run in task.agents}
    actions: list[WriteAction] = []
    unbound: list[str] = []
    for item in reviewed.intents:
        match bind([item.intent], by_card[item.card_id]):
            case UnboundIntent(kinds):
                unbound.extend(kind for kind in kinds if kind not in unbound)
            case bound:
                actions.extend(bound)
    return UnboundIntent(tuple(unbound)) if unbound else tuple(actions)


def read_pages(task: CardsTask, card: str) -> frozenset[str]:
    """The Confluence pages one card of the run may read: the page ids its confluence_page inputs
    hold. The agent runtime's code names the card and the model names the page, so text the
    agent read can never steer it past them (the security review of DG15)."""
    return frozenset(
        run.values[item.name]
        for run in task.agents
        if run.card.id == card
        for item in run.card.inputs
        if item.kind == "confluence_page" and item.name in run.values
    )


def read_projects(task: CardsTask, card: str) -> frozenset[str]:
    """The Jira projects one card of the run may read: the project keys its jira_project inputs
    hold. The agent runtime's code names the card, never the model, so a card's model can't
    read the project of another card of the same run."""
    return frozenset(
        run.values[item.name]
        for run in task.agents
        if run.card.id == card
        for item in run.card.inputs
        if item.kind == "jira_project" and item.name in run.values
    )
