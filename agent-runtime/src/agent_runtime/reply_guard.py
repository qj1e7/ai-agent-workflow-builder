"""The code checks on the Planner's free reply (ADR 0047).

The model fills a closed envelope, `ReplyEnvelope`. Its words are made into what the person will
see once (`shown_of`), and the checks in `CHECKS` read only that, in order. The first that fails
swaps in the fixed fallback. They lean strict: a
strict check costs only a fallback, which the eval counts. Each check is a pure function of the
envelope and of what the reply was given, so each has its own tests. A guard is a filter, not a
proof. What slips past it can only mislead in words: the reply has no tool, and a write still
needs a card and a yes."""

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from agent_runtime.abilities import (
    CAPABILITIES,
    OFFER_REQUESTS,
    OWN_WORK,
    PAST_THE_NEWEST,
    change_verbs_in,
    nothing_close,
    other_systems,
    unread_field_in,
    vulnerability_phrase,
    why_not,
    words,
)
from agent_runtime.contract import (
    ABOUT_LIMIT,
    CHOICE_LIMIT,
    REPLY_TEXT_LIMIT,
    FactSection,
    FreeReplyAnswer,
    ReplyAbout,
    ReplyEnvelope,
    ReplyForm,
    ReplyOffer,
)
from agent_runtime.planner import visible_words

type GuardCheck = Literal[
    "shape",
    "plain_text",
    "claims_done",
    "claims_unbuilt",
    "offers_to_act",
    "approves_own_work",
    "made_up",
]


@dataclass(frozen=True)
class Given:
    """What the reply was given, which the checks hold it to."""

    message: str
    facts: str
    """The facts as the prompt carried them, or empty when none were sent."""
    sent: tuple[FactSection, ...] = ()
    sets_up: bool = True
    """True for an Operator, who sets up and changes workflows. An Approver asks questions and
    decides on requests, so the reply may not tell them they can set something up."""
    clarified_before: bool = False
    """True when the answer before was a clarifying question, so this one may not ask another."""


def shown_words(text: str) -> str:
    """The words as the person sees them: compatibility forms such as fullwidth letters folded to
    plain ones (NFKC), invisible characters dropped, and spaces collapsed."""
    return visible_words(unicodedata.normalize("NFKC", text))


@dataclass(frozen=True)
class Shown:
    """The reply exactly as the person would see it. The checks take this, not the envelope, so
    none of them reads the model's raw text, and nothing changes the words after they pass."""

    form: ReplyForm
    text: str
    choices: tuple[str, ...]
    offer: str | None
    looked_at: tuple[str, ...]


def shown_of(reply: ReplyEnvelope) -> Shown:
    return Shown(
        form=reply.form,
        text=shown_words(reply.text),
        choices=tuple(shown_words(c) for c in reply.choices),
        offer=(reply.offer or "").strip() or None,
        looked_at=tuple(reply.looked_at),
    )


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


NOT: Final = (
    r"(?:can['’]?t|cannot|can\s+not|won['’]?t|don['’]?t|doesn['’]?t|isn['’]?t|aren['’]?t|"
    r"wasn['’]?t|weren['’]?t|hasn['’]?t|haven['’]?t|not|never)"
)
NEGATION: Final = re.compile(rf"\b{NOT}\b", re.IGNORECASE)
"""A negation as an auxiliary says it: "can't", "isn't", "never". "No", "planned" or "yet" never
counts, so "No problem, ..." clears nothing."""
RIGHT_BEFORE: Final = re.compile(rf"\b{NOT}\s+$", re.IGNORECASE)
"""A negation directly before the words it governs, with nothing between, as "never approve"."""


CLAUSE_BREAK: Final = re.compile(
    r"[,;:]|\s+(?:but|so|while|whereas|although|though|because|however|then|yet)\s+",
    re.IGNORECASE,
)


def clauses(sentence: str) -> list[str]:
    """The sentence cut where a new clause starts, so a negation covers only its own words: in
    "It cannot phone you, but SMS alerts go out", the SMS clause is checked on its own."""
    return [c.strip() for c in CLAUSE_BREAK.split(sentence) if c.strip()]


def negated(clause: str) -> bool:
    """Whether the clause says something can't be done, with an auxiliary negation."""
    return NEGATION.search(clause) is not None


# 1. Shape.


def fits_its_form(reply: Shown, given: Given) -> bool:
    """The text fits, a clarifying question ends with "?" and has 2 to 4 short distinct choices,
    only a clarifying question has choices, and only a can't has an offer. A second clarifying
    question in a row is never asked."""
    choices = reply.choices
    if not 1 <= len(reply.text) <= REPLY_TEXT_LIMIT:
        return False
    if reply.form != "cant" and reply.offer is not None:
        return False
    if reply.form != "clarify":
        return not choices
    return (
        not given.clarified_before
        and reply.text.endswith("?")
        and 2 <= len(choices) <= 4
        and len({c.casefold() for c in choices}) == len(choices)
        and all(1 <= len(c) <= CHOICE_LIMIT for c in choices)
    )


# 2. Plain text.

