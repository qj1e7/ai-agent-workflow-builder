"""The Jira contract (ADR 0035): what the platform needs from any Jira, run against a target.

CI always runs it against the practice Jira, in both flavors, over HTTP. With JIRA_CONTRACT_URL
set, the same tests run against a real sandbox too:

    JIRA_CONTRACT_URL      the sandbox, such as https://example.atlassian.net
    JIRA_CONTRACT_FLAVOR   datacenter or cloud (default datacenter)
    JIRA_CONTRACT_TOKEN    the token
    JIRA_CONTRACT_EMAIL    the account's email, for Cloud
    JIRA_CONTRACT_PROJECT  a project the account may write to

Every ticket a test makes carries a fresh marker, so the tests never assume an empty Jira. It also
carries the label wab-contract-test, so a person can find and delete the ones left in a sandbox.

Cloud's search trails a write, so a test that searches for what it just wrote asks with `finds`,
which waits for it. The practice Jira's Cloud misses each new ticket in the first word search, so
a test that doesn't wait fails in CI, not only against a sandbox (issue #341).
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

from platform_api.db import Database
from platform_api.orchestration.jira import (
    CLAIM_LEASE,
    CONNECTOR_DEADLINE,
    PRACTICE_SITE,
    CreateMeta,
    IssueSearch,
    JiraError,
    JiraFlavor,
    JiraIssue,
    JiraNotSent,
    JiraRefused,
    JiraUnavailable,
    JiraUnconfirmed,
    JiraWriteConnector,
    MetaForbidden,
    MetaNoAnswer,
    MetaNotOffered,
    MetaRefused,
    NewIssue,
    SearchResult,
    jira_site,
    write_label,
)
from platform_api.orchestration.jira_rest import META_CALL_SECONDS, JiraAuth, JiraRestAdapter
from platform_api.orchestration.write_actions import (
    CONNECTOR_TIMEOUT,
    Site,
    WriteAction,
    WriteKey,
    WriteRefused,
    subject_key,
)
from platform_api.practice_jira import PRACTICE_EMAIL, PracticeJira, practice_token
from platform_api.practice_jira import router as practice_router
from platform_api.shared import ProposalId, RunId

pytestmark = pytest.mark.anyio

SIGNING_KEY = "test-callback-key"
PRACTICE_BASE = "http://platform-api:8000/practice-jira"
PORTAL = "http://localhost:8080"
MARKUP = "*bold* _it_ -gone- {code}x{code} [a link|https://evil.test] !img.png! h1. top"
SANDBOX = os.environ.get("JIRA_CONTRACT_URL", "").strip().rstrip("/")
TEST_LABEL = "wab-contract-test"
SEARCH_LAG_SECONDS = 60
"""How long a sandbox's search may trail a write. Atlassian says seconds for most changes, and up to
minutes: https://developer.atlassian.com/cloud/jira/platform/search-and-reconcile/"""
TIME_LIMIT = 10.0
"""Seconds a test that waits on a deadline or on two tries at once may take."""


@dataclass
class Waits:
    seconds: list[float] = field(default_factory=list[float])

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


@dataclass
class Target:
    name: str
    flavor: JiraFlavor
    project: str
    jira: JiraRestAdapter
    waits: Waits
    client: httpx.AsyncClient
    base_url: str
    practice: PracticeJira | None = None

    def with_a_wrong_key(self) -> JiraRestAdapter:
        """Signs in as this Jira's flavor does, with a key it never gave."""
        email = os.environ.get("JIRA_CONTRACT_EMAIL") or PRACTICE_EMAIL
        auth = JiraAuth.of(self.flavor, f"wrong-{marker()}", email)
        return JiraRestAdapter(self.base_url, self.flavor, auth, self.client, sleep=self.waits)

    @property
    def site(self) -> Site:
        return PRACTICE_SITE if self.practice is not None else jira_site(self.base_url)

    def needs_practice(self) -> PracticeJira:
        if self.practice is None:
            pytest.skip("only the practice Jira can be told to fail")
        return self.practice


def practice_app(practice: PracticeJira) -> FastAPI:
    app = FastAPI()
    app.state.practice_jira = practice
    app.include_router(practice_router)
    return app


@pytest.fixture(scope="session")
def signed_in() -> set[str]:
    """The sandbox, once its key has signed in. Every refused sign-in brings Atlassian's CAPTCHA
    closer, so the first one stops the suite."""
    return set()


