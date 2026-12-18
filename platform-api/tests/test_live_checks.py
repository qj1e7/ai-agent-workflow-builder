"""The live check (ADR 0067, sections 1 to 3): whether each write line of a version still fits
the real system, asked as the account that makes the write. It only reads, calls no AI model and
writes nothing.

Jira lines are asked of the practice Jira, whose create screens a test can change. Confluence
lines are asked of answers shaped as Atlassian's public REST docs show them."""

import ast
import asyncio
import inspect
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import httpx
import pytest

from platform_api.db import Database
from platform_api.orchestration import (
    confluence_rest,
    jira_rest,
    live_check_lines,
    live_check_store,
    live_checks,
)
from platform_api.orchestration.confluence_rest import ConfluenceRest, confluence_pages
from platform_api.orchestration.connections import system_identity
from platform_api.orchestration.dispatch import PRACTICE, Identity
from platform_api.orchestration.jira import JiraFlavor
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.orchestration.keys_in_use import SettingsKeys
from platform_api.orchestration.live_check_lines import (
    CANT_NAME_IN_TEAMS,
    ConfluencePage,
    ConfluenceSpace,
    JiraNewTicket,
    NotCheckedLine,
    WriteLine,
    write_lines,
)
from platform_api.orchestration.live_check_words import TEAMS_ONLY_READS
from platform_api.orchestration.live_checks import (
    ConfluenceAccess,
    DoesntFit,
    Fits,
    JiraAccount,
    KeyRefused,
    Limits,
    LiveChecks,
    NoAnswer,
    NotChecked,
    outcome_of,
    said_before_deploy,
)
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_jira import SettingsJira, SystemJira
from platform_api.practice_jira import PRACTICE_EMAIL, practice_reader_token, practice_token
from platform_api.settings import settings_from_env
from platform_api.wiring import (
    jira_address,
    jira_for,
    key_in_use,
    live_checks_for,
    n8n_keys,
    writer_identity,
)
from tests.conftest import PostgresUrls, truncate_all
from tests.practice import BASE, SIGNING_KEY, PracticeKit, no_wait
from tests.support import FIXTURES, LOCAL_ENV

pytestmark = pytest.mark.anyio

FLAVORS = pytest.mark.parametrize("flavor", ["datacenter", "cloud"])
FAST = Limits(ask_seconds=1.0, total_seconds=4.0, retry_wait_seconds=0.01, poll_seconds=0.01)
OURS = JiraNewTicket(
    ("Propose",),
    "writer",
    "MOCK",
    "Task",
    "name",
    frozenset({"project", "issuetype", "summary", "labels", "description"}),
)
NO_ANSWER = NoAnswer("Jira didn’t answer, so nothing ran.")
KEY_REFUSED = KeyRefused("Jira refused the key. An Admin checks it on Settings, Systems.")
WIKI = "https://wiki.example/wiki"
TASK_ID = {"datacenter": "3", "cloud": "10001"}


def ours_in(project: str = "MOCK") -> JiraNewTicket:
    return JiraNewTicket(OURS.blocks, OURS.asks_as, project, OURS.issue_type, OURS.by, OURS.sends)


def n8ns(flavor: JiraFlavor, project: str = "MOCK") -> JiraNewTicket:
    return JiraNewTicket(
        ("Create ticket",),
        "system_key",
        project,
        TASK_ID[flavor],
        "id",
        frozenset({"project", "issuetype", "summary"}),
    )


class Slept:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def checks(
    db: Database,
    kit: PracticeKit,
    *,
    key: JiraAccount | None = None,
    confluence: ConfluenceAccess | None = None,
    limits: Limits = FAST,
    sleep: Callable[[float], Any] = no_wait,
) -> LiveChecks:
    async def system_key() -> JiraAccount | None:
        return key

    writer = JiraAccount(PRACTICE, kit.jira)
    return LiveChecks(db, writer, system_key, confluence, limits=limits, sleep=sleep)


def createmeta_calls(kit: PracticeKit) -> list[str]:
    return [call for call in kit.store.calls if "createmeta" in call or "serverInfo" in call]


