import logging
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from platform_api.builder import TAG_PATTERN, Builder, Watchlist
from platform_api.builder.lifecycle import RESTORE_WINDOW, TooLate
from platform_api.builder.models import AddSoftware, WatchlistView
from platform_api.builder.service import NothingToCheck
from platform_api.builder.watchlist import (
    NeverAtThatAddress,
    NoMoveReported,
    NoSuchSoftware,
    RepoAddedAgainSinceRemoval,
    RepoAlreadyWatched,
    WatchlistFull,
    nothing_watched,
)
from platform_api.db import Database
from platform_api.orchestration import (
    Binding,
    Checked,
    CouldNotCheck,
    FromFirstCheck,
    FromTicketDone,
    Given,
    KnownNewest,
    LastCheck,
    OpenTicket,
    PendingTicket,
    RunSpec,
    RunStarted,
    ScheduleBook,
    SoftwareFacts,
    SoftwareSource,
    Standing,
    WatchedSoftware,
    WatchlistStanding,
    WatchlistTask,
)
from platform_api.orchestration.watch import status_of
from platform_api.shared import ApprovalId, Principal, ProposalId, RunId, SoftwareId, UseCaseId
from tests.conftest import PostgresUrls, truncate_all
from tests.support import ALICE, CAROL, NOW, MovingClock

pytestmark = pytest.mark.anyio

RUN = RunId("run_1")
LATER = NOW + timedelta(hours=1)


def standing_of(facts: SoftwareFacts) -> Standing:
    return Standing(facts, status_of(facts))


@dataclass
class FakeFacts:
    """Orchestration's answer, by software id. Unknown software has no facts yet."""

    known: dict[SoftwareId, SoftwareFacts] = field(default_factory=lambda: {})
    last_check: LastCheck | None = None
    asked: list[tuple[UseCaseId, Mapping[SoftwareId, Given | None]]] = field(
        default_factory=lambda: []
    )

    async def standings(
        self, use_case_id: UseCaseId, given: Mapping[SoftwareId, Given | None]
    ) -> WatchlistStanding:
        self.asked.append((use_case_id, dict(given)))
        software = {
            software_id: standing_of(
                self.known.get(software_id, SoftwareFacts(typed, None, None, None))
            )
            for software_id, typed in given.items()
        }
        return WatchlistStanding(software, self.last_check)


@dataclass
class FakeRuns:
    async def start_run(self, spec: RunSpec, principal: Principal, idempotency_key: str):
        return RunStarted(RunId("run_1"), created=True)


@pytest.fixture
def facts() -> FakeFacts:
    return FakeFacts()


@pytest.fixture
def watchlist(db: Database, facts: FakeFacts) -> Watchlist:
    return Watchlist(db, facts, ScheduleBook(db))


@pytest.fixture
def clock() -> MovingClock:
    return MovingClock()


@pytest.fixture
def timed_facts() -> FakeFacts:
    return FakeFacts()


@pytest.fixture
async def timed(
    postgres: PostgresUrls, clock: MovingClock, timed_facts: FakeFacts
) -> AsyncIterator[Watchlist]:
    truncate_all(postgres.owner)
    database = Database(postgres.contexts, clock=clock)
    await database.open()
    try:
        yield Watchlist(database, timed_facts, ScheduleBook(database))
    finally:
        await database.close()


@pytest.fixture
def builder(db: Database, watchlist: Watchlist) -> Builder:
    return Builder(db, FakeRuns(), watchlist, "http://localhost:8080")


def software(name: str, repo: str, our_version: str | None = None) -> AddSoftware:
    return AddSoftware(name=name, repo=repo, our_version=our_version)


LANGGRAPH = software("LangGraph", "langchain-ai/langgraph", "1.2.14")
REDIS = software("Redis", "redis/redis")


async def added(watchlist: Watchlist, body: AddSoftware, by: Principal = ALICE) -> WatchlistView:
    result = await watchlist.add(by, body)
    assert isinstance(result, WatchlistView)
    return result


def ids(view: WatchlistView) -> dict[str, SoftwareId]:
    return {row.name: row.id for row in view.software}


