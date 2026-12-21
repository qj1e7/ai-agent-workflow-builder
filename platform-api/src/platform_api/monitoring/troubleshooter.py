import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final, Literal, Protocol

from pydantic import Field

from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.our_block_stops import (
    OurBlockStop,
    read_our_block_stop,
    says_a_field_is_missing,
)
from platform_api.monitoring.source_stops import CAUSES, Delay, SourceStop, headline, read_stop
from platform_api.shared import (
    ASK_WHO_RUNS_IT,
    CANNOT_SEAL,
    DELETED_BEFORE_WORDS,
    DRAFT_CHANGED,
    FINISHED_WITHOUT_THE_CHANGE,
    GONE_FROM_N8N,
    JIRA_SITE_CHANGED,
    JIRA_SITE_CHANGED_UNASKED,
    NO_START_BLOCK,
    OLD_CANNOT_SEAL,
    OLD_VERSION_NOT_DEPLOYED,
    UNKNOWN_PUBLISHER_WORDS,
    VERSION_FAILED_CHECK,
    VERSION_NOT_DEPLOYED,
    WOULD_RUN_FOR_REAL,
    WRITE_STOP_ADVICE,
    WRITE_STOP_ADVICE_UNASKED,
    RunId,
    as_said_now,
)
from platform_api.shared import named as _named
from platform_api.wire import FailureReason, OwnError, WireModel

type SuggestedAction = Literal[
    "retry",
    "check_workflow_engine",
    "reload_workflow",
    "ask_maintainer",
    "start_again",
    "test_again",
    "change_it",
]


class Advice(WireModel):
    explanation: str
    likely_cause: str
    suggested_action: SuggestedAction
    suggestion: str


ADVICE: Mapping[FailureReason, Advice] = {
    "AgentError": Advice(
        explanation="An agent could not finish its work.",
        likely_cause="A service the agent reads from was unavailable or answered with an error.",
        suggested_action="retry",
        suggestion="Retry the run. If it fails again, check whether that service is up.",
    ),
    "WorkflowNodeError": Advice(
        explanation="A step in the workflow engine failed.",
        likely_cause="A workflow node could not reach the platform, or the workflow was "
        "changed in a way that breaks it.",
        suggested_action="retry",
        suggestion="Retry the run. If it fails on the same step, ask an Admin to contact "
        "whoever runs the platform.",
    ),
    "TimedOut": Advice(
        explanation="The run waited too long for the workflow engine and gave up.",
        likely_cause="The workflow engine was down or stuck, or it could not reach the platform.",
        suggested_action="retry",
        suggestion="Retry the run. If it times out again, check that the workflow engine "
        "is running.",
    ),
    "DispatchFailed": Advice(
        explanation="The platform could not hand the run to the workflow engine.",
        likely_cause="The workflow engine was unreachable for several minutes.",
        suggested_action="check_workflow_engine",
        suggestion="Check that the workflow engine is running and reachable, then retry the run.",
    ),
    "WriteUnconfirmed": Advice(
        explanation="Jira may already have created the ticket.",
        likely_cause="The platform couldn’t confirm the ticket with Jira.",
        suggested_action="retry",
        suggestion="Check the label in Jira. Continue only from this run.",
    ),
    "WriteFailed": Advice(
        explanation="The approved write action could not be completed.",
        likely_cause="The target system, such as Jira, rejected the write or was unavailable.",
        suggested_action="retry",
        suggestion="Retry the run. It carries on after the approval, so nobody has to "
        "approve again.",
    ),
    "SafetyDenied": Advice(
        explanation="The safety checker blocked the write action.",
        likely_cause="The approval no longer matches the proposal, or the action is not "
        "a registered connector operation.",
        suggested_action="ask_maintainer",
        suggestion=f"{WRITE_STOP_ADVICE} If this happens again, ask an Admin to contact "
        "whoever runs the platform.",
    ),
    "UnboundIntent": Advice(
        explanation="The agents proposed an action this workflow cannot carry out.",
        likely_cause="The template has no connector binding for that kind of action.",
        suggested_action="ask_maintainer",
        suggestion=f"{ASK_WHO_RUNS_IT} Once they fix the template, start a new run.",
    ),
    "OutOfOrderStep": Advice(
        explanation="The workflow called a step out of order, so the run stopped.",
        likely_cause="The workflow was edited in the workflow engine’s editor.",
        suggested_action="reload_workflow",
        suggestion=f"{ASK_WHO_RUNS_IT} Once they put the workflow right, start a new run. "
        "Retrying would run the same edited workflow.",
    ),
    "LiveCheck": Advice(
        explanation="The live check stopped this try before any step ran, so it read and "
        "changed nothing.",
        likely_cause="A system the workflow writes to no longer takes what the workflow sends, "
        "refused the key, or didn’t answer. The stop says which.",
        suggested_action="retry",
        suggestion="Fix what the stop names, or wait a few minutes if the system didn’t answer. "
        "Then retry the run. The live check asks again before anything runs.",
    ),
    "StoppedByUpdate": Advice(
        explanation="The platform was updated while this run was on the old shared workflow, "
        "which the update removed, so the run could not carry on.",
        likely_cause="The run started before the update.",
        suggested_action="start_again",
        suggestion="Start the workflow again. It runs on its own n8n workflow now.",
    ),
}


