"""Real configurations for n8n's blocks, from n8n-mcp's reviewed template data (ADR 0057).

The catalogue says what a block can hold. This adds what people actually put in it: real node
configurations that n8n-mcp took from popular n8n.io templates, plus a short excerpt of n8n's own
docs for the block. The workflow drafter sees them in `describe_block` as examples, so it copies
a known-good shape instead of guessing. They are never a rule: the catalogue and the plan check
stay the only things that decide what runs.

Our pin holds the door. A type this file keeps must be a type the committed catalogue holds, its
hidden and held blocks stay out, and a configuration keeps only the top-level parameters the
pinned image names for that block. A tool n8n makes of a held or hidden block stays out with it.
Community types are gone the same way, because our catalogue never carries one. Credentials are
never read. Anything that names a key is dropped before it is written: a parameter or field named
for a password, token, secret, API key or authorization, a name and value pair whose name says so
(as n8n stores headers), and a value that looks like a key itself. What else sits inside a kept
parameter comes from the template as it is, so it reads as an example, not as a shape we promise.

    python -m platform_api.n8n_enrich <catalogue.json> <nodes.db> <source>

prints the examples file. `<catalogue.json>` is contracts/n8n/catalogue.json, `<nodes.db>` is the
database bundled inside the pinned n8n-mcp package, and `<source>` names that package and version,
such as n8n-mcp@2.104.2. scripts/n8n-enrich.sh runs it and keeps the pin.
"""

import json
import re
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final, cast

type Json = dict[str, Any]

MOST_CONFIGS: Final = 3
"""Configurations kept per type, the best ranked first."""
CONFIG_LIMIT: Final = 1_200
"""The most of one configuration, compact. A bigger one tells the drafter less per token."""
DOCS_LIMIT: Final = 700
"""The most of n8n's own docs for a block, in characters, from the start."""
SOURCE_STAMP: Final = r"n8n-mcp@\d+\.\d+\.\d+"
"""The source this file may name itself: an n8n-mcp package and a plain version."""
_SECRET_PARTS: Final = frozenset(
    {
        "password",
        "passwd",
        "passphrase",
        "token",
        "secret",
        "apikey",
        "authorization",
        "bearer",
        "credential",
        "credentials",
        "cookie",
        "signature",
    }
)
"""Words that, as a whole part of a name, mean the value is a key."""
_SECRET_KEYS: Final = frozenset({"api", "access", "secret", "private", "auth", "client", "signing"})
"""Words that, just before `key` in a name, mean the value is a key, as in apiKey or X-API-Key."""
_NAME_PART: Final = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+")
_KEY_SHAPED: Final = re.compile(
    r"\b(?:bearer|basic)\s+[A-Za-z0-9+/=._~-]{16,}"
    r"|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{16,}|\bxox[a-z]-[A-Za-z0-9-]{10,}",
    re.IGNORECASE,
)
"""A value that is a key whatever its name: an Authorization header or a known key prefix."""
_TOKEN_SHAPED: Final = re.compile(r"(?=[^\s]*[0-9])(?=[^\s]*[A-Za-z])[A-Za-z0-9_\-+/=.]{24,}")
"""A whole value that is one long run of letters and digits, as keys and real IDs are."""
_UUID: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
"""n8n's own ids for a condition or an assignment, which look long but are no key."""
_LINK: Final = re.compile(r"=?https?://", re.IGNORECASE)
SHORT_VALUE: Final = 80
"""A value up to this long that says secret, password or token is taken as a key itself."""
_DROP: Final = object()

_CONFIGS_SQL: Final = (
    "SELECT node_type, template_name, parameters_json FROM template_node_configs"
    " ORDER BY node_type, rank IS NULL, rank, id"
)
_DOCS_SQL: Final = "SELECT documentation FROM nodes WHERE node_type = ? AND is_community = 0"
_SHORT_TYPE: Final = re.compile(r"^(?:@n8n/)?n8n-(nodes-(?:base|langchain)\.)")
"""n8n-mcp's nodes table names a type without its package prefix, as nodes-base.gmail."""


