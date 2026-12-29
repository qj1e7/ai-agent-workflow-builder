"""Interpret a release or reminder turn. Each reader consumes the phrases it can account for."""

import re
from dataclasses import dataclass

from agent_runtime.composed import KEY, project_word
from agent_runtime.contract import REPO_PATTERN, DiscoveryPlan
from agent_runtime.planner import plain
from agent_runtime.reminders import reminder_details, reminder_title


@dataclass
class Words:
    text: str

    def take(self, pattern: str) -> list[re.Match[str]]:
        rule = re.compile(rf"(?<!#)\b(?:{pattern})\b", re.I)
        found = list(rule.finditer(self.text))
        if found:
            self.text = " ".join(rule.sub(" ", self.text).split())
        return found


def _literal_fields(plan: DiscoveryPlan, words: Words, field: str | None) -> None:
    if plan.kind != "reminder":
        return
    for key, lead in (
        ("title", r"(?:call|name|title) (?:it|the ticket)|called|titled|named|title"),
        ("details", r"(?:ticket )?(?:details|description)(?: should be| is)?"),
    ):
        rule = re.compile(
            rf'\b(?:{lead})\s*:?\s+(?:"([^"]+)"|“([^”]+)”|'
            r"([^.!?;]+?)(?=[.!?;]|$|,? (?:and |then )?(?:ask|never|every|after approval|"
            r"without approval|send|post|details|description|create|notify|do not)\b))",
            re.I,
        )
        found = list(rule.finditer(words.text))
        if found:
            value = next(v for v in found[0].groups() if v).strip()
            words.text = rule.sub(" ", words.text)
        elif field == key and re.fullmatch(
            r"(?!.*\b(?:use|instead|approval|approver|teams|project|jira|never|ask|send|"
            r"remove|change|run|every|daily|manual|weekdays|at [0-9]|[0-9]+[ap]m)\b)"
            r"""[\w"'“”][\w"'“” ,’&()#/+!-]*\.?""",
            words.text,
            re.I,
        ):
            value = words.text.strip(' ."“”')
            words.text = ""
        else:
            continue
        plan.issues.pop(key, None)
        if key == "title":
            plan.title = reminder_title(value) if len(found) <= 1 else None
            if not plan.title:
                plan.issues[key] = "Give one short ticket title, up to 60 characters."
        else:
            plan.details = value if len(found) <= 1 and reminder_details(value) else None
            if not plan.details:
                plan.issues[key] = "Give one plain ticket description, up to 200 characters."


RELEASE = r"(?:releases?|versions?)"
WATCH = r"(?:watch|monitor|track|follow|check|scan|look out for|keep (?:track of|an eye on))"
_NAME = r"[a-z0-9][a-z0-9_.-]*(?:/[\w.-]+)?"
_FILTER = (
    r"(?:(?:only|just|skip|except|exclude|ignore|never) )?(?:major|minor|patch|stable|beta|alpha|"
    r"security|lts|critical|pre[ -]?release|release candidate)s?|version [0-9][\w.]*"
)
_NO_FILTER = (
    r"no filter|without (?:a |the )?filter|unfiltered|(?:remove|drop) (?:the |that )?"
    r"(?:major )?filter|(?:any|all) releases?"
)
_NOT_A_NAME = (
    rf"(?!(?:{WATCH}|{RELEASE}|all|any|latest|new|a|for|it|this|the|our|my|software|github|"
    r"me|us|you|instead|please|on|if|unless|before|after|demand|from|to|as|of|is|has|no|updates?|about|"
    r"every|daily|weekly|when|whenever|in|use|and|only|that|jira|teams|project|ticket|workflow)\b)"
)


