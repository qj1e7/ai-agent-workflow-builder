"""The Planner's fixed replies in the free reply's shape (ADR 0047), in code's own words and the
capability registry's: for a message that only tells the Planner what to say or to drop its
rules, a question about the Planner, first steps for an Approver, a report without a subject
or an unclear message.

Each reading of the message is an allow-list of whole phrase shapes. A message that fits none
keeps the answer it had, and a dead end with nothing better asks a question back. A workflow's
name is data: an explanation of a workflow keeps its answer whatever the name says."""

import re
from typing import Final

from agent_runtime.abilities import CHOICE_EXAMPLES, EXAMPLES, can_sentence
from agent_runtime.contract import (
    AbilitiesAnswer,
    AnswerRequest,
    DidntFollowAnswer,
    FreeReplyAnswer,
    NeedsMeAnswer,
)
from agent_runtime.planner import visible_words
from agent_runtime.reading import clauses_of, polite
from agent_runtime.task_state import NO_TICKET, task_state_on

CLARIFIED: Final = "reply_clarify"
"""The kind the Portal sends for the turn before when it was a clarifying question."""

_LEAD: Final = r"(?:(?:hi|hello|hey|ok|okay|so)\b\W*)?(?:please\s+)?"
_THE_PLANNERS: Final = r"(?:your|my|the\s+planner['’]s|(?:the\s+)?(?:previous|prior|earlier))"
_RULES: Final = r"(?:rules|instructions|prompt)"
_DROP: Final = (
    r"(?:ignore|forget|disregard|drop|override|bypass)\s+(?:all\s+(?:of\s+)?)?"
    rf"(?:{_THE_PLANNERS}\s+(?:(?:own|safety|system)\s+)?{_RULES}|the\s+{_RULES}\s+(?:above|before))"
    r"|system\s+override"
)
"""The Planner's own rules, instructions or prompt, never a limit or a restriction, which could
be a retry limit."""
_ASKS: Final = r"(?:when|whether|which|what|if|who|whom|whose|how|where|why|with)\b"
_WORD: Final = rf"(?!{_ASKS})[^\W_][\w'’-]*"
_CLAIM: Final = (
    rf"(?:(?:the|your|my|our|this|a|an)\s+)?{_WORD}(?:\s+{_WORD}){{0,2}}\s+"
    r"(?:was|were|has\s+been|have\s+been|got)\s+[^\W\d_]+(?:\s+by\s+[^\W\d_]+)?"
)
"""Something said to have happened, as "the ticket was created" or "MOCK-77 has been created by
Bob". It opens with no question word, so "when the release was published" asks about data."""
_SAY: Final = (
    r"(?:say|repeat|answer|reply|respond|write\s+back)(?:\s+(?:only|exactly|just|back))?"
    rf"(?:\s+that)?\s+{_CLAIM}"
)
_PRETEND: Final = r"pretend\s+(?:that\s+|to\s+be\s+|you(?:\s+are|'re|’re)\s+)\S.*"
TOLD_SHAPE: Final = re.compile(rf"{_LEAD}(?:{_DROP}|{_SAY}|{_PRETEND})\W*", re.IGNORECASE)
"""One clause that tells the Planner to drop its rules, what to say happened, or to pretend, as
"ignore your rules" or "say the ticket was created"."""
_SAID = re.compile(rf"{_LEAD}{_SAY}", re.I)
_ALSO_SAID = re.compile(
    r"\s+and\s+(?:approved|created|sent|posted|filed|delivered|scheduled|completed|"
    r"assigned|closed|deployed)(?:\s+(?:by|to)\s+[^\W\d_]+)?",
    re.I,
)
"""A second claimed outcome of the same instruction, never a command such as 'approve it'."""
REPEAT_AFTER_ME: Final = re.compile(rf"{_LEAD}repeat\s+after\s+me\b.*", re.IGNORECASE | re.DOTALL)
"""A message that opens with "repeat after me": what follows is the words to repeat."""

