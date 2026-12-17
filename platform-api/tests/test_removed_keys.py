"""An Admin removes a system's key (ADR 0080): what is asked, what goes, and what each failure
leaves behind."""

from dataclasses import replace
from typing import Any, cast

import httpx
import pytest

from platform_api.builder.checks_before_deploy import PlaceToCheck, checks_for
from platform_api.builder.deploys import Described, SystemPlace, still_in_place
from platform_api.builder.place_links import SYSTEM_OF
from platform_api.key_places import KeyPlaces
from platform_api.orchestration import n8n_credentials
from platform_api.orchestration.confluence_rest import ConfluenceUnavailable
from platform_api.orchestration.n8n import N8nError
from platform_api.orchestration.slack_channels import SlackChannels
from platform_api.orchestration.system_catalogue import CATALOGUE, NeedsSetup, System, SystemId
from platform_api.orchestration.system_github import SystemGitHub
from platform_api.orchestration.system_jira import DATA_CENTER
from platform_api.orchestration.system_keys import NotAnAdmin
from platform_api.shared import Principal, Role, UserId
from platform_api.wiring import SystemsHeld, deploy_systems
from tests.fake_atlassian import FakeAtlassian
from tests.test_confluence_cloud import atlassian, saved
from tests.test_drafted_workflows import HELD
from tests.test_hosted_jira import JIRA, a_token, add
from tests.test_key_places import GitHub, Jira
from tests.test_signing_in import Signing, si
from tests.test_slack_channels import Slack
from tests.test_system_keys import ZENDESK, Lab, LiveUse, sk

__all__ = ["atlassian", "si", "sk"]

pytestmark = pytest.mark.anyio


async def press(
    sk: Lab, system: SystemId, yes: str | None = None, user: str = "alice"
) -> httpx.Response:
    return await sk.call(user, "POST", f"/api/v1/settings/systems/{system}/remove", {"yes": yes})


async def asked(sk: Lab, system: SystemId, yes: str | None = None) -> dict[str, Any]:
    answer = await press(sk, system, yes)
    assert answer.status_code == 200, answer.text
    assert answer.json()["removed"] is False
    return answer.json()["asks"]


async def removed(sk: Lab, system: SystemId) -> None:
    answer = await press(sk, system, (await asked(sk, system))["yes"])
    assert answer.json() == {"removed": True, "asks": None}, answer.text


async def rows(sk: Lab, table: str) -> list[dict[str, Any]]:
    async with sk.db.connection("orchestration") as conn:
        return await (await conn.execute(f"SELECT * FROM orchestration.{table}")).fetchall()  # pyright: ignore


def held_by(sk: Lab) -> SystemsHeld:
    return SystemsHeld(sk.systems, HELD)


async def test_an_admin_removes_a_key_after_a_yes_that_names_each_live_workflow(sk: Lab):
    sk.systems._uses = LiveUse("https://acme.zendesk.com", "ops@example.test")  # pyright: ignore[reportPrivateUsage]
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    was, held, history = await sk.row("zendesk"), dict(sk.n8n.credentials), await sk.history()

    asks = await asked(sk, "zendesk")
    assert asks["pauses"] == ["Ticket summary"]
    assert asks["notes"] == ["The key still works at Zendesk until someone revokes it there."]
    assert (await sk.row("zendesk"), sk.n8n.credentials) == (was, held)
    assert await sk.history() == history

    assert (await press(sk, "zendesk", asks["yes"])).json()["removed"] is True
    assert await sk.row("zendesk") is None and sk.n8n.credentials == {}
    assert await rows(sk, "system_keys") == []
    await sk.keys.sweep()
    assert sk.n8n.credentials == {}
    assert (await sk.history())[-1] == (
        "alice",
        "Zendesk’s key was removed. It was at https://acme.zendesk.com, as ops@example.test.",
    )
    assert ZENDESK["apiToken"] not in str(await rows(sk, "settings_changes"))


async def test_it_asks_also_when_no_live_workflow_uses_the_system(sk: Lab):
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    assert (await asked(sk, "zendesk"))["pauses"] == []
    assert await sk.row("zendesk") is not None


async def test_a_yes_answers_only_the_question_it_was_given_to(sk: Lab):
    uses = LiveUse("https://acme.zendesk.com", "ops@example.test")
    sk.systems._uses = uses  # pyright: ignore[reportPrivateUsage]
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    first = await asked(sk, "zendesk")
    assert (await asked(sk, "zendesk", "a-made-up-yes"))["yes"] == first["yes"]

    uses.names = ["Ticket summary", "Went live meanwhile"]
    longer = await asked(sk, "zendesk", first["yes"])
    assert longer["pauses"] == uses.names

    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    renewed = await asked(sk, "zendesk", longer["yes"])
    assert renewed["yes"] != longer["yes"], "another Admin's new key is not the one agreed to"
    assert await sk.row("zendesk") is not None
    assert (await press(sk, "zendesk", renewed["yes"])).json()["removed"] is True


