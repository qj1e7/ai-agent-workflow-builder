"""A Teams flow's address, as the client that sends it reads it (ADR 0063, section 3, step 1).

The address is read once, with httpx, and that reading is what is checked, sealed and marked. It
must be one of Microsoft's two forms in full, on a host TEAMS_FLOW_HOSTS lists exactly, with a
`sig` in the query. The text is refused whole when it holds anything the client rewrites or
reads around: a `.` or `..` part, `//`, `%`, `\\`, `;`, `@`, a fragment or a space. So the flow
the text names is always the flow the client posts to (the Fable review, B3). The one `%` allowed
is Microsoft's own query part, `sp=%2Ftriggers%2Fmanual%2Frun`, exactly and at most once: every
real flow address carries it (ADR 0063, amended on 6 Dec 2026). The path stays fully strict.

A flow's mark is a one-way mark of its host, form and id. The id isn't the secret, the `sig` is,
so the mark tells flows apart and a new signature for the same flow is a renewal. A move between
the two forms is a different flow until a spike shows the id is the same.
"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Final, Literal

import httpx

type FlowForm = Literal["direct", "workflows"]

NO_HOSTS: Final = "Ask whoever runs the platform to name your Power Automate environment first."
NOT_A_FLOW: Final = "That isn’t your team’s Power Automate flow address."

_FORMS: Final[tuple[tuple[FlowForm, re.Pattern[str]], ...]] = (
    (
        "direct",
        re.compile(
            r"/powerautomate/automations/direct/workflows/(?P<id>[0-9A-Fa-f][0-9A-Fa-f-]*)"
            r"/triggers/manual/paths/invoke"
        ),
    ),
    (
        "workflows",
        re.compile(r"/workflows/(?P<id>[0-9A-Fa-f][0-9A-Fa-f-]*)/triggers/manual/paths/invoke"),
    ),
)
_REFUSED_TEXT: Final = re.compile(r"[%\\;@#\s\x00-\x1f\x7f]")
MICROSOFTS_SP: Final = "sp=%2Ftriggers%2Fmanual%2Frun"
"""The only text with `%` an address may hold: a whole query part, written exactly so."""


def _without_microsofts_sp(text: str) -> str | None:
    """The text with Microsoft's own `sp` part taken out of its query, for the `%` check. None
    when it is there more than once, so the check refuses it."""
    head, mark, query = text.partition("?")
    parts = query.split("&")
    if parts.count(MICROSOFTS_SP) > 1:
        return None
    return head + mark + "&".join(p for p in parts if p != MICROSOFTS_SP)


@dataclass(frozen=True)
class FlowMark:
    """Which flow an address names, and never the address: a one-way mark, and the last 4
    characters of the flow's id for people. `end` is None for a deploy's own address in no form,
    which only its whole address marks."""

    mark: str
    end: str | None


@dataclass(frozen=True)
class FlowAddress:
    url: str = field(repr=False)
    """As the client reads it. It holds the `sig`, so it is sealed and never shown or logged."""
    host: str
    form: FlowForm
    flow_id: str

    @property
    def mark(self) -> FlowMark:
        return FlowMark(_flow_mark(self.host, self.form, self.flow_id), self.flow_id[-4:])


@dataclass(frozen=True)
class NoHostsListed:
    words: str = NO_HOSTS


@dataclass(frozen=True)
class NotAFlow:
    words: str = NOT_A_FLOW


def _flow_mark(host: str, form: FlowForm, flow_id: str) -> str:
    digest = hashlib.sha256(f"{host}\0{form}\0{flow_id.lower()}".encode()).hexdigest()[:16]
    return f"flow:{digest}"


def _form_of(path: str) -> tuple[FlowForm, str] | None:
    for form, pattern in _FORMS:
        if (found := pattern.fullmatch(path)) is not None:
            return form, found["id"].lower()
    return None


def read_flow(given: str, hosts: frozenset[str]) -> FlowAddress | NoHostsListed | NotAFlow:
    """The address as the client reads it, when it is a flow of the team's own environment."""
    if not hosts:
        return NoHostsListed()
    text = given.strip()
    checked = _without_microsofts_sp(text)
    if not text.lower().startswith("https://") or checked is None or _REFUSED_TEXT.search(checked):
        return NotAFlow()
    rest = text[len("https://") :]
    authority, slash, after = rest.partition("/")
    raw_path, _, raw_query = after.partition("?")
    if not slash or "//" in rest or any(p in {".", ".."} for p in raw_path.split("/")):
        return NotAFlow()
    try:
        url = httpx.URL(text)
    except httpx.InvalidURL:
        return NotAFlow()
    host = url.host
    if (
        url.scheme != "https"
        or url.userinfo
        or url.port not in (None, 443)
        or host not in hosts
        or authority.lower() not in {host, f"{host}:443"}
        or url.path != f"/{raw_path}"
        or url.query.decode() != raw_query
        or not url.params.get("sig")
    ):
        return NotAFlow()
    named = _form_of(url.path)
    if named is None:
        return NotAFlow()
    form, flow_id = named
    return FlowAddress(str(url), host, form, flow_id)


def mark_of(address: str) -> FlowMark:
    """The mark of a deploy's own address, which no shape check judged (ADR 0063, section 7): its
    flow's, when it is in one of the two forms, else one of the whole address."""
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        url = None
    named = None if url is None else _form_of(url.path)
    if url is not None and named is not None:
        form, flow_id = named
        return FlowMark(_flow_mark(url.host, form, flow_id), flow_id[-4:])
    digest = hashlib.sha256(address.encode()).hexdigest()[:16]
    return FlowMark(f"address:{digest}", None)
