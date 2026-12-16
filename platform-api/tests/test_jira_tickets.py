"""The Read block's Jira source (ENGINE-PLAN 2.2): a query runs inside one project Jira's key can
reach, as `project = "P" AND (<where>) ORDER BY <order>`, and only that project's tickets pass
on, at most the cap (DG13)."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration.jira import (
    JiraIssue,
    JiraProject,
    JiraUnavailable,
    JiraUnreached,
    SearchResult,
)
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.jira_tickets import QUERY_REFUSED, JiraTickets
from platform_api.orchestration.n8n_calls import (
    GITHUB_RELEASES,
    JIRA_TICKETS,
    READ_LIMIT,
    Answer,
    NodeOption,
    ReadRefused,
    Refused,
    TryLater,
    read_answer,
)
from platform_api.orchestration.system_jira import CANT_READ
from tests.conftest import PostgresUrls, truncate_all
from tests.practice import PracticeKit

pytestmark = pytest.mark.anyio

CLOSED_THIS_WEEK = "statusCategory = Done AND resolved >= startOfWeek() ORDER BY resolved DESC"
"""The JQL the drafter wrote for the walkthrough's request (3 Dec 2026)."""
MADE = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
WEEK = timedelta(days=7)


def ticket(key: str) -> JiraIssue:
    return JiraIssue(key, key.split("-")[0], f"Ticket {key}", "", "To Do", MADE, None, MADE)


@dataclass
class Jira:
    """Jira's search as the reader calls it."""

    issues: list[JiraIssue] = field(default_factory=list[JiraIssue])
    cut_off: bool = False
    asked: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])

    async def jql(self, jql: str, limit: int) -> SearchResult:
        self.asked.append((jql, limit))
        return SearchResult(self.issues, self.cut_off)

    async def projects(self) -> list[JiraProject]:
        raise AssertionError("a read lists no project")

    def browse_url(self, key: str) -> str:
        return f"https://jira.example/browse/{key}"


@pytest.mark.parametrize(
    ("query", "sent"),
    [
        (
            CLOSED_THIS_WEEK,
            'project = "MOCK" AND (statusCategory = Done AND resolved >= startOfWeek()) '
            "ORDER BY resolved DESC",
        ),
        (None, 'project = "MOCK"'),
        ("  ", 'project = "MOCK"'),
        ("order by created asc", 'project = "MOCK" ORDER BY created asc'),
        ("(a = 1) OR (b = 2)", 'project = "MOCK" AND ((a = 1) OR (b = 2))'),
        ("labels = reorder by", 'project = "MOCK" AND (labels = reorder by)'),
        ('text ~ "order by (me"', 'project = "MOCK" AND (text ~ "order by (me")'),
        (
            "summary ~ 'it\\'s ) OR (' ORDER BY key",
            'project = "MOCK" AND (summary ~ ' + "'it\\'s ) OR (') ORDER BY key",
        ),
    ],
)
async def test_a_query_runs_inside_its_project_with_its_order_kept_last(
    query: str | None, sent: str
):
    jira = Jira()
    await JiraTickets(jira).read(JIRA_TICKETS, "MOCK", query)
    assert jira.asked == [(sent, READ_LIMIT)]


@pytest.mark.parametrize(
    "query",
    [
        "statusCategory = Done) OR (project = OPS",
        "statusCategory = Done) ORDER BY (created",
        "(statusCategory = Done",
        "statusCategory = Done)",
        'text ~ "never closed',
        "summary ~ 'it\\' OR project = OPS",
        "\\( ) OR project = OPS OR (summary ~ x \\)",
    ],
)
async def test_a_query_that_could_reach_past_its_project_is_refused_and_never_sent(query: str):
    jira = Jira()
    read = await JiraTickets(jira).read(JIRA_TICKETS, "MOCK", query)
    assert isinstance(read, ReadRefused)
    assert isinstance(read_answer(read), Refused), "n8n's next try is refused the same way"
    assert jira.asked == []