AGENTS_STOPPED = Advice(
    explanation="The agents couldn’t finish this step.",
    likely_cause="The run’s activity shows the error they stopped with.",
    suggested_action="ask_maintainer",
    suggestion="Ask an Admin to look at the error in the run’s activity. If nothing in Settings "
    "fixes it, they can contact whoever runs the platform. Then start a new run.",
)


LOOK_AT_THE_AGENT = (
    "Ask an Admin to look at what the agent did in the run’s activity, then start a new run."
)


# Agent error types whose meaning is certain. UpstreamRejected is not one: a watchlist check also
# gives it when it finds no plain version, which nothing refused.
RATE_LIMITED = Advice(
    explanation="An agent could not finish its work.",
    likely_cause="A service the agent reads from is limiting how often it can be asked.",
    suggested_action="retry",
    suggestion="Wait a few minutes, then retry the run. Retrying at once is likely to hit the "
    "same limit.",
)
RATE_LIMIT_WORDS = "limiting how often"


MODEL_REFUSED_STOP: Final = "ModelRefused"
"""The agent's error type when the AI model's provider refused the key or the account
(agent_runtime's card_runner.py)."""
MODEL_REFUSED = Advice(
    explanation="The AI model refused the call, so the agents couldn’t finish.",
    likely_cause="The AI model’s provider refused the key or the account, for example because "
    "its credit is used up. It refuses every call until someone fixes it there.",
    suggested_action="retry",
    suggestion="Ask an Admin to check Settings, AI model.",
)


KNOWN_AGENT_STOPS: Mapping[str, Advice] = {
    "ModelNeeded": Advice(
        explanation="No AI model is connected, so the agents couldn’t start.",
        likely_cause="Agents need an AI model, and none is connected in Settings.",
        suggested_action="ask_maintainer",
        suggestion="Ask an Admin to connect an AI model in Settings, then start a new run.",
    ),
    "JiraNotConnected": Advice(
        explanation="Jira is not connected, so an agent couldn’t read it.",
        likely_cause="An agent needs Jira, and none is connected in Settings.",
        suggested_action="ask_maintainer",
        suggestion="Ask an Admin to connect Jira in Settings, then start a new run.",
    ),
    "JiraRefused": Advice(
        explanation="Jira refused an agent’s request, so it couldn’t read Jira.",
        likely_cause="The Jira connection in Settings may be wrong, or it may lack the right "
        "to read that project. Trying again is refused the same way.",
        suggested_action="ask_maintainer",
        suggestion="Ask an Admin to check the Jira connection in Settings, then start a new run.",
    ),
    "AgentTooSlow": Advice(
        explanation="An agent ran out of time before it finished.",
        likely_cause="An agent’s task has a time limit, and this one went over it.",
        suggested_action="ask_maintainer",
        suggestion=LOOK_AT_THE_AGENT,
    ),
    "AgentTooLong": Advice(
        explanation="An agent used all its steps without finishing.",
        likely_cause="An agent’s task has a limit on its steps, and this one reached it.",
        suggested_action="ask_maintainer",
        suggestion=LOOK_AT_THE_AGENT,
    ),
}


WRITE_REFUSED = Advice(
    explanation="The approved write was refused.",
    likely_cause="Either Jira refused the write and made nothing, or the platform found a "
    "ticket it can’t prove it made. The failure text says which one happened.",
    suggested_action="ask_maintainer",
    suggestion=f"Read the failure text. {WRITE_STOP_ADVICE} If Jira refused the write, ask an "
    "Admin to check the Jira connection in Settings, or the project in Jira.",
)


SITE_CHANGED = Advice(
    explanation=JIRA_SITE_CHANGED,
    likely_cause="The platform now uses another Jira than the one the Approvers approved, so "
    "the safety checker stopped the write.",
    suggested_action="ask_maintainer",
    suggestion=f"{WRITE_STOP_ADVICE} Ask an Admin to check the Jira connection in Settings, so a "
    "new run "
    "proposes the ticket for the Jira the team means to use.",
)


NOBODY_ASKED: Final[Sequence[tuple[Advice, Mapping[str, str]]]] = (
    (
        ADVICE["WriteFailed"],
        {
            "explanation": "The write action could not be completed.",
            "suggestion": "Retry the run. It carries on after the Ask an Approver step, so "
            "nobody is asked.",
        },
    ),
    (
        ADVICE["SafetyDenied"],
        {
            "likely_cause": "The changes are no longer the ones the platform counted, or the "
            "action is not a registered connector operation.",
            "suggestion": f"{WRITE_STOP_ADVICE_UNASKED} If this happens again, ask an Admin "
            "to contact whoever runs the platform.",
        },
    ),
    (WRITE_REFUSED, {"explanation": "The write was refused."}),
    (
        SITE_CHANGED,
        {
            "explanation": JIRA_SITE_CHANGED_UNASKED,
            "likely_cause": "The platform now uses another Jira than the one the run proposed "
            "the ticket for, so the safety checker stopped the write.",
        },
    ),
)
"""The advice that names an approval, with what it says instead for a run at or under its Ask an
Approver step's number, which nobody was asked about (ADR 0070, section 5)."""