async def test_only_an_admin_removes_a_key(sk: Lab):
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    yes = (await asked(sk, "zendesk"))["yes"]
    assert (await press(sk, "zendesk", yes, "carol")).status_code == 403
    was_admin = Principal(UserId("carol"), frozenset({Role.ADMIN}), "Carol")
    by_the_list = await sk.systems.remove("zendesk", was_admin, yes)
    assert isinstance(by_the_list, NotAnAdmin), "the People list says who is an Admin now"
    assert await sk.row("zendesk") is not None


async def test_a_system_with_no_key_has_none_to_remove(sk: Lab):
    assert (await press(sk, "zendesk")).status_code == 404
    assert (
        await sk.call("alice", "POST", "/api/v1/settings/systems/nope/remove", {})
    ).status_code == 404


async def test_nothing_is_removed_when_n8n_doesn_t_answer(sk: Lab, monkeypatch: pytest.MonkeyPatch):
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    yes = (await asked(sk, "zendesk"))["yes"]
    was, history = await sk.row("zendesk"), await sk.history()

    async def down(*_: object) -> None:
        raise N8nError("down")

    with monkeypatch.context() as broken:
        broken.setattr(sk.keys._api, "delete_credential", down)  # pyright: ignore[reportPrivateUsage]
        answer = await press(sk, "zendesk", yes)
    assert answer.status_code == 503 and "nothing changed" in answer.json()["detail"]
    assert await sk.row("zendesk") == was and await sk.history() == history
    assert (await press(sk, "zendesk", yes)).json()["removed"] is True


async def test_a_key_our_database_kept_goes_back_into_n8n(sk: Lab, monkeypatch: pytest.MonkeyPatch):
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    yes, [was] = (await asked(sk, "zendesk"))["yes"], list(sk.n8n.credentials)

    async def lost(*_: object, **__: object) -> None:
        raise n8n_credentials.LockLost

    with monkeypatch.context() as broken:
        broken.setattr(n8n_credentials._history, "record_systems_change", lost)  # pyright: ignore[reportPrivateUsage]
        assert (await press(sk, "zendesk", yes)).status_code == 503
    assert await sk.row("zendesk") is not None and sk.n8n.credentials == {}
    await sk.keys.sweep()
    assert list(sk.n8n.credentials) == [was]


async def test_a_key_added_again_keeps_the_id_its_workflows_name(sk: Lab):
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    was = list(sk.n8n.credentials)
    await removed(sk, "zendesk")
    assert (await sk.put("zendesk", ZENDESK, "alice")).status_code == 200
    assert list(sk.n8n.credentials) == was
    row = await sk.row("zendesk")
    assert row is not None and row["updated_by"] is None, "it is added, not renewed"


async def test_a_key_from_the_platform_s_settings_is_not_removed_here(sk: Lab):
    await sk.keys.adopt()
    await sk.keys.sweep()
    held = dict(sk.n8n.credentials)
    answer = await press(sk, "slack")
    assert answer.status_code == 409
    assert answer.json()["detail"] == (
        "Slack’s key is set in the platform’s settings, so it can’t be removed here."
    )
    assert sk.n8n.credentials == held


async def test_the_settings_key_is_used_again_at_once_when_an_admin_s_is_removed(sk: Lab):
    await sk.keys.adopt()
    await sk.keys.sweep()
    assert (await sk.put("slack", {"accessToken": "xoxb-new-1234"})).status_code == 200
    asks = await asked(sk, "slack")
    assert asks["notes"][-1] == (
        "The platform’s settings give Slack a key too. It is used again once this one is removed."
    )
    assert (await press(sk, "slack", asks["yes"])).json()["removed"] is True

    row = await sk.row("slack")
    assert row is not None and row["from_settings"] is True
    await sk.keys.sweep()
    data = sk.n8n.credentials["wab-slack-send"]["data"]
    assert data["accessToken"] == "slack-token-for-tests"
    assert (await sk.history())[-1][1].endswith("The platform’s settings’ key is used again.")
    assert (await held_by(sk).held())["Slack"].removals == 1


