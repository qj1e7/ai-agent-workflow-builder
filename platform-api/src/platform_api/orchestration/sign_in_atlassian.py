"""Signing in at Atlassian, for Confluence Cloud (ADR 0071): with a service account (build step 2)
or as a person (step 8). The secret goes to its sign-in host alone, and a token to its API host
alone. The address an Admin types is never called. It only names which of the account's sites to
use.

The test makes three reads (ADR 0071, section 5): the sites a sign-in reaches, the account, and one
space."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, cast, override

from platform_api.jira_format import json_list, json_object
from platform_api.orchestration.key_tests import Account, NotPassed, TryLater
from platform_api.orchestration.live_check_lines import ADDS_AND_EDITS_PAGES
from platform_api.orchestration.platform_addresses import host_of
from platform_api.orchestration.sign_in_provider import (
    STAYS_SIGNED_IN,
    Found,
    PersonSignIn,
    Provider,
    Read,
    Token,
    Way,
    Who,
    listed,
    shown_name,
)

READS: Final = frozenset(
    {"read:page:confluence", "read:space:confluence", "read:content-details:confluence"}
)
CHANGES: Final = ADDS_AND_EDITS_PAGES

PAIR_REFUSED: Final = (
    "Atlassian didn’t accept this client ID with this client secret, and it doesn’t say which is "
    "wrong. Copy both again from the service account’s OAuth 2.0 credentials."
)
NOT_A_SERVICE_ACCOUNT: Final = (
    "This client ID can’t sign in without a person, so it isn’t a service account’s. Use the "
    "service account’s own OAuth 2.0 credentials."
)
NO_ACCESS_GIVEN: Final = (
    "Atlassian gave these credentials none of the access they ask for. Make new ones for the "
    "service account, with the access workflows need."
)
APP_REFUSED: Final = (
    "Atlassian didn’t accept the app’s client ID with its client secret. Copy both again from the "
    "app’s Settings page there."
)


@dataclass(frozen=True)
class SiteWay(Way):
    """A way to sign in at Atlassian, where one sign-in may reach several sites."""

    no_such_site: str
    not_let_in: str
    no_space: str


BY_SERVICE_ACCOUNT: Final = SiteWay(
    said="with a service account",
    no_such_site="The service account can’t reach {host}{others} Check the address, or give the "
    "account access to this site.",
    access_missing="The service account’s credentials lack {missing}. Make new ones at Atlassian "
    "with that access too.",
    not_let_in="Confluence at {host} doesn’t let the service account in. Give the account access "
    "to Confluence there, then test again.",
    no_space="The service account sees no space at {host}. Give it the spaces workflows need, then "
    "test again.",
    ends_there="The service account’s credential still works at Atlassian. An Atlassian admin "
    "revokes it under Service accounts.",
)
BY_PERSON: Final = SiteWay(
    said="with a person’s sign-in",
    no_such_site="The account you signed in with can’t reach {host}{others} Check the address, or "
    "sign in with another account.",
    access_missing="The sign-in lacks {missing}. Add that access to the app at Atlassian, then "
    "sign in again.",
    not_let_in="Confluence at {host} doesn’t let this account in. Sign in with an account that can "
    "use it.",
    no_space="This account sees no space at {host}. Give it the spaces workflows need, then sign "
    "in again.",
    ends_there="Atlassian still lists our app. The person who signed in as {account} removes it "
    "under Connected apps in their Atlassian account.",
)
_SITE_ID: Final = re.compile(r"[A-Za-z0-9-]{1,64}")
_SCOPE: Final = re.compile(r"[a-z][a-z0-9.:_-]{0,79}")


class Atlassian(Provider):
    @override
    def page(self, address: str) -> str:
        return "https://auth.atlassian.com/authorize"

    @override
    def tokens(self, address: str) -> str:
        return "https://auth.atlassian.com/oauth/token"

    @override
    def body(self, asked: Mapping[str, str]) -> dict[str, Any]:
        # Its docs show a person's sign-in in JSON, and a service account's as a form.
        alone = asked["grant_type"] == "client_credentials"
        return {"data": asked} if alone else {"json": asked}

    @override
    def scopes_in(self, told: object) -> frozenset[str]:
        return _scopes(str(told or "").split()) - {STAYS_SIGNED_IN}

    @override
    def way_of(self, who: Who | None) -> SiteWay:
        return BY_PERSON if isinstance(who, PersonSignIn) else BY_SERVICE_ACCOUNT

    @override
    def changes_in(self, scopes: Iterable[str]) -> frozenset[str]:
        return frozenset(s for s in scopes if not s.startswith("read:"))

    @override
    def can(self, scopes: Iterable[str]) -> str:
        return "read pages and spaces" + (", and add or edit a page" if CHANGES in scopes else "")

    @override
    async def tested(
        self, read: Read, token: Token, address: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        """Whether the token reads Confluence at the one site `address` names."""
        way, host = self.way_of(who), host_of(address) or ""
        status, said = await read("/oauth/token/accessible-resources")
        if status != 200 or not isinstance(said, list):
            return self.untold(status, "the sites")
        sites = [json_object(site) for site in json_list(cast(object, said))]
        reached = {found: site for site in sites if (found := host_of(str(site.get("url"))))}
        others = sorted(reached.keys() - {host})
        if host not in reached:
            also = f". It can reach {listed(others)}." if others else " or any other site."
            return NotPassed(way.no_such_site.format(host=host, others=also))
        # Atlassian may list a site once for each product, with that product's access.
        here = [site for site in sites if host_of(str(site.get("url"))) == host]
        given = token.scopes or _scopes(
            name for site in here for name in json_list(site.get("scopes"))
        )
        scopes = self.counted(who, given)
        if missing := sorted(self.reads - scopes):
            return NotPassed(way.access_missing.format(missing=listed(missing)))
        site_id = str(reached[host].get("id"))
        if not _SITE_ID.fullmatch(site_id):
            return self.untold(status, "the id of the site")
        wiki = wiki_of(site_id)
        status, whose = await read(f"{wiki}/rest/api/user/current")
        if status not in (200, 401, 403, 404):
            return self.untold(status, "the account")
        # Nobody has checked yet whether a service account may read its own name, so an account
        # Atlassian doesn't tell is no refusal. The read below says if Confluence lets it in.
        account = _account(whose) if status == 200 else None
        status, spaces = await read(f"{wiki}/api/v2/spaces?limit=1")
        if status in (401, 403, 404):
            return NotPassed(way.not_let_in.format(host=host))
        spaces_seen = json_object(spaces).get("results")
        if status != 200 or not isinstance(spaces_seen, list):
            return self.untold(status, "a space")
        if not spaces_seen:
            return NotPassed(way.no_space.format(host=host))
        also = f" It also reaches {listed(others)}." if others else ""
        return Found(account, scopes, self.may(scopes, given) + also, site_id)


ATLASSIAN: Final = Atlassian(
    id="atlassian",
    name="Atlassian",
    system="confluence",
    returns_to="/connect/atlassian",
    api="https://api.atlassian.com",
    reads=READS,
    changes=CHANGES,
    asks_there={"audience": "api.atlassian.com", "prompt": "consent"},
    person=BY_PERSON,
    app_refused=APP_REFUSED,
    refusals={
        # RFC 6749, section 5.2, and the `access_denied` Atlassian's sign-in host gives.
        # Atlassian's own docs name none, so a person checks them against a real account.
        "invalid_client": PAIR_REFUSED,
        "access_denied": PAIR_REFUSED,
        "unauthorized_client": NOT_A_SERVICE_ACCOUNT,
        "invalid_scope": NO_ACCESS_GIVEN,
    },
)


def wiki_of(site_id: str) -> str:
    return f"/ex/confluence/{site_id}/wiki"


def _scopes(named: Iterable[object]) -> frozenset[str]:
    return frozenset(s for s in named if isinstance(s, str) and _SCOPE.fullmatch(s))


def _account(said: object) -> Account | None:
    told = json_object(said)
    id_ = told.get("accountId")
    if told.get("type") == "anonymous" or not isinstance(id_, str) or not id_:
        return None
    return Account(id_, shown_name(told.get("displayName") or told.get("publicName")))
