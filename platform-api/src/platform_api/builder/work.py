"""Whose work each part of a version is (ADR 0061, amended for I28).

The authors of a workflow, who never approve its runs or its deploys, are the people whose
changes, its time included, are in the version in use. Each version keeps whose work each of its
parts is: its time, which is the one Schedule Trigger the Portal can read with its time zone, each
other block, and each setting a person may set. A version made from another works its parts out
from that one (`work_after`):

- a part that stays the same keeps its authors;
- a new time replaces the old time's authors, and a setting set to a new value is its setter's;
- a changed block keeps its authors and adds whoever changed it, since part of their work may
  still be in it, and a deleted block takes its authors with it, unless a block added in the same
  change may be that block under a new name;
- a part with the same value as in any version before keeps everyone who was its author there,
  so a roll back or a time set back gets that value's authors back;
- a removal is the work of whoever made it, for as long as the part stays removed.

A version kept before this has no such record, so everyone it names is read as an author of every
part, which refuses more, never less."""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from platform_api.builder.layout import STICKY_NOTE
from platform_api.builder.versions import (
    SCHEDULE_TYPE,
    SETTING_FILLS,
    Publication,
    as_n8n_runs,
    authors_from,
    authors_json,
    settings_as_n8n_runs,
    when_of,
)
from platform_api.db import Connection, Database
from platform_api.db import json as as_json
from platform_api.orchestration import whole_numbers, zone_name
from platform_api.shared import UserId

type Part = str
"""`when`, `block:` and a block's name, or `setting:` and a setting's key."""
type Work = Mapping[Part, tuple[Publication, ...]]

WHEN: Final = "when"
BLOCK: Final = "block:"
SETTING: Final = "setting:"
REMOVED: Final = "removed:"
"""Before a part's own name: whoever removed it, a block deleted or a setting dropped or set
back to the value n8n runs without it, while it stays removed (security review, 13 Dec 2026)."""
NOBODY_S: Final = frozenset({"errorWorkflow"})
"""Settings the platform sets on every layout and every time saved, which are nobody's work."""
NOT_RUN: Final = frozenset({"id", "webhookId", "position", "name"})
"""What of a block n8n doesn't run it by, as the run digest leaves out. Its name keys its part."""


@dataclass(frozen=True)
class Value:
    """A part as n8n runs it: what it is matched by in earlier versions, and the rest of it. The
    time is matched by its day, time of day and zone, beside its trigger and wires, and a block
    by its content, beside its wires, which name the blocks after it."""

    main: str
    rest: str = ""


@dataclass(frozen=True)
class Parts:
    values: Mapping[Part, Value]
    nodes: tuple[tuple[str | None, str, Part], ...]
    """Each block's id, name and part, to pair a block with itself in another version."""


@dataclass(frozen=True)
class Kept:
    """A stored version, as whose work it is reads it."""

    version: int
    document: Mapping[str, Any] | None
    work: Work | None
    """None for a version kept before I28."""
    authors: tuple[Publication, ...]
    """Everyone it names: its earlier authors, then its publisher."""
    also: tuple[Publication, ...] = ()
    """Its earlier authors alone."""


def _canon(value: object) -> str:
    return json.dumps(whole_numbers(value), sort_keys=True, separators=(",", ":"))