def _source(plan: DiscoveryPlan, words: Words, field: str | None) -> None:
    if plan.kind != "release":
        return
    # An owner or repository may itself be named "security" or "patch".
    repositories = words.take(
        rf"(?:(?:the )?(?:new |latest )?{RELEASE} (?:for|of|from) )?"
        r"(?:(?:https?://)?github\.com/)?(?P<repo>[a-z0-9][a-z0-9-]*/[\w.-]+)"
        r"(?:/releases)?"
    )
    if words.take(_NO_FILTER) or (
        field == "filter"
        and re.fullmatch(
            r"(?:use |just |check )?(?:the )?latest (?:release|one)(?: instead)?[. !]*",
            words.text,
            re.I,
        )
    ):
        plan.issues.pop("filter", None)
    if filters := words.take(_FILTER):
        phrase = plain(", ".join(m[0] for m in filters), 150)
        plan.issues["filter"] = f"I can check the latest release. I can’t apply “{phrase}”."
    # A new release is the built-in condition. Keep extra conditions, including
    # “if no new release is found”, for clarification.
    words.take(rf"if (?:a )?new {RELEASE} (?:is found|is available|comes out)")
    names = words.take(
        rf"(?:{WATCH}|(?:change|switch) (?:the )?(?:source|repo|software) to|"
        rf"(?:repository|repo)) (?:for )?(?:only )?(?:the )?(?:new |latest )?"
        rf"(?:github )?{_NOT_A_NAME}(?P<after>{_NAME})|"
        rf"(?:the |a )?(?:new |latest |github )?{RELEASE} (?:for|from|of|on) "
        rf"{_NOT_A_NAME}(?P<of>{_NAME})|"
        rf"{_NOT_A_NAME}(?P<before>{_NAME}) (?:publishes |ships |has |for )?"
        rf"(?:a )?(?:new |latest )?{RELEASE}"
    )
    if (
        not names
        and not repositories
        and (
            field == "source"
            or re.fullmatch(
                r"(?i:use |switch to )(?!(?:[A-Z0-9]{2,10})\b)[A-Za-z][\w.-]* (?i:instead)[.!]?",
                words.text,
            )
        )
    ):
        names = words.take(
            rf"^(?:use |switch to )?{_NOT_A_NAME}({_NAME})(?: (?:instead|please))?(?=[.!]?$)"
        )
    values = {next(v for v in m.groups() if v).rstrip(".") for m in names}
    values.update(m["repo"].rstrip(".") for m in repositories)
    if values:
        if len(values) == 1 and all(
            len(name) <= 200 and ("/" not in name or re.fullmatch(REPO_PATTERN, name))
            for name in values
        ):
            plan.subject = values.pop()
            plan.issues.pop("source", None)
        else:
            plan.subject = None
            plan.issues["source"] = "Choose one software name or GitHub repository to check."
    words.take(
        rf"{WATCH}|(?:the )?(?:latest |new |github )?(?:releases?|versions?)|"
        r"published|comes out|is released|for me|"
        r"is available|there(?:'s| is) (?:a )?new|for (?:new )?updates?|for new|on github|"
        r"whenever|about new releases?"
    )


def _project(plan: DiscoveryPlan, words: Words, field: str | None) -> bool:
    short = field == "project" and re.fullmatch(
        rf"(?:use |in )?{KEY}(?: instead)?[.!]?", words.text, re.I
    )
    key = KEY if short else rf"(?-i:{KEY})"
    rule = (
        rf"\b(?:jira )?(?:project|board)(?: key)? (?P<named>{KEY})\b|"
        rf"\b(?:in|into|under|for|use) (?:the )?(?P<before>{key}) (?:jira )?(?:project|board)\b|"
        rf"(?:\b(?:in|into|under|for|use|choose|pick|to|or) |^|(?<=[,.;])\s*)(?P<key>{key})\b"
    )
    projects: set[str] = set()

    def keep_other_words(match: re.Match[str]) -> str:
        key = (match["named"] or match["before"] or match["key"]).upper()
        if not project_word(key) or key in {
            "SGT",
            "GMT",
            "UTC",
            "JIRA",
            "TEAMS",
            "TICKET",
            "BOTH",
            "ASK",
            "NONE",
            "APPROVAL",
            "MANUAL",
            "NEVER",
            "WITHOUT",
            "USE",
            "HELP",
        }:
            return match[0]
        projects.add(key)
        return " "

    words.text = re.sub(rule, keep_other_words, words.text, flags=re.I)
    if len(projects) > 1:
        plan.project = None
        plan.issues["project"] = "You named more than one project. Choose one for the ticket."
    elif projects:
        plan.project = projects.pop()
        plan.issues.pop("project", None)
        return True
    return False


