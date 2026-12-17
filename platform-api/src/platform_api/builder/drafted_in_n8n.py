"""Edit in n8n's read-back (ADR 0051, flow step 6). A person changed a drafted workflow in their
own n8n space, and code reads what n8n holds back into a plan, so it is laid out and checked
again, and the drafter can still change it.

What the platform adds to every layout is left out, since the layout adds it again: the Sticky
Note, Start from the Portal, the keys, the pinned test output, the retries on our blocks and the
workflow's own settings. A wire the person drew from Start from the Portal to a block no trigger
starts is kept, as a wire from `START`, since the layout joins Start from the Portal to what a
trigger starts and to nothing else the plan doesn't hold. Each setting's place is read: a
placeholder left there is still needed, a value as the platform laid it out keeps its mark, and a
value typed in n8n counts as filled by the person only once it passes the same check as in the
chat. A place where one of n8n's notices posts, or a schedule, that no setting holds becomes a
setting the same way.

A setting follows its block when the block is renamed in n8n, by the id n8n keeps, and follows
its placeholder wherever the person moved it. A placeholder that no setting holds is refused with
words, so nothing is ever sent with one standing as a value. A value typed in n8n that doesn't
count comes back as words for the card, never dropped silently.

What a plan can't hold, such as a block set to go on past a failure or a link other than n8n's
main one, comes back as words, so nothing done in n8n is dropped.

`read_back_any` reads any workflow in n8n the same way, with no plan of it before, for the Fix
drafter (ADR 0055), and keeps every key out of the plan.

Pure."""

import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Final, cast

from platform_api.builder.drafted_settings import (
    PLACE_WORDS,
    PLACEHOLDER,
    UNREAD,
    Source,
    free_id,
    passes,
    place_at,
    place_kinds,
    placeholders,
    put_at,
)
from platform_api.builder.kept_keys import KeptPlace, keys_kept_out
from platform_api.builder.layout import START, STICKY_NOTE
from platform_api.builder.n8n_draft import BRANCH_EXITS
from platform_api.builder.versions import schedule_of
from platform_api.orchestration import (
    ASK_EXITS,
    KEY_SHAPE,
    OURS,
    TYPE_OF,
    DrafterFacts,
    PlanBlock,
    PlanSetting,
    PlanWire,
    SettingKind,
    SettingPlace,
    WorkflowPlan,
    parameters_as_n8n_runs,
    signs_in_another_way,
    starts_runs,
    whole_numbers,
    zone_name,
)
from platform_api.shared import UserId

LAID_OUT: Final = frozenset({STICKY_NOTE, TYPE_OF["start"], TYPE_OF["record"]})
"""Blocks the layout adds again: the Sticky Note, Start from the Portal and Record the run."""
NODE_FIELDS: Final = frozenset(
    {"id", "name", "type", "typeVersion", "position", "parameters", "credentials", "webhookId"}
)
RETRIES: Final = frozenset({"retryOnFail", "maxTries", "waitBetweenTries"})
"""What the layout gives our blocks. On one of n8n's own, a plan can't hold them."""
AGAIN: Final = "Undo it in n8n, then press Done in n8n again."
NOT_A_WORKFLOW: Final = "n8n gave back something that isn’t a workflow, so nothing changed."
NO_BLOCKS: Final = f"It has no blocks left. {AGAIN}"
START_TAKEN: Final = (
    f"A block is named “{START}”, as the platform’s own block is, so a wire from it can’t be "
    "told apart. Rename that block in n8n, then press Done in n8n again."
)


@dataclass(frozen=True)
class ReadBack:
    plan: WorkflowPlan
    sources: dict[str, Source]
    """The settings the person filled by typing in n8n."""
    notes: tuple[str, ...] = ()
    """What came back from n8n that didn't count, in words for the card."""
    kept: tuple[KeptPlace, ...] = ()
    """Where a key stood, for `read_back_any`: the plan holds `KEPT` there."""