def examples(catalogue: Mapping[str, Any], db: sqlite3.Connection, source: str) -> Json:
    """The examples file for this catalogue, from the n8n-mcp database. Keys are sorted, so the
    same inputs always write the same bytes."""
    blocks = cast("Mapping[str, object]", catalogue.get("blocks") or {})
    kept: Json = {}
    rows = db.execute(_CONFIGS_SQL).fetchall()
    by_type: dict[str, list[tuple[str, str]]] = {}
    for node_type, template_name, parameters_json in rows:
        by_type.setdefault(str(node_type), []).append((str(template_name), str(parameters_json)))
    for node_type in sorted(by_type):
        block = blocks.get(node_type)
        if not isinstance(block, Mapping):
            continue
        if _kept_out(cast("Mapping[str, Any]", block), blocks):
            continue
        names = _parameter_names(str(node_type), blocks)
        entry: Json = {}
        if configs := _configs(by_type[node_type], names):
            entry["configs"] = configs
        if docs := _docs(db, node_type):
            entry["docs"] = docs
        if entry:
            kept[node_type] = entry
    return {"source": source, "license": "MIT", "blocks": kept}


def dump(made: Json) -> str:
    """The examples file as a committed file: keys sorted, and each type on a line of its own, as
    scripts/n8n-catalogue.sh lays the catalogue out."""
    blocks = cast(Mapping[str, Json], made["blocks"])
    lines = [f"{_compact(name)}: {_compact(blocks[name])}" for name in sorted(blocks)]
    rest = _compact({key: value for key, value in made.items() if key != "blocks"})
    return '{"blocks": {\n' + ",\n".join(lines) + "\n}, " + rest[1:] + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or re.fullmatch(SOURCE_STAMP, args[2]) is None:
        print(
            "usage: python -m platform_api.n8n_enrich <catalogue.json> <nodes.db>"
            " <n8n-mcp@version>",
            file=sys.stderr,
        )
        return 2
    try:
        catalogue = cast(Json, json.loads(Path(args[0]).read_text(encoding="utf-8")))
        db = sqlite3.connect(f"file:{Path(args[1]).as_posix()}?mode=ro", uri=True)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(
            f"examples: could not read the inputs ({type(error).__name__}): {error}",
            file=sys.stderr,
        )
        return 1
    sys.stdout.write(dump(examples(catalogue, db, args[2])))
    return 0


def _parameter_names(node_type: str, blocks: Mapping[str, object]) -> frozenset[str]:
    """The top-level parameter names the pinned image names for a block. A tool n8n makes of a
    block reads its base, which is how the catalogue shares parameters with it."""
    block: object = blocks.get(node_type)
    if isinstance(block, Mapping):
        base = cast("Mapping[str, object]", block).get("tool_of")
        if isinstance(base, str) and base in blocks:
            block = blocks[base]
    if not isinstance(block, Mapping):
        return frozenset()
    body = cast("Mapping[str, Any]", block)
    versions = cast("list[Json]", body.get("versions") or [])
    default = body.get("default_version")
    group = next(
        (v for v in versions if default in cast("list[object]", v.get("versions") or [])),
        versions[-1] if versions else {},
    )
    parameters = cast("list[Json]", group.get("parameters") or group.get("tool_parameters") or [])
    return frozenset(str(p.get("name")) for p in parameters)


def _configs(rows: Sequence[tuple[str, str]], names: frozenset[str]) -> list[Json]:
    """The kept configurations of one type: parsed, scrubbed of anything that looks like a key,
    held to the parameter names the pin knows, the biggest ones dropped."""
    kept: list[Json] = []
    seen: set[str] = set()
    for template_name, parameters_json in rows:
        if len(kept) == MOST_CONFIGS:
            break
        try:
            parsed = json.loads(parameters_json)
        except ValueError:
            continue
        if not isinstance(parsed, dict):
            continue
        parameters = _scrub(cast(Json, parsed), names)
        if not parameters:
            continue
        shape = _compact(parameters)
        if shape in seen:
            continue
        one = {"template": template_name, "parameters": parameters}
        if len(_compact(one)) > CONFIG_LIMIT:
            continue
        seen.add(shape)
        kept.append(one)
    return kept


