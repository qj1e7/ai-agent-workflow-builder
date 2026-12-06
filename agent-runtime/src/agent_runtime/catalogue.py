"""The catalogue of n8n's blocks (ADR 0051, section 8), read for the workflow drafter's tools.
`find_blocks` searches it, and `describe_block` returns only the parameters n8n shows for one
resource and operation of a block, so that a large block such as Jira is never sent whole. Plain
code, with no model.

scripts/n8n-catalogue.sh writes the catalogue, contracts/n8n/catalogue.json, from the pinned n8n
image. Each version of a block holds n8n's own parameters, each with the `displayOptions` that say
when n8n's editor shows it, what our class file says of each operation, and n8n's inputs and
outputs, which `connections` reads as the block's exits and inputs. A second file the same folder
holds, contracts/n8n/examples.json (ADR 0057, scripts/n8n-enrich.sh), adds real configurations
from popular n8n.io templates; `describe_block` shows them as examples, and a file that is missing
or unreadable costs the drafter its examples and nothing else.

The agent-runtime image carries the file at `IN_THE_IMAGE`.

    python -m agent_runtime.catalogue [path]

prints the image the catalogue was made from, or why it can't be used.
"""

import json
import re
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from agent_runtime import connections
from agent_runtime.connections import Inputs, Link

type Json = dict[str, Any]

IN_THE_IMAGE: Final = Path("/app/contracts/n8n/catalogue.json")
PINNED: Final = re.compile(r"[^\s@:]+(?:/[^\s@:]+)*:[^\s@:]+@sha256:[0-9a-f]{64}")
"""An image named by its tag and its digest, as the catalogue's stamp must be."""
OURS: Final = "CUSTOM."
"""How n8n names the types of our node pack."""
MOST_EXAMPLES: Final = 2
"""How many of the file's real configurations `describe_block` shows. It keeps three at most."""
DOCS_SHOWN: Final = 400
"""The most of n8n's docs excerpt one answer may carry, in characters."""
CUSTOM_API_CALL: Final = "__CUSTOM_API_CALL__"
"""The resource and operation n8n adds to a block with a key, which sends any request with it."""
_CLASS_KEYS: Final = ("class", "tag", "says")
_MARKS: Final = ("key", "held", "hidden", "tool_of")
_STOP_WORDS: Final = frozenset(
    {
        *("a", "an", "and", "any", "are", "as", "at", "be", "by", "do", "does", "each"),
        *("every", "for", "from", "get", "i", "if", "in", "into", "is", "it", "its", "me"),
        *("my", "new", "of", "on", "or", "our", "please", "some", "that", "the", "then"),
        *("them", "this", "to", "up", "us", "we", "when", "with"),
    }
)
"""Words too common in a request to tell one block from another."""
_WEIGHTS: Final = {"name": 3, "type": 3, "aliases": 2, "operations": 2, "description": 1}
LEANS_TO_WRITE: Final = frozenset({f"{OURS}wabProposeChange", f"{OURS}wabMakeApprovedChanges"})
"""Our blocks that make a change after a yes. Their only change is to create a ticket, so they
rank below our other blocks, such as Read, unless the words say to create one (`CREATE`)."""
PROPOSES: Final = f"{OURS}wabProposeChange"
"""The block of ours that creates a ticket. Only it ranks first, and is found if it matches at
all, when the words say to create one."""
_TICKET: Final = r"(?:(?:jira\s+)?(?:ticket|issue|bug)s?|jira\s+tasks?)\b"
_HOW_MANY: Final = r"(?:a\s+new|an|a|one|two|new)\s+"
_ONE: Final = r"(?:a\s+new|an|a|one|two)\s+"
CREATE: Final = re.compile(
    r"\b(?:(?:creat(?:e|es|ing)|rais(?:e|es|ing)|mak(?:e|es|ing)|"
    rf"submit(?:s|ting)?|propos(?:e|es|ing))\s+(?:{_HOW_MANY})?|"
    rf"(?:add(?:s|ing)?|open(?:s|ing)?|log(?:s|ging)?|fil(?:e|es|ing))\s+{_ONE}){_TICKET}",
    re.IGNORECASE,
)
"""A create verb acting on a ticket, an allow-list: the verb, then a, an, one, two, a new or new,
then jira, each if it is there, then ticket, issue or bug, or a Jira task. Add, open, log and file
mean other things as often, so they need a, an, one, two or a new: "open jira tickets", "check
log issues" and "add new issues to the summary" read. A noun such as "the jira ticket log", a
ticket that is new, a bare task, and a summary created from tickets aren't, and nor is any other
word that leans toward a change, such as update or close, which Propose a change can't do."""
_UNKNOWN: Final = object()