_ASK = (
    r"(?:only )?(?:after|with|upon) (?:an? )?(?:approver(?:'s|’s)? )?(?:approval|approves?)|"
    r"(?:once|if|after|when) (?:(?:it is|it['’]s) approved|(?:someone|an approver) approves it|"
    r"approved)|(?:always )?(?:(?:ask|check with)(?: (?:an? |the )?"
    r"(?:approver|someone|me|us))?(?: for approval)?|"
    r"(?:require|needs?|get|request|wait for) (?:an? )?approval)"
    r"(?: first| beforehand)?(?: before (?:you |it )?"
    r"(?:(?:creat(?:e|es|ing)|open(?:ing)?|fil(?:e|ing)|rais(?:e|ing)|writing) "
    r")?(?:it|one|anything|(?=(?:a |the |each )?(?:jira )?tickets?)))?|"
    r"approval (?:first|required|before (?:each )?ticket)"
)
_DIRECT = (
    r"without (?:asking(?: for approval)?|approval)(?: first)?|"
    r"no (?:need to ask(?: anyone)?|approvals?(?: needed| required)?)|"
    r"(?:skip|drop|remove|omit) (?:the )?(?:ask an approver|approval)(?: step)?|"
    r"(?:do not|don['’]t|never) ask(?: for approval)?"
)
_TICKET = r"(?:(?:an?|the|any|new|one) )?(?:jira )?(?:reminder )?(?:tickets?|issues?)"
_NEG = (
    r"(?:(?:i )?(?:do not|don['’]t)(?: want(?: to)?)?|never|without|no(?: more)?|"
    r"avoid|stop|exclude)"
)
_POST = r"(?:(?:the |any )?(?:teams? )?(?:updates?|messages?|notifications?|posts?)|teams)"
_MESSAGE = r"(?:messages?|updates?|notifications?|alerts?|posts?)"
_NO_TEAMS = (
    rf"{_NEG} (?:(?:post|posting|notify|send|sending|use|using|message) )?"
    rf"(?:(?:an? |any )?(?:{_MESSAGE}|this|it|anything|anyone|anybody)(?: posted| sent)? )?"
    r"(?:(?:on|to|in|via|through) )?(?:an? |any )?(?:microsoft )?"
    rf"(?:teams|the team)(?: {_MESSAGE})?|{_NEG} {_MESSAGE}"
)


def plan_preference(plan: DiscoveryPlan, field: str | None, text: str) -> bool:
    """A restriction on posts or an explicit ticket step is local to this plan."""
    if re.fullmatch(_NO_TEAMS, text.rstrip(".!"), re.I):
        return True
    if plan.kind == "general" or plan.outcome not in ("ticket", "both"):
        return False
    if field == "approval" and re.fullmatch(_DIRECT, text.rstrip(".!"), re.I):
        return True
    return bool(re.fullmatch(r"(?:remove|skip|drop) the approval step[.!]?", text, re.I))