async def test_nothing_watched_is_a_version_of_the_watchlist_with_an_empty_list(
    watchlist: Watchlist, db: Database
):
    """ADR 0082: Deploy to live again asks this before it asks anyone. Each list edit is a
    version, so the version that emptied the list is nothing watched and the one before isn't."""
    listed = await added(watchlist, LANGGRAPH)
    emptied = await watchlist.remove(ALICE, ids(listed)["LangGraph"])
    assert isinstance(emptied, WatchlistView)
    async with db.connection("builder") as conn:
        assert await nothing_watched(conn, listed.use_case_id, listed.version) is False
        assert await nothing_watched(conn, emptied.use_case_id, emptied.version) is True
        assert await nothing_watched(conn, "uc_none", 1) is False


async def test_there_is_no_watchlist_until_the_first_software_is_added(
    watchlist: Watchlist, facts: FakeFacts
):
    assert await watchlist.view() is None
    assert facts.asked == []


async def test_the_first_add_makes_the_watchlist_use_case_with_the_software_in_version_one(
    watchlist: Watchlist, builder: Builder
):
    view = await added(watchlist, LANGGRAPH, by=CAROL)
    assert view.use_case_id.startswith("uc_")
    assert (view.version, view.ticket_project, view.last_check) == (1, "MOCK", None)
    assert view.schedule is not None
    assert (view.schedule.day, view.schedule.at, view.schedule.time_zone) == (
        "monday",
        "09:00",
        "Asia/Singapore",
    )
    assert (view.schedule.owner, view.schedule.owner_name) == ("carol", "Carol")
    [row] = view.software
    assert row.id.startswith("sw_") and len(row.id) == 29
    assert (row.name, row.source.ref, row.source.kind) == (
        "LangGraph",
        "langchain-ai/langgraph",
        "github",
    )
    assert row.source.url == "https://github.com/langchain-ai/langgraph/releases"
    assert (row.our_version, row.status, row.added_by) == ("1.2.14", "not_checked", "carol")
    assert row.our_version_source is not None
    assert (row.our_version_source.kind, row.our_version_source.at) == ("given", row.added_at)
    assert (row.newest_version, row.checked_at, row.problem) == (None, None, None)
    assert (row.open_ticket, row.approval_id) == (None, None)

    use_case = await builder.get_use_case(view.use_case_id)
    assert use_case is not None
    assert (use_case.template, use_case.name, use_case.version, use_case.owner) == (
        "software_watchlist",
        "Software watchlist",
        1,
        "carol",
    )
    assert use_case.params == {"ticket_project": "MOCK"}
    assert use_case.instruction.startswith("Check the team’s watched software")
    assert await watchlist.view() == view


async def test_adding_and_removing_make_new_versions_and_keep_the_rest_of_the_list(
    watchlist: Watchlist, builder: Builder, facts: FakeFacts
):
    first = await added(watchlist, LANGGRAPH)
    second = await added(watchlist, REDIS)
    assert (first.version, second.version) == (1, 2)
    assert second.use_case_id == first.use_case_id
    assert [row.name for row in second.software] == ["LangGraph", "Redis"]
    langgraph, redis = ids(second)["LangGraph"], ids(second)["Redis"]
    assert ids(first)["LangGraph"] == langgraph

    third = await watchlist.remove(ALICE, langgraph)
    assert isinstance(third, WatchlistView)
    assert third.version == 3
    assert [row.id for row in third.software] == [redis]
    redis_row = third.software[0]
    assert (redis_row.our_version, redis_row.our_version_source) == (None, None)

    use_case = await builder.get_use_case(first.use_case_id)
    assert use_case is not None and use_case.version == 3
    assert facts.asked[-1] == (UseCaseId(first.use_case_id), {redis: None})
    assert facts.asked[-2][1] == {
        langgraph: Given("1.2.14", first.software[0].added_at),
        redis: None,
    }


async def test_a_repository_is_watched_once_whatever_its_case(watchlist: Watchlist):
    first = await added(watchlist, LANGGRAPH)
    again = await watchlist.add(ALICE, software("LangGraph again", "LangChain-AI/LangGraph"))
    assert again == RepoAlreadyWatched("LangChain-AI/LangGraph")
    view = await watchlist.view()
    assert view is not None and view.version == first.version == 1


async def test_removing_software_that_is_not_listed_changes_nothing(watchlist: Watchlist):
    nope = SoftwareId("sw_nope")
    assert await watchlist.remove(ALICE, nope) == NoSuchSoftware(nope)
    view = await added(watchlist, LANGGRAPH)
    assert await watchlist.remove(ALICE, nope) == NoSuchSoftware(nope)
    assert await watchlist.view() == view


