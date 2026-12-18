"""A stand-in for Microsoft's sign-in and Microsoft Graph, as their docs describe them (ADR 0071,
build step 13). Nothing here was run against the real ones.

- The sign-in page, the token address and their refusals:
  https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow
- A refresh token stays good after its use: https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
- The account: https://learn.microsoft.com/en-us/graph/api/user-get
- Its teams: https://learn.microsoft.com/en-us/graph/api/user-list-joinedteams"""

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com"
TENANT = "2f6b1c9e-3a47-4d0b-9f11-5c7d8e0a1b23"
READ = ("User.Read", "Team.ReadBasic.All", "Channel.ReadBasic.All")
SEND = "ChannelMessage.Send"
ACCOUNT = {
    "id": "9d3e7a10-64c2-4b8e-a1f5-0b2c4d6e8f90",
    "displayName": "Support bot",
    "userPrincipalName": "support.bot@codesparks.example",
}
TEAM = {"id": "3c1d5e7f-0a2b-4c6d-8e9f-1a2b3c4d5e6f", "displayName": "Releases"}


@dataclass
class FakeMicrosoft:
    client_id: str = field(default_factory=lambda: f"made-up-id-{secrets.token_hex(6)}")
    client_secret: str = field(default_factory=lambda: f"made-up-{secrets.token_hex(16)}")
    tenant: str = TENANT
    account: dict[str, Any] = field(default_factory=lambda: dict(ACCOUNT))
    teams: list[dict[str, Any]] = field(default_factory=lambda: [dict(TEAM)])
    also: tuple[str, ...] = ()
    """Permissions the app was given besides what is asked for. Microsoft names them too."""
    without: frozenset[str] = frozenset()
    """What the person, or their admin, didn't agree to."""
    says_scopes: bool = True
    lives_for: int = 3600
    refuses: dict[str, str] = field(default_factory=dict[str, str])
    """The error a kind of ask gets instead, by `grant_type`."""
    instead: dict[str, httpx.Response] = field(default_factory=dict[str, httpx.Response])
    """What an address answers instead of what it should."""
    tokens: list[str] = field(default_factory=list[str])
    refresh_tokens: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    """Each still good, with what its sign-in asked for."""
    codes: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])
    seen: list[httpx.Request] = field(default_factory=list[httpx.Request])

    @property
    def token_address(self) -> str:
        return f"{LOGIN}/{self.tenant}/oauth2/v2.0/token"

    async def answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        asked = str(request.url)
        if (other := self.instead.get(asked)) is not None:
            return other
        if asked == self.token_address:
            return self._token(request)
        if request.headers.get("Authorization") not in {f"Bearer {t}" for t in self.tokens}:
            return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}})
        match asked:
            case _ if asked == f"{GRAPH}/v1.0/me":
                return httpx.Response(200, json=self.account)
            case _ if asked == f"{GRAPH}/v1.0/me/joinedTeams":
                return httpx.Response(200, json={"value": self.teams})
            case _:
                return httpx.Response(404, json={"error": {"code": "NotFound"}})

    def agreed(self, address: str) -> tuple[str, str]:
        """The state and the code a person's browser brings back, once they signed in at
        `address` and agreed."""
        parts = urlsplit(address)
        page = f"{parts.scheme}://{parts.netloc}{parts.path}"
        assert page == f"{LOGIN}/{self.tenant}/oauth2/v2.0/authorize"
        asked = dict(parse_qsl(parts.query, strict_parsing=True))
        assert (asked["client_id"], asked["response_type"]) == (self.client_id, "code")
        assert (asked["response_mode"], asked["prompt"]) == ("query", "select_account")
        assert asked["code_challenge_method"] == "S256"
        code = f"made-up-code-{secrets.token_hex(16)}"
        self.codes[code] = asked
        return asked["state"], code

    def _token(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
        sent = dict(parse_qsl(request.content.decode()))
        if (error := self.refuses.get(sent["grant_type"])) is not None:
            return _refusal(error)
        if (sent["client_id"], sent["client_secret"]) != (self.client_id, self.client_secret):
            return _refusal("invalid_client", 401)
        if sent["grant_type"] == "refresh_token":
            wants = self.refresh_tokens.get(sent["refresh_token"])
            return _refusal("invalid_grant") if wants is None else self._gives(wants)
        assert sent["grant_type"] == "authorization_code"
        asked = self.codes.pop(sent["code"], None)
        digest = hashlib.sha256(sent["code_verifier"].encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        if asked is None or (asked["redirect_uri"], asked["code_challenge"]) != (
            sent["redirect_uri"],
            challenge,
        ):
            return _refusal("invalid_grant")
        wants = asked["scope"].split()
        assert "offline_access" in wants
        return self._gives(wants)

    def _gives(self, wants: list[str]) -> httpx.Response:
        self.tokens.append(f"made-up-token-{secrets.token_hex(16)}")
        refresh = f"made-up-refresh-{secrets.token_hex(16)}"
        self.refresh_tokens[refresh] = wants
        given = [s for s in (*wants, *self.also) if s not in {*self.without, "offline_access"}]
        # Microsoft's docs show a permission both alone and with Graph's address before it.
        said = " ".join(["profile", "openid", "email", *(f"{GRAPH}/{s}" for s in given)])
        told = {"scope": said} if self.says_scopes else {}
        return httpx.Response(
            200,
            json={
                "token_type": "Bearer",
                "expires_in": self.lives_for,
                "access_token": self.tokens[-1],
                "refresh_token": refresh,
                **told,
            },
        )


def _refusal(error: str, status: int = 400) -> httpx.Response:
    return httpx.Response(
        status,
        json={"error": error, "error_description": "AADSTS0: never shown", "error_codes": [0]},
    )
