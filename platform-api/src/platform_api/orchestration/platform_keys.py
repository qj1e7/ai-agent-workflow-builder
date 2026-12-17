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
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    CONFLUENCE_CLOUD,
    Form,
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

    def goes_to(self, node_type: str) -> bool:
        """A key goes to a block outside its own system's only when it is bound (the Fable review
        of DG9, M3)."""
        return node_type in self.blocks or self.bound


def name_in_n8n(system: str) -> str:
    """A System key's one name in n8n, its system's. n8n writes it over any other name a block
    gives the key, and a version n8n didn't keep as it was sent never goes live."""
    found = CATALOGUE.get(cast(Any, system))
    return system if found is None else found.name


def made_key(system: str, kind: str, bound: bool) -> MadeKey:
    found = CATALOGUE.get(cast(Any, system))
    blocks = frozenset(() if found is None else found.blocks)
    return MadeKey(kind, name_in_n8n(system), blocks, bound)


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
NO_KEY: frozenset[str] = frozenset({"n8n-nodes-base.hackerNews", "n8n-nodes-base.rssFeedRead"})
"""n8n's own blocks for a system that reach it with no key at all, as a public API or feed takes
none. The platform makes none for them, and they name none (ADR 0059)."""


@dataclass(frozen=True)
class SignInPick:
    """How one of n8n's blocks is set to use the key a sign-in lends its system (ADR 0071)."""

    kind: str
    picks: str
    picked: str


SIGN_IN_FOR_TYPE: Mapping[str, SignInPick] = dict.fromkeys(
    ("n8n-nodes-base.confluence", "n8n-nodes-base.confluenceTool"),
    SignInPick(CONFLUENCE_CLOUD.kind, "authentication", "cloudOAuth2"),
)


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
    takes the types its KeySpec names, or else the types it names itself, as the sandbox's mock
    keys leave them, and a key goes to a block outside its own system's only when it is bound to
    its host. A block with no such key names none, so it cannot run. Since ADR 0061 a key may
    write, so a block gets its key whatever it is set to do, and the checker says what it does."""
    by_kind = {key.kind: (key_id, key) for key_id, key in made.items()}
    attached: dict[str, Any] = deepcopy(dict(document))
    for node in cast(list[dict[str, Any]], attached.get("nodes") or []):
        node_type = str(node.get("type"))
        spec = KEY_FOR_TYPE.get(node_type)
        named = cast(Mapping[str, Any], node.get("credentials") or {})
        lent = SIGN_IN_FOR_TYPE.get(node_type)
        takes = (
            list(spec.by_kind)
            if spec is not None
            else [lent.kind]
            if lent is not None
            else list(named)
        )
        kind = next((k for k in takes if k in by_kind and by_kind[k][1].goes_to(node_type)), None)
        if kind is None:
            node.pop("credentials", None)
            continue
        key_id, key = by_kind[kind]
        node["credentials"] = {kind: {"id": key_id, "name": key.name}}
        parameters = node.setdefault("parameters", {})
        if lent is not None:
            parameters[lent.picks] = lent.picked
        if spec is None:
            continue
        # Safe to change without a finding: it picks only which credential type the block asks
        # for, such as Jira Cloud or Data Center. What the block does, its resource and
        # operation, stays as it is.
        if parameters.get(spec.picks, spec.picked) != spec.by_kind[kind]:
            parameters[spec.picks] = spec.by_kind[kind]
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
