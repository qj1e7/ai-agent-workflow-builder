import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import Field, ValidationError

from platform_api.builder.workflow_report import (
    CHANGES_NOTHING,
    CHANGES_NOTHING_ELSE,
    NOTHING_STARTS,
    SOMEONE_STARTS,
    UNSHOWN_SCHEDULE,
    CantRunYet,
    EachRun,
    Quoted,
    Touch,
    Unasked,
    Words,
    WorkflowReport,
    WriteApproval,
    glance,
)
from platform_api.orchestration import (
    CantRun,
    Clears,
    CodeWording,
    ExplainFact,
    ExplainWordingResult,
    FixedForYou,
    Grade,
    NeedsAnAnswer,
    NeedsASetting,
    NoModel,
    Note,
    RuntimeDown,
)
from platform_api.wire import WireModel


class Segment(WireModel):
    text: str
    quoted: bool = Field(
        description="A string from the plan or the document, such as a block's name or a "
        "notice's words. Show it in quotes, apart from code's own words."
    )


class ExplainStep(WireModel):
    name: str
    ours: bool = Field(description="A block of our node pack. False for one of n8n's own.")
    tag: str = Field(description="What it does, such as Reads Jira or Writes after approval.")


class ExplainTouch(WireModel):
    action: Literal["reads", "writes", "posts"]
    system: str | None = Field(description="Null when code can't tell which system.")
    place: str | None = Field(
        description="Where, as the plan or the document names it. Null when nothing names it or "
        "the run's data picks it."
    )
    block: str = Field(description="The block that does it.")
    phrase: list[Segment] = Field(description='What it does, as In short says it after "It".')
    key: str | None = Field(
        description="Which of the platform's keys one of n8n's blocks uses, never its secret."
    )
    not_connected: bool = Field(
        description="True when the system it posts to or changes isn't connected, so nothing "
        "reaches it yet. The page says so first."
    )


type ClearedBy = Literal["fixed_for_you", "needs_an_answer", "needs_a_setting", "cant_run", "note"]


class ExplainFlag(WireModel):
    rule: str
    block: str | None = Field(description="The block that breaks it. Null for the whole workflow.")
    what: str
    why: str
    clears: ClearedBy = Field(
        description="fixed_for_you: code puts it right whenever it lays a workflow out. "
        "needs_an_answer: the person setting it up answers it. needs_a_setting: someone allows "
        "it outside the workflow, where takes says. cant_run: nobody can clear it in the app. "
        "note: a risk note, which never stops the workflow: the Approver reads it under What "
        "looks risky. Every other kind stops it (ADR 0061, section 5)."
    )
    takes: str = Field(description="Who can clear it, in words to show. Empty for a note.")


class ExplainCleared(WireModel):
    rule: str
    words: str


class ExplainWrite(WireModel):
    block: str
    decides: Literal["each_run", "unasked", "cant_run"] = Field(
        description="each_run: Approvers approve it on each run, or only above its "
        "step's number of records, as the words say. unasked: it runs once deployed, "
        "with no approval on each run, as some path to it skips the Ask an Approver step or it "
        "is one of n8n's own blocks. cant_run: the workflow has a stop on it, so it can't run on "
        "this platform."
    )
    approvers: int | None = Field(
        description="How many Approvers approve it, one after the other. Null unless each_run."
    )
    words: str


class ExplainSetting(WireModel):
    label: list[Segment]
    value: list[Segment] | None = Field(description="Null while it is needed.")
    mark: Literal["filled", "guessed", "needed", "set"]
    said: str = Field(description="Where it was set, or its mark, in words to show.")


class GlanceRow(WireModel):
    label: Literal["When", "Does", "Changes"]
    said: list[Segment]