def _approval(plan: DiscoveryPlan, words: Words, field: str | None) -> bool:
    if field == "approval" and re.fullmatch(
        r"(?:yes|yep|no|nope)(?: please)?[.!]?", words.text, re.I
    ):
        plan.ask = words.text.lower().startswith("y")
        plan.issues.pop("approval", None)
        words.text = ""
        return True
    protected = words.take(
        r"(?:don['’]t|do not|never) (?:skip|remove|bypass) (?:the )?approval"
        r"(?: step)?|(?:do not|don['’]t|never) (?:create|open|file|raise) "
        rf"{_TICKET} (?:without|before|unless) (?:an? )?(?:approval|approved)"
    )
    direct = words.take(_DIRECT)
    asked = words.take(_ASK) or protected
    if direct and asked:
        plan.ask = None
        plan.issues["approval"] = "You asked both to wait for approval and to skip it."
    elif direct or asked:
        plan.ask = bool(asked)
        plan.issues.pop("approval", None)
    return bool(direct or asked)


def restrictions(plan: DiscoveryPlan, text: str) -> str:
    words = Words(text)
    if not re.search(
        r"\b(?:notice|approval|exception|only|except)\b", words.text, re.I
    ) and words.take(
        r"(?:allow|enable|permit) (?:all )?teams(?: (?:posts?|updates?|messages?))?"
        r"(?: now)?|teams (?:posts? )?(?:are |is )?(?:ok(?:ay)?|fine|allowed)"
    ):
        plan.no_teams = False
    if words.take(rf"(?:allow|enable|permit) (?:{_TICKET}|jira)"):
        plan.no_jira = False
    if words.take(rf"{_NEG} (?:use )?(?:jira (?:or|and) teams|teams (?:or|and) jira)"):
        plan.no_teams = plan.no_jira = True
    if words.take(_NO_TEAMS):
        plan.no_teams = True
    if words.take(
        rf"{_NEG} (?:(?:use|create|open|file|raise|make|create any) )?(?:{_TICKET}|jira)"
        r"(?! (?:without|before|unless) (?:an? )?(?:approval|approved))"
    ):
        plan.no_jira = True
    return words.text


def _sequence(plan: DiscoveryPlan, words: Words) -> None:
    if words.take(
        r"(?:even if|before|whether or not) (?:the )?(?:jira|ticket)(?: fails| succeeds)?|"
        r"before approval|on failure|even on failure"
    ):
        plan.after_ticket = False
        plan.issues["sequence"] = "The update can go out only after Jira creates the ticket."
    elif words.take(
        r"(?:only )?(?:after|once|when|only if) (?:the |a )?(?:jira (?:creates|makes) "
        r"(?:the |a )?ticket|jira succeeds|(?:jira )?ticket(?: (?:is |was |has been )?"
        r"(?:created|opened|filed|raised|made|succeeds))?|it succeeds|it exists)|on success"
    ) or re.search(r"\bthen (?:notify|post|tell|send)\b", words.text, re.I):
        plan.after_ticket = True
        plan.issues.pop("sequence", None)