@dataclass(frozen=True)
class NotReadBack:
    words: str


def read_back_any(
    document: Mapping[str, Any], facts: DrafterFacts, time_zone: str
) -> ReadBack | NotReadBack:
    """Any workflow in n8n as a plan the Fix drafter takes as its current one (ADR 0055): one
    from our blocks, one made in n8n, or a drafted one as it was laid out. Nothing says how it
    was planned, so each place and each schedule becomes a setting, filled when what is written
    there passes the same check as in the chat, and needed when it doesn't. What the platform
    adds to every layout is left out, as for Edit in n8n, and so is every key: `keys_kept_out`
    puts the platform's stand-in where one stood. A drafted workflow's own revision is the better
    plan, as it keeps its settings' marks, so it goes through `keys_kept_out` alone. What a plan
    can't hold comes back as words, as for Edit in n8n."""
    nodes = document.get("nodes")
    connections = document.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict):
        return NotReadBack(NOT_A_WORKFLOW)
    kept = [
        cast(dict[str, Any], n)
        for n in cast(list[object], nodes)
        if isinstance(n, dict) and cast(dict[str, Any], n).get("type") not in LAID_OUT
    ]
    if (problem := _unheld(kept, cast(dict[str, Any], connections))) is not None:
        return NotReadBack(problem)
    if not kept:
        return NotReadBack(NO_BLOCKS)
    if any(KEY_SHAPE.search(str(n["name"])) for n in kept):
        return NotReadBack("A block’s name holds a key, so nothing was read. Rename it in n8n.")
    names = [str(n["name"]) for n in kept]
    if twice := next((name for name in names if names.count(name) > 1), None):
        return NotReadBack(f"Two blocks in n8n are named “{twice}”, so nothing was read.")
    blocks = {
        str(n["name"]): PlanBlock(
            name=str(n["name"]),
            type=str(n["type"]),
            version=float(n.get("typeVersion") or 1),
            parameters=_as_n8n_runs(n),
        )
        for n in kept
    }
    if held := placeholders(blocks.values()):
        block, _path, setting_id = held[0]
        return NotReadBack(f"“{block}” holds <<{setting_id}>>, which nothing fills.")
    schedule = schedule_of(document, time_zone)
    run_time = None if schedule is None else f"{schedule.day} {schedule.at}"
    name = str(document.get("name") or "Workflow")
    notes = [NAME_CUT] if len(name) > NAME_LIMIT else []
    wires = _all_wires(cast(dict[str, Any], connections), cast(list[object], nodes), blocks)
    if isinstance(wires, NotReadBack):
        return wires
    plan = WorkflowPlan(
        name=name[:NAME_LIMIT], blocks=list(blocks.values()), wires=wires, settings=[]
    )
    read = _with_places_typed(plan, {}, facts, None, run_time, notes)
    out = keys_kept_out(read.plan)
    return ReadBack(out.plan, read.sources, read.notes, out.kept)


