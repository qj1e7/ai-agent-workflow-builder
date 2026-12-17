"""n8n-mcp's knowledge tools for the workflow drafter (ADR 0060): n8n's community templates and
block docs, from the database n8n-mcp carries. Our catalogue stays the truth, so nothing here
decides what a plan may hold.

The runtime talks to n8n-mcp over MCP's streamable HTTP transport: JSON-RPC posted to one
address with the token, an `initialize` that opens a session, then `tools/call` in that session.
n8n-mcp answers each post as JSON or as a short event stream, and forgets a session after 30 idle
minutes, so a call to a forgotten session opens a new one and asks once more. Each post times
out, no redirect is followed, and the token goes only to that address. Any failure is a
`KnowledgeUnavailable` with plain words, so the drafter carries on without it.

n8n-mcp must describe the n8n we run. Our image of it rebuilds its database from the pinned n8n,
and CI checks every block (scripts/check-n8n-mcp-matches.sh). Before the tools are offered, the
runtime also asks n8n-mcp for the versions of a few blocks and keeps the tools off when they
differ from the catalogue's, so a server of another n8n never reaches the drafter."""

import itertools
import json
import logging
import re
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol, cast
from urllib.parse import urlsplit

import httpx

from agent_runtime.catalogue import Catalogue
from agent_runtime.request_cause import OutsideClient

log = logging.getLogger(__name__)

URL_SETTING: Final = "DRAFTER_KNOWLEDGE_URL"
TOKEN_SETTING: Final = "DRAFTER_KNOWLEDGE_TOKEN"
TIMEOUT_SECONDS: Final = 10.0
PROTOCOL_VERSION: Final = "2025-06-18"
ACCEPTS: Final = "application/json, text/event-stream"
SESSION_HEADER: Final = "mcp-session-id"
ERROR_WORDS: Final = 300
"""The most characters of n8n-mcp's own error the model reads."""
PROBED: Final = (
    "n8n-nodes-base.if",
    "n8n-nodes-base.filter",
    "n8n-nodes-base.extractFromFile",
    "n8n-nodes-base.httpRequest",
    "n8n-nodes-base.set",
    "n8n-nodes-base.code",
    "n8n-nodes-base.switch",
    "n8n-nodes-base.merge",
    "n8n-nodes-base.scheduleTrigger",
)
"""The blocks n8n-mcp must give at our n8n's versions. In the spike, n8n-mcp 2.104.2 gave the first
three at versions n8n 2.42.6 doesn't have."""

type Json = dict[str, Any]


class KnowledgeUnavailable(Exception):
    """n8n-mcp could not answer, or answered with an error. The message is plain."""


class Knowledge(Protocol):
    def call(self, tool: str, arguments: Mapping[str, object]) -> str:
        """The text of one n8n-mcp tool's answer, or KnowledgeUnavailable."""
        ...

    def matches(self, catalogue: Catalogue) -> bool:
        """Whether n8n-mcp gives each block in PROBED at the versions in `catalogue`. The drafter
        is offered the knowledge tools only while it does."""
        ...


@dataclass(frozen=True)
class KnowledgeAt:
    """Where n8n-mcp answers, and the token it asks for."""

    url: str
    token: str = field(repr=False)


def knowledge_at(env: Mapping[str, str]) -> KnowledgeAt | None:
    """n8n-mcp's address and token, or None when DRAFTER_KNOWLEDGE_URL is unset, which keeps the
    drafter as it was. Raises ValueError for a setting that can't be used: both or neither, an
    https address or http to a service on the stack or this machine (as the eval container sees
    it, too), and a token of plain characters, since it goes in a header."""
    url = env.get(URL_SETTING, "").strip()
    token = env.get(TOKEN_SETTING, "").strip()
    if not (url or token):
        return None
    if not (url and token):
        missing = TOKEN_SETTING if url else URL_SETTING
        raise ValueError(f"{missing} must be set too. Set both knowledge settings, or neither.")
    address = urlsplit(url)
    host = address.hostname or ""
    nearby = "." not in host or host in ("127.0.0.1", "host.docker.internal")
    if not ((address.scheme == "https" and host) or (address.scheme == "http" and host and nearby)):
        raise ValueError(
            f"{URL_SETTING} must be an https address, or http to a service on the stack or "
            "this machine, because the token goes with each call"
        )
    if not all(33 <= ord(character) < 127 for character in token):
        raise ValueError(
            f"{TOKEN_SETTING} holds a space, a line break or a character that is not a plain "
            "letter, digit or symbol. Set it again."
        )
    return KnowledgeAt(url=url, token=token)


def differences(knowledge: Knowledge, catalogue: Catalogue) -> list[str]:
    """Each block in PROBED whose versions n8n-mcp gives otherwise than `catalogue`, in plain
    words. KnowledgeUnavailable when n8n-mcp can't answer."""
    found: list[str] = []
    for node_type in PROBED:
        groups = cast(list[Json], catalogue.block(node_type)["versions"])
        ours = {float(v) for group in groups for v in cast(list[float], group["versions"])}
        answer = knowledge.call("get_node", {"nodeType": node_type, "mode": "versions"})
        try:
            given = cast(list[Json], json.loads(answer)["versions"])
            theirs = {float(v["version"]) for v in given}
        except ValueError, KeyError, TypeError:
            theirs = set[float]()
        if theirs != ours:
            found.append(f"{node_type} at {_listed(theirs)}, where our n8n has {_listed(ours)}.")
    return found


def _listed(versions: set[float]) -> str:
    return ", ".join(f"{v:g}" for v in sorted(versions)) or "no version"


class _SessionGone(Exception):
    """n8n-mcp no longer knows the session."""


