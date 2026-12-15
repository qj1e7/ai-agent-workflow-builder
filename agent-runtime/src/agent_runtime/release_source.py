import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from agent_runtime.capped import OutOfTime, time_left
from agent_runtime.contract import (
    AgentFailedData,
    AgentMessageData,
    AgentRef,
    AgentStepFinishedData,
    AgentStepStartedData,
    RoomAddressee,
    TaskError,
    TaskRequest,
)
from agent_runtime.events import Draft

CHECKER = AgentRef(id="version_checker", display="Version checker")
SOURCE_NAME = "GitHub"
LIMITED = f"{SOURCE_NAME} is limiting how often we can ask it. Try again later"


GITHUB_NOT_FOUND = "GitHub couldn’t find that repository, or its key can’t see it"
GITHUB_REFUSED = "GitHub refused the read"
GITHUB_CHECK_KEY = "Check GitHub’s key on Settings, Systems."
GITHUB_PROBLEM = "GitHub had a problem"
NOT_FOUND = frozenset({404, 410})
"""W16g: GitHub's failed reads, said once for the Version checker, the Planner's answers and the
cards. The HTTP code stays on SourceRejected.status and SourceUnavailable.status, for logs and
for the code that decides what to do, and is never said to a person. npm and Maven Central say
the same with no code and no key advice, as they have no key on Settings."""


def github_words(status: int | None) -> tuple[str, str]:
    """What GitHub's refusal or outage says, and what to do next ("" for nothing)."""
    if status in NOT_FOUND:
        return GITHUB_NOT_FOUND, ""
    if status in (401, 403):
        return GITHUB_REFUSED, GITHUB_CHECK_KEY
    return GITHUB_PROBLEM, ""


def refused_message(source_name: str, status: int) -> str:
    """The words for a source that refused the read, with no final full stop."""
    if source_name != SOURCE_NAME:
        if status in NOT_FOUND:
            return f"{source_name} couldn’t find that package"
        return (
            f"{source_name} refused the read"
            if status in (401, 403)
            else f"{source_name} had a problem"
        )
    what, then = github_words(status)
    return f"{what}. {then}".rstrip(".") if then else what


def limited_message(source_name: str) -> str:
    return f"{source_name} is limiting how often we can ask it. Try again later"


NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


@dataclass(frozen=True)
class Release:
    tag: str
    prerelease: bool = False
    draft: bool = False
    name: str | None = None
    published_at: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class FoundRepo:
    """One repository GitHub's search found. Its description is GitHub's data, shown to a person
    and never given to a model."""

    repo: str
    description: str | None
    stars: int


class SourceUnavailable(Exception):
    def __init__(self, status: int | None) -> None:
        super().__init__(status)
        self.status = status


class SourceUnreadable(Exception):
    """The source answered, but with more than a check reads or in a shape we don't read.
    Asking again gets the same answer, so it is never tried again (ADR 0025)."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


TOO_LARGE = "answered with more than a check reads"
NOT_READ = "answered in a shape we don’t read"


class SourceRejected(Exception):
    def __init__(self, status: int, limited: bool = False) -> None:
        super().__init__(status)
        self.status = status
        # GitHub refuses with a 403 when asked too often. Only its headers or message say so.
        self.limited = limited


@dataclass(frozen=True)
class Fetched:
    releases: list[Release]
    # GitHub sent the request to another address, as it does for a renamed repository.
    redirected: bool = False


class ReleaseSource(Protocol):
    def fetch(self, repo: str) -> list[Release]: ...


class MovableSource(ReleaseSource, Protocol):
    def fetch_noting_move(self, repo: str) -> Fetched: ...

    def current_name(self, repo: str) -> str: ...


type ReleasesFor = Callable[[TaskRequest, str | None], MovableSource]
"""Where one reader of a task reads GitHub: a card, by its id, or the watchlist, by None. It reads
through the platform, with GitHub's System key, only what that card or the watchlist names
(platform_github)."""


@dataclass(frozen=True)
class RetryPolicy:
    tries: int = 3
    wait_seconds: float = 2.0


DEFAULT_RETRY = RetryPolicy()


def read_releases(
    source: ReleaseSource,
    repo: str,
    retry: RetryPolicy,
    sleep: Callable[[float], None],
    write: Callable[[Draft], None],
    agent: AgentRef = CHECKER,
    source_name: str = SOURCE_NAME,
) -> list[Release] | TaskError:
    """Reads one source. A 5xx or no answer is tried again, a 4xx stops at once. Inside a
    check's deadline (capped.py), a try that would not fit is not made."""
    for attempt in range(1, retry.tries + 1):
        try:
            return source.fetch(repo)
        except OutOfTime:
            return TaskError(
                type="UpstreamUnavailable",
                message=f"The check ran out of time before {source_name} answered",
                retryable=True,
            )
        except SourceUnreadable as unreadable:
            return TaskError(
                type="UpstreamRejected",
                message=f"{source_name} {unreadable.what}",
                retryable=False,
            )
        except SourceRejected as refused:
            if refused.limited:
                return TaskError(
                    type="UpstreamUnavailable",
                    message=limited_message(source_name),
                    retryable=True,
                )
            return TaskError(
                type="UpstreamRejected",
                message=refused_message(source_name, refused.status),
                retryable=False,
            )
        except SourceUnavailable as unavailable:
            left = time_left()
            gave_up = attempt == retry.tries or (left is not None and left <= retry.wait_seconds)
            wait = f"Waiting {retry.wait_seconds:g} s before trying again."
            ending = "I am giving up." if gave_up else wait
            write(try_failed(unavailable, attempt, retry.tries, ending, agent, source_name))
            if gave_up:
                return TaskError(
                    type="UpstreamUnavailable",
                    message=tried_words(unavailable, source_name, attempt),
                    retryable=True,
                )
            sleep(retry.wait_seconds)
    raise AssertionError("the retry loop always returns")