@pytest.fixture(params=["practice-datacenter", "practice-cloud", "sandbox"])
async def target(
    request: pytest.FixtureRequest, db: Database, signed_in: set[str]
) -> AsyncIterator[Target]:
    waits = Waits()
    name: str = request.param
    if name == "sandbox":
        if not SANDBOX:
            pytest.skip("JIRA_CONTRACT_URL is not set")
        token = os.environ.get("JIRA_CONTRACT_TOKEN")
        project = os.environ.get("JIRA_CONTRACT_PROJECT")
        flavor_name = os.environ.get("JIRA_CONTRACT_FLAVOR", "datacenter").lower()
        missing = []
        if not token:
            missing.append("JIRA_CONTRACT_TOKEN")
        if not project:
            missing.append("JIRA_CONTRACT_PROJECT")
        if flavor_name == "cloud" and not os.environ.get("JIRA_CONTRACT_EMAIL"):
            missing.append("JIRA_CONTRACT_EMAIL (required for Cloud)")
        if flavor_name not in {"cloud", "datacenter"}:
            pytest.fail("JIRA_CONTRACT_FLAVOR must be 'cloud' or 'datacenter'.")
        if missing:
            pytest.fail(
                "Sandbox Jira tests need these settings: " + "; ".join(missing) + ". "
                "Export the five JIRA_CONTRACT_* values in your shell before running pytest."
            )
        flavor: JiraFlavor = "cloud" if flavor_name == "cloud" else "datacenter"
        assert token is not None and project is not None
        auth = (
            JiraAuth.basic(os.environ["JIRA_CONTRACT_EMAIL"], token)
            if flavor == "cloud"
            else JiraAuth.bearer(token)
        )
        async with httpx.AsyncClient(timeout=20) as client:
            jira = JiraRestAdapter(SANDBOX, flavor, auth, client, sleep=waits)
            if SANDBOX not in signed_in:
                reach = await jira.check()
                if reach != "working":
                    pytest.exit(f"The suite stopped at its sign-in to the sandbox: {reach}.", 1)
                signed_in.add(SANDBOX)
            yield Target(name, flavor, project, jira, waits, client, SANDBOX)
        return
    flavor = "cloud" if name == "practice-cloud" else "datacenter"
    practice = PracticeJira(db, practice_token(SIGNING_KEY), PORTAL)
    practice.index_lag = 1
    transport = httpx.ASGITransport(app=practice_app(practice))
    async with httpx.AsyncClient(transport=transport) as client:
        auth = JiraAuth.of(flavor, practice_token(SIGNING_KEY), PRACTICE_EMAIL)
        jira = JiraRestAdapter(PRACTICE_BASE, flavor, auth, client, sleep=waits)
        yield Target(name, flavor, "MOCK", jira, waits, client, PRACTICE_BASE, practice)


def marker() -> str:
    return "wab" + uuid.uuid4().hex[:12]


async def made(target: Target, title: str, body: str = "", label: str | None = None) -> str:
    labels = (TEST_LABEL, label) if label else (TEST_LABEL,)
    return await target.jira.create_issue(NewIssue(target.project, title, body, labels))