async def test_restoring_removed_software_lists_it_again_as_it_was(
    watchlist: Watchlist, facts: FakeFacts
):
    first = await added(watchlist, LANGGRAPH)
    both = await added(watchlist, REDIS)
    langgraph, redis = ids(both)["LangGraph"], ids(both)["Redis"]
    facts.known = {
        langgraph: SoftwareFacts(Given("1.2.14", NOW), Checked(RUN, LATER, "1.2.16"), None, None)
    }
    shown = await watchlist.view()
    assert shown is not None
    before = next(row for row in shown.software if row.id == langgraph)
    removed = await watchlist.remove(ALICE, langgraph)
    assert isinstance(removed, WatchlistView) and removed.version == 3

    restored = await watchlist.restore(ALICE, langgraph)
    assert isinstance(restored, WatchlistView)
    assert restored.version == 4
    assert next(row for row in restored.software if row.id == langgraph) == before
    assert before.newest_version == "1.2.16", "what the platform learned comes back with it"
    assert facts.asked[-1][1] == {
        redis: None,
        langgraph: Given("1.2.14", first.software[0].added_at),
    }
    assert await watchlist.restore(ALICE, langgraph) == restored, "a repeat restore changes nothing"
    again = await watchlist.view()
    assert again is not None and again.version == 4


async def test_restoring_software_that_was_never_listed_changes_nothing(watchlist: Watchlist):
    nope = SoftwareId("sw_nope")
    assert await watchlist.restore(ALICE, nope) == NoSuchSoftware(nope)
    view = await added(watchlist, LANGGRAPH)
    assert await watchlist.restore(ALICE, nope) == NoSuchSoftware(nope)
    assert await watchlist.view() == view


async def test_a_repository_added_again_since_its_removal_cannot_be_restored(
    watchlist: Watchlist,
):
    first = await added(watchlist, LANGGRAPH)
    old = first.software[0].id
    await watchlist.remove(ALICE, old)
    again = await added(watchlist, software("LangGraph", "LangChain-AI/LangGraph"))
    assert ids(again)["LangGraph"] != old
    refused = RepoAddedAgainSinceRemoval("langchain-ai/langgraph")
    assert await watchlist.restore(ALICE, old) == refused
    assert await watchlist.view() == again


async def test_removed_software_can_be_restored_until_a_day_after_its_removal(
    timed: Watchlist, clock: MovingClock
):
    langgraph = ids(await added(timed, LANGGRAPH))["LangGraph"]
    await added(timed, REDIS)
    clock.now = NOW + timedelta(hours=3)
    await timed.remove(ALICE, langgraph)
    clock.now += RESTORE_WINDOW
    restored = await timed.restore(ALICE, langgraph)
    assert isinstance(restored, WatchlistView)
    assert ids(restored)["LangGraph"] == langgraph


async def test_restoring_more_than_a_day_after_the_removal_is_refused(
    timed: Watchlist, clock: MovingClock
):
    langgraph = ids(await added(timed, LANGGRAPH))["LangGraph"]
    await added(timed, REDIS)
    removed_at = NOW + timedelta(hours=3)
    clock.now = removed_at
    left = await timed.remove(ALICE, langgraph)
    assert isinstance(left, WatchlistView)
    clock.now = removed_at + RESTORE_WINDOW + timedelta(seconds=1)
    assert await timed.restore(ALICE, langgraph) == TooLate(removed_at + RESTORE_WINDOW)
    after = await timed.view()
    assert after is not None
    assert (after.version, ids(after)) == (left.version, ids(left))


async def test_the_day_to_restore_counts_from_the_latest_removal(
    timed: Watchlist, clock: MovingClock
):
    langgraph = ids(await added(timed, LANGGRAPH))["LangGraph"]
    await timed.remove(ALICE, langgraph)
    clock.now = NOW + timedelta(hours=20)
    await timed.restore(ALICE, langgraph)
    removed_again = NOW + timedelta(hours=30)
    clock.now = removed_again
    await timed.remove(ALICE, langgraph)
    clock.now = removed_again + timedelta(hours=5)
    await added(timed, REDIS)
    clock.now = removed_again + RESTORE_WINDOW
    restored = await timed.restore(ALICE, langgraph)
    assert isinstance(restored, WatchlistView)
    assert sorted(ids(restored)) == ["LangGraph", "Redis"]