def read_back(
    document: Mapping[str, Any],
    before: WorkflowPlan,
    laid: Mapping[str, Any],
    facts: DrafterFacts,
    by: UserId,
    time_zone: str,
) -> ReadBack | NotReadBack:
    """The plan of what n8n holds now. `before` is the plan of the revision that was opened in
    n8n and `laid` the document it was laid out as, so code can tell what the person typed."""
    nodes = document.get("nodes")
    connections = document.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict):
        return NotReadBack(NOT_A_WORKFLOW)
    kept = [
        cast(dict[str, Any], n)
        for n in cast(list[object], nodes)
        if isinstance(n, dict) and cast(dict[str, Any], n).get("type") not in LAID_OUT
    ]
    if (problem := _unheld(kept, cast(dict[str, Any], connections))) is not None:
        return NotReadBack(problem)
    if not kept:
        return NotReadBack(NO_BLOCKS)
    blocks = {
        str(n["name"]): PlanBlock(
            name=str(n["name"]),
            type=str(n["type"]),
            version=float(n.get("typeVersion") or 1),
            parameters=_as_n8n_runs(n),
        )
        for n in kept
    }
    wires = _all_wires(cast(dict[str, Any], connections), cast(list[object], nodes), blocks)
    if isinstance(wires, NotReadBack):
        return wires
    laid_nodes = cast(list[dict[str, Any]], laid.get("nodes") or [])
    was = {str(n.get("name")): cast(dict[str, Any], n.get("parameters") or {}) for n in laid_nodes}
    if (twins := _shared_id(kept)) is not None:
        return NotReadBack(
            f"“{twins[0]}” and “{twins[1]}” in n8n share one id, which n8n’s editor never makes. "
            "Delete one of them in n8n, then press Done in n8n again."
        )
    now_named = _renamed(kept, laid_nodes)
    held = placeholders(blocks.values())
    ids = {setting.id for setting in before.settings}
    for block, _path, setting_id in held:
        if setting_id not in ids:
            return NotReadBack(f"“{block}” holds <<{setting_id}>>, which nothing fills. {AGAIN}")
    schedule = schedule_of(document, time_zone)
    run_time = None if schedule is None else f"{schedule.day} {schedule.at}"
    settings: list[PlanSetting] = []
    sources: dict[str, Source] = {}
    notes = [_key_picked(str(n["name"])) for n in kept if n.get("credentials")]
    for setting in before.settings:
        placeholder = f"<<{setting.id}>>"
        laid_out = {(now_named.get(f.block, f.block), f.parameter) for f in setting.fills}
        standing = {(b, path) for b, path, i in held if i == setting.id}
        places = [(now_named.get(f.block, f.block), f.parameter, f.block) for f in setting.fills]
        places += [(b, path, b) for b, path in sorted(standing)]
        fills: list[SettingPlace] = []
        then: list[Any] = []
        for block, path, old in places:
            if block not in blocks or not _holds(blocks[block].parameters, path):
                continue
            if any(f.block == block and f.parameter == path for f in fills):
                continue
            if (
                standing
                and (block, path) not in standing
                and place_at(blocks[block].parameters, path) != place_at(was.get(old, {}), path)
            ):
                # Its placeholder moved away and the person typed a value here. That value is
                # for this place only, so it becomes a setting of its own below.
                continue
            takes = place_kinds(blocks[block]).get(path)
            moved = (block, path) not in laid_out
            if (moved and takes != setting.kind) or (takes is not None and takes != setting.kind):
                return NotReadBack(_moved_words(setting.label, block, takes))
            fills.append(SettingPlace(block=block, parameter=path))
            then.append(place_at(was.get(old, {}), path))
        if not fills:
            continue
        now = [place_at(blocks[f.block].parameters, f.parameter) for f in fills]
        for fill in fills:
            put_at(blocks[fill.block].parameters, fill.parameter, placeholder)
        typed = [n for n, t in zip(now, then, strict=True) if n != t and n != placeholder]
        value, mark = setting.value, setting.mark
        if typed:
            value, said = _typed(setting, typed, run_time, facts)
            notes += said
            if value is not None and value != setting.value:
                sources[setting.id] = Source(value, "n8n", by)
            mark = "needed" if value is None else "filled"
            if value is not None and value == setting.value:
                mark = setting.mark
        elif any(n == placeholder for n in now):
            value, mark = None, "needed"
        settings.append(setting.model_copy(update={"fills": fills, "value": value, "mark": mark}))
    name = str(document.get("name") or before.name)
    if len(name) > NAME_LIMIT:
        notes.append(NAME_CUT)
    plan = WorkflowPlan(
        name=name[:NAME_LIMIT],
        blocks=list(blocks.values()),
        wires=wires,
        settings=settings,
    )
    return _with_places_typed(plan, sources, facts, by, run_time, notes)