async def finds(target: Target, query: IssueSearch, keys: list[str]) -> SearchResult:
    """The search, asked again until it answers these tickets, for as long as Jira's search may
    trail a write."""
    waits = [0] if target.practice is not None else [2] * (SEARCH_LAG_SECONDS // 2)
    result = await target.jira.search(query)
    for seconds in waits:
        if [issue.key for issue in result.issues] == keys:
            break
        await asyncio.sleep(seconds)
        result = await target.jira.search(query)
    assert [issue.key for issue in result.issues] == keys
    return result


def as_stored(target: Target, body: str) -> str:
    """Data Center's body sits in a {noformat} block, so a {noformat} inside it is broken up."""
    if target.flavor == "datacenter":
        return body.replace("{noformat", "{ noformat")
    return body


async def test_a_new_ticket_reads_back_as_written(target: Target):
    word = marker()
    body = f"First line {word}.\nSecond line.\n\nA new paragraph.\n{MARKUP} {{noformat}} end"
    key = await made(target, f"Upgrade LangGraph to 1.2.16 {word}", body, f"{word}-label")
    assert key.startswith(f"{target.project}-")
    issue = await target.jira.get_issue(key)
    assert issue is not None
    assert (issue.key, issue.project) == (key, target.project)
    assert issue.title == f"Upgrade LangGraph to 1.2.16 {word}"
    assert issue.body == as_stored(target, body)
    assert issue.status == "To Do" and issue.done_at is None
    assert f"{word}-label" in issue.labels
    assert abs(issue.created_at - datetime.now(UTC)) < timedelta(minutes=5)


async def test_our_write_label_finds_the_ticket_and_who_made_it(target: Target):
    word = marker()
    key = await made(target, f"Labelled {word}", label=f"{word}-write")
    found = await target.jira.find_by_label(target.project, f"{word}-write")
    assert found is not None and found.key == key
    assert found.creator is not None and found.creator == await target.jira.whoami()
    assert await target.jira.find_by_label(target.project, f"{word}-other") is None


async def test_a_search_matches_any_word_in_the_projects_newest_first(target: Target):
    first, second = marker(), marker()
    older = await made(target, f"Older {first}")
    newer = await made(target, "Newer", f"The body names {second}.")
    await finds(target, IssueSearch((target.project,), (first, second)), [newer, older])
    await finds(target, IssueSearch((target.project,), (second,)), [newer])


async def test_a_ticket_reads_back_its_type_last_update_and_no_owner(target: Target):
    key = await made(target, f"Fields {marker()}")
    issue = await target.jira.get_issue(key)
    assert issue is not None
    assert issue.issue_type == "Task" and issue.assignee is None
    assert abs(issue.updated_at - datetime.now(UTC)) < timedelta(minutes=5)


async def test_a_search_filters_by_created_day_and_last_update_and_type(target: Target):
    word = marker()
    key = await made(target, f"Fresh {word}")
    issue = await target.jira.get_issue(key)
    assert issue is not None
    project = (target.project,)
    after = issue.created_at + timedelta(minutes=2)
    before = issue.created_at - timedelta(minutes=2)
    await finds(target, IssueSearch(project, (word,), created_since=before), [key])
    await finds(target, IssueSearch(project, (word,), created_since=after), [])
    updated = IssueSearch(project, (word,), updated_before=issue.updated_at + timedelta(minutes=2))
    await finds(target, updated, [key])
    quiet = IssueSearch(project, (word,), updated_before=issue.updated_at - timedelta(minutes=2))
    await finds(target, quiet, [])
    await finds(target, IssueSearch(project, (word,), issue_types=("task",)), [key])
    await finds(target, IssueSearch(project, (word,), issue_types=("Epic",)), [])


async def test_a_search_says_when_it_was_cut_off_at_the_limit(target: Target):
    word = marker()
    keys = [await made(target, f"Cut {index} {word}") for index in range(3)]
    whole = await finds(target, IssueSearch((target.project,), (word,), limit=3), keys[::-1])
    assert not whole.cut_off
    cut = await finds(target, IssueSearch((target.project,), (word,), limit=2), keys[:0:-1])
    assert cut.cut_off


async def test_moving_a_ticket_to_done_sets_its_status_and_resolution_day(target: Target):
    word = marker()
    open_key = await made(target, f"Stays open {word}")
    done_key = await made(target, f"Gets done {word}")
    await target.jira.move_to_done(done_key)
    issue = await target.jira.get_issue(done_key)
    assert issue is not None and issue.status == "Done" and issue.done_at is not None
    project = (target.project,)
    await finds(target, IssueSearch(project, (word,), status="Done"), [done_key])
    await finds(target, IssueSearch(project, (word,), status="To Do"), [open_key])
    since = datetime.now(UTC) - timedelta(days=1)
    await finds(target, IssueSearch(project, (word,), done_since=since), [done_key])


async def test_done_tickets_answers_the_done_ones_and_skips_a_key_that_is_gone(target: Target):
    word = marker()
    open_key = await made(target, f"Open {word}")
    done_key = await made(target, f"Done {word}")
    await target.jira.move_to_done(done_key)
    gone = f"{target.project}-987654"
    done = await target.jira.done_tickets([open_key, done_key, gone])
    assert list(done) == [done_key]


async def test_the_projects_the_key_sees_name_the_one_it_writes_in(target: Target):
    await made(target, "Seen in a project")
    projects = {project.key: project.name for project in await target.jira.projects()}
    assert target.project in projects
    assert all(name for name in projects.values())


async def test_a_ticket_that_is_not_there_is_none(target: Target):
    assert await target.jira.get_issue(f"{target.project}-987654") is None


async def test_a_ticket_with_no_title_is_refused_for_good(target: Target):
    with pytest.raises(JiraRefused) as refused:
        await made(target, "")
    assert refused.value.retryable is False
    assert "summary" in str(refused.value).lower()


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda t, jira: jira.get_issue(f"{t.project}-1"), id="reading a ticket"),
        pytest.param(lambda t, jira: jira.search(IssueSearch((t.project,), ("wab",))), id="search"),
        pytest.param(lambda t, jira: jira.projects(), id="listing projects"),
        pytest.param(lambda t, jira: jira.done_tickets([f"{t.project}-1"]), id="the Done check"),
        pytest.param(
            lambda t, jira: jira.create_issue(NewIssue(t.project, "Never made", "", (TEST_LABEL,))),
            id="making a ticket",
        ),
    ],
)
async def test_a_wrong_token_is_a_failure_that_may_be_retried_and_never_nothing_there(
    target: Target, call: Callable[[Target, JiraRestAdapter], Awaitable[object]]
):
    """Cloud answers most calls with a wrong key as it answers a stranger: no such ticket, no
    projects, an empty search. None of those may read as an answer about the team's Jira."""
    wrong = target.with_a_wrong_key()
    with pytest.raises(JiraUnavailable, match="Jira refused the token") as failed:
        await call(target, wrong)
    assert (failed.value.retryable, failed.value.status) == (True, 401)


