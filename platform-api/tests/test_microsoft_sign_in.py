"""An Admin signs in to Microsoft Teams for n8n's own Teams block (ADR 0071, build step 13). What
every provider shares is in test_signing_in.py and test_sign_in_renews.py. A stand-in answers for
Microsoft, as its docs describe it. Nothing here was run against a real one."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from platform_api.orchestration import sign_in_microsoft
from platform_api.orchestration.model_settings import KeyBox
from platform_api.orchestration.people_store import People
from platform_api.orchestration.sign_in_attempts import SignInAttempts
from platform_api.orchestration.sign_in_microsoft import MICROSOFT
from platform_api.orchestration.sign_in_provider import SIGN_IN_AGAIN
from platform_api.orchestration.system_keys import SystemRow
from platform_api.orchestration.systems_history import read_systems_line
from platform_api.shared import TEAM_TIME_ZONE
from tests.fake_microsoft import ACCOUNT, GRAPH, READ, SEND, TENANT, FakeMicrosoft
from tests.test_lent_tokens import time_passes
from tests.test_signing_in import OURS, Uses
from tests.test_system_keys import Lab, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

BASE = "/api/v1/settings/sign-in/microsoft"
FORM = "/api/v1/settings/systems/teams/form"
KIND = "microsoftTeamsOAuth2Api"
OTHER_TENANT = "7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d"


@dataclass
class Teams:
    sk: Lab
    microsoft: FakeMicrosoft
    uses: Uses

    async def post(self, what: str, body: Any) -> httpx.Response:
        method = "PUT" if what == "app" else "POST"
        return await self.sk.call("alice", method, f"{BASE}/{what}", body)

    async def set_app(self, **other: Any) -> httpx.Response:
        app = {
            "client_id": self.microsoft.client_id,
            "client_secret": self.microsoft.client_secret,
            "secret_ends": "unknown",
        }
        return await self.post("app", {**app, **other})

    async def start(self, access: str = "read_and_change", address: str = TENANT) -> str:
        answer = await self.post("start", {"address": address, "access": access})
        assert answer.status_code == 200, answer.text
        return answer.json()["address"]

    async def signs_in(self, access: str = "read_and_change") -> httpx.Response:
        state, code = self.microsoft.agreed(await self.start(access))
        return await self.post("finish", {"state": state, "code": code})

    async def row(self) -> SystemRow:
        row = await self.sk.systems.row("teams")
        assert row is not None
        return row

    def lent(self) -> dict[str, Any]:
        [key] = [c for c in self.sk.n8n.credentials.values() if c["type"] == KIND]
        return key["data"]


@pytest.fixture
async def teams(sk: Lab) -> Teams:
    microsoft, uses = FakeMicrosoft(), Uses(())
    sk.outside.answer = microsoft.answer
    box = KeyBox("a-test-sealing-secret")
    attempts = SignInAttempts(sk.db, sk.keys, box, People(sk.db), OURS, uses)
    sk.app.state.sign_in_attempts = attempts
    made = Teams(sk, microsoft, uses)
    assert (await made.set_app()).status_code == 200
    return made


# The form


async def test_the_form_asks_the_directory_and_says_which_teams_this_is(teams: Teams):
    form = (await teams.sk.call("alice", "GET", FORM)).json()
    [directory], [way] = form["fields"], form["ways"]
    assert (directory["label"], directory["kind"]) == ("Directory (tenant) ID", "text")
    assert (way["at"], way["label"], way["fields"]) == (None, "By signing in", [])
    assert "Only for n8n’s own Teams block" in way["about"]
    assert way["notes"] == [
        "Notices and approval requests don’t use this. They go through Teams posts, as before.",
        "Tested against a stand-in, not yet a real Microsoft account.",
    ]
    signs_in = way["signs_in"]
    assert signs_in["returns_to"] == f"{OURS}/connect/microsoft"
    assert signs_in["app_secret_ends"] is True
    asked_for = {*READ, SEND, "offline_access"}
    [permissions] = [step for step in signs_in["app_steps"] if "permissions" in step]
    assert {word.strip(",.") for word in permissions.split()} >= asked_for


async def test_a_save_without_signing_in_is_refused(teams: Teams):
    answer = await teams.sk.put("teams", {"address": TENANT})
    assert answer.status_code == 422
    assert answer.json()["detail"].startswith("Microsoft Teams connects when you sign in")
    assert teams.microsoft.seen == []


# The way through


@pytest.mark.parametrize(
    ("access", "asks"), [("read", set(READ)), ("read_and_change", {*READ, SEND})]
)
async def test_the_sign_in_asks_for_the_adr_s_scopes_and_no_more(
    teams: Teams, access: str, asks: set[str]
):
    asked = parse_qs(urlsplit(await teams.start(access)).query)
    assert set(asked["scope"][0].split()) == {*asks, "offline_access"}
    assert asked["redirect_uri"] == [f"{OURS}/connect/microsoft"]


async def test_an_admin_signs_in_and_n8n_is_lent_a_token_and_nothing_else(teams: Teams):
    answer = await teams.signs_in()

    assert answer.status_code == 200, answer.text
    system = answer.json()["system"]
    assert (system["address"], system["account"], system["state"]) == (
        TENANT,
        "Support bot",
        "working",
    )
    assert system["state_words"] == (
        "Can read the names of its teams and channels, and post in a channel."
    )
    assert system["changes"] == ["Post in a Teams channel"]
    lent = teams.lent()
    assert lent["oauthTokenData"]["access_token"] == teams.microsoft.tokens[-1]
    assert (lent["allowedHttpRequestDomains"], lent["allowedDomains"]) == (
        "domains",
        "graph.microsoft.com",
    )
    held = str(teams.sk.n8n.credentials)
    for secret in (teams.microsoft.client_secret, *teams.microsoft.refresh_tokens):
        assert secret not in held
    assert {r.url.host for r in teams.microsoft.seen} == {
        "login.microsoftonline.com",
        "graph.microsoft.com",
    }


async def test_the_history_names_the_directory_and_the_account(teams: Teams):
    assert (await teams.signs_in()).status_code == 200
    words = (await teams.sk.history())[-1][1]
    assert words == (
        f"Microsoft Teams was connected at {TENANT}, as Support bot (account ID {ACCOUNT['id']}), "
        "with a person’s sign-in that can read the names of its teams and channels, and post in a "
        "channel."
    )
    assert read_systems_line(words) is not None


async def test_the_record_s_name_is_not_a_tell_s(teams: Teams):
    """A Tell's place is "Teams" in a deploy record (ADR 0063), so this key takes another name."""
    assert (await teams.signs_in()).status_code == 200
    assert set(await teams.sk.systems.places()) == {"Microsoft Teams account"}
    assert (await teams.sk.systems.access())["Microsoft Teams account"] == {*READ, SEND}