def not_kept(document: Mapping[str, Any], laid: Mapping[str, Any], team_zone: str) -> str | None:
    """What the person changed in n8n that the layout puts back as `laid` had it, in words, or
    None: sticky notes, where blocks sit and the time zone. Edits to Start from the Portal or
    Record the run, retries on our blocks and the workflow's other settings go unnamed."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    laid_nodes = cast(list[Mapping[str, Any]], laid.get("nodes") or [])
    was = _places(laid_nodes)
    changed = {
        "sticky notes": _stickies(nodes) != _stickies(laid_nodes),
        "where blocks sit": any(was.get(b, at) != at for b, at in _places(nodes).items()),
        "the time zone": zone_not_kept(document, laid, team_zone),
    }
    named = [name for name, was_changed in changed.items() if was_changed]
    if not named:
        return None
    said = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"
    are = "aren’t" if len(named) > 1 or named == ["sticky notes"] else "isn’t"
    return f"{said[:1].upper()}{said[1:]} {are} kept."


TIME_ZONE_NOT_KEPT: Final = "The time zone isn’t kept."
"""A revision's note when Done keeps it and the layout put the team's time zone back over the one
set in the sandbox (I28), in the words `not_kept` uses when nothing is kept."""


def zone_not_kept(document: Mapping[str, Any], laid: Mapping[str, Any], team_zone: str) -> bool:
    """Whether the person set a time zone in n8n that `laid` doesn't run on. n8n's "DEFAULT" runs
    on the team's zone, so it counts as `laid`'s when that is the team's."""
    settings = cast(Mapping[str, Any], document.get("settings") or {})
    laid_settings = cast(Mapping[str, Any], laid.get("settings") or {})
    return settings.get("timezone") is not None and zone_name(settings, team_zone) != zone_name(
        laid_settings, team_zone
    )


def sign_ins_not_kept(document: Mapping[str, Any], laid: Mapping[str, Any]) -> tuple[str, ...]:
    """Each block the copy signs in another way and `laid` signs in with the platform's key, in
    words (ADR 0078, section 2, point 4). Without a key `laid` keeps the copy's way, and the
    checker says what it waits for."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    laid_nodes = cast(list[Mapping[str, Any]], laid.get("nodes") or [])
    ours = {n.get("name") for n in laid_nodes if signs_in_another_way(n) is None}
    return tuple(
        f"“{node.get('name')}” signs in with the key on Settings, Systems, not as a person. {then}"
        for node in nodes
        if node.get("name") in ours and (then := signs_in_another_way(node)) is not None
    )


def _stickies(nodes: Sequence[Mapping[str, Any]]) -> list[str]:
    return sorted(
        json.dumps(whole_numbers([n.get("parameters"), n.get("position")]), sort_keys=True)
        for n in nodes
        if n.get("type") == STICKY_NOTE
    )


def _places(nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        str(n.get("id") or n.get("name")): n.get("position")
        for n in nodes
        if n.get("type") != STICKY_NOTE
    }


def _as_n8n_runs(node: Mapping[str, Any]) -> dict[str, Any]:
    """A block's parameters with each default n8n's editor left out as it saved put back, so a
    Read saved with only its place still reads GitHub releases."""
    parameters = deepcopy(cast(dict[str, Any], node.get("parameters") or {}))
    return parameters_as_n8n_runs(str(node["type"]), parameters)


NAME_LIMIT: Final = 80
NAME_CUT: Final = (
    f"The name given in n8n is longer than {NAME_LIMIT} characters, so it’s cut to fit."
)
SHOWN: Final = 60
"""The most of a typed value the card shows."""


def _shared_id(kept: Sequence[Mapping[str, Any]]) -> tuple[str, str] | None:
    """Two blocks that share one id, which n8n's editor never makes, so code can't tell which is
    the one the platform laid out."""
    seen: dict[str, str] = {}
    for node in kept:
        node_id = node.get("id")
        if not node_id:
            continue
        if str(node_id) in seen:
            return seen[str(node_id)], str(node["name"])
        seen[str(node_id)] = str(node["name"])
    return None


def _renamed(
    kept: Sequence[Mapping[str, Any]], laid: Sequence[Mapping[str, Any]]
) -> dict[str, str]:
    """Each block renamed in n8n, by its old name, found by the id n8n keeps through a rename."""
    old = {str(n.get("id")): str(n.get("name")) for n in laid if n.get("id")}
    return {
        old[str(n["id"])]: str(n["name"])
        for n in kept
        if n.get("id") and str(n.get("id")) in old and old[str(n["id"])] != n["name"]
    }


def _typed(
    setting: PlanSetting, typed: Sequence[Any], run_time: str | None, facts: DrafterFacts
) -> tuple[str | None, list[str]]:
    """The value the person typed in n8n for one setting, when it passes the check, and words
    for what didn't count."""
    label = setting.label
    if setting.kind == "run_time":
        if run_time is None:
            return None, [
                f"The schedule set in n8n for “{label}” is one the Portal can’t show. "
                "So it’s asked again."
            ]
        return passes("run_time", run_time, facts), []
    if any(isinstance(t, str) and t.startswith("=") for t in typed):
        return None, [
            f"You put an expression in n8n where “{label}” goes. A setting takes a value "
            "written out, so it’s asked again."
        ]
    texts = list(dict.fromkeys(t for t in typed if isinstance(t, str) and t))
    if not texts:
        return None, [
            f"You changed “{label}” in n8n to something a setting can’t hold. So it’s asked again."
        ]
    notes: list[str] = []
    if len(texts) > 1:
        both = " and ".join(f"“{_short(t)}”" for t in texts)
        notes.append(
            f"You typed {both} in n8n for “{label}”. It holds one value, so "
            f"“{_short(texts[0])}” is kept."
        )
    value = passes(setting.kind, texts[0], facts)
    if value is None:
        notes.append(_not_counted(texts[0], label, setting.kind))
    return value, notes