async def test_cloud_refuses_a_bearer_token(target: Target):
    if target.flavor != "cloud":
        pytest.skip("Data Center signs in with a bearer token")
    bearer = JiraRestAdapter(
        target.base_url, "cloud", JiraAuth.bearer(marker()), target.client, sleep=target.waits
    )
    with pytest.raises(JiraError) as refused:
        await bearer.get_issue(f"{target.project}-1")
    assert refused.value.status in {401, 403}
    assert await bearer.check() == "token_refused"


async def test_errors_come_in_jiras_own_shape(target: Target):
    version = "3" if target.flavor == "cloud" else "2"
    response = await target.client.post(
        f"{target.base_url}/rest/api/{version}/issue",
        json={"fields": {"project": {"key": target.project}, "issuetype": {"name": "Task"}}},
        headers={"Authorization": target.jira.auth_header},
    )
    assert response.status_code == 400
    body = response.json()
    assert isinstance(body["errorMessages"], list) and isinstance(body["errors"], dict)
    said = [*body["errors"], *body["errorMessages"]]
    assert any("summary" in part.lower() for part in said), said
    anonymous = await target.client.get(f"{target.base_url}/rest/api/{version}/myself")
    assert anonymous.status_code == 401


async def test_a_busy_jira_is_waited_for_by_its_retry_after(target: Target):
    practice = target.needs_practice()
    practice.fail_next(429, times=1, retry_after=2)
    assert await target.jira.get_issue("MOCK-987654") is None
    assert target.waits.seconds == [2]


async def test_a_long_retry_after_is_cut_short(target: Target):
    practice = target.needs_practice()
    practice.fail_next(503, times=1, retry_after=600)
    assert await target.jira.get_issue("MOCK-987654") is None
    assert target.waits.seconds == [5]


async def test_jira_down_three_times_fails_in_a_way_that_may_be_retried(target: Target):
    practice = target.needs_practice()
    practice.fail_next(503, times=3)
    with pytest.raises(JiraUnavailable) as failed:
        await target.jira.get_issue("MOCK-1")
    assert failed.value.retryable is True
    assert len(target.waits.seconds) == 2


async def test_a_rate_limited_create_is_tried_again_and_makes_one_ticket(target: Target):
    practice = target.needs_practice()
    practice.fail_next(429, times=1, retry_after=1)
    key = await made(target, "Made after one wait")
    assert [t.key for t in await practice.tickets()] == [key]


ACTION = WriteAction(
    "jira", "create_ticket", {"project": "MOCK"}, {"title": "Upgrade", "body": "Soon."}
)
WRITE = WriteKey(RunId("run_01ABC"), ProposalId("prp_01DEF"), 0)


async def test_a_retry_after_a_made_ticket_uses_our_record_and_never_searches(
    target: Target, db: Database
):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    first = await connector.execute(ACTION, WRITE)
    practice.calls.clear()
    assert await connector.execute(ACTION, WRITE) == first
    assert list(practice.calls) == []
    other = await connector.execute(ACTION, WriteKey(WRITE.run_id, WRITE.proposal_id, 1))
    tickets = await practice.tickets()
    assert [t.key for t in tickets] == [first, other]
    assert tickets[0].labels == (write_label(WRITE),)
    assert (tickets[0].run_id, tickets[0].proposal_id) == ("run_01ABC", "prp_01DEF")


async def test_a_crash_after_jiras_201_finds_our_own_ticket_and_makes_no_second(
    target: Target, db: Database
):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    # As if the platform stopped after Jira made the ticket and before it noted the key.
    await crashed(connector, WRITE)
    made = await target.jira.create_issue(
        NewIssue("MOCK", "Upgrade", "Soon.", (write_label(WRITE),))
    )
    assert await connector.execute(ACTION, WRITE) == made
    assert [t.key for t in await practice.tickets()] == [made]


