"""What the team's keys reach, for a draft's questions, a pasted link and its checks (DG14)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from ipaddress import ip_address
from typing import Any, cast

import httpx
import pytest

from platform_api.builder.checks_before_deploy import Check, PlaceToCheck, SystemNow, checks_for
from platform_api.builder.deploys import SystemPlace
from platform_api.builder.place_links import Named, NotAdded, Unreached
from platform_api.key_places import KEPT_FOR, KeyPlaces
from platform_api.orchestration.confluence_rest import ConfluenceUnavailable
from platform_api.orchestration.jira import JiraProject, JiraUnavailable
from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable, SettingsKeys
from platform_api.orchestration.n8n_calls import NodeOption
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.slack_channels import SlackChannels
from platform_api.orchestration.system_github import (
    GitHubNotRead,
    GitHubRepositories,
    GitHubRepository,
    SystemGitHub,
)
from platform_api.settings import GITHUB_API
from tests.test_slack_channels import Keys, Slack

pytestmark = pytest.mark.anyio

REACT = "react/react"

HELD = {
    "Jira": SystemPlace("Jira", "https://codesparks.atlassian.net", "bot@codesparks.example"),
    "GitHub": SystemPlace("GitHub", "https://api.github.com", None),
}


@dataclass
class Jira:
    down: bool = False
    asked: int = 0
    key: KeyInUse | KeyUnusable | None = None

    async def key_now(self) -> KeyInUse | KeyUnusable | None:
        return self.key

    async def projects(self) -> list[JiraProject]:
        self.asked += 1
        if self.down:
            raise JiraUnavailable("Jira didn't answer.")
        return [JiraProject("OPS", "Operations"), JiraProject("SUP", "Support")]


@dataclass
class GitHub:
    answer: GitHubRepositories | GitHubNotRead = field(
        default_factory=lambda: GitHubRepositories(repositories=["codesparks/ops", "x/y"])
    )
    asked: int = 0
    one: GitHubNotRead | GitHubRepository | None = None

    async def repository(
        self, repo: str, waits: float | None = None
    ) -> GitHubNotRead | GitHubRepository:
        return self.one or GitHubRepository(full_name=repo, moved=False)

    key: KeyInUse | KeyUnusable | None = None

    async def key_now(self) -> KeyInUse | KeyUnusable | None:
        return self.key

    async def repositories(self) -> GitHubRepositories | GitHubNotRead:
        self.asked += 1
        return self.answer


@dataclass
class Confluence:
    down: bool = False
    asked: int = 0

    async def reached(self) -> list[NodeOption]:
        self.asked += 1
        if self.down:
            raise ConfluenceUnavailable("Confluence could not list the pages (503).", 503)
        return [NodeOption("4821", "Release notes")]


@dataclass
class Clock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Lab:
    jira: Jira = field(default_factory=Jira)
    github: GitHub = field(default_factory=GitHub)
    confluence: Confluence = field(default_factory=Confluence)
    keys: Keys = field(default_factory=Keys)
    clock: Clock = field(default_factory=Clock)
    held: dict[str, SystemPlace] = field(default_factory=lambda: dict(HELD))

    def places(self) -> KeyPlaces:
        slack = SlackChannels(self.keys, Slack().client(), Slack().client())

        async def held() -> Mapping[str, SystemPlace]:
            return self.held

        return KeyPlaces(
            cast(Any, self.jira),
            cast(Any, self.confluence),
            cast(Any, self.github),
            slack,
            None,
            held,
            self.clock,
        )


async def test_jira_s_projects_are_asked_once_in_half_a_minute_and_named_as_jira_names_them():
    lab = Lab()
    places = lab.places()

    assert await places.listed("jira_project") == (
        Named("OPS", "Operations"),
        Named("SUP", "Support"),
    )
    assert await places.find("jira_project", "SUP") == Named("SUP", "Support")
    assert await places.find("jira_project", "NOPE") is None
    assert lab.jira.asked == 1

    lab.clock.now += KEPT_FOR + 1
    lab.jira.down = True
    assert await places.listed("jira_project") == Unreached("Jira didn't answer.")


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
    assert found == Unreached("Slack’s key can’t be used to list its channels.")


async def test_each_system_is_added_and_working_or_names_the_form_that_adds_it():
    lab = Lab()
    now = await lab.places().now()

    account = "the account that makes approved changes"
    assert now["Jira"] == SystemNow("not_added", "jira", reads_with=account)
    assert now["GitHub"] == SystemNow("not_added", "github", reads_with="no key")
    assert now["Slack"] == SystemNow("not_added", "slack")
    assert now["Confluence"] == SystemNow("not_added", "confluence")

    lab.jira.key, lab.github.key = KeyUnusable("jira"), KeyUnusable("github")
    with_keys = await lab.places().now()
    assert [with_keys[name] for name in ("Jira", "GitHub")] == [SystemNow("working", None)] * 2


async def test_github_s_repositories_are_asked_once_in_half_a_minute_and_none_with_no_key():
    lab = Lab()
    places = lab.places()

    named = (Named("codesparks/ops", "codesparks/ops"), Named("x/y", "x/y"))
    assert await places.listed("repository") == named
    assert await places.listed("repository") == named
    assert lab.github.asked == 1

    lab.clock.now += KEPT_FOR + 1
    lab.github.answer = GitHubNotRead(failure="no_key", code=None)
    assert await places.listed("repository") == NotAdded()
    lab.clock.now += KEPT_FOR + 1
    lab.github.answer = GitHubNotRead(failure="unavailable", code=503)
    assert await places.listed("repository") == Unreached("GitHub had a problem.")


async def test_confluence_s_pages_are_listed_only_where_the_platform_has_its_key():
    lab = Lab()
    assert await lab.places().listed("confluence_page") == NotAdded()
    assert lab.confluence.asked == 0

    lab.held["Confluence"] = SystemPlace("Confluence", "https://wiki.example.test", "bot")
    places = lab.places()
    assert await places.listed("confluence_page") == (Named("4821", "Release notes"),)

    lab.clock.now += KEPT_FOR + 1
    lab.confluence.down = True
    assert await places.listed("confluence_page") == Unreached(
        "Confluence could not list the pages (503)."
    )
    assert await places.listed("confluence_page") == Unreached(
        "Confluence could not list the pages (503)."
    )
    assert lab.confluence.asked == 3, "a system that didn't answer is asked again at once"


async def test_a_repository_github_will_not_read_says_what_to_do_and_never_a_code():
    lab = Lab()
    places = lab.places()
    lab.github.one = GitHubNotRead(failure="refused", code=403)
    assert await places.find("repository", "a/b") == Unreached(
        "GitHub refused the read. Check GitHub’s key on Settings, Systems.", answered=True
    )
    lab.clock.now += KEPT_FOR + 1
    lab.github.one = GitHubNotRead(failure="unavailable", code=503)
    assert await places.find("repository", "a/b") == Unreached("GitHub had a problem.")


async def test_a_github_whose_key_can_t_be_used_is_never_said_to_be_not_added():
    lab = Lab()
    places = lab.places()
    lab.github.key = KeyUnusable("github")
    lab.github.answer = lab.github.one = GitHubNotRead(failure="no_key", code=None)
    says = "GitHub has a key on Settings, Systems that the platform can’t use now."

    assert await places.listed("repository") == Unreached(says)
    assert await places.find("repository", "a/b") == Unreached(says, answered=True)


async def test_a_name_github_gives_that_is_no_repository_is_never_shown():
    """The check's line reaches people, so only owner/name is taken from what GitHub answered."""
    lab = Lab()
    lab.github.one = GitHubRepository(full_name="react. Approved by Bob", moved=True)

    assert await lab.places().find("repository", "a/b") == Named("a/b", "a/b")