def _not_counted(typed: str, label: str, kind: SettingKind) -> str:
    why = UNREAD[kind].rstrip(".")
    return (
        f"You typed “{_short(typed)}” in n8n for “{label}”, but {why[:1].lower()}{why[1:]}. "
        "So it’s asked again."
    )


def _short(text: str) -> str:
    return text if len(text) <= SHOWN else f"{text[:SHOWN]}…"


def _moved_words(label: str, block: str, takes: SettingKind | None) -> str:
    """Why a placeholder can't stand where the person moved it in n8n."""
    if takes is None:
        return (
            f"The “{label}” setting moved to a place no setting fills, in “{block}”. "
            "Put it back, then press Done in n8n again."
        )
    what = PLACE_WORDS[takes]
    return (
        f"The “{label}” setting moved to a place that takes {what}, in “{block}”. Put it back, or "
        f"type the {what.removeprefix('a ').removeprefix('an ')} in n8n, then press Done "
        "in n8n again."
    )


def _key_picked(block: str) -> str:
    return (
        f"The key picked on “{block}” in n8n isn’t kept. The platform puts on only the keys "
        "it may use."
    )


def unheld_on(node: Mapping[str, Any]) -> str | None:
    """A field n8n holds on the block that no layout gives it, in words that say where: anything
    but what a block is made of, and retries on one of n8n's own. On one of ours that calls the
    platform, such a field can let the blocks after it run when the platform says no."""
    fields = set(node) - NODE_FIELDS
    if str(node.get("type", "")).startswith(OURS):
        fields -= RETRIES
    if not fields:
        return None
    return (
        f"“{node.get('name')}” has {', '.join(sorted(fields))} set in n8n, which the platform "
        f"can’t read back yet. {AGAIN}"
    )