async def test_restoring_into_a_full_list_is_refused(watchlist: Watchlist):
    for n in range(100):
        await added(watchlist, software(f"Tool {n}", f"owner/tool-{n}"))
    full = await watchlist.view()
    assert full is not None
    gone = ids(full)["Tool 0"]
    await watchlist.remove(ALICE, gone)
    refilled = await added(watchlist, software("One more", "owner/one-more"))
    assert await watchlist.restore(ALICE, gone) == WatchlistFull(100)
    assert await watchlist.view() == refilled


async def test_the_list_holds_a_hundred_software_at_most(watchlist: Watchlist):
    for n in range(100):
        await added(watchlist, software(f"Tool {n}", f"owner/tool-{n}"))
    assert await watchlist.add(ALICE, software("One more", "owner/one-more")) == WatchlistFull(100)
    view = await watchlist.view()
    assert view is not None and (view.version, len(view.software)) == (100, 100)


async def listed(watchlist: Watchlist, *names: str) -> dict[str, SoftwareId]:
    view = None
    for name in names:
        view = await added(watchlist, software(name, f"owner/{name.lower()}", "1.0.0"))
    assert view is not None
    return ids(view)


async def test_software_that_needs_a_person_comes_first_then_by_name(
    watchlist: Watchlist, facts: FakeFacts
):
    by_name = await listed(watchlist, "Zed", "Yarn", "Xerox", "Wget", "Vim", "Uno", "Tmux", "ant")
    given = Given("1.0.0", NOW)
    pending = PendingTicket(ProposalId("prp_1"), 0, "2.0.0", ApprovalId("apr_1"))
    facts.known = {
        by_name["Zed"]: SoftwareFacts(given, Checked(RUN, LATER, "1.0.0"), None, None),
        by_name["Yarn"]: SoftwareFacts(given, Checked(RUN, LATER, "2.0.0"), None, None),
        by_name["Xerox"]: SoftwareFacts(given, Checked(RUN, LATER, "2.0.0"), pending, None),
        by_name["Wget"]: SoftwareFacts(given, CouldNotCheck(RUN, LATER, "GitHub 404"), None, None),
        by_name["Vim"]: SoftwareFacts(given, None, None, None),
        by_name["Uno"]: SoftwareFacts(
            given, Checked(RUN, LATER, "2.0.0"), None, OpenTicket("MOCK-1", "2.0.0")
        ),
        by_name["ant"]: SoftwareFacts(given, Checked(RUN, LATER, "1.0.0"), None, None),
        by_name["Tmux"]: SoftwareFacts(given, Checked(RUN, LATER, "1.0.0"), None, None),
    }
    view = await watchlist.view()
    assert view is not None
    assert [(row.name, row.status) for row in view.software] == [
        ("Wget", "cant_check"),
        ("Yarn", "behind"),
        ("Xerox", "awaiting_approval"),
        ("Uno", "ticket_open"),
        ("Vim", "not_checked"),
        ("ant", "up_to_date"),
        ("Tmux", "up_to_date"),
        ("Zed", "up_to_date"),
    ]


async def test_the_view_shows_each_fact_the_platform_learned(
    watchlist: Watchlist, facts: FakeFacts
):
    by_name = await listed(watchlist, "Alpha", "Beta", "Gamma")
    facts.known = {
        by_name["Alpha"]: SoftwareFacts(
            FromTicketDone("2.0.0", LATER, "MOCK-7"), Checked(RUN, LATER, "2.0.0"), None, None
        ),
        by_name["Beta"]: SoftwareFacts(
            FromFirstCheck("1.5.0", NOW),
            Checked(RUN, LATER, "1.6.0"),
            PendingTicket(ProposalId("prp_1"), 0, "1.6.0", None),
            None,
        ),
        by_name["Gamma"]: SoftwareFacts(
            Given("1.0.0", NOW),
            CouldNotCheck(
                RUN, LATER, "GitHub couldn’t find that repository, or its key can’t see it."
            ),
            None,
            OpenTicket("MOCK-9", "1.1.0"),
        ),
    }
    facts.last_check = LastCheck(RUN, "succeeded", NOW)
    view = await watchlist.view()
    assert view is not None
    assert view.last_check is not None
    assert (view.last_check.run_id, view.last_check.state, view.last_check.started_at) == (
        RUN,
        "succeeded",
        NOW,
    )
    rows = {row.name: row for row in view.software}
    alpha, beta, gamma = rows["Alpha"], rows["Beta"], rows["Gamma"]
    assert (alpha.our_version, alpha.status, alpha.newest_version, alpha.checked_at) == (
        "2.0.0",
        "up_to_date",
        "2.0.0",
        LATER,
    )
    assert alpha.our_version_source is not None
    assert (alpha.our_version_source.kind, alpha.our_version_source.ticket) == (
        "ticket_done",
        "MOCK-7",
    )
    assert alpha.our_version_source.at == LATER
    assert (beta.status, beta.approval_id) == ("awaiting_approval", None)
    assert beta.our_version_source is not None and beta.our_version_source.kind == "first_check"
    # Nobody said what Beta runs, so the row says Not known. The newest release read at the first
    # check is only what later checks compare with.
    assert (beta.our_version, beta.compared_from) == (None, "1.5.0")
    assert (gamma.status, gamma.problem, gamma.newest_version, gamma.checked_at) == (
        "cant_check",
        "GitHub couldn’t find that repository, or its key can’t see it.",
        None,
        LATER,
    )
    assert gamma.open_ticket == "MOCK-9"