class WorkflowExplained(WireModel):
    """A drafted workflow or a fix, explained from the report code builds, as its card and its
    set-up approval show it. In in_short, phrase, label and value, each string from the plan or
    the document is a quoted segment, so a block named "Security approved" can't read as code's
    verdict."""

    use_case_id: str
    name: str
    grade: Grade = Field(description="The safety checker's grade under today's rules.")
    in_short: list[Segment] = Field(
        description="One or two sentences in code's own words: when it runs, what it reads, what "
        "it changes or posts, and what waits for approval."
    )
    summary: list[Segment] = Field(
        description="What it does in two or three plain sentences, built from its own blocks and "
        "settings. The Approver's page leads with it."
    )
    glance: list[GlanceRow] = Field(
        description="When it runs, what it does and what it changes, in three rows the "
        "Approver's page leads with, built from its own blocks. Changes names every write, then "
        "Nothing else. Empty when the checker can't read it."
    )
    risky: int = Field(
        description="How many things look risky: the risk notes, and one more while a system it "
        "posts to isn't connected. Every screen shows this count."
    )
    reworded: str | None = Field(
        description="In short as the AI model smoothed it, when asked with reworded=true and it "
        "passed every check. Null otherwise."
    )
    steps: list[ExplainStep] = Field(description="Each block in run order.")
    touches: list[ExplainTouch] = Field(description="What it reads, writes and posts.")
    flags: list[ExplainFlag] = Field(description="Each rule a block breaks, in the rules' order.")
    fixed: list[ExplainCleared] = Field(
        description="What code made sure of when it laid the workflow out."
    )
    passed: list[ExplainCleared] = Field(description="Every other rule no block breaks.")
    approves: list[ExplainWrite] = Field(description="Who decides each write.")
    settings: list[ExplainSetting]
    set_for_you: list[list[Segment]] = Field(
        description="What the platform set on a block where nobody had, such as Confluence's "
        "Site, a sentence each. The person sees it before Deploy to live, and the Approver "
        "before deciding."
    )
    keys_not_checked: list[Segment] = Field(
        description="One sentence naming each step that needs a key the platform can't check, or "
        "empty. It only informs, and stops nothing."
    )
    approval: str = Field(description="Whether its set-up needed an approval, in words to show.")
    needs_an_answer: int = Field(description="The questions left to answer.")


@dataclass(frozen=True)
class TooLongToSmooth:
    pass


def view_of(
    report: WorkflowReport, use_case_id: str, name: str, reworded: str | None = None
) -> WorkflowExplained:
    return WorkflowExplained(
        use_case_id=use_case_id,
        name=name,
        grade=report.grade,
        in_short=segments(report.in_short),
        summary=segments(report.summary),
        glance=[
            GlanceRow(label=label, said=segments(said))
            for label, said in glance(report.when, report.touches)
        ]
        if report.when
        else [],
        risky=report.risky,
        reworded=reworded,
        steps=[ExplainStep(name=s.name.text, ours=s.ours, tag=s.tag) for s in report.steps],
        touches=[_touch(t) for t in report.touches],
        flags=[
            ExplainFlag(
                rule=f.rule,
                block=None if f.block is None else f.block.text,
                what=f.what,
                why=f.why,
                clears=_cleared_by(f.clears),
                takes=f.takes,
            )
            for f in report.flags
        ],
        fixed=[ExplainCleared(rule=c.rule, words=c.words) for c in report.fixed],
        passed=[ExplainCleared(rule=c.rule, words=c.words) for c in report.passed],
        approves=[_write(a) for a in report.approves],
        settings=[
            ExplainSetting(
                label=segments(s.label),
                value=None if s.value is None else segments(s.value),
                mark=s.mark,
                said=s.said,
            )
            for s in report.settings
        ],
        set_for_you=[segments(said) for said in report.set_for_you],
        keys_not_checked=segments(report.keys_not_checked),
        approval=report.approval,
        needs_an_answer=report.needs_an_answer,
    )


def segments(words: Words) -> list[Segment]:
    return [
        Segment(text=w.text, quoted=True)
        if isinstance(w, Quoted)
        else Segment(text=w, quoted=False)
        for w in words
    ]


def _touch(touch: Touch) -> ExplainTouch:
    return ExplainTouch(
        action=touch.action,
        system=touch.system,
        place=None if touch.place is None else touch.place.text,
        block=touch.block.text,
        phrase=segments(touch.phrase),
        key=touch.key,
        not_connected=touch.not_connected,
    )


def _cleared_by(clears: Clears) -> ClearedBy:
    match clears:
        case FixedForYou():
            return "fixed_for_you"
        case NeedsAnAnswer():
            return "needs_an_answer"
        case NeedsASetting():
            return "needs_a_setting"
        case CantRun():
            return "cant_run"
        case Note():
            return "note"


def _write(write: WriteApproval) -> ExplainWrite:
    count: int | None = None
    match write.decides:
        case EachRun(approvers):
            decides, count = "each_run", approvers
        case Unasked():
            decides = "unasked"
        case CantRunYet():
            decides = "cant_run"
    return ExplainWrite(block=write.block.text, decides=decides, approvers=count, words=write.words)


def wording_of(in_short: Words) -> str:
    return "".join(f"“{w.text}”" if isinstance(w, Quoted) else w for w in in_short)