# What it refuses


@pytest.mark.parametrize(
    "address",
    [
        "common",
        "organizations",
        "codesparks.example",
        f"{TENANT}/oauth2",
        f"https://elsewhere.example/{TENANT}",
        "../../elsewhere",
    ],
)
async def test_only_a_directory_s_id_is_taken(teams: Teams, address: str):
    answer = await teams.post("start", {"address": address})
    assert answer.status_code == 422
    assert "Directory (tenant) ID is 32 letters and numbers" in answer.json()["detail"]


async def test_an_id_in_capitals_is_the_same_directory(teams: Teams):
    assert f"/{TENANT}/" in await teams.start(address=f" {TENANT.upper()} ")


async def test_access_the_person_did_not_agree_to_connects_nothing(teams: Teams):
    teams.microsoft.without = frozenset({SEND})
    answer = await teams.signs_in()
    assert answer.status_code == 422
    assert answer.json()["detail"].startswith(f"The sign-in lacks {SEND}.")
    assert teams.sk.n8n.credentials == {}


STILL_CAN = (
    "The token itself can still do more, which no workflow may use: {}. A Microsoft admin "
    "withdraws that in the Entra admin center, under Enterprise apps, this app, Permissions."
)
ONLY_READS = "Can read the names of its teams and channels."