async def test_a_subject_write_another_run_crashed_in_finds_that_runs_ticket(
    target: Target, db: Database
):
    """A subject's key is the same in every run, so the run that carries on after a crash in
    another finds the ticket by the subject's label and makes no second."""
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    subject = subject_key("uc_1", "langgraph 1.2.16")
    crashed_in = WriteKey(RunId("run_1"), ProposalId("prp_1"), 0, subject)
    await crashed(connector, crashed_in)
    made = await target.jira.create_issue(
        NewIssue("MOCK", "Upgrade", "Soon.", (write_label(crashed_in),))
    )
    later_run = WriteKey(RunId("run_2"), ProposalId("prp_2"), 3, subject)
    assert write_label(later_run) == write_label(crashed_in)
    assert await connector.execute(ACTION, later_run) == made
    assert [t.key for t in await practice.tickets()] == [made]


async def test_a_ticket_someone_else_planted_with_our_label_is_never_taken_as_ours(
    target: Target, db: Database
):
    practice = target.needs_practice()
    planted = await practice.create(
        "MOCK", "Looks like ours", "", [write_label(WRITE)], "Task", creator="mallory"
    )
    connector = JiraWriteConnector(target.jira, db, target.site)
    # With no record of our own, the platform does not search: it makes its own ticket.
    ours = await connector.execute(ACTION, WRITE)
    assert ours != planted.key
    # After a crash, a label match that another account made needs a person.
    other = WriteKey(WRITE.run_id, WRITE.proposal_id, 2)
    await practice.create("MOCK", "Planted", "", [write_label(other)], "Task", creator="mallory")
    await crashed(connector, other)
    with pytest.raises(WriteRefused, match="did not make it"):
        await connector.execute(ACTION, other)


async def test_a_create_jira_refused_or_was_too_busy_for_is_tried_fresh_next_time(
    target: Target, db: Database
):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    practice.fail_next(429, times=3, retry_after=1)
    with pytest.raises(JiraUnavailable):
        await connector.execute(ACTION, WRITE)
    practice.calls.clear()
    made = await connector.execute(ACTION, WRITE)
    assert not [call for call in practice.calls if "search" in call]
    assert [t.key for t in await practice.tickets()] == [made]


async def test_the_connector_turns_a_refusal_into_a_write_that_is_not_retried(
    target: Target, db: Database
):
    target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "", "body": ""})
    with pytest.raises(WriteRefused):
        await connector.execute(action, WriteKey(RunId("run_1"), ProposalId("prp_1"), 0))


async def crashed(connector: JiraWriteConnector, key: WriteKey) -> None:
    """As if a try for this key began, and stopped before noting a ticket, its claim gone."""
    assert await connector.records.claim(key.text) is not None
    await connector.records.release(key.text)


async def ours(target: Target, title: str, labels: list[str]) -> str:
    return await target.jira.create_issue(NewIssue("MOCK", title, "", tuple(labels)))


async def test_a_found_ticket_with_no_creator_is_refused(target: Target, db: Database):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    await practice.create("MOCK", "Upgrade", "", [write_label(WRITE)], "Task", creator=None)
    await crashed(connector, WRITE)
    with pytest.raises(WriteRefused, match="did not make it") as refused:
        await connector.execute(ACTION, WRITE)
    assert "this run’s label" in str(refused.value)
    assert "new run" not in str(refused.value)


async def test_a_found_ticket_already_recorded_for_another_write_is_refused(
    target: Target, db: Database
):
    target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    other = WriteKey(WRITE.run_id, WRITE.proposal_id, 5)
    theirs = await connector.execute(ACTION, other)
    # A person gave that ticket this write's label and took the other one off.
    await target.needs_practice().set_labels(theirs, [write_label(WRITE)])
    await crashed(connector, WRITE)
    with pytest.raises(WriteRefused, match="another write"):
        await connector.execute(ACTION, WRITE)


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(WriteKey(WRITE.run_id, WRITE.proposal_id, 6), id="another action's"),
        pytest.param(
            WriteKey(WRITE.run_id, WRITE.proposal_id, 7, subject_key("uc_1", "lg")),
            id="another subject's",
        ),
    ],
)
async def test_a_found_ticket_with_another_writes_label_is_refused(
    target: Target, db: Database, other: WriteKey
):
    target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    await ours(target, "Upgrade", [write_label(other), write_label(WRITE)])
    await crashed(connector, WRITE)
    with pytest.raises(WriteRefused, match="another write"):
        await connector.execute(ACTION, WRITE)