def _object(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def parts_of(document: Mapping[str, Any] | None) -> Parts | None:
    """Each part of the workflow with its value as n8n runs it. None when there is no workflow
    to read, as for a version on the shared run workflow."""
    if document is None or not isinstance(document.get("nodes"), list):
        return None
    runs = as_n8n_runs(document)
    nodes = [_object(n) for n in cast(list[object], runs.get("nodes") or [])]
    nodes = [n for n in nodes if n and n.get("type") != STICKY_NOTE]
    connections = _object(runs.get("connections"))
    settings = settings_as_n8n_runs(_object(runs.get("settings")))
    when = when_of(document)
    on = [n for n in nodes if n.get("type") == SCHEDULE_TYPE and not n.get("disabled")]
    trigger = on[0] if when is not None and len(on) == 1 else None
    values: dict[Part, Value] = {}
    keyed: list[tuple[str | None, str, Part]] = []
    for node in nodes:
        name = str(node.get("name"))
        body = {key: value for key, value in node.items() if key not in NOT_RUN}
        wires = connections.get(name)
        if node is trigger and when is not None:
            kept = {k: v for k, v in _object(body.get("parameters")).items() if k != "rule"}
            rest = _canon([{**body, "parameters": kept}, wires])
            part = WHEN
            values[part] = Value(_canon([*when, zone_name(settings, "")]), rest)
        else:
            part = f"{BLOCK}{name}"
            values[part] = Value(_canon(body), _canon(wires))
        node_id = node.get("id")
        keyed.append((None if node_id is None else str(node_id), name, part))
    for key, value in settings.items():
        if key in NOBODY_S or (key == "timezone" and trigger is not None):
            continue
        if key in SETTING_FILLS and SETTING_FILLS[key] == value:
            continue
        values[f"{SETTING}{key}"] = Value(_canon(value))
    return Parts(values, tuple(keyed))


def _paired(old: Parts, new: Parts) -> dict[Part, Part]:
    """Each part of `new` with the part it was in `old`: a block by the id n8n keeps as its
    editor renames it, then by its name, the time with the time when neither is paired so, and
    a setting by its key."""
    by_id = {node_id: part for node_id, _, part in old.nodes if node_id is not None}
    by_name = {name: part for _, name, part in old.nodes}
    paired: dict[Part, Part] = {}
    for node_id, name, part in new.nodes:
        was = None if node_id is None else by_id.get(node_id)
        if was is None or was in paired.values():
            was = by_name.get(name)
        if was is not None and was not in paired.values():
            paired[part] = was
    both = WHEN in old.values and WHEN in new.values
    if both and WHEN not in paired and WHEN not in paired.values():
        paired[WHEN] = WHEN
    for part in new.values:
        if part.startswith(SETTING) and part in old.values:
            paired[part] = part
    return paired


def _kind(part: Part, value: Value) -> tuple[str, str]:
    """What a part is matched by in earlier versions: a block by its content under any name,
    and the time by itself. Matching more only adds authors."""
    return ("block", value.main) if part.startswith(BLOCK) else (part, value.main)


def _dedupe(found: Iterable[Publication]) -> tuple[Publication, ...]:
    return tuple(dict.fromkeys(found))


def _work_of(kept: Kept, parts: Parts) -> dict[Part, tuple[Publication, ...]]:
    """Whose work each part is. A version kept before I28, or a part its record doesn't name,
    is the work of everyone it names."""
    if kept.work is None:
        return {part: kept.authors for part in parts.values}
    return {part: kept.work.get(part, kept.authors) for part in parts.values}


def _seen(history: Iterable[Kept]) -> dict[tuple[str, str], tuple[Publication, ...]]:
    """Everyone who was the author of each value of each part in any of these versions."""
    seen: dict[tuple[str, str], tuple[Publication, ...]] = {}
    for kept in history:
        parts = parts_of(kept.document)
        if parts is None:
            continue
        work = _work_of(kept, parts)
        for part, value in parts.values.items():
            kind = _kind(part, value)
            seen[kind] = _dedupe((*seen.get(kind, ()), *work[part]))
    return seen


def _replaces(part: Part, old: Value, new: Value) -> bool:
    """A new time, with the same trigger and wires, and a setting's new value leave nothing of
    the old one."""
    return part.startswith(SETTING) or (part == WHEN and old.rest == new.rest)


def work_after(
    history: Sequence[Kept],
    made_from: Kept,
    document: Mapping[str, Any] | None,
    makers: Sequence[Publication],
    only_when: bool = False,
) -> Work | None:
    """Whose work each part of `document` is, made by `makers` from `made_from`, with every
    earlier version in `history`. Only its time with `only_when`. None when either workflow
    can't be read, so its writer's authors stand."""
    new, old = parts_of(document), parts_of(made_from.document)
    if new is None or old is None:
        return None
    before = _work_of(made_from, old)
    paired = _paired(old, new)
    seen = _seen([*history, made_from])
    gone = [p for p in old.values if p not in paired.values() and not p.startswith(SETTING)]
    gone_authors = _dedupe(a for p in gone for a in before[p])
    work: dict[Part, tuple[Publication, ...]] = {}
    removed = {p: a for p, a in (made_from.work or {}).items() if p.startswith(REMOVED)}
    for part in old.values:
        if part not in paired.values():
            key = f"{REMOVED}{part}"
            removed[key] = _dedupe((*removed.get(key, ()), *makers))
    for key, authors in removed.items():
        part = key.removeprefix(REMOVED)
        if part not in new.values and authors and (not only_when or part == WHEN):
            work[key] = authors
    for part, value in new.values.items():
        if only_when and part != WHEN:
            continue
        was = paired.get(part)
        if was is None:
            found = (*makers, *(() if part.startswith(SETTING) else gone_authors))
        elif old.values[was] == value:
            found = before[was]
        elif was == part and _replaces(part, old.values[was], value):
            found = tuple(makers)
        else:
            found = (*before[was], *makers)
        work[part] = _dedupe((*found, *seen.get(_kind(part, value), ())))
    return work


def authors_in(work: Work) -> tuple[Publication, ...]:
    return _dedupe(a for authors in work.values() for a in authors)


def work_json(work: Work) -> object:
    return as_json(
        {part: [{"by": a.by, "in": a.where} for a in authors] for part, authors in work.items()}
    )


def work_from(value: object) -> Work | None:
    if not isinstance(value, dict):
        return None
    return {str(p): authors_from(a) for p, a in cast(dict[str, object], value).items()}


_KEPT: Final = (
    "SELECT version, document, work, also, published_by, published_in"
    " FROM builder.use_case_versions WHERE use_case_id = %s"
)


def _kept(row: Mapping[str, Any]) -> Kept:
    published = (
        ()
        if row["published_in"] is None
        else (
            Publication(
                None if row["published_by"] is None else UserId(row["published_by"]),
                row["published_in"],
            ),
        )
    )
    also = authors_from(row["also"])
    return Kept(
        int(row["version"]),
        row["document"],
        work_from(row["work"]),
        _dedupe((*also, *published)),
        also,
    )


async def kept_version(conn: Connection, use_case_id: str, version: int) -> Kept | None:
    row = await (await conn.execute(_KEPT + " AND version = %s", (use_case_id, version))).fetchone()
    return None if row is None else _kept(row)


async def authors_after(
    conn: Connection, use_case_id: str, version: int, document: Mapping[str, Any]
) -> frozenset[UserId]:
    """Who never approves the deploy of a version made from `version` as `document`, besides
    whoever makes it: everyone `version` names, whose work it replaces only once it is live, and
    whoever was the author, in an earlier version, of a part it puts back."""
    rows = await (await conn.execute(_KEPT, (use_case_id,))).fetchall()
    kept = {int(row["version"]): _kept(row) for row in rows}
    base = kept.pop(version)
    work = work_after(list(kept.values()), base, document, ())
    found = (*base.authors, *(() if work is None else authors_in(work)))
    return frozenset(a.by for a in found if a.by is not None)


async def settle(
    conn: Connection,
    use_case_id: str,
    version: int,
    made_from: Kept | int,
    makers: Sequence[UserId],
    only_when: bool = False,
    draft: bool = False,
) -> None:
    """Keeps whose work each part of `version` is, made by `makers` from `made_from`, a stored
    version or one as it was before it changed in place, and its authors from that and
    `makers`. A draft's
    authors only grow until it goes live, since nothing it replaced has been approved and gone
    live yet. A version whose workflow, or the one it was made from, can't be read keeps the
    authors its writer gave it. The caller holds the workflow's row."""
    rows = await (await conn.execute(_KEPT, (use_case_id,))).fetchall()
    kept = {int(row["version"]): _kept(row) for row in rows}
    this = kept.pop(version)
    base = kept.get(made_from) if isinstance(made_from, int) else made_from
    if base is None:
        return
    by = [Publication(person, "portal") for person in makers]
    work = work_after(list(kept.values()), base, this.document, by, only_when)
    if work is None:
        return
    # Whoever made it is always one of its authors, even for a change they made by removing.
    also = _dedupe((*(this.also if draft else ()), *authors_in(work), *by))
    await conn.execute(
        "UPDATE builder.use_case_versions SET work = %s, also = %s"
        " WHERE use_case_id = %s AND version = %s",
        (work_json(work), authors_json(also), use_case_id, version),
    )


async def join_when(
    conn: Connection, use_case_id: str, version: int, people: Iterable[UserId]
) -> None:
    """`people` join the authors of `version`'s time, in place, as whoever saves the same time
    does: it is their time too, until a new one replaces it. A version kept before I28 names them
    among its authors. Called in the transaction that keeps the save, so a save refused before
    it adds nobody."""
    row = await (
        await conn.execute(_KEPT + " AND version = %s FOR UPDATE", (use_case_id, version))
    ).fetchone()
    if row is None:
        return
    joining = [Publication(person, "portal") for person in people]
    work = work_from(row["work"])
    if work is None:
        also = _dedupe((*authors_from(row["also"]), *joining))
        await conn.execute(
            "UPDATE builder.use_case_versions SET also = %s"
            " WHERE use_case_id = %s AND version = %s",
            (authors_json(also), use_case_id, version),
        )
        return
    now = {**work, WHEN: _dedupe((*work.get(WHEN, ()), *joining))}
    await conn.execute(
        "UPDATE builder.use_case_versions SET work = %s, also = %s"
        " WHERE use_case_id = %s AND version = %s",
        (work_json(now), authors_json(authors_in(now)), use_case_id, version),
    )


async def join_first(
    db: Database, use_case_id: str, version: int, people: Iterable[UserId]
) -> None:
    """`join_when` in a transaction of its own, committed before a schedule saves in
    orchestration's: so a save whose step is lost after the schedule saved still keeps whoever
    owned it a party, and a join whose save is lost only refuses more. It takes a second
    connection while the caller holds one (I20). The caller holds the workflow's lock but has
    not changed `version`'s row, which this locks."""
    async with db.transaction("builder") as uow:
        await join_when(uow.conn, use_case_id, version, people)