class _Refused(Exception):
    """n8n-mcp answered the call with a JSON-RPC error. The message is n8n-mcp's own."""


@dataclass(frozen=True)
class _Session:
    id: str
    version: str


class N8nMcp:
    """The `Knowledge` port on n8n-mcp's HTTP transport."""

    def __init__(self, at: KnowledgeAt, client: httpx.Client | None = None) -> None:
        self._url = at.url
        self._token = at.token
        self._client = client or OutsideClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)
        self._lock = threading.Lock()
        self._session: _Session | None = None
        self._ids = itertools.count(1)
        self._matched: dict[str, bool] = {}

    def call(self, tool: str, arguments: Mapping[str, object]) -> str:
        try:
            result = self._called({"name": tool, "arguments": dict(arguments)})
        except _Refused as refused:
            raise KnowledgeUnavailable(
                f"n8n-mcp's {tool} refused: {refused}"[:ERROR_WORDS]
            ) from None
        except httpx.TimeoutException as error:
            log.warning("n8n-mcp: %s timed out", tool)
            raise KnowledgeUnavailable("n8n-mcp did not answer in time.") from error
        except (httpx.HTTPError, _SessionGone) as error:
            log.warning("n8n-mcp: %s failed: %s", tool, type(error).__name__)
            raise KnowledgeUnavailable("n8n-mcp could not be reached.") from error
        except (ValueError, KeyError, TypeError) as error:
            log.warning("n8n-mcp: %s gave an answer it can't read: %s", tool, type(error).__name__)
            raise KnowledgeUnavailable("n8n-mcp gave an answer that can't be read.") from error
        text = "\n".join(_texts(result))
        if result.get("isError"):
            raise KnowledgeUnavailable(f"n8n-mcp's {tool} refused: {text}"[:ERROR_WORDS])
        return text

    def matches(self, catalogue: Catalogue) -> bool:
        """Asked once for each catalogue. When n8n-mcp can't answer, the tools stay off for this
        draft, and it is asked again for the next."""
        known = self._matched.get(catalogue.image)
        if known is not None:
            return known
        try:
            found = differences(self, catalogue)
        except KnowledgeUnavailable as unavailable:
            log.warning("n8n-mcp: the knowledge tools are off for this draft. %s", unavailable)
            return False
        if found:
            log.error(
                "n8n-mcp describes another n8n than %s, so the drafter's knowledge tools are "
                "off. It gives %s",
                catalogue.image,
                " ".join(found),
            )
        self._matched[catalogue.image] = not found
        return not found

    def _called(self, params: Json) -> Json:
        session = self._opened()
        try:
            return self._ask(session, "tools/call", params)
        except _SessionGone:
            return self._ask(self._opened(after=session), "tools/call", params)

    def _opened(self, after: _Session | None = None) -> _Session:
        """The session calls go in, opened on the first call, and again once n8n-mcp forgot
        `after`. Calls from drafts that run at once share it."""
        with self._lock:
            if self._session is None or self._session == after:
                # Cleared first, so an open that fails is tried again on the next call.
                self._session = None
                self._session = self._open()
            return self._session

    def _open(self) -> _Session:
        asked = next(self._ids)
        hello = {
            "jsonrpc": "2.0",
            "id": asked,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "ai-workflow-builder-drafter", "version": "1"},
            },
        }
        response = self._post(hello, None)
        found = response.headers.get(SESSION_HEADER, "")
        if not found:
            raise ValueError("no session")
        result = _result(response, asked)
        session = _Session(id=found, version=str(result.get("protocolVersion") or PROTOCOL_VERSION))
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
        return session

    def _ask(self, session: _Session, method: str, params: Mapping[str, object]) -> Json:
        asked = next(self._ids)
        message = {"jsonrpc": "2.0", "id": asked, "method": method, "params": params}
        return _result(self._post(message, session), asked)

    def _post(self, message: Mapping[str, object], session: _Session | None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": ACCEPTS}
        if session is not None:
            headers |= {SESSION_HEADER: session.id, "mcp-protocol-version": session.version}
        response = self._client.post(
            self._url, json=message, headers=headers, follow_redirects=False
        )
        if response.status_code == 404 and session is not None:
            raise _SessionGone
        if response.status_code >= 300:
            raise httpx.HTTPStatusError(
                f"n8n-mcp answered {response.status_code}",
                request=response.request,
                response=response,
            )
        return response


def _result(response: httpx.Response, asked: int) -> Json:
    """The result of the JSON-RPC answer with id `asked`, from a JSON body or an event stream."""
    kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    messages = _events(response.text) if kind == "text/event-stream" else iter([response.json()])
    for message in messages:
        if not isinstance(message, dict):
            continue
        answer = cast(Json, message)
        if answer.get("id") != asked:
            continue
        if "error" in answer:
            error = cast(Json, answer["error"])
            raise _Refused(str(error.get("message") or "an error"))
        return cast(Json, answer["result"])
    raise ValueError("no answer")


def _events(body: str) -> Iterator[object]:
    """Each message in a server-sent event stream. An event's data lines join with line breaks,
    and an event with no data, as a keep-alive, is skipped."""
    for event in re.split(r"\r?\n\r?\n", body):
        lines = [line[5:] for line in event.splitlines() if line.startswith("data:")]
        data = "\n".join(line[1:] if line.startswith(" ") else line for line in lines)
        if data.strip():
            yield json.loads(data)


def _texts(result: Json) -> Iterator[str]:
    for part in cast(list[object], result.get("content") or []):
        if isinstance(part, dict) and cast(Json, part).get("type") == "text":
            yield str(cast(Json, part).get("text", ""))