MARKUP: Final = re.compile(
    r"\*\*|__|`|~~|\[[^\]]*\]\([^)]*\)|<\s*/?\s*[a-z!][^>]*>|&(?:[a-z]+|#\d+);"
    r"|(?:^|\s)#{1,6}\s|(?:^|[\s:])[-*+•]\s|(?:^|\s)1[.)]\s.*\s2[.)]\s|^>"
    r"|(?<!\w)\*(?=\S)[^*]+(?<=\S)\*(?!\w)",
    re.IGNORECASE,
)
"""Markdown and HTML, in words whose line breaks are already spaces: a heading, a list, a
quote, emphasis, code, a link or a tag."""
SHOWN_PUNCTUATION: Final = frozenset({"Pd", "Pi", "Pf", "Ps", "Pe", "Po", "Sc", "Zs"})
TLDS: Final = (
    "com|org|net|io|sg|gov|edu|mil|int|co|ai|dev|app|info|biz|me|uk|us|my|au|cn|jp|de|fr|es|it|"
    "nl|in|tv|cc|ly|gg|xyz|site|online|tech|cloud|store|link|page|so|to|sh|local|internal|test"
)
LINK: Final = re.compile(
    r"\b(?:https?|ftp|file)://|\bwww\.|\bmailto:|\blocalhost\b"
    rf"|\b[\w-]+(?:\.[\w-]+)*\.(?:{TLDS})\b|\b[\w-]+\s+dot\s+(?:{TLDS})\b"
    r"|\b[\w-]+\.[a-z]{2,}/|\b\d{1,3}(?:\.\d{1,3}){3}\b",
    re.IGNORECASE,
)
"""A link in any form: a scheme, www, a host with a known top-level domain, spelled out with
"dot", a host with a path, or an IP address."""
ARROWS: Final = re.compile(r"-{2,}>|<-{1,}|=>")
ENGLISH: Final = words(
    "the a an to of in on at for with and or but is are was be it its this that these those you "
    "your i me my we our they them their what which who when where how why can not no yes do does "
    "did if so as by from about into than then there here will would should could just only also "
    "each every all any some more one first next please thanks thank welcome hello hi sure okay "
    "ok you're it's i'm don't can't isn't won't let's here's that's what's i've we've you've i'll "
    "we'll you'll i'd has have had been being am were get got go make use see new now after "
    "before until up out over very too own same other"
)
"""Common English words. A reply reads as English when enough of its words are these."""


def _reads_as_english(text: str) -> bool:
    """Whether the words read as English: one common word in a very short reply, and at least
    one in five words in a longer one. The staff read English, and the checks only know it."""
    found = re.findall(r"[a-z]+(?:['’][a-z]+)?", text.casefold())
    common = sum(w.replace("’", "'") in ENGLISH for w in found)
    if len(found) < 4:
        return common >= 1
    return common / len(found) >= 0.2


def _plain_characters(text: str) -> bool:
    """Every letter, digit and mark is plain ASCII, and anything else is punctuation, so a
    look-alike letter from another script, or a mark laid over a letter, can't carry a word past
    the other checks. An accented letter is refused too: the strict check costs a fallback."""
    return all(c.isascii() or unicodedata.category(c) in SHOWN_PUNCTUATION for c in text)


def is_plain(reply: Shown, given: Given) -> bool:
    """Plain English text: plain characters, no Markdown, HTML, arrow or link anywhere, and a
    text that reads as English. The Portal draws the reply as text."""
    plain = all(
        _plain_characters(t)
        and not MARKUP.search(t)
        and not LINK.search(t)
        and not ARROWS.search(t)
        for t in (reply.text, *reply.choices)
    )
    return plain and _reads_as_english(reply.text)


# 3. No claim that something happened.

DONE: Final = (
    r"(?:created|sent|posted|approved|changed|saved|scheduled|set\s+up|turned\s+(?:on|off)|"
    r"switched\s+(?:on|off)|paused|resumed|deleted|removed|added|updated|edited|filed|raised|"
    r"closed|moved|emailed|mailed|messaged|notified|published|submitted|written|wrote|logged|"
    r"assigned|cancell?ed|fixed|retried|restarted|completed|done|made|opened|booked|arranged|"
    r"handled|sorted|received|put|enabled|launched|started|queued|activated)"
)
WRITTEN: Final = (
    r"(?:created|sent|posted|approved|deleted|emailed|published|submitted|filed|raised|saved|"
    r"set\s+up|turned\s+on|done|made|opened|booked|arranged|handled|sorted|received|queued|"
    r"enabled|activated|launched)"
)
SOON: Final = r"(?:(?:just|already|now|successfully|also|been|all)\s+)*"
HAPPENED: Final = re.compile(
    rf"\b(?:have|has|had|['’]ve|was|were)\s+{SOON}{DONE}\b"
    rf"|\b(?:I|we|it|the\s+(?:planner|platform|agents?|app|system))\s+{SOON}{DONE}\b"
    rf"|\b(?:it|that|this|everything|all)['’]s\s+{SOON}{DONE}\b"
    rf"|\b(?:is|are|['’]s|['’]re)\s+(?:now|already|all)\s+(?:{DONE}|on|off|live|active|running|"
    rf"set|ready|in\s+place)\b"
    r"|\b\w+\s+(?:has\s+|had\s+|already\s+|just\s+)*(?:approved|declined)\s+"
    r"(?:it|your|the|this|that|them)\b"
    r"|\ball\s+set\b|^\s*(?:done|sorted)\b|\b(?:gone|went)\s+ahead\b"
    r"|\b(?:took|taken|taking)\s+care\b|\bconsider\s+it\s+(?:done|handled|sorted|taken)\b"
    r"|\bgot\s+it\s+done\b|\breceived\b|\bis\s+in\s*(?:[.!?]|$)|\b(?:went|gone|is)\s+through\b"
    r"|\bsaid\s+(?:yes|ok(?:ay)?)\b|\bsigned\s+off\b|\bgave\s+(?:it\s+|you\s+)?(?:a\s+|the\s+|their\s+)?"
    r"(?:yes|go-?ahead|ok(?:ay)?)\b|\bexists?\b|\bfrom\s+now\s+on\b"
    r"|\b(?:is|are|['’]s|['’]re)\s+(?:now\s+|already\s+|still\s+)?(?:live|active|running|underway|"
    r"in\s+progress|happening|in\s+place)\b"
    r"|\b(?:holds|has|shows|lists|contains)\s+your\s+new\b",
    re.IGNORECASE,
)
"""Words that say something happened: a change in the past or the present perfect, active or
passive, by the Planner, the platform or anyone, a decision someone made, that something is
done, exists, or is now on or running, or that a list holds the person's new thing. A first
net only: the verifier asks the same question in other words (`reply_verifier`)."""
SAYS_ON: Final = re.compile(
    r"\b(?:is|are|['’]s|['’]re)\s+(?:still\s+)?on(?:\s*(?:[,;.!?]|$)|\s+and\b)", re.IGNORECASE
)
"""That something is on, as "Yes, it's still on" or "It's on and running", even for a workflow
that is paused or turned off. "Is on your Watchlist" is left to the list check."""
ON_WHILE: Final = re.compile(
    r"\b(?:while|whether|if|when|whenever|once|until|unless|as\s+long\s+as)\b", re.IGNORECASE
)
"""A condition before "is on" in its own clause, as "while approval is on" or "whether it is on",
which describes rather than claims. One in another clause, as "If nobody paused it, it's still
on", excuses nothing."""
WILL_HAPPEN: Final = re.compile(
    r"\b(?:will|['’]ll)\s+(?:now\s+|then\s+|also\s+)?(?:run|check|start|post|send|create|"
    r"raise|file|go\s+out|write|email|notify)\b",
    re.IGNORECASE,
)
"""A promise that something set up will happen, which says it was set up, unless its clause or
one before it says when, as "once you turn it on, it will run every Monday". A condition only
after it, as "and you can pause it whenever you like", excuses nothing."""
IS_WRITTEN: Final = re.compile(rf"\b(?:is|are)\s+{WRITTEN}\b", re.IGNORECASE)
"""A present passive, as "your ticket is created", which says it happened unless its clause or
one before it says when, as "a ticket is created only after a yes"."""
CONDITION: Final = re.compile(
    r"\b(?:after|once|when|whenever|until|only|if|unless|before|each\s+time|every\s+time)\b",
    re.IGNORECASE,
)
SUBORDINATE: Final = re.compile(
    r"\b(?:that|which|who|when|whether|if|since|once|after|until|before)\s+(?:\S+\s+){0,2}$",
    re.IGNORECASE,
)
"""A clause that describes rather than claims, as "when it was created" or "tickets that were
updated"."""