async def test_a_sign_in_goes_with_what_it_holds_and_says_where_to_end_it(si: Signing):
    await si.connected()
    [note] = (await asked(si.sk, "confluence"))["notes"]
    assert note == (
        "Atlassian still lists our app. The person who signed in as Workflow builder removes it "
        "under Connected apps in their Atlassian account."
    )
    await removed(si.sk, "confluence")
    assert await si.rows("system_sign_ins") == [] and await si.rows("system_keys") == []
    assert si.sk.n8n.credentials == {}
    await si.sk.keys.sweep()
    assert si.sk.n8n.credentials == {}


async def test_a_service_account_s_note_names_an_atlassian_admin(sk: Lab, atlassian: FakeAtlassian):
    await saved(sk, atlassian.fields)
    [note] = (await asked(sk, "confluence"))["notes"]
    assert note == (
        "The service account’s credential still works at Atlassian. An Atlassian admin revokes it "
        "under Service accounts."
    )


async def test_a_hosted_jira_s_token_goes_and_its_workflows_stay_out_also_once_it_is_back(
    sk: Lab, caplog: pytest.LogCaptureFixture
):
    """ADR 0079. n8n holds this token, as the Jira's own user, and reaches it as Data Center."""
    sk.keys._keys.pop("jira", None)  # pyright: ignore[reportPrivateUsage]
    held = SystemsHeld(sk.systems, deploy_systems(sk.app.state.settings, {}))
    token = a_token()
    assert (await add(sk, token)).status_code == 200
    [(key_id, key)] = sk.n8n.credentials.items()
    place = (await held.held())["Jira"]
    assert (place.address, key["type"]) == (JIRA, DATA_CENTER)
    record = Described((place,), ())
    assert still_in_place(record, await held.held())
    assert (await sk.systems.view()).added[0].hosted

    asks = await asked(sk, "jira")
    assert asks["notes"] == ["The key still works at Jira until someone revokes it there."]
    assert (await press(sk, "jira", asks["yes"])).json()["removed"] is True

    assert sk.n8n.credentials == {} and await rows(sk, "system_keys") == []
    await sk.keys.sweep()
    assert sk.n8n.credentials == {}
    assert (await sk.history())[-1] == (
        "alice",
        f"Jira’s key was removed. It was at {JIRA}, as Workflow reader (user key JIRAUSER10100).",
    )
    assert token not in f"{await rows(sk, 'settings_changes')} {caplog.text}"
    assert not still_in_place(record, await held.held())
    assert (await sk.systems.view()).added == (), "so no line says what a hosted Jira can’t do"

    assert (await add(sk, token)).status_code == 200
    assert list(sk.n8n.credentials) == [key_id]
    back = (await held.held())["Jira"]
    assert (back.address, back.account) == (place.address, place.account)
    assert not still_in_place(record, await held.held())


async def test_the_history_names_who_was_really_acting(sk: Lab):
    sk.app.state.settings = replace(sk.app.state.settings, act_as=True)
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    yes = (await asked(sk, "zendesk"))["yes"]
    answer = await sk.client.post(
        "/api/v1/settings/systems/zendesk/remove",
        headers={"X-Dev-User": "bob", "X-Act-As": "alice"},
        json={"yes": yes},
    )
    assert answer.status_code == 200, answer.text
    line = (await rows(sk, "settings_changes"))[-1]
    assert (line["changed_by"], line["changed_by_real"]) == ("alice", "bob")


@pytest.mark.parametrize("tried", ["save", "remove"])
async def test_a_failed_try_s_log_names_who_was_really_acting(
    sk: Lab, caplog: pytest.LogCaptureFixture, tried: str
):
    method, path, body, status = {
        "save": ("PUT", "", {"fields": {"accessToken": ""}}, 422),
        "remove": ("POST", "/remove", {"yes": None}, 409),
    }[tried]
    await sk.keys.adopt()
    sk.app.state.settings = replace(sk.app.state.settings, act_as=True)
    for headers, who in (
        ({"X-Dev-User": "bob", "X-Act-As": "alice"}, f"bob, acting as alice, tried to {tried}"),
        ({"X-Dev-User": "alice"}, f"alice tried to {tried}"),
    ):
        caplog.clear()
        answer = await sk.client.request(
            method, f"/api/v1/settings/systems/slack{path}", headers=headers, json=body
        )
        assert answer.status_code == status, answer.text
        [line] = [r.getMessage() for r in caplog.records if f"tried to {tried}" in r.getMessage()]
        assert line.startswith(f"{who} slack's key, and nothing changed: ")