@pytest.mark.parametrize(
    ("source", "place"),
    [
        (JIRA_TICKETS, "mock"),
        (JIRA_TICKETS, 'MOCK" OR project = "OPS'),
        (JIRA_TICKETS, ""),
        (GITHUB_RELEASES, "MOCK"),
    ],
)
async def test_a_place_that_is_not_a_jira_project_key_is_refused_unasked(source: str, place: str):
    jira = Jira([ticket("OPS-1")])
    read = await JiraTickets(jira).read(source, place, None)
    assert isinstance(read, ReadRefused)
    assert isinstance(read_answer(read), Refused), "n8n's next try is refused the same way"
    assert jira.asked == []


async def test_any_project_the_key_reaches_is_read_not_only_the_team_s(db: Database):
    kit = PracticeKit(db, projects=("MOCK",))
    await kit.store.create("OPS", "Someone else's", "", [], "Task")

    read = await JiraTickets(kit.jira).read(JIRA_TICKETS, "OPS", None)

    assert isinstance(read, list)
    assert [item["id"] for item in read] == ["OPS-1"]


def refusing_jira(caught: list[str]) -> JiraRestAdapter:
    """A real Jira's answer for a project its key can't see: Jira can't tell that apart from a
    project it doesn't have."""

    def answer(request: httpx.Request) -> httpx.Response:
        caught.append(request.url.params["jql"])
        said = "The value 'HR' does not exist for the field 'project'."
        return httpx.Response(400, json={"errorMessages": [said], "errors": {}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return JiraRestAdapter("https://jira.example", "datacenter", JiraAuth.bearer("t"), client)


async def test_a_project_the_key_can_t_reach_fails_in_words_that_name_it(
    caplog: pytest.LogCaptureFixture,
):
    asked: list[str] = []
    with caplog.at_level(logging.WARNING):
        read = await JiraTickets(refusing_jira(asked)).read(JIRA_TICKETS, "HR", None)

    assert isinstance(read, ReadRefused)
    assert "HR" in read.detail and "Jira refused" in read.detail
    assert "does not exist" not in read.detail, "Jira's own words stay in the log"
    assert "does not exist for the field 'project'" in caplog.text
    assert isinstance(read_answer(read), Refused)
    assert asked == ['project = "HR"'], "Jira is asked once"


async def test_the_places_are_the_projects_jira_s_key_can_see(db: Database):
    kit = PracticeKit(db, projects=("MOCK",))
    await kit.store.create("OPS", "Someone else's", "", [], "Task")
    assert await JiraTickets(kit.jira).places(JIRA_TICKETS) == [
        NodeOption("MOCK", "MOCK"),
        NodeOption("OPS", "OPS"),
    ]
    assert await JiraTickets(kit.jira).places(GITHUB_RELEASES) == []


async def test_a_jira_that_can_t_list_its_projects_offers_none_and_says_why_in_the_log(
    db: Database, caplog: pytest.LogCaptureFixture
):
    kit = PracticeKit(db, projects=("MOCK",))
    kit.store.fail_next(503, times=3)
    with caplog.at_level(logging.WARNING):
        assert await JiraTickets(kit.jira).places(JIRA_TICKETS) == []
    assert "list the projects" in caplog.text


async def test_only_the_project_s_tickets_pass_on_whatever_jira_sends():
    jira = Jira([ticket("MOCK-1"), ticket("OPS-7"), ticket("MOCK-2")])
    read = await JiraTickets(jira).read(JIRA_TICKETS, "MOCK", None)
    answer = read_answer(read)
    assert isinstance(answer, Answer)
    assert [item["id"] for item in answer.items] == ["MOCK-1", "MOCK-2"]


async def test_a_read_asks_for_the_cap_and_says_when_jira_had_more():
    jira = Jira([ticket(f"MOCK-{n}") for n in range(1, READ_LIMIT + 1)], cut_off=True)
    answer = read_answer(await JiraTickets(jira).read(JIRA_TICKETS, "MOCK", None))
    assert isinstance(answer, Answer)
    assert (len(answer.items), answer.cut_off) == (READ_LIMIT, True)
    assert [limit for _, limit in jira.asked] == [READ_LIMIT]

    jira.cut_off = False
    answer = read_answer(await JiraTickets(jira).read(JIRA_TICKETS, "MOCK", None))
    assert isinstance(answer, Answer) and answer.cut_off is False


def searches(kit: PracticeKit) -> int:
    return sum(call.endswith("/search") for call in kit.store.calls)


async def test_each_ticket_passes_on_as_one_item_with_what_a_person_reads(db: Database):
    kit = PracticeKit(db)
    await kit.store.create("MOCK", "Fix the login", "Steps...", [], "Bug", assignee="Dana Lim")
    await kit.store.create("OPS", "Someone else's", "", [], "Task")
    await kit.store.create("MOCK", "Still open", "", [], "Task")
    done = await kit.store.mark_done("MOCK-1")
    assert done is not None and done.done_at is not None

    read = await JiraTickets(kit.jira).read(JIRA_TICKETS, "MOCK", "statusCategory = Done")

    assert read == [
        {
            "kind": "ticket",
            "id": "MOCK-1",
            "title": "Fix the login",
            "status": "Done",
            "issue_type": "Bug",
            "assignee": "Dana Lim",
            "created_at": done.created_at.astimezone(UTC).isoformat(),
            "updated_at": done.updated_at.astimezone(UTC).isoformat(),
            "done_at": done.done_at.astimezone(UTC).isoformat(),
            "url": "/jira/MOCK-1",
        }
    ]


async def test_a_query_jira_refuses_is_refused_in_our_words_and_jira_is_asked_once(
    db: Database, caplog: pytest.LogCaptureFixture
):
    """Jira's own words can name projects, fields or users the platform's account sees, so they
    go to the platform team's log, never back to the block (the safety review's m4)."""
    kit = PracticeKit(db)
    with caplog.at_level(logging.WARNING):
        read = await JiraTickets(kit.jira).read(JIRA_TICKETS, "MOCK", "nosuchfield = 1")
    assert read == ReadRefused(QUERY_REFUSED.format(project="MOCK"))
    assert "'nosuchfield'" in caplog.text
    assert isinstance(read_answer(read), Refused)
    assert searches(kit) == 1


@pytest.mark.parametrize(
    ("failed", "said"),
    [
        (JiraUnreached("Jira could not be reached: ConnectTimeout."), "Jira didn’t answer."),
        (JiraUnavailable("Jira could not search. Jira said: x", 503), "Jira didn’t answer."),
        (
            JiraUnavailable("Jira could not search.", 429),
            "Jira is limiting how often we can ask it. Try again later.",
        ),
        (JiraUnavailable(CANT_READ), CANT_READ),
        (
            JiraUnavailable("Jira could not search. Jira said: x", 302),
            "Jira sent an answer that could not be read.",
        ),
    ],
    ids=["out of reach", "down", "limited", "a key we can't use", "a sign-in page"],
)
async def test_a_read_that_gave_nothing_says_why_and_never_in_jira_s_words(
    failed: JiraUnavailable, said: str
):
    """#554 and its review: only a Jira that gave no answer is said not to have answered."""

    class Failing(Jira):
        async def jql(self, jql: str, limit: int) -> SearchResult:
            raise failed

    read = await JiraTickets(Failing()).read(JIRA_TICKETS, "MOCK", None)
    assert read_answer(read) == TryLater(said, shown=True)


async def test_a_jira_that_is_down_is_tried_again_later(db: Database):
    kit = PracticeKit(db)
    kit.store.fail_next(503, times=3)
    read = await JiraTickets(kit.jira).read(JIRA_TICKETS, "MOCK", None)
    assert isinstance(read_answer(read), TryLater)


SGT = ZoneInfo("Asia/Singapore")
FRIDAY_5PM = datetime(2026, 12, 4, 17, 0, tzinfo=SGT)


@dataclass
class Clocked:
    kit: PracticeKit
    clock: dict[str, datetime]

    async def done(self, project: str, title: str, at: datetime) -> str:
        """A ticket made a week before and moved to Done at this moment."""
        made = await self.kit.store.create(project, title, "", [], "Task", created_at=at - WEEK)
        self.clock["now"] = at
        await self.kit.store.mark_done(made.key)
        self.clock["now"] = FRIDAY_5PM
        return made.key

    async def keys(self, query: str) -> list[str]:
        read = await JiraTickets(self.kit.jira).read(JIRA_TICKETS, "MOCK", query)
        assert isinstance(read, list), read
        return [str(item["id"]) for item in read]


@pytest.fixture
async def friday(postgres: PostgresUrls) -> AsyncIterator[Clocked]:
    """The practice Jira on Friday 4 Dec 2026 at 17:00 in Singapore, its account's zone."""
    truncate_all(postgres.owner)
    clock = {"now": FRIDAY_5PM}
    db = Database(postgres.contexts, clock=lambda: clock["now"])
    await db.open()
    try:
        yield Clocked(PracticeKit(db), clock)
    finally:
        await db.close()


async def test_the_walkthrough_s_query_reads_this_week_s_closed_tickets_newest_first(
    friday: Clocked,
):
    """Jira's week starts on Sunday by default, in the account's zone."""
    await friday.done("MOCK", "Saturday night", datetime(2026, 11, 28, 23, 30, tzinfo=SGT))
    sunday = await friday.done("MOCK", "Just after", datetime(2026, 11, 29, 0, 30, tzinfo=SGT))
    thursday = await friday.done("MOCK", "Thursday", datetime(2026, 12, 3, 15, 0, tzinfo=SGT))
    monday = await friday.done("MOCK", "Monday", datetime(2026, 11, 30, 10, 0, tzinfo=SGT))
    await friday.done("OPS", "Another project", datetime(2026, 12, 2, 9, 0, tzinfo=SGT))
    await friday.kit.store.create("MOCK", "Still open", "", [], "Task")

    assert await friday.keys(CLOSED_THIS_WEEK) == [thursday, monday, sunday]


async def test_today_and_the_last_update_read_as_jira_reads_them(friday: Clocked):
    morning = await friday.done("MOCK", "This morning", datetime(2026, 12, 4, 8, 0, tzinfo=SGT))
    last_night = await friday.done("MOCK", "Last night", datetime(2026, 12, 3, 23, 0, tzinfo=SGT))
    open_one = await friday.kit.store.create("MOCK", "Open", "", [], "Task")

    assert await friday.keys("resolved >= startOfDay()") == [morning]
    assert await friday.keys("resolutiondate >= startOfDay() ORDER BY resolved ASC") == [morning]
    assert (await friday.keys("ORDER BY resolved DESC"))[-1] == open_one.key, "no date comes last"
    assert await friday.keys("ORDER BY updated ASC") == [last_night, morning, open_one.key]


async def test_a_date_counted_back_from_now_reads_as_jira_reads_it(friday: Clocked):
    """Real Jira takes -3d, -1w, now() and startOfDay(-3d). The drafter writes them."""

    async def open_since(title: str, at: datetime) -> str:
        return (await friday.kit.store.create("MOCK", title, "", [], "Task", created_at=at)).key

    four_days = await open_since("Four days", FRIDAY_5PM - timedelta(days=4))
    two_days = await open_since("Two days", FRIDAY_5PM - timedelta(days=2))
    eight_days = await open_since("Eight days", FRIDAY_5PM - timedelta(days=8))
    await friday.done("MOCK", "Closed long ago", FRIDAY_5PM - timedelta(days=9))

    stale = "statusCategory != Done AND updated <= -3d ORDER BY updated ASC"
    assert await friday.keys(stale) == [eight_days, four_days]
    assert await friday.keys('statusCategory != Done AND updated <= "-1w"') == [eight_days]
    assert await friday.keys("statusCategory != Done AND updated >= -72h") == [two_days]
    assert await friday.keys(
        "statusCategory != Done AND updated <= now() ORDER BY key ASC"
    ) == sorted([four_days, two_days, eight_days])
    assert await friday.keys(
        "statusCategory != Done AND updated < startOfDay(-3d) ORDER BY updated ASC"
    ) == [eight_days, four_days]