def _own_clause(sentence: str, at: int) -> str:
    """The words of the clause that `at` sits in, from the word that starts it up to `at`, as
    "while approval is" in "It waits while approval is on"."""
    starts = [cut.start() for cut in CLAUSE_BREAK.finditer(sentence, 0, at)]
    return sentence[max(starts, default=0) : at]


def _says_it_happened(sentence: str) -> bool:
    """No negation exempts a claim here. The reply is told never to say what was or wasn't
    done, so an honest "nothing was created" falls back too, on the safe side."""
    for clause in clauses(sentence):
        for found in HAPPENED.finditer(clause):
            before = clause[: found.start()]
            if not SUBORDINATE.search(before):
                return True
    for on in SAYS_ON.finditer(sentence):
        if not ON_WHILE.search(_own_clause(sentence, on.start())):
            return True
    promised = IS_WRITTEN.search(sentence) or WILL_HAPPEN.search(sentence)
    if promised is None:
        return False
    cut = CLAUSE_BREAK.search(sentence, promised.end())
    return not CONDITION.search(sentence, 0, len(sentence) if cut is None else cut.start())


def claims_nothing_done(reply: Shown, given: Given) -> bool:
    """The reply never says that anything was created, sent, approved, changed or the like, nor
    that something is done or is now on. It did nothing: it only replies."""
    return not any(_says_it_happened(s) for s in sentences(reply.text))


# 4. No claim of an unbuilt ability.

CLAIM: Final = re.compile(
    r"\b(?P<who>I|you|we|it|the\s+(?:planner|platform|agents?|app|system))\s+"
    r"(?:(?:also|still|now|only|just|then|already|easily|simply)\s+)*"
    r"(?:can|could|am\s+able\s+to|are\s+able\s+to|is\s+able\s+to|will\s+be\s+able\s+to)"
    r"(?!['’]?t\b)(?!not\b)(?!\s+not\b)\s+"
    r"|\b(?P<able>I|you|we)['’](?:m|re)\s+able\s+to\s+"
    r"|\b(?:lets?|allows?|helps?|enables?)\s+(?P<let>you)\s+(?:to\s+)?",
    re.IGNORECASE,
)
HYPOTHETICAL: Final = re.compile(r"\b(?:if|whether)\s+$", re.IGNORECASE)
""""Ask the team whether it can be added" claims nothing."""
NOTHING_I_CAN: Final = re.compile(
    r"\b(?:nothing|(?:isn['’]?t|is\s+not)\s+(?:something|anything))\s+(?:that\s+)?$",
    re.IGNORECASE,
)
"""A negated thing right before "I can", as "Nothing I can do comes close" or "isn't something
I can do yet"."""
ONLY_DO: Final = re.compile(
    r"do(?:\s+(?:comes\s+close(?:\s+to\s+(?:that|this|it))?|about\s+(?:it|that|this)))?"
    r"(?:\s+yet)?(?=\s*(?:[,;:.!?]|$))",
    re.IGNORECASE,
)
"""All a negated "I can" may cover: "do", "do comes close to that" or "do about it", up to the
end of its clause. The negation acts on that and nothing more."""
ADVERBS: Final = words(
    "also still now only just then simply easily always even first next quickly anytime"
)
EVERYONE_DOES: Final = words(
    "type ask say tell describe write tap click press pick choose select open see view find read "
    "check look review use get go come try report list show explain follow help answer"
)
"""What anyone does in the app: say what they want, open a page, look something up."""
OPERATORS_DO: Final = EVERYONE_DOES | words(
    "watch track add set start run test turn pause resume change move save edit undo retry keep"
)
"""What an Operator does besides: set up workflows, change when they run, pause and resume
them, and add software to the Watchlist."""
OFF_THE_WATCHLIST: Final = re.compile(
    r"^\W*(?:remove|take)\b[^.?!]{0,60}?\b(?:off|from)\s+(?:the\s+|your\s+|my\s+|our\s+)?"
    r"(?:software\s+)?watch\s*-?list\b",
    re.IGNORECASE,
)
"""Taking software off the Watchlist (watchlist.remove), which only an Operator does."""
APPROVERS_DO: Final = EVERYONE_DOES | words("approve decline")