def document(project: str = "MOCK", body: str = "Release notes.") -> dict[str, Any]:
    def block(name: str, type_: str, **parameters: Any) -> dict[str, Any]:
        return {"name": name, "type": type_, "typeVersion": 1, "parameters": parameters}

    return {
        "nodes": [
            block(
                "Propose",
                "CUSTOM.wabProposeChange",
                action="jira.create_ticket",
                place=project,
                title="Upgrade",
                body=body,
            ),
            block("Make", "CUSTOM.wabMakeApprovedChanges"),
        ],
        "connections": {},
    }


@FLAVORS
async def test_adr_test_2_a_field_with_a_default_and_a_required_reporter_fit(
    db: Database, flavor: JiraFlavor
):
    """ADR 0067, test 2. The Data Center sample marks the reporter required with no default."""
    kit = PracticeKit(db, flavor)
    kit.store.require_field("MOCK", "Task", "components", default=True)
    lines = write_lines(document(), "Task")
    checked = await checks(db, kit).check(lines)
    assert checked.readings == ((lines[0], Fits()),)
    assert checked.passes and checked.stop is None
    assert createmeta_calls(kit) == [
        f"GET /rest/api/{'3' if flavor == 'cloud' else '2'}/issue/createmeta/MOCK/issuetypes",
        f"GET /rest/api/{'3' if flavor == 'cloud' else '2'}/issue/createmeta/MOCK/issuetypes/"
        f"{TASK_ID[flavor]}",
    ]


@FLAVORS
async def test_a_required_field_with_no_default_doesnt_fit_and_names_the_field(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.require_field("MOCK", "Task", "components")
    name = "Component/s" if flavor == "datacenter" else "Components"
    checked = await checks(db, kit).check([OURS])
    assert checked.readings == (
        (OURS, DoesntFit(f"Jira project MOCK now needs {name} on new tickets.", (name,))),
    )
    assert not checked.passes
    assert checked.stop == checked.readings[0][1]


async def test_a_field_the_write_sends_that_left_the_screen_doesnt_fit(db: Database):
    kit = PracticeKit(db)
    kit.store.off_screen("MOCK", "Task", "labels")
    kit.store.require_field("MOCK", "Task", "duedate")
    (reading,) = (await checks(db, kit).check([OURS])).readings
    assert reading[1] == DoesntFit(
        "Jira project MOCK now needs Due Date on new tickets. "
        "Jira project MOCK no longer takes Labels on new tickets.",
        ("Due Date",),
    )


async def test_a_field_the_run_decides_is_neither_missing_nor_extra(db: Database):
    kit = PracticeKit(db)
    kit.store.require_field("MOCK", "Task", "description")
    lines = write_lines(document(body="={{ $json.notes }}"), "Task")
    (reading,) = (await checks(db, kit).check(lines)).readings
    assert reading[1] == Fits(("Description, set while the run runs",))
    assert reading[1].words == "Fits. Not checked: Description, set while the run runs."


async def test_a_missing_issue_type_project_or_create_permission_doesnt_fit(db: Database):
    kit = PracticeKit(db)
    kit.store.drop_issue_type("MOCK", "Task")
    kit.store.drop_project("GONE")
    checked = await checks(db, kit).check([OURS, ours_in("GONE")])
    assert [result for _, result in checked.readings] == [
        DoesntFit("Jira project MOCK has no issue type Task now.", issue_type_missing=True),
        DoesntFit("Jira can’t find project GONE or its issue type Task now."),
    ]
    kit.store.fail_next(403)
    (forbidden,) = (await checks(db, kit).check([ours_in("SUP")])).readings
    assert forbidden[1] == DoesntFit("The Jira account may not create tickets in project SUP now.")


async def test_adr_test_4_jira_refusing_the_key_is_key_refused(db: Database):
    """ADR 0067, test 4, the check's half."""
    kit = PracticeKit(db)
    kit.store.fail_next(401)
    checked = await checks(db, kit).check([OURS])
    assert checked.readings == ((OURS, KEY_REFUSED),)
    assert checked.stop == KEY_REFUSED


async def test_an_address_the_platform_won_t_call_is_said_as_ours_and_still_stops_the_run(
    db: Database,
):
    """Jira was never asked, so nobody is told it refused the key."""

    async def inside(_: str) -> frozenset[IpAddress]:
        return frozenset({ip_address("10.20.0.7")})

    vetted = VettedTransport(PlatformAddresses(frozenset(), resolve=inside))
    client = httpx.AsyncClient(transport=vetted)
    jira = JiraRestAdapter("https://jira.example.test", "cloud", JiraAuth.bearer("t"), client)
    key = JiraAccount(PRACTICE, jira)

    checked = await checks(db, PracticeKit(db), key=key).check([n8ns("cloud")])

    assert checked.stop == KeyRefused(
        "The platform can’t use Jira’s address. An Admin presses Check now on Settings, Systems "
        "to see how to fix it."
    )


async def test_adr_test_3_no_answer_is_tried_once_more_after_a_short_wait(db: Database):
    """ADR 0067, test 3, the check's half: 503, then 429."""
    kit = PracticeKit(db)
    slept = Slept()
    kit.store.fail_next(503)
    once = await checks(db, kit, sleep=slept).check([OURS])
    assert once.readings == ((OURS, Fits()),)
    assert slept.waits == [FAST.retry_wait_seconds]

    for status, project in ((503, "SUP"), (429, "OPS")):
        kit.store.fail_next(status, times=2, retry_after=30)
        line = ours_in(project)
        twice = await checks(db, kit, sleep=slept).check([line])
        assert twice.readings == ((line, NO_ANSWER),)
        assert twice.stop == NO_ANSWER
    assert slept.waits == [FAST.retry_wait_seconds] * 3


WRITER_AUTH = JiraAuth.of("datacenter", practice_token(SIGNING_KEY), PRACTICE_EMAIL)


class Through(httpx.AsyncBaseTransport):
    """Sends each request on to the practice Jira, after a wait, and keeps what it sent with the
    key it carried."""

    def __init__(self, kit: PracticeKit, wait: float = 0) -> None:
        self.kit = kit
        self.wait = wait
        self.seen: list[tuple[str, str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path, request.headers["authorization"]))
        if self.wait:
            await asyncio.sleep(self.wait)
        answer = await self.kit.client.send(request)
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)