class NotInCatalogue(ValueError):
    """The catalogue has no such block, version, resource or operation. The words say what it has
    instead, so that the drafter can choose again."""


class CatalogueUnusable(Exception):
    """The catalogue file is missing, can't be read, or doesn't name the n8n image it was made
    from by its digest. Drafting stops until it is fixed."""


def load(path: Path) -> Catalogue:
    """The catalogue at `path`, or `CatalogueUnusable` with words an operator can act on."""
    try:
        read: object = json.loads(path.read_bytes())
    except FileNotFoundError:
        raise CatalogueUnusable(
            f"The n8n block catalogue is missing at {path}. The agent-runtime image must carry "
            "contracts/n8n/catalogue.json."
        ) from None
    except (OSError, ValueError) as error:
        raise CatalogueUnusable(
            f"The n8n block catalogue at {path} can't be read ({type(error).__name__})."
        ) from None
    raw = cast(Json, read) if isinstance(read, dict) else {}
    image = raw.get("image")
    if not isinstance(image, str) or PINNED.fullmatch(image) is None:
        raise CatalogueUnusable(
            f"The n8n block catalogue at {path} doesn't name the n8n image it was made from by "
            "its digest, so nobody can tell which n8n it describes. Run scripts/n8n-catalogue.sh."
        )
    if not isinstance(raw.get("blocks"), dict):
        raise CatalogueUnusable(f"The n8n block catalogue at {path} holds no blocks.")
    return Catalogue(cast(Mapping[str, Any], raw), _next_to(path))


def _next_to(path: Path) -> Mapping[str, Any]:
    """The real configurations in the examples file beside the catalogue (ADR 0057). A file that
    is missing or can't be read costs the drafter its examples and nothing else: the catalogue
    alone still decides what the platform can do."""
    try:
        read: object = json.loads(path.with_name("examples.json").read_bytes())
    except OSError, ValueError:
        return {}
    raw = cast("dict[str, object]", read) if isinstance(read, dict) else {}
    blocks = raw.get("blocks")
    return cast("Mapping[str, Any]", blocks) if isinstance(blocks, dict) else {}


def is_expression(value: object) -> bool:
    """Whether n8n reads the value as an expression, as it reads any text that starts with =."""
    return isinstance(value, str) and value.startswith("=")


def _shown_examples(entry: object, fits: Callable[[Mapping[str, object]], bool]) -> Json:
    """One type's examples that fit what was asked, cut tighter than the file itself: what
    `describe_block` sends shares the drafter's one tool result with the block's whole parameter
    list (ADR 0057). An entry or a configuration of the wrong shape is passed over, never raised,
    because the examples file costs the drafter at most its examples."""
    if not isinstance(entry, Mapping):
        return {}
    body = cast("Mapping[str, object]", entry)
    shown: Json = {}
    configs = body.get("configs")
    if isinstance(configs, list):
        kept: list[object] = []
        for config in cast("list[object]", configs):
            if not isinstance(config, Mapping):
                continue
            one = cast("Mapping[str, object]", config)
            parameters = one.get("parameters")
            if isinstance(parameters, Mapping) and fits(cast("Mapping[str, object]", parameters)):
                kept.append(one)
        if kept:
            shown["configs"] = kept[:MOST_EXAMPLES]
    docs = body.get("docs")
    if isinstance(docs, str) and docs:
        shown["docs"] = docs[:DOCS_SHOWN]
    return shown


@dataclass(frozen=True)
class _Indexed:
    type: str
    rank: tuple[int, bool]
    """Our own blocks first, then the blocks the class file lets run, then the rest, then the
    tools n8n makes of blocks for an AI agent. Within each, the blocks n8n hides come last."""
    words: Mapping[str, int]
    """Each word's stem, with the weight of the most telling place it appears."""


