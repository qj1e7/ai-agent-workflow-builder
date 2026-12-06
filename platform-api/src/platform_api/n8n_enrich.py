"""Real configurations for n8n's blocks, from n8n-mcp's reviewed template data (ADR 0057).

The catalogue says what a block can hold. This adds what people actually put in it: real node
configurations that n8n-mcp took from popular n8n.io templates, plus a short excerpt of n8n's own
docs for the block. The workflow drafter sees them in `describe_block` as examples, so it copies
a known-good shape instead of guessing. They are never a rule: the catalogue and the plan check
stay the only things that decide what runs.

Our pin holds the door. A type this file keeps must be a type the committed catalogue holds, its
hidden and held blocks stay out, and a configuration keeps only the top-level parameters the
pinned image names for that block. Community types are gone the same way, because our catalogue
never carries one. Credentials are never read, and a parameter whose name says password, token or
key is dropped before it is written. What sits inside a kept parameter comes from the template as
it is, so it reads as an example, not as a shape we promise.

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
_SECRET_WORDS: Final = (
    "password",
    "token",
    "secret",
    "apikey",
    "api_key",
    "authorization",
    "credential",
)
"""Words in a parameter name that mean the value is a key. Those parameters never get written."""

_CONFIGS_SQL: Final = (
    "SELECT node_type, template_name, parameters_json FROM template_node_configs"
    " ORDER BY node_type, rank IS NULL, rank, id"
)
_DOCS_SQL: Final = "SELECT documentation FROM nodes WHERE node_type = ? AND is_community = 0"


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
        body = cast("Mapping[str, Any]", block)
        if body.get("hidden") or body.get("held"):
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
        catalogue = cast(Json, json.loads(Path(args[0]).read_text()))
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


def _scrub(parameters: Mapping[str, Any], names: frozenset[str]) -> Json:
    """The template's parameters as far as our pin and our rules allow: the names the image knows,
    none that carry a key, and what sits inside a kept name as the template wrote it."""
    kept: Json = {}
    for name, value in parameters.items():
        key = name.casefold()
        if name not in names or any(word in key for word in _SECRET_WORDS):
            continue
        kept[name] = _scrub_inside(value)
    return kept


def _scrub_inside(value: object) -> object:
    """Inside a kept parameter, any key that carries a key of its own is dropped, and everything
    else stays as the template wrote it."""
    if isinstance(value, Mapping):
        return {
            key: _scrub_inside(item)
            for key, item in cast("Mapping[str, Any]", value).items()
            if not any(word in str(key).casefold() for word in _SECRET_WORDS)
        }
    if isinstance(value, list):
        return [_scrub_inside(item) for item in cast("list[object]", value)]
    return value


def _docs(db: sqlite3.Connection, node_type: str) -> str:
    """n8n's own docs for the block, from the start, cut at a line end under the limit."""
    row = db.execute(_DOCS_SQL, (node_type,)).fetchone()
    text = str(row[0] or "") if row else ""
    if len(text) <= DOCS_LIMIT:
        return text.strip()
    cut = text.rfind("\n", 0, DOCS_LIMIT)
    return text[: cut if cut > 0 else DOCS_LIMIT].strip()


def _compact(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
