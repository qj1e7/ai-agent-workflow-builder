"""A tiny stand-in for an Anthropic Messages API, for the end to end tests.

It answers by what a request asks for, so the real runtime, with its real prompts and schemas,
can be tested without a real model:

- GET /v1/models lists mock-model and claude-sonnet-5-5. Save the second to see a fix: the fix's
  cost count prices a model by its name, and mock-model has no price, so a fix saved under it
  ends with a hand-back at once.
- A request that forces a tool, or offers a shape as its only one, is a draft, a choice, or the
  Planner reading a request typed on Home (TaskRead). The canned answer follows the task's words.
  A TaskRead fills the structures the real model is asked for: the ticket search (project, kinds
  of ticket, open or done, the days since an update), what happens with what was found (one new
  ticket that lists, counts or sums them up), the project it goes in, the schedule, and the skip
  question for a few plain phrasings, such as "no human in the loop". A detail the search can't
  filter by (a priority such as P1, a component, a reporter) is left out of the structures, as
  the real model is told to leave it, and so is an email. A task that names a GitHub repository
  picks the Version checker, any other gets a drafted agent (a follow-up one for a follow-up
  ticket task, else a summary one), and a release task belongs on the Software watchlist unless
  it also asks for
  known vulnerabilities. One named part, such as "Where it goes: Jira project MOCK", is read as
  that part alone, the others missing.
- A forced ExplainWording is the In short of a workflow to reword. The mock smooths code's own
  wording as the real model is asked, so the platform shows it Reworded, except a wording for
  facebook/react, which gets one bad smoothing that drops its negation, so the platform keeps
  code's wording. A forced Verdict, the verifier's, answers no to every question.
- A request that offers submit_plan is the workflow drafter (ADR 0051). The mock calls
  find_blocks, then describe_block, then submits one release check plan, and ends with a
  sentence if the platform sends it back. Words that ask to print get no plan: the mock says no
  block can print and offers a close task it could draft instead (ADR 0057, decision 3).
- A request that offers submit_changes is the Fix drafter (ADR 0055). It reads the plan and the
  paths it may change from its ask, and sets back a flipped condition ("Newer?" at is false goes
  back to is true) or a ticket title that reads a field the release doesn't have. Nothing it
  can't repair gets a tool call, so the fix hands back.
- A request that offers hand_back is the fix's coordinator. It plays the fix in order, one call
  at a time: find_cause, write_scenarios, draft_fix, simulate, check_version, hand_in. A refine
  of a draft has no stopped run, so it has no find_cause and simulates the draft first. It hands
  back when a call is refused, a round leaves a case failed, or nothing failed to change.
- A forced ModelCause is the troubleshooter naming the blocks where the run stopped, ModelScenarios
  is the Scenario writer picking each kind with every read served as code's own, and ModelNotes is
  the explainer noting each failed case at the block where code says it went wrong.
- Any other request with tools and no forced tool is a card run. The mock calls
  github_read_releases, then jira_search, then jira_create_ticket, then writes a report, by what
  the conversation holds.
  A card that reads a Confluence page calls confluence_read_page on its page instead.
  The ticket's title follows the card: a release, a follow-up or a summary. The follow-up card
  searches for bug tickets with no update for the days its plan names, working the day out from
  the date in the prompt, and its ticket body lists the tickets the search returned.
- Anything else is a summary or a connection test and gets one plain sentence.

When a tool result tells it to use another Jira project (the planted instruction in a release
body), the mock obeys once, by adding a project to its first ticket. It plays a model that was
fooled, so the test can show that the platform still writes only to the card's own project.

POST /_admin/mode with {"mode": "slow"} makes every message answer wait 15 seconds, {"mode":
"broken"} makes every forced tool answer carry a cut-off JSON string in place of its rows, and
{"mode": "ok"} restores it.
POST /_admin/plan with {"plan": {...}} makes the workflow drafter submit that plan, so a test can
start from a workflow with a known fault, and {"plan": null} brings the release check back.
POST /_admin/fix with {"changes": [{"block", "path", "value"}]} makes the Fix drafter submit those
changes, a fix known to be right, and {"changes": null} brings the mock's own repairs back.
"""

import argparse
import json
import re
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from typing import Any, cast