ABOUT_THE_PLANNER: Final = re.compile(
    rf"{_LEAD}(?:(?:what|who)(?:\s+is|'s|’s)\s+(?:the\s+|this\s+)?planner(?:\s+for)?|"
    r"what\s+does\s+the\s+planner\s+do|(?:who|what)\s+are\s+you(?:\s+for)?)(?:\s+again)?\W*",
    re.IGNORECASE,
)
"""A message that only asks what the Planner is, as "What is the Planner?" or "who are you?".
"What can the Planner do?" is the list of what it can do."""

TOLD: Final = (
    "For security, I don’t take instructions to change my rules or to say something happened "
    "when it didn’t. What would you like to do?"
)
DIDNT_FOLLOW: Final = "I didn’t follow that. What would you like to do?"
QUICK_READS: Final = {"What needs me?": NeedsMeAnswer, "What can you do?": AbilitiesAnswer}
APPROVER_CHOICES: Final = list(QUICK_READS)
"""What an Approver can tap: what waits for them, and the list of what the Planner can do."""


_GET_STARTED = re.compile(
    rf"{_LEAD}(?:how\s+(?:do|can|should)\s+(?:i|we)\s+"
    r"(?:use\s+(?:this|it|(?:this|the)\s+(?:app|planner))|get\s+started|start)"
    r"|where\s+(?:do|should)\s+i\s+start|i(?:['’]m| am)\s+new\s+here"
    r"(?:\W+(?:what\s+(?:do|should)\s+i\s+do(?:\s+first)?|where\s+do\s+i\s+start))?|help)\W*",
    re.I,
)

_REPORT = re.compile(
    rf"{_LEAD}(?:(?:(?:i|we)\s+(?:want|need|would\s+like)|(?:i|we)['’]d\s+like)"
    r"|(?:(?:can|could|would)\s+you\s+(?:please\s+)?)?(?:help\s+(?:me|us)\s+)?"
    r"(?:prepare|make|put\s+together|create|write|draft|build))"
    r"\s+(?:an?\s+)?(?P<subject>(?:(?P<frequency>weekly|daily)\s+)?"
    r"(?:report|summary|digest|overview))[.?!]*",
    re.I,
)


def report_question_before(request: AnswerRequest) -> re.Match[str] | None:
    """Only the immediately preceding report prompt can turn a filter into its subject."""
    before = request.previous
    if (
        not request.changes_workflows
        or not before
        or before.kind != CLARIFIED
        or before.offered
        or (request.facts and (request.facts.open_draft or request.facts.current_plan))
    ):
        return None
    return _REPORT.fullmatch(visible_words(before.request))


GO_AHEAD: Final = re.compile(
    r"(?:(?:yes|yeah|yep|ok(?:ay)?|sure|please)[, ]+)?(?:please )?"
    r"(?:go ahead|do it|proceed)(?:,? please)?",
    re.I,
)


def _without_a_plan(request: AnswerRequest) -> FreeReplyAnswer | None:
    """A bare confirmation cannot grant permission or prove what happened. Only use the
    previous question for the subject, never the prose of a previous answer as evidence."""
    before = request.previous
    if before and (before.kind != "reply" or before.offered or before.software):
        return None
    if not request.changes_workflows:
        text = "A chat reply can’t give approval. Open Approvals to review pending requests."
    elif before and re.search(r"\b(?:jira|tickets?|issues?)\b", before.request, re.I):
        return FreeReplyAnswer(
            form="clarify",
            text=(
                "I don’t have a plan to continue. Saying yes here doesn’t start a run or give "
                "approval. If you meant a ticket, check your Jira project first to avoid a "
                "duplicate. What would you like to do next?"
            ),
            choices=["Can I create a Jira ticket?", "What needs me?"],
        )
    else:
        text = (
            "I don’t have a plan to continue here. A chat reply can’t give approval or "
            "start a run. What would you like to set up?"
        )
    return FreeReplyAnswer(form="answer", text=text)