NOTHING_READ_OR_WRITTEN = "Nothing was read or written."
NOTHING_WRITTEN = "Nothing was written."

_NOT_LIVE = Advice(
    explanation="This version isn’t live, so the run stopped.",
    likely_cause="Only a version put live by Deploy to live can run. A version changed in n8n, "
    "or whose system moved, isn’t live either.",
    suggested_action="ask_maintainer",
    suggestion="Deploy it again, or change it with Open in n8n. If neither works, report "
    "it to support.",
)

_NOT_SET_UP = Advice(
    explanation="The run stopped before it asked for approval, because the platform isn’t fully "
    "set up.",
    likely_cause="It has no settings key, which keeps an approval request safe. Nobody can add one "
    "in the app.",
    suggested_action="ask_maintainer",
    suggestion=f"{NOTHING_WRITTEN} {ASK_WHO_RUNS_IT} Then start a new run.",
)

SAFETY_STOPS: Mapping[str, Advice] = {
    VERSION_FAILED_CHECK: Advice(
        explanation="The run stopped as it started, because this version of the workflow hasn’t "
        "passed the safety check.",
        likely_cause="The safety checker found a problem in this version, or hasn’t checked it "
        "yet. No run of it goes on until it passes.",
        suggested_action="ask_maintainer",
        suggestion=f"{NOTHING_READ_OR_WRITTEN} Change this version with Open in n8n, then "
        "start a new run once it passes the check. If that can’t be done, report it to support.",
    ),
    VERSION_NOT_DEPLOYED: _NOT_LIVE,
    OLD_VERSION_NOT_DEPLOYED: _NOT_LIVE,
    UNKNOWN_PUBLISHER_WORDS: Advice(
        explanation="The run stopped as it started, because the platform can’t tell who "
        "published this version of the workflow.",
        likely_cause="It was published in n8n by an account the platform can’t match to anyone "
        "on the People list. No run of it goes on.",
        suggested_action="ask_maintainer",
        suggestion=f"{NOTHING_READ_OR_WRITTEN} Put back the approved version, or change it "
        "with Open in n8n, then run it again. If neither works, report it to support.",
    ),
    DELETED_BEFORE_WORDS: Advice(
        explanation="The run stopped before it asked for approval, because the workflow was "
        "deleted.",
        likely_cause="Someone deleted the workflow while this run was going.",
        suggested_action="ask_maintainer",
        suggestion=f"{NOTHING_WRITTEN} A deleted workflow runs no more, so nothing else is "
        "needed unless it was deleted by mistake.",
    ),
    CANNOT_SEAL: _NOT_SET_UP,
    OLD_CANNOT_SEAL: _NOT_SET_UP,
}
"""The safety checker's stops before any write, by the words the run stopped with. Each says
what stopped the run, so none is taken for a blocked write."""


STOPPED_WHILE_WRITING = Advice(
    explanation=ADVICE["StoppedByUpdate"].explanation,
    likely_cause="The run started before the update and was making its changes.",
    suggested_action="ask_maintainer",
    suggestion=WRITE_STOP_ADVICE,
)


MISSING_START = Advice(
    explanation="The workflow has no Start from the Portal block, so the Portal couldn’t start it.",
    likely_cause="It was made or changed in n8n without that block.",
    suggested_action="ask_maintainer",
    suggestion="Add Start from the Portal with Open in n8n, then run it again. If you "
    "can’t, report it to support.",
)


TEST_RUN_STOPS: Final[Mapping[str, Advice]] = {
    DRAFT_CHANGED: Advice(
        explanation="The check didn’t start, because the workflow changed in n8n after the "
        "platform checked it.",
        likely_cause="Someone saved it in n8n between the check and the start. A check runs "
        "only what the platform checked, so a retry would stop the same way.",
        suggested_action="test_again",
        suggestion=f"{NOTHING_READ_OR_WRITTEN} Do a check again, so the platform checks the "
        "workflow as n8n holds it now.",
    ),
    WOULD_RUN_FOR_REAL: Advice(
        explanation="The check didn’t start, because a block in it would run for real.",
        likely_cause="A check uses the pinned output of each block that could change or send "
        "data. This block has none, which only an edit in n8n leaves.",
        suggested_action="change_it",
        suggestion=f"{NOTHING_READ_OR_WRITTEN} Change it with Open in n8n. The platform "
        "pins each such block when it checks the change.",
    ),
    GONE_FROM_N8N: Advice(
        explanation="The check didn’t start, because n8n no longer has the workflow.",
        likely_cause="It was deleted in n8n.",
        suggested_action="ask_maintainer",
        suggestion=f"{NOTHING_READ_OR_WRITTEN} This workflow is gone from n8n, so it can’t run. "
        "Its runs and versions are kept. If that was a mistake, report it to support.",
    ),
}
"""Why a test run's start was refused, by the words it was refused with. Each would be refused
the same way again, so none is offered a retry, and none is blamed on the workflow engine."""


