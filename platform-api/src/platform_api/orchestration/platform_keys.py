"""Which System key each of n8n's own blocks runs with (ADR 0045, ADR 0061 section 4, ENGINE-PLAN
E16, DG9).

The platform makes one key a system, with a fixed id, in its own n8n project, and never lends it
into a member's space. Each block for that system names that key, by the n8n credential type it
takes. A version that comes into the platform's n8n has every block's key put back by type
(`attach_keys`), whatever the sandbox or a member's editor kept or dropped, and every key named on
any other block taken off.

Pure.
"""

import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Final, cast

from platform_api.orchestration.node_classes import On
from platform_api.orchestration.signed_in_sites import site_by_us, site_set
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    CONFLUENCE_CLOUD,
    TEAMS_ACCOUNT,
    Form,
    SystemId,
    kept_from,
    sign_in_of,
)
from platform_api.settings import KeySystem


@dataclass(frozen=True)
class MadeKey:
    """A key the platform made in n8n."""

    kind: str
    """Its n8n credential type."""
    name: str
    """What n8n holds it under."""
    blocks: frozenset[str]
    """The n8n node types of its own system."""
    bound: bool
    """n8n holds it to its system's host, by its allowed domains, so a generic block such as HTTP
    Request can send it nowhere else (spike DG-S1, Q6)."""
    own_blocks_only: bool = False
    """It never goes on another system's block, nor on one such as HTTP Request, though it is
    bound. Many products share its type, and their blocks in n8n ignore the allowed domains
    (`Form.shared`, ADR 0078, section 2, point 3), or its token may carry more access than the
    platform asked for (`SignInForm.only_on`)."""
    site: str | None = None
    """The one site a sign-in's key is for, as Settings, Systems names it (ADR 0071, section 5)."""

    def goes_to(self, node_type: str) -> bool:
        """A key goes to a block outside its own system's only when it is bound (the Fable review
        of DG9, M3), and never when it is for its own blocks alone."""
        return node_type in self.blocks or (self.bound and not self.own_blocks_only)


def name_in_n8n(system: str) -> str:
    """A System key's one name in n8n, its system's. n8n writes it over any other name a block
    gives the key, and a version n8n didn't keep as it was sent never goes live."""
    found = CATALOGUE.get(cast(Any, system))
    return system if found is None else found.name


def made_key(system: str, kind: str, bound: bool, site: str | None = None) -> MadeKey:
    found = CATALOGUE.get(cast(Any, system))
    blocks = frozenset(() if found is None else found.blocks)
    shared = found is not None and isinstance(found.setup, Form) and found.setup.shared
    signs_in = None if found is None else sign_in_of(found)
    only_on = frozenset[str]() if signs_in is None else signs_in.only_on
    has_sites = signs_in is not None and signs_in.at is not None
    return MadeKey(
        kind,
        name_in_n8n(system),
        only_on or blocks,
        bound,
        own_blocks_only=shared or bool(only_on),
        site=site if has_sites else None,
    )


@dataclass(frozen=True)
class KeySpec:
    system: KeySystem
    id: str
    """The id the platform gives the key in n8n, the same each time it makes it."""
    on: On
    node_type: str
    name: str
    """What the safety checker's report calls it."""
    said: str
    """The system in a person's words."""
    picks: str
    """The block's parameter that picks which credential type it asks for."""
    picked: str
    """n8n's default for that parameter, when the block leaves it out."""
    by_kind: Mapping[str, str]
    """For each credential type the platform's key may be, the value that parameter takes."""


KEYS: Mapping[KeySystem, KeySpec] = {
    "jira": KeySpec(
        "jira",
        "wab-jira-read",
        "read",
        "n8n-nodes-base.jira",
        "The platform's Jira key, reads only",
        "Jira",
        "jiraVersion",
        "cloud",
        {"jiraSoftwareServerPatApi": "serverPat", "jiraSoftwareCloudApi": "cloud"},
    ),
    "github": KeySpec(
        "github",
        "wab-github-read",
        "read",
        "n8n-nodes-base.github",
        "The platform's GitHub key, reads only",
        "GitHub",
        "authentication",
        "accessToken",
        {"githubApi": "accessToken"},
    ),
    "slack": KeySpec(
        "slack",
        "wab-slack-send",
        "notice",
        "n8n-nodes-base.slack",
        "The platform's Slack key, posts only",
        "Slack",
        "authentication",
        "accessToken",
        {"slackApi": "accessToken"},
    ),
}
KEY_FOR_TYPE: Mapping[str, KeySpec] = {spec.node_type: spec for spec in KEYS.values()}


