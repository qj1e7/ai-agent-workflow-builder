"""Checks before deploy (DG14): one line for each place a draft names and each system n8n's own
blocks use, read through the team's keys. Deploy to live waits until every line passes."""

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
import pytest

from platform_api.app import create_app
from platform_api.auth import DEV_PEOPLE
from platform_api.builder.checks_before_deploy import (
    ASK_NOW,
    REPO_WAITS,
    WAITS,
    LiveLine,
    PlaceToCheck,
    SystemNow,
    WriteChecks,
    WriteReading,
    checks_for,
    checks_wait,
    place_check,
    places_named,
    read_writes,
    refusal,
    system_check,
    version_checks,
)
from platform_api.builder.drafted_workflows import DraftedWorkflows, stop_words
from platform_api.builder.place_links import Found, LinkKind, Named, NotAdded, PlaceKind, Unreached
from platform_api.builder.redeploys import as_it_is
from platform_api.builder.team_defaults import TeamDefaults
from platform_api.builder.workflow_report import Flag, Quoted, Touch
from platform_api.contracts.drafted_stories import PAGERDUTY_KEY, resolve_old_incidents
from platform_api.db import Database
from platform_api.orchestration import CantRun, NeedsAnAnswer, NeedsASetting
from platform_api.orchestration.deploy_approvals import DeployApprovals
from platform_api.orchestration.people_store import People
from platform_api.orchestration.signed_in_sites import SignedInSite
from platform_api.orchestration.system_github import FOLLOWS_FOR
from platform_api.shared import TEAM_TIME_ZONE
from tests.conftest import PostgresUrls
from tests.held_connections import AskedFree
from tests.support import LOCAL_ENV
from tests.test_drafted_workflows import (
    Channel,
    Channels,
    Drafter,
    Editors,
    Facts,
    Lab,
    N8n,
    Sandbox,
    deploys_for,
    drafted,
)
from tests.test_workflow_report import fastapi, react, report_of

pytestmark = pytest.mark.anyio

REPO = "langchain-ai/langgraph"


@dataclass
class FakePlaces:
    """What the team's keys reach, as a test sets it: each place by kind, each system's state,
    and the hosts a link must name."""

    places: dict[tuple[str, str], Found] = field(
        default_factory=lambda: {("repository", REPO): Named(REPO, REPO)}
    )
    systems: dict[str, SystemNow] = field(
        default_factory=lambda: {
            "GitHub": SystemNow("working", "github"),
            "Jira": SystemNow("working", "jira"),
            "Slack": SystemNow("not_added", "slack"),
        }
    )
    projects: Sequence[Named] | Unreached | NotAdded = field(
        default_factory=lambda: [
            Named("MOCK", "Practice board"),
            Named("SUP", "Support"),
            Named("OPS", "Operations"),
        ]
    )
    hosts: dict[str, str] = field(
        default_factory=lambda: {
            "jira_project": "codesparks.atlassian.net",
            "confluence_page": "codesparks.atlassian.net",
            "repository": "github.com",
        }
    )
    lists: dict[str, Sequence[Named] | Unreached | NotAdded] = field(
        default_factory=lambda: {"repository": NotAdded(), "confluence_page": NotAdded()}
    )
    """What each other system's key can see, by kind."""
    asked: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    practice: frozenset[str] | None = frozenset()
    """The hosts only the sandbox reaches, or None as a sandbox that didn't answer."""
    writes: WriteChecks | None = None
    """What each write of a version checks as. None for a version with no write line, as every
    test before ADR 0067 has."""

    async def practice_hosts(self) -> frozenset[str] | None:
        return self.practice

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [] if self.writes is None else self.writes.write_lines(document)

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        return [] if self.writes is None else await self.writes.check_writes(lines, fresh=fresh)

    async def host(self, kind: LinkKind) -> str | None:
        return self.hosts.get(kind)

    async def find(self, kind: PlaceKind, value: str) -> Found:
        self.asked.append((kind, value))
        if (kind, value) in self.places:
            return self.places[(kind, value)]
        if kind == "jira_project" and isinstance(self.projects, Sequence):
            return next((p for p in self.projects if p.value == value), None)
        return None

    async def listed(self, kind: LinkKind) -> Sequence[Named] | Unreached | NotAdded:
        return self.projects if kind == "jira_project" else self.lists[kind]

    async def now(self) -> Mapping[str, SystemNow]:
        return self.systems