CHANGE_NOT_MADE = "The approved change wasn’t made."
CHANGE_NOT_MADE_UNASKED = "The change wasn’t made."
ENDED_WITHOUT_THE_CHANGE = Advice(
    explanation=FINISHED_WITHOUT_THE_CHANGE,
    likely_cause="No step after the Ask an Approver step made the change, as when its Yes exit "
    "leads nowhere, so the run waited for a change that never came.",
    suggested_action="change_it",
    suggestion="Change it with Open in n8n, so the Yes exit leads to the step that makes "
    "the change. Then start a new run.",
)
"""A run that waited for its approved change after n8n finished its execution. A retry can't run
an execution n8n finished, and the cause is known, so nothing is guessed."""


def inside_the_workflow(failure: RunFailedData) -> bool:
    """Whether the stop's cause can be in the workflow itself (ADR 0055, section 1): a block that
    n8n says stopped on its own error, in its code or one of its settings, and not on a source it
    read. Whether a retry may go doesn't matter. It is an allow-list, so any other stop gets no
    fix: a key, n8n, the platform's own code, a write that failed, a timeout, an outage."""
    return (
        failure.reason == "WorkflowNodeError"
        and failure.own_error is not None
        and _source_stop(failure) is None
    )


def explain(reason: FailureReason) -> Advice:
    return ADVICE[reason]


def _source_stop(failure: RunFailedData) -> SourceStop | None:
    """The source stop a block's failure names. A place its source doesn't have fails the run as
    one that can't be retried, and an older run failed it as one that can, so it is read
    whatever `retryable` says. Any other source stop is one only while the run can be retried."""
    if failure.reason != "WorkflowNodeError":
        return None
    stop = read_stop(failure.message)
    if stop is None or (stop.delay != "not_found" and not failure.retryable):
        return None
    return stop


def source_advice(stop: SourceStop) -> Advice:
    """What a block that got no usable answer from its source tells, from the stop's own facts. A
    place the source doesn't have is the same on a retry, so the advice is to check the name."""
    source = stop.source or "the source"
    if stop.delay == "not_found":
        return Advice(
            explanation=headline(stop),
            likely_cause=CAUSES[stop.delay],
            suggested_action="ask_maintainer",
            suggestion=f"Check that the workflow names the right one and that it still exists on "
            f"{source}, then start a new run.",
        )
    reader = "the platform" if stop.delay == "outage" else "n8n"
    return Advice(
        explanation=headline(stop),
        likely_cause=CAUSES[stop.delay],
        suggested_action="retry",
        suggestion="Retry the run in a few minutes. If it stops here again, check that "
        f"{source} is up and that {reader} can reach it.",
    )


type NextStep = Literal["report", "test_again", "change", "wait", "none"]
"""The one step a stop that can't be retried offers instead: Report to support, Do a test run
again, Change it, wait while n8n still runs the run, or none once a later run finished."""


@dataclass(frozen=True)
class CanRetry:
    """The platform's check lets a retry go now. `starts_again`: the run starts again from its
    first step. Else it carries on at the step that stopped."""

    starts_again: bool
    ran: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which ran before the run stopped.
    None when nobody can tell."""
    runs_again: tuple[str, ...] | None = ()
    """Those a retry runs again that could change or send something: those of them the version
    it runs still has, and a Tell that would post again. None when nobody can tell which."""
    at_our_write: bool = False
    """It carries on at the platform's write, which finds a ticket an earlier try made instead of
    making a second one."""
    earlier: tuple[str, ...] | None = ()
    """Those of `ran` an earlier try of the run ran and the one n8n's retry carries on didn't, so
    the retry may run them again. None when nobody can tell what an earlier try ran."""


@dataclass(frozen=True)
class CannotRetry:
    """The platform's check refuses a retry now, in its own words, with the step to take
    instead."""

    why: str
    next: NextStep = "report"
    ran: tuple[str, ...] | None = ()
    """n8n's own blocks that could change or send something, which ran before the run stopped,
    whether or not a retry is allowed. None when nobody can tell."""


type RetryCheck = CanRetry | CannotRetry


class RetryChecks(Protocol):
    async def check_retry(self, run_id: RunId) -> RetryCheck | None:
        """The one answer to whether the stopped run can be retried now, which the press acts on.
        None for a run that hasn't stopped."""
        ...


NEXT_ACTIONS: Final[Mapping[NextStep, SuggestedAction]] = {
    "report": "ask_maintainer",
    "test_again": "test_again",
    "change": "change_it",
    "wait": "check_workflow_engine",
}


def explain_failure(failure: RunFailedData, check: RetryCheck | None = None) -> Advice:
    """The advice for the stop. When the platform's check refuses a retry the stop itself
    allows, what to do is the check's."""
    advice = _advice_for(failure)
    check = _as_asked(failure, check)
    if isinstance(check, CannotRetry) and failure.retryable:
        return advice.model_copy(
            update={"suggested_action": NEXT_ACTIONS[check.next], "suggestion": check.why}
        )
    return advice


