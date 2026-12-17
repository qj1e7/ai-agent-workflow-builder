"""The practice Jira's create metadata (ADR 0067).

It answers from the samples in contracts/fixtures/jira-createmeta/, in each flavor's own shape and
paging. A test, or a browser lane through the dev route, can change a project's create screen, and
the practice Jira then refuses a create that no longer fits it, as Jira does. So the live check and
the write's own stop agree.
"""

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from platform_api import practice_jira
from platform_api.app import create_app
from platform_api.db import Database
from platform_api.orchestration.jira import CreateMeta, JiraFlavor, JiraRefused, NewIssue
from platform_api.orchestration.jira_rest import JiraAuth, JiraRestAdapter
from platform_api.practice_jira import PRACTICE_EMAIL, practice_reader_token
from tests.declared import ALICE, BOB
from tests.oidc_support import OIDC_ENV
from tests.practice import BASE, SIGNING_KEY, PracticeKit
from tests.support import FIXTURES, LOCAL_ENV, TestClient

pytestmark = pytest.mark.anyio

FLAVORS = pytest.mark.parametrize("flavor", ["datacenter", "cloud"])
VERSION = {"datacenter": "2", "cloud": "3"}
SAMPLES = FIXTURES / "jira-createmeta"
FIELDS_ROUTE = "/api/v1/dev/practice-jira/fields"
WRITE = NewIssue("MOCK", "Upgrade LangGraph", "Release notes.", ("wab-label",))
KINDS = re.compile(
    r"^(?:sample\.json|(?:issuetypes|fields-[a-z0-9-]+|unknown-project|serverinfo"
    r"|browse-only-issuetypes|browse-only-fields)\.[0-9]{3}\.json)$"
)
"""Every kind of sample the practice Jira answers from, so no file sits there unread."""


def sample(flavor: JiraFlavor, stem: str) -> tuple[int, Any]:
    """A sample's status, from its file name, and its body."""
    (path,) = (SAMPLES / flavor).glob(f"{stem}.*.json")
    return int(path.name.split(".")[1]), json.loads(path.read_text())


def items(body: dict[str, Any]) -> list[dict[str, Any]]:
    return next(v for k in ("issueTypes", "fields", "values", "results") if (v := body.get(k)))


def task_id(flavor: JiraFlavor) -> str:
    _, types = sample(flavor, "issuetypes")
    return next(t["id"] for t in items(types) if t["name"] == "Task")


async def get(kit: PracticeKit, flavor: JiraFlavor, path: str, **params: Any) -> httpx.Response:
    return await kit.client.get(
        f"{BASE}/rest/api/{VERSION[flavor]}{path}",
        params=params,
        headers={"Authorization": kit.jira.auth_header},
    )


async def fields_of(kit: PracticeKit, project: str = "MOCK") -> dict[str, Any]:
    meta = await kit.jira.create_metadata(project, "Task")
    assert isinstance(meta, CreateMeta)
    return {field.field_id: field for field in meta.fields}


def test_the_practice_jira_carries_the_same_samples_as_contracts():
    """platform-api's image has no contracts/ folder, so the practice Jira keeps its own copy."""
    ours = Path(practice_jira.__file__).with_name("createmeta_samples")
    for flavor in ("cloud", "datacenter"):
        names = sorted(p.name for p in (SAMPLES / flavor).iterdir())
        assert names == sorted(p.name for p in (ours / flavor).iterdir()), (
            f"Copy contracts/fixtures/jira-createmeta/{flavor}/ to {ours / flavor}."
        )
        for name in names:
            assert (ours / flavor / name).read_bytes() == (SAMPLES / flavor / name).read_bytes()
        assert json.loads((SAMPLES / flavor / "sample.json").read_text())["flavor"] == flavor
        assert all(KINDS.match(name) for name in names), names