@dataclass(frozen=True)
class Picks:
    """Which of n8n's credential types a block may take, and the parameter that picks one."""

    parameter: str | None
    """None for a block with one way to sign in, as n8n's Postgres."""
    default: str | None
    """n8n's default for it, or None when that differs between the block's versions."""
    by_kind: Mapping[str, str]
    then: str | None = None
    """For a block n8n starts on another way to sign in (`Form.signs_in_by`), what a person does
    once it has the key. It runs only with the key, so it is asked for one whatever it does."""


_BY_FORM: Final[Mapping[str, Picks]] = {
    block: Picks(by.parameter, None, {system.setup.kind: by.value}, by.then)
    for system in CATALOGUE.values()
    if isinstance(system.setup, Form) and (by := system.setup.signs_in_by) is not None
    for block in system.blocks
}


_AUTHENTICATION: Final[Mapping[SystemId, tuple[str, str | None]]] = {
    "gitlab": ("accessToken", "accessToken"),
    "servicenow": ("basicAuth", "oAuth2"),
    "zendesk": ("apiToken", "apiToken"),
    "notion": ("apiKey", "apiKey"),
    "airtable": ("airtableTokenApi", None),
    "pagerduty": ("apiToken", "apiToken"),
    "hubspot": ("appToken", "apiKey"),
    "linear": ("apiToken", "apiToken"),
    "asana": ("accessToken", "accessToken"),
    "trello": ("apiKey", "apiKey"),
    "sentry": ("accessTokenServer", "accessToken"),
}
"""For each system whose key an Admin adds, what its block's `authentication` holds to take that
key, then n8n's default, as n8n 2.42.6 describes the block. Without it a step got no key, since a
drafter's plan has no place to name one, and then failed in its run."""
_BY_SYSTEM: Final[Mapping[str, Picks]] = {
    block: Picks("authentication", _AUTHENTICATION[id_][1], {form.kind: _AUTHENTICATION[id_][0]})
    if id_ in _AUTHENTICATION
    else Picks(None, None, {form.kind: ""})
    for id_, system in CATALOGUE.items()
    if isinstance(form := system.setup, Form)
    for block in system.blocks
}


_BY_SIGN_IN: Final[Mapping[str, Picks]] = {
    **dict.fromkeys(
        ("n8n-nodes-base.confluence", "n8n-nodes-base.confluenceTool"),
        Picks("authentication", None, {CONFLUENCE_CLOUD.kind: "cloudOAuth2"}),
    ),
    **dict.fromkeys(
        sorted(TEAMS_ACCOUNT.only_on),
        Picks("authentication", TEAMS_ACCOUNT.kind, {TEAMS_ACCOUNT.kind: TEAMS_ACCOUNT.kind}),
    ),
}
"""n8n's own blocks that use the key a sign-in lends their system (ADR 0071)."""


_JIRA_TOO: Final = frozenset({"n8n-nodes-base.jiraTool", "n8n-nodes-base.jiraTrigger"})
"""n8n's other Jira blocks, which take the same two keys (ADR 0079, section 3). Only `attach_keys`
reads it: what the safety checker asks of these blocks is as it was."""


def picks_of(node_type: str) -> Picks | None:
    spec = KEY_FOR_TYPE.get(node_type)
    if spec is not None:
        return Picks(spec.picks, spec.picked, spec.by_kind)
    return _BY_FORM.get(node_type) or _BY_SIGN_IN.get(node_type) or _BY_SYSTEM.get(node_type)


def signs_in_another_way(node: Mapping[str, Any]) -> str | None:
    """What a person does once the platform's key is on this block, when it is set to another way
    of signing in, as Google Sheets to a person's own Google account. None when it isn't, or when
    n8n starts the block on the platform's way."""
    for system in CATALOGUE.values():
        by = system.setup.signs_in_by if isinstance(system.setup, Form) else None
        if by is None or node.get("type") not in system.blocks:
            continue
        parameters = cast(Mapping[str, Any], node.get("parameters") or {})
        set_to = parameters.get(by.parameter)
        starts_so = set_to is None and float(node.get("typeVersion") or 1) < by.since
        return None if set_to == by.value or starts_so else by.then
    return None


NO_KEY: frozenset[str] = frozenset({"n8n-nodes-base.hackerNews", "n8n-nodes-base.rssFeedRead"})
"""n8n's own blocks for a system that reach it with no key at all, as a public API or feed takes
none. The platform makes none for them, and they name none (ADR 0059)."""


