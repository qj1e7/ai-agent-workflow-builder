"""A stand-in for Atlassian's sign-in and Confluence Cloud, as their docs describe them (ADR 0071,
build steps 2 and 8). Nothing here was run against the real ones.

- The token address: https://support.atlassian.com/user-management/docs/create-oauth-2-0-credential-for-service-accounts/
- The page a person signs in on, and the sites a token reaches: https://developer.atlassian.com/cloud/confluence/oauth-2-3lo-apps/
- The account: https://developer.atlassian.com/cloud/confluence/rest/v1/api-group-users/
- The pages: https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/
- The spaces: https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-space/

Atlassian's docs don't say how the token address refuses, so the refusals are the ones RFC 6749,
section 5.2, names, and the `access_denied` its sign-in host is known to give."""

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

AUTHORIZE = "https://auth.atlassian.com/authorize"
SIGN_IN = "https://auth.atlassian.com/oauth/token"
API = "https://api.atlassian.com"
CLOUD_ID = "11223344-a1b2-3b33-c444-def123456789"
READ = "read:page:confluence read:space:confluence read:content-details:confluence"
ACCOUNT = {
    "type": "known",
    "accountId": "712020:made-up-account",
    "accountType": "app",
    "displayName": "Workflow builder",
}


def a_site(
    name: str = "codesparks", cloud_id: str = CLOUD_ID, scopes: str = READ
) -> dict[str, Any]:
    return {
        "id": cloud_id,
        "name": name,
        "url": f"https://{name}.atlassian.net",
        "scopes": scopes.split(),
        "avatarUrl": "https://site-admin-avatar-cdn.example/240/flag.png",
    }


@dataclass
class FakeAtlassian:
    client_id: str = field(default_factory=lambda: f"made-up-id-{secrets.token_hex(6)}")
    client_secret: str = field(default_factory=lambda: f"made-up-{secrets.token_hex(16)}")
    scopes: str = READ
    sites: list[dict[str, Any]] = field(default_factory=lambda: [a_site()])
    account: dict[str, Any] = field(default_factory=lambda: dict(ACCOUNT))
    spaces: list[dict[str, Any]] = field(default_factory=lambda: [{"id": "98311", "key": "SUP"}])
    pages: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    """Each page its account sees, by id, as REST v2 gives it."""
    lives_for: int = 3600
    instead: dict[str, httpx.Response] = field(default_factory=dict[str, httpx.Response])
    """What an address, without its query, answers instead of what it should."""
    tokens: list[str] = field(default_factory=list[str])
    refresh_tokens: list[str] = field(default_factory=list[str])
    spent: set[str] = field(default_factory=set[str])
    """Refresh tokens used once. Each works until `ten_minutes_pass`."""
    odd: dict[str, Any] = field(default_factory=dict[str, Any])
    """What an answer with a token says instead of what it should."""
    codes: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])
    """Each code given and not used yet, with what its sign-in asked for."""
    seen: list[httpx.Request] = field(default_factory=list[httpx.Request])

    @property
    def fields(self) -> dict[str, str]:
        return {
            "address": "https://codesparks.atlassian.net",
            "clientId": self.client_id,
            "clientSecret": self.client_secret,
        }

    async def answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        asked = str(request.url.copy_with(query=None))
        if (other := self.instead.get(asked)) is not None:
            return other
        if asked == SIGN_IN:
            return self._token(request)
        if request.headers.get("Authorization") not in {f"Bearer {t}" for t in self.tokens}:
            return httpx.Response(401, json={"code": 401, "message": "Unauthorized"})
        wiki = f"{API}/ex/confluence/{CLOUD_ID}/wiki"
        match asked:
            case _ if asked == f"{API}/oauth/token/accessible-resources":
                return httpx.Response(200, json=self.sites)
            case _ if asked == f"{wiki}/rest/api/user/current":
                return httpx.Response(200, json=self.account)
            case _ if asked == f"{wiki}/api/v2/spaces":
                return httpx.Response(200, json={"results": self.spaces, "_links": {}})
            case _ if asked == f"{wiki}/api/v2/pages":
                return httpx.Response(200, json={"results": list(self.pages.values())})
            case _ if page := self.pages.get(asked.removeprefix(f"{wiki}/api/v2/pages/")):
                return httpx.Response(200, json=page)
            case _:
                return httpx.Response(404, json={"message": "Not Found"})

    def agreed(self, address: str) -> tuple[str, str]:
        """The state and the code a person's browser brings back, once they signed in at
        `address` and agreed."""
        parts = urlsplit(address)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZE
        asked = dict(parse_qsl(parts.query, strict_parsing=True))
        assert (asked["client_id"], asked["response_type"]) == (self.client_id, "code")
        assert (asked["audience"], asked["prompt"]) == ("api.atlassian.com", "consent")
        assert asked["code_challenge_method"] == "S256"
        code = f"made-up-code-{secrets.token_hex(16)}"
        self.codes[code] = asked
        return asked["state"], code

    def _swapped(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        if (sent["client_id"], sent["client_secret"]) != (self.client_id, self.client_secret):
            return httpx.Response(401, json={"error": "access_denied"})
        if sent["grant_type"] == "refresh_token":
            if (used := sent["refresh_token"]) not in self.refresh_tokens:
                return httpx.Response(403, json={"error": "invalid_grant"})
            self.spent.add(used)
            return self._rotates()
        asked = self.codes.pop(sent["code"], None)
        digest = hashlib.sha256(sent["code_verifier"].encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        if asked is None or (asked["redirect_uri"], asked["code_challenge"]) != (
            sent["redirect_uri"],
            challenge,
        ):
            return httpx.Response(403, json={"error": "invalid_grant"})
        return self._rotates()

    def ten_minutes_pass(self) -> None:
        """A refresh token that was used works no longer."""
        self.refresh_tokens = [t for t in self.refresh_tokens if t not in self.spent]

    def withdrawn(self) -> None:
        self.refresh_tokens.clear()

    def _rotates(self) -> httpx.Response:
        self.refresh_tokens.append(f"made-up-refresh-{secrets.token_hex(16)}")
        told = {"refresh_token": self.refresh_tokens[-1], "scope": f"{self.scopes} offline_access"}
        return self._gives(told)

    def _token(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        if request.headers["Content-Type"] == "application/json":
            return self._swapped(request)
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
        sent = dict(parse_qsl(request.content.decode()))
        assert sent.pop("grant_type") == "client_credentials"
        if sent != {"client_id": self.client_id, "client_secret": self.client_secret}:
            refusal = {"error": "access_denied", "error_description": "Unauthorized"}
            return httpx.Response(401, json=refusal)
        return self._gives({"scope": self.scopes})

    def _gives(self, told: dict[str, str]) -> httpx.Response:
        self.tokens.append(f"made-up-token-{secrets.token_hex(16)}")
        return httpx.Response(
            200,
            json={
                "access_token": self.tokens[-1],
                "expires_in": self.lives_for,
                "token_type": "Bearer",
                **told,
                **self.odd,
            },
        )

    def signed_in(self) -> int:
        """How many times a token was asked for."""
        return len([r for r in self.seen if str(r.url) == SIGN_IN])