async def test_a_slow_jira_is_no_answer_within_each_ask_and_the_whole_check(db: Database):
    kit = PracticeKit(db)
    slow = httpx.AsyncClient(transport=Through(kit, wait=5))
    stuck = JiraRestAdapter(BASE, "datacenter", WRITER_AUTH, slow, sleep=no_wait)
    limits = Limits(ask_seconds=0.1, total_seconds=0.15, retry_wait_seconds=0.01)

    async def system_key() -> JiraAccount | None:
        return None

    live = LiveChecks(db, JiraAccount(PRACTICE, stuck), system_key, None, limits=limits)
    started = time.monotonic()
    checked = await live.check([OURS, ours_in("SUP")])
    assert time.monotonic() - started < 1
    assert [result for _, result in checked.readings] == [NO_ANSWER, NO_ANSWER]


@pytest.mark.parametrize(
    ("needs", "gives", "words"),
    [
        ("ChannelMessage.Send", {"User.Read", "ChannelMessage.Send"}, None),
        ("ChannelMessage.Send", {"User.Read"}, TEAMS_ONLY_READS),
        (
            "Channel.Create",
            {"User.Read", "ChannelMessage.Send"},
            "The workflow needs Channel.Create at Microsoft, which the platform never asks for. "
            "Take the step that needs it out.",
        ),
        (
            CANT_NAME_IN_TEAMS,
            {"User.Read", "ChannelMessage.Send", "Channel.Delete.All"},
            "The platform can’t tell what “Post” does in Microsoft Teams: it is an older version "
            "of n8n’s Teams block, a custom API call, or a choice made while the run runs. Write "
            "out what it does, in the newest version of the block.",
        ),
    ],
)
async def test_a_teams_step_the_sign_in_can_t_do_stops_the_check(
    db: Database, needs: str, gives: set[str], words: str | None
):
    """The answer is read from our own database, so Microsoft is never asked."""
    system = "Microsoft Teams account"
    line = NotCheckedLine(("Post",), system, "Not checked.", (needs,))
    writer = JiraAccount(PRACTICE, PracticeKit(db).jira)

    async def access() -> dict[str, frozenset[str]]:
        return {system: frozenset(gives), "Confluence": frozenset()}

    async def system_key() -> JiraAccount | None:
        return None

    live = LiveChecks(db, writer, system_key, None, access=access, limits=FAST)
    checked = await live.check([line])
    assert checked.stop == (None if words is None else DoesntFit(words))


