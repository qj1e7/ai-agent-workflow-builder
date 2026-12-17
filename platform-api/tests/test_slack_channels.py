"""The Slack channels the platform's Slack key can post in, which a drafted workflow's channel
question offers and a channel typed in the chat or in n8n must be one of (ADR 0051, section 5)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable, SettingsKeys
from platform_api.orchestration.platform_addresses import VettedTransport
from platform_api.orchestration.slack_channels import ChannelList, SlackChannels
from platform_api.settings import N8nKey
from tests.test_platform_addresses import Network
from tests.test_system_github import ADDRESSES, RedirectingNetwork

pytestmark = pytest.mark.anyio

KEY = N8nKey("slackApi", {"accessToken": "xoxb-test-not-a-secret"}, "https://slack.test/api")
KEYS = SettingsKeys({"slack": KeyInUse("slack", KEY.kind, KEY.data, KEY.asks, None, True)})
PAGES = {
    "": {
        "ok": True,
        "channels": [
            {"name": "support", "is_member": True},
            {"name": "random", "is_member": False},
            {"name": "unsaid"},
        ],
        "response_metadata": {"next_cursor": "two"},
    },
    "two": {
        "ok": True,
        "channels": [{"name": "eng-housekeeping", "is_member": True}],
        "response_metadata": {"next_cursor": ""},
    },
}
MISSING_SCOPE = {"ok": False, "error": "missing_scope", "needed": "groups:read"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 17, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Slack:
    """Slack's conversations.list, which can be down, or refuse private channels to a key
    without groups:read, as Slack does."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.down = False
        self.private_refused = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if self.down:
            raise httpx.ConnectError("down", request=request)
        if self.private_refused and "private_channel" in request.url.params.get("types", ""):
            return httpx.Response(200, json=MISSING_SCOPE)
        return httpx.Response(200, json=PAGES[request.url.params.get("cursor", "")])

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.answer))


async def test_it_lists_every_page_of_channels_the_key_is_a_member_of():
    slack = Slack()
    channels = SlackChannels(KEYS, slack.client(), slack.client())

    assert await channels.visible() == ["#eng-housekeeping", "#support"]
    assert slack.asked[0].url.path == "/api/conversations.list"
    assert slack.asked[0].headers["Authorization"] == "Bearer xoxb-test-not-a-secret"
    assert slack.asked[0].url.params["types"] == "public_channel,private_channel"


async def test_it_asks_slack_again_only_after_a_minute():
    slack, clock = Slack(), Clock()
    channels = SlackChannels(KEYS, slack.client(), slack.client(), clock=clock)
    await channels.visible()
    await channels.visible()
    assert len(slack.asked) == 2

    clock.now += timedelta(minutes=2)
    await channels.visible()
    assert len(slack.asked) == 4


async def test_no_key_or_no_answer_ever_offers_no_channel():
    assert await SlackChannels(SettingsKeys({}), Slack().client(), Slack().client()).visible() == []
    slack = Slack()
    slack.down = True
    assert await SlackChannels(KEYS, slack.client(), slack.client()).visible() == []


async def test_while_slack_doesn_t_answer_it_asks_once_a_window_and_keeps_the_last_list():
    slack, clock = Slack(), Clock()
    channels = SlackChannels(KEYS, slack.client(), slack.client(), clock=clock)
    assert await channels.listed() == ChannelList(
        ["#eng-housekeeping", "#support"], clock.now, False
    )
    listed_at = clock.now

    slack.down = True
    clock.now += timedelta(minutes=2)
    for _ in range(3):
        assert await channels.listed() == ChannelList(
            ["#eng-housekeeping", "#support"], listed_at, True
        )
    asked = len(slack.asked)
    assert asked == 3, "one failed try in the window, not one for each card read"

    clock.now += timedelta(seconds=40)
    await channels.listed()
    assert len(slack.asked) == asked + 1, "asked again once the window is over"


async def test_a_key_without_groups_read_lists_the_public_channels():
    slack = Slack()
    slack.private_refused = True
    clock = Clock()
    channels = SlackChannels(KEYS, slack.client(), slack.client(), clock=clock)

    assert await channels.visible() == ["#eng-housekeeping", "#support"]
    clock.now += timedelta(minutes=2)
    before = len(slack.asked)
    await channels.visible()
    assert [r.url.params["types"] for r in slack.asked[before:]] == ["public_channel"] * 2, (
        "it remembers the key can't list private channels"
    )


async def test_a_key_given_groups_read_later_lists_private_channels_within_the_hour():
    slack = Slack()
    slack.private_refused = True
    clock = Clock()
    channels = SlackChannels(KEYS, slack.client(), slack.client(), clock=clock)
    await channels.visible()

    slack.private_refused = False
    clock.now += timedelta(minutes=61)
    before = len(slack.asked)
    assert await channels.visible() == ["#eng-housekeeping", "#support"]
    assert slack.asked[before].url.params["types"] == "public_channel,private_channel"


@dataclass
class Keys:
    """Slack's System key as Settings, Systems holds it, which a person adds or changes."""

    key: KeyInUse | KeyUnusable | None = None

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        return self.key


async def test_a_key_added_or_changed_on_settings_lists_at_once():
    slack, clock, keys = Slack(), Clock(), Keys()
    channels = SlackChannels(keys, slack.client(), slack.client(), clock=clock)
    assert await channels.visible() == []
    slack.down = True
    keys.key = KeyInUse("slack", KEY.kind, KEY.data, KEY.asks, None, True)
    assert await channels.visible() == []

    slack.down = False
    keys.key = KeyInUse("slack", KEY.kind, {"accessToken": "xoxb-new"}, KEY.asks, None, False)
    assert await channels.visible() == ["#eng-housekeeping", "#support"]


def operators(host: str, kind: str = "slackApi") -> KeyInUse:
    """A Slack key an Operator added on Settings, Systems, whose address isn't the platform's
    choice."""
    return KeyInUse(
        "slack", kind, {"accessToken": "xoxb-carol"}, f"https://{host}/api", None, False
    )


async def test_an_operator_s_slack_that_resolves_to_a_platform_address_is_never_called():
    network, settings = Network(), Slack()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    channels = SlackChannels(Keys(operators("sneaky.example.test")), settings.client(), vetted)

    assert await channels.listed() == ChannelList([], None, True)
    assert network.connected == [] and settings.asked == []


async def test_an_operator_s_slack_is_never_followed_through_a_redirect():
    network = RedirectingNetwork("http://n8n:5678/rest/credentials")
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    channels = SlackChannels(Keys(operators("ghe-b.example.test")), Slack().client(), vetted)

    assert await channels.visible() == []
    assert network.connected == [("93.184.216.20", 443)], "n8n was never connected to"


@pytest.mark.parametrize(
    "key", [operators("ghe-b.example.test", kind="httpHeaderAuth"), KeyUnusable("slack")]
)
async def test_a_key_of_another_kind_or_one_the_platform_can_t_use_reads_nothing(
    key: KeyInUse | KeyUnusable,
):
    slack = Slack()
    channels = SlackChannels(Keys(key), slack.client(), slack.client())

    assert await channels.listed() == ChannelList([], None, False)
    assert await channels.key() is None
    assert slack.asked == []