def _kept_out(block: Mapping[str, Any], blocks: Mapping[str, object]) -> bool:
    """Whether a block is hidden or held, or is the tool n8n makes of a block that is."""
    if block.get("hidden") or block.get("held"):
        return True
    base = blocks.get(str(block.get("tool_of") or ""))
    if isinstance(base, Mapping):
        body = cast("Mapping[str, Any]", base)
        return bool(body.get("hidden") or body.get("held"))
    return False


def is_secret_name(name: object) -> bool:
    """Whether a name says its value is a key. Whole parts of the name count, split at case,
    `_`, `-` and spaces, so apiKey, X-API-Key and access_token are keys and maxTokens is not."""
    parts = [part.casefold() for part in _NAME_PART.findall(str(name))]
    if any(part in _SECRET_PARTS for part in parts):
        return True
    return any(
        part == "key" and at > 0 and parts[at - 1] in _SECRET_KEYS for at, part in enumerate(parts)
    )


def is_key_shaped(value: str) -> bool:
    """Whether a value looks like a key whatever its name: a key prefix or header, one long run
    of letters and digits, a link that carries one (another person's file or a signed link),
    or a short value that says secret, password or token."""
    text = value.strip()
    if _KEY_SHAPED.search(text) or (_TOKEN_SHAPED.fullmatch(text) and not _UUID.fullmatch(text)):
        return True
    if _LINK.match(text) and any(
        _TOKEN_SHAPED.fullmatch(part) and not _UUID.fullmatch(part)
        for part in re.split(r"[/?&#=]", text)
    ):
        return True
    return len(text) <= SHORT_VALUE and any(
        word in text.casefold() for word in ("secret", "password", "token", "api-key", "apikey")
    )


def _scrub(parameters: Mapping[str, Any], names: frozenset[str]) -> Json:
    """The template's parameters as far as our pin and our rules allow: the names the image knows,
    none that carry a key, and what sits inside a kept name as the template wrote it, less keys."""
    kept: Json = {}
    for name, value in parameters.items():
        if name not in names or is_secret_name(name):
            continue
        if (scrubbed := _scrub_inside(value)) is not _DROP:
            kept[name] = scrubbed
    return kept


def _scrub_inside(value: object) -> object:
    """Inside a kept parameter, a field named for a key is dropped, so is a name and value pair
    whose name is one (as n8n stores headers and query parameters), and so is a value shaped
    like a key. Everything else stays as the template wrote it."""
    if isinstance(value, Mapping):
        fields = cast("Mapping[str, Any]", value)
        if any(is_secret_name(fields.get(label, "")) for label in ("name", "key")):
            return _DROP
        kept = {
            key: scrubbed
            for key, item in fields.items()
            if not is_secret_name(key) and (scrubbed := _scrub_inside(item)) is not _DROP
        }
        return kept
    if isinstance(value, list):
        return [
            scrubbed
            for item in cast("list[object]", value)
            if (scrubbed := _scrub_inside(item)) is not _DROP
        ]
    if isinstance(value, str) and is_key_shaped(value):
        return _DROP
    return value


def _docs(db: sqlite3.Connection, node_type: str) -> str:
    """n8n's own docs for the block, from the start, cut at a line end under the limit. n8n-mcp
    names a type without its package prefix, so both names are asked."""
    row = (
        db.execute(_DOCS_SQL, (_SHORT_TYPE.sub(r"\1", node_type),)).fetchone()
        or db.execute(_DOCS_SQL, (node_type,)).fetchone()
    )
    text = str(row[0] or "") if row else ""
    if len(text) <= DOCS_LIMIT:
        return text.strip()
    cut = text.rfind("\n", 0, DOCS_LIMIT)
    return text[: cut if cut > 0 else DOCS_LIMIT].strip()


def _compact(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    sys.exit(main())