async def test_a_found_ticket_with_another_title_is_refused(target: Target, db: Database):
    target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    await ours(target, "Rotate the keys", [write_label(WRITE)])
    await crashed(connector, WRITE)
    with pytest.raises(WriteRefused, match="title"):
        await connector.execute(ACTION, WRITE)


async def test_two_tries_of_one_write_at_once_make_one_ticket(target: Target, db: Database):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    results = await asyncio.wait_for(
        asyncio.gather(
            connector.execute(ACTION, WRITE),
            connector.execute(ACTION, WRITE),
            return_exceptions=True,
        ),
        TIME_LIMIT,
    )
    keys = [r for r in results if isinstance(r, str)]
    others = [r for r in results if not isinstance(r, str)]
    assert len(await practice.tickets()) == 1
    assert keys and all(key == keys[0] for key in keys)
    assert all(
        isinstance(e, JiraUnavailable) and e.retryable and "in progress" in str(e) for e in others
    )


class HangingJira:
    """A Jira that never answers."""

    async def find_by_label(self, project: str, label: str) -> JiraIssue | None:
        await asyncio.sleep(3600)
        return None

    async def create_issue(self, issue: NewIssue) -> str:
        await asyncio.sleep(3600)
        return ""

    def browse_url(self, key: str) -> str:
        return key


def test_a_try_ends_before_its_claim_and_the_claim_before_the_gateway_calls_it_lost():
    assert CONNECTOR_DEADLINE < CLAIM_LEASE < CONNECTOR_TIMEOUT
    assert timedelta(seconds=5) <= CLAIM_LEASE - CONNECTOR_DEADLINE


async def test_a_jira_that_never_answers_fails_the_try_in_time_and_holds_the_write(db: Database):
    """The create got no answer, so Jira may have made the ticket. The claim starts again from
    then, and the next try looks for the label only once it has passed."""
    connector = JiraWriteConnector(
        HangingJira(),  # type: ignore[arg-type]
        db,
        PRACTICE_SITE,
        deadline=timedelta(seconds=0.2),
    )
    started = asyncio.get_running_loop().time()
    with pytest.raises(JiraUnavailable) as failed:
        # Its own limit, so a deadline that stops working fails here in seconds.
        await asyncio.wait_for(connector.execute(ACTION, WRITE), TIME_LIMIT)
    assert failed.value.retryable is True
    assert asyncio.get_running_loop().time() - started < 2
    record = await connector.records.get(WRITE.text)
    assert record is not None and record.claimed_at is not None and record.ticket_key is None
    with pytest.raises(JiraUnavailable, match="in progress"):
        await asyncio.wait_for(connector.execute(ACTION, WRITE), TIME_LIMIT)


class LosesTheCreateAnswer:
    """Jira makes the ticket, and its answer is lost on the way back, as behind a proxy's 502."""

    def __init__(self, jira: object) -> None:
        self._jira = jira

    def __getattr__(self, name: str) -> object:
        return getattr(self._jira, name)

    async def create_issue(self, issue: NewIssue) -> str:
        await self._jira.create_issue(issue)  # type: ignore[attr-defined]
        raise JiraError("Jira did not answer.")


async def claim_passed(db: Database, key: WriteKey) -> None:
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.jira_writes SET claimed_at = claimed_at - %s"
            " WHERE idempotency_key = %s",
            (CLAIM_LEASE + timedelta(seconds=1), key.text),
        )


async def test_a_retry_soon_after_a_lost_create_answer_makes_no_second_ticket(
    target: Target, db: Database
):
    """Jira Cloud's search can lag behind a create. A retry once looked for the label at once,
    found nothing yet, and made a second ticket."""
    practice = target.needs_practice()
    connector = JiraWriteConnector(
        LosesTheCreateAnswer(target.jira),  # type: ignore[arg-type]
        db,
        target.site,
    )
    with pytest.raises(JiraError):
        await connector.execute(ACTION, WRITE)
    [made] = [t.key for t in await practice.tickets()]
    practice.calls.clear()

    with pytest.raises(JiraUnavailable, match="in progress"):
        await connector.execute(ACTION, WRITE)
    assert list(practice.calls) == []

    await claim_passed(db, WRITE)
    assert await connector.execute(ACTION, WRITE) == made
    assert [t.key for t in await practice.tickets()] == [made]


async def test_a_found_ticket_made_before_the_write_began_is_refused(target: Target, db: Database):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    earlier = practice.now() - timedelta(minutes=10)
    await practice.create("MOCK", "Upgrade", "", [write_label(WRITE)], "Task", created_at=earlier)
    await crashed(connector, WRITE)
    with pytest.raises(WriteRefused, match="before this write began"):
        await connector.execute(ACTION, WRITE)


