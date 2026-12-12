"""What Fix it for me set on a change, as the change's pages say it (ADR 0055, amended 13 Dec
2026, I27).

platform-api finds each value itself, by comparing the plan the fix started from with the plan
it kept, never from the runtime's word, and keeps them with the refinement. While the change's
candidate is the version the fix kept, its panel, the Approver's page and the Teams card add one
line for each block the fix changed, after the code's own lines from the version in use. The
line is help for the reader, never the check."""

import re
from collections.abc import Mapping, Sequence
from typing import Final, cast

from pydantic import JsonValue, TypeAdapter

from platform_api.builder.versions import (
    PATH_SHOWN,
    SETTINGS_SHOWN,
    TELL_TYPE,
    TELL_WHAT,
    cut,
    host_of,
    leaves,
    may_show,
    shown_value,
)
from platform_api.orchestration import WorkflowPlan, shaped_like_a_key
from platform_api.wire import WireModel


class FixedValue(WireModel):
    """One value a fix set: the block, its type, the parameter path, and the new value. `again`
    when the version in use holds that value there."""

    block: str
    kind: str
    path: str
    value: JsonValue = None
    removed: bool = False
    again: bool = False


FIXED_VALUES: Final = TypeAdapter(list[FixedValue])

_GONE: Final = object()


def fixed_values(
    stopped: WorkflowPlan, fixed: WorkflowPlan, in_use: WorkflowPlan | None
) -> list[FixedValue]:
    """Each value that differs from the plan the fix started from, block by block."""
    before = {b.name: leaves(dict(b.parameters)) for b in stopped.blocks}
    live = {} if in_use is None else {b.name: leaves(dict(b.parameters)) for b in in_use.blocks}
    found: list[FixedValue] = []
    for block in fixed.blocks:
        was, now = before.get(block.name, {}), leaves(dict(block.parameters))
        held = live.get(block.name, {})
        for path in [*now, *(p for p in was if p not in now)]:
            value = now.get(path, _GONE)
            if was.get(path, _GONE) == value:
                continue
            gone = value is _GONE
            found.append(
                FixedValue(
                    block=block.name,
                    kind=block.type,
                    path=path,
                    value=None if gone else cast(JsonValue, value),
                    removed=gone,
                    again=not gone and held.get(path, _GONE) == value,
                )
            )
    return found


CHECK: Final = re.compile(
    r"conditions\.conditions\[(\d+)\]\.(leftValue|rightValue|operator)(?:\.\w+)?$"
)
"""A condition of an IF or a Filter block: what it reads, what it compares with, and how."""
COMPARES: Final = frozenset({"n8n-nodes-base.if", "n8n-nodes-base.filter"})
OPERATION_WORDS: Final[Mapping[str, str]] = {
    "exists": "exists",
    "notExists": "does not exist",
    "empty": "is empty",
    "notEmpty": "is not empty",
    "equals": "is equal to",
    "notEquals": "is not equal to",
    "contains": "contains",
    "notContains": "does not contain",
    "startsWith": "starts with",
    "notStartsWith": "does not start with",
    "endsWith": "ends with",
    "notEndsWith": "does not end with",
    "gt": "is greater than",
    "lt": "is less than",
    "gte": "is greater than or equal to",
    "lte": "is less than or equal to",
    "after": "is after",
    "before": "is before",
    "afterOrEquals": "is after or equal to",
    "beforeOrEquals": "is before or equal to",
    "true": "is true",
    "false": "is false",
    "lengthEquals": "length is equal to",
    "lengthNotEquals": "length is not equal to",
    "lengthGt": "length is greater than",
    "lengthLt": "length is less than",
    "lengthGte": "length is greater than or equal to",
    "lengthLte": "length is less than or equal to",
}
"""A condition's comparison in the words n8n's editor shows for it."""
NAMED: Final[Mapping[str, Mapping[str, str]]] = {
    "CUSTOM.wabRead": {"place": "the place it reads"},
    "CUSTOM.wabProposeChange": {
        "place": "the place it proposes in",
        "title": "the title",
        "body": "the text",
        "subject": "the subject",
    },
    "CUSTOM.wabTell": {"what": "what it posts"},
    "CUSTOM.wabAgent": {"inputs": "the agent’s input"},
    "n8n-nodes-base.httpRequest": {
        "url": "the address",
        "queryParameters.parameters[].value": "a query value",
    },
    "n8n-nodes-base.github": {"owner": "the owner", "repository": "the repository"},
    "n8n-nodes-base.set": {"assignments.assignments[].value": "a field’s value"},
    "n8n-nodes-base.slack": {"text": "the message"},
}
"""Each setting a fix may change outside a condition, in plain words, by block type. A path
allows what is under it, as the runtime's MAY_CHANGE does. A test holds the two together."""