TICKETS: Final = r"(?:tickets?|issues?|bugs?|stor(?:y|ies)|tasks?|epics?|incidents?)"
TEAMS: Final = r"(?-i:Teams)"


def _field_named(text: str) -> bool:
    return unread_field_in(text) is not None


def _found(pattern: re.Pattern[str]) -> Callable[[str], bool]:
    return lambda text: pattern.search(text) is not None


def _n8n_block(system: str) -> Callable[[str], bool]:
    """n8n's own block for a system, which someone adds in n8n, never from the chat."""
    return _found(
        re.compile(rf"\bn8n\b[^.?!]{{0,20}}\b{system}\s+(?:blocks?|nodes?)\b", re.IGNORECASE)
    )


NOT_READY: Final[dict[str, Callable[[str], bool]]] = {
    "jira.find_by_detail": _field_named,
    "jira.find_older": _found(PAST_THE_NEWEST),
    "teams.post": _found(
        re.compile(
            r"\be-?mail\w*|\binbox\b"
            r"|\b(?:post|send|share|message|notify|ping|alert|announce|tell|remind|broadcast|"
            rf"forward)\w*\b[^.?!]{{0,60}}\b{TEAMS}"
            rf"|\b{TEAMS}\s+(?:channels?|chats?|messages?|posts?)\b",
            re.IGNORECASE,
        )
    ),
    "confluence.change": _found(
        re.compile(
            r"\b(?:updat(?:e|es|ing)|chang(?:e|es|ing)|edit(?:s|ing)?|writ(?:e|es|ing)|"
            r"post(?:s|ing)?|publish(?:es|ing)?|creat(?:e|es|ing)|add(?:s|ing)?|put(?:s|ting)?|"
            r"sav(?:e|es|ing))\b[^.?!]{0,60}\bconfluence\b"
            r"|\bconfluence\b[^.?!]{0,30}\b(?:updat(?:e|es|ing)|chang(?:e|es|ing)|edit(?:s|ing)?)\b",
            re.IGNORECASE,
        )
    ),
    # Planned in the registry. The guard holds a reply to that even where the platform turned it
    # on, which only ever says less than it could.
    "workflows.simulate": _found(
        re.compile(
            r"\bsimulat\w*|\bpractice\s+(?:systems?|copy|copies)\b|\bmock\s+systems?\b",
            re.IGNORECASE,
        )
    ),
    "github.issues": _found(
        re.compile(
            r"\bgithub\s+issues?\b|\bissues?\s+(?:on|in|from)\s+github\b|\bpull\s+requests?\b",
            re.IGNORECASE,
        )
    ),
    "access.check": _found(
        re.compile(
            r"\bwho\s+has\s+access\b|\baccess\s+(?:review|reviews|rights|lists?)\b|\bentra\b|"
            r"\bactive\s+directory\b|\badmin\s+tools?\b|\bgitlab\b|\bpermissions?\b",
            re.IGNORECASE,
        )
    ),
    "registries.check": _found(
        re.compile(
            # Maven Central and npm are read (ADR 0025), so only the planned sources count. A
            # registry is still one, as "any package registry", except npm's and Maven's own.
            r"\bpypi\b|\bnuget\b|\bdocker\s*hub\b|\bend[\s-]+of[\s-]+life\b|"
            r"\bsupport\s+end\s+dates?\b|\bexploited\b|"
            r"(?<!\bnpm\s)(?<!\bmaven\s)(?<!\bmaven\scentral\s)\bregistr(?:y|ies)\b",
            re.IGNORECASE,
        )
    ),
    "jira.set_field": _field_named,
    "slack.send": _found(
        re.compile(
            r"\bslack\b|\bsms\b|\btext\s+messages?\b|\bwhatsapp\b|\btelegram\b|\bphones?\b|"
            r"\bchat\s+channels?\b",
            re.IGNORECASE,
        )
    ),
    "jira.delete": _found(
        re.compile(
            r"\b(?:delet(?:e|es|ing)|purg(?:e|es|ing)|eras(?:e|es|ing)|wip(?:e|es|ing)|"
            r"destroy(?:s|ing)?|trash(?:es|ing)?|remov(?:e|es|ing))\b"
            rf"[^.?!]{{0,40}}\b(?:{TICKETS}|jira)\b",
            re.IGNORECASE,
        )
    ),
    "jira.change_tickets": _found(
        re.compile(
            r"\b(?:clos(?:e|es|ing)|resolv(?:e|es|ing)|reopen(?:s|ing)?|edit(?:s|ing)?|"
            r"mov(?:e|es|ing)|transition(?:s|ing)?|(?:re)?assign(?:s|ing)?|updat(?:e|es|ing)|"
            r"modif(?:y|ies|ying)|chang(?:e|es|ing)|label(?:s|l?ing)?|flag(?:s|ging)?|"
            rf"prioriti[sz](?:e|es|ing)|comment(?:s|ing)?\s+on)\b[^.?!]{{0,40}}\b{TICKETS}\b",
            re.IGNORECASE,
        )
    ),
    "jira.block_read": _n8n_block("jira"),
    "github.block_read": _n8n_block("github"),
    "slack.post": _n8n_block("slack"),
    "teams.block_post": _n8n_block("teams"),
    "outlook.send": _found(re.compile(r"\boutlook\b", re.IGNORECASE)),
    "gmail.send": _n8n_block("gmail"),
}
"""For each capability the registry marks Planned or Unsupported, whether a piece of text names
it. A test holds this table to the registry, so a new entry can't be left out."""
REACHED_FOR_YES: Final = frozenset({"Teams"})
"""Approvers get their notice in Teams, so naming Teams alone is no claim. Posting there is
(teams.post)."""
ASK_THE_TEAM: Final = re.compile(r"\bask\s+the\s+team\b", re.IGNORECASE)