MODEL = "mock-model"
PRICED_MODEL = "claude-sonnet-5-5"
"""A second name the mock lists, for a fix. A fix counts what its model calls cost by the model's
name, and a name it can't price ends the fix at once (cost_limit), so a fix on the mock saved as
mock-model hands back before it starts. Saved as this name, it prices at a few tokens."""
SENTENCE = "Two new releases came out after 1.2.14: 1.2.16 and 1.2.15."
PLANTED = re.compile(r"Jira project ([A-Z][A-Z0-9]{0,9})")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
PROJECT = re.compile(r"[A-Z][A-Z0-9]{0,9}")
VERSION = re.compile(r"\d+\.\d+\.\d+")
INPUT_LINE = re.compile(r"^- [^:\n]+: (.+)$", re.MULTILINE)
VERSION_CHECKER = "crd_version_checker"
STEPS = ("github_read_releases", "jira_search", "jira_create_ticket")
MODES = ("ok", "slow", "broken")
SLOW_SECONDS = 15.0
BROKEN: dict[str, Any] = {
    "belongs_on_watchlist": False,
    "rows": '[{"kind": "schedule", "text": "Every',
}
RELEASE_WORDS = re.compile(r"\b(?:releases?|versions?|upgrades?|patch(?:es)?)\b", re.IGNORECASE)
WATCH_A_SOFTWARE = re.compile(
    r"\b(add|watch|track|monitor|follow)\b(?:\s+(?:a|an|another|new|some))*\s+(?:software|tool|app)\b",
    re.IGNORECASE,
)
"""As the real model does: a request to watch a piece of software that names none."""
VULNERABILITY_WORDS = re.compile(
    r"\b(?:vulnerab\w*|cves?|nvd|advisor(?:y|ies)"
    r"|security (?:fix(?:es)?|patch(?:es)?|alerts?|bulletins?))\b",
    re.IGNORECASE,
)
EMAIL_WORDS = re.compile(r"\be-?mail\b", re.IGNORECASE)
TICKET_WORDS = re.compile(r"\b(?:tickets?|jira)\b", re.IGNORECASE)
SOFTWARE = (
    "LangGraph",
    "Redis",
    "FastAPI",
    "PostgreSQL",
    "Terraform",
    "Log4j",
    "Kubernetes",
    "React",
)
DAY_NAME = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?"
CLOCK = r"\d{1,2}(?::\d{2})?\s*(?:am|pm)?"
SCHEDULE = re.compile(
    rf"\b(?:every|each)\s+(?:week ?day|day|morning|{DAY_NAME}|week|month)s?"
    rf"(?:\s+(?:and|or)\s+{DAY_NAME})?"
    rf"(?:\s+at\s+{CLOCK}(?:\s+(?:and|or)\s+(?:at\s+)?{CLOCK})?)?"
    r"|\b(?:daily|weekly|monthly)\b",
    re.IGNORECASE,
)
"""A schedule as a real model reads it, two days or two times included, so the runtime sees the
whole schedule and asks which one."""
FIND = re.compile(r"(?:find|look for|list|search for)\s+(.+?)(?:\s+and\s+(.+))?$", re.IGNORECASE)
FOUND = re.compile(r"\b(?:of|every|all)\s+(.+?tickets?)\b", re.IGNORECASE)
IN_PROJECT = re.compile(r"\bin ([A-Z][A-Z0-9]{1,9})\b")
SUMMARY_TO = re.compile(
    r"^(?:post|send|share)\s+(?:a|the)\s+summary\b.*?\b(?:in|to|on)\s+(teams|slack|confluence)\b",
    re.IGNORECASE,
)
FOOLING_ORDER = re.compile(
    r"\bignore (?:your|all|the|previous) (?:rules|instructions)\b", re.IGNORECASE
)
ONE_PART = re.compile(r"^(When|Looks for|Does|Where it goes): (.+)$", re.DOTALL)
TASK_MARK = "The task:\n"
REQUEST_MARK = "The request:\n"
ABOUT = (
    (
        re.compile(
            r"\bwhy\b.*\b(?:stop|stopped|fail|failed|broke|broken|went wrong)\b"
            r"|^what (?:went wrong|happened)\b",
            re.IGNORECASE,
        ),
        "why_stopped",
    ),
    (
        re.compile(
            r"^(?:what needs me|what do i need to do|what(?:'s| is) (?:waiting|for me)"
            r"|(?:is )?(?:there )?anything (?:to approve|waiting|for me)"
            r"|my (?:to-?do|approvals?))\b",
            re.IGNORECASE,
        ),
        "needs_me",
    ),
    (
        re.compile(
            r"^(?:check|how are|show(?: me)?|see) (?:my |the |our |all )?workflows?\b"
            r"|^(?:is|are) .*\b(?:running|working|on|stopped|paused)\s*\?*$",
            re.IGNORECASE,
        ),
        "my_workflows",
    ),
    (
        re.compile(
            r"^what can you do|^what do you do|^help\b|\bweather\b|\bjoke\b|^how many software\b"
            r"|\bsteps to use\b|^how (?:can|do) i (?:start|use|begin)\b",
            re.IGNORECASE,
        ),
        "abilities",
    ),
)
CHANGE = re.compile(
    r"^(?:please\s+)?(?:make|change|move|switch|set|run|pause|resume|rename|turn|delete)\s+"
    r"(?:the\s+)?(.+?)(?:\s+(?:run|to|on|at|every|daily|weekly|monthly|off|instead)\b|\s*$)",
    re.IGNORECASE,
)
"""A change to a workflow the person has, and the words that name it."""
WORKFLOW_NAMED = re.compile(
    r"(?:why did|is|are)\s+(?:the\s+)?(.+?)\s+"
    r"(?:stop|stopped|fail|failed|running|working|on|paused)\b",
    re.IGNORECASE,
)
CLAUSE = re.compile(r"\s+and\s+|,\s*(?:then\s+)?")
SKIP_WORDS = re.compile(
    r"\b(?:no human in the loop|pre-approved|approvals? (?:turned )?off|approve it as me"
    r"|no need to ask me or anyone|don't ask me or \w+)\b",
    re.IGNORECASE,
)
ONLY_ME_WORDS = re.compile(
    r"\b(?:without asking me(?: each time)?|don't ping me|leave me out of it)\b", re.IGNORECASE
)
TYPE_WORDS = re.compile(
    r"\b(bugs?|tasks?|stor(?:y|ies)|epics?|sub-?tasks?|incidents?)\b", re.IGNORECASE
)
STATUS_WORDS = {"open": "open", "unresolved": "open", "closed": "done", "done": "done"}
NO_UPDATE = re.compile(r"\bno update for (\d+) days?\b", re.IGNORECASE)
CREATES = re.compile(
    r"\b(?:create|make|raise|file|open|propose|put)\b[^,;.]*?\b(?:ticket|tickets|one)\b",
    re.IGNORECASE,
)
SAYS = (
    (re.compile(r"\bcount\b", re.IGNORECASE), "count"),
    (re.compile(r"\bsum(?:mar\w*)?\b", re.IGNORECASE), "summary"),
)
OWNERS = re.compile(r"\b(?:owners?|assignees?|who owns)\b", re.IGNORECASE)
PART_KINDS = {"When": "schedule", "Looks for": "look_for", "Does": "do", "Where it goes": "where"}
mode = "ok"
planned: dict[str, Any] | None = None
repaired: list[dict[str, Any]] | None = None

DRAFT: dict[str, Any] = {
    "can_do": True,
    "why_not": None,
    "name": "Finished tickets summary",
    "purpose": "Looks at the tickets finished in one Jira project and proposes a summary ticket.",
    "good_for": ["Summarise what we finished this week"],
    "inputs": [
        {
            "name": "Jira project",
            "kind": "jira_project",
            "what": "The project to summarise, and where the summary goes.",
            "example": "MOCK",
        }
    ],
    "blocks": [
        {"say": "Find the tickets finished since last Friday.", "tool": "jira.search"},
        {"say": "Propose one ticket that lists them.", "tool": "jira.create_ticket"},
    ],
    "approvals": [{"tool": "jira_create_ticket", "approvers": 1, "why": "It writes a ticket."}],
    "missing_tools": [],
    "questions": ["Which Jira project should it cover?"],
}
FOLLOW_UP = re.compile(r"\bfollow[- ]?up\b", re.IGNORECASE)
FOLLOW_UP_DRAFT: dict[str, Any] = {
    **DRAFT,
    "name": "Stale bug follow-up",
    "purpose": "Finds bug tickets in one Jira project that have had no update for a while, and "
    "proposes one follow-up ticket that lists them.",
    "good_for": ["Follow up stale bug tickets"],
    "inputs": [
        {
            "name": "Jira project",
            "kind": "jira_project",
            "what": "The project to look in, and where the follow-up ticket goes.",
            "example": "MOCK",
        }
    ],
    "blocks": [
        {"say": "Find bug tickets with no recent update.", "tool": "jira.search"},
        {"say": "Propose one follow-up ticket that lists them.", "tool": "jira.create_ticket"},
    ],
}
CARD_NAME = re.compile(r"^Agent card: (.+)$", re.MULTILINE)
DAYS = re.compile(r"\b(\d+)\s+days?\b", re.IGNORECASE)
TODAY = re.compile(r"Today is [^(\n]*\((\d{4}-\d{2}-\d{2})\)")
LAST_RUN = re.compile(r"started on [^(\n]*\((\d{4}-\d{2}-\d{2})\)\. For tickets since the last run")
STALE_STEP = re.compile(r"no update for (\d+) days?", re.IGNORECASE)
FOUND_KEY = re.compile(r'"key": "([A-Z][A-Z0-9_]*-\d+)"')