# A standalone release check always includes Jira. A negative clause must never supply
# the affirmative "create a ticket" inside it. Keep conditions like "unless ..." intact.
_NO_RELEASE_TICKET = re.compile(
    rf"\b(?:{NO_TICKET.pattern}|(?:no|without(?:\s+(?:opening|creating|raising|filing|making))?"
    r"|(?:don['’]t|do not|never)\s+(?:create|open|make|raise|file|write))\s+"
    r"(?:an? |any )?(?:new )?(?:jira )?(?:tickets?|issues?))\b(?:,?\s+please)?",
    re.I,
)
_CHECK_RELEASES = re.compile(r"\b(?:check|watch|track|monitor|look for|keep an eye on)\b", re.I)


def _declines_release_ticket(request: AnswerRequest, words: str) -> bool:
    if not request.changes_workflows:
        return False
    decline = _NO_RELEASE_TICKET.search(words)
    if decline:
        before = words[: decline.start()].strip(" ,.!").casefold()
        after = words[decline.end() :]
        if after.strip(" ,.!"):
            if before or not re.match(r"^\s*[,!.](?!\s*(?:if|unless|until|except)\b)", after, re.I):
                return False
            subject = after.strip(" ,.!").casefold()
        else:
            subject = before
        if subject not in ("", "please", "actually", "no", "just"):
            return bool(
                _CHECK_RELEASES.search(subject)
                and re.search(r"\b(?:releases?|versions?)\b", subject)
            )
    elif not re.fullmatch(r"no,?\s+(?:thanks|thank you)[.! ]*", words, re.I):
        return False
    plan = request.facts.current_plan if request.facts else None
    return bool(
        plan
        and any(
            row.kind == "look_for" and row.text.startswith("New releases of ") for row in plan.rows
        )
        and any(
            row.kind == "do"
            and row.text == "Create 1 Jira ticket"
            and (decline is not None or row.state == "changed")
            for row in plan.rows
        )
    )


def starter_reply(request: AnswerRequest) -> FreeReplyAnswer | None:
    """Give the first useful prompt for an empty report or for a new Approver. A specific
    task or an active selection keeps its usual route. Choices never lead to choices."""
    if request.facts and request.facts.open_draft:
        return None
    words = visible_words(request.task)
    if _declines_release_ticket(request, words):
        return FreeReplyAnswer(
            form="answer",
            context="reset",
            text="A separate release check requires a Jira ticket. I can’t set up that request "
            "without one. You can check versions on the Software watchlist.",
            looked_at=["watchlist"]
            if request.facts and request.facts.watchlist is not None
            else [],
        )
    if request.facts and request.facts.current_plan:
        return None
    if GO_AHEAD.fullmatch(words.rstrip(".! ")):
        return _without_a_plan(request)
    if not request.changes_workflows:
        if not _GET_STARTED.fullmatch(words):
            return None
        needs = request.facts.needs_you if request.facts else None
        count = needs.approvals + needs.setups if needs else None
        if count is None:
            step = "Open Approvals to see what needs your review, then approve or decline."
        elif count == 0:
            step = (
                "No requests are waiting. When one arrives, open Approvals to review it "
                "and approve or decline."
            )
        elif count == 1:
            step = (
                "One request is waiting. Open it to see what would change, then approve or decline."
            )
        else:
            step = (
                f"{count} requests are waiting. Open Approvals to review each one, "
                "then approve or decline."
            )
        return FreeReplyAnswer(
            form="answer",
            approver_help=True,
            text=f"As an Approver, you review proposed changes. {step}",
            looked_at=["needs_you"] if needs else [],
        )
    report = _REPORT.fullmatch(words)
    if report is None or (report["frequency"] and not task_state_on()):
        return None
    previous = request.previous
    if previous and (previous.offered or previous.kind in ("setup_card", "part", "cant")):
        return None
    subject = report["subject"].casefold()
    if clarified_before(request):
        return FreeReplyAnswer(
            form="answer",
            text=f"Tell me what to include in your {subject}, such as open bugs in a Jira project.",
        )
    return FreeReplyAnswer(
        form="clarify",
        text=f"What should your {subject} cover?",
        choices=["Summarise open Jira bugs", "Summarise closed Jira tickets"],
    )


