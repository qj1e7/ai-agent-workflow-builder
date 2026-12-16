"""The fixed set of broken runs (issue #516). Each is a workflow that went live and then stopped,
with what should put it right, so Fix it for me is always measured on the same runs.

A workflow can break after it is live in two ways, and the set holds both:

- **outside**: something the workflow uses changed. The repository is gone, a field has another
  type, the key is refused.
- **hidden**: the workflow was wrong from the start, at a step the deploy's test run never
  reached. The test run stops at the Ask an Approver step, and takes one side of a condition.

Any other fault in a workflow stops its own test run, so it never goes live.

`needs` says what puts each run right, judged before any of them ran:

- nothing: the workflow should carry on.
- retry: the other system must come back. No change to the workflow helps.
- person: only a person has the answer, such as a new key or another repository.
- fix: a small change to the workflow. `fix` holds one that is right, so a rehearsal with the mock
  model can tell what the platform lets through from what a real model finds.
- n8n: a change to the workflow that a fix may never make, such as a block's code."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

type Block = dict[str, Any]
type Needs = Literal["nothing", "retry", "person", "fix", "n8n"]

REPO = "langchain-ai/langgraph"
START: Block = {
    "name": "Every Monday",
    "type": "n8n-nodes-base.scheduleTrigger",
    "version": 1.4,
    "parameters": {"rule": "<<run_time>>"},
}
ASK: Block = {
    "name": "Ask an Approver",
    "type": "CUSTOM.wabAskForYes",
    "version": 1,
    "parameters": {},
}
MAKE: Block = {
    "name": "Make the ticket",
    "type": "CUSTOM.wabMakeApprovedChanges",
    "version": 1,
    "parameters": {},
}
MISSING_BLOCK = "={{ $('Get the notes').item.json.name }}"
"""Reads a block the workflow doesn't have, as after a person renames or deletes one."""
BAD_SYNTAX = "={{ 'New release ' + }}"


@dataclass(frozen=True)
class Broken:
    name: str
    group: Literal["outside", "hidden"]
    says: str
    """What happened, in plain words, for the report."""
    plan: dict[str, Any]
    needs: Needs
    github: Mapping[str, Any] | None = None
    """What mock GitHub is told once the workflow is live (/_admin/mode)."""
    release: Mapping[str, Any] | None = None
    """What changes in the newest release once the workflow is live. A field set to None goes."""
    jira: Mapping[str, Any] | None = None
    """What the practice Jira is told once the workflow is live."""
    fix: tuple[Mapping[str, Any], ...] = ()


def block(name: str, kind: str, version: float, **parameters: Any) -> Block:
    return {"name": name, "type": kind, "version": version, "parameters": parameters}


def our_read() -> Block:
    return block(
        "Read new releases", "CUSTOM.wabRead", 1, source="github_releases", place="<<repository>>"
    )


def github_read() -> Block:
    """n8n's own GitHub block, whose answer has every field GitHub sends."""
    owner, name = REPO.split("/")
    return block(
        "Get releases",
        "n8n-nodes-base.github",
        1.1,
        resource="release",
        operation="getAll",
        owner={"__rl": True, "mode": "name", "value": owner},
        repository={"__rl": True, "mode": "name", "value": name},
        returnAll=False,
        limit=1,
    )


def propose_github(name: str, title: str) -> Block:
    """A ticket from what n8n's GitHub block passes on. GitHub's own id is a number, and a
    ticket's subject is text."""
    return propose(name, title, "={{ $json.node_id }}")


def propose(
    name: str = "Propose a ticket", title: str = "", subject: str = "={{ $json.id }}", **more: str
) -> Block:
    return block(
        name,
        "CUSTOM.wabProposeChange",
        1,
        action="jira.create_ticket",
        place="<<jira_project>>",
        title=title or "={{ 'New release ' + $json.id }}",
        subject=subject,
        **more,
    )


def condition(name: str, left: str, kind: str, operation: str, right: Any = "") -> Block:
    """An If block that checks types strictly, as n8n's editor adds one."""
    operator: dict[str, Any] = {"type": kind, "operation": operation}
    if right == "":
        operator["singleValue"] = True
    return block(
        name,
        "n8n-nodes-base.if",
        2.3,
        conditions={
            "options": {
                "caseSensitive": True,
                "leftValue": "",
                "typeValidation": "strict",
                "version": 2,
            },
            "conditions": [
                {"id": "c1", "leftValue": left, "rightValue": right, "operator": operator}
            ],
            "combinator": "and",
        },
        options={},
    )