def _as_asked(failure: RunFailedData, check: RetryCheck | None) -> RetryCheck | None:
    """The check, whose own words name no approval for a run nobody was asked about."""
    if failure.nobody_asked and isinstance(check, CannotRetry):
        return replace(check, why=_unasked(check.why))
    return check


def alone(failure: RunFailedData) -> RetryCheck:
    """What the stop says by itself, for a run no check goes beyond: a run of the shared run
    workflow, whose retry runs its leg again on the platform."""
    if failure.retryable:
        acting = failure.stage == "acting"
        return CanRetry(starts_again=not acting, at_our_write=acting)
    return CannotRetry(explain_failure(failure).suggestion, next_step(failure))


def _advice_for(failure: RunFailedData) -> Advice:
    advice = _advice_for_the_stop(failure)
    if not failure.nobody_asked:
        return advice
    instead = {"suggestion": _unasked(advice.suggestion)}
    for usual, words in NOBODY_ASKED:
        if usual is advice:
            instead |= words
    return advice.model_copy(update=instead)


def _unasked(words: str) -> str:
    return words.replace(WRITE_STOP_ADVICE, WRITE_STOP_ADVICE_UNASKED)


def _advice_for_the_stop(failure: RunFailedData) -> Advice:
    said = as_said_now(failure.message)
    if said == FINISHED_WITHOUT_THE_CHANGE and not failure.retryable:
        return ENDED_WITHOUT_THE_CHANGE
    stop = _source_stop(failure)
    if stop is not None:
        return source_advice(stop)
    if failure.reason == "AgentError" and said.partition(": ")[0] == MODEL_REFUSED_STOP:
        return MODEL_REFUSED
    if failure.reason == "AgentError" and not failure.retryable:
        # The work leg's failure message starts with the agent's error type, as "ModelNeeded: ...".
        return KNOWN_AGENT_STOPS.get(said.partition(": ")[0], AGENTS_STOPPED)
    if failure.reason == "AgentError" and failure.retryable and RATE_LIMIT_WORDS in said:
        return RATE_LIMITED
    if failure.reason == "WriteFailed" and not failure.retryable:
        return WRITE_REFUSED
    if failure.reason == "SafetyDenied" and said in (JIRA_SITE_CHANGED, JIRA_SITE_CHANGED_UNASKED):
        return SITE_CHANGED
    if failure.reason == "SafetyDenied" and said in SAFETY_STOPS:
        return SAFETY_STOPS[said]
    if failure.reason == "StoppedByUpdate" and failure.stage == "acting":
        return STOPPED_WHILE_WRITING
    if failure.reason == "DispatchFailed" and not failure.retryable:
        if NO_START_BLOCK in said:
            return MISSING_START
        for words, advice in TEST_RUN_STOPS.items():
            if words in said:
                return advice
    ours = _our_block_stop(failure)
    if ours is not None and says_a_field_is_missing(ours):
        return _field_missing(ours)
    if ours is not None:
        return _ours_stopped(ours) if failure.retryable else _read_refused(ours)
    if failure.reason == "WorkflowNodeError" and failure.block is not None:
        return _block_stopped(failure.block, failure.own_error)
    return ADVICE[failure.reason]


OWN_ERRORS: Final[Mapping[OwnError, str]] = {
    "code": "the block’s own code",
    "setting": "one of the block’s settings",
}


def _our_block_stop(failure: RunFailedData) -> OurBlockStop | None:
    if failure.reason != "WorkflowNodeError":
        return None
    return read_our_block_stop(failure.message, failure.block)


def _ours_stopped(stop: OurBlockStop) -> Advice:
    """One of our blocks stopped in our platform's words, which name the cause and often what to
    do, ahead of the usual advice for a block's stop."""
    usual = ADVICE["WorkflowNodeError"]
    return usual.model_copy(
        update={
            "explanation": stop.headline,
            "likely_cause": "The platform reported this itself.",
            "suggestion": f"{stop.rest} {usual.suggestion}".lstrip(),
        }
    )


def _field_missing(stop: OurBlockStop) -> Advice:
    """A step that named a field its data didn't have. n8n would go on with nothing in its place,
    so the platform stopped the run. A retry holds the same data."""
    return Advice(
        explanation=stop.headline,
        likely_cause="The step has the field’s name wrong, or the source changed its data.",
        suggested_action="change_it",
        suggestion="Change the step to name the right field, or to say what to use when the "
        "field isn’t there. Then start a new run.",
    )


CHECK_THE_KEY: Final = re.compile(r"Check \w+’s key on Settings, Systems\.")
"""What a refusal of the key itself says to do, as `system_github.REFUSED` does."""


def _read_refused(stop: OurBlockStop) -> Advice:
    """One of our blocks whose read our platform refused, as when its source refused the query
    (`block_failure`). A retry asks the same and is refused again, so the read must change, or
    the key, when the refusal itself says to check it on Settings."""
    return Advice(
        explanation=stop.headline,
        likely_cause="A retry would be refused the same way.",
        suggested_action="change_it",
        suggestion=stop.rest
        if CHECK_THE_KEY.fullmatch(stop.rest)
        else "Change the query or setting with Open in n8n.",
    )


