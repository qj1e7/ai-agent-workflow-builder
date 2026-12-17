"""Which Confluence site each of n8n's own Confluence blocks uses (ADR 0071, section 5). One
Atlassian sign-in may reach several sites, and a version may use only the one on the card. So its
Site must be that address, or that site's own id, written out. Code writes it in when the block
leaves it empty (`attach_keys`), and the checks before deploy stop any other.

Pure."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from platform_api.jira_format import json_list, json_object

BLOCKS: Final = frozenset({"n8n-nodes-base.confluence", "n8n-nodes-base.confluenceTool"})
SET_BY_US: Final = "Set by the platform"
"""What n8n keeps as the name of a Site code filled in. n8n's editor writes a Site anew without it
once a person changes it, so it stays only on code's own."""
PICKS_WHILE_RUNNING: Final = "“{block}” picks its Confluence site while it runs. {fix}"
NO_SITE: Final = "“{block}” names no Confluence site. {fix}"
ANOTHER_SITE: Final = "“{block}” uses another Confluence site. {fix}"
FIX: Final = "Set its Site in n8n, By URL, to {address}."
_BY_URL: Final = re.compile(r"(?:https?://)?([a-z0-9.-]+)(?:/[a-z0-9/_-]*)?", re.ASCII)
"""A plain address. Anything odder, which n8n might read as another host than we do, is no match."""


@dataclass(frozen=True)
class SignedInSite:
    address: str
    """As Settings, Systems names it."""
    host: str
    id: str | None
    """Atlassian's own id of the site, which n8n keeps when someone picks the site from its list."""


def site_set(parameters: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The block's Site, or None when it is empty, which is how n8n reads anything without a
    value."""
    site = json_object(parameters.get("site"))
    value = site.get("value")
    return site if str("" if value is None else value).strip() else None


def site_by_us(address: str) -> dict[str, Any]:
    """The Site code writes in for a block with none, which people are told of (`sites_we_set`)."""
    return {"__rl": True, "mode": "url", "value": address, "cachedResultName": SET_BY_US}


def sites_we_set(document: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Each block whose Site code filled in, with that site."""
    found: list[tuple[str, str]] = []
    for node in _blocks(document):
        site = site_set(json_object(node.get("parameters")))
        if site is not None and site.get("cachedResultName") == SET_BY_US:
            found.append((str(node.get("name")), str(site["value"])))
    return found


def _blocks(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    nodes = (json_object(node) for node in json_list(document.get("nodes")))
    return [n for n in nodes if n.get("type") in BLOCKS and not n.get("disabled")]


def picks_a_site(document: Mapping[str, Any]) -> bool:
    """A block that runs has a Site to check."""
    return bool(_blocks(document))


def other_sites(document: Mapping[str, Any], now: SignedInSite) -> list[str]:
    """Why each block that isn't on the card's site, written out, can't go live."""
    found: list[str] = []
    fix = FIX.format(address=now.address)
    for node in _blocks(document):
        site = site_set(json_object(node.get("parameters")))
        if (words := _wrong(site, now)) is not None:
            found.append(words.format(block=node.get("name"), fix=fix))
    return found


def _wrong(site: Mapping[str, Any] | None, now: SignedInSite) -> str | None:
    if site is None:
        return NO_SITE
    value = str(site["value"]).strip()
    if value.startswith("="):
        return PICKS_WHILE_RUNNING
    if site.get("mode") == "url":
        named = _BY_URL.fullmatch(value.lower())
        same = named is not None and named[1] == now.host
    else:
        same = value == now.id
    return None if same else ANOTHER_SITE