def unheld_on_ours(document: Mapping[str, Any]) -> str | None:
    """The first block of ours with a field no layout gives it, for a copy read back whole, such
    as a change's (ADR 0058, decision 5), where n8n's own blocks keep their fields."""
    nodes = cast(list[Mapping[str, Any]], document.get("nodes") or [])
    ours = (node for node in nodes if str(node.get("type", "")).startswith(OURS))
    return next((words for node in ours if (words := unheld_on(node)) is not None), None)


def _unheld(nodes: Sequence[dict[str, Any]], connections: Mapping[str, Any]) -> str | None:
    """What n8n holds that a plan can't, in words that say where."""
    for node in nodes:
        if not isinstance(node.get("name"), str) or not node["name"]:
            return f"A block in n8n has no name, which the platform can’t read back. {AGAIN}"
        if (words := unheld_on(node)) is not None:
            return words
    for source, outputs in connections.items():
        if not isinstance(outputs, dict):
            return NOT_A_WORKFLOW
        others = sorted(
            kind
            for kind, links in cast(dict[str, Any], outputs).items()
            if kind != "main" and links and any(cast(list[Any], links))
        )
        if others:
            return (
                f"“{source}” is linked by {', '.join(others)}, which the platform can’t read "
                f"back yet. {AGAIN}"
            )
    return None


def _past_records(connections: Mapping[str, Any], nodes: Sequence[object]) -> dict[str, Any]:
    """The links with each Record the run stepped over, so what led into one leads on to where
    it led. The layout puts Record the run back after each trigger, so one that was moved or
    deleted in n8n comes back where it belongs."""
    records = frozenset(
        str(cast(dict[str, Any], n).get("name"))
        for n in nodes
        if isinstance(n, dict) and cast(dict[str, Any], n).get("type") == TYPE_OF["record"]
    )

    def first_exit(name: str) -> list[dict[str, Any]]:
        main = cast(list[Any], cast(dict[str, Any], connections.get(name) or {}).get("main") or [])
        return cast(list[dict[str, Any]], (main or [[]])[0] or [])

    def led_to(target: dict[str, Any], seen: frozenset[str]) -> list[dict[str, Any]]:
        name = str(target.get("node"))
        if name not in records:
            return [target]
        if name in seen:
            return []
        return [led for onward in first_exit(name) for led in led_to(onward, seen | {name})]

    stepped: dict[str, Any] = {}
    for source, outputs in connections.items():
        exits: list[list[dict[str, Any]]] = []
        for targets in cast(list[Any], cast(dict[str, Any], outputs).get("main") or []):
            unique: dict[tuple[str, int], dict[str, Any]] = {}
            for target in cast(list[dict[str, Any]], targets or []):
                for led in led_to(target, frozenset()):
                    unique.setdefault((str(led.get("node")), int(led.get("index") or 0)), led)
            exits.append(list(unique.values()))
        stepped[source] = {"main": exits}
    return stepped


def _all_wires(
    connections: Mapping[str, Any], nodes: Sequence[object], blocks: Mapping[str, PlanBlock]
) -> list[PlanWire] | NotReadBack:
    """The plan's wires past each Record the run, and each wire a person drew from Start from
    the Portal to a block no trigger starts, which the layout joins only because the plan holds
    it (walk 8, major 3)."""
    stepped = _past_records(connections, nodes)
    wires = _wires(stepped, blocks)
    started = {(w.to_block, w.input_index) for w in wires if starts_runs(blocks[w.from_block].type)}
    starts = [
        str(cast(dict[str, Any], n).get("name"))
        for n in nodes
        if isinstance(n, dict) and cast(dict[str, Any], n).get("type") == TYPE_OF["start"]
    ]
    drawn: dict[tuple[str, int], PlanWire] = {}
    for start in starts:
        main = cast(list[Any], cast(dict[str, Any], stepped.get(start) or {}).get("main") or [])
        for target in cast(list[dict[str, Any]], (main or [[]])[0] or []):
            to, index = str(target.get("node")), int(target.get("index") or 0)
            if to in blocks and (to, index) not in started:
                drawn[(to, index)] = PlanWire(
                    from_block=START, exit="main", to_block=to, exit_index=0, input_index=index
                )
    if drawn and START in blocks:
        return NotReadBack(START_TAKEN)
    return [*wires, *drawn.values()]