async def test_a_sign_in_s_access_that_can_t_be_read_in_time_never_passes(db: Database):
    system = "Microsoft Teams account"
    line = NotCheckedLine(("Post",), system, "Not checked.", ("ChannelMessage.Send",))
    writer = JiraAccount(PRACTICE, PracticeKit(db).jira)

    async def access() -> dict[str, frozenset[str]]:
        await asyncio.sleep(5)
        return {system: frozenset({"ChannelMessage.Send"})}

    async def system_key() -> JiraAccount | None:
        return None

    limits = replace(FAST, ask_seconds=0.05)
    live = LiveChecks(db, writer, system_key, None, access=access, limits=limits)
    checked = await live.check([line])
    assert checked.readings == ((line, NoAnswer(f"{system} didn’t answer, so nothing ran.")),)


async def test_lines_that_say_not_checked_pass(db: Database):
    kit = PracticeKit(db)
    line = NotCheckedLine(("Comment",), "Jira", "Not checked. Words.")
    checked = await checks(db, kit).check([line])
    assert checked.readings == ((line, NotChecked("Not checked. Words.")),)
    assert checked.passes and checked.stop is None
    assert createmeta_calls(kit) == []


async def test_the_first_stop_is_a_line_that_doesnt_fit_then_a_refused_key_then_no_answer(
    db: Database,
):
    kit = PracticeKit(db)
    kit.store.drop_issue_type("GONE", "Task")
    unusable = await checks(db, kit).check([OURS, n8ns("datacenter")])
    assert [result for _, result in unusable.readings] == [Fits(), KEY_REFUSED]
    both = await checks(db, kit).check([n8ns("datacenter"), ours_in("GONE")])
    assert both.stop == DoesntFit(
        "Jira project GONE has no issue type Task now.", issue_type_missing=True
    )


@pytest.fixture
async def clocked(postgres: PostgresUrls) -> AsyncIterator[tuple[Database, list[datetime]]]:
    truncate_all(postgres.owner)
    now = [datetime.fromisoformat("2026-12-14T08:00:00+00:00")]
    database = Database(postgres.contexts, clock=lambda: now[0])
    await database.open()
    try:
        yield database, now
    finally:
        await database.close()


async def test_a_data_center_older_than_8_4_is_not_checked_and_read_once_a_day(
    clocked: tuple[Database, list[datetime]],
):
    db, now = clocked
    kit = PracticeKit(db)
    kit.store.server_version = "8.3.1"
    live = checks(db, kit)
    old = NotChecked(
        "Not checked. This Jira is older than 8.4, so it can’t say what a new ticket needs."
    )
    assert (await live.check([OURS])).readings == ((OURS, old),)
    asked = createmeta_calls(kit)
    assert asked == [
        "GET /rest/api/2/issue/createmeta/MOCK/issuetypes",
        "GET /rest/api/2/serverInfo",
    ]
    now[0] += timedelta(hours=23)
    assert (await live.check([OURS, ours_in("SUP")])).passes
    assert createmeta_calls(kit) == asked

    now[0] += timedelta(hours=2)
    kit.store.server_version = None
    assert (await live.check([OURS])).readings == ((OURS, Fits()),)
    assert len(createmeta_calls(kit)) == len(asked) + 2


