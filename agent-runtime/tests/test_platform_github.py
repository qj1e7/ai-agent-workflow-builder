"""The agents read GitHub through the platform, with GitHub's System key (DG13): one task, the
card that reads, which the code names, and the task's token, and GitHub's answer as the runtime's
own GitHub reader raised it, so the card runner, the version checker and the watchlist read as
before."""

from typing import Any

import httpx
import pytest

from agent_runtime.contracts import CARD_ID, card_request, watchlist_request
from agent_runtime.platform_github import (
    NO_KEY,
    NOT_FOR_THIS_RUN,
    NOT_SET_UP,
    PlatformGitHubFor,
    no_github,
)
from agent_runtime.release_source import (
    Fetched,
    MovableSource,
    Release,
    SourceRejected,
    SourceUnavailable,
    SourceUnreadable,
)

BASE = "http://platform-api:8000"
REPO = "langchain-ai/langgraph"
READ = {
    "status": "read",
    "releases": [
        {
            "tag": "1.2.16",
            "name": "1.2.16",
            "published_at": "2026-11-12T08:00:00Z",
            "prerelease": False,
            "draft": False,
            "notes": "Notes.",
        },
        {
            "tag": "1.2.17rc1",
            "name": None,
            "published_at": None,
            "prerelease": True,
            "draft": False,
            "notes": None,
        },
    ],
    "moved": True,
}


def github(
    answer: Any, status: int = 200, card: str | None = CARD_ID
) -> tuple[MovableSource, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=answer)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    request = card_request("run_01JD1") if card is not None else watchlist_request("run_01JD1")
    return PlatformGitHubFor(BASE, client)(request, card), seen


def test_a_card_reads_releases_through_the_platform_as_the_card_the_code_names():
    source, seen = github(READ)

    fetched = source.fetch_noting_move(REPO)

    assert fetched == Fetched(
        [
            Release("1.2.16", name="1.2.16", published_at="2026-11-12T08:00:00Z", notes="Notes."),
            Release("1.2.17rc1", prerelease=True),
        ],
        redirected=True,
    )
    [sent] = seen
    assert sent.url.path == f"/internal/v1/runs/run_01JD1/github/repos/{REPO}/releases"
    assert dict(sent.url.params) == {"task": "run_01JD1/work/1/1", "card": CARD_ID}
    assert sent.headers["x-callback-token"] == "example-callback-token-not-a-secret"
    assert "authorization" not in sent.headers, "the runtime holds no GitHub key"


def test_a_watchlist_reads_with_no_card_and_learns_a_renamed_repository_s_name():
    source, seen = github(
        {"status": "found", "full_name": "fastapi/fastapi", "moved": True}, card=None
    )

    assert source.current_name("tiangolo/fastapi") == "fastapi/fastapi"
    [sent] = seen
    assert sent.url.path == "/internal/v1/runs/run_01JD1/github/repos/tiangolo/fastapi"
    assert "card" not in sent.url.params


@pytest.mark.parametrize(
    ("failure", "code", "raised"),
    [
        ("not_found", 404, SourceRejected(404)),
        ("refused", 403, SourceRejected(403)),
        ("rate_limited", 403, SourceRejected(403, limited=True)),
        ("unavailable", 503, SourceUnavailable(503)),
        ("unavailable", None, SourceUnavailable(None)),
    ],
)
def test_github_s_answer_is_raised_as_the_runtime_s_own_github_reader_raised_it(
    failure: str, code: int | None, raised: Exception
):
    source, _ = github({"status": "not_read", "failure": failure, "code": code})

    with pytest.raises(type(raised)) as caught:
        source.fetch(REPO)

    assert caught.value.args == raised.args
    if isinstance(raised, SourceRejected):
        assert isinstance(caught.value, SourceRejected) and caught.value.limited == raised.limited


def test_a_key_the_platform_can_t_use_is_not_tried_again():
    source, _ = github({"status": "not_read", "failure": "no_key", "code": None})

    with pytest.raises(SourceUnreadable) as caught:
        source.fetch(REPO)
    assert caught.value.what == NO_KEY


def test_a_read_the_platform_refuses_for_this_card_is_not_tried_again():
    source, _ = github({"detail": "no"}, status=403)

    with pytest.raises(SourceUnreadable) as caught:
        source.fetch(REPO)
    assert caught.value.what == NOT_FOR_THIS_RUN


@pytest.mark.parametrize(("status", "answer"), [(503, {}), (200, {"status": "odd"})])
def test_the_platform_down_or_an_odd_answer_may_be_tried_again(status: int, answer: Any):
    source, _ = github(answer, status=status)

    with pytest.raises(SourceUnavailable):
        source.fetch(REPO)


@pytest.mark.parametrize("repo", ["not-a-repo", "owner/..", "/name"])
def test_a_name_that_isn_t_owner_and_repository_never_reaches_the_platform(repo: str):
    source, seen = github(READ)

    with pytest.raises(SourceRejected):
        source.fetch(repo)
    assert seen == []


def test_a_runtime_with_no_platform_address_reads_no_workflow_s_github():
    source = no_github(card_request("run_01JD1"), CARD_ID)

    with pytest.raises(SourceUnreadable) as caught:
        source.fetch(REPO)
    assert caught.value.what == NOT_SET_UP