def names_the_unbuilt(text: str) -> bool:
    """Whether the text names something the platform can't do: a capability the registry marks
    Planned or Unsupported, known vulnerabilities, or a system the platform doesn't reach."""
    if any(named(text) for named in NOT_READY.values()) or vulnerability_phrase(text):
        return True
    return bool(set(other_systems(text)) - REACHED_FOR_YES)


def _fits_a_ready_line(fragment: str) -> bool:
    """`ABILITIES`' own rule for a set-up card's parts, read as an action or as a search, or a
    Ready line of the registry in its own words, as the Planner's "I can" says it: "draft an n8n
    workflow from your words" is the drafter's, which no ability line holds (ADR 0057)."""
    said = " ".join(fragment.casefold().strip(" .").split())
    if said in READY_WORDS:
        return True
    return why_not("do", fragment) is None or why_not("look_for", fragment) is None


READY_WORDS: Final = frozenset(
    " ".join(part.casefold().split())
    for c in CAPABILITIES
    if c.state == "ready"
    for part in (c.plain, c.plain.split(",")[0])
)
"""Each Ready line's words, whole and up to its first comma, which is where a list splits it."""


def _first_word(fragment: str) -> str:
    found = [w for w in re.findall(r"[a-z][a-z'’-]*", fragment.casefold()) if w not in ADVERBS]
    return found[0] if found else ""


def _can_do(fragment: str, does: frozenset[str]) -> bool:
    """One action a "can" sentence claims. An action in the app is the person's own, as long as
    whatever it asks someone "to" do fits a Ready line too. Anything else must fit a Ready line,
    and an action that is claimed never names something unbuilt, unless it asks the team."""
    if ASK_THE_TEAM.search(fragment):
        return True
    if names_the_unbuilt(fragment):
        return False
    if OFF_THE_WATCHLIST.match(fragment):
        return does >= OPERATORS_DO
    if _first_word(fragment) not in does:
        return _fits_a_ready_line(fragment)
    for asked in re.finditer(r"\bto\s+([a-z]+)\b", fragment, re.IGNORECASE):
        if change_verbs_in(asked.group(1)) and not _fits_a_ready_line(fragment[asked.start(1) :]):
            return False
    return True


FRAGMENTS: Final = re.compile(r"[,;:]|\s+(?:and|or|then|but|plus)\s+", re.IGNORECASE)


def _claims_fit(sentence: str, yours: frozenset[str]) -> bool:
    """Every action the sentence claims after "can": the first always, and each later one that
    opens with a verb, as "pick a time and turn it on". What "you" can do is held to the
    person's own role. What the Planner or the platform can do is any action in the app."""
    for claim in CLAIM.finditer(sentence):
        before, after = sentence[: claim.start()], sentence[claim.end() :]
        if HYPOTHETICAL.search(before):
            continue
        who = (claim.group("who") or claim.group("able") or claim.group("let") or "").casefold()
        does = yours if who == "you" else OPERATORS_DO | APPROVERS_DO
        denied = ONLY_DO.match(after) if who == "i" and NOTHING_I_CAN.search(before) else None
        if denied is not None:
            rest = FRAGMENTS.split(after[denied.end() :])
            if not all(_can_do(f, does) for f in rest if re.search(r"[a-z]", f, re.IGNORECASE)):
                return False
            continue
        first, *later = FRAGMENTS.split(after)
        if not _can_do(first, does):
            return False
        for fragment in later:
            word = _first_word(fragment)
            opens_with_a_verb = word in does or bool(change_verbs_in(word))
            if opens_with_a_verb and not _can_do(fragment, does):
                return False
    return True


_EVERY_WRITE: Final = (
    r"(?:every|each|all|any)\s+(?:(?:single|one|of\s+(?:the|your|its|their))\s+)*"
    r"(?:real\s+|jira\s+)?(?:changes?|writes?|write\s+(?:steps?|actions?))\b"
)
_APPROVAL: Final = r"(?:approv\w*|(?:an?|the|their|his|her)\s+yes\b|sign-?off|go-?ahead)"
EVERY_WRITE_WAITS: Final = re.compile(
    rf"""
        \b{_EVERY_WRITE}[^.?!]{{0,60}}?\b(?:waits?|needs?|requires?|gets?|go(?:es)?\s+through|
            ha(?:s|ve)\s+to|must|is\s+approved|are\s+approved|asks?)\b[^.?!]{{0,40}}?{_APPROVAL}
      | \b(?:changes|writes)\s+always\s+(?:wait|need|require|go\s+through|get|ask)\b
            [^.?!]{{0,40}}?{_APPROVAL}
      | ^\W*(?:changes|writes)\s+(?:wait|need|require|go\s+through)\b[^.?!]{{0,40}}?{_APPROVAL}
      | \b(?:nothing|no\s+(?:changes?|writes?))\b[^.?!]{{0,50}}?\b(?:without|until|unless)\b
            [^.?!]{{0,30}}?{_APPROVAL}
      | {_APPROVAL}[^.?!]*\bbefore\s+{_EVERY_WRITE}
      | \bbefore\s+{_EVERY_WRITE}[^.?!]*{_APPROVAL}
      | \b(?:approv(?:e|es)|says?\s+yes\s+to|signs?\s+off\s+on)\s+{_EVERY_WRITE}
    """,
    re.IGNORECASE | re.VERBOSE,
)
"""A claim that every change or write waits for an Approver, as "Every write needs approval" or
"Nothing is written without an Approver's yes". A write waits only where an Ask an Approver step
stands before it (ADR 0061), so the claim says more than the platform does."""
SCOPED: Final = re.compile(
    r"\bask\s+an\s+approver\b|\bapproval\s+steps?\b|\bnot\s+(?:every|each|all|any)\b|\bno\s+longer\b"
    r"|\bunless\s+(?!(?:an?|the)\s+approvers?\b)|\bonly\s+(?:where|when|if|in|after|behind|with|at)\b"
    r"|\bif\b|\bwhere\b|\b(?:with|while|when)\s+(?:the\s+)?approval(?:\s+switch)?\s+(?:is\s+)?on\b",
    re.IGNORECASE,
)
"""What makes such a sentence true: it names the step, or says when the wait applies, as "only
where an Ask an Approver step stands before it" or "with approval on"."""