def systems_keyed(document: Mapping[str, Any]) -> list[str]:
    """Each system one of the document's blocks goes to with the platform's key, by the name the
    workflow report gives it, whatever the report can say of what the block does. The key a block
    names says which, and so does the block itself for a system whose key n8n may never get."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    kinds = {k for node in nodes for k in cast(Mapping[str, Any], node.get("credentials") or {})}
    said = {kind: spec.said for spec in KEYS.values() for kind in spec.by_kind}
    for system in CATALOGUE.values():
        if isinstance(system.setup, Form):
            said[system.setup.kind] = system.said
        if (signs_in := sign_in_of(system)) is not None:
            said[signs_in.kind] = system.said
    by_key = {said[kind] for kind in kinds if kind in said}
    by_block = {kept_from(str(n.get("type", ""))) for n in nodes if not n.get("disabled")}
    return sorted(by_key | {name for name in by_block if name is not None})


def attach_keys(document: Mapping[str, Any], made: Mapping[str, MadeKey]) -> dict[str, Any]:
    """The document with each block for a system naming the System key of a credential type it
    takes, and every other key taken off. `made` is each key the platform made, by id. A block
    takes the types `picks_of` names, or else the types it names itself, as the sandbox's mock
    keys leave them, and a key goes to a block outside its own system's only when it is bound to
    its host and no other product shares its type. A block with no such key names none, so it
    cannot run. Since ADR 0061 a key may write, so a block gets its key whatever it is set to do,
    and the checker says what it does."""
    by_kind = {key.kind: (key_id, key) for key_id, key in made.items()}
    attached: dict[str, Any] = deepcopy(dict(document))
    for node in cast(list[dict[str, Any]], attached.get("nodes") or []):
        node_type = str(node.get("type"))
        picks = picks_of(KEYS["jira"].node_type if node_type in _JIRA_TOO else node_type)
        named = cast(Mapping[str, Any], node.get("credentials") or {})
        takes = list(picks.by_kind) if picks is not None else list(named)
        kind = next((k for k in takes if k in by_kind and by_kind[k][1].goes_to(node_type)), None)
        if kind is None:
            node.pop("credentials", None)
            continue
        key_id, key = by_kind[kind]
        node["credentials"] = {kind: {"id": key_id, "name": key.name}}
        if picks is None or picks.parameter is None:
            continue
        # Safe to change without a finding: it picks only which credential type the block asks
        # for, such as Jira Cloud or Data Center, or a Google service account. What the block
        # does, its resource and operation, stays as it is.
        parameters = node.setdefault("parameters", {})
        if parameters.get(picks.parameter, picks.default) != picks.by_kind[kind]:
            parameters[picks.parameter] = picks.by_kind[kind]
        if key.site is not None and site_set(parameters) is None:
            # n8n takes a block with no Site to the one site its key reaches, and stops when there
            # are more. Written out, it is the site on the card (`signed_in_sites`).
            parameters["site"] = site_by_us(key.site)
    return attached


_PLATFORM_S_ID: Final = re.compile(
    "|".join([*(re.escape(spec.id) for spec in KEYS.values()), r"wab-s-[0-9a-f]{10}"])
)
"""The id of a key the platform made: a fixed one above, or one `n8n_credentials.key_id` gives."""
_NAMED_BEFORE: Final[Mapping[tuple[str, str], KeySystem]] = {
    ("slackApi", "The platform's Slack key, posts only"): "slack",
    ("githubApi", "The platform's GitHub key, reads only"): "github",
    ("jiraSoftwareCloudApi", "The platform's Jira key, reads only"): "jira",
    ("jiraSoftwareServerPatApi", "The platform's Jira key, reads only"): "jira",
    ("jiraSoftwareServerPatApi", "jiraSoftwareServerPatApi"): "jira",
}
"""Each name a version stored before 16 Dec 2026 (#551) may give the platform's key for a system,
by the key's n8n credential type. Every other key had its one name already."""


def named_as_n8n_holds_them(document: Mapping[str, Any]) -> dict[str, Any]:
    """The document with each of the platform's own keys it names as before #551 under the name n8n
    holds it by now, which n8n writes over the old one on every save. A name is only what n8n's
    editor shows: n8n finds a key by its id and type, which never change here, and nor does
    anything else."""
    nodes = document.get("nodes")
    if not isinstance(nodes, list):
        return dict(document)
    return {**document, "nodes": [_keys_named_now(node) for node in cast(list[object], nodes)]}


def _keys_named_now(node: object) -> object:
    if not isinstance(node, dict):
        return node
    block = cast(dict[str, Any], node)
    keys = block.get("credentials")
    if not isinstance(keys, dict):
        return block
    named = cast(dict[str, Any], keys)
    return {**block, "credentials": {kind: _named_now(kind, key) for kind, key in named.items()}}


def _named_now(kind: str, key: object) -> object:
    if not isinstance(key, dict):
        return key
    given = cast(dict[str, Any], key)
    system = _NAMED_BEFORE.get((kind, str(given.get("name"))))
    if system is None or _PLATFORM_S_ID.fullmatch(str(given.get("id"))) is None:
        return given
    return {**given, "name": name_in_n8n(system)}
