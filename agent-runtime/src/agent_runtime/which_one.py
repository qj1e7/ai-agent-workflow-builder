"""Which workflow a short reference means: "Change the other one." and "The second one." (C06).

Code answers both before any model call, from the workflows' stable ids. "Change the other one."
names no workflow, so the reply lists the workflows it could mean, two to four of them, as choices
to tap, and carries each one's id in the order shown (`offered`). The Portal sends those ids back
as previous.offered with the next message, so "The second one." binds to the second workflow the
person was shown, by its id, whatever order the facts list the workflows in now. Tapping a choice
sends its name, which binds the same way.

The ids are client input. Each is looked up in this turn's facts, which hold only what the person
may see, so an id that isn't there binds to nothing and the reply says so. A pick never changes,
pauses or drafts anything: it names the workflow and asks what to change. With more workflows than
choices fit, or names too long to tap, the reply asks for the name instead of guessing.

With `PLANNER_TASK_STATE` on, a reply the model wrote that asks which workflow, as the free reply
or the AI-led Planner's reply tool may, carries ids too (`with_offered`). Code finds them, never
the model: each workflow the reply lists, as its choices or as one list in its words, must be the
exact name of exactly one workflow in the facts that has an id. When any listed name isn't, the
reply carries none, so a pick after it binds to nothing rather than to a guess."""

import re
from typing import Final, Literal

from agent_runtime.contract import (
    CHOICE_LIMIT,
    OFFERED_LIMIT,
    AnswerRequest,
    FreeReplyAnswer,
    PlannerFacts,
    ReplyAbout,
    WorkflowFact,
)
from agent_runtime.fixed_replies import clarified_before
from agent_runtime.planner import visible_words

_LEAD: Final = r"\s*(?:(?:ok(?:ay)?|so|now|then|no|sorry|actually|i\s+mean)\b[\s,]*)*(?:please\s+)?"
_TAIL: Final = r"(?:\s+(?:please|instead|then))?\s*[.!]*\s*"
_CHANGE: Final = r"(?:change|edit|update|tweak|modify|adjust)"
OTHER_ONE: Final = re.compile(
    rf"{_LEAD}{_CHANGE}\s+the\s+other\s+(?:one|draft|workflow){_TAIL}", re.IGNORECASE
)
"""A whole message that asks to change "the other one" and names no workflow."""
_NTH: Final = r"(?P<nth>first|1st|second|2nd|third|3rd|fourth|4th|last)"
PICK: Final = re.compile(
    rf"{_LEAD}(?:(?:{_CHANGE}|use|pick|take)\s+)?(?:the\s+)?(?:{_NTH}(?:\s+(?:one|draft|workflow|"
    rf"option|choice))?|(?:number|option|choice)\s+(?P<n>[1-4])){_TAIL}",
    re.IGNORECASE,
)
"""A whole message that only picks one of the workflows listed before by where it was shown."""
ORDINAL: Final = {
    **dict.fromkeys(("first", "1st"), 1),
    **dict.fromkeys(("second", "2nd"), 2),
    **dict.fromkeys(("third", "3rd"), 3),
    **dict.fromkeys(("fourth", "4th"), 4),
}

WHICH: Final = "Which workflow do you mean? Tap one, then say what to change."
TYPE_ITS_NAME: Final = "Which workflow do you mean? Type its name and what to change."
GONE: Final = "That workflow isn’t in your list now. Type the name of the one you mean."


def which_one(request: AnswerRequest) -> FreeReplyAnswer | None:
    """Code's reply to a message that only picks a workflow listed before, or only asks to change
    "the other one", else None."""
    text = visible_words(request.task)
    if (picked := _picked(request, text)) is not None:
        return picked
    if OTHER_ONE.fullmatch(text) is None or request.facts is None:
        return None
    listed = [w for w in request.facts.workflows or [] if w.id is not None]
    if not listed:
        return None
    if not 2 <= len(listed) <= OFFERED_LIMIT or any(len(w.name) > CHOICE_LIMIT for w in listed):
        return FreeReplyAnswer(form="answer", text=TYPE_ITS_NAME)
    names = [w.name for w in listed]
    offered = [w.id for w in listed if w.id is not None]
    about = [ReplyAbout(section="workflows", name=name) for name in names]
    if clarified_before(request):
        # Never a second clarifying question in a row: the names are in the words instead.
        words = f"Which workflow do you mean: {_or(names)}? Type its name and what to change."
        return FreeReplyAnswer(form="answer", text=words, offered=offered, about=about)
    return FreeReplyAnswer(form="clarify", text=WHICH, choices=names, offered=offered, about=about)


def _picked(request: AnswerRequest, text: str) -> FreeReplyAnswer | None:
    """The workflow a pick means, found by the id the turn before offered at that place, or by
    the name a tapped choice sent. None when the turn before offered nothing or this isn't a
    pick."""
    previous = request.previous
    if previous is None or not previous.offered:
        return None
    offered = previous.offered
    workflows = [] if request.facts is None else request.facts.workflows or []
    named = _offered_by_name(text, offered, workflows)
    if named is not None:
        return _bound(named)
    pick = PICK.fullmatch(text)
    if pick is None:
        return None
    place = -1 if (pick["nth"] or "").casefold() == "last" else _place(pick)
    if place > len(offered):
        return FreeReplyAnswer(form="answer", text=TYPE_ITS_NAME)
    chosen = offered[place - 1] if place > 0 else offered[-1]
    found = next((w for w in workflows if w.id == chosen), None)
    return FreeReplyAnswer(form="answer", text=GONE) if found is None else _bound(found)