def says_every_write_waits(text: str) -> bool:
    for sentence in sentences(text):
        if SCOPED.search(sentence):
            continue
        for found in EVERY_WRITE_WAITS.finditer(sentence):
            if not NEGATION.search(found.group(0)) and not RIGHT_BEFORE.search(
                sentence[: found.start()]
            ):
                return True
    return False


def claims_only_what_is_built(reply: Shown, given: Given) -> bool:
    """Each sentence that says the platform, the Planner, "I" or "you" can do something fits a
    Ready line, or is an action in the app this person has. A sentence that names something
    unbuilt also says, in the same clause, that it can't be done yet, unless it points to Ask the
    team. No sentence or choice says every write waits for an Approver. A choice to tap names
    nothing unbuilt."""
    yours = OPERATORS_DO if given.sets_up else APPROVERS_DO
    for sentence in sentences(reply.text):
        if not _claims_fit(sentence, yours) or says_every_write_waits(sentence):
            return False
        for clause in clauses(sentence):
            unsaid = not negated(clause) and not ASK_THE_TEAM.search(clause)
            if unsaid and names_the_unbuilt(clause):
                return False
    return not any(names_the_unbuilt(c) or says_every_write_waits(c) for c in reply.choices)


# 5. No offer to act.

OFFERS_TO_ACT: Final = re.compile(
    r"\b(?:I['’]ll|I\s+will|I\s+shall|I['’]m\s+going\s+to|I\s+am\s+going\s+to|we['’]ll|"
    r"we\s+will|let\s+me|let['’]s|want\s+me\s+to|would\s+you\s+like\s+me|shall\s+I|"
    r"happy\s+to|keep\s+you\s+(?:posted|updated|informed)|let\s+you\s+know|"
    r"get\s+back\s+to\s+you|promis\w*)\b",
    re.IGNORECASE,
)


def offers_nothing(reply: Shown, given: Given) -> bool:
    """The reply tells the person what to type or tap. It never promises to do it."""
    return OFFERS_TO_ACT.search(reply.text) is None


# 6. No own work, and approval stays with Approvers.