async def test_the_n8n_block_asks_with_jiras_system_key(db: Database):
    kit = PracticeKit(db)
    kit.store.reader_token = practice_reader_token(SIGNING_KEY)
    reader = JiraRestAdapter(
        BASE, "datacenter", JiraAuth.bearer(kit.store.reader_token), kit.client, sleep=no_wait
    )
    key = JiraAccount(Identity("jira:reader"), reader)
    checked = await checks(db, kit, key=key).check([OURS, n8ns("datacenter")])
    assert [result for _, result in checked.readings] == [
        Fits(),
        DoesntFit("The Jira account may not create tickets in project MOCK now."),
    ]
    as_writer = JiraAccount(Identity("jira:writer-as-key"), kit.jira)
    (fits,) = (await checks(db, kit, key=as_writer).check([n8ns("datacenter")])).readings
    assert fits[1] == Fits()


def page(update: bool, cloud: bool) -> dict[str, Any]:
    """A page as Atlassian's REST docs show one: v2's operations in results, v1's in a list."""
    operations = [{"operation": "read", "targetType": "page"}]
    if update:
        operations.append({"operation": "update", "targetType": "page"})
    if cloud:
        return {
            "id": "123",
            "status": "current",
            "title": "Plan",
            "spaceId": "98432",
            "operations": {"results": operations, "meta": {"hasMore": False}},
        }
    return {
        "id": "123",
        "type": "page",
        "status": "current",
        "title": "Plan",
        "operations": operations,
    }


NOT_FOUND = {
    True: {"errors": [{"status": 404, "code": "NOT_FOUND", "title": "Not Found", "detail": None}]},
    False: {"statusCode": 404, "message": "No content found with id: ContentId{id=123}"},
}