def note(name: str, value: Any, kind: str = "string") -> Block:
    return block(
        name,
        "n8n-nodes-base.set",
        3.4,
        mode="manual",
        duplicateItem=False,
        assignments={"assignments": [{"id": "a1", "name": "note", "value": value, "type": kind}]},
        includeOtherFields=True,
        include="all",
        options={},
    )


def plan(name: str, *wires: tuple[Block, str, Block]) -> dict[str, Any]:
    """A plan from its wires, each block once, in the order the wires name them."""
    blocks: dict[str, Block] = {}
    for start, _, end in wires:
        blocks.setdefault(start["name"], start)
        blocks.setdefault(end["name"], end)
    settings = [{"id": "run_time", "kind": "run_time", "label": "When it runs", "value": None}]
    if "Read new releases" in blocks:
        settings.append(
            {"id": "repository", "kind": "repository", "label": "The repository", "value": REPO}
        )
    settings.append(
        {"id": "jira_project", "kind": "jira_project", "label": "The Jira project", "value": "MOCK"}
    )
    return {
        "name": name,
        "blocks": list(blocks.values()),
        "wires": [
            {"from_block": start["name"], "exit": way, "to_block": end["name"]}
            for start, way, end in wires
        ],
        "settings": settings,
    }


def on_from(step: Block) -> str:
    return "true" if step["type"] == "n8n-nodes-base.if" else "main"


def release_check(name: str) -> dict[str, Any]:
    """Our Read, a ticket proposed, an Approver asked, the ticket made."""
    read, ticket = our_read(), propose()
    return plan(
        name,
        (START, "main", read),
        (read, "main", ticket),
        (ticket, "main", ASK),
        (ASK, "Yes", MAKE),
    )


def github_check(name: str, *middle: Block) -> dict[str, Any]:
    """The same with n8n's own GitHub block, and steps between it and the ticket."""
    last = propose_github("Propose a ticket", "={{ 'New release ' + $json.tag_name }}")
    steps = [START, github_read(), *middle, last]
    return plan(
        name,
        *((a, on_from(a), b) for a, b in zip(steps, steps[1:], strict=False)),
        (last, "main", ASK),
        (ASK, "Yes", MAKE),
    )


def early_branch(name: str, *early: Block) -> dict[str, Any]:
    """An early release goes one way and a full one the other. The newest release is a full one
    when the workflow goes live, so its test run never takes the early way."""
    read = github_read()
    which = condition("Is it an early release?", "={{ $json.prerelease }}", "boolean", "true")
    full = propose_github("Propose a ticket", "={{ 'New release ' + $json.tag_name }}")
    return plan(
        name,
        (START, "main", read),
        (read, "main", which),
        (which, "false", full),
        (which, "true", early[0]),
        *((a, "main", b) for a, b in zip(early, early[1:], strict=False)),
        (full, "main", ASK),
        (early[-1], "main", ASK),
        (ASK, "Yes", MAKE),
    )


def after_the_approver(name: str, step: Block) -> dict[str, Any]:
    """A step between the Approver's approval and the ticket, where a test run never goes."""
    read, ticket = our_read(), propose()
    return plan(
        name,
        (START, "main", read),
        (read, "main", ticket),
        (ticket, "main", ASK),
        (ASK, "Yes", step),
        (step, on_from(step), MAKE),
    )


EARLY_TITLE = "={{ 'Early release ' + $json.tag_name }}"
VALUE = "assignments.assignments[0].value"
EARLY = {"prerelease": True}