def _outcome(plan: DiscoveryPlan, words: Words, field: str | None) -> None:
    _sequence(plan, words)
    remove_post = words.take(rf"(?:drop|remove|cancel|skip|leave out) (?:the )?{_POST}")
    remove_ticket = words.take(
        rf"(?:drop|remove|cancel|skip|leave out) (?:the )?(?:{_TICKET}|jira)"
    )
    if remove_post and plan.outcome in ("both", "notify"):
        plan.outcome = "ticket" if plan.outcome == "both" else None
    if remove_ticket and plan.outcome in ("both", "ticket"):
        plan.outcome = "notify" if plan.outcome == "both" else None
    named = re.search(
        r"(?<!\w)#[\w.-]+|(?<!['’])\b(?:the )?(?!(?:team|configured|our|usual|default|existing|"
        r"connected|teams)\b)[\w.-]+ channel\b",
        words.text,
        re.I,
    )
    if named:
        words.text = words.text.replace(named[0], " ")
        plan.team_channel = False
        plan.issues["channel"] = f"I can’t verify the Teams channel “{plain(named[0], 100)}”."
    configured = words.take(
        r"(?:(?:our|my|the) )?(?:team(?:'s|’s)?|default|configured|usual|connected|existing|our)"
        r"(?: configured)?(?: teams?)? channel(?: in teams)?"
    )
    if (
        field == "channel"
        and "channel" not in plan.issues
        and words.take(r"^(?:yes|yep)(?: please)?(?=[.!]?$)")
    ):
        plan.team_channel = True
    if configured and not named:
        plan.team_channel = True
        plan.issues.pop("channel", None)
    add = re.search(r"\b(?:also|add|as well|in addition|plus|too|and then)\b", words.text, re.I)
    replace = re.search(r"\b(?:instead|switch|replace|just|only)\b", words.text, re.I)
    either = re.search(r"\b(?:jira|tickets?|teams) or (?:jira|teams|tickets?)\b", words.text, re.I)
    both = words.take(r"(?:do )?both")
    tickets = words.take(
        rf"(?:(?:create|make|file|open|raise|draft|log|add|write) )?"
        rf"(?:{_TICKET}(?: for me| opened)?|jira|reminder)"
    )
    posts = words.take(
        r"(?:(?:send|post|publish|share) )?(?:an? |the )?(?:microsoft )?teams "
        r"(?:notifications?|messages?|updates?|posts?|alerts?)|"
        r"(?:(?:send|post|publish|share) (?:this |it )?)?(?:(?:a |an |the )?(?:release )?"
        r"(?:notifications?|messages?|updates?|posts?|alerts?) )?(?:(?:in|on|to|via) )?"
        r"(?:microsoft )?teams|(?:tell|notify|alert|inform|message|ping)(?: (?:the |my |our )?"
        r"(?:team|everyone|us|me))?|post(?: (?:an )?(?:updates?|messages?|notifications?))?"
    )
    post = bool(posts or named or configured)
    if either:
        plan.outcome = None
        plan.issues["outcome"] = "Choose the Jira ticket, the Teams update or both."
    elif both or (tickets and post):
        plan.outcome = "both"
    elif tickets or post:
        if (add or plan.after_ticket) and (
            (plan.outcome == "ticket" and post) or (plan.outcome == "notify" and tickets)
        ):
            plan.outcome = "both"
        elif plan.outcome != "both" or (replace and not (configured or named)):
            plan.outcome = "notify" if post else "ticket"
    if plan.outcome and (both or tickets or post or remove_post or remove_ticket):
        plan.issues.pop("outcome", None)
    if remove_ticket:
        plan.project = None
        plan.ask = None
        plan.issues.pop("project", None)
        plan.issues.pop("approval", None)
    if plan.outcome == "ticket" or remove_post:
        plan.team_channel = False
        plan.issues.pop("channel", None)
    if plan.outcome != "both":
        plan.after_ticket = False
        plan.issues.pop("sequence", None)
    if plan.kind == "reminder" and plan.outcome != "ticket":
        plan.issues["outcome"] = "This reminder needs a Jira ticket."


def choices(plan: DiscoveryPlan, text: str, field: str | None) -> str:
    words = Words(text)
    _literal_fields(plan, words, field)
    decided = _approval(plan, words, field)
    words.text = restrictions(plan, words.text)
    # Never let an unrecognised prohibition select the very action it might rule out.
    unresolved = words.take(
        rf"{_NEG}(?: (?!and\b|but\b)[\w'’-]+){{0,8}} (?:jira|tickets?|issues?|teams|notify|post)"
        r"|(?:skip|bypass) jira approvals?"
    )
    _source(plan, words, field)
    selected = _project(plan, words, field)
    before = plan.outcome
    _outcome(plan, words, field)
    if plan.outcome == "notify":
        if (decided and plan.ask) or selected:
            plan.issues["outcome"] = (
                "The Jira details need a ticket. A team update sends no ticket."
            )
        elif before != "notify":
            plan.ask = None
            plan.issues.pop("approval", None)
            plan.project = None
            plan.issues.pop("project", None)
    return " ".join([words.text, *(m[0] for m in unresolved)]).strip()