def _check(at: str) -> str:
    return "the check" if at == "0" else f"check {int(at) + 1}"


def setting_words(kind: str, path: str) -> str | None:
    """A setting a fix may change, in plain words, or None for one this list doesn't name."""
    if kind in COMPARES and (found := CHECK.match(path)) is not None:
        at, part = found.groups()
        return {
            "leftValue": f"what {_check(at)} reads",
            "rightValue": f"the value {_check(at)} compares with",
            "operator": _check(at),
        }[part]
    flat = re.sub(r"\[\d+\]", "[]", path)
    for named, words in NAMED.get(kind, {}).items():
        if flat == named or flat.startswith((f"{named}.", f"{named}[")):
            return words
    return None


def _name(value: FixedValue) -> str:
    """The setting as a line names it: its plain words, else the top of its path, as a change
    line names a setting it can't show."""
    words = setting_words(value.kind, value.path)
    if words is not None:
        return words
    top = re.split(r"[.\[]", value.path, maxsplit=1)[0]
    return "a setting" if not top or shaped_like_a_key(top) else cut(top, PATH_SHOWN)


def _shown(value: FixedValue) -> str | None:
    """The value as the line says it, only for a setting whose value is never secret: a
    condition's comparison, from n8n's own list, or a setting a change line may show
    (`SHOWN_SETTINGS`), an address as its host. None for every other, which may hold what a
    person typed, so the line names the setting and never shows it."""
    if value.kind in COMPARES and value.path.endswith(".operator.operation"):
        words = OPERATION_WORDS.get(str(value.value))
        return None if words is None else f"“{words}”"
    if not may_show(value.kind, value.path):
        return None
    if value.kind == "n8n-nodes-base.httpRequest" and value.path == "url":
        return host_of(value.value)
    return shown_value(value.path, value.value)


def _part(name: str, values: Sequence[FixedValue]) -> str:
    """What the fix set for one setting. A condition's comparison is several values, said as
    one: how it compares now."""
    if all(v.removed for v in values):
        return f"{name} was removed"
    said = next((v for v in values if v.path.endswith(".operator.operation")), values[-1])
    if said.kind == TELL_TYPE and said.path == "what" and said.value in TELL_WHAT:
        return f"it {TELL_WHAT[str(said.value)]}"
    shown = None if said.removed else _shown(said)
    if shown is None:
        return f"{name} changed"
    return f"{name} is {shown}{' again' if all(v.again for v in values) else ''}"


def fixed_lines(values: Sequence[FixedValue]) -> list[str]:
    """One line for each block the fix changed, in the order it changed them."""
    blocks: dict[str, dict[str, list[FixedValue]]] = {}
    for value in values:
        blocks.setdefault(value.block, {}).setdefault(_name(value), []).append(value)
    lines: list[str] = []
    for block, settings in blocks.items():
        parts = [_part(name, set_values) for name, set_values in settings.items()]
        extra = len(parts) - SETTINGS_SHOWN
        parts = parts[:SETTINGS_SHOWN]
        if extra > 0:
            parts.append(f"and {extra} more {'setting' if extra == 1 else 'settings'}")
        lines.append(f"Fix it for me changed “{block}”: {', '.join(parts)}.")
    return lines


def logged(values: Sequence[FixedValue]) -> str:
    """What the fix set, for the log line: each block and setting path, never a value."""
    return "; ".join(
        f"“{v.block}” {cut(v.path, PATH_SHOWN) if not shaped_like_a_key(v.path) else 'a setting'}"
        for v in values
    )
