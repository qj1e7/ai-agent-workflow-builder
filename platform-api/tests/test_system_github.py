"""GitHub as our Read block and the agents read it (DG13): with GitHub's System key, read at each
call, at the address its row names, or GitHub's public API with no key when there is no row."""

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from ipaddress import ip_address

import httpcore
import httpx
import pytest

from platform_api.orchestration.keys_in_use import KeyInUse, KeyUnusable
from platform_api.orchestration.platform_addresses import (
    IpAddress,
    PlatformAddresses,
    VettedTransport,
)
from platform_api.orchestration.system_github import (
    GitHubNotRead,
    GitHubReached,
    GitHubRelease,
    GitHubReleases,
    GitHubRepositories,
    GitHubRepository,
    SystemGitHub,
    not_read_words,
)
from platform_api.settings import GITHUB_API
from tests.test_platform_addresses import OWN, Answer, Network, answer
from tests.test_system_keys import GIVEN, Lab, platform_keys, sk

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

REPO = "langchain-ai/langgraph"
SETTINGS_KEY = KeyInUse(
    "github",
    "githubApi",
    {"server": "https://ghe.example.test/api/v3", "accessToken": "settings-token"},
    "https://ghe.example.test/api/v3",
    None,
    from_settings=True,
)
OPERATOR_KEY = KeyInUse(
    "github",
    "githubApi",
    {"server": "https://ghe-b.example.test/api/v3", "user": "carol", "accessToken": "carol-token"},
    "https://ghe-b.example.test/api/v3",
    "carol",
    from_settings=False,
)
RELEASES = [
    {"tag_name": "1.2.17rc1", "prerelease": True, "name": "1.2.17rc1", "id": 3},
    {"tag_name": "1.2.16", "name": "1.2.16", "published_at": "2026-11-12T08:00:00Z", "body": "x"},
    {"tag_name": "1.2.15"},
]


@dataclass
class Row:
    """GitHub's System key row as an Operator may change it while the platform runs."""

    key: KeyInUse | KeyUnusable | None

    async def key_now(self, system: str) -> KeyInUse | KeyUnusable | None:
        return self.key if system == "github" else None


type Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class GitHub:
    """GitHub's API as one client sees it: every request it was sent, with its key."""

    answer: Handler = field(default=lambda request: httpx.Response(200, json=RELEASES))
    seen: list[tuple[str, str | None]] = field(default_factory=list[tuple[str, str | None]])

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            self.seen.append((str(request.url), request.headers.get("authorization")))
            return self.answer(request)

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def reader(row: Row, settings: GitHub, operators: GitHub | httpx.AsyncClient) -> SystemGitHub:
    vetted = operators if isinstance(operators, httpx.AsyncClient) else operators.client()
    return SystemGitHub(row, settings.client(), vetted)


async def test_a_key_from_the_settings_reads_at_its_address_with_its_token():
    settings, operators = GitHub(), GitHub()

    read = await reader(Row(SETTINGS_KEY), settings, operators).releases(REPO)

    assert settings.seen == [
        (
            f"https://ghe.example.test/api/v3/repos/{REPO}/releases?per_page=30",
            "Bearer settings-token",
        )
    ]
    assert operators.seen == []
    assert read == GitHubReleases(
        releases=[
            GitHubRelease(
                tag="1.2.17rc1",
                name="1.2.17rc1",
                published_at=None,
                prerelease=True,
                draft=False,
                notes=None,
            ),
            GitHubRelease(
                tag="1.2.16",
                name="1.2.16",
                published_at="2026-11-12T08:00:00Z",
                prerelease=False,
                draft=False,
                notes="x",
            ),
            GitHubRelease(
                tag="1.2.15",
                name=None,
                published_at=None,
                prerelease=False,
                draft=False,
                notes=None,
            ),
        ],
        moved=False,
    )