def _block_failed(block: str | None) -> str:
    """The headline of a stop at a block n8n names (W16h B2)."""
    return f"“{block}” failed."


def _block_stopped(block: str, own: OwnError | None) -> Advice:
    """A block's stop, with the block n8n stopped at and, when n8n says it stopped on its own
    error, where that error is. Any other stop's words are n8n's, in the failure text."""
    where = f"n8n stopped the run at {_named([block])}"
    cause = (
        f"{where}. The failure text says what n8n reported."
        if own is None
        else f"{where}, on an error in {OWN_ERRORS[own]}."
    )
    return ADVICE["WorkflowNodeError"].model_copy(
        update={"explanation": _block_failed(block), "likely_cause": cause}
    )


type CauseSystem = Literal[
    "github",
    "gitlab",
    "bitbucket",
    "jira",
    "confluence",
    "teams",
    "slack",
    "entra",
    "azure",
    "aws",
    "docker",
    "pypi",
    "npm",
    "servicenow",
    "outlook",
    "zendesk",
    "gmail",
]
type FailureKind = Literal[
    "not_found",
    "refused",
    "no_answer",
    "wrong_value",
    "changed_field",
    "permission",
    "limit",
    "unknown",
]

SYSTEM_NAMES: Final[Mapping[CauseSystem, str]] = {
    "github": "GitHub",
    "gitlab": "GitLab",
    "bitbucket": "Bitbucket",
    "jira": "Jira",
    "confluence": "Confluence",
    "teams": "Teams",
    "slack": "Slack",
    "entra": "Entra",
    "azure": "Azure",
    "aws": "AWS",
    "docker": "Docker",
    "pypi": "PyPI",
    "npm": "npm",
    "servicenow": "ServiceNow",
    "outlook": "Outlook",
    "zendesk": "Zendesk",
    "gmail": "Gmail",
}
CAUSE_WORDS: Final[Mapping[FailureKind, tuple[str, str]]] = {
    "not_found": ("{who} can’t find {detail}", "{who} can’t find what was asked for"),
    "refused": ("{who} refuses the request for {detail}", "{who} refuses the request"),
    "no_answer": ("{who} doesn’t answer the request for {detail}", "{who} doesn’t answer"),
    "wrong_value": (
        "{who} sends a value for {detail} that {block} can’t use",
        "{who} sends a value {block} can’t use",
    ),
    "changed_field": (
        "the answer from {who} is missing the field {detail}",
        "the answer from {who} is missing a field",
    ),
    "permission": (
        "{who} doesn’t give {block} access to {detail}",
        "{who} doesn’t give {block} access",
    ),
    "limit": (
        "{who} is limiting requests for {detail}",
        "{who} is limiting how often it can be asked",
    ),
}
"""Why the failed part stopped, for each kind of failure but unknown, with a detail and without.
The cause only says what the run met, and the rule table beside it says what to do."""

SOURCE_KINDS: Final[Mapping[Delay, FailureKind]] = {
    "no_answer": "no_answer",
    "cut_off": "no_answer",
    "outage": "no_answer",
    "unreachable": "no_answer",
    "refused": "refused",
    "not_found": "not_found",
}
"""The one kind each of ADR 0056's source stops shows."""


def stop_kind(kind: FailureKind, message: str) -> FailureKind:
    """The model's kind, held to a source stop's own facts (ADR 0056). When the stop's words say
    how the source failed, a kind they don't show is shown as unknown."""
    stop = read_stop(message)
    if stop is None or kind == SOURCE_KINDS[stop.delay]:
        return kind
    return "unknown"


def cause_words(
    failed_part: Sequence[str],
    system: CauseSystem | None,
    kind: FailureKind,
    detail: str | None,
) -> str:
    """The cause people see, in one sentence code writes from the model's checked fields. No
    words of the model's are in it: a block's name and the detail are copied from the run."""
    *before, last = failed_part
    names = f"{', '.join(before)} and {last}" if before else last
    blocks = f"The {names} block{'s' if before else ''} stopped"
    if kind == "unknown":
        source = f" from {SYSTEM_NAMES[system]}" if system else ""
        about = f" about {detail}" if detail else ""
        return f"{blocks} on an error{source}{about}."
    with_detail, without = CAUSE_WORDS[kind]
    why = (with_detail if detail else without).format(
        who=SYSTEM_NAMES[system] if system else "a service",
        detail=detail,
        block="the blocks" if before else "the block",
    )
    return f"{blocks} because {why}."


class FoundCause(WireModel):
    """The AI model's cause and failed part (ADR 0055, section 10). The model only picked fields
    from the run's facts, code checked each one, and code wrote the cause from them, so no words
    of the model's are shown. Each block is in the version that ran and is where the run stopped.
    The rule table's answer stays beside it, unchanged."""

    cause: str = Field(
        description="Why the run stopped, in one sentence code wrote from the model's checked "
        "picks: the failed part, the system, the kind of failure and one name from the run."
    )
    failed_part: list[str] = Field(
        min_length=1, description="The blocks the cause is in, each one where the run stopped."
    )