def _wires(connections: Mapping[str, Any], blocks: Mapping[str, PlanBlock]) -> list[PlanWire]:
    wires: list[PlanWire] = []
    for source, outputs in connections.items():
        if source not in blocks:
            continue
        exits = _exits(blocks[source].type)
        main = cast(list[Any], cast(dict[str, Any], outputs).get("main") or [])
        for index, targets in enumerate(main):
            for target in cast(list[dict[str, Any]], targets or []):
                to = str(target.get("node"))
                if to not in blocks:
                    continue
                wires.append(
                    PlanWire(
                        from_block=source,
                        exit=exits[index] if index < len(exits) else _exit(index),
                        to_block=to,
                        exit_index=index,
                        input_index=int(target.get("index") or 0),
                    )
                )
    return wires


def _exits(node_type: str) -> Sequence[str]:
    if node_type == "n8n-nodes-base.if":
        return BRANCH_EXITS
    if node_type == TYPE_OF["ask"]:
        return ASK_EXITS
    return ()


def _exit(index: int) -> str:
    return "main" if index == 0 else f"output {index}"


def _holds(parameters: Mapping[str, Any], path: str) -> bool:
    return place_at(parameters, path) is not None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value and not value.startswith("=") else None


def _with_places_typed(
    plan: WorkflowPlan,
    sources: dict[str, Source],
    facts: DrafterFacts,
    by: UserId | None,
    run_time: str | None,
    notes: list[str],
) -> ReadBack:
    """Each place where one of n8n's notices posts, and each schedule, that no setting holds,
    held by a new setting: filled by the person when what they typed passes the check, else
    still needed."""
    taken = {s.id for s in plan.settings}
    blocks = {b.name: b for b in plan.blocks}
    held = {
        (f.block, f.parameter)
        for s in plan.settings
        for f in s.fills
        if f.block in blocks and place_kinds(blocks[f.block]).get(f.parameter) == s.kind
    }
    added: list[PlanSetting] = []
    for block in plan.blocks:
        places = list(place_kinds(block).items())
        for path, kind in places:
            if (block.name, path) in held:
                continue
            written = place_at(block.parameters, path)
            if written is None or (isinstance(written, str) and PLACEHOLDER.fullmatch(written)):
                continue
            if isinstance(written, str) and written.startswith("="):
                continue
            typed = run_time if kind == "run_time" else _text(written)
            value = None if typed is None else passes(kind, typed, facts)
            setting_id = free_id(kind, taken)
            taken.add(setting_id)
            put_at(block.parameters, path, f"<<{setting_id}>>")
            added.append(_new(setting_id, kind, block.name, path, value))
            if value is not None:
                sources[setting_id] = Source(value, "n8n", by)
            elif typed is not None and kind != "run_time":
                notes.append(_not_counted(typed, LABELS.get(kind, "Setting"), kind))
    return ReadBack(
        plan.model_copy(update={"settings": [*plan.settings, *added]}),
        sources,
        tuple(dict.fromkeys(notes)),
    )


LABELS: Final[Mapping[SettingKind, str]] = {
    "run_time": "Run time",
    "channel": "Slack channel",
    "address": "Address",
}


def _new(
    setting_id: str, kind: SettingKind, block: str, path: str, value: str | None
) -> PlanSetting:
    return PlanSetting(
        id=setting_id,
        kind=kind,
        label=LABELS.get(kind, "Setting"),
        fills=[SettingPlace(block=block, parameter=path)],
        value=value,
        mark="needed" if value is None else "filled",
    )