async def test_with_no_system_key_github_s_public_api_is_read_with_no_key():
    """The place wiring.deploy_systems names for GitHub with no key."""
    settings = GitHub(lambda request: httpx.Response(200, json={"full_name": REPO}))

    read = await reader(Row(None), settings, GitHub()).repository(REPO)

    assert settings.seen == [(f"{GITHUB_API}/repos/{REPO}", None)]
    assert read == GitHubRepository(full_name=REPO, moved=False)


async def test_an_operator_s_key_is_read_from_the_next_call_on_through_the_vetted_client():
    row, settings, operators = Row(SETTINGS_KEY), GitHub(), GitHub()
    github = reader(row, settings, operators)

    await github.releases(REPO)
    row.key = OPERATOR_KEY
    await github.releases(REPO)

    assert [url.split("/repos")[0] for url, _ in settings.seen] == [
        "https://ghe.example.test/api/v3"
    ]
    assert operators.seen == [
        (
            f"https://ghe-b.example.test/api/v3/repos/{REPO}/releases?per_page=30",
            "Bearer carol-token",
        )
    ]


async def resolve(host: str) -> frozenset[IpAddress]:
    names = {"ghe-b.example.test": "93.184.216.20", "sneaky.example.test": "172.18.0.2"}
    return frozenset({ip_address(names[host])}) if host in names else await answer(host)


ADDRESSES = PlatformAddresses(OWN.hosts, OWN.services, resolve=resolve)
"""sneaky.example.test answers with the platform database's address."""


async def test_an_operator_s_github_that_resolves_to_a_platform_address_is_never_called():
    network = Network()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    sneaky = KeyInUse(
        "github",
        "githubApi",
        {"server": "https://sneaky.example.test", "user": "c", "accessToken": "t"},
        "https://sneaky.example.test",
        "c",
        from_settings=False,
    )
    settings = GitHub()

    read = await reader(Row(sneaky), settings, vetted).releases(REPO)

    assert read == GitHubNotRead(failure="unavailable", code=None)
    assert network.connected == [] and settings.seen == []


async def test_a_github_saved_before_at_an_address_now_refused_says_its_key_can_t_be_used():
    network = Network()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    plain = replace(OPERATOR_KEY, address="http://ghe-b.example.test/api/v3")

    read = await reader(Row(plain), GitHub(), vetted).releases(REPO)

    assert read == GitHubNotRead(failure="no_key", code=None)
    assert network.connected == []


class Redirecting(Answer):
    def __init__(self, to: str) -> None:
        super().__init__()
        self._answer = (
            f"HTTP/1.1 301 Moved Permanently\r\nLocation: {to}\r\nContent-Length: 0\r\n\r\n"
        ).encode()


class RedirectingNetwork(Network):
    def __init__(self, to: str) -> None:
        super().__init__()
        self._to = to

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.connected.append((host, port))
        self.streams.append(Redirecting(self._to))
        return self.streams[-1]


async def test_each_hop_of_a_redirect_is_vetted_so_github_can_t_send_the_read_to_the_platform():
    network = RedirectingNetwork("http://n8n:5678/rest/credentials")
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    operator = KeyInUse(
        "github",
        "githubApi",
        {"server": "https://ghe-b.example.test", "user": "c", "accessToken": "t"},
        "https://ghe-b.example.test",
        "c",
        from_settings=False,
    )

    read = await reader(Row(operator), GitHub(), vetted).releases(REPO)

    assert read == GitHubNotRead(failure="unavailable", code=301)
    assert network.connected == [("93.184.216.20", 443)], "n8n was never connected to"


def renamed(to: str) -> Handler:
    """GitHub answers a renamed repository's old name with a 301 to its id."""

    def answer(request: httpx.Request) -> httpx.Response:
        if "/repos/" in request.url.path:
            return httpx.Response(301, headers={"Location": to})
        return httpx.Response(200, json=RELEASES[1:])

    return answer


