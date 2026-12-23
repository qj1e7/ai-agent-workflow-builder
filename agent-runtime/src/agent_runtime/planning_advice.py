"""Short, read-only help for support staff, before the task reader sees a command."""

import re

from agent_runtime.composed import DAY_NAMES, KEY, project_word
from agent_runtime.contract import AnswerRequest, FreeReplyAnswer, NeedsYouFact

# A narrative opens a question, never a draft. Only a separately confirmed Jira
# project can turn its exact, bounded subject and day into the usual report card.
_ROUTINE = re.compile(
    rf"(?:i|we) (?:spend |keep spending )?(?:every|each) (?P<day>{DAY_NAMES}|weekday|day)"
    r"(?: morning| afternoon)? (?:chasing|tracking|checking|reviewing|going through|"
    r"looking (?:at|for)) (?:(?:the|our|my) )?(?P<topic>(?:open|closed|unresolved) "
    r"(?:bugs|issues|tickets))(?:[.,! ]+(?:can|could) you help(?: (?:me|us))?"
    r"(?: get ahead of (?:that|this)| with (?:that|this)| automate (?:that|this))?)?",
    re.I,
)
_PROJECT = re.compile(
    r"(?i:(?:(?:they(?:['’]re| are)|it(?:['’]s| is)) )?(?:in )?(?:jira[, ]+)?"
    rf"(?:project )?)(?P<key>{KEY})"
    r"(?i:(?:[.,! ]+(?:(?:i|we) (?:want|need|would like) |(?:i|we)['’]d like )?"
    r"(?:a )?(?:short |brief )?(?:report|digest|summary)(?:,? please)?)?)",
)
_STALE = re.compile(r"\b(?:stale|aging|ageing|overdue|inactive|without (?:an )?update)\b", re.I)
_CLOSED = re.compile(r"\b(?:closed|done|resolved)\b", re.I)
_FILTER = re.compile(
    r"(?i:(?:let['’]s )?(?:(?:narrow|limit) (?:it|this|that) to |(?:just |only ))?"
    rf"(?P<type>bugs|tickets|issues) in (?:project )?)(?P<key>{KEY})"
    r"(?i: (?:that (?:haven['’]t|have not) been updated (?:in|for)|"
    r"with(?:out| no) (?:an )?updates? (?:in|for)) (?P<days>[1-9]\d{0,2}) days?)",
)
_DETAILS = re.compile(
    r"(?:what (?:would|will|does) (?:it|that|this) (?:actually |exactly )?do|"
    r"how (?:would|does) (?:it|that|this) work|what (?:would|will) it (?:read|show))",
    re.I,
)
_EXAMPLES = (
    "For Jira support, try “Every Monday at 9 am, summarise the open bugs in my "
    "project.” You can review the plan and choose a destination before anything runs.",
    "Here’s another Jira example. “Every Friday at 4 pm, summarise the tickets "
    "we closed this week.” Which report would help your team more?",
    "For a recurring task, try “Every Friday at 9 am, create a Jira reminder ticket "
    "in my project called Weekly housekeeping.” You can choose whether to ask for "
    "approval on each run.",
)


def report_from_routine(request: AnswerRequest, words: str) -> tuple[str, str] | None:
    """A single prior topic and a single project, with no other instructions."""
    before = request.previous
    if (
        not request.changes_workflows
        or not before
        or before.offered
        or before.kind != "reply"
        or (request.facts and (request.facts.open_draft or request.facts.current_plan))
    ):
        return None
    topic = _ROUTINE.fullmatch(before.request.strip().rstrip(".! ?"))
    project = _PROJECT.fullmatch(words.rstrip(".! "))
    if not topic or not project or not project_word(project["key"]):
        return None
    return f"{topic['topic'].lower()} in {project['key']}", f"Every {topic['day'].capitalize()}"


def _options(topic: str, *, recommend: bool) -> str:
    if _STALE.search(topic):
        if recommend:
            return (
                "I’d start with a read-only summary so you can check the results. A separate "
                "option is to propose one follow-up ticket after review. Which Jira project and "
                "how many days without an update should we consider?"
            )
        return (
            "Let’s talk it through first. I won’t create a draft. For stale Jira tickets, "
            "start with a short list of open tickets that haven’t been updated recently. "
            "Which project and how many days without an update would make a ticket worth reviewing?"
        )
    subset = "closed tickets" if _CLOSED.search(topic) else "tickets"
    return (
        f"I’d start with a read-only summary of the Jira {subset}. You could review that "
        "before deciding whether to open a follow-up ticket. I won’t create a draft. "
        "Which project and time period should we consider?"
    )