async def test_a_row_that_cannot_be_checked_shows_the_newest_version_it_last_knew_and_when(
    watchlist: Watchlist, facts: FakeFacts
):
    by_name = await listed(watchlist, "Alpha", "Beta")
    facts.known = {
        by_name["Alpha"]: SoftwareFacts(
            Given("1.0.0", NOW),
            CouldNotCheck(RUN, LATER, "GitHub had a problem.", KnownNewest("1.2.0", NOW)),
            None,
            None,
        ),
        by_name["Beta"]: SoftwareFacts(
            Given("1.0.0", NOW), Checked(RUN, LATER, "1.1.0"), None, None
        ),
    }
    view = await watchlist.view()
    assert view is not None
    rows = {row.name: row for row in view.software}
    alpha, beta = rows["Alpha"], rows["Beta"]
    assert (alpha.status, alpha.problem, alpha.checked_at) == (
        "cant_check",
        "GitHub had a problem.",
        LATER,
    )
    assert (alpha.newest_version, alpha.newest_read_at) == ("1.2.0", NOW)
    assert (beta.newest_version, beta.newest_read_at, beta.checked_at) == ("1.1.0", LATER, LATER)


async def test_a_check_carries_our_version_the_open_ticket_and_the_waiting_approval(
    watchlist: Watchlist, builder: Builder, facts: FakeFacts
):
    by_name = await listed(watchlist, "Alpha", "Beta", "Gamma")
    view = await watchlist.view()
    assert view is not None
    facts.known = {
        by_name["Alpha"]: SoftwareFacts(
            FromTicketDone("2.0.0", LATER, "MOCK-7"), Checked(RUN, LATER, "2.0.0"), None, None
        ),
        by_name["Beta"]: SoftwareFacts(
            Given("1.0.0", NOW),
            Checked(RUN, LATER, "1.6.0"),
            PendingTicket(ProposalId("prp_1"), 0, "1.6.0", ApprovalId("apr_1")),
            None,
        ),
        by_name["Gamma"]: SoftwareFacts(
            Given("1.0.0", NOW), Checked(RUN, LATER, "1.1.0"), None, OpenTicket("MOCK-9", "1.1.0")
        ),
    }
    spec = await builder.run_spec_for(UseCaseId(view.use_case_id))
    assert isinstance(spec, RunSpec)
    assert (spec.use_case_version, spec.use_case_name, spec.owner, spec.workflow) == (
        3,
        "Software watchlist",
        "alice",
        "run",
    )
    assert spec.bindings == {"create_ticket": Binding("jira", "create_ticket", {"project": "MOCK"})}
    assert spec.task == WatchlistTask(
        tag_pattern=TAG_PATTERN,
        software=(
            WatchedSoftware(
                by_name["Alpha"], "Alpha", SoftwareSource("owner/alpha"), "2.0.0", None, False
            ),
            WatchedSoftware(
                by_name["Beta"], "Beta", SoftwareSource("owner/beta"), "1.0.0", None, True
            ),
            WatchedSoftware(
                by_name["Gamma"], "Gamma", SoftwareSource("owner/gamma"), "1.0.0", "MOCK-9", False
            ),
        ),
    )
    assert isinstance(await builder.start_run(UseCaseId(view.use_case_id), ALICE, "k"), RunStarted)