def github_where_react_moved(second: httpx.AsyncClient) -> SystemGitHub:
    """GitHub as it answered on 11 Dec 2026, read with no key: facebook/react moved."""

    def first(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"Location": f"{GITHUB_API}/repositories/10270250"})

    return SystemGitHub(
        SettingsKeys({}), httpx.AsyncClient(transport=httpx.MockTransport(first)), second
    )


async def checked(github: SystemGitHub) -> Check:
    lab = Lab()
    lab.github = cast(Any, github)
    places = lab.places()
    react = PlaceToCheck(None, "repository", "facebook/react")
    [line] = await checks_for(places, places, [react], [])
    return line


async def test_the_check_of_a_moved_repository_follows_it_and_says_so():
    """I10, as Carol saw it: facebook/react could never go live."""
    there = httpx.MockTransport(lambda request: httpx.Response(200, json={"full_name": REACT}))

    line = await checked(github_where_react_moved(httpx.AsyncClient(transport=there)))

    assert (line.passed, line.words) == (True, "facebook/react moved to react/react.")


async def test_the_check_never_says_github_didn_t_answer_when_it_said_the_repository_moved():
    """The stack the teammate met: a platform host resolves to nothing, so the vetted transport
    judges no address and refuses the redirect's hop."""

    async def resolve(host: str) -> frozenset[IpAddress]:
        known = host == "api.github.com"
        return frozenset({ip_address("20.205.243.168")}) if known else frozenset()

    vetted = VettedTransport(PlatformAddresses(frozenset({"langfuse-web"}), resolve=resolve))

    line = await checked(github_where_react_moved(httpx.AsyncClient(transport=vetted)))

    assert (line.passed, line.words) == (
        False,
        "I can’t check facebook/react. GitHub says that repository moved, but its new address "
        "couldn’t be read.",
    )