async def test_with_read_picked_a_token_that_may_post_posts_for_no_workflow(teams: Teams):
    """An account may have agreed to more before. What a workflow may do is what Microsoft gave
    and the Admin picked, both, and the card names the rest."""
    teams.microsoft.also = ("Mail.Read", SEND)
    words = f"{ONLY_READS} {STILL_CAN.format('ChannelMessage.Send and Mail.Read')}"
    system = (await teams.signs_in("read")).json()["system"]

    assert (system["state_words"], system["changes"]) == (words, [])
    assert (await teams.row()).gives == set(READ)
    assert (await teams.sk.systems.access())["Microsoft Teams account"] == set(READ)
    checked = await teams.sk.call("alice", "POST", "/api/v1/settings/systems/teams/check")
    assert checked.json()["state_words"] == words, "a check says it too"


async def test_a_renewal_that_adds_a_permission_is_shown_and_widens_nothing(teams: Teams):
    assert (await teams.signs_in("read")).status_code == 200
    assert (await teams.row()).state_words == f"{ONLY_READS} Can’t change anything."
    teams.microsoft.also = (SEND,)
    await time_passes(teams.sk.db, timedelta(minutes=31))
    await teams.sk.keys.sweep()

    row = await teams.row()
    assert row.gives == set(READ)
    assert row.state_words == f"{ONLY_READS} {STILL_CAN.format(SEND)}"


async def test_going_down_to_read_asks_first_and_then_no_workflow_may_post(teams: Teams):
    """Microsoft goes on giving what the person agreed to before, so only the Admin's pick
    changed."""
    assert (await teams.signs_in("read_and_change")).status_code == 200
    teams.microsoft.also = (SEND,)
    state, code = teams.microsoft.agreed(await teams.start("read"))
    asks = (await teams.post("finish", {"state": state, "code": code})).json()

    assert asks["moves"]["less"] == "read the names of its teams and channels"
    assert (await teams.row()).gives == {*READ, SEND}, "nothing changed yet"
    moved = await teams.post("move", {"state": state})
    assert moved.json()["system"]["changes"] == []
    row = await teams.row()
    assert row.gives == set(READ)
    assert row.state_words == f"{ONLY_READS} {STILL_CAN.format(SEND)}"


async def test_an_answer_that_names_no_access_connects_nothing(teams: Teams):
    teams.microsoft.says_scopes = False
    assert (await teams.signs_in()).status_code == 503
    assert teams.sk.n8n.credentials == {}


async def test_a_refresh_that_names_no_access_leaves_it_as_it_was(teams: Teams):
    assert (await teams.signs_in()).status_code == 200
    teams.microsoft.says_scopes = False
    await time_passes(teams.sk.db, timedelta(minutes=31))
    await teams.sk.keys.sweep()
    assert ((await teams.row()).state, (await teams.row()).gives) == ("working", {*READ, SEND})


async def test_an_account_in_no_team_is_refused(teams: Teams):
    teams.microsoft.teams = []
    answer = await teams.signs_in()
    assert (answer.status_code, answer.json()["detail"]) == (422, sign_in_microsoft.NO_TEAM)


@pytest.mark.parametrize(
    ("error", "words"),
    [
        ("invalid_grant", MICROSOFT.code_refusals["invalid_grant"]),
        ("invalid_client", sign_in_microsoft.APP_REFUSED),
        ("unauthorized_client", sign_in_microsoft.APP_REFUSED),
    ],
)
async def test_a_refusal_is_said_in_our_words(teams: Teams, error: str, words: str):
    teams.microsoft.refuses["authorization_code"] = error
    answer = await teams.signs_in()
    assert (answer.status_code, answer.json()["detail"]) == (422, words)


# Staying signed in


async def test_a_refresh_at_the_same_directory_lends_the_next_token(teams: Teams):
    assert (await teams.signs_in()).status_code == 200
    was = teams.lent()["oauthTokenData"]["access_token"]
    await time_passes(teams.sk.db, timedelta(minutes=31))
    await teams.sk.keys.sweep()
    await teams.sk.keys.sweep()

    now = teams.lent()["oauthTokenData"]["access_token"]
    assert now == teams.microsoft.tokens[-1] != was
    assert (await teams.row()).gives == {*READ, SEND}
    [last] = [r for r in teams.microsoft.seen[-1:] if r.method == "POST"]
    assert str(last.url) == teams.microsoft.token_address