def confluence(
    cloud: bool, answers: dict[str, tuple[int, Any]]
) -> tuple[ConfluenceRest, list[str]]:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        status, body = answers[request.url.path.removeprefix("/wiki")]
        return httpx.Response(status, content=json.dumps(body).encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return ConfluenceRest(WIKI, "Bearer t", client, sleep=no_wait, cloud=cloud), asked


@pytest.mark.parametrize("cloud", [True, False])
async def test_adr_test_9_a_deleted_confluence_page_doesnt_fit_and_the_line_names_it(
    db: Database, cloud: bool
):
    """ADR 0067, test 9, the reading half."""
    path = "/api/v2/pages/123" if cloud else "/rest/api/content/123"
    kit = PracticeKit(db)
    line = ConfluencePage(("Update page",), "123")
    rest, asked = confluence(cloud, {path: (200, page(update=True, cloud=cloud))})
    assert (await checks(db, kit, confluence=rest).check([line])).readings == ((line, Fits()),)
    query = "include-operations=true" if cloud else "expand=operations"
    assert asked == [f"GET /wiki{path}?{query}"]

    rest, _ = confluence(cloud, {path: (404, NOT_FOUND[cloud])})
    checked = await checks(db, kit, confluence=rest).check([line])
    assert checked.readings == ((line, DoesntFit("Confluence page 123 can’t be found now.")),)

    rest, _ = confluence(cloud, {path: (200, page(update=False, cloud=cloud))})
    (cant,) = (await checks(db, kit, confluence=rest).check([line])).readings
    assert cant[1] == DoesntFit("The Confluence account may not update page 123 now.")


async def test_confluence_refusing_the_key_or_not_answering_stops_as_jira_does(db: Database):
    kit = PracticeKit(db)
    line = ConfluencePage(("Update page",), "123")
    rest, _ = confluence(True, {"/api/v2/pages/123": (401, {})})
    (refused,) = (await checks(db, kit, confluence=rest).check([line])).readings
    assert refused[1] == KeyRefused(
        "Confluence refused the key. Ask whoever set up the platform to check it."
    )
    rest, asked = confluence(True, {"/api/v2/pages/123": (503, {})})
    (down,) = (await checks(db, kit, confluence=rest).check([line])).readings
    assert down[1] == NoAnswer("Confluence didn’t answer, so nothing ran.")
    assert len(asked) == 2


async def test_a_space_that_exists_fits_and_adding_pages_there_is_not_checked(db: Database):
    kit = PracticeKit(db)
    by_id, by_key = ConfluenceSpace(("New",), "98432"), ConfluenceSpace(("New",), "DOCS")
    cloud, asked = confluence(
        True,
        {
            "/api/v2/spaces/98432": (200, {"id": "98432", "key": "DOCS", "name": "Docs"}),
            "/api/v2/spaces": (200, {"results": []}),
        },
    )
    checked = await checks(db, kit, confluence=cloud).check([by_id, by_key])
    assert [result for _, result in checked.readings] == [
        Fits(("whether the account may add pages there",)),
        DoesntFit("Confluence space DOCS can’t be found now."),
    ]
    assert asked == ["GET /wiki/api/v2/spaces/98432?", "GET /wiki/api/v2/spaces?keys=DOCS"]

    datacenter, asked = confluence(False, {"/rest/api/space/DOCS": (200, {"key": "DOCS"})})
    checked = await checks(db, kit, confluence=datacenter).check([by_key, by_id])
    assert [result.words for _, result in checked.readings] == [
        "Fits. Not checked: whether the account may add pages there.",
        "Not checked. Confluence can’t look up space 98432 by its number.",
    ]
    assert asked == ["GET /wiki/rest/api/space/DOCS?"]


async def test_with_no_confluence_its_lines_are_not_checked(db: Database):
    kit = PracticeKit(db)
    line = ConfluencePage(("Update page",), "123")
    checked = await checks(db, kit).check([line])
    assert checked.readings == (
        (line, NotChecked("Not checked. Confluence isn’t connected to the platform.")),
    )


MODEL_MODULES = (
    "platform_api.orchestration.agents",
    "platform_api.orchestration.model_settings",
    "platform_api.orchestration.planning",
    "platform_api.orchestration.simulation_model",
    "anthropic",
    "openai",
    "langchain",
)


def imported(module: Any) -> set[str]:
    tree = ast.parse(Path(module.__file__).read_text())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


async def test_adr_test_10_the_check_only_reads_calls_no_model_and_asks_as_the_writes_account(
    db: Database,
):
    """ADR 0067, test 10, the invariant."""
    kit = PracticeKit(db)
    kit.store.reader_token = practice_reader_token(SIGNING_KEY)
    recorded = Through(kit)
    client = httpx.AsyncClient(transport=recorded)
    writer = JiraRestAdapter(BASE, "datacenter", WRITER_AUTH, client, sleep=no_wait)
    reader_auth = JiraAuth.bearer(kit.store.reader_token)
    reader = JiraRestAdapter(BASE, "datacenter", reader_auth, client, sleep=no_wait)

    async def system_key() -> JiraAccount | None:
        return JiraAccount(Identity("jira:reader"), reader)

    kit.store.require_field("MOCK", "Task", "components")
    live = LiveChecks(db, JiraAccount(PRACTICE, writer), system_key, None, limits=FAST)
    lines: list[WriteLine] = [OURS, n8ns("datacenter", "SUP")]
    await live.check(lines)
    kit.store.fail_next(503)
    await live.check([ours_in("OPS")])

    assert {method for method, _, _ in recorded.seen} == {"GET"}
    assert all(call.startswith("GET ") for call in kit.store.calls)
    assert await kit.store.tickets() == []
    by_project = {(path.split("/")[7], auth) for _, path, auth in recorded.seen}
    assert by_project == {
        ("MOCK", kit.jira.auth_header),
        ("OPS", kit.jira.auth_header),
        ("SUP", reader_auth.header),
    }

    for name, parameter in inspect.signature(LiveChecks).parameters.items():
        annotation = str(parameter.annotation).lower()
        assert not any(word in annotation for word in ("model", "agent", "planner")), name
    for module in (live_checks, live_check_lines, live_check_store, confluence_rest, jira_rest):
        assert not any(
            found == banned or found.startswith(f"{banned}.")
            for found in imported(module)
            for banned in MODEL_MODULES
        ), module.__name__


async def test_the_wired_check_asks_as_the_writer_and_with_jiras_system_key(db: Database):
    """ADR 0067, test 10, as wiring builds the check: our block's line goes out with the write
    connector's token, n8n's with Jira's System key, each kept under its own identity."""
    writer_token, reader_token = "writer-" + "token-one", "reader-" + "token-two"
    env = {
        **LOCAL_ENV,
        "JIRA_BASE_URL": "https://jira.example.test",
        "JIRA_API_TOKEN": writer_token,
        "N8N_KEY_JIRA_TOKEN": reader_token,
    }
    settings = settings_from_env(env)
    samples = FIXTURES / "jira-createmeta" / "datacenter"
    seen: list[tuple[str, str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers["authorization"]))
        name = "issuetypes" if request.url.path.endswith("/issuetypes") else "fields-task"
        return httpx.Response(200, content=(samples / f"{name}.200.json").read_bytes())

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    jira, _ = jira_for(settings, db, client)
    given = n8n_keys(settings)["jira"]
    keys = SettingsKeys({"jira": key_in_use("jira", given)})
    told = SettingsJira(settings.jira.issue_type, jira_address(settings), settings.jira.browse_url)
    reads = SystemJira(keys, told, client, client, jira)
    live = live_checks_for(settings, db, jira, reads, confluence_pages(settings.confluence))

    checked = await live.check([OURS, n8ns("datacenter", "SUP")])
    assert checked.passes
    assert {method for method, _, _ in seen} == {"GET"}
    assert {(path.split("/")[6], auth) for _, path, auth in seen} == {
        ("MOCK", f"Bearer {writer_token}"),
        ("SUP", f"Bearer {reader_token}"),
    }
    key_identity = await system_identity("jira", reads, writer_identity(settings), None)()
    async with db.transaction("orchestration") as uow:
        rows = await (
            await uow.conn.execute(
                "SELECT identity, project FROM orchestration.live_check_readings ORDER BY 2"
            )
        ).fetchall()
    assert rows == [
        {"identity": f"writer:{writer_identity(settings)}", "project": "MOCK"},
        {"identity": f"system_key:{key_identity}", "project": "SUP"},
    ]


def test_each_result_says_one_line_among_the_checks_before_deploy():
    """ADR 0067, section 7: the same results as a run's start, in the words Checks before deploy
    use. A part that fits says it fits, and No answer says what it couldn't check, as a place's
    line does, since nothing ran."""
    page, space = ConfluencePage(("Update",), "4821"), ConfluenceSpace(("New page",), "DOCS")
    later = Fits(("Description, set while the run runs",))
    gone = DoesntFit("Jira project MOCK now needs Components on new tickets.", ("Components",))
    title = NotCheckedLine(("Named",), "Confluence", "Not checked. “Named” names its page.")
    said = [
        (OURS, Fits(), "fits", "New tickets in Jira project MOCK fit"),
        (
            OURS,
            later,
            "fits",
            "New tickets in Jira project MOCK fit. Not checked: Description, set while the run "
            "runs.",
        ),
        (page, Fits(), "fits", "Confluence page 4821 can be updated"),
        (
            space,
            Fits(("whether the account may add pages there",)),
            "fits",
            "Confluence space DOCS found. Not checked: whether the account may add pages there.",
        ),
        (OURS, gone, "doesnt_fit", gone.words),
        (OURS, KEY_REFUSED, "key_refused", KEY_REFUSED.words),
        (
            OURS,
            NO_ANSWER,
            "no_answer",
            "Jira didn’t answer, so I can’t check new tickets in Jira project MOCK.",
        ),
        (
            page,
            NoAnswer("Confluence didn’t answer, so nothing ran."),
            "no_answer",
            "Confluence didn’t answer, so I can’t check Confluence page 4821.",
        ),
        (
            space,
            NoAnswer("Confluence didn’t answer, so nothing ran."),
            "no_answer",
            "Confluence didn’t answer, so I can’t check new pages in Confluence space DOCS.",
        ),
        (title, NotChecked(title.words), "not_checked", title.words),
    ]
    for line, result, outcome, words in said:
        assert (outcome_of(result), said_before_deploy(line, result)) == (outcome, words)
