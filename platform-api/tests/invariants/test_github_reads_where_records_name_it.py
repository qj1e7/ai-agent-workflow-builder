"""Our reads of GitHub go only where the deploy record names GitHub (DG13, ADR 0061 section 4), as
test_keys_reach_only_their_system holds for Jira. One row, GitHub's System key, names the place a
record holds, the host n8n's GitHub key may reach and the address our Read block and the agents
read, before an Operator adds GitHub on Systems and after. With no row, records name GitHub's
public API, and the reads go there with no key."""

from urllib.parse import urlsplit

import httpx
import pytest

from platform_api.orchestration.system_github import SystemGitHub
from platform_api.settings import GITHUB_API, settings_from_env
from platform_api.wiring import SystemsHeld, deploy_systems
from tests.support import LOCAL_ENV
from tests.test_system_keys import GIVEN, Lab, platform_keys, sk, wired

__all__ = ["sk"]

pytestmark = pytest.mark.anyio

REPO = "langchain-ai/langgraph"


def recording(called: list[tuple[str, str | None]]) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        called.append(
            (str(request.url.copy_with(query=None)), request.headers.get("authorization"))
        )
        return httpx.Response(200, json=[])

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def test_our_github_reads_go_where_the_record_and_n8n_s_github_key_name_it(sk: Lab):
    keys = platform_keys(sk, GIVEN)
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys)
    called: list[tuple[str, str | None]] = []
    client = recording(called)
    github = SystemGitHub(keys, client, client)

    operator = {"server": "ghe.example.test/api/v3", "user": "carol", "accessToken": "ghp-9876"}
    for renewed in (None, operator):
        if renewed is not None:
            assert (await sk.put("github", renewed)).status_code == 200
        held = (await SystemsHeld(systems, {}).held())["GitHub"]
        await github.releases(REPO)
        assert held.address is not None
        assert called[-1][0] == f"{held.address}/repos/{REPO}/releases"
        n8n_key = sk.n8n.credentials["wab-github-read"]["data"]
        assert n8n_key["allowedDomains"] == urlsplit(held.address).hostname
        assert called[-1][1] == f"Bearer {n8n_key['accessToken']}", "the key n8n holds"


async def test_with_no_github_key_the_reads_go_to_the_public_api_the_record_names(sk: Lab):
    keys = platform_keys(sk, {"slack": GIVEN["slack"]})
    await keys.adopt()
    await keys.sweep()
    systems = wired(sk, keys)
    settings_hold = deploy_systems(settings_from_env(LOCAL_ENV), {})
    called: list[tuple[str, str | None]] = []
    client = recording(called)

    await SystemGitHub(keys, client, client).releases(REPO)

    held = (await SystemsHeld(systems, settings_hold).held())["GitHub"]
    assert (held.address, held.account) == (GITHUB_API, None)
    assert called == [(f"{GITHUB_API}/repos/{REPO}/releases", None)]
