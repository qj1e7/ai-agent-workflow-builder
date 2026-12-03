"""What the team's keys reach, for a draft's questions, a pasted link and its checks (DG14)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, cast

import pytest

from platform_api.builder.checks_before_deploy import SystemNow
from platform_api.builder.deploys import SystemPlace
from platform_api.builder.place_links import Named, NotAdded, Unreached
from platform_api.key_places import KEPT_FOR, KeyPlaces
from platform_api.orchestration.jira import JiraProject, JiraUnavailable
from platform_api.orchestration.keys_in_use import KeyUnusable
from platform_api.orchestration.slack_channels import SlackChannels
from tests.test_slack_channels import Keys, Slack

pytestmark = pytest.mark.anyio

HELD = {
    "Jira": SystemPlace("Jira", "https://codesparks.atlassian.net", "bot@codesparks.example"),
    "GitHub": SystemPlace("GitHub", "https://api.github.com", None),
}


@dataclass
class Jira:
    down: bool = False
    asked: int = 0

    async def projects(self) -> list[JiraProject]:
        self.asked += 1
        if self.down:
            raise JiraUnavailable("Jira didn't answer.")
        return [JiraProject("OPS", "Operations"), JiraProject("SUP", "Support")]


@dataclass
class Clock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Lab:
    jira: Jira = field(default_factory=Jira)
    keys: Keys = field(default_factory=Keys)
    clock: Clock = field(default_factory=Clock)

    def places(self) -> KeyPlaces:
        slack = SlackChannels(self.keys, Slack().client(), Slack().client())
        return KeyPlaces(
            cast(Any, self.jira), cast(Any, None), cast(Any, None), slack, None, held, self.clock
        )


async def held() -> Mapping[str, SystemPlace]:
    return HELD


async def test_jira_s_projects_are_asked_once_in_half_a_minute_and_named_as_jira_names_them():
    lab = Lab()
    places = lab.places()

    assert await places.jira_projects() == (Named("OPS", "Operations"), Named("SUP", "Support"))
    assert await places.find("jira_project", "SUP") == Named("SUP", "Support")
    assert await places.find("jira_project", "NOPE") is None
    assert lab.jira.asked == 1

    lab.clock.now += KEPT_FOR + 1
    lab.jira.down = True
    assert await places.jira_projects() == Unreached("Jira didn't answer.")


async def test_a_link_must_name_the_host_the_key_reaches():
    places = Lab().places()

    assert await places.host("jira_project") == "codesparks.atlassian.net"
    assert await places.host("repository") == "github.com"
    assert await places.host("confluence_page") is None


async def test_slack_with_no_key_is_not_added_and_one_it_can_t_use_isn_t_answering():
    lab = Lab()
    assert await lab.places().find("channel", "#eng-housekeeping") == NotAdded()

    lab.keys.key = KeyUnusable("slack")
    found = await lab.places().find("channel", "#eng-housekeeping")
    assert found == Unreached("Slack's key can't be used to list its channels.")


async def test_each_system_is_added_and_working_or_names_the_form_that_adds_it():
    now = await Lab().places().now()

    assert now["Jira"] == SystemNow("working", None)
    assert now["GitHub"] == SystemNow("working", None)
    assert now["Slack"] == SystemNow("not_added", "slack")
    assert now["Confluence"] == SystemNow("not_added", None), "set up by the platform team"