async def test_a_renamed_repository_is_followed_with_the_key_and_the_read_says_it_moved():
    settings = GitHub(renamed("https://ghe.example.test/api/v3/repositories/42/releases"))
    vetted = GitHub(renamed("https://ghe.example.test/api/v3/repositories/42/releases"))

    read = await reader(Row(SETTINGS_KEY), settings, vetted).releases("old/name")

    assert isinstance(read, GitHubReleases) and read.moved
    assert [tag.tag for tag in read.releases] == ["1.2.16", "1.2.15"]
    assert [key for _, key in settings.seen + vetted.seen] == ["Bearer settings-token"] * 2
    assert len(vetted.seen) == 1, "the second hop through the vetted client"


MOVED_UNREAD = GitHubNotRead(failure="unavailable", code=301)
"""GitHub answered that the repository moved, and the platform didn't read its new address."""


@pytest.mark.parametrize("key", [SETTINGS_KEY, None], ids=["the settings' key", "no key"])
@pytest.mark.parametrize(
    "to",
    [
        "https://elsewhere.example.test/repositories/42",
        "https://{host}.elsewhere.example.test/repositories/42",
        "http://{host}/repositories/42",
        "https://{host}:8443/repositories/42",
    ],
    ids=["another host", "a host that starts the same", "plain http", "another port"],
)
async def test_a_redirect_off_github_s_own_host_is_refused_and_never_asked(
    key: KeyInUse | None, to: str
):
    """I10: a move is followed only on the GitHub API host the read went to, over https, so the
    key goes nowhere else and no other host's releases are ever read as the repository's."""
    host = "api.github.com" if key is None else "ghe.example.test"
    settings, vetted = GitHub(renamed(to.format(host=host))), GitHub()

    read = await reader(Row(key), settings, vetted).releases("old/name")

    assert read == MOVED_UNREAD
    assert len(settings.seen) == 1 and vetted.seen == []


async def test_a_second_hop_is_held_to_the_same_host_as_the_first():
    settings = GitHub(renamed("https://ghe.example.test/api/v3/repositories/42/releases"))
    vetted = GitHub(
        lambda request: httpx.Response(302, headers={"Location": "https://elsewhere.example.test"})
    )

    assert await reader(Row(SETTINGS_KEY), settings, vetted).releases("old/name") == MOVED_UNREAD
    assert [url for url, _ in vetted.seen] == [
        "https://ghe.example.test/api/v3/repositories/42/releases"
    ]


async def test_a_redirect_that_never_ends_is_given_up_after_three_hops():
    again = "https://api.github.com/repos/old/name/releases"
    settings, vetted = GitHub(renamed(again)), GitHub(renamed(again))

    assert await reader(Row(None), settings, vetted).releases("old/name") == MOVED_UNREAD
    assert (len(settings.seen), len(vetted.seen)) == (1, 3)


async def test_an_address_in_plain_http_may_move_to_https_on_the_same_host():
    """As a GitHub Enterprise server saved as http:// does, and the stack's own mock GitHub, which
    has only http, redirects to itself."""
    for to in ("https://ghe-b.example.test/repositories/42", "http://ghe-b.example.test/r/42"):
        key = KeyInUse("github", "githubApi", {}, "http://ghe-b.example.test", "c", False)
        vetted = GitHub(renamed(to))

        read = await reader(Row(key), GitHub(), vetted).releases("old/name")

        assert isinstance(read, GitHubReleases) and read.moved
        assert vetted.seen[-1][0] == to


async def test_a_moved_repository_names_the_one_github_has_now():
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/facebook/react":
            return httpx.Response(301, headers={"Location": f"{GITHUB_API}/repositories/10270250"})
        return httpx.Response(200, json={"full_name": "react/react"})

    settings, vetted = GitHub(answer), GitHub(answer)

    read = await reader(Row(None), settings, vetted).repository("facebook/react")

    assert read == GitHubRepository(full_name="react/react", moved=True)
    assert vetted.seen == [(f"{GITHUB_API}/repositories/10270250", None)]