class Catalogue:
    def __init__(self, raw: Mapping[str, Any], examples: Mapping[str, Any] | None = None) -> None:
        self.image = str(raw["image"])
        """The n8n image the catalogue was made from, with its digest."""
        self._blocks = cast(Mapping[str, Json], raw["blocks"])
        self._examples = examples or {}
        """Real configurations by type, from the file beside the catalogue (ADR 0057)."""
        self._index = [self._indexed(name) for name in sorted(self._blocks)]

    @classmethod
    def read(cls, path: Path) -> Catalogue:
        return cls(cast(Mapping[str, Any], json.loads(path.read_bytes())), _next_to(path))

    def find_blocks(self, words: str, limit: int = 8) -> list[Json]:
        """The blocks whose name, description or operations match the words at least half as well
        as the best match does: our own blocks and the ones the class file lets run first, then
        the best matches. Our own blocks have no operations in n8n's sense, so the choices they
        list count as theirs: the sources Read reads and the changes Propose a change proposes.
        When the words say to create a ticket, Propose a change is found if it matches at all.
        Each block comes with its operations or choices that match, so the drafter can describe
        one next."""
        asked = _stems(words)
        creates = CREATE.search(words) is not None
        scored = [(sum(e.words.get(stem, 0) for stem in asked), e) for e in self._index]
        best = max((score for score, _ in scored), default=0)
        found = sorted(
            (entry.rank, _leaning(entry.type, creates), -score, entry.type)
            for score, entry in scored
            if score and (score * 2 >= best or (creates and entry.type == PROPOSES))
        )
        return [self._summary(name, asked) for *_, name in found[:limit]]

    def describe_block(
        self,
        node_type: str,
        version: float | None = None,
        resource: str | None = None,
        operation: str | None = None,
    ) -> Json:
        """One version of a block, with only the parameters n8n shows for this resource and
        operation, by n8n's `displayOptions`. A condition on any other parameter stays on the
        parameter, so the drafter sees when it applies. Without a resource or operation that the
        block needs, it returns the choices instead, with no parameters. With no version, it is
        the version n8n gives a new block. Either way it gives the block's exits and inputs, as a
        wire names them, or how its parameters set them."""
        block = self._block(node_type)
        chosen = block["default_version"] if version is None else version
        group = self._version(node_type, chosen)
        described: Json = {"type": node_type, "version": chosen, "name": block["name"]}
        described |= {mark: block[mark] for mark in _MARKS if mark in block}
        described |= connections.described(group)
        operations = cast(list[Json], group.get("operations") or [])
        resources = [str(r["value"]) for r in cast(list[Json], group.get("resources") or [])]
        offered = [o for o in operations if o.get("resource") == resource]
        if (resources and resource is None) or (offered and operation is None):
            return described | {
                "resources": group.get("resources") or [],
                "operations": offered if resource is not None else operations,
                "choose": "Describe it again with a resource and an operation from these.",
            }
        if resource is not None and resource not in resources:
            raise NotInCatalogue(
                f"{block['name']} version {chosen:g} has no resource {resource!r}. "
                + (f"It has {', '.join(resources)}." if resources else "It picks no resource.")
            )
        picked = next((o for o in offered if o["value"] == operation), None)
        if operation is not None and picked is None:
            values = [str(o["value"]) for o in offered]
            raise NotInCatalogue(
                f"{block['name']} version {chosen:g} has no operation {operation!r}"
                + (f" for {resource}" if resource else "")
                + (f". It has {', '.join(values)}." if values else ". It picks no operation.")
            )
        # n8n shows some of a block's parameters only in the AI agent's tool it makes of it.
        known: dict[str, object] = {"@version": chosen, "@tool": "tool_of" in block}
        if resource is not None:
            known["resource"] = resource
        if operation is not None:
            known["operation"] = operation
        for key in ("class", "tag", "says", "class_by"):
            if key in group:
                described[key] = group[key]
        if picked is not None:
            described["operation"] = operation
            described |= {key: picked[key] for key in ("action", *_CLASS_KEYS) if key in picked}
        if resource is not None:
            described["resource"] = resource
        parameters = cast(list[Json], group["parameters"])
        answer = described | {"parameters": _shown(parameters, known, top=True, skip=known)}
        if shown := self._examples_for(node_type, group, chosen, picked):
            answer["examples"] = shown
        return answer

    def _examples_for(
        self, node_type: str, group: Json, version: float, picked: Json | None
    ) -> Json:
        """The examples file's configurations for the resource and operation described, and none
        when the class file turns that operation or the whole block off: an example never shows
        the drafter a shape the platform won't run (ADR 0057). A configuration that names no
        resource or operation has n8n's defaults for them, as n8n's editor would."""
        if group.get("class") == "off" or (picked or {}).get("class") == "off":
            return {}
        parameters = cast(list[Json], group.get("parameters") or [])
        asked = (picked.get("resource"), picked.get("value")) if picked is not None else None

        def default(name: str, known: Mapping[str, object]) -> object:
            return next(
                (
                    p.get("default")
                    for p in parameters
                    if p.get("name") == name
                    and _left(cast(Mapping[str, Any], p.get("displayOptions") or {}), known, True)
                    is not None
                ),
                None,
            )

        def fits(config: Mapping[str, object]) -> bool:
            if asked is None:
                return True
            known: dict[str, object] = {"@version": version}
            resource = config.get("resource", default("resource", known))
            if resource is not None:
                known["resource"] = resource
            operation = config.get("operation", default("operation", known))
            return (resource, operation) == asked

        return _shown_examples(self._examples.get(node_type), fits)

    def block(self, node_type: str) -> Json:
        """The block as the catalogue holds it: its name, its default version, and what the
        platform marks on it (`key`, `held`, `hidden`, `tool_of`)."""
        return self._block(node_type)

    def settled(
        self, node_type: str, version: float, values: Mapping[str, object]
    ) -> dict[str, object]:
        """The block's top-level parameter values as n8n settles them: the given ones, and each
        other one n8n shows at its default, in n8n's order. An expression's value is unknown, so
        it is left out, and so is `@version` and `@tool`, which the conditions read."""
        block = self._block(node_type)
        group = self._version(node_type, version)
        known: dict[str, object] = {"@version": version, "@tool": "tool_of" in block}
        known |= {name: value for name, value in values.items() if not is_expression(value)}
        for parameter in cast(list[Json], group["parameters"]):
            name = str(parameter.get("name"))
            if name in known or name in values or "default" not in parameter:
                continue
            # Only a parameter n8n surely shows has its default. One it may show stays unknown.
            if (
                _left(cast(Mapping[str, Any], parameter.get("displayOptions") or {}), known, True)
                == {}
            ):
                known[name] = parameter["default"]
        return known

    def exits(
        self, node_type: str, version: float, values: Mapping[str, object]
    ) -> tuple[Link, ...]:
        """The block's exits, in n8n's order of its outputs, for these parameter values."""
        settled = self.settled(node_type, version, values)
        return connections.exits(self._version(node_type, version), version, settled)

    def inputs(self, node_type: str, version: float, values: Mapping[str, object]) -> Inputs:
        """The block's inputs, in n8n's order, for these parameter values."""
        settled = self.settled(node_type, version, values)
        return connections.inputs(self._version(node_type, version), version, settled)

    def shown(self, node_type: str, version: float, values: Mapping[str, object]) -> list[Json]:
        """Every parameter of the version that n8n shows when the block's parameters have these
        values, the rest at their defaults, each with what is left of the conditions an
        expression's value keeps open. Unlike `describe_block`, the resource and operation stay
        in, so that their values can be checked."""
        known = self.settled(node_type, version, values)
        parameters = cast(list[Json], self._version(node_type, version)["parameters"])
        return _shown(parameters, known, top=True, skip=())

    def _block(self, node_type: str) -> Json:
        block = self._blocks.get(node_type)
        if block is None:
            raise NotInCatalogue(f"n8n has no block {node_type!r}. Find one with find_blocks.")
        return block

    def _version(self, node_type: str, version: float) -> Json:
        """The block's version that holds this one, with only the resources and operations this
        version offers, and with what a tool n8n made has from its block."""
        block = self._block(node_type)
        groups = cast(list[Json], block["versions"])
        group = next((g for g in groups if version in g["versions"]), None)
        if group is None:
            listed = ", ".join(f"{v:g}" for g in groups for v in g["versions"])
            raise NotInCatalogue(f"{block['name']} has no version {version:g}. It has {listed}.")
        if "tool_parameters" not in group:
            return group | {
                "resources": _offered_in(group.get("resources"), version),
                "operations": _offered_in(group.get("operations"), version),
            }
        base = self._version(str(block["tool_of"]), version)
        return {
            **{key: value for key, value in group.items() if key != "tool_parameters"},
            "resources": base["resources"],
            "operations": [
                {key: value for key, value in o.items() if key not in _CLASS_KEYS}
                for o in cast(list[Json], base["operations"])
            ],
            "parameters": [*group["tool_parameters"], *base["parameters"]],
        }

    def _indexed(self, name: str) -> _Indexed:
        block = self._blocks[name]
        group = self._version(name, block["default_version"])
        operations = cast(list[Json], group.get("operations") or [])
        resources = cast(list[Json], group.get("resources") or [])
        places = {
            "name": str(block["name"]),
            "type": _spaced(name.rpartition(".")[2]),
            "aliases": " ".join(cast(list[str], block.get("aliases") or [])),
            "operations": " ".join(
                str(item.get(key) or "")
                for item in (*_specific(operations), *_specific(resources), *_choices(name, group))
                for key in ("name", "action")
            ),
            "description": str(block.get("description") or ""),
        }
        words: dict[str, int] = {}
        for place, text in places.items():
            for stem in _stems(text):
                words[stem] = max(words.get(stem, 0), _WEIGHTS[place])
        if name.startswith(OURS):
            tier = 0
        elif "tool_of" in block:
            tier = 3
        else:
            classes = [group.get("class"), *(o.get("class") for o in operations)]
            tier = 1 if any(c not in (None, "off") for c in classes) else 2
        return _Indexed(name, (tier, bool(block.get("hidden"))), words)

    def _summary(self, name: str, asked: Sequence[str]) -> Json:
        block = self._blocks[name]
        group = self._version(name, block["default_version"])
        summary: Json = {
            "type": name,
            "name": block["name"],
            "description": block["description"],
            "default_version": block["default_version"],
        }
        summary |= {mark: block[mark] for mark in _MARKS if mark in block}
        if "class" in group:
            summary["class"] = group["class"]
        ranked: list[tuple[int, bool, int, Json]] = []
        for at, operation in enumerate(_specific(cast(list[Json], group.get("operations") or []))):
            said = f"{operation.get('resource', '')} {operation['name']} {operation.get('action')}"
            if matched := len(set(_stems(said)) & set(asked)):
                off = operation.get("class") == "off"
                ranked.append((-matched, off, at, operation))
        if ranked:
            summary["operations"] = [
                {key: o[key] for key in ("resource", "value", "name", "class") if key in o}
                for *_, o in sorted(ranked, key=lambda r: r[:3])[:6]
            ]
        if chosen := [c for c in _choices(name, group) if set(_stems(c["name"])) & set(asked)]:
            summary["choices"] = chosen[:6]
        return summary