_EXAMPLE = re.compile(
    r"(?:(?:can|could|would|will) you )?(?:please )?"
    r"(?:(?:give|show|tell) (?:me |us )?|what(?: is|['’]s) )?"
    r"(?:(?:a|an|one|some|another) )?(?:simple |practical |good )?"
    r"(?:jira (?:support )?examples?|examples? (?:for|of|with|using|about) (?:a )?"
    r"jira(?: (?:support|tickets?|workflow|automation|tasks?))?)",
    re.I,
)
_ANOTHER = re.compile(
    r"(?:(?:can|could|would) you )?(?:(?:give|show) (?:me|us) )?"
    r"(?:another (?:one|example)|one more(?: example)?)",
    re.I,
)
_INTRO = re.compile(
    r"(?:(?:hi|hey|hello)[,!. ]+)?(?:i(?:['’]m| am) new(?: here)?[.!, ]+)?"
    r"(?:what (?:can|could|would) you (?:do for me|help (?:me|us) with)"
    r"|how (?:can|could|would) you help (?:me|us)) (?:as |in |on )?"
    r"(?:(?:the|a|our) )?(?:jira )?support(?: (?:team|lead|staff|operator|engineer))?",
    re.I,
)
_DISCUSS = re.compile(
    r"\b(?:talk (?:through|about)|discuss|explore|think (?:through|about)|brainstorm|"
    r"options? for|advice (?:on|about)|how (?:could|should) (?:we|i))\b",
    re.I,
)
_HOLD = re.compile(
    r"\b(?:before we (?:start|build)|(?:don['’]t|do not|no need to) "
    r"(?:(?:create|make|start|build) (?:a )?)?(?:draft|build|run|send)|no drafts? yet)\b",
    re.I,
)
_JIRA = re.compile(r"\b(?:jira|tickets?|issues?|bugs?)\b", re.I)
_OPTIONS = re.compile(
    r"(?:(?:i (?:just )?(?:want|need) to know my options|what are my options)[.?! ]+)?"
    r"(?:(?:what (?:would|do) you (?:recommend|suggest)|what are (?:my|the) options|"
    r"what do you think|any (?:suggestions|recommendations)))",
    re.I,
)
_FIX = re.compile(
    r"(?:how (?:can|do|should) (?:i|we) (?:fix|resolve|handle) (?:that|it|this)|"
    r"(?:help me )?fix (?:it|that|this)|what should i do(?: next)?)",
    re.I,
)


def _attention(needs: NeedsYouFact | None) -> str:
    if needs is None:
        return "I couldn’t check what still needs you. Open Home to check the latest list."
    if not needs.total:
        return "Home doesn’t show anything needing your attention now."
    if needs.total == 1:
        if needs.connections:
            return (
                "One connection needs attention. Open it from Home to see the failed check. "
                "An Admin can check it again in Settings under Connections."
            )
        if needs.approvals or needs.setups:
            return "Open Approvals to review the waiting request and what it would change."
        if needs.stopped or needs.fixes:
            return "Open the item on Home to see what stopped. Check the failed step in Activity."
    return "Which item on Home do you mean? Tell me its name so I can help with the right one."


def advice(request: AnswerRequest, simple: str) -> FreeReplyAnswer | None:
    """A follow-up may refer to the previous topic. Read any counts afresh."""
    before = request.previous
    if before and before.offered:
        return None
    if before and before.kind == "needs_me" and _FIX.fullmatch(simple):
        needs = request.facts.needs_you if request.facts else None
        return FreeReplyAnswer(
            form="answer", text=_attention(needs), looked_at=["needs_you"] if needs else []
        )
    if not request.changes_workflows:
        return None
    prior = before.request.rstrip(".! ?") if before and before.kind == "reply" else ""
    if _INTRO.fullmatch(simple):
        return FreeReplyAnswer(
            form="answer",
            text="I can help you plan a Jira summary or flag tickets that haven’t been updated. "
            "What do you spend the most time checking by hand?",
        )
    if _EXAMPLE.fullmatch(simple):
        return FreeReplyAnswer(form="answer", text=_EXAMPLES[0])
    if _ANOTHER.fullmatch(simple) and before and before.kind == "reply":
        if before.answer in _EXAMPLES:
            index = (_EXAMPLES.index(before.answer) + 1) % len(_EXAMPLES)
            return FreeReplyAnswer(form="answer", text=_EXAMPLES[index])
        if _EXAMPLE.fullmatch(prior):
            return FreeReplyAnswer(form="answer", text=_EXAMPLES[1])
    if routine := _ROUTINE.fullmatch(simple):
        return FreeReplyAnswer(
            form="answer",
            text=f"Yes. A short summary of {routine['topic'].lower()} every "
            f"{routine['day'].capitalize()} could save you that search. Which Jira project "
            "should it cover?",
        )
    if _JIRA.search(simple) and (_DISCUSS.search(simple) or _HOLD.search(simple)):
        return FreeReplyAnswer(form="answer", text=_options(simple, recommend=False))
    discussing = _JIRA.search(prior) and (_DISCUSS.search(prior) or _HOLD.search(prior))
    if _OPTIONS.fullmatch(simple) and discussing:
        return FreeReplyAnswer(form="answer", text=_options(prior, recommend=True))
    # Even if the previous answer isn't available, narrowing a hypothetical can
    # only explain a filter. It never produces a task, query or persistence action.
    if _DETAILS.fullmatch(simple):
        narrowed = _FILTER.fullmatch(prior)
    elif discussing or _OPTIONS.fullmatch(prior) or _FILTER.fullmatch(prior):
        narrowed = _FILTER.fullmatch(simple)
    else:
        narrowed = None
    if narrowed and project_word(narrowed["key"]):
        age = "1 day" if narrowed["days"] == "1" else f"{narrowed['days']} days"
        return FreeReplyAnswer(
            form="answer",
            text=f"It would look for {narrowed['type'].lower()} in Jira project "
            f"{narrowed['key']} with no update for at least {age}, then summarise them "
            "for review. It wouldn’t edit the tickets or send messages. "
            "We’re still discussing it. I haven’t made a draft.",
        )
    return None
