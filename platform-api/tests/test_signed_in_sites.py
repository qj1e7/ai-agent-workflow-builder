"""Each of n8n's own Confluence blocks uses the one site on the card (ADR 0071, section 5)."""

from typing import Any

import pytest

from platform_api.builder.checks_before_deploy import SystemNow, site_checks
from platform_api.orchestration.signed_in_sites import SignedInSite, other_sites

SITE = SignedInSite("https://codesparks.atlassian.net", "codesparks.atlassian.net", "site-1")


def said(site: Any, kind: str = "confluence", **node: Any) -> list[str]:
    parameters = {} if site is None else {"site": site}
    block = {"name": "Read", "type": f"n8n-nodes-base.{kind}", "parameters": parameters, **node}
    return other_sites({"nodes": [block]}, SITE)


def by_url(value: str) -> dict[str, Any]:
    return {"__rl": True, "mode": "url", "value": value}


@pytest.mark.parametrize(
    "site",
    [
        by_url("https://codesparks.atlassian.net"),
        by_url("https://CodeSparks.atlassian.net/wiki/spaces/SUP"),
        by_url("codesparks.atlassian.net"),
        {"__rl": True, "mode": "list", "value": "site-1"},
    ],
)
def test_the_site_on_the_card_passes(site: Any):
    assert said(site) == []


@pytest.mark.parametrize(
    "site",
    [
        by_url("https://another.atlassian.net"),
        by_url("https://codesparks.atlassian.net@evil.example"),
        by_url("https://codesparks.atlassian.net.evil.example"),
        by_url("https://evil.example\\@codesparks.atlassian.net"),
        by_url("https://evil.example/codesparks.atlassian.net"),
        by_url("https://codesparks.atlassian.net\tevil.example"),
        {"mode": "list", "value": "site-2"},
        {"mode": "list", "value": "https://codesparks.atlassian.net"},
        {"mode": "id", "value": "codesparks.atlassian.net"},
    ],
)
@pytest.mark.parametrize("kind", ["confluence", "confluenceTool"])
def test_another_site_stops_with_what_to_do(site: Any, kind: str):
    assert said(site, kind) == [
        "“Read” uses another Confluence site. Set its Site in n8n, By URL, to "
        "https://codesparks.atlassian.net."
    ]


@pytest.mark.parametrize("mode", ["url", "list", "id"])
def test_a_site_picked_while_it_runs_stops(mode: str):
    [words] = said({"mode": mode, "value": "={{ $json.site }}"})
    assert words.startswith("“Read” picks its Confluence site while it runs. Set its Site")


@pytest.mark.parametrize(
    "site", [None, by_url(""), by_url(" "), "https://codesparks.atlassian.net"]
)
def test_a_block_that_names_no_site_stops(site: Any):
    [words] = said(site)
    assert words.startswith("“Read” names no Confluence site.")


def test_a_block_that_never_runs_and_a_system_with_a_key_have_no_line():
    assert said(None, disabled=True) == []
    document = {"nodes": [{"name": "Read", "type": "n8n-nodes-base.confluence"}]}
    assert site_checks(document, {"Confluence": SystemNow("working", "confluence")}) == ()
    signs_in = {"Confluence": SystemNow("working", "confluence", site=SITE)}
    [line] = site_checks(document, signs_in)
    assert (line.state, line.system, line.says_the_change) == ("doesnt_fit", "Confluence", True)