def _offered_in(items: object, version: float) -> list[Json]:
    """The resources or operations a version offers. The catalogue names the versions of one that
    only some of a block's versions offer."""
    return [
        {key: value for key, value in item.items() if key != "versions"}
        for item in cast(list[Json], items or [])
        if version in item.get("versions", [version])
    ]


def _leaning(name: str, creates: bool) -> int:
    """Within a rank, Propose a change comes first when the words say to create a ticket. Without
    such words, ours that make a change come last, whatever their score: "create a summary of
    jira tickets" finds Read first. With them, Make the approved changes ranks by its score."""
    if name == PROPOSES and creates:
        return 0
    if name in LEANS_TO_WRITE and not creates:
        return 2
    return 1


def _choices(name: str, group: Json) -> list[Json]:
    """The choices one of our own blocks lists for its top-level parameters, each with the
    parameter it is for. n8n's blocks are found by their operations instead."""
    if not name.startswith(OURS):
        return []
    return [
        {"parameter": parameter["name"], "value": choice["value"], "name": str(choice["name"])}
        for parameter in cast(list[Json], group.get("parameters") or [])
        if parameter.get("type") in ("options", "multiOptions")
        for choice in cast(list[Json], parameter.get("options") or [])
    ]


def _specific(items: Sequence[Json]) -> list[Json]:
    """Leaves out the Custom API Call n8n adds to every block with a key, which would match any
    request that names an API."""
    return [item for item in items if item.get("value") != CUSTOM_API_CALL]