async def test_a_move_the_platform_can_t_read_is_never_github_not_answering():
    """I10: the redirect's hop looks up every one of the platform's own addresses first, so it can
    fail, or take too long, while GitHub answers. GitHub said the repository moved."""

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=RELEASES)

    moved = GitHub(renamed("https://api.github.com/repositories/42"))
    refused = GitHub(broken)
    stuck = httpx.AsyncClient(transport=httpx.MockTransport(slow))

    assert await reader(Row(None), moved, refused).repository("old/name") == MOVED_UNREAD
    assert await reader(Row(None), moved, stuck).repository("old/name", 0.01) == MOVED_UNREAD
    late = SystemGitHub(Row(None), stuck, refused.client())
    assert await late.repository("old/name", 0.01) == GitHubNotRead(
        failure="unavailable", code=None
    )


async def test_a_same_host_redirect_still_goes_through_the_vetted_transport():
    """The Fable review of DG13, minor 4: GitHub's own host, resolving to a platform address, is
    never connected to on the second hop."""
    key = KeyInUse("github", "githubApi", {}, "https://sneaky.example.test", "c", True)
    settings = GitHub(renamed("https://sneaky.example.test/repositories/42"))
    network = Network()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))

    assert await reader(Row(key), settings, vetted).releases("old/name") == MOVED_UNREAD
    assert network.connected == []


@pytest.mark.parametrize("key", [SETTINGS_KEY, None], ids=["the settings' key", "no key"])
async def test_a_redirect_from_the_settings_github_or_the_public_api_is_vetted_after_its_first_hop(
    key: KeyInUse | None,
):
    """The Fable review of DG13, minor 4. The platform team chose the first address, never the
    one GitHub sends the read on to, so every hop after it goes through the vetted transport."""
    settings = GitHub(renamed("http://n8n:5678/rest/credentials"))
    network = Network()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))

    read = await reader(Row(key), settings, vetted).releases("old/name")

    assert read == MOVED_UNREAD
    assert len(settings.seen) == 1, "only the first hop went out unvetted"
    assert network.connected == [], "n8n was never connected to"


async def test_a_key_the_platform_can_t_use_reads_nothing_rather_than_read_elsewhere():
    settings, operators = GitHub(), GitHub()

    read = await reader(Row(KeyUnusable("github")), settings, operators).releases(REPO)

    assert read == GitHubNotRead(failure="no_key", code=None)
    assert settings.seen == [] and operators.seen == []


def responding(status: int, body: object = None, **headers: str) -> Handler:
    return lambda request: httpx.Response(status, json=body or {}, headers=headers)


def broken(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (responding(404, {"message": "Not Found"}), GitHubNotRead(failure="not_found", code=404)),
        (responding(410), GitHubNotRead(failure="refused", code=410)),
        (responding(403), GitHubNotRead(failure="refused", code=403)),
        (
            responding(403, **{"x-ratelimit-remaining": "0"}),
            GitHubNotRead(failure="rate_limited", code=403),
        ),
        (
            responding(403, {"message": "API rate limit exceeded for 1.2.3.4."}),
            GitHubNotRead(failure="rate_limited", code=403),
        ),
        (
            responding(429, **{"retry-after": "60"}),
            GitHubNotRead(failure="rate_limited", code=429),
        ),
        (responding(429), GitHubNotRead(failure="unavailable", code=429)),
        (responding(503), GitHubNotRead(failure="unavailable", code=503)),
        (responding(200, {"not": "a list"}), GitHubNotRead(failure="unavailable", code=None)),
        (broken, GitHubNotRead(failure="unavailable", code=None)),
    ],
    ids=[
        "gone",
        "410",
        "refused",
        "limited by header",
        "limited by message",
        "limited 429",
        "busy",
        "down",
        "odd answer",
        "unreachable",
    ],
)
async def test_what_github_answers_is_one_failure_the_reads_tell_apart(
    answer: Handler, expected: GitHubNotRead
):
    assert await reader(Row(None), GitHub(answer), GitHub()).releases(REPO) == expected