async def test_the_task_says_when_our_version_is_only_what_the_first_check_read(
    watchlist: Watchlist, builder: Builder, facts: FakeFacts
):
    view = await added(watchlist, LANGGRAPH)
    (row,) = view.software
    facts.known = {
        row.id: SoftwareFacts(
            FromFirstCheck("1.2.16", LATER), Checked(RUN, LATER, "1.2.16"), None, None
        )
    }
    spec = await builder.run_spec_for(UseCaseId(view.use_case_id))
    assert isinstance(spec, RunSpec) and isinstance(spec.task, WatchlistTask)
    assert [(s.our_version, s.from_first_check) for s in spec.task.software] == [("1.2.16", True)]


async def test_an_emptied_watchlist_has_nothing_to_check(watchlist: Watchlist, builder: Builder):
    view = await added(watchlist, LANGGRAPH)
    await watchlist.remove(ALICE, view.software[0].id)
    assert await builder.run_spec_for(UseCaseId(view.use_case_id)) == NothingToCheck()
    assert await builder.start_run(UseCaseId(view.use_case_id), ALICE, "k") == NothingToCheck()


async def test_the_first_add_raises_tickets_in_the_configured_project(
    db: Database, facts: FakeFacts
):
    watchlist = Watchlist(db, facts, ScheduleBook(db), ticket_project="AB_1")
    view = await added(watchlist, LANGGRAPH)
    assert view.ticket_project == "AB_1"


async def test_a_new_project_setting_moves_the_watchlist_there_in_a_new_version(
    db: Database, facts: FakeFacts
):
    first = await added(Watchlist(db, facts, ScheduleBook(db)), LANGGRAPH)
    assert (first.ticket_project, first.version) == ("MOCK", 1)
    moved = Watchlist(db, facts, ScheduleBook(db), ticket_project="OPS")
    await moved.adopt_ticket_project()
    view = await moved.view()
    assert view is not None
    assert (view.ticket_project, view.version) == ("OPS", 2)
    assert [row.name for row in view.software] == ["LangGraph"]
    task = await moved.task_for(UseCaseId(view.use_case_id), view.version)
    assert task is not None
    await moved.adopt_ticket_project()
    again = await moved.view()
    assert again is not None and again.version == 2


async def test_the_same_project_setting_or_no_watchlist_changes_nothing(
    db: Database, facts: FakeFacts
):
    watchlist = Watchlist(db, facts, ScheduleBook(db), ticket_project="MOCK")
    await watchlist.adopt_ticket_project()
    assert await watchlist.view() is None
    first = await added(watchlist, LANGGRAPH)
    await watchlist.adopt_ticket_project()
    view = await watchlist.view()
    assert view is not None and view.version == first.version


async def test_removing_and_putting_back_say_who_did_it_in_the_log(
    watchlist: Watchlist, caplog: pytest.LogCaptureFixture
):
    langgraph = ids(await added(watchlist, LANGGRAPH))["LangGraph"]
    await added(watchlist, REDIS)
    with caplog.at_level(logging.INFO, logger="platform_api"):
        await watchlist.remove(ALICE, langgraph)
        await watchlist.restore(CAROL, langgraph)
        await watchlist.restore(CAROL, langgraph)
    assert caplog.messages == [
        f"alice removed {langgraph} (langchain-ai/langgraph) from the watchlist, version 3",
        f"carol put {langgraph} (langchain-ai/langgraph) back on the watchlist, version 4",
    ]


async def test_moving_the_watchlist_to_the_settings_project_says_so_in_the_log(
    db: Database, facts: FakeFacts, caplog: pytest.LogCaptureFixture
):
    await added(Watchlist(db, facts, ScheduleBook(db)), LANGGRAPH)
    with caplog.at_level(logging.INFO, logger="platform_api"):
        await Watchlist(db, facts, ScheduleBook(db), ticket_project="OPS").adopt_ticket_project()
    assert (
        "watchlist moved from MOCK to OPS by the deploy setting WATCHLIST_JIRA_PROJECT, version 2"
        in caplog.messages
    )


OLD_FASTAPI = software("FastAPI", "tiangolo/fastapi", "0.114.0")
FASTAPI_NOW = "fastapi/fastapi"


def renamed_facts(facts: FakeFacts, software_id: SoftwareId, name: str = FASTAPI_NOW) -> None:
    facts.known[software_id] = SoftwareFacts(
        Given("0.114.0", NOW), Checked(RUN, LATER, "0.115.1", github_name=name), None, None
    )


def row_of(view: WatchlistView, software_id: SoftwareId):
    return next(row for row in view.software if row.id == software_id)