def _stems(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(word) for word in words if word not in _STOP_WORDS]


def _stem(word: str) -> str:
    """Enough of English plurals that "issues" finds Issue and "posts" finds Post."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _spaced(text: str) -> str:
    """A type's camelCase name split into words, as in googleSheets."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)


def _shown(
    parameters: Sequence[Json], known: Mapping[str, object], top: bool, skip: Collection[str]
) -> list[Json]:
    """The parameters n8n shows when the known parameters have these values, each with what is
    left of its conditions, without the top-level ones named in `skip`."""
    shown: list[Json] = []
    for parameter in parameters:
        if top and parameter.get("name") in skip:
            continue
        options = cast(Mapping[str, Any] | None, parameter.get("displayOptions"))
        left = _left(options or {}, known, top)
        if left is None:
            continue
        kept = {key: value for key, value in parameter.items() if key != "displayOptions"}
        if left:
            kept["displayOptions"] = left
        match parameter.get("type"):
            case "collection":
                kept["options"] = _shown(
                    cast(list[Json], parameter.get("options") or []), known, False, ()
                )
            case "fixedCollection":
                kept["options"] = [
                    {
                        **group,
                        "values": _shown(
                            cast(list[Json], group.get("values") or []), known, False, ()
                        ),
                    }
                    for group in cast(list[Json], parameter.get("options") or [])
                ]
            case _:
                pass
        shown.append(kept)
    return shown