async def test_an_answer_lost_halfway_is_asked_for_again_with_the_old_refresh_token(teams: Teams):
    """Microsoft leaves the old one good, so a stop between its answer and our save loses
    nothing."""
    assert (await teams.signs_in()).status_code == 200
    await time_passes(teams.sk.db, timedelta(minutes=31))
    teams.microsoft.instead[teams.microsoft.token_address] = httpx.Response(503)
    await teams.sk.keys.sweep()
    assert (await teams.row()).state == "working"
    teams.microsoft.instead.clear()
    await teams.sk.keys.sweep()
    await teams.sk.keys.sweep()
    assert teams.lent()["oauthTokenData"]["access_token"] == teams.microsoft.tokens[-1]


@pytest.mark.parametrize("error", ["invalid_grant", "interaction_required", "consent_required"])
async def test_a_sign_in_that_is_over_says_to_sign_in_again(teams: Teams, error: str):
    assert (await teams.signs_in()).status_code == 200
    teams.microsoft.refuses["refresh_token"] = error
    await time_passes(teams.sk.db, timedelta(minutes=31))
    await teams.sk.keys.sweep()
    row = await teams.row()
    assert (row.state, row.state_words) == ("not_working", SIGN_IN_AGAIN)


async def test_a_new_app_secret_starts_a_stopped_sign_in_again(teams: Teams):
    assert (await teams.signs_in()).status_code == 200
    teams.microsoft.client_secret = f"{teams.microsoft.client_secret}-next"
    await time_passes(teams.sk.db, timedelta(minutes=31))
    await teams.sk.keys.sweep()
    assert (await teams.row()).state_words == sign_in_microsoft.APP_REFUSED
    assert (await teams.set_app()).status_code == 200
    await teams.sk.keys.sweep()
    assert (await teams.row()).state == "working"


async def test_another_directory_is_a_move_and_asks_first(teams: Teams):
    assert (await teams.signs_in()).status_code == 200
    teams.microsoft.tenant = OTHER_TENANT
    state, code = teams.microsoft.agreed(await teams.start(address=OTHER_TENANT))
    answer = await teams.post("finish", {"state": state, "code": code})
    assert answer.json()["moves"]["address"] == OTHER_TENANT
    assert (await teams.row()).address == TENANT


# The app's secret ends


async def test_the_app_says_when_its_secret_ends_or_is_not_kept(teams: Teams):
    for said in ({"secret_ends": None}, {"secret_ends": "day"}):
        answer = await teams.set_app(**said)
        assert (answer.status_code, answer.json()["detail"]) == (
            422,
            "Say when the client secret ends first.",
        )
    past = await teams.set_app(secret_ends="day", secret_ends_on="2020-01-31")
    assert past.status_code == 422


async def test_the_card_warns_14_days_before_the_secret_ends_until_a_new_one(teams: Teams):
    today = teams.sk.db.clock().astimezone(TEAM_TIME_ZONE).date()
    soon, later = today + timedelta(days=10), today + timedelta(days=300)
    assert (await teams.set_app(secret_ends="day", secret_ends_on=str(soon))).status_code == 200
    system = (await teams.signs_in()).json()["system"]
    assert (system["key_ends_on"], system["key_ends_soon"]) == (str(soon), True)
    assert system["key_ends_with_app"] is True

    assert (await teams.set_app(secret_ends="day", secret_ends_on=str(later))).status_code == 200
    row = await teams.row()
    assert row.ends is not None
    assert (row.ends.on, row.ends_soon) == (later, False)


async def test_nothing_ever_calls_microsoft_s_way_to_end_every_sign_in(teams: Teams):
    await teams.signs_in()
    await teams.post("cancel", {"state": "x"})
    assert {(r.method, str(r.url)) for r in teams.microsoft.seen} == {
        ("POST", teams.microsoft.token_address),
        ("GET", f"{GRAPH}/v1.0/me"),
        ("GET", f"{GRAPH}/v1.0/me/joinedTeams"),
    }