@dataclass(frozen=True)
class AskedCause:
    """One stop, for the model to name its cause."""

    run_id: RunId
    seq: int
    """The run_failed event's sequence number, so a later stop of the same run is a new one."""
    failure: RunFailedData
    events: Sequence[str]
    """The run's activity, each event's plain summary, oldest first."""
    seconds: float
    """How long the finder has before the rule table answers alone."""


class CauseFinder(Protocol):
    """The troubleshooter's model version. None whenever it has no checked answer, and the rule
    table answers alone."""

    async def find(self, asked: AskedCause) -> FoundCause | None: ...


def asks_the_model(failure: RunFailedData) -> bool:
    """Whether the rule table knows no cause for this stop, so the model may name one: an agent's
    stop of a kind the table doesn't know, or a block that failed in n8n. Every other stop keeps
    the cause the table knows."""
    advice = explain_failure(failure)
    block_stop = failure.reason == "WorkflowNodeError" and advice.explanation in (
        ADVICE["WorkflowNodeError"].explanation,
        _block_failed(failure.block),
    )
    return advice is AGENTS_STOPPED or block_stop


class RetryAnswer(WireModel):
    possible: bool
    asks_again: bool
    """True only when a retry runs the work again, so any write waits for a new yes. A retry at
    the write step carries on from the approved write."""


class Answers(WireModel):
    what_happened: str
    """One sentence. The advice's likely cause and the failure text are the details behind it."""
    what_affected: str
    safe_to_retry: str
    retry: RetryAnswer
    next: Literal["retry", "report", "test_again", "change", "wait", "none"]
    """The one next step the page offers: Retry, Report to support, Do a test run again for a
    test run whose start would be refused again, Change it for one whose block needs a change,
    wait while n8n still runs the run, which the page reads again for, or none once a later run
    finished."""


# The log holds a write's done event only once the whole write step succeeds, and Jira can make a
# ticket and lose its answer, so at the write step nobody can say from the log what was written.
MAYBE_WRITTEN = "The approved write may or may not have reached Jira."
MAYBE_WRITTEN_UNASKED = "The write may or may not have reached Jira."
CANT_TELL_WHAT_RAN = "The platform can’t tell which steps ran before the run stopped."
MAY_RUN_AGAIN = "A step that changes or sends something may run again."


def _wait_first(advice: Advice) -> str:
    if advice is RATE_LIMITED:
        return "Wait a few minutes first. Retrying at once is likely to hit the same limit. "
    if advice is MODEL_REFUSED:
        return "Wait until the AI model works again. A retry before then is refused the same way. "
    if advice.suggested_action == "check_workflow_engine":
        return "Check that the workflow engine is running first. "
    return ""


def waits_first(failure: RunFailedData) -> bool:
    """A retry made at once is likely to stop the same way, so the advice says what to wait for."""
    return _wait_first(explain_failure(failure)) != ""


def _what_affected(failure: RunFailedData, check: RetryCheck) -> str:
    if _advice_for_the_stop(failure) is ENDED_WITHOUT_THE_CHANGE:
        return CHANGE_NOT_MADE_UNASKED if failure.nobody_asked else CHANGE_NOT_MADE
    ours = _our_block_stop(failure)
    if ours is not None and says_a_field_is_missing(ours):
        # The stop itself says which blocks ran that could change or send something.
        return ours.rest or NOTHING_WRITTEN
    ran = check.ran
    if ran is None:
        said = CANT_TELL_WHAT_RAN
    else:
        # n8n's own block the run stopped at ran in part, so it may have changed or sent something.
        stopped = failure.block if failure.block in ran else None
        before = [block for block in ran if block != stopped]
        parts = [f"{_named(before)} ran before the run stopped."] if before else []
        if stopped is not None:
            parts.append(
                f"The run stopped at {_named([stopped])}, which may have done part of its work "
                "first."
            )
        said = " ".join(parts)
    if failure.stage == "acting":
        maybe = MAYBE_WRITTEN_UNASKED if failure.nobody_asked else MAYBE_WRITTEN
        return f"{maybe} {said}".rstrip()
    return said or NOTHING_WRITTEN