async def test_the_check_asks_the_rate_limit_with_the_key_and_the_client_a_read_uses_now():
    """Home's GitHub check (DG15b). GitHub's rate limit counts against no limit, and GitHub says
    there when the key runs out."""
    runs_out = {"github-authentication-token-expiration": "2026-12-20 09:00:00 UTC"}
    row, settings, operators = Row(SETTINGS_KEY), GitHub(responding(200, **runs_out)), GitHub()
    github = reader(row, settings, operators)

    first = await github.check()
    row.key = OPERATOR_KEY
    second = await github.check()

    assert first == GitHubReached(expires_at=datetime(2026, 12, 20, 9, tzinfo=UTC))
    assert second == GitHubReached(expires_at=None)
    assert settings.seen == [(f"{SETTINGS_KEY.address}/rate_limit", "Bearer settings-token")]
    assert operators.seen == [(f"{OPERATOR_KEY.address}/rate_limit", "Bearer carol-token")]


async def test_with_no_system_key_the_check_asks_github_s_public_api_with_no_key():
    settings = GitHub(responding(200))

    assert await reader(Row(None), settings, GitHub()).check() == GitHubReached(expires_at=None)
    assert settings.seen == [(f"{GITHUB_API}/rate_limit", None)]


@pytest.mark.parametrize(
    ("row", "answer", "expected"),
    [
        (Row(SETTINGS_KEY), responding(401), GitHubNotRead(failure="refused", code=401)),
        (Row(SETTINGS_KEY), responding(503), GitHubNotRead(failure="unavailable", code=503)),
        (Row(SETTINGS_KEY), broken, GitHubNotRead(failure="unavailable", code=None)),
        (Row(KeyUnusable("github")), responding(200), GitHubNotRead(failure="no_key", code=None)),
    ],
    ids=["refused", "down", "unreachable", "unusable key"],
)
async def test_the_check_tells_a_refused_key_from_github_not_answering(
    row: Row, answer: Handler, expected: GitHubNotRead
):
    assert await reader(row, GitHub(answer), GitHub(answer)).check() == expected


@pytest.mark.parametrize("repo", ["not a repo", "owner/..", "owner", "a/b/c"])
async def test_a_name_that_isn_t_owner_and_repository_is_refused_before_github_is_asked(
    repo: str,
):
    settings = GitHub()

    read = await reader(Row(None), settings, GitHub()).releases(repo)

    assert read == GitHubNotRead(failure="refused", code=400)
    assert settings.seen == []


async def test_a_github_key_the_settings_stop_giving_reads_nothing_until_the_sweep_removes_it(
    sk: Lab,
):
    """Its row still names the old place until the key sweep removes it, so the reads stop then
    rather than read GitHub's public API while records name the old place."""
    given = platform_keys(sk, GIVEN)
    await given.adopt()
    await given.sweep()
    assert isinstance(await given.key_now("github"), KeyInUse)

    restarted = platform_keys(sk, {"slack": GIVEN["slack"]})
    await restarted.adopt()
    assert await restarted.key_now("github") == KeyUnusable("github")

    await restarted.sweep()
    assert await restarted.key_now("github") is None


REPOS = [
    {"full_name": REPO, "private": False},
    {"full_name": "codesparks/ops-runbooks", "private": True},
    {"full_name": "not a repo"},
]


async def test_the_repositories_a_key_can_see_are_listed_at_its_address_changed_last_first():
    """For a pick list (DG15): the key's own reach, as owner/name."""
    settings, operators = GitHub(lambda request: httpx.Response(200, json=REPOS)), GitHub()

    listed = await reader(Row(SETTINGS_KEY), settings, operators).repositories()

    assert settings.seen == [
        (
            "https://ghe.example.test/api/v3/user/repos?per_page=50&sort=updated",
            "Bearer settings-token",
        )
    ]
    assert operators.seen == []
    assert listed == GitHubRepositories(repositories=[REPO, "codesparks/ops-runbooks"])