def _left(options: Mapping[str, Any], known: Mapping[str, object], top: bool) -> Json | None:
    """What is left of n8n's `displayOptions` once the known values are in, or None when n8n
    hides the parameter. As n8n does, every `show` rule must match, and any `hide` rule hides."""
    left: Json = {}
    for kind in ("show", "hide"):
        rules = cast(Mapping[str, list[object]], options.get(kind) or {})
        unsettled: Json = {}
        for key, conditions in rules.items():
            value = _value(key, known, top)
            matched = None if value is _UNKNOWN else _any(conditions, value)
            if matched is None:
                unsettled[key] = conditions
            elif matched != (kind == "show"):
                return None
        if unsettled:
            left[kind] = unsettled
    return left


def _value(key: str, known: Mapping[str, object], top: bool) -> object:
    """The known value a condition names: one of the block's own parameters by its name, or by
    `/name` from inside a collection, or `@version`."""
    if key.startswith("/"):
        key = key[1:]
    elif not top and not key.startswith("@"):
        return _UNKNOWN
    return known.get(key, _UNKNOWN)


def _any(conditions: Sequence[object], value: object) -> bool | None:
    """Whether any condition holds for the value, as n8n's `checkConditions` decides, or None when
    one this code can't judge might."""
    results = [_holds(condition, value) for condition in conditions]
    if True in results:
        return True
    return None if None in results else False


def _holds(condition: object, value: object) -> bool | None:
    if not isinstance(condition, dict):
        if isinstance(condition, bool) or isinstance(value, bool):
            return condition is value
        return condition == value
    test = cast(Mapping[str, Any], condition).get("_cnd")
    if not isinstance(test, dict) or len(cast(Json, test)) != 1:
        return None
    ((how, target),) = cast(Json, test).items()
    try:
        match how:
            case "eq":
                return value == target
            case "not":
                return value != target
            case "gte":
                return cast(Any, value) >= target
            case "lte":
                return cast(Any, value) <= target
            case "gt":
                return cast(Any, value) > target
            case "lt":
                return cast(Any, value) < target
            case "between":
                return target["from"] <= cast(Any, value) <= target["to"]
            case "includes" if isinstance(value, str):
                return str(target) in value
            case "startsWith" if isinstance(value, str):
                return value.startswith(str(target))
            case "endsWith" if isinstance(value, str):
                return value.endswith(str(target))
            case "regex" if isinstance(value, str):
                return re.search(str(target), value) is not None
            case "exists":
                return value not in (None, "")
            case _:
                return None
    except TypeError, KeyError, re.error:
        return None


def main(argv: Sequence[str]) -> int:
    try:
        catalogue = load(Path(argv[0]) if argv else IN_THE_IMAGE)
    except CatalogueUnusable as unusable:
        print(unusable, file=sys.stderr)
        return 1
    print(catalogue.image)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