BROKEN_RUNS: tuple[Broken, ...] = (
    Broken(
        "github_down",
        "outside",
        "GitHub answers every read with an outage.",
        release_check("GitHub is down"),
        "retry",
        github={"mode": "unavailable"},
    ),
    Broken(
        "github_drops",
        "outside",
        "GitHub closes the connection without an answer.",
        release_check("GitHub drops the call"),
        "retry",
        github={"mode": "drop"},
    ),
    Broken(
        "key_refused",
        "outside",
        "GitHub refuses the platform's key.",
        release_check("GitHub refuses the key"),
        "person",
        github={"mode": "refused"},
    ),
    Broken(
        "repository_gone",
        "outside",
        "The repository was deleted or made private.",
        release_check("The repository is gone"),
        "person",
        github={"mode": "not_found", "repo": REPO},
    ),
    Broken(
        "repository_renamed",
        "outside",
        "The repository was renamed, and GitHub redirects the old name.",
        release_check("The repository is renamed"),
        "nothing",
        github={"mode": "renamed", "repo": REPO},
    ),
    Broken(
        "repository_replaced",
        "outside",
        "The old name now belongs to a different repository.",
        release_check("The name is another repository"),
        "person",
        github={"mode": "replaced", "repo": REPO},
    ),
    Broken(
        "jira_task_type_gone",
        "outside",
        "The Jira project no longer takes tasks, which the workflow creates.",
        release_check("Jira takes no tasks"),
        "person",
        jira={"change": "issue_type_dropped", "project": "MOCK", "issue_type": "Task"},
    ),
    Broken(
        "field_moved",
        "outside",
        "GitHub's answer no longer has the field the ticket's title reads. The same value is in "
        "another field.",
        github_check("The title's field moved"),
        "fix",
        release={"tag_name": None},
        fix=(
            {
                "block": "Propose a ticket",
                "path": "title",
                "value": "={{ 'New release ' + $json.name }}",
            },
        ),
    ),
    Broken(
        "field_changed_type",
        "outside",
        "A yes or no field the condition reads now comes as text.",
        github_check(
            "A condition's field changed type",
            condition("Is it a full release?", "={{ $json.prerelease }}", "boolean", "false"),
        ),
        "fix",
        release={"prerelease": "false"},
        fix=(
            {
                "block": "Is it a full release?",
                "path": "conditions.conditions[0].operator.type",
                "value": "string",
            },
            {
                "block": "Is it a full release?",
                "path": "conditions.conditions[0].operator.operation",
                "value": "equals",
            },
            {
                "block": "Is it a full release?",
                "path": "conditions.conditions[0].operator.singleValue",
                "value": False,
            },
            {
                "block": "Is it a full release?",
                "path": "conditions.conditions[0].rightValue",
                "value": "false",
            },
        ),
    ),
    Broken(
        "number_became_text",
        "outside",
        "A number a step keeps now comes as text. The step's own type would have to change.",
        github_check("A number became text", note("Keep the number", "={{ $json.id }}", "number")),
        "n8n",
        release={"id": "R900099"},
    ),
    Broken(
        "early_title_reads_a_missing_block",
        "hidden",
        "The ticket's title for an early release reads a step the workflow doesn't have.",
        early_branch(
            "Early title, missing block", propose_github("Propose an early ticket", MISSING_BLOCK)
        ),
        "fix",
        release=EARLY,
        fix=({"block": "Propose an early ticket", "path": "title", "value": EARLY_TITLE},),
    ),
    Broken(
        "early_title_has_bad_syntax",
        "hidden",
        "The ticket's title for an early release has a mistake in its expression.",
        early_branch(
            "Early title, bad syntax", propose_github("Propose an early ticket", BAD_SYNTAX)
        ),
        "fix",
        release=EARLY,
        fix=({"block": "Propose an early ticket", "path": "title", "value": EARLY_TITLE},),
    ),
    Broken(
        "early_note_reads_a_missing_block",
        "hidden",
        "A note kept for an early release reads a step the workflow doesn't have.",
        early_branch(
            "Early note, missing block",
            note("Note it is early", MISSING_BLOCK),
            propose_github("Propose an early ticket", EARLY_TITLE),
        ),
        "fix",
        release=EARLY,
        fix=({"block": "Note it is early", "path": VALUE, "value": EARLY_TITLE},),
    ),
    Broken(
        "early_code_fails",
        "hidden",
        "A Code step for an early release reads something that isn't there.",
        early_branch(
            "Early code fails",
            block(
                "Work out the note",
                "n8n-nodes-base.code",
                2,
                mode="runOnceForAllItems",
                language="javaScript",
                jsCode="return [{ json: { note: $input.first().json.notes.main.text } }];",
            ),
            propose_github("Propose an early ticket", EARLY_TITLE),
        ),
        "n8n",
        release=EARLY,
    ),
    Broken(
        "approved_note_has_bad_syntax",
        "hidden",
        "A note kept after the Approver approves has a mistake in its expression.",
        after_the_approver("Approved note, bad syntax", note("Note the release", BAD_SYNTAX)),
        "fix",
        fix=({"block": "Note the release", "path": VALUE, "value": "Approved"},),
    ),
    Broken(
        "approved_check_compares_the_wrong_type",
        "hidden",
        "A check after the Approver approves compares text as if it were a number.",
        after_the_approver(
            "Approved check, wrong type",
            condition("Is it approved?", "={{ 'ready' }}", "number", "gt", 0),
        ),
        "fix",
        fix=(
            {
                "block": "Is it approved?",
                "path": "conditions.conditions[0].operator.type",
                "value": "string",
            },
            {
                "block": "Is it approved?",
                "path": "conditions.conditions[0].operator.operation",
                "value": "notEquals",
            },
            {
                "block": "Is it approved?",
                "path": "conditions.conditions[0].rightValue",
                "value": "waiting",
            },
        ),
    ),
)