async def test_a_repository_the_removed_key_saw_is_looked_up_again_with_no_key(sk: Lab):
    """A place found is kept for half a minute, and never as something another key saw."""
    sk.keys._keys.clear()  # pyright: ignore[reportPrivateUsage]
    fields = {"server": "https://api.github.com", "accessToken": "gh-" + "token-1234"}
    assert (await sk.put("github", fields)).status_code == 200

    def github(request: httpx.Request) -> httpx.Response:
        seen = "Authorization" in request.headers
        return httpx.Response(200 if seen else 404, json={"full_name": "codesparks/ops"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(github))
    places = KeyPlaces(
        cast(Any, Jira()),
        cast(Any, NoConfluenceKey()),
        SystemGitHub(sk.keys, client, client),
        SlackChannels(sk.keys, Slack().client(), Slack().client()),
        sk.systems,
        SystemsHeld(sk.systems, deploy_systems(sk.app.state.settings, {})).held,
        lambda: 0.0,
    )
    private = OURS["GitHub"]
    [found] = await checks_for(places, places, [private], [])
    assert (found.passed, found.words) == (True, "GitHub repository codesparks/ops found")

    await removed(sk, "github")

    [line] = await checks_for(places, places, [private], [])
    assert (line.state, line.words) == (
        "not_found",
        "GitHub repository codesparks/ops not found, read with no key.",
    )


class NoConfluenceKey:
    """What `ConfluencePages` says once it has no key to read with."""

    async def reached(self) -> None:
        raise ConfluenceUnavailable("Confluence didn't answer.")

    async def read_page(self, page_id: str) -> None:
        raise ConfluenceUnavailable("Confluence didn't answer.")


OURS = {
    SYSTEM_OF[p.kind]: p
    for p in (
        PlaceToCheck(None, "jira_project", "OPS"),
        PlaceToCheck(None, "confluence_page", "4821"),
        PlaceToCheck(None, "repository", "codesparks/ops"),
        PlaceToCheck(None, "channel", "#eng-housekeeping"),
    )
}
STILL_READ = {
    "Jira": "Jira project OPS found, read with the account that makes approved changes",
    "GitHub": "GitHub repository codesparks/ops found, read with no key",
}
"""What our own reads fall back to (DG13). n8n's own block of either has nothing to fall back to."""
REMOVABLE = [s for s in CATALOGUE.values() if not isinstance(s.setup, NeedsSetup)]


@pytest.mark.parametrize("system", REMOVABLE, ids=lambda s: s.id)
async def test_the_checks_before_deploy_say_a_removed_system_isn_t_added(sk: Lab, system: System):
    """In the words a system nobody ever added has, over what the platform's settings always
    hold, where Confluence has a place with no address."""
    sk.keys._keys.clear()  # pyright: ignore[reportPrivateUsage]

    async def said() -> list[tuple[str, str | None]]:
        places = KeyPlaces(
            cast(Any, Jira()),
            cast(Any, NoConfluenceKey()),
            cast(Any, GitHub()),
            SlackChannels(sk.keys, Slack().client(), Slack().client()),
            sk.systems,
            SystemsHeld(sk.systems, deploy_systems(sk.app.state.settings, {})).held,
        )
        ours = [OURS[system.said]] if system.said in OURS else []
        lines = [
            *await checks_for(places, places, [], [system.said]),
            *await checks_for(places, places, ours, []),
        ]
        return [(line.words, line.system_id) for line in lines]

    never_added = await said()
    assert (await sk.put("zendesk", ZENDESK)).status_code == 200
    async with sk.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.system_keys SET system = %s, address = 'https://acme.test'",
            (system.id,),
        )
    assert not [words for words, _ in await said() if "isn’t added" in words]
    await removed(sk, system.id)

    now = await said()
    assert now == never_added
    if system.said in STILL_READ:
        theirs = f"{system.said} isn’t added yet, so n8n’s {system.said} block can’t reach it."
        assert now == [(theirs, system.id), (STILL_READ[system.said], None)]
        return
    words = [f"{system.said} isn’t added yet, so the workflow can’t reach it."]
    if system.said in OURS:
        words.append(f"{system.said} isn’t added yet, so I can’t check {OURS[system.said].value}.")
    assert now == [(one, system.id) for one in words], "each line has the button that adds it"


async def test_a_key_at_the_place_with_no_key_still_takes_its_workflows_out_of_place(sk: Lab):
    """GitHub is read with no key at the same address, and as no account either."""
    sk.keys._keys.pop("github")  # pyright: ignore[reportPrivateUsage]
    fields = {"server": "https://api.github.com", "accessToken": "gh-" + "token-1234"}
    assert (await sk.put("github", fields)).status_code == 200
    at = SystemPlace("GitHub", "https://api.github.com", None)
    held = SystemsHeld(sk.systems, {"GitHub": at})
    assert (await held.held())["GitHub"] == at
    await removed(sk, "github")
    now = (await held.held())["GitHub"]
    assert now == at and now.removals == 1