@dataclass
class FakeWrites:
    """Each Propose a change's new ticket is a write line, and each project's line reads as a
    test sets it, else it fits."""

    read: dict[str, WriteReading] = field(default_factory=dict[str, WriteReading])
    asked: list[list[str]] = field(default_factory=list[list[str]])

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [
            {"kind": "jira_new_ticket", "system": "Jira", "project": node["parameters"]["place"]}
            for node in document.get("nodes", [])
            if node.get("type") == "CUSTOM.wabProposeChange"
        ]

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        self.asked.append([line["project"] for line in lines])
        return [self.reading(line["project"]) for line in lines]

    def reading(self, project: str) -> WriteReading:
        fits = WriteReading("fits", f"New tickets in Jira project {project} fit", "Jira")
        return self.read.get(project, fits)


UNFIT = WriteReading("doesnt_fit", "Jira project MOCK now needs Components on new tickets.", "Jira")
FIT = WriteReading("fits", "New tickets in Jira project MOCK fit", "Jira")


@dataclass
class EveryVersionWrites:
    """Every version writes new tickets to Jira project MOCK, and the line reads as `reading`."""

    reading: WriteReading = UNFIT

    def write_lines(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        line = {"kind": "jira_new_ticket", "system": "Jira", "project": "MOCK"}
        return [line] if document.get("nodes") else []

    async def check_writes(
        self, lines: Sequence[LiveLine], *, fresh: bool = False
    ) -> Sequence[WriteReading]:
        return [self.reading for _ in lines]


def fitting(places: FakePlaces) -> None:
    """Every write of every version fits."""
    places.writes = EveryVersionWrites(FIT)


def unfit(places: FakePlaces) -> AskedFree:
    """Every write of every version no longer fits, and the test fails if it is asked while a
    connection is held (`tracked`)."""
    asked = AskedFree(EveryVersionWrites())
    places.writes = asked
    return asked


@dataclass
class PlacesLab:
    lab: Lab
    places: FakePlaces
    defaults: TeamDefaults


@pytest.fixture
async def places_lab(postgres: PostgresUrls, db: Database) -> AsyncIterator[PlacesLab]:
    """The drafted workflows' lab of tests/test_drafted_workflows.py, with what the team's keys
    reach and the team's defaults."""
    async with places_lab_on(db) as lab:
        yield lab


@asynccontextmanager
async def places_lab_on(db: Database) -> AsyncIterator[PlacesLab]:
    people = People(db)
    assert await people.seed_dev(DEV_PEOPLE)
    channel, drafter, n8n = Channel(), Drafter(), N8n()
    sandbox, editors, facts = Sandbox(), Editors(), Facts()
    places = FakePlaces()
    defaults = TeamDefaults(db, places, ["MOCK"], TEAM_TIME_ZONE.key, people=people)
    await defaults.seed("MOCK")
    approvals = DeployApprovals(db, channel, people, "https://portal.example", TEAM_TIME_ZONE)
    drafted = DraftedWorkflows(
        db,
        drafter,
        approvals,
        facts,
        n8n,
        "https://portal.example",
        TEAM_TIME_ZONE.key,
        Channels(),
        editors,
        sandbox=sandbox,
        places=places,
        defaults=defaults,
    )
    approvals.serve(drafted)
    deploys, trials, control = deploys_for(db, approvals, drafted, people, places)
    app = create_app(LOCAL_ENV)
    app.state.people = people
    app.state.drafted = drafted
    app.state.approval_control = control
    app.state.team_defaults = defaults
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        lab = Lab(
            db,
            drafted,
            approvals,
            drafter,
            n8n,
            channel,
            client,
            sandbox,
            editors,
            facts,
            deploys=deploys,
            trials=trials,
            control=control,
        )
        yield PlacesLab(lab, places, defaults)
    await drafted.settle()


CHANNEL = PlaceToCheck("channel_1", "channel", "#eng-housekeeping")


def calling(url: str) -> dict[str, Any]:
    """A release check with an HTTP Request after its write, written to call `url`."""
    document = fastapi()
    document["nodes"].append(
        {
            "name": "HTTP Request",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [0, 0],
            "parameters": {"url": url},
        }
    )
    document["connections"]["Create ticket"] = {
        "main": [[{"node": "HTTP Request", "type": "main", "index": 0}]]
    }
    return document


def reaching(practice: frozenset[str] | None) -> FakePlaces:
    fastapi_repo = ("repository", "fastapi/fastapi")
    return FakePlaces({fastapi_repo: Named(*fastapi_repo[1:] * 2)}, practice=practice)


async def test_a_block_that_calls_a_practice_address_only_the_sandbox_reaches_stops_the_deploy():
    """Walk 5: "Weekly closed tickets to Teams" went live with an HTTP Request to mock-github, a
    practice mock only the sandbox reaches, so the live n8n can't resolve it and its runs fail."""
    practice = calling("http://mock-github:8200/repos/langchain-ai/langgraph/releases")
    places = reaching(frozenset({"mock-github"}))
    checks = await version_checks(places, practice, report_of(practice), writes=ASK_NOW)
    [line] = [c for c in checks if not c.passed]
    assert (line.state, line.setting) == ("not_found", None)
    assert line.words == (
        "“HTTP Request” calls mock-github, a practice address that live runs can’t reach. Change "
        "it to the real address with Open in n8n."
    )
    assert line.words.count("n8n") == 1, "W9a's open point 6: it said n8n twice"
    assert checks_wait(checks) == "Fix 1 check first"

    real = calling("https://api.github.com/repos/langchain-ai/langgraph/releases")
    assert all(
        c.passed for c in await version_checks(places, real, report_of(real), writes=ASK_NOW)
    )
    [unsure] = [
        c
        for c in await version_checks(reaching(None), practice, report_of(practice), writes=ASK_NOW)
        if not c.passed
    ]
    assert unsure.state == "no_answer"
    assert unsure.words == (
        "n8n didn’t answer, so I can’t check that “HTTP Request” calls a real address."
    )


SANDBOX_WAITS = (
    "n8n didn’t answer, so I can’t tell a practice address from a real one, and Deploy "
    "to live waits until I can."
)


async def test_while_the_sandbox_doesn_t_answer_deploy_to_live_says_why_once_for_every_block():
    """Walk 5 review, m5: while the sandbox doesn't answer, each block that calls a written
    address keeps its own line, and the deploy page says once why Deploy to live waits for them,
    where it would say to fix them, which nobody can."""
    document = calling("https://api.github.com/repos/langchain-ai/langgraph/releases")
    fetch = {**document["nodes"][-1], "name": "Fetch notes"}
    document["nodes"].append(fetch | {"parameters": {"url": "https://example.org/notes"}})
    unsure = [
        c
        for c in await version_checks(reaching(None), document, report_of(document), writes=ASK_NOW)
        if not c.passed
    ]

    assert [c.state for c in unsure] == ["no_answer", "no_answer"]
    assert checks_wait(unsure) == SANDBOX_WAITS
    missing = place_check(PlaceToCheck("jira_project", "jira_project", "NOPE"), None, None)
    assert checks_wait([missing, *unsure]) == f"Fix 1 check first. {SANDBOX_WAITS}"


def test_a_place_found_passes_and_one_missing_says_so():
    found = place_check(PlaceToCheck("repository", "repository", REPO), Named(REPO, REPO), None)
    assert (found.state, found.words) == ("passed", f"GitHub repository {REPO} found")

    page = PlaceToCheck("page", "confluence_page", "4821")
    found = place_check(page, Named("4821", "Release notes"), SystemNow("working", None))
    assert found.words == "Confluence page Release notes found"

    missing = place_check(PlaceToCheck("jira_project", "jira_project", "NOPE"), None, None)
    assert (missing.state, missing.words) == ("not_found", "Jira project NOPE not found.")
    assert missing.setting == "jira_project"


def test_a_repository_that_moved_passes_and_names_the_one_it_moved_to():
    """I10: GitHub answers facebook/react with react/react."""
    react = PlaceToCheck("repository", "repository", "facebook/react")
    moved = place_check(react, Named("facebook/react", "react/react"), None)
    assert (moved.state, moved.words) == ("passed", "facebook/react moved to react/react.")

    same = place_check(react, Named("facebook/react", "Facebook/React"), None)
    assert same.words == "GitHub repository facebook/react found", "only its case differs"


def test_a_system_that_answered_is_never_said_not_to_have():
    """I10: GitHub answered, so the line says what it answered, and Deploy to live still waits."""
    react = PlaceToCheck("repository", "repository", "facebook/react")
    said = Unreached("GitHub is limiting how often we can ask it. Try again later.", answered=True)

    line = place_check(react, said, SystemNow("working", "github"))

    assert line.words == (
        "I can’t check facebook/react. GitHub is limiting how often we can ask it. Try again later."
    )
    assert (line.state, line.passed, line.system_id) == ("no_answer", False, None)


async def test_a_repository_gets_the_time_to_be_read_at_both_addresses():
    """I10: a repository that moved is read twice, and GitHub's own reader ends each read, so a
    slow second read is never taken for GitHub not answering."""
    waited = list[float | None]()

    async def wait_for(asked: Any, timeout: float | None) -> Any:
        waited.append(timeout)
        return await asked

    places = FakePlaces()
    named = [PlaceToCheck("repository", "repository", REPO), CHANNEL]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("platform_api.builder.checks_before_deploy.asyncio.wait_for", wait_for)
        await checks_for(places, places, named, [])

    assert waited == [REPO_WAITS, WAITS]
    assert REPO_WAITS > WAITS * (1 + FOLLOWS_FOR)


def test_a_system_not_added_names_the_form_that_adds_it():
    line = place_check(CHANNEL, NotAdded(), SystemNow("not_added", "slack"))

    assert line.state == "not_added"
    assert line.words == "Slack isn’t added yet, so I can’t check #eng-housekeeping."
    assert line.system_id == "slack"


def test_a_system_that_didn_t_answer_is_never_given_a_cause():
    working = place_check(CHANNEL, Unreached("timeout"), SystemNow("working", "slack"))
    broken = place_check(CHANNEL, Unreached("401"), SystemNow("not_working", "slack"))

    assert (working.state, working.words) == (
        "no_answer",
        "Slack didn’t answer, so I can’t check #eng-housekeeping.",
    )
    assert working.system_id is None
    assert (broken.state, broken.system_id) == ("not_working", "slack")
    assert broken.words == "Slack isn’t working, so I can’t check #eng-housekeeping."


def test_a_system_n8n_s_own_block_uses_is_checked_by_its_state():
    assert system_check("GitLab", SystemNow("working", "gitlab")).passed
    added = system_check("GitLab", SystemNow("not_added", "gitlab"))
    assert (added.words, added.system_id) == (
        "GitLab isn’t added yet, so the workflow can’t reach it.",
        "gitlab",
    )
    assert not system_check("GitLab", SystemNow("not_working", "gitlab")).passed


async def test_a_place_our_own_read_found_never_covers_n8n_s_block_with_no_key():
    """ADR 0080. Our reads go on as another account once Jira's key is gone. n8n's block can't."""
    places = FakePlaces()
    places.systems["Jira"] = SystemNow("not_added", "jira", reads_with="another account")
    ops = PlaceToCheck("jira_project", "jira_project", "OPS")

    ours = await checks_for(places, places, [ops], [])
    with_n8n_s = await checks_for(places, places, [ops], ["Jira"])

    assert [(c.passed, c.words) for c in ours] == [
        (True, "Jira project OPS found, read with another account")
    ]
    assert with_n8n_s[0] == ours[0]
    assert [(c.state, c.words, c.system_id) for c in with_n8n_s[1:]] == [
        ("not_added", "Jira isn’t added yet, so n8n’s Jira block can’t reach it.", "jira")
    ]


async def test_each_place_and_each_other_system_gets_one_line():
    places = FakePlaces()
    places.systems["GitLab"] = SystemNow("not_added", "gitlab")
    found = await checks_for(
        places,
        places,
        [PlaceToCheck("repository", "repository", REPO), CHANNEL],
        ["GitHub", "GitLab", "GitLab", "Microsoft Teams"],
    )

    assert [(c.system, c.state) for c in found] == [
        ("GitHub", "passed"),
        ("Slack", "not_found"),
        ("GitLab", "not_added"),
    ]


async def ready(lab: Lab) -> dict[str, Any]:
    return await lab.mine((await lab.start())["drafted_id"])


async def test_deploy_to_live_waits_until_every_check_passes(places_lab: PlacesLab):
    lab, places = places_lab.lab, places_lab.places
    places.places[("repository", REPO)] = None
    view = await ready(lab)

    assert [(c["state"], c["words"], c["setting"]) for c in view["checks"]] == [
        ("not_found", f"GitHub repository {REPO} not found.", "repository")
    ]
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    refused = await lab.deploy(view["drafted_id"], view["revision"])
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")

    places.places[("repository", REPO)] = Named(REPO, REPO)
    view = await lab.read(view["drafted_id"])
    assert [c["state"] for c in view["checks"]] == ["passed"]
    assert (view["can_deploy"], view["why_not_deploy"]) == (True, None)


async def test_where_a_change_lands_is_left_to_the_checker(places_lab: PlacesLab):
    view = await ready(places_lab.lab)

    assert ("jira_project", "MOCK") not in places_lab.places.asked
    assert [c["system"] for c in view["checks"]] == ["GitHub"]


def test_a_version_with_no_settings_is_checked_where_code_s_report_says_it_reads_or_posts():
    """A Planner layout's, a change's or a fix's places (DG15). Where a change is written is left
    to the checker, and a place written any other way than its system names one is too."""

    def touch(action: Any, system: str, place: str, block: str) -> Touch:
        return Touch(action, system, Quoted(place), Quoted(block), ())

    touches = [
        touch("reads", "GitHub", REPO, "Check versions"),
        touch("reads", "GitHub", REPO, "Read it again"),
        touch("writes", "Jira", "MOCK", "Create ticket"),
        touch("reads", "GitHub", "watchlist", "Read the watchlist"),
        touch("posts", "Slack", "#eng-housekeeping", "Post"),
        touch("posts", "Slack", "C0123ABC", "Post by id"),
        touch("reads", "Confluence", "4821", "Read the page"),
        touch("reads", "Maven Central and npm", "langgraph", "Read versions"),
    ]

    assert places_named(touches) == [
        PlaceToCheck(None, "repository", REPO),
        PlaceToCheck(None, "channel", "#eng-housekeeping"),
        PlaceToCheck(None, "confluence_page", "4821"),
    ]


def test_a_stop_an_operator_clears_by_adding_a_system_leaves_the_words_to_its_check():
    """Walk 4, minor 8: beside Add Slack, the card said it can't run on this platform as it is."""
    no_slack = Flag(
        "no_platform_key",
        Quoted("Post to Slack"),
        "Uses a system the platform has no key for",
        "",
        NeedsASetting("An Admin adds Slack on Settings, Systems."),
        "",
    )
    no_teams = replace(no_slack, block=Quoted("Tell Teams"), clears=CantRun())

    assert stop_words([no_slack], failing=1) is None
    assert stop_words([no_slack], failing=0) == (
        "“Post to Slack” has no key yet. An Admin adds Slack on Settings, Systems."
    )
    assert stop_words([no_slack, no_teams], failing=1) == stop_words([no_teams], failing=1)


def test_the_can_t_run_line_names_each_block_its_stop_is_in():
    """Walk 11, minor 9: a sandbox draft read "Can’t run on this platform as it is: a block
    nothing connects to.", and nothing on the card named “Loose code”."""
    loose = Flag(
        "block_not_connected",
        Quoted("Loose code"),
        "A block nothing connects to",
        "",
        NeedsAnAnswer(),
        "",
    )
    stray = replace(loose, block=Quoted("Stray"))

    assert stop_words([loose], failing=0) == (
        "Can’t run on this platform as it is: a block nothing connects to (“Loose code”)."
    )
    assert stop_words([loose, stray, loose], failing=0) == (
        "Can’t run on this platform as it is: a block nothing connects to (“Loose code” and "
        "“Stray”)."
    )


def proposing(*projects: str) -> dict[str, Any]:
    """The release check with a Propose a change for each project, each a write line."""
    document = fastapi()
    for project in projects:
        document["nodes"].append(
            {
                "name": f"Propose in {project}",
                "type": "CUSTOM.wabProposeChange",
                "typeVersion": 1,
                "position": [0, 0],
                "parameters": {"action": "jira.create_ticket", "place": project, "title": "Up"},
            }
        )
    return document


NEEDS = "Jira project SUP now needs Components on new tickets."
READS = ["GitHub repository fastapi/fastapi found", "Jira project MOCK found"]
"""The release check's own lines, the places it reads, which come first."""


async def test_each_write_gets_a_line_and_only_one_that_fits_or_isn_t_checked_passes():
    """ADR 0067, section 7: Doesn't fit waits, Key refused is a key that isn't working, No
    answer waits as a place's does, and Not checked passes."""
    read = {
        "SUP": WriteReading("doesnt_fit", NEEDS, "Jira"),
        "OPS": WriteReading(
            "key_refused", "Jira refused the key. An Admin checks it on Settings, Systems.", "Jira"
        ),
        "WEB": WriteReading(
            "no_answer",
            "Jira didn’t answer, so I can’t check new tickets in Jira project WEB.",
            "Jira",
        ),
        "ANY": WriteReading(
            "not_checked",
            "Not checked. “Propose in ANY” sets its Jira project while the run runs.",
            "Jira",
        ),
    }
    places = reaching(frozenset())
    places.writes = FakeWrites(read)
    document = proposing("MOCK", "SUP", "OPS", "WEB", "ANY")

    checks = await version_checks(places, document, report_of(document), writes=ASK_NOW)

    written = [(c.system, c.state, c.words, c.passed) for c in checks[len(READS) :]]
    assert written == [
        ("Jira", "passed", "New tickets in Jira project MOCK fit", True),
        ("Jira", "doesnt_fit", NEEDS, False),
        ("Jira", "not_working", read["OPS"].words, False),
        ("Jira", "no_answer", read["WEB"].words, False),
        ("Jira", "not_checked", read["ANY"].words, True),
    ]
    assert checks_wait(checks) == "Fix 3 checks first"
    assert refusal(checks) == " ".join(r.words for r in (read["SUP"], read["OPS"], read["WEB"]))
    assert places.writes.asked == [["MOCK", "SUP", "OPS", "WEB", "ANY"]]


async def test_a_version_read_before_the_lock_is_only_looked_up_inside_it():
    """#495: the live check waits up to 8 seconds on Jira, so a way to live asks before it takes
    a connection, and inside only looks each line up. A line the read didn't cover, as a version
    that changed in between, says to try again and waits."""
    places, writes = (
        reaching(frozenset()),
        FakeWrites({"SUP": WriteReading("doesnt_fit", NEEDS, "Jira")}),
    )
    places.writes = writes
    before = await read_writes(places, [proposing("MOCK", "SUP"), proposing("MOCK"), None])
    assert writes.asked == [["MOCK", "SUP"]], "each line once"

    document = proposing("SUP", "OPS")
    checks = await version_checks(places, document, report_of(document), writes=before)

    assert writes.asked == [["MOCK", "SUP"]], "nothing asked inside"
    assert [(c.state, c.words) for c in checks[len(READS) :]] == [
        ("doesnt_fit", NEEDS),
        ("no_answer", "The workflow changed while I checked what it writes to Jira. Try again."),
    ]


async def test_a_version_with_no_write_asks_nothing():
    places = reaching(frozenset())
    places.writes = writes = FakeWrites()
    document = fastapi()

    checks = await version_checks(places, document, report_of(document), writes=ASK_NOW)

    assert [c.words for c in checks] == READS
    assert writes.asked == []


def test_n8n_s_own_block_for_a_system_n8n_gets_no_key_for_is_told_so_and_which_block_reads_it():
    """ADR 0078: with Confluence added, "added and working" was true of our Read block alone."""
    cant = "n8n’s Confluence block can’t reach this server. Use our Read block."
    added = system_check("Confluence", SystemNow("working", "confluence", cant))
    assert (added.passed, added.words, added.system_id) == (False, cant, None)
    assert as_it_is([added]), "only a change to the workflow clears it"


async def test_a_page_our_read_block_finds_hides_no_line_about_n8n_s_own_block():
    places = FakePlaces()
    cant = "n8n’s Confluence block can’t reach this server. Use our Read block."
    places.systems["Confluence"] = SystemNow("working", "confluence", cant)
    places.places[("confluence_page", "4821")] = Named("4821", "Release notes")
    page = PlaceToCheck("page_1", "confluence_page", "4821")

    ours = await checks_for(places, places, [page], [])
    both = await checks_for(places, places, [page], [], ["Confluence"])

    assert [c.passed for c in ours] == [True]
    assert [(c.passed, c.words) for c in both] == [
        (True, "Confluence page Release notes found"),
        (False, cant),
    ]

    places.systems["Confluence"] = SystemNow("working", "confluence")
    signed_in = await checks_for(places, places, [], [], ["Confluence"])
    assert [(c.passed, c.words) for c in signed_in] == [(True, "Confluence is added and working")]
    placed = await checks_for(places, places, [page], [], ["Confluence"])
    assert [c.words for c in placed] == ["Confluence page Release notes found"]

    places.systems["Confluence"] = SystemNow("not_added", "confluence")
    [none] = await checks_for(places, places, [], [], ["Confluence"])
    assert (none.passed, none.system_id) == (False, "confluence"), "adding the Cloud one helps"

    places.systems["Confluence"] = SystemNow("working", None)
    by_settings = await checks_for(places, places, [], [], ["Confluence"])
    assert by_settings == (), "the settings' own Confluence says what it did before ADR 0078"


@pytest.mark.parametrize("kind", ["confluence", "confluenceTool"])
async def test_a_version_with_n8n_s_confluence_block_waits_and_names_the_block_that_reads_it(
    kind: str,
):
    """Through version_checks, as Deploy to live asks: the report names no system for the block."""
    document = react()
    document["nodes"].append(
        {
            "name": "Their read",
            "type": f"n8n-nodes-base.{kind}",
            "typeVersion": 1,
            "parameters": {"resource": "page", "operation": "get"},
        }
    )
    places = FakePlaces()
    cant = "n8n’s Confluence block can’t reach this server. Use our Read block."
    places.systems["Confluence"] = SystemNow("working", "confluence", cant)

    checks = await version_checks(places, document, report_of(document), writes=ASK_NOW)

    assert cant in (refusal(checks) or "")


def of_pagerduty(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [n for n in document["nodes"] if n["type"] == "n8n-nodes-base.pagerDuty"]


async def test_a_step_whose_system_has_no_key_holds_the_deploy_until_an_admin_adds_it(
    places_lab: PlacesLab,
):
    """K19: the class file doesn't know n8n's PagerDuty block, so nobody said it had no key. It
    went live with none, and n8n failed at it in each run."""
    lab, places = places_lab.lab, places_lab.places
    places.systems["PagerDuty"] = SystemNow("not_added", "pagerduty")
    lab.drafter.answers = [drafted(resolve_old_incidents())]
    view = await ready(lab)

    assert [(c["words"], c["system_id"]) for c in view["checks"]] == [
        ("PagerDuty isn’t added yet, so the workflow can’t reach it.", "pagerduty")
    ]
    assert (view["can_deploy"], view["why_not_deploy"]) == (False, "Fix 1 check first")
    refused = await lab.deploy(view["drafted_id"], view["revision"])
    assert (refused.status_code, refused.json()["detail"]) == (409, "Fix 1 check first")

    places.systems["PagerDuty"] = SystemNow("working", "pagerduty")
    lab.facts.keys.update(PAGERDUTY_KEY)
    view = await lab.read(view["drafted_id"])
    assert (view["can_deploy"], view["why_not_deploy"]) == (
        False,
        "“Find old incidents” and “Resolve incidents” have no key yet. Open it in n8n and press "
        "Done, and the platform sets it to sign in with the key on Settings, Systems.",
    )


async def test_a_step_gets_its_system_s_key_though_the_draft_names_none(places_lab: PlacesLab):
    """A drafter's plan has no place for a key, and the sandbox has no real one to pick."""
    lab, places = places_lab.lab, places_lab.places
    places.systems["PagerDuty"] = SystemNow("working", "pagerduty")
    lab.facts.keys.update(PAGERDUTY_KEY)
    lab.drafter.answers = [drafted(resolve_old_incidents())]
    view = await ready(lab)

    assert [c["words"] for c in view["checks"]] == ["PagerDuty is added and working"]
    sent = await lab.deploy(view["drafted_id"], view["revision"])
    assert sent.status_code == 200, sent.text
    await lab.approve(sent.json()["approval"]["approval_id"])
    await lab.work()
    assert [n.get("credentials") for n in of_pagerduty(lab.n8n.sent[-1])] == [
        {"pagerDutyApi": {"id": "wab-pagerduty", "name": "PagerDuty"}}
    ] * 2


async def test_a_step_with_no_key_whose_change_needs_more_access_says_both():
    """The key from the checker and the system's line, the access from the live check."""
    document = proposing("SUP")
    change = {"resource": "page", "operation": "delete"}
    kind = {"type": "n8n-nodes-base.confluence", "typeVersion": 1}
    document["nodes"].append({"name": "Their change", **kind, "parameters": change})
    lacks = "The workflow needs access to delete pages, which Confluence’s sign-in doesn’t have."
    places = reaching(frozenset())
    places.writes = FakeWrites({"SUP": WriteReading("doesnt_fit", lacks, "Confluence")})
    places.systems["Confluence"] = SystemNow("not_added", "confluence")
    report = report_of(document)

    checks = await version_checks(places, document, report, writes=ASK_NOW)

    assert [c.words for c in checks if c.system == "Confluence"] == [
        "Confluence isn’t added yet, so the workflow can’t reach it.",
        lacks,
    ]
    assert "no_platform_key" in {
        f.rule for f in report.stops if f.block is not None and f.block.text == "Their change"
    }


async def test_deploy_to_live_waits_for_a_confluence_block_on_another_site():
    """Through version_checks, as each way to live asks (ADR 0071, section 5)."""
    places = FakePlaces()
    site = SignedInSite("https://codesparks.atlassian.net", "codesparks.atlassian.net", "site-1")
    places.systems["Confluence"] = SystemNow("working", "confluence", site=site)

    async def refused_at(address: str) -> str | None:
        document = react()
        at = {"__rl": True, "mode": "url", "value": address}
        parameters = {"resource": "page", "operation": "get", "site": at}
        kind = {"type": "n8n-nodes-base.confluence", "typeVersion": 1}
        document["nodes"].append({"name": "Their read", **kind, "parameters": parameters})
        return refusal(await version_checks(places, document, report_of(document), writes=ASK_NOW))

    said = "“Their read” uses another Confluence site."
    assert said in (await refused_at("https://another.atlassian.net") or "")
    assert said not in (await refused_at(site.address) or "")


async def test_deploy_to_live_waits_for_a_step_n8n_cant_do_on_a_hosted_jira():
    """Through version_checks, as each way to live asks (ADR 0079, section 3)."""
    places = FakePlaces()
    document = react()
    kind = {"type": "n8n-nodes-base.jira", "typeVersion": 1}
    sets = {"operation": "create", "additionalFields": {"labels": ["late"]}}
    document["nodes"].append({"name": "Their ticket", **kind, "parameters": sets})

    async def refused() -> str:
        checks = await version_checks(places, document, report_of(document), writes=ASK_NOW)
        return refusal(checks) or ""

    said = "“Their ticket” sets labels, and n8n leaves them out on a Jira your company hosts."
    assert said not in await refused()
    places.systems["Jira"] = SystemNow("working", "jira", hosted=True)
    assert said in await refused()