_WORD = re.compile(r"[\w'’]+")
_DAY_AND_TIME = re.compile(r"Every (\S+) at (\d{1,2}:\d{2})")
START_WORDS: Mapping[str, str] = {
    UNSHOWN_SCHEDULE: "schedule",
    SOMEONE_STARTS: "starts",
    NOTHING_STARTS: "starts",
}
NEGATIONS = frozenset({"not", "no", "never", "nothing", "none", "nor", "cannot", "without"})
MODALS = frozenset({"can", "could", "would"})
BASE: Mapping[str, str] = {"posts": "post", "tells": "tell"}
_APPROVED = re.compile(r"(?<=after )approval(?: above \d+ records?)?")
"""A write's approval, with the step's number of records where it has one, so no rewording says
approval without it."""
_NUMBER = re.compile(r"Approvers? (?:only )?(above \d+ records?)")
_SMALL_RUNS = re.compile(r"\b[Aa]t (\d+ or fewer),? .*?(nobody)")
"""When the version's step asks, where it has a number, and what small runs do."""


def explain_facts(report: WorkflowReport) -> list[ExplainFact]:
    in_short = report.in_short
    facts: list[ExplainFact] = []
    match in_short[:1]:
        case (str(when),) if (said := _DAY_AND_TIME.fullmatch(when)) is not None:
            facts.append(ExplainFact(kind="runs", together=[said[1], said[2]], negated=False))
        case (str(when),) if when in START_WORDS:
            facts.append(_fact("runs", [START_WORDS[when]], when))
        case _:
            pass
    for system, place, count in dict.fromkeys(
        (t.system, t.place, t.count) for t in report.touches if t.action == "reads"
    ):
        named = [
            "reads",
            *([system] if system else []),
            *([place.text] if place else []),
            *([str(count)] if count is not None else []),
        ]
        facts.append(ExplainFact(kind="reads", together=named, negated=False))
    phrases: dict[Words, Touch] = {}
    for touch in report.touches:
        if touch.action != "reads":
            phrases.setdefault(touch.phrase, touch)
    facts += [_phrase_fact(touch) for touch in phrases.values()]
    facts += [
        ExplainFact(kind="writes", together=list(said.groups()), negated=False)
        for words in in_short[-1:]
        if isinstance(words, str)
        for said in (_NUMBER.search(words), _SMALL_RUNS.search(words))
        if said is not None
    ]
    match in_short[-1:]:
        case (str(closing),) if closing in (CHANGES_NOTHING_ELSE, CHANGES_NOTHING):
            facts.append(_fact("changes", _WORD.findall(closing)[1:], closing))
        case _:
            pass
    return facts


def _fact(kind: Literal["runs", "changes"], together: list[str], said: str) -> ExplainFact:
    return ExplainFact(kind=kind, together=together, negated=_negated(said))


def _phrase_fact(touch: Touch) -> ExplainFact:
    phrase = touch.phrase
    code = "".join(w for w in phrase if isinstance(w, str))
    words = set(_WORD.findall(code))
    system = [w for w in _WORD.findall(touch.system or "") if w in words and w != "and"]
    quoted = dict.fromkeys(w.text for w in phrase if isinstance(w, Quoted))
    approved = _APPROVED.findall(code)
    if (small := _SMALL_RUNS.search(code)) is not None:
        approved += small.groups()
    together = [*_verbs(phrase), *system, *quoted, *approved]
    action: Literal["writes", "posts"] = "posts" if touch.action == "posts" else "writes"
    return ExplainFact(kind=action, together=together, negated=_negated(code))


def _verbs(phrase: Words) -> list[str]:
    opening = next((w for w in phrase if isinstance(w, str)), "")
    words = _WORD.findall(opening)
    at = 1 if words[:1] and words[0] in MODALS else 0
    if at >= len(words):
        return []
    verbs = [words[at]]
    while at + 2 < len(words) and words[at + 1] == "or":
        at += 2
        verbs.append(words[at])
    return [BASE.get(v, v) for v in verbs]


def _negated(said: str) -> bool:
    return any(
        w.lower() in NEGATIONS or w.lower().endswith(("n't", "n’t")) for w in _WORD.findall(said)
    )


def to_smooth(report: WorkflowReport) -> CodeWording | TooLongToSmooth:
    try:
        return CodeWording(wording=wording_of(report.in_short), facts=explain_facts(report))
    except ValidationError:
        return TooLongToSmooth()


class Wordings(Protocol):
    async def reword(self, asked: CodeWording) -> ExplainWordingResult | NoModel | RuntimeDown: ...