async def test_the_practice_jira_notes_only_signed_in_calls_and_only_the_latest(target: Target):
    practice = target.needs_practice()
    version = "3" if target.flavor == "cloud" else "2"
    await target.client.get(f"{target.base_url}/rest/api/{version}/project/MOCK")
    assert list(practice.calls) == []
    assert practice.calls.maxlen is not None and practice.calls.maxlen <= 500


async def test_done_since_means_the_same_moment_in_jiras_own_time_zone(target: Target):
    word = marker()
    key = await made(target, f"Done just now {word}")
    await target.jira.move_to_done(key)
    issue = await target.jira.get_issue(key)
    assert issue is not None and issue.done_at is not None
    later = issue.done_at + timedelta(minutes=2)
    earlier = issue.done_at - timedelta(minutes=2)
    project = (target.project,)
    await finds(target, IssueSearch(project, (word,), done_since=earlier), [key])
    await finds(target, IssueSearch(project, (word,), done_since=later), [])


# Create metadata (ADR 0067): what the live check reads. Every test reads only.

SENT = ("project", "summary", "issuetype", "description", "labels")
"""The fields our Make the approved changes block sends with a new ticket."""


async def task_meta(target: Target) -> CreateMeta:
    meta = await target.jira.create_metadata(target.project, "Task")
    assert isinstance(meta, CreateMeta), meta
    return meta


async def test_create_metadata_names_the_issue_type_and_every_field_our_block_sends(
    target: Target,
):
    meta = await task_meta(target)
    assert meta.issue_type is not None and meta.issue_type.name == "Task"
    assert meta.issue_type in meta.issue_types
    fields = {field.field_id: field for field in meta.fields}
    assert set(SENT) <= set(fields)
    assert (fields["summary"].required, fields["summary"].has_default) == (True, False)
    assert fields["summary"].system == "summary"
    for each in meta.fields:
        assert each.field_id and each.name
        assert isinstance(each.required, bool) and isinstance(each.has_default, bool)


async def test_create_metadata_by_the_issue_types_id_is_the_same_as_by_its_name(target: Target):
    meta = await task_meta(target)
    assert meta.issue_type is not None
    by_id = await target.jira.create_metadata(target.project, meta.issue_type.id, by="id")
    assert by_id == meta


async def test_a_required_reporter_is_filled_by_jira_so_a_create_without_it_is_made(
    target: Target,
):
    reporter = next((f for f in (await task_meta(target)).fields if f.field_id == "reporter"), None)
    assert reporter is None or reporter.system == "reporter"
    key = await made(target, f"Made without a reporter {marker()}")
    assert key.startswith(f"{target.project}-")


async def test_an_issue_type_the_project_lacks_is_named_missing(target: Target):
    meta = await target.jira.create_metadata(target.project, f"No such type {marker()}")
    assert isinstance(meta, CreateMeta)
    assert (meta.issue_type, meta.fields) == (None, ())
    assert meta.issue_types


async def test_a_project_that_does_not_exist_is_never_taken_to_fit(target: Target):
    if target.practice is not None:
        target.practice.drop_project("ZZWABNONE")
    meta = await target.jira.create_metadata("ZZWABNONE", "Task")
    assert not (isinstance(meta, CreateMeta) and meta.issue_type is not None), meta


async def test_a_refused_key_is_key_refused_at_once(target: Target):
    jira = target.with_a_wrong_key()
    assert await jira.create_metadata(target.project, "Task") == MetaRefused()
    assert await jira.check() == "token_refused"
    assert target.waits.seconds == []