@FLAVORS
async def test_the_issue_types_and_the_task_fields_are_the_samples_in_their_own_shape(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    types = await get(kit, flavor, "/issue/createmeta/MOCK/issuetypes")
    assert (types.status_code, types.json()) == sample(flavor, "issuetypes")
    fields = await get(kit, flavor, f"/issue/createmeta/MOCK/issuetypes/{task_id(flavor)}")
    assert (fields.status_code, fields.json()) == sample(flavor, "fields-task")


@FLAVORS
async def test_pages_follow_start_at_and_max_results_in_the_flavors_own_shape(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    path = f"/issue/createmeta/MOCK/issuetypes/{task_id(flavor)}"
    _, whole = sample(flavor, "fields-task")
    pages = []
    while not pages or sum(len(items(p)) for p in pages) < len(items(whole)):
        start = sum(len(items(p)) for p in pages)
        pages.append((await get(kit, flavor, path, startAt=start, maxResults=4)).json())
    assert [f for page in pages for f in items(page)] == items(whole)
    assert all(set(page) == set(whole) for page in pages)
    assert [page["startAt"] for page in pages] == list(range(0, 4 * len(pages), 4))
    assert {page["total"] for page in pages} == {len(items(whole))}
    if flavor == "datacenter":
        assert [page["isLast"] for page in pages] == [False] * (len(pages) - 1) + [True]


async def test_cloud_refuses_more_than_200_a_page(db: Database):
    kit = PracticeKit(db, "cloud")
    answer = await get(kit, "cloud", "/issue/createmeta/MOCK/issuetypes", maxResults=201)
    assert answer.status_code == 400
    answer = await get(kit, "cloud", "/issue/createmeta/MOCK/issuetypes", startAt="x")
    assert answer.status_code == 400


@FLAVORS
async def test_a_project_or_issue_type_that_does_not_exist_answers_as_the_sample_does(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    unknown = sample(flavor, "unknown-project")
    answer = await get(kit, flavor, "/issue/createmeta/no-such/issuetypes")
    assert (answer.status_code, answer.json()) == unknown
    answer = await get(kit, flavor, "/issue/createmeta/MOCK/issuetypes/987654")
    assert (answer.status_code, answer.json()) == unknown
    kit.store.drop_project("MOCK")
    answer = await get(kit, flavor, "/issue/createmeta/MOCK/issuetypes")
    assert (answer.status_code, answer.json()) == unknown
    with pytest.raises(JiraRefused, match="project"):
        await kit.jira.create_issue(WRITE)
    kit.store.reset_fields()
    assert (await get(kit, flavor, "/issue/createmeta/MOCK/issuetypes")).status_code == 200


@FLAVORS
async def test_the_account_that_may_only_browse_gets_the_browse_only_answers(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    reader = practice_reader_token(SIGNING_KEY)
    kit.store.reader_token = reader
    auth = JiraAuth.of(flavor, reader, PRACTICE_EMAIL)
    headers = {"Authorization": auth.header}
    api = f"{BASE}/rest/api/{VERSION[flavor]}/issue/createmeta/MOCK/issuetypes"
    types = await kit.client.get(api, headers=headers)
    assert (types.status_code, types.json()) == sample(flavor, "browse-only-issuetypes")
    fields = await kit.client.get(f"{api}/{task_id(flavor)}", headers=headers)
    assert (fields.status_code, fields.json()) == sample(flavor, "browse-only-fields")
    jira = JiraRestAdapter(BASE, flavor, auth, kit.client)
    assert await jira.create_metadata("MOCK", "Task") == CreateMeta((), None, ())


@FLAVORS
async def test_a_required_field_shows_and_a_create_without_it_is_refused(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.require_field("MOCK", "Task", "components")
    components = (await fields_of(kit))["components"]
    assert (components.required, components.has_default) == (True, False)
    with pytest.raises(JiraRefused) as refused:
        await kit.jira.create_issue(WRITE)
    assert refused.value.status == 400
    said = "components:" if flavor == "datacenter" else "Field 'components' is required"
    assert said in str(refused.value)
    assert await kit.tickets() == []
    other = await kit.jira.create_issue(NewIssue("SUP", "Upgrade", "", ("wab-label",)))
    assert other.startswith("SUP-")
    assert (await fields_of(kit, "SUP"))["components"].required is False


@FLAVORS
async def test_a_field_made_required_that_the_sample_lacks_is_added_to_the_screen(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.require_field("MOCK", "Task", "customfield_10500")
    added = (await fields_of(kit))["customfield_10500"]
    assert (added.required, added.has_default) == (True, False)
    with pytest.raises(JiraRefused, match="customfield_10500"):
        await kit.jira.create_issue(WRITE)


@FLAVORS
async def test_a_required_field_with_a_default_or_that_jira_fills_stops_no_create(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.require_field("MOCK", "Task", "priority", default=True)
    fields = await fields_of(kit)
    assert (fields["priority"].required, fields["priority"].has_default) == (True, True)
    assert fields["reporter"].required is True
    assert (await kit.jira.create_issue(WRITE)).startswith("MOCK-")


@FLAVORS
async def test_a_field_off_the_screen_is_refused_when_a_create_sends_it(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.off_screen("MOCK", "Task", "labels")
    assert "labels" not in await fields_of(kit)
    with pytest.raises(JiraRefused) as refused:
        await kit.jira.create_issue(WRITE)
    assert refused.value.status == 400
    assert "labels: Field 'labels' cannot be set" in str(refused.value)
    kit.store.require_field("MOCK", "Task", "labels")
    assert (await fields_of(kit))["labels"].required is True


@FLAVORS
async def test_a_dropped_issue_type_leaves_the_list_and_a_create_of_it_is_refused(
    db: Database, flavor: JiraFlavor
):
    kit = PracticeKit(db, flavor)
    kit.store.drop_issue_type("MOCK", "Task")
    meta = await kit.jira.create_metadata("MOCK", "Task")
    assert isinstance(meta, CreateMeta) and meta.issue_type is None
    assert "Task" not in {t.name for t in meta.issue_types} and meta.issue_types
    with pytest.raises(JiraRefused, match="issuetype"):
        await kit.jira.create_issue(WRITE)
    kit.store.reset_fields()
    assert (await kit.jira.create_issue(WRITE)).startswith("MOCK-")


async def test_a_data_center_older_than_8_4_has_no_create_metadata_calls(db: Database):
    kit = PracticeKit(db, "datacenter")
    _, info = sample("datacenter", "serverinfo")
    assert (await get(kit, "datacenter", "/serverInfo")).json() == info
    kit.store.server_version = "8.3.5"
    info = (await get(kit, "datacenter", "/serverInfo")).json()
    assert (info["version"], info["versionNumbers"]) == ("8.3.5", [8, 3, 5])
    assert (await get(kit, "datacenter", "/issue/createmeta/MOCK/issuetypes")).status_code == 404


async def test_the_dev_route_changes_a_create_screen_for_an_operator_only(db: Database):
    kit = PracticeKit(db, "datacenter")
    app = create_app(LOCAL_ENV)
    app.state.practice_jira = kit.store
    required = dict(change="required", project="MOCK", issue_type="Task", field="components")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.post(FIELDS_ROUTE, json=required)).status_code == 401
        assert (await client.post(FIELDS_ROUTE, headers=BOB, json=required)).status_code == 403
        assert (await fields_of(kit))["components"].required is False

        done = await client.post(FIELDS_ROUTE, headers=ALICE, json=required)
        assert done.status_code == 204
        assert (await fields_of(kit))["components"].required is True

        for wrong in (
            {"change": "required", "project": "MOCK", "issue_type": "Task"},
            {**required, "project": "not a key"},
            {**required, "field": "a field?"},
            {**required, "change": "delete_everything"},
        ):
            answer = await client.post(FIELDS_ROUTE, headers=ALICE, json=wrong)
            assert answer.status_code == 422, wrong

        off = {**required, "change": "off_screen", "field": "labels"}
        assert (await client.post(FIELDS_ROUTE, headers=ALICE, json=off)).status_code == 204
        assert "labels" not in await fields_of(kit)
        dropped = {"change": "issue_type_dropped", "project": "MOCK", "issue_type": "Bug"}
        assert (await client.post(FIELDS_ROUTE, headers=ALICE, json=dropped)).status_code == 204
        reset = {"change": "reset"}
        assert (await client.post(FIELDS_ROUTE, headers=ALICE, json=reset)).status_code == 204
        fields = await fields_of(kit)
        assert "labels" in fields and fields["components"].required is False


def test_the_dev_route_is_there_only_with_dev_sign_in_and_the_practice_jira():
    """The operator test above shows it is there with both. Here it is missing without either."""
    real_jira = {**LOCAL_ENV, "JIRA_BASE_URL": "https://jira.example.com"}
    real_jira["JIRA_API_TOKEN"] = "pat-1"
    body = {"change": "reset"}
    assert (
        TestClient(create_app(real_jira)).post(FIELDS_ROUTE, headers=ALICE, json=body).status_code
        == 404
    )
    assert TestClient(create_app(OIDC_ENV)).post(FIELDS_ROUTE, json=body).status_code == 404
    assert FIELDS_ROUTE not in create_app(LOCAL_ENV).openapi()["paths"]