def main_releases(releases: list[Release], tag_pattern: str) -> list[Release]:
    """The stable releases the tag rule counts, which leaves out a repository's other packages."""
    pattern = re.compile(tag_pattern)
    return [r for r in releases if not (r.draft or r.prerelease) and pattern.search(r.tag)]


def candidates(releases: list[Release], tag_pattern: str) -> list[str]:
    return [r.tag for r in main_releases(releases, tag_pattern)]


def word(number: int) -> str:
    return NUMBER_WORDS[number] if number < len(NUMBER_WORDS) else str(number)


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def tag_list(tags: list[str]) -> str:
    return tags[0] if len(tags) == 1 else f"{', '.join(tags[:-1])} and {tags[-1]}"


def could_not_check(name: str, detail: str) -> str:
    return f"Could not check {name}: {detail}"


def gave_up_message(error: SourceUnavailable, source_name: str = SOURCE_NAME) -> str:
    if error.status:
        if source_name == SOURCE_NAME:
            return GITHUB_PROBLEM
        return f"{source_name} had a problem"
    return f"{source_name} could not be reached"


def tried_words(error: SourceUnavailable, source_name: str, attempt: int) -> str:
    """Why the source was given up on, after `attempt` tries. GitHub with a code says it had a
    problem, and how many times in a row when it was tried more than once."""
    said = gave_up_message(error, source_name)
    if said.endswith("had a problem"):
        return said if attempt == 1 else f"{said} {word(attempt)} times in a row"
    return f"{said} {word(attempt)} {'time' if attempt == 1 else 'times'}"


def started(step: str, what: str) -> Draft:
    return Draft(
        agent=CHECKER,
        summary=f"Version checker is {what}",
        data=AgentStepStartedData(step=step),
    )


def finished(step: str, what: str, result: dict[str, object]) -> Draft:
    return Draft(
        agent=CHECKER,
        summary=f"Version checker {what}",
        data=AgentStepFinishedData(step=step, result=result),
    )


def to_room(summary_tail: str, text: str, agent: AgentRef = CHECKER) -> Draft:
    data = AgentMessageData(speaker=agent, addressee=RoomAddressee(), text=text)
    return Draft(agent=agent, summary=f"{agent.display} {summary_tail}", data=data)


def try_failed(
    error: SourceUnavailable,
    attempt: int,
    tries: int,
    ending: str,
    agent: AgentRef = CHECKER,
    source_name: str = SOURCE_NAME,
) -> Draft:
    short = long = "had a problem" if error.status else "could not be reached"
    return to_room(
        f"reported that {source_name} {short} (try {attempt} of {tries}).",
        f"{source_name} {long} (try {attempt} of {tries}). {ending}",
        agent,
    )


def failed(step: str | None, error: TaskError, reason: str) -> Draft:
    data = AgentFailedData(
        step=step, error_type=error.type, message=error.message, retryable=error.retryable
    )
    return Draft(agent=CHECKER, summary=f"Version checker failed: {reason}", data=data)