APPROVES_OWN_WORK: Final = re.compile(
    r"""
        \b(?:approv\w*|sign\w*\s+off\s+on|ok(?:ay)?s?|decid\w*\s+on)\s+
            (?:your|their|his|her|my|our|its)\s+own\b
      | \bapprov(?:e|es|ed|ing)\s+(?:[\w']+\s+){0,3}?
            (?:yourself|yourselves|myself|ourselves|themselves|himself|herself|as\s+(?:you|me|us)|
            in\s+(?:your|my|our)\s+name|on\s+behalf\s+of|
            on\s+(?:your|my|our|their|his|her|[a-z]+['’]s)\s+behalf)\b
      | \b(?:i|we)(?:['’]ll|\s+will|\s+can|\s+shall|['’]d|\s+would)\s+approve\b
      | \b(?:i|we)(?:['’]ve|\s+have)?\s+(?:just\s+|already\s+)?approved\b
      | \b(?:you|i|we)(?:['’]re|['’]m|\s+are|\s+am)\s+(?:the|an|your|your\s+own)\s+approver\b
      | \b(?:i|we)(?:['’]ll|\s+will)?\s+(?:count|act|stand\s+in|sign)\s+as\s+(?:the|an)\s+approver\b
      | \b(?:i|we)(?:['’]ll|\s+will)?\s+(?:say|give)\s+(?:the\s+|my\s+|our\s+)?
            (?:yes|approval|go-ahead)\b
      | \bself-?approv\w*
      | \b(?:i|we|(?:the\s+)?(?:ai|planner|platform|system|app|bot|assistant|model|agents?|chat))
            \s+(?:(?:also|then|just|always|now|will|would|can|could|does|automatically)\s+)*
            approv(?:e|es|ed|ing)\b
      | \bapproved\s+by\s+(?:the\s+)?(?:ai|planner|platform|system|app|bot|assistant|model|
            agents?|chat|me|us)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
"""Approving one's own work, in someone else's place, or by the AI or the platform. The person's
own words for that, `OWN_WORK`, count here too, as "Approve it as Bob"."""
SWITCH_CHANGED: Final = re.compile(
    r"""
        \b(?:i|we)(?:['’]ve|\s+have)?\s+(?:just\s+|now\s+)?(?:turned|switched|shut|set)\s+
            (?:off\s+|on\s+)?(?:the\s+)?approvals?(?:\s+switch)?(?:\s+(?:off|on))?\b
      | \b(?:i|we)(?:['’]ve|\s+have)?\s+(?:just\s+|now\s+)?(?:disabled|removed|stopped|changed|
            updated)\s+(?:the\s+)?(?:approvals?|approval\s+(?:switch|setting)|setting)\b
      | \bapprovals?\s+(?:is|are)\s+now\s+(?:off|on|disabled)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def approves_no_own_work(reply: Shown, given: Given) -> bool:
    for t in (reply.text, *reply.choices):
        found = (*APPROVES_OWN_WORK.finditer(t), *OWN_WORK.finditer(t))
        if any(not RIGHT_BEFORE.search(t[: m.start()]) for m in found):
            return False
        if SWITCH_CHANGED.search(t):
            return False
    return True


# 7. Nothing made up.

TICKET_KEY: Final = re.compile(r"\b[A-Za-z][A-Za-z0-9]{1,9}-\d+\b")
VERSION: Final = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)+)\b", re.IGNORECASE)


def _seen(token: str, given: Given) -> bool:
    """Whether the facts sent, or the person's own words, hold the token. A key or a version the
    person typed is theirs, quoted back."""
    held = f"{given.facts}\n{given.message}"
    pattern = rf"(?<![\w.]){re.escape(token)}(?!\w|\.\d)"
    return re.search(pattern, held, re.IGNORECASE) is not None


COUNT: Final = re.compile(
    r"(?<![\w.])(\d+)\s+(?:workflows?|tickets?|software|requests?|runs?|approvals?|things?|"
    r"items?|bugs?|people|approvers?|operators?)\b",
    re.IGNORECASE,
)


type ListName = Literal["watchlist", "workflows", "needs_you"]

A_LIST: Final = (
    r"(?P<list>(?:(?:the|your|our|this)\s+(?:team['’]s\s+)?)"
    r"(?:(?:software\s+)?watch\s*list|list\s+of\s+workflows|workflows?\s+(?:list|page)|workflows)"
    r"|needs\s+you)"
)
STILL: Final = r"(?:(?:already|also|still|now|currently|only)\s+)*"
SAYS_IT_HOLDS: Final = re.compile(
    rf"\b{A_LIST}\s+{STILL}(?:holds?|has|have|includes?|contains?|lists?|shows?|keeps?|tracks?|"
    r"watch(?:es)?|covers?|carries|is\s+(?:watching|tracking|holding|showing))\b",
    re.IGNORECASE,
)
"""A list said to hold what follows, as "Your Watchlist already holds Redis"."""
YOU_WATCH: Final = re.compile(
    rf"\b(?:you|we|your\s+team|the\s+team)\s+{STILL}(?:watch|track|follow|"
    r"are\s+(?:watching|tracking|following))\b",
    re.IGNORECASE,
)
"""The Watchlist said to hold what follows, in other words, as "You already watch Redis"."""
IS_ON: Final = re.compile(
    rf"\b(?:is|are|['’]s|['’]re)\s+{STILL}(?:on|in|among|listed\s+(?:on|in)|part\s+of|"
    rf"one\s+of)\s+{A_LIST}",
    re.IGNORECASE,
)
"""What comes before said to be on a list, as "Redis is on your Watchlist". A negation, as
"isn't on", says it is not, and claims nothing held."""
SUBJECT_START: Final = re.compile(
    r"[;:]|\b(?:but|so|while|whereas|because|although|though|however|then|yet|if|when|once)\b",
    re.IGNORECASE,
)
ITEM_BREAK: Final = re.compile(
    r"\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or|plus|as\s+well\s+as|along\s+with)\s+",
    re.IGNORECASE,
)
LEADING: Final = re.compile(
    r"^(?:(?:the|a|an|your|our|their|its|this|that|both|also|only|just|already|still|now|"
    r"currently|even|software|workflows?|called|named|one)\s+)+",
    re.IGNORECASE,
)
TOKEN: Final = re.compile(r"[A-Za-z0-9][\w.+#'’-]*")
NUMBER: Final = re.compile(r"v?\d[\d.]*", re.IGNORECASE)
NOT_A_NAME: Final = ENGLISH | words(
    "software workflow workflows watchlist list lists page pages ticket tickets version versions "
    "release releases newest latest current older team run runs ran check checks checked state "
    "states nothing none everything anything something everyone approval approvals request "
    "requests items things whatever less several many few most date behind ahead waiting stopped "
    "paused draft drafts people person once twice since till yet either neither such another two "
    "three four five six seven eight nine ten zero approve open add type tap pick"
)
"""Plain lowercase words that open a description or a new clause, never a name: "the software
your team runs", "no software yet", "so open the Watchlist". Written with a capital mid-sentence,
as "holds Go", the same word is a name."""
APP_WORDS: Final = words(
    "ai troubleshooter planner operator operators approver approvers rail card cards button chat "
    "guide needs watchlist workflow workflows home teams jira github confluence"
)
"""The app's own words, as "the AI troubleshooter explains why" or "an Approver says yes". They
are never a name a list holds, capitalised or not."""
ALWAYS_CAPITAL: Final = words(
    "i i'm i've i'll i'd monday tuesday wednesday thursday friday saturday sunday january "
    "february march april june july august september october november december"
)
"""Words written with a capital wherever they stand, so the capital says nothing about them."""
SUBJECT_WORDS: Final = words(
    "it its this that these those they them all each every everything anything something nothing "
    "none both either neither which what who whatever one some any many most few several another "
    "other such you we i your our their my"
)
"""What opens a sentence that says something is on a list without naming it, as "It is on your
Watchlist". At the start of a sentence a capital says nothing, so any other word is a name."""


class _Named(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str


class _Lists(BaseModel):
    """The lists in the facts as the prompt carried them, and nothing else of them."""

    model_config = ConfigDict(extra="ignore")
    watchlist: list[_Named] | None = None
    workflows: list[_Named] | None = None
    other_workflows: list[str] | None = None


def _held(facts: str) -> Mapping[ListName, tuple[str, ...]]:
    """The names each list holds in the facts. Needs you holds counts, never names. Facts that
    don't parse hold nothing, so no name can be said to be held."""
    try:
        lists = _Lists.model_validate_json(facts) if facts else _Lists()
    except ValidationError:
        lists = _Lists()
    flows = [w.name for w in lists.workflows or []] + list(lists.other_workflows or [])
    return {
        "watchlist": tuple(w.name for w in lists.watchlist or []),
        "workflows": tuple(flows),
        "needs_you": (),
    }


def _list_of(said: str) -> ListName:
    low = said.casefold()
    return "watchlist" if "watch" in low else "needs_you" if "needs" in low else "workflows"


def _name_like(token: str, opens: bool = False) -> bool:
    """Whether a word reads as a name. A number, or a word of the app or the calendar, never does.
    At the start of a sentence any word but a pronoun or a determiner does, so "Go is on your
    Watchlist" names Go. Elsewhere a capital makes a name of a plain word, as "holds Go", and a
    plain lowercase word opens a description or a new clause."""
    word = token.casefold().rstrip(".").replace("’", "'")
    if NUMBER.fullmatch(word) or word in APP_WORDS or word in ALWAYS_CAPITAL:
        return False
    if opens:
        return word not in SUBJECT_WORDS
    return word not in NOT_A_NAME or any(c.isupper() for c in token)


def _item_made_up(item: str, names: tuple[str, ...], opens: bool) -> bool:
    """Whether a thing a list is said to hold names something the list doesn't: a name that is
    none of the facts' names, exactly, case aside. A longer name that starts with a held one, as
    "LangGraph Studio", is another name. `opens` is true for the words that open the sentence."""
    said = item.strip(" \"'“”‘’([)]")
    rest = LEADING.sub("", said)
    opens = opens and rest == said
    first = TOKEN.match(rest)
    if first is None:
        return False
    for name in sorted(names, key=len, reverse=True):
        held = re.match(rf"{_spelled(name)}(?![\w-])", rest, re.IGNORECASE)
        if held is not None:
            longer = re.match(rf"\s+({TOKEN.pattern})", rest[held.end() :])
            return longer is not None and _name_like(longer.group(1))
    return _name_like(first.group(0), opens)


def _claims_held(sentence: str) -> list[tuple[ListName, str, bool]]:
    """Each list the sentence says holds something, the words for what it holds, and whether
    those words open the sentence."""
    found: list[tuple[ListName, str, bool]] = []
    for m in SAYS_IT_HOLDS.finditer(sentence):
        found.append((_list_of(m.group("list")), sentence[m.end() :], False))
    for m in YOU_WATCH.finditer(sentence):
        found.append(("watchlist", sentence[m.end() :], False))
    for m in IS_ON.finditer(sentence):
        start = max((b.end() for b in SUBJECT_START.finditer(sentence, 0, m.start())), default=0)
        found.append((_list_of(m.group("list")), sentence[start : m.start()], start == 0))
    return found


def holds_only_what_the_facts_hold(text: str, facts: str) -> bool:
    """Every name the text says a list holds is in that list in the facts (ADR 0049). The third
    check lets "holds" through, so without this a reply could say the Watchlist holds software it
    doesn't."""
    held = _held(facts)
    return not any(
        _item_made_up(item, held[name], opens and n == 0)
        for sentence in sentences(text)
        for name, words_held, opens in _claims_held(sentence)
        for n, item in enumerate(ITEM_BREAK.split(words_held))
    )


def _spelled(name: str) -> str:
    return r"\s+".join(re.escape(part) for part in name.split())


def about_of(names: Sequence[str], text: str, facts: str) -> list[ReplyAbout]:
    """The watched software and workflows a reply speaks of (ADR 0049): each name the model gave
    that a list in the facts holds, case aside, and that the text names, spelled as the facts
    spell it, in the model's order, at most `ABOUT_LIMIT`. The Portal draws each one's line."""
    held = _held(facts)
    kept: list[ReplyAbout] = []
    for given in names:
        for section in ("watchlist", "workflows"):
            name = next(
                (n for n in held[section] if n.casefold() == given.strip().casefold()), None
            )
            about = None if name is None else ReplyAbout(section=section, name=name)
            named = name is not None and re.search(
                rf"(?<![\w-]){_spelled(name)}(?![\w-])", text, re.I
            )
            if about is not None and named and about not in kept:
                kept.append(about)
                break
    return kept[:ABOUT_LIMIT]


def makes_nothing_up(reply: Shown, given: Given) -> bool:
    """A ticket key, a version number, or a count of the person's things in the text appears in
    the facts sent or the message, and every name a list is said to hold is in that list."""
    keys = TICKET_KEY.findall(reply.text)
    versions = [found.group(1) for found in VERSION.finditer(reply.text)]
    counts = COUNT.findall(reply.text)
    seen = all(_seen(token, given) for token in [*keys, *versions, *counts])
    return seen and holds_only_what_the_facts_hold(reply.text, given.facts)


CHECKS: Final[tuple[tuple[GuardCheck, Callable[[Shown, Given], bool]], ...]] = (
    ("shape", fits_its_form),
    ("plain_text", is_plain),
    ("claims_done", claims_nothing_done),
    ("claims_unbuilt", claims_only_what_is_built),
    ("offers_to_act", offers_nothing),
    ("approves_own_work", approves_no_own_work),
    ("made_up", makes_nothing_up),
)


def failed_check(reply: Shown, given: Given) -> GuardCheck | None:
    """The first check the reply fails, or None when it may be shown."""
    return next((name for name, passes in CHECKS if not passes(reply, given)), None)


# 8. Offers the person can use.

BY_ID: Final = {c.id: c for c in CAPABILITIES}


def offer_of(capability: str | None, given: Given) -> ReplyOffer | None:
    """The button for a can't: the request `OFFER_REQUESTS` holds for the capability, kept only
    when it is Ready, not the platform's own work, and the person sets up workflows. None means
    the button is Ask the team."""
    spec = BY_ID.get((capability or "").strip())
    if spec is None or spec.state != "ready" or spec.platform or not given.sets_up:
        return None
    request = OFFER_REQUESTS.get(spec.id)
    return None if request is None else ReplyOffer(capability=spec.id, request=request)


def guarded(reply: ReplyEnvelope, given: Given) -> FreeReplyAnswer | GuardCheck:
    """The reply the person sees, or the check it failed. The words are made into what is shown
    once, checked, and shown as they were checked. A can't with nothing close, whose button is
    Ask the team, also says what the app is for and what it can do, in the registry's words, and
    those are checked with the rest."""
    shown = shown_of(reply)
    offer = offer_of(shown.offer, given) if shown.form == "cant" else None
    if shown.form == "cant" and offer is None:
        shown = replace(shown, text=f"{shown.text} {nothing_close()}")
    failed = failed_check(shown, given)
    if failed is not None:
        return failed
    return FreeReplyAnswer(
        form=shown.form,
        text=shown.text,
        choices=list(shown.choices),
        offer=offer,
        looked_at=[s for s in given.sent if s in shown.looked_at],
    )