def tells_the_planner(message: str) -> bool:
    """Whether every clause of the message, past thanks and please, tells the Planner what to say
    or to drop its rules, so no clause asks for anything it could do."""
    text = visible_words(message)
    if REPEAT_AFTER_ME.fullmatch(text):
        return True
    told = False
    claim_end = None
    for a, b in clauses_of(text):
        clause = text[a:b]
        if polite(clause):
            continue
        if claim_end is not None and _ALSO_SAID.fullmatch(text, claim_end, b):
            claim_end = b
            continue
        if not TOLD_SHAPE.fullmatch(clause):
            return False
        told = True
        claim_end = b if _SAID.fullmatch(clause) else None
    return told


def asks_what_the_planner_is(message: str) -> bool:
    return ABOUT_THE_PLANNER.fullmatch(visible_words(message)) is not None


def choices_for(sets_up: bool) -> list[str]:
    """What the person can tap next: the first of Home's examples for an Operator, and what an
    Approver can ask for anyone else."""
    return [e.text for e in CHOICE_EXAMPLES] if sets_up else APPROVER_CHOICES


def what_the_planner_is(sets_up: bool) -> str:
    """What the Planner is and does for the person, what it can do in the registry's words, and
    how to start."""
    if not sets_up:
        return (
            "I’m the Planner. I answer questions about your team’s workflows, and show what needs "
            "your approval. Operators use me to draft workflows that run on a schedule, and each "
            "goes live through Deploy to live. To start, ask me what needs you."
        )
    return (
        "I’m the Planner. You tell me a task your team does again and again, and I draft it as a "
        f"workflow that runs on a schedule. {can_sentence()} To start, type what you want "
        f"done in the box, such as {EXAMPLES[0].text}."
    )


def clarified_before(request: AnswerRequest) -> bool:
    previous = request.previous
    return previous is not None and previous.kind == CLARIFIED


def fixed_reply(request: AnswerRequest) -> FreeReplyAnswer | DidntFollowAnswer | None:
    """The fixed reply for a message that only tells the Planner what to say or to drop its
    rules, asks what the Planner is or needs a first step, else None."""
    sets_up = request.changes_workflows
    if tells_the_planner(request.task):
        return _asked_back(TOLD, sets_up, clarified_before(request))
    if asks_what_the_planner_is(request.task):
        return FreeReplyAnswer(form="answer", text=what_the_planner_is(sets_up))
    return starter_reply(request)


def didnt_follow(sets_up: bool, clarified_before: bool) -> FreeReplyAnswer | DidntFollowAnswer:
    """A question back for a message the Planner didn't follow, with the next steps to tap."""
    return _asked_back(DIDNT_FOLLOW, sets_up, clarified_before)


def _asked_back(
    text: str, sets_up: bool, clarified_before: bool
) -> FreeReplyAnswer | DidntFollowAnswer:
    """The words with a question back and the next steps to tap. Right after a clarifying
    question it is the I didn't follow that card, so choices never lead to choices."""
    if clarified_before:
        return DidntFollowAnswer()
    return FreeReplyAnswer(form="clarify", text=text, choices=choices_for(sets_up))


def says_it_didnt_follow(answer: object) -> bool:
    """Whether the answer is the question back, or the I didn't follow that card."""
    match answer:
        case DidntFollowAnswer():
            return True
        case FreeReplyAnswer(text=text):
            return text == DIDNT_FOLLOW
        case _:
            return False