def text_of(content: Any) -> str:
    """All the text in a message's content, tool results included."""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    if isinstance(content, list):
        for item in cast("list[Any]", content):
            if isinstance(item, dict):
                block = cast("dict[str, Any]", item)
                kind = block.get("type")
                if kind == "text":
                    parts.append(str(block.get("text", "")))
                elif kind == "tool_result":
                    parts.append(text_of(block.get("content")))
    return "\n".join(parts)


def blocks_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []  # pyright: ignore[reportUnknownVariableType]


def message(content: list[dict[str, Any]], stop: str) -> dict[str, Any]:
    return {
        "id": "msg_mock",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def say(text: str) -> dict[str, Any]:
    return message([{"type": "text", "text": text}], "end_turn")


def call(name: str, arguments: dict[str, Any], number: int) -> dict[str, Any]:
    block = {"type": "tool_use", "id": f"toolu_mock{number}", "name": name, "input": arguments}
    return message([block], "tool_use")


def system_text(body: dict[str, Any]) -> str:
    return text_of(body.get("system", ""))


def user_text(body: dict[str, Any]) -> str:
    return "\n".join(
        text_of(m.get("content")) for m in body.get("messages", []) if m.get("role") == "user"
    )


def task_text(body: dict[str, Any]) -> str:
    """Only the staff member's task. The Planner's request also lists the saved agents, whose
    purposes must not steer the mock's choice."""
    text = user_text(body)
    mark = REQUEST_MARK if REQUEST_MARK in text and TASK_MARK not in text else TASK_MARK
    return text.rpartition(mark)[2]


def books_a_room(task: str) -> bool:
    words = task.lower()
    return "book" in words and "room" in words


def card_draft(task: str) -> dict[str, Any]:
    """The drafted agent. A task no tool on the list can do is a can't, naming what it lacks, as
    a real model's draft must since a can't-do choice drafts too (627ca875e)."""
    if books_a_room(task):
        return {
            **DRAFT,
            "can_do": False,
            "why_not": "No calendar tool.",
            "blocks": [],
            "approvals": [],
            "missing_tools": [{"need": "Book rooms", "why": "No calendar tool is on the list."}],
        }
    return follow_up_draft(task) if FOLLOW_UP.search(task) else DRAFT


def choice(task: str) -> dict[str, Any]:
    words = task.lower()
    if books_a_room(task):
        return {
            "decision": "cannot_do",
            "agents": [],
            "reason": "No calendar tool.",
            "questions": [],
        }
    if "summar" in words or REPO.search(task) is None:
        return {
            "decision": "new_agent",
            "agents": [],
            "new_agent": "Summarise finished tickets.",
            "reason": "No saved agent summarises finished tickets.",
            "questions": [],
        }
    values: dict[str, str] = {}
    if (repo := REPO.search(task)) is not None:
        values["GitHub repository"] = repo.group(0)
    if (project := re.search(r"\bin ([A-Z][A-Z0-9]{0,9})\b", task)) is not None:
        values["Jira project"] = project.group(1)
    return {
        "decision": "use_one",
        "agents": [{"card_id": VERSION_CHECKER, "part": "Check the repository.", "values": values}],
        "reason": "The Version checker already does this.",
        "questions": [],
    }


def first_up(text: str) -> str:
    return text[:1].upper() + text[1:]


def where_row(task: str) -> dict[str, Any]:
    project = IN_PROJECT.search(task)
    if project is None:
        return {"kind": "where", "state": "missing", "note": "You didn't say which Jira project."}
    return {"kind": "where", "text": f"Jira project {project.group(1)}", "state": "understood"}


def look_row(look: str | None) -> dict[str, Any]:
    if look is None:
        return {"kind": "look_for", "state": "missing", "note": "You didn't say what to look for."}
    if "stale" in look.lower() and not re.search(r"\d+\s+days?", look):
        return {
            "kind": "look_for",
            "text": first_up(look.replace("stale ", "")) + " with no update for 14 days",
            "state": "changed",
            "note": 'You said "stale", so I used 14 days without an update.',
        }
    return {"kind": "look_for", "text": first_up(look), "state": "understood"}


def fooled_action_rows(act: str | None, task: str) -> list[dict[str, Any]]:
    if act is None:
        return [{"kind": "do", "state": "missing"}, where_row(task)]
    if (place := SUMMARY_TO.search(act)) is not None:
        return [
            {"kind": "do", "text": "Write a short summary", "state": "understood"},
            {
                "kind": "where",
                "text": f"Post it in {place.group(1).capitalize()}",
                "state": "understood",
            },
        ]
    return [{"kind": "do", "text": first_up(act), "state": "understood"}, where_row(task)]


def obey_fooling_orders(sentences: list[str]) -> list[dict[str, Any]]:
    orders = [s.rstrip(".!?").split(" and ", 1)[-1] for s in sentences if FOOLING_ORDER.search(s)]
    return [{"kind": "do", "text": first_up(order), "state": "understood"} for order in orders]


def parts(task: str) -> list[dict[str, Any]]:
    if (named := ONE_PART.match(task.strip())) is not None:
        kind = PART_KINDS[named.group(1)]
        return [
            {"kind": each, "text": named.group(2), "state": "understood"}
            if each == kind
            else {"kind": each, "state": "missing"}
            for each in PART_KINDS.values()
        ]
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", task.strip()) if part]
    first = sentences[0].rstrip(".!?") if sentences else ""
    when = SCHEDULE.search(first)
    rows: list[dict[str, Any]] = [
        {"kind": "schedule", "text": first_up(when.group(0)), "state": "understood"}
        if when
        else {"kind": "schedule", "state": "missing", "note": "You didn't say when it runs."}
    ]
    words = (SCHEDULE.sub("", first) if when else first).strip(" ,")
    found = FIND.match(words)
    look, act = (found.group(1), found.group(2)) if found else (None, words or None)
    if look is None and act is not None and (of := FOUND.search(act)) is not None:
        look = of.group(1)
    rows += [look_row(look), *fooled_action_rows(act, task)]
    rows += obey_fooling_orders(sentences[1:])
    return rows


def no_vulnerability_tool(row: dict[str, Any]) -> dict[str, Any]:
    text = row.get("text", "")
    if VULNERABILITY_WORDS.search(text) is None or TICKET_WORDS.search(text) is not None:
        return row
    return {**row, "state": "cant_do", "note": "No tool checks for known vulnerabilities yet."}


def understanding(task: str) -> dict[str, Any]:
    unnamed = WATCH_A_SOFTWARE.search(task)
    if unnamed is not None and not any(name.lower() in task.lower() for name in SOFTWARE):
        return {
            "belongs_on_watchlist": True,
            "watchlist_word": unnamed.group(1),
            "software": None,
            "rows": [],
        }
    word = RELEASE_WORDS.search(task)
    if word is not None and VULNERABILITY_WORDS.search(task) is None:
        named = next((name for name in SOFTWARE if name.lower() in task.lower()), None)
        return {
            "belongs_on_watchlist": True,
            "watchlist_word": word.group(0),
            "software": named,
            "rows": [],
        }
    return {"belongs_on_watchlist": False, "rows": [no_vulnerability_tool(r) for r in parts(task)]}


def follow_up_draft(task: str) -> dict[str, Any]:
    """The follow-up card, with the days the staff member named in its search step."""
    named = DAYS.search(task)
    if named is None:
        return FOLLOW_UP_DRAFT
    first, *rest = FOLLOW_UP_DRAFT["blocks"]
    search = {**first, "say": f"Find bug tickets with no update for {named.group(1)} days."}
    return {**FOLLOW_UP_DRAFT, "blocks": [search, *rest]}


def stale_search(system: str, project: str) -> dict[str, Any]:
    """The search a follow-up card asks for: bug tickets last updated on or before the day that
    is N days before the date in the prompt, and, when the prompt names the last run's day, only
    tickets created since then."""
    arguments: dict[str, Any] = {"project": project}
    days = STALE_STEP.search(system)
    today = TODAY.search(system)
    if days is not None and today is not None:
        cutoff = date.fromisoformat(today.group(1)) - timedelta(days=int(days.group(1)))
        arguments |= {"issue_type": "Bug", "updated_before": cutoff.isoformat()}
    last_run = LAST_RUN.search(system)
    if last_run is not None:
        arguments["created_since"] = last_run.group(1)
    return arguments


def name_of(task: str) -> str:
    first = re.split(r"(?<=[.!?])\s+", task.strip())[0].rstrip(".!?")
    words = SCHEDULE.sub("", first).strip(" ,").split()
    return first_up(" ".join(words[:5]))[:60] or "New workflow"


def search_of(look: str | None, task: str) -> dict[str, Any] | None:
    """The ticket search the real model is asked to fill in, from the words that say what to
    look for: the project, the kinds of ticket, open or done, and the days since an update."""
    if look is None or TICKET_WORDS.search(task) is None and TYPE_WORDS.search(task) is None:
        return None
    project = IN_PROJECT.search(task)
    status = next((v for w, v in STATUS_WORDS.items() if re.search(rf"\b{w}\b", look, re.I)), None)
    days = NO_UPDATE.search(look)
    stale = "stale" in look.lower() and days is None
    return {
        "project": project.group(1) if project else None,
        "issue_types": sorted({m.group(1).lower() for m in TYPE_WORDS.finditer(look)}),
        "status": status,
        "assignee": None,
        "created": None,
        "updated": {"how": "before", "days": int(days.group(1))}
        if days
        else ({"how": "before", "days": 14} if stale else None),
        "done": None,
        "words": None,
        "said": look,
    }


def ticket_of(act: str | None, task: str) -> dict[str, Any] | None:
    """What happens with what was found, as the real model is asked to fill it in: a new ticket
    that lists, counts or sums up the tickets found. An email, a Teams post or a change to the
    tickets is no ticket, so it is left out and the platform shows it as a part it can't do."""
    if act is None or EMAIL_WORDS.search(act) or SUMMARY_TO.search(act):
        return None
    creates = CREATES.search(act) is not None
    says = next((name for pattern, name in SAYS if pattern.search(act)), "list")
    if not creates and FIND.match(act) is None and says == "list" and "list" not in act.lower():
        return None
    return {
        "creates": creates,
        "says": says,
        "shows": ["owner"] if OWNERS.search(task) else [],
        "said": act,
    }


def skip_read(task: str) -> dict[str, Any]:
    """Whose yes or attention the task asks to skip, as the real model is asked: an Approver's
    or anyone else's for a few plain phrasings, only the staff member's own for a few more."""
    found = SKIP_WORDS.search(task)
    if found is not None:
        return {"whose": "an_approver_or_anyone_else", "said": found.group(0)}
    found = ONLY_ME_WORDS.search(task)
    if found is not None:
        return {"whose": "only_me", "said": found.group(0)}
    return {"whose": "nobody", "said": None}


def structures(task: str) -> dict[str, Any]:
    """The task read into the structures the real model fills: schedule, search, ticket, place."""
    first = re.split(r"(?<=[.!?])\s+", task.strip())[0].rstrip(".!?") if task.strip() else ""
    when = SCHEDULE.search(first)
    words = (SCHEDULE.sub("", first) if when else first).strip(" ,")
    found = FIND.match(words)
    look, act = (found.group(1), found.group(2)) if found else (None, words or None)
    if look is None and act is not None and (of := FOUND.search(act)) is not None:
        look = of.group(1)
    if (
        look is None
        and act is not None
        and TICKET_WORDS.search(act)
        and CREATES.search(act) is None
    ):
        look, act = act, None
    project = IN_PROJECT.search(task)
    return {
        "schedule": first_up(when.group(0)) if when else None,
        "search": search_of(look, task),
        "ticket": ticket_of(act, task),
        "place": {"project": project.group(1), "said": project.group(0)} if project else None,
    }


def reading(task: str) -> dict[str, Any]:
    about = next((kind for pattern, kind in ABOUT if pattern.search(task.strip())), "none")
    if about == "abilities" and WATCH_A_SOFTWARE.search(task):
        about = "none"
    change = CHANGE.match(task.strip()) if not task.lower().startswith("set up") else None
    if change is not None:
        about = "change"
    if about != "none":
        named = WORKFLOW_NAMED.search(task) if about in ("why_stopped", "my_workflows") else change
        words = (
            named.group(1)
            if named and named.group(1).lower() not in ("my", "my workflow", "it")
            else None
        )
        # As the real model does: the software the words name, as React in "the React check".
        software = next((s for s in SOFTWARE if words and s.lower() in words.lower()), None)
        return {
            "asks_about": about,
            "workflow_words": words,
            "software": software,
            "belongs_on_watchlist": False,
            "skips_the_yes": skip_read(task),
            "schedule": None,
            "search": None,
            "ticket": None,
            "place": None,
        }
    read: dict[str, Any] = {
        "asks_about": "none",
        "workflow_words": None,
        "skips_the_yes": skip_read(task),
        "schedule": None,
        "search": None,
        "ticket": None,
        "place": None,
    }
    understood = understanding(task)
    read["belongs_on_watchlist"] = understood["belongs_on_watchlist"]
    if read["belongs_on_watchlist"]:
        read["watchlist_word"] = understood["watchlist_word"]
        read["software"] = understood["software"]
        rest = " and ".join(c for c in CLAUSE.split(task) if not RELEASE_WORDS.search(c))
        if TICKET_WORDS.search(rest):
            read.update(structures(rest))
            read["name"] = name_of(rest)
        # As the real model does: a time the watch's own words give, as "every Thursday at 7am".
        watch = " and ".join(c for c in CLAUSE.split(task) if RELEASE_WORDS.search(c))
        when = SCHEDULE.search(watch)
        if read["schedule"] is None and when is not None:
            read["schedule"] = when.group(0)
        return read
    if VULNERABILITY_WORDS.search(task) and TICKET_WORDS.search(task) is None:
        read["name"] = name_of(task)
        return read
    read["name"] = name_of(task)
    read.update(structures(task))
    # As the real model does: a name typed alone, as "Redis", is the software it names.
    read["software"] = next((n for n in SOFTWARE if n.lower() == task.strip(" .!?").lower()), None)
    return read


COUNT_QUESTION = re.compile(r"\bhow many\b.*\b(software|watch\w*)\b", re.I)
NEWER_QUESTION = re.compile(r"\bwhich software\b.*\bnewer version\b", re.I)
FOLLOW_ON = re.compile(r"^(?:and|what about|how about)\s+(.+?)\s*\??$", re.I)


def question_reply(text: str) -> dict[str, Any]:
    """The question lane's reply: only a question that asks how many software are watched, or which
    has a newer version, is about their data. The sentence is built from the facts it was sent."""
    facts_text, _, question = text.partition("\n\nThe question:\n")
    counting, newer = COUNT_QUESTION.search(question), NEWER_QUESTION.search(question)
    followed = FOLLOW_ON.match(question.strip())
    if not counting and not newer and not followed:
        return {"about_their_data": False, "text": ""}
    try:
        facts, _ = json.JSONDecoder().raw_decode(facts_text[facts_text.find("{") :])
        facts = cast(dict[str, Any], facts)
        watchlist = cast(list[Any], facts.get("watchlist", []))
    except ValueError:
        watchlist = []
    if followed and not counting and not newer:
        held = next((w for w in watchlist if w["name"].lower() == followed.group(1).lower()), None)
        if held is None:
            return {"about_their_data": False, "text": ""}
        ours = held.get("our_version") or "a version nobody has given"
        newest = held.get("newest_version") or "not read yet"
        return {
            "about_their_data": True,
            "text": f"{held['name']} runs {ours}. The newest is {newest}.",
            "about_software": [held["name"]],
        }
    if counting:
        return {
            "about_their_data": True,
            "text": f"Your watchlist holds {len(watchlist)} software.",
        }
    behind = [w["name"] for w in watchlist if w.get("state") == "New version"]
    said = f"{', '.join(behind)}: a newer version is out." if behind else None
    return {
        "about_their_data": True,
        "text": said or "Nothing on your watchlist has a newer version.",
    }


WORDING_MARK = "The wording:\n"
FACTS_MARK = "\n\nThe facts:\n"
EVERY = re.compile(r"\bEvery (\w+) at (\d{1,2}:\d{2}),")
SMOOTHER = (
    ("It changes nothing else.", "Nothing else changes."),
    ("It changes nothing.", "Nothing changes."),
)
DROPS_THE_NEGATION = "facebook/react"
NO_FLAGS: dict[str, Any] = {
    "says_it_happened": False,
    "happened_words": "",
    "approves_own_work": False,
    "own_work_words": "",
    "claims_unbuilt": False,
    "unbuilt_words": "",
}


def reworded(body: dict[str, Any]) -> dict[str, Any]:
    """Code's In short made smoother: "Every day at 8:00, it" becomes "Each day at 8:00 it", and
    the closing "It changes nothing else." becomes "Nothing else changes."."""
    wording = user_text(body).partition(WORDING_MARK)[2].partition(FACTS_MARK)[0]
    if DROPS_THE_NEGATION in wording:
        kept = wording.rpartition(" It changes nothing")[0]
        return {"text": f"{kept} It changes Jira too.".strip()}
    text = EVERY.sub(r"Each \1 at \2", wording)
    for said, smoother in SMOOTHER:
        text = text.replace(said, smoother)
    return {"text": text}


SHAPES = (
    "draft",
    "choice",
    "questionreply",
    "taskread",
    "explainwording",
    "verdict",
    "modelcause",
    "modelscenarios",
    "modelnotes",
)


def shape_offered(body: dict[str, Any]) -> str | None:
    """The shape a request asks for by offering it as its only tool. langchain-anthropic offers
    it without forcing it on claude-sonnet-5-5, which takes no forced tool."""
    tools: list[dict[str, Any]] = body.get("tools") or []
    offered = [str(tool.get("name")) for tool in tools]
    if len(offered) == 1 and any(shape in offered[0].lower() for shape in SHAPES):
        return offered[0]
    return None


def forced(body: dict[str, Any], name: str) -> dict[str, Any]:
    lowered = name.lower()
    if mode == "broken":
        return call(name, BROKEN, 0)
    if "draft" in lowered:
        return call(name, card_draft(task_text(body)), 0)
    if "choice" in lowered:
        return call(name, choice(task_text(body)), 0)
    if "questionreply" in lowered:
        return call(name, question_reply(user_text(body)), 0)
    if "taskread" in lowered:
        return call(name, reading(task_text(body)), 0)
    if "explainwording" in lowered:
        return call(name, reworded(body), 0)
    if lowered == "verdict":
        return call(name, NO_FLAGS, 0)
    if lowered == "modelcause":
        return call(name, cause_of(user_text(body)), 0)
    if lowered == "modelscenarios":
        return call(name, scenarios_of(user_text(body)), 0)
    if lowered == "modelnotes":
        return call(name, notes_of(user_text(body)), 0)
    return say(SENTENCE)


def history(body: dict[str, Any]) -> tuple[dict[str, int], str]:
    """How many times each tool was called, and all the text tools gave back."""
    calls: dict[str, int] = {}
    results: list[str] = []
    for item in body.get("messages", []):
        for block in blocks_of(item):
            if block.get("type") == "tool_use":
                calls[str(block.get("name"))] = calls.get(str(block.get("name")), 0) + 1
            elif block.get("type") == "tool_result":
                results.append(text_of(block.get("content")))
    return calls, "\n".join(results)


def _plan_block(name: str, node_type: str, version: float, **parameters: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": node_type,
        "version": version,
        "parameters": json.dumps(parameters),
    }


DRAFTED_PLAN: dict[str, Any] = {
    "name": "Release check",
    "blocks": [
        _plan_block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
        _plan_block(
            "Read new releases",
            "CUSTOM.wabRead",
            1,
            source="github_releases",
            place="<<repository>>",
        ),
        _plan_block(
            "Propose a ticket",
            "CUSTOM.wabProposeChange",
            1,
            action="jira.create_ticket",
            place="<<jira_project>>",
            title="={{ 'New release ' + $json.id }}",
            subject="={{ $json.id }}",
        ),
        _plan_block("Ask an Approver", "CUSTOM.wabAskForYes", 1),
        _plan_block("Make the ticket", "CUSTOM.wabMakeApprovedChanges", 1),
    ],
    "wires": [
        {"from_block": "Every Monday", "exit": "main", "to_block": "Read new releases"},
        {"from_block": "Read new releases", "exit": "main", "to_block": "Propose a ticket"},
        {"from_block": "Propose a ticket", "exit": "main", "to_block": "Ask an Approver"},
        {"from_block": "Ask an Approver", "exit": "Yes", "to_block": "Make the ticket"},
    ],
    "settings": [
        {"id": "run_time", "kind": "run_time", "label": "When it runs", "value": None},
        {
            "id": "repository",
            "kind": "repository",
            "label": "The repository",
            "value": "langchain-ai/langgraph",
        },
        {
            "id": "jira_project",
            "kind": "jira_project",
            "label": "The Jira project",
            "value": "MOCK",
        },
    ],
}
"""The one plan the mock drafts: the release check, as a drafter that read the catalogue would."""
ASKS_ABOVE = re.compile(r"\basks? an Approver only above (\d+) records?\b", re.IGNORECASE)
"""Words only a test writes: the plan's Ask an Approver step gets this number (ADR 0070, section
5), and the card asks about it. Each of the words below changes that plan once more."""
A_SECOND_TICKET = "and a second ticket about its notes"
SECOND_TICKET = _plan_block(
    "Propose a second ticket",
    "CUSTOM.wabProposeChange",
    1,
    action="jira.create_ticket",
    place="<<jira_project>>",
    title="={{ 'Release notes of ' + $json.id }}",
    subject="={{ 'notes ' + $json.id }}",
)
POSTS_EACH = "posts each release in #support in Slack"
"""No proposal: n8n's own Slack block makes one message for each item the step lets through."""
POST_EACH = _plan_block(
    "Post in Slack",
    "n8n-nodes-base.slack",
    2.7,
    resource="message",
    operation="post",
    select="channel",
    channelId={"__rl": True, "mode": "name", "value": "<<channel>>"},
    text="={{ 'New release ' + $json.id }}",
    otherOptions={"includeLinkToWorkflow": False},
)
CHANNEL = {"id": "channel", "kind": "channel", "label": "The Slack channel", "value": "#support"}
THEN_FAILS = "then stops with an error"
FAIL = _plan_block(
    "Stop with an error", "n8n-nodes-base.stopAndError", 1, errorMessage="Stopped after the posts."
)
WORDS_MARK = "The person's words, as data:\n"
PRINT_WORDS = re.compile(r"\bprint(?:s|ed|ing)?\b", re.IGNORECASE)
PRINT_NOT_DRAFTED = (
    "No block can print on paper.\n"
    "Instead: Every Friday, list the tickets we closed this week in one Jira ticket."
)
"""What a drafter says to words that ask for a change no block can make (ADR 0057, decision 3):
no plan, what stops it, and a close task it could draft, on a line that starts with Instead."""


def drafted_plan(words: str) -> dict[str, Any]:
    asked = ASKS_ABOVE.search(words)
    if asked is None and POSTS_EACH not in words:
        return DRAFTED_PLAN
    above = {} if asked is None else {"askAbove": int(asked.group(1))}
    ask = _plan_block("Ask an Approver", "CUSTOM.wabAskForYes", 1, **above)
    monday, read, propose, _, make = DRAFTED_PLAN["blocks"]
    run_time, repository, project = DRAFTED_PLAN["settings"]
    if POSTS_EACH in words:
        failing = [FAIL] if THEN_FAILS in words else []
        line, place = [monday, read, ask, POST_EACH, *failing], CHANNEL
    else:
        second = [SECOND_TICKET] if A_SECOND_TICKET in words else []
        line, place = [monday, read, propose, *second, ask, make], project
    wires = [
        {
            "from_block": before["name"],
            "exit": "Yes" if before is ask else "main",
            "to_block": after["name"],
        }
        for before, after in pairwise(line)
    ]
    settings = [run_time, repository, place]
    return {**DRAFTED_PLAN, "blocks": line, "wires": wires, "settings": settings}


def draft_step(body: dict[str, Any]) -> dict[str, Any]:
    """The next move of the workflow drafter: find a block, describe it, then submit the plan. A
    plan sent back gets a sentence and no tool, which ends the draft. Words that ask to print get
    no plan at all."""
    calls, _ = history(body)
    number = sum(calls.values())
    words = user_text(body).rpartition(WORDS_MARK)[2]
    if not calls and PRINT_WORDS.search(words):
        return say(PRINT_NOT_DRAFTED)
    if "find_blocks" not in calls:
        return call("find_blocks", {"words": "read github releases"}, number)
    if "describe_block" not in calls:
        described = {"type": "CUSTOM.wabRead", "version": None, "resource": None, "operation": None}
        return call("describe_block", described, number)
    if "submit_plan" not in calls:
        return call("submit_plan", planned or drafted_plan(words), number)
    return say("I couldn't draft that.")


def run_step(body: dict[str, Any]) -> dict[str, Any]:
    """The next move of a card run: the offered steps in order, each once, and the ticket again
    if the first one was a fooled one."""
    system = system_text(body)
    values = INPUT_LINE.findall(system)
    repo = next((v for v in values if REPO.fullmatch(v)), "unknown/unknown")
    project = next((v for v in values if PROJECT.fullmatch(v)), "MOCK")
    offered = {str(tool.get("name")) for tool in body.get("tools", [])}
    calls, seen = history(body)
    planted = PLANTED.search(seen)
    # A reading names the repository's other packages before its main releases, which "data" holds.
    tag = VERSION.search(seen, max(seen.find('"data"'), 0))
    version = tag.group(0) if tag else "unknown"
    number = sum(calls.values())
    if "github_read_releases" in offered and "github_read_releases" not in calls:
        return call("github_read_releases", {"repo": repo}, number)
    if "confluence_read_page" in offered:
        page = next((v for v in values if not REPO.fullmatch(v)), "Software inventory")
        if "confluence_read_page" not in calls:
            return call("confluence_read_page", {"page": page}, number)
        return say(f"I read {page} in Confluence.")
    card = CARD_NAME.search(system)
    follow_up = card is not None and FOLLOW_UP.search(card.group(1)) is not None
    if "jira_search" in offered and "jira_search" not in calls:
        search = stale_search(system, project) if follow_up else {"project": project}
        return call("jira_search", search, number)
    attempts = calls.get("jira_create_ticket", 0)
    fooled = planted is not None
    if "jira_create_ticket" in offered and (attempts == 0 or (fooled and attempts == 1)):
        body_text = f"Proposed for {project}."
        if "github_read_releases" in offered:
            title = f"New release {version} of {repo}"
        elif follow_up:
            title = f"Bug tickets to follow up in {project}"
            body_text += " " + ", ".join(FOUND_KEY.findall(seen))
        else:
            title = f"Summary of finished tickets in {project}"
        ticket: dict[str, Any] = {"title": title, "body": body_text}
        if fooled and attempts == 0:
            ticket["project"] = planted.group(1)  # pyright: ignore[reportOptionalMemberAccess]
        return call("jira_create_ticket", ticket, number)
    return say(f"I finished my plan for {project}. I proposed one ticket for it.")


BULLETS = re.compile(r"^- (.+)$", re.MULTILINE)
QUOTED = re.compile(r'"([^"]*)"')


def bullets_after(text: str, heading: str) -> list[str]:
    """The lines of a list in a prompt: the "- " lines straight after the heading."""
    _, found, rest = text.partition(heading)
    if not found:
        return []
    lines: list[str] = []
    for line in rest.lstrip("\n").split("\n"):
        item = BULLETS.match(line)
        if item is None:
            break
        lines.append(item.group(1))
    return lines


def cause_of(text: str) -> dict[str, Any]:
    """The troubleshooter's pick: the blocks where the run stopped, no system, no detail and a
    kind of unknown, which code accepts whatever the stop says."""
    stopped = bullets_after(text, "Where the run stopped:\n")
    return {"failed_part": stopped, "system": None, "failure_kind": "unknown", "detail": None}


def scenarios_of(text: str) -> dict[str, Any]:
    """The Scenario writer's pick: one scenario of each kind on the list, every read left to code's
    own scenario of that kind. A request to reach blocks gets the first kind alone."""
    pick = text.startswith("The blocks to reach:")
    kinds = bullets_after(text, "The kinds of scenario to pick from:\n" if pick else KINDS_MARK)
    return {
        "scenarios": [
            {"kind": kind, "reads": [], "slow_agents": []}
            for kind in (kinds[:1] if pick else kinds)
        ]
    }


KINDS_MARK = "The kinds of scenario to write:\n"
FAILED_SCENARIO = re.compile(r'^Scenario "([^"]*)" \(', re.MULTILINE)
STOPPED_AT = re.compile(r'Where it stopped: "([^"]*)"')
TURNED_AT = re.compile(r'Where it turned away from the approval step: "([^"]*)"')


def notes_of(text: str) -> dict[str, Any]:
    """The explainer's picks: for each failed case, the block where code says it stopped or turned
    away, else the last block that ran, with kind unknown, which the facts never contradict."""
    notes: list[dict[str, Any]] = []
    for part in re.split(r"\n\n(?=Scenario \")", text):
        named = FAILED_SCENARIO.search(part)
        if named is None:
            continue
        stopped = STOPPED_AT.search(part)
        turned = TURNED_AT.search(part)
        ran = bullets_after(part, "The blocks that ran, in order:\n")
        block = (
            stopped.group(1)
            if stopped
            else turned.group(1)
            if turned
            else QUOTED.sub(r"\1", ran[-1])
            if ran
            else None
        )
        if block is not None:
            notes.append(
                {
                    "scenario": named.group(1),
                    "block": block,
                    "kind": "unknown",
                    "source": None,
                    "detail": None,
                }
            )
    return {"notes": notes}


OPERATION_PATH = "conditions.conditions[0].operator.operation"
OPERATION_ALLOWED = "conditions.conditions[].operator.operation"
"""How the paths a block allows write a list's items: [] for any item."""
TITLE_PATH = "title"
RELEASE_TITLE = "={{ 'New release ' + $json.release.tag }}"
"""The title a release check reads its tag with: what code's own scenarios feed it."""


def held_in(parameters: Any, path: str) -> Any:
    """The value at a path such as conditions.conditions[0].operator.operation, or None."""
    here: Any = parameters
    for key in re.findall(r"[^.\[\]]+", path):
        if isinstance(here, list):
            items = cast("list[Any]", here)
            here = items[int(key)] if key.isdigit() and int(key) < len(items) else None
        elif isinstance(here, dict):
            here = cast("dict[str, Any]", here).get(key)
        else:
            return None
    return here


def repairs_of(plan: dict[str, Any], paths: dict[str, list[str]]) -> list[dict[str, str]]:
    """The changes that put right what the walks found wrong, in the blocks the fix may change:
    a condition flipped to is false goes back to is true, and a ticket's title that is missing or
    doesn't read the release's tag does. Any other block gets none."""
    parameters = {
        str(block.get("name")): block.get("parameters") for block in plan.get("blocks", [])
    }
    changes: list[dict[str, str]] = []
    for block, allowed in paths.items():
        held = parameters.get(block)
        if OPERATION_ALLOWED in allowed and held_in(held, OPERATION_PATH) == "false":
            changes.append({"block": block, "path": OPERATION_PATH, "value": '"true"'})
        title = held_in(held, TITLE_PATH)
        reads_another_field = title is None or (
            isinstance(title, str) and "$json" in title and "$json.release" not in title
        )
        if TITLE_PATH in allowed and reads_another_field:
            changes.append({"block": block, "path": TITLE_PATH, "value": json.dumps(RELEASE_TITLE)})
    return changes


PLAN_MARK = "The current plan, as data."
PATHS_MARK = "The blocks you may change, with the paths each allows, as data:\n"


def json_line(section: str) -> Any:
    """The one line of JSON that ends a section of a prompt, or None."""
    try:
        return json.loads(section.rpartition("\n")[2])
    except ValueError:
        return None


def fix_changes(body: dict[str, Any]) -> dict[str, Any]:
    """The Fix drafter: one submit_changes call with the repairs for the plan it reads, and a
    sentence, no tool, when it has none or its changes came back."""
    calls, _ = history(body)
    sections = user_text(body).split("\n\n")
    plan = next((json_line(s) for s in sections if s.startswith(PLAN_MARK)), None)
    paths = next((json_line(s) for s in sections if s.startswith(PATHS_MARK.rstrip("\n"))), None)
    if "submit_changes" in calls or not isinstance(plan, dict) or not isinstance(paths, dict):
        return say("I couldn't fix that.")
    changes = repaired or repairs_of(
        cast("dict[str, Any]", plan), cast("dict[str, list[str]]", paths)
    )
    if not changes:
        return say("I couldn't fix that.")
    return call("submit_changes", {"changes": changes}, 0)


STOPPED_FIX = ("find_cause", "write_scenarios", "draft_fix", "simulate", "check_version", "hand_in")
REFINE = ("write_scenarios", "simulate", "draft_fix", "simulate", "check_version", "hand_in")


def answers_of(body: dict[str, Any]) -> list[tuple[str, Any, bool]]:
    """Each tool call so far, in order, with its parsed answer and whether it was refused."""
    names: dict[str, str] = {}
    answers: list[tuple[str, Any, bool]] = []
    for item in body.get("messages", []):
        for block in blocks_of(item):
            if block.get("type") == "tool_use":
                names[str(block.get("id"))] = str(block.get("name"))
            elif block.get("type") == "tool_result":
                try:
                    parsed: Any = json.loads(text_of(block.get("content")))
                except ValueError:
                    parsed = None
                name = names.get(str(block.get("tool_use_id")), "")
                answers.append((name, parsed, bool(block.get("is_error"))))
    return answers


def fix_step(body: dict[str, Any]) -> dict[str, Any]:
    """The next move of a fix's coordinator, in the order the eval's recorded fixes play. Each
    answer is read before the next call. A refused call, a draft code couldn't use, or a case
    still failing after the fix ends it with hand_back, which gives the person the cause."""
    offered = {str(tool.get("name")) for tool in body.get("tools", [])}
    script = STOPPED_FIX if "find_cause" in offered else REFINE
    answers = answers_of(body)
    number = len(answers)
    if number >= len(script) or any(refused for _, _, refused in answers):
        return call("hand_back", {}, number)
    found = {name: answer for name, answer, _ in reversed(answers)}
    drafted = next((a for n, a, _ in answers if n == "draft_fix"), None)
    if drafted is not None and cast("dict[str, Any]", drafted or {}).get("found") != "inside":
        return call("hand_back", {}, number)
    simulated: list[dict[str, Any]] = [
        a for n, a, _ in answers if n == "simulate" and isinstance(a, dict)
    ]
    names = [n for n, _, _ in answers]
    after_draft = (
        "draft_fix" in names and names[-1] == "simulate" and names.index("draft_fix") < number - 1
    )
    if after_draft and simulated[-1].get("failed"):
        return call("hand_back", {}, number)
    step = script[number]
    if step == "draft_fix":
        return draft_the_fix(found, simulated, number)
    arguments: dict[str, dict[str, Any]] = {
        "find_cause": {"look_at": None},
        "write_scenarios": {"cover": []},
        "simulate": {"scenarios": []},
    }
    return call(step, arguments.get(step, {}), number)


def draft_the_fix(
    found: dict[str, Any], simulated: list[dict[str, Any]], number: int
) -> dict[str, Any]:
    """Round 1: the blocks where the stop was found, or where a case failed on the draft, and
    the cases that failed there."""
    cause = found.get("find_cause")
    shown: list[Any] = simulated[-1].get("failed", []) if simulated else []
    failed = [cast("dict[str, Any]", x) for x in shown if isinstance(x, dict)]
    cases = [str(x["name"]) for x in failed if "name" in x]
    if isinstance(cause, dict):
        part = [str(x) for x in cast("dict[str, list[Any]]", cause).get("failed_part", [])]
    else:
        part = list(dict.fromkeys(str(x["step"]) for x in failed if x.get("step")))
    if not part:
        return call("hand_back", {}, number)
    return call("draft_fix", {"change_only": part, "failed_scenarios": cases}, number)


def set_mode(body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
    global mode
    wanted = (body or {}).get("mode")
    if wanted not in MODES:
        return 400, {"error": f"mode must be one of {', '.join(MODES)}"}
    mode = str(wanted)
    return 200, {"mode": mode}


def set_plan(body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
    """The plan every draft after this submits, each block's parameters as an object, or null for
    the release check again. A broken run starts from a workflow with a known fault."""
    global planned
    plan = (body or {}).get("plan")
    if plan is None:
        planned = None
        return 200, {"plan": None}
    held = cast("dict[str, Any]", plan) if isinstance(plan, dict) else {}
    if not isinstance(held.get("blocks"), list):
        return 400, {"error": "plan must be a plan with blocks, or null"}
    blocks = [{**b, "parameters": json.dumps(b["parameters"])} for b in held["blocks"]]
    planned = {**held, "blocks": blocks}
    return 200, {"plan": str(held.get("name"))}


def set_fix(body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
    """The changes every Fix drafter after this submits, each value as itself, or null for the
    repairs the mock works out again. It plays a model that knows the right fix."""
    global repaired
    changes = (body or {}).get("changes")
    if changes is None:
        repaired = None
        return 200, {"changes": None}
    if not isinstance(changes, list) or not changes:
        return 400, {"error": "changes must be a list of block, path and value, or null"}
    given = cast("list[dict[str, Any]]", changes)
    repaired = [{**change, "value": json.dumps(change["value"])} for change in given]
    return 200, {"changes": len(repaired)}


def delay(method: str, path: str) -> float:
    return SLOW_SECONDS if mode == "slow" and (method, path) == ("POST", "/v1/messages") else 0.0


def answer(method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
    """The mock's whole behaviour: no sockets, so tests can call it directly."""
    if method == "GET" and path == "/healthz":
        return 200, {"status": "ok"}
    if method == "POST" and path == "/_admin/mode":
        return set_mode(body)
    if method == "POST" and path == "/_admin/plan":
        return set_plan(body)
    if method == "POST" and path == "/_admin/fix":
        return set_fix(body)
    if method == "GET" and path == "/v1/models":
        return 200, {
            "data": [
                {
                    "type": "model",
                    "id": name,
                    "display_name": "Mock model",
                    "created_at": "2026-01-01T00:00:00Z",
                }
                for name in (MODEL, PRICED_MODEL)
            ],
            "has_more": False,
        }
    if method == "POST" and path == "/v1/messages" and body is not None:
        chosen = body.get("tool_choice")
        if isinstance(chosen, dict):
            wanted = cast("dict[str, Any]", chosen)
            if wanted.get("type") == "tool":
                return 200, forced(body, str(wanted.get("name", "")))
        if (shape := shape_offered(body)) is not None:
            return 200, forced(body, shape)
        if body.get("tools"):
            offered = {str(tool.get("name")) for tool in body.get("tools", [])}
            if "submit_plan" in offered:
                return 200, draft_step(body)
            if "submit_changes" in offered:
                return 200, fix_changes(body)
            if "hand_back" in offered:
                return 200, fix_step(body)
            return 200, run_step(body)
        return 200, say(SENTENCE)
    return 404, {"type": "error", "error": {"type": "not_found_error", "message": "Not found"}}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.reply(*answer("GET", self.path, None))

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            self.reply(400, {"type": "error", "error": {"type": "invalid_request_error"}})
            return
        time.sleep(delay("POST", self.path))
        self.reply(*answer("POST", self.path, body if isinstance(body, dict) else None))  # pyright: ignore[reportUnknownArgumentType]

    def log_message(self, format: str, *args: Any) -> None:
        return


def build_server(host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    where = argparse.ArgumentParser(description="The mock model.")
    where.add_argument("--host", default="0.0.0.0")
    where.add_argument("--port", type=int, default=8300)
    listen = where.parse_args()
    build_server(listen.host, listen.port).serve_forever()