async def test_an_operator_s_key_lists_through_the_vetted_client_only():
    settings, operators = GitHub(), GitHub(lambda request: httpx.Response(200, json=REPOS))

    listed = await reader(Row(OPERATOR_KEY), settings, operators).repositories()

    assert settings.seen == []
    assert [url for url, _ in operators.seen] == [
        "https://ghe-b.example.test/api/v3/user/repos?per_page=50&sort=updated"
    ]
    assert isinstance(listed, GitHubRepositories)


async def test_an_operator_s_github_at_a_platform_address_is_never_asked_for_its_list():
    network = Network()
    vetted = httpx.AsyncClient(transport=VettedTransport(ADDRESSES, network))
    sneaky = KeyInUse(
        "github",
        "githubApi",
        {"server": "https://sneaky.example.test", "user": "c", "accessToken": "t"},
        "https://sneaky.example.test",
        "c",
        from_settings=False,
    )

    listed = await reader(Row(sneaky), GitHub(), vetted).repositories()

    assert listed == GitHubNotRead(failure="unavailable", code=None)
    assert network.connected == []


@pytest.mark.parametrize("key", [None, KeyUnusable("github")], ids=["no key", "unusable key"])
async def test_with_no_key_it_can_use_nothing_is_listed_and_github_is_not_asked(
    key: KeyUnusable | None,
):
    settings, operators = GitHub(), GitHub()

    listed = await reader(Row(key), settings, operators).repositories()

    assert listed == GitHubNotRead(failure="no_key", code=None)
    assert settings.seen == [] and operators.seen == []


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (responding(401), GitHubNotRead(failure="refused", code=401)),
        (responding(503), GitHubNotRead(failure="unavailable", code=503)),
        (responding(200, {"not": "a list"}), GitHubNotRead(failure="unavailable", code=None)),
        (broken, GitHubNotRead(failure="unavailable", code=None)),
    ],
    ids=["refused", "down", "odd answer", "unreachable"],
)
async def test_a_list_github_didn_t_give_is_one_of_the_reads_failures(
    answer: Handler, expected: GitHubNotRead
):
    assert await reader(Row(SETTINGS_KEY), GitHub(answer), GitHub()).repositories() == expected


@pytest.mark.parametrize(
    ("failed", "words"),
    [
        (
            GitHubNotRead(failure="not_found", code=404),
            "GitHub couldn’t find that repository, or its key can’t see it.",
        ),
        (
            GitHubNotRead(failure="refused", code=401),
            "GitHub refused the read. Check GitHub’s key on Settings, Systems.",
        ),
        (
            GitHubNotRead(failure="refused", code=403),
            "GitHub refused the read. Check GitHub’s key on Settings, Systems.",
        ),
        (GitHubNotRead(failure="refused", code=410), "GitHub had a problem."),
        (GitHubNotRead(failure="unavailable", code=503), "GitHub had a problem."),
        (GitHubNotRead(failure="unavailable", code=429), "GitHub had a problem."),
        (GitHubNotRead(failure="unavailable", code=None), "GitHub could not be reached."),
        (
            GitHubNotRead(failure="unavailable", code=301),
            "GitHub says that repository moved, but its new address couldn’t be read.",
        ),
        (
            GitHubNotRead(failure="rate_limited", code=403),
            "GitHub is limiting how often we can ask it. Try again later.",
        ),
    ],
)
def test_a_read_that_failed_says_what_to_do_and_never_an_http_code(
    failed: GitHubNotRead, words: str
) -> None:
    """W16g: one wording per fact. The code stays in the field a person never reads."""
    assert not_read_words(failed) == words
