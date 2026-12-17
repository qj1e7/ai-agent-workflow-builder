"""Signing in at Microsoft as a person, for n8n's own Teams block (ADR 0071, build step 13). The
platform's own Teams posts (ADR 0063) sign in nowhere and have nothing to do with this.

The facts are Microsoft's docs':

- The sign-in page and the token address, both under the company's own directory, and the errors:
  https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
- A refresh answers with a new refresh token, and the old one still works:
  https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
- Who signed in: https://learn.microsoft.com/en-us/graph/api/user-get
- The teams an account is in: https://learn.microsoft.com/en-us/graph/api/user-list-joinedteams

The app's secret and a code go to `login.microsoftonline.com` alone, and a token to
`graph.microsoft.com` alone. Microsoft's one call to withdraw a sign-in ends every sign-in the
person has, so the platform never makes it."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, override

from platform_api.jira_format import json_object
from platform_api.orchestration.key_tests import Account, NotPassed, TryLater
from platform_api.orchestration.live_check_lines import POSTS_IN_CHANNELS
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

READS: Final = frozenset({"User.Read", "Team.ReadBasic.All", "Channel.ReadBasic.All"})
CHANGES: Final = POSTS_IN_CHANNELS
APP_REFUSED: Final = (
    "Microsoft didn’t accept the app’s client ID with its client secret. The secret may have "
    "ended. Make a new one on the app’s Certificates & secrets page there, then change the app "
    "here."
)
NOT_LET_IN: Final = (
    "Microsoft Teams doesn’t let this account in. Sign in with an account that can use Teams."
)
NO_TEAM: Final = (
    "This account is in no team. Add it to the teams workflows post in, then sign in again."
)
_OAUTH_S_OWN: Final = frozenset({STAYS_SIGNED_IN, "openid", "profile", "email"})
_GRAPH: Final = "https://graph.microsoft.com/"
_SCOPE: Final = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,79}")
_KNOWN: Final = {name.lower(): name for name in (*READS, CHANGES)}


@dataclass(frozen=True)
class Microsoft(Provider):
    over = frozenset({"invalid_grant", "interaction_required", "consent_required"})

    @override
    def page(self, address: str) -> str:
        return f"{_directory(address)}/authorize"

    @override
    def tokens(self, address: str) -> str:
        return f"{_directory(address)}/token"

    @override
    def body(self, asked: Mapping[str, str]) -> dict[str, Any]:
        return {"data": asked}

    @override
    def scopes_in(self, told: object) -> frozenset[str]:
        """Microsoft may name a permission with Graph's address before it, and in another case."""
        found: set[str] = set()
        for said in str(told or "").split():
            name = said[len(_GRAPH) :] if said.lower().startswith(_GRAPH) else said
            if _SCOPE.fullmatch(name) and name.lower() not in _OAUTH_S_OWN:
                found.add(_KNOWN.get(name.lower(), name))
        return frozenset(found)

    @override
    def changes_in(self, scopes: Iterable[str]) -> frozenset[str]:
        return self.used(scopes) - self.reads

    @override
    def counted(self, who: Who | None, given: frozenset[str]) -> frozenset[str]:
        """All Microsoft gave. Its token carries what the person agreed to before as well, and the
        token n8n is lent can't be narrowed, so whether it only reads is never read from what the
        Admin picked."""
        return given

    @override
    def used(self, scopes: Iterable[str]) -> frozenset[str]:
        """No workflow may count on access the platform never asks for."""
        return frozenset(scopes) & self.asks(may_change=True)

    @override
    def can(self, scopes: Iterable[str]) -> str:
        return "read the names of its teams and channels" + (
            ", and post in a channel" if CHANGES in scopes else ""
        )

    @override
    async def tested(
        self, read: Read, token: Token, address: str, who: Who | None
    ) -> Found | NotPassed | TryLater:
        """Whether the token reads who signed in and a team they are in. It posts nothing."""
        scopes = token.scopes
        if not scopes:
            return self.untold(200, "the access it gave")
        if missing := sorted(self.reads - scopes):
            return NotPassed(self.person.access_missing.format(missing=listed(missing)))
        status, whose = await read("/v1.0/me")
        if status in (401, 403, 404):
            return NotPassed(NOT_LET_IN)
        if status != 200:
            return self.untold(status, "the account")
        status, teams = await read("/v1.0/me/joinedTeams")
        if status in (401, 403, 404):
            return NotPassed(NOT_LET_IN)
        joined = json_object(teams).get("value")
        if status != 200 or not isinstance(joined, list):
            return self.untold(status, "the teams")
        if not joined:
            return NotPassed(NO_TEAM)
        return Found(_account(whose), scopes, self._said(who, scopes))

    def _said(self, who: Who | None, scopes: frozenset[str]) -> str:
        asked = self.asks(may_change=isinstance(who, PersonSignIn) and who.may_change)
        words = f"Can {self.can(scopes)}."
        if more := sorted(scopes - asked):
            return (
                f"{words} {self.name} also gave it {listed(more)}, which the platform didn’t ask "
                "for."
            )
        return words if self.changes in scopes else f"{words} Can’t change anything."


MICROSOFT: Final = Microsoft(
    id="microsoft",
    name="Microsoft",
    system="teams",
    returns_to="/connect/microsoft",
    api="https://graph.microsoft.com",
    reads=READS,
    changes=CHANGES,
    asks_there={"response_mode": "query", "prompt": "select_account"},
    person=Way(
        "with a person’s sign-in",
        "The sign-in lacks {missing}. Add that permission to the app at Microsoft, then sign in "
        "again.",
    ),
    app_refused=APP_REFUSED,
    secret_ends=True,
)


def _directory(address: str) -> str:
    """`address` is the directory's id, held to its form as it was saved (`system_catalogue`)."""
    assert re.fullmatch(r"[0-9a-f-]{36}", address)
    return f"https://login.microsoftonline.com/{address}/oauth2/v2.0"


def _account(said: object) -> Account | None:
    told = json_object(said)
    id_ = told.get("id")
    if not isinstance(id_, str) or not id_:
        return None
    return Account(id_, shown_name(told.get("displayName") or told.get("userPrincipalName")))