def _place(pick: re.Match[str]) -> int:
    nth = pick["nth"]
    return ORDINAL[nth.casefold()] if nth is not None else int(pick["n"])


def _offered_by_name(
    text: str, offered: list[str], workflows: list[WorkflowFact]
) -> WorkflowFact | None:
    """The offered workflow whose whole name the message is, as a tapped choice sends it."""
    said = text.strip().rstrip(".!").strip().casefold()
    return next(
        (w for w in workflows if w.id in offered and w.name.strip().casefold() == said), None
    )


def _bound(workflow: WorkflowFact) -> FreeReplyAnswer:
    """The workflow the pick bound to, named alone, and the question of what to change in it."""
    return FreeReplyAnswer(
        form="answer",
        text=f"You mean {workflow.name}. What should change in it?",
        about=[ReplyAbout(section="workflows", name=workflow.name)],
    )


def _or(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


# The ids of a reply the model wrote.

ASKS: Final = re.compile(r"\?")
_QUOTED: Final = r"[\s\"'“”‘’]*"
LIST_GAP: Final = re.compile(
    rf"{_QUOTED}(?:,{_QUOTED}(?:(?:and|or)\b)?|\b(?:and|or)\b){_QUOTED}", re.IGNORECASE
)
"""What may stand between two names of one list, as ", ", " or " or ", and "."""
GOES_ON_BEFORE: Final = re.compile(rf"(?:,|\b(?:and|or)){_QUOTED}$", re.IGNORECASE)
GOES_ON_AFTER: Final = re.compile(rf"^{_QUOTED}(?:,|(?:and|or)\b)", re.IGNORECASE)
"""A list that goes on past the names code found: something it can't name is listed too."""


def with_offered(reply: FreeReplyAnswer, facts: PlannerFacts | None) -> FreeReplyAnswer:
    """The reply with the stable ids of the workflows it lists to pick from, in the order it shows
    them, when it asks which one and code finds each listed name, exactly, as one workflow in the
    facts. A reply code made keeps its own. Any other reply is as it was."""
    if reply.offered or facts is None:
        return reply
    offered = offered_by_name(reply, facts)
    return reply.model_copy(update={"offered": offered}) if offered else reply


def offered_by_name(reply: FreeReplyAnswer, facts: PlannerFacts) -> list[str]:
    """The ids of the workflows a reply that asks lists to pick from, by exact name, or none.
    Its choices are the list when it has them. Else its words are, when they hold one list of
    two or more workflow names and no workflow is named apart from it."""
    if reply.form != "clarify" and ASKS.search(reply.text) is None:
        return []
    names = facts.workflow_names()
    from_choices = _listed_choices(reply.choices, names)
    if from_choices is False:
        return []
    from_words = _listed_in(reply.text, names)
    if from_words is False:
        return []
    if (
        from_choices
        and from_words
        and [n.casefold() for n in from_words] != [n.casefold() for n in from_choices]
    ):
        # The buttons and the words list them in different orders: which is the second one?
        return []
    listed = from_choices or from_words
    if not 2 <= len(listed) <= OFFERED_LIMIT:
        return []
    ids = [_one_id(name, facts) for name in listed]
    if any(i is None for i in ids) or len(set(ids)) != len(ids):
        return []
    return [i for i in ids if i is not None]


def _listed_choices(choices: list[str], names: list[str]) -> list[str] | Literal[False]:
    """The choices as workflow names, empty when none of them names one, or False when some do
    and some don't, as code can't say what the others are."""
    known = {n.casefold() for n in names}
    named = [c for c in choices if " ".join(c.split()).casefold() in known]
    if not named:
        return []
    return choices if len(named) == len(choices) else False


def _listed_in(text: str, names: list[str]) -> list[str] | Literal[False]:
    """The workflow names the words list, in their order, as they are written. Empty when they
    name fewer than two. False when the names aren't one list, as when one is named in another
    sentence, or when the list goes on past them."""
    found = _named_in(text, names)
    if len(found) < 2:
        return []
    gaps = [text[a[1] : b[0]] for a, b in zip(found, found[1:], strict=False)]
    if any(LIST_GAP.fullmatch(gap) is None for gap in gaps):
        return False
    before, after = text[: found[0][0]], text[found[-1][1] :]
    if GOES_ON_BEFORE.search(before) or GOES_ON_AFTER.search(after):
        return False
    return [text[a:b] for a, b in found]


def _named_in(text: str, names: list[str]) -> list[tuple[int, int]]:
    """Where the words name a workflow, case aside, the longest name first, never two at once."""
    taken: list[tuple[int, int]] = []
    for name in sorted({" ".join(n.split()) for n in names}, key=len, reverse=True):
        spelled = r"\s+".join(re.escape(part) for part in name.split())
        for found in re.finditer(rf"(?<![\w-]){spelled}(?![\w-])", text, re.IGNORECASE):
            span = found.span()
            if not any(a < span[1] and span[0] < b for a, b in taken):
                taken.append(span)
    return sorted(taken)


def _one_id(name: str, facts: PlannerFacts) -> str | None:
    """The id of the one workflow called exactly `name`. None when none is, two are, or the one
    has no id, as a workflow sent by name only has none."""
    said = " ".join(name.split())
    named = [n for n in facts.workflow_names() if " ".join(n.split()) == said]
    if len(named) != 1:
        return None
    return next((w.id for w in facts.workflows or [] if " ".join(w.name.split()) == said), None)