def _safe_to_retry(failure: RunFailedData, check: RetryCheck) -> str:
    """The answer to "Safe to retry?". It starts with Yes, No or Check first, then says why."""
    match check:
        case CannotRetry(why=why) if failure.retryable:
            return f"No. {why}"
        case CannotRetry():
            advice = explain_failure(failure)
            return f"No. This kind of stop can’t be retried. {advice.suggestion}"
        case CanRetry(starts_again=True, runs_again=None):
            return (
                "Check first. A retry starts again from the first step, and the platform can’t "
                f"tell which steps ran before the run stopped. {MAY_RUN_AGAIN}"
            )
        case CanRetry(starts_again=True, runs_again=again) if again:
            runs = "runs" if len(again) == 1 else "run"
            return (
                f"Check first. A retry starts again from the first step, so {_named(again)} "
                f"{runs} again."
            )
        case CanRetry(starts_again=True, ran=ran) if ran:
            they = "it doesn’t" if len(ran) == 1 else "they don’t"
            return (
                "Yes. A retry starts again from the first step of the version in use, which no "
                f"longer has {_named(ran)}, so {they} run again."
            )
        case CanRetry(starts_again=False, earlier=None):
            return (
                "Check first. The platform can’t tell which steps an earlier try of this run ran. "
                f"{MAY_RUN_AGAIN}"
            )
        case CanRetry(starts_again=False, earlier=earlier) if earlier:
            alone = _safe_to_retry(failure, replace(check, earlier=()))
            first = alone if alone.startswith("Check first.") else "Check first."
            them = "it" if len(earlier) == 1 else "them"
            return (
                f"{first} {_named(earlier)} ran in an earlier try of this run, and a retry may "
                f"run {them} again."
            )
        case CanRetry(runs_again=None, ran=ran) if ran:
            return (
                "Check first. n8n doesn’t say which step a retry carries on at, so "
                f"{_named(ran)} may run again."
            )
        case CanRetry(runs_again=None):
            return (
                "Check first. n8n doesn’t say which step a retry carries on at, and the platform "
                f"can’t tell which steps ran before the run stopped. {MAY_RUN_AGAIN}"
            )
        case CanRetry(runs_again=again) if again:
            return (
                f"Check first. A retry carries on at {_named(again)}, so it runs again, and it "
                "may have done its part before the run stopped."
            )
        case CanRetry() if failure.reason == "WriteUnconfirmed":
            return (
                "Check first. Wait 25 seconds, then use Check Jira to look for the ticket "
                "without making changes. The platform will continue only if it can verify "
                "the ticket. Stay on this run. If the ticket stays unconfirmed, contact support."
            )
        case CanRetry(at_our_write=True) if failure.nobody_asked:
            return (
                "Yes. A retry checks the step’s count again, so nobody is asked. "
                "It checks for an unconfirmed ticket before continuing."
            )
        case CanRetry(at_our_write=True):
            return (
                "Yes. A retry checks the approval, so nobody has to approve again. "
                "It checks for an unconfirmed ticket before continuing."
            )
        case CanRetry() if failure.stage == "acting" and failure.nobody_asked:
            return (
                "Yes. A retry carries on from the step that stopped, after the Ask an Approver "
                "step, so nobody is asked."
            )
        case CanRetry() if failure.stage == "acting":
            return (
                "Yes. A retry carries on from the step that stopped, after the approval, so "
                "nobody has to approve again."
            )
        case CanRetry(ran=ran) if ran:
            wait = _wait_first(explain_failure(failure))
            runs = "doesn’t" if len(ran) == 1 else "don’t"
            return (
                f"Yes. {wait}A retry carries on from the step that stopped, so {_named(ran)} "
                f"{runs} run again."
            )
        case CanRetry(ran=None):
            wait = _wait_first(explain_failure(failure))
            return (
                f"Yes. {wait}A retry carries on from the step that stopped, so no step before it "
                "runs again."
            )
        case CanRetry():
            wait = _wait_first(explain_failure(failure))
            return f"Yes. {wait}Nothing was written, so a retry is safe."


RUNTIME_SOURCES: Final = ("GitHub", "Jira", "Confluence")
"""The sources the agent runtime reads for an agent, as its fixed sentences name them
(agent_runtime's github.py, jira.py, confluence.py and release_source.py)."""
DIDNT_ANSWER: Final = re.compile(
    rf"(?:^|: |\. )(?P<source>{'|'.join(RUNTIME_SOURCES)}) "
    r"(?:returned 5\d\d|had a problem|could not be reached)\b"
)
"""The runtime's sentence when one of those sources gave no usable answer, every try, at the
start of the message or of one of its sentences."""


def what_happened(failure: RunFailedData, at: datetime | None = None) -> str:
    """One sentence: the source that didn't answer, with the time it stopped when that is known,
    or the advice's explanation. Every place that names a stop says this sentence. A place that
    shows the time beside it leaves `at` out."""
    found = DIDNT_ANSWER.search(failure.message)
    if failure.reason == "AgentError" and failure.retryable and found is not None:
        when = "" if at is None else f" at {at.hour}:{at.minute:02d}"
        return f"{found.group('source')} didn’t answer{when}."
    return explain_failure(failure).explanation


def answers(
    failure: RunFailedData,
    at: datetime | None = None,
    check: RetryCheck | None = None,
) -> Answers:
    """The three answers to a stop. `at` is when it stopped, in the team's time zone, and
    `check` the platform's one answer to whether the run can be retried now, which the press acts
    on. Without one, the stop answers alone."""
    check = _as_asked(failure, check)
    check = alone(failure) if check is None or not failure.retryable else check
    possible = isinstance(check, CanRetry)
    return Answers(
        what_happened=what_happened(failure, at),
        what_affected=_what_affected(failure, check),
        safe_to_retry=_safe_to_retry(failure, check),
        retry=RetryAnswer(possible=possible, asks_again=possible and failure.stage != "acting"),
        next="retry" if isinstance(check, CanRetry) else check.next,
    )


def next_step(failure: RunFailedData) -> NextStep:
    """The step a stop that can't be retried offers instead, by its advice."""
    match explain_failure(failure).suggested_action:
        case "test_again":
            return "test_again"
        case "change_it":
            return "change"
        case _:
            return "report"