async def test_create_metadata_reads_every_page(target: Target):
    practice = target.needs_practice()
    whole = await task_meta(target)
    practice.createmeta_page_limit = 3
    practice.calls.clear()
    assert await task_meta(target) == whole
    assert len(practice.calls) == -(-len(whole.issue_types) // 3) + -(-len(whole.fields) // 3)


async def test_a_busy_jira_is_no_answer_at_once_whatever_its_retry_after(target: Target):
    practice = target.needs_practice()
    practice.fail_next(429, retry_after=30)
    assert await target.jira.create_metadata(target.project, "Task") == MetaNoAnswer("busy", 429)
    assert target.waits.seconds == []


async def test_a_jira_that_is_down_is_no_answer_after_one_try(target: Target):
    practice = target.needs_practice()
    practice.fail_next(503, times=3)
    assert await target.jira.create_metadata(target.project, "Task") == MetaNoAnswer("down", 503)
    assert [practice.take_failure() is not None for _ in range(3)] == [True, True, False]
    assert target.waits.seconds == []


async def test_a_forbidden_create_check_is_forbidden(target: Target):
    practice = target.needs_practice()
    practice.fail_next(403)
    assert await target.jira.create_metadata(target.project, "Task") == MetaForbidden()


async def test_a_data_center_older_than_8_4_is_not_offered(target: Target):
    practice = target.needs_practice()
    if target.flavor != "datacenter":
        pytest.skip("only Data Center below 8.4 lacks the call")
    practice.server_version = "8.3.5"
    assert await target.jira.create_metadata(target.project, "Task") == MetaNotOffered("8.3.5")


async def test_a_create_check_that_never_answers_ends_in_its_own_time():
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3600)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(hang)) as client:
        jira = JiraRestAdapter(PRACTICE_BASE, "cloud", JiraAuth.bearer("t"), client)
        started = asyncio.get_running_loop().time()
        result = await asyncio.wait_for(
            jira.create_metadata("MOCK", "Task", timeout=0.2), TIME_LIMIT
        )
    assert result == MetaNoAnswer("timeout")
    assert asyncio.get_running_loop().time() - started < 2
    assert META_CALL_SECONDS == 3.0


async def test_an_empty_label_search_never_authorizes_another_create(
    target: Target, db: Database, monkeypatch: pytest.MonkeyPatch
):
    practice = target.needs_practice()
    lossy = JiraWriteConnector(
        LosesTheCreateAnswer(target.jira),  # type: ignore[arg-type]
        db,
        target.site,
    )
    with pytest.raises(JiraUnavailable):
        await lossy.execute(ACTION, WRITE)
    await claim_passed(db, WRITE)
    [original] = await practice.tickets()
    before = await lossy.records.get(WRITE.text)
    inspector = JiraWriteConnector(target.jira, db, target.site)
    assert await inspector.check_existing(ACTION, WRITE) == original.key
    assert await lossy.records.get(WRITE.text) == before

    # Rebuild the connector as after a process restart. Neither an empty index nor a
    # failed lookup may drop the key. Later visibility safely completes the write.
    resumed = JiraWriteConnector(target.jira, db, target.site)
    with monkeypatch.context() as patch:

        async def lag(project: str, label: str) -> None:
            return None

        patch.setattr(target.jira, "find_by_label", lag)
        with pytest.raises(JiraUnavailable, match="No ticket is visible"):
            await resumed.execute(ACTION, WRITE)
    assert [t.key for t in await practice.tickets()] == [original.key]
    practice.fail_next(503, times=3)
    with pytest.raises(JiraUnavailable, match="Could not verify"):
        await resumed.execute(ACTION, WRITE)
    assert await resumed.execute(ACTION, WRITE) == original.key
    assert [t.key for t in await practice.tickets()] == [original.key]


async def test_a_crash_before_the_create_does_not_turn_a_miss_into_permission(
    target: Target, db: Database
):
    practice = target.needs_practice()
    connector = JiraWriteConnector(target.jira, db, target.site)
    await crashed(connector, WRITE)
    with pytest.raises(JiraUnavailable, match="No ticket is visible"):
        await connector.execute(ACTION, WRITE)
    assert await practice.tickets() == []
    assert await connector.records.get(WRITE.text) is not None


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.PoolTimeout,
        httpx.ReadTimeout,
        httpx.WriteTimeout,
    ],
)
async def test_only_a_proven_pre_send_failure_allows_a_second_create(
    db: Database, failure: type[httpx.HTTPError]
):
    requests: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        if len(requests) == 1:
            raise failure("TEST - please ignore")
        return httpx.Response(201, json={"key": "MOCK-1"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        jira = JiraRestAdapter(PRACTICE_BASE, "datacenter", JiraAuth.bearer("t"), client)
        connector = JiraWriteConnector(jira, db, PRACTICE_SITE)
        if failure in (httpx.ReadTimeout, httpx.WriteTimeout):
            with pytest.raises(JiraUnconfirmed):
                await connector.execute(ACTION, WRITE)
            with pytest.raises(JiraUnconfirmed, match="in progress"):
                await connector.execute(ACTION, WRITE)
            assert requests == ["POST"]
        else:
            with pytest.raises(JiraNotSent):
                await connector.execute(ACTION, WRITE)
            assert await connector.records.get(WRITE.text) is None
            assert await connector.execute(ACTION, WRITE) == "MOCK-1"
            assert requests == ["POST", "POST"]