async def test_a_row_says_where_github_moved_the_repository_only_when_the_names_differ(
    watchlist: Watchlist, facts: FakeFacts
):
    both = await added(watchlist, OLD_FASTAPI)
    fastapi = ids(both)["FastAPI"]
    await added(watchlist, LANGGRAPH)
    assert row_of((await watchlist.view()) or both, fastapi).moved_to is None, "nothing read yet"

    renamed_facts(facts, fastapi)
    view = await watchlist.view()
    assert view is not None
    row = row_of(view, fastapi)
    assert (row.source.ref, row.moved_to, row.not_found) == ("tiangolo/fastapi", FASTAPI_NOW, False)

    renamed_facts(facts, fastapi, "Tiangolo/FastAPI")
    view = await watchlist.view()
    assert view is not None
    assert row_of(view, fastapi).moved_to is None, "a change of case is the same repository"


async def test_a_repository_github_cannot_find_is_flagged_and_offers_no_new_address(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    facts.known[fastapi] = SoftwareFacts(
        Given("0.114.0", NOW),
        CouldNotCheck(
            RUN,
            LATER,
            "GitHub couldn’t find that repository, or its key can’t see it.",
            None,
            None,
            True,
        ),
        None,
        None,
    )
    view = await watchlist.view()
    assert view is not None
    row = row_of(view, fastapi)
    assert (row.not_found, row.moved_to, row.status) == (True, None, "cant_check")
    result = await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert result == NoMoveReported(fastapi)


async def test_using_the_new_address_replaces_the_saved_repository_in_a_new_version(
    watchlist: Watchlist, facts: FakeFacts
):
    both = await added(watchlist, OLD_FASTAPI)
    redis = await added(watchlist, REDIS)
    fastapi = ids(both)["FastAPI"]
    renamed_facts(facts, fastapi)
    before = await watchlist.view()
    assert before is not None and before.version == redis.version == 2

    after = await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert isinstance(after, WatchlistView)
    assert after.version == 3
    row = row_of(after, fastapi)
    assert (row.id, row.name, row.source.ref) == (fastapi, "FastAPI", FASTAPI_NOW)
    assert row.source.url == "https://github.com/fastapi/fastapi/releases"
    assert (row.our_version, row.added_by) == ("0.114.0", "alice"), "only the address changes"
    assert row.moved_to is None, "GitHub's name is now the saved one"
    assert [r.name for r in after.software].count("Redis") == 1

    task = await watchlist.task_for(UseCaseId(after.use_case_id), after.version)
    assert task is not None
    assert {s.name: s.source.ref for s in task.software}["FastAPI"] == FASTAPI_NOW
    old = await watchlist.task_for(UseCaseId(after.use_case_id), before.version)
    assert old is not None
    assert {s.name: s.source.ref for s in old.software}["FastAPI"] == "tiangolo/fastapi"


async def test_a_later_check_starts_with_the_new_address(
    db: Database, watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    builder = Builder(db, FakeRuns(), watchlist, "http://localhost:8080")
    view = await watchlist.view()
    assert view is not None
    spec = await builder.run_spec_for(UseCaseId(view.use_case_id))
    assert spec is not None and not isinstance(spec, NothingToCheck)
    assert isinstance(spec.task, WatchlistTask)
    assert [s.source.ref for s in spec.task.software] == [FASTAPI_NOW]


async def test_the_new_address_is_taken_only_as_github_reported_it(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    assert await watchlist.use_new_address(ALICE, fastapi, "someone/else") == NoMoveReported(
        fastapi
    )
    nope = SoftwareId("sw_nope")
    assert await watchlist.use_new_address(ALICE, nope, FASTAPI_NOW) == NoSuchSoftware(nope)
    view = await watchlist.view()
    assert view is not None and view.version == 1


async def test_using_the_new_address_twice_changes_nothing_the_second_time(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    first = await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert isinstance(first, WatchlistView)
    again = await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert again == first
    assert first.version == 2


async def test_the_new_address_is_refused_when_the_list_already_watches_it(
    watchlist: Watchlist, facts: FakeFacts
):
    both = await added(watchlist, OLD_FASTAPI)
    fastapi = ids(both)["FastAPI"]
    await added(watchlist, software("FastAPI too", "FastAPI/FastAPI"))
    renamed_facts(facts, fastapi)
    result = await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert result == RepoAlreadyWatched(FASTAPI_NOW)
    view = await watchlist.view()
    assert view is not None and view.version == 2


async def test_putting_the_address_back_restores_the_old_repository(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    back = await watchlist.put_address_back(ALICE, fastapi, "tiangolo/fastapi")
    assert isinstance(back, WatchlistView)
    row = row_of(back, fastapi)
    assert (row.source.ref, row.our_version) == ("tiangolo/fastapi", "0.114.0")
    assert row.moved_to == FASTAPI_NOW, "GitHub still redirects the old name, so the row says so"
    assert back.version == 3
    assert await watchlist.put_address_back(ALICE, fastapi, "tiangolo/fastapi") == back


async def test_an_address_the_software_never_had_cannot_be_put_back(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert await watchlist.put_address_back(ALICE, fastapi, "evil/repo") == NeverAtThatAddress(
        "evil/repo"
    )
    nope = SoftwareId("sw_nope")
    assert await watchlist.put_address_back(ALICE, nope, "tiangolo/fastapi") == NoSuchSoftware(nope)


async def test_putting_the_address_back_is_refused_when_the_old_one_is_watched_again(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    await watchlist.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    await added(watchlist, software("Old FastAPI", "tiangolo/fastapi"))
    result = await watchlist.put_address_back(ALICE, fastapi, "tiangolo/fastapi")
    assert result == RepoAlreadyWatched("tiangolo/fastapi")


async def test_the_address_can_be_put_back_for_a_day_and_not_after(
    timed: Watchlist, timed_facts: FakeFacts, clock: MovingClock
):
    fastapi = ids(await added(timed, OLD_FASTAPI))["FastAPI"]
    renamed_facts(timed_facts, fastapi)
    changed_at = NOW + timedelta(hours=3)
    clock.now = changed_at
    await timed.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    clock.now = changed_at + RESTORE_WINDOW
    inside = await timed.put_address_back(ALICE, fastapi, "tiangolo/fastapi")
    assert isinstance(inside, WatchlistView)
    clock.now = changed_at + RESTORE_WINDOW + timedelta(hours=1)
    again = await timed.use_new_address(ALICE, fastapi, FASTAPI_NOW)
    assert isinstance(again, WatchlistView)
    clock.now = changed_at + 2 * RESTORE_WINDOW + timedelta(hours=2)
    late = await timed.put_address_back(ALICE, fastapi, "tiangolo/fastapi")
    assert late == TooLate(changed_at + RESTORE_WINDOW + timedelta(hours=1) + RESTORE_WINDOW)


async def test_the_switch_and_its_undo_are_kept_with_who_from_and_to(
    watchlist: Watchlist, facts: FakeFacts
):
    fastapi = ids(await added(watchlist, OLD_FASTAPI))["FastAPI"]
    renamed_facts(facts, fastapi)
    switched = await watchlist.use_new_address(CAROL, fastapi, FASTAPI_NOW)
    assert isinstance(switched, WatchlistView)
    [use] = row_of(switched, fastapi).address_changes
    assert (use.kind, use.by, use.from_repo, use.to_repo) == (
        "use",
        CAROL.user_id,
        "tiangolo/fastapi",
        FASTAPI_NOW,
    )
    back = await watchlist.put_address_back(ALICE, fastapi, "tiangolo/fastapi")
    assert isinstance(back, WatchlistView)
    changes = row_of(back, fastapi).address_changes
    assert [(c.kind, c.by, c.from_repo, c.to_repo) for c in changes] == [
        ("undo", ALICE.user_id, FASTAPI_NOW, "tiangolo/fastapi"),
        ("use", CAROL.user_id, "tiangolo/fastapi", FASTAPI_NOW),
    ]


async def test_the_rows_needing_attention_are_the_moved_and_the_missing_ones_only(
    watchlist: Watchlist, facts: FakeFacts
):
    assert await watchlist.needing_attention() == []
    both = await added(watchlist, OLD_FASTAPI)
    fastapi = ids(both)["FastAPI"]
    await added(watchlist, LANGGRAPH)
    assert await watchlist.needing_attention() == []
    renamed_facts(facts, fastapi)
    assert [row.id for row in await watchlist.needing_attention()] == [fastapi]
    lost = ids(await added(watchlist, REDIS))["Redis"]
    facts.known[lost] = SoftwareFacts(
        Given("8.2.0", NOW), CouldNotCheck(RUN, LATER, "404", None, None, True), None, None
    )
    assert {row.id for row in await watchlist.needing_attention()} == {fastapi, lost}
