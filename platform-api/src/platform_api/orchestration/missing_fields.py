"""Fields a run's steps named that the data they read didn't have.

n8n reads a field an item doesn't have as `undefined` and goes on. A condition then takes a branch
nobody meant, and a ticket reads "New release undefined". So the platform reads n8n's record of
the run and finds each setting that names such a field.

A field is missing when the step's items hold data and none of them has it. One item that has it is
enough, since a list often mixes items. A field that is there and empty isn't missing. A setting
that says what to do without the field, as `$json.name ?? 'no name'` or an "exists" condition does,
is left alone. An "is empty" condition asks about the field's value, so it needs the field. Anything
this can't read for certain is left alone too, so it never stops a run on a guess.
"""

import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

_STRING: Final = r"""(?:'[^'\\\n]*'|"[^"\\\n]*")"""
_KEY: Final = rf"""(?:\.[A-Za-z_$][\w$]*(?![\w$]|\s*\()|\[\s*(?:{_STRING}|\d+)\s*\])"""
_ONE_ITEM: Final = r"(?:item|first\(\)|last\(\)|all\(\)\[\d+\])"
_REFERENCE: Final = re.compile(
    rf"(?<![\w$.])(?:(?P<own>\$json|\$input\.{_ONE_ITEM}\.json)"
    rf"|\$\(\s*(?P<block>{_STRING})\s*\)\.{_ONE_ITEM}\.json"
    rf"|\$node\[\s*(?P<node>{_STRING})\s*\]\.json)"
    rf"(?P<path>{_KEY}+)"
    rf"|{_STRING}"
)
"""A field of an item, named from the step's own input or from another block's output. The last
branch takes a quoted text whole, so a field inside one is never read as a reference. A key that is
called, as `.toUpperCase()` is, ends the path."""
_KEYS: Final = re.compile(_KEY)
_DOES_WITHOUT: Final = re.compile(
    r"\?|\|\||&&|!(?!=)|\b(?:typeof|undefined|null|in|try|Boolean)\b"
    r"|(?i:\b(?:is_?empty|is_?not_?empty|if_?empty|is_?blank|has_?field|\$if)\b)|\$if\b"
)
"""What an expression holds when it says what to do without a field."""
_ABOUT_ABSENCE: Final = frozenset({"exists", "notExists"})
"""The comparisons of n8n's conditions that ask whether a field is there."""
_ONLY_ON_FAILURE: Final = "error"
"""The field a block that goes on past its failure puts on an item, so it is absent when all is
well."""


@dataclass(frozen=True)
class MissingField:
    block: str
    """The step whose setting names the field."""
    field: str
    """The field, by its path, such as tag_name or release.tag_name. It comes from the setting,
    never from the data."""
    source: str
    """The block whose items the step read."""


type _Items = Sequence[Mapping[str, Any]]


@dataclass(frozen=True)
class _Reference:
    block: str | None
    """The block it names, or None for the step's own input."""
    path: tuple[str | int, ...]


def missing_fields(
    workflow: Mapping[str, Any],
    data: Mapping[str, Any],
    *,
    now_at: str | None = None,
) -> tuple[MissingField, ...]:
    """Each field the blocks that ran named and their data didn't have, in the workflow's order,
    from the execution's `workflowData` and `data`. `now_at` is the block that runs now, which is
    read by the input n8n holds for it. A test run uses a block's pinned output in place of running
    it, and n8n keeps the pins it used beside the results. That output is made up, so nothing read
    from such a block, or from a block after it, is judged."""
    result = _map(data.get("resultData"))
    run = _Run(_map(result.get("runData")), _map(result.get("pinData")))
    found: list[MissingField] = []
    for node in _maps(workflow.get("nodes")):
        name = node.get("name")
        if not isinstance(name, str) or node.get("disabled") is True:
            continue
        runs_now = name == now_at
        if runs_now:
            read = _held_for(data, name)
        elif name in run.ran:
            read = run.read_by(name)
        else:
            continue
        for reference in dict.fromkeys(_references(node.get("parameters"))):
            sources = read if reference.block is None else {reference.block: None}
            items: list[Mapping[str, Any]] = []
            for source, own in sources.items():
                if source in run.made_up:
                    items = []
                    break
                items.extend(run.output_of(source) if own is None else own)
            # An empty item is a block's "found nothing". A step that decides on it may go on,
            # and the one whose words leave the run may not.
            held = items if runs_now else [item for item in items if _says_something(item)]
            if field := _absent(reference.path, held):
                found.append(MissingField(name, field, next(iter(sources))))
    return tuple(dict.fromkeys(found))


class _Run:
    """The blocks that ran, with what each read and put out."""

    def __init__(self, run_data: Mapping[str, Any], pinned: Collection[str]) -> None:
        self.ran = {name: _maps(tries) for name, tries in run_data.items()}
        self.made_up = set(pinned)
        grew = True
        while grew:
            after = {
                name
                for name in self.ran.keys() - self.made_up
                if any(source in self.made_up for source, _, _ in self._links(name))
            }
            self.made_up |= after
            grew = bool(after)

    def _links(self, name: str) -> Iterator[tuple[str, int, int]]:
        for given in self.ran[name]:
            for link in _maps(given.get("source")):
                if isinstance(source := link.get("previousNode"), str):
                    yield source, _int(link, "previousNodeOutput"), _int(link, "previousNodeRun")

    def read_by(self, name: str) -> dict[str, _Items | None]:
        read: dict[str, list[Mapping[str, Any]]] = {}
        for source, output, at in self._links(name):
            tries = self.ran.get(source, ())
            items = _outputs(tries[at]) if at < len(tries) else []
            read.setdefault(source, []).extend(items[output] if output < len(items) else ())
        return {**read}

    def output_of(self, name: str) -> list[Mapping[str, Any]]:
        return [i for given in self.ran.get(name, ()) for items in _outputs(given) for i in items]


def _held_for(data: Mapping[str, Any], name: str) -> dict[str, _Items | None]:
    """The input n8n holds for the block it runs now, the head of the stack it saved."""
    stack = _maps(_map(data.get("executionData")).get("nodeExecutionStack"))
    if not stack or _map(stack[0].get("node")).get("name") != name:
        return {}
    links = _maps(_map(stack[0].get("source")).get("main"))
    source = links[0].get("previousNode") if links else None
    if not isinstance(source, str):
        return {}
    return {source: [item for items in _outputs(stack[0]) for item in items]}


def _outputs(given: Mapping[str, Any]) -> list[list[Mapping[str, Any]]]:
    outputs: object = _map(given.get("data")).get("main")
    return [
        [_map(item.get("json")) for item in _maps(items)]
        for items in (cast(list[object], outputs) if isinstance(outputs, list) else [])
    ]


def _says_something(item: Mapping[str, Any]) -> bool:
    """Not an empty item, nor one that only passes on a block's failure."""
    return bool(item.keys() - {_ONLY_ON_FAILURE})


def _absent(path: tuple[str | int, ...], items: _Items) -> str | None:
    """The path up to the first key no item has, or None when an item has the field, or there is
    no item to tell from."""
    furthest = 0
    for item in items:
        missed = _missed_at(path, item)
        if missed is None:
            return None
        furthest = max(furthest, missed)
    if not items:
        return None
    return ".".join(str(key) for key in path[: furthest + 1])


def _missed_at(path: tuple[str | int, ...], item: Mapping[str, Any]) -> int | None:
    """Where the path names a key the item's data doesn't have. None when it has them all, or the
    path goes on past a value that holds no keys, such as an empty one."""
    at: object = item
    for index, key in enumerate(path):
        if not isinstance(at, Mapping):
            return None
        held = cast(Mapping[str, object], at)
        if key not in held:
            return index
        at = held[cast(str, key)]
    return None


def _references(value: object) -> Iterator[_Reference]:
    if isinstance(value, str):
        if value.startswith("="):
            for code in _templates(value):
                yield from _named_in(code)
    elif isinstance(value, Mapping):
        given = cast(Mapping[str, object], value)
        if not _asks_whether_there(given):
            for held in given.values():
                yield from _references(held)
    elif isinstance(value, list):
        for held in cast(list[object], value):
            yield from _references(held)


def _templates(text: str) -> Iterator[str]:
    """The code between each pair of double braces."""
    at = text.find("{{")
    while at >= 0 and (end := text.find("}}", at)) >= 0:
        yield text[at + 2 : end]
        at = text.find("{{", end)


def _named_in(code: str) -> Iterable[_Reference]:
    if _DOES_WITHOUT.search(re.sub(_STRING, "''", code)):
        return
    for found in _REFERENCE.finditer(code):
        if found.group("path") is None:
            continue
        block = found.group("block") or found.group("node")
        path = _path(found.group("path"))
        if path[0] != _ONLY_ON_FAILURE:
            yield _Reference(None if block is None else block[1:-1], path)


def _path(text: str) -> tuple[str | int, ...]:
    keys: list[str | int] = []
    for key in _KEYS.findall(text):
        inside = key[1:] if key.startswith(".") else key[1:-1].strip()
        if key.startswith("["):
            keys.append(int(inside) if inside.isdigit() else inside[1:-1])
        else:
            keys.append(inside)
    return tuple(keys)


def _asks_whether_there(condition: Mapping[str, object]) -> bool:
    return _map(condition.get("operator")).get("operation") in _ABOUT_ABSENCE


def _int(link: Mapping[str, Any], key: str) -> int:
    value = link.get(key)
    return value if isinstance(value, int) and value > 0 else 0


def _map(value: object) -> Mapping[str, Any]:
    return cast(Mapping[str, Any], value) if isinstance(value, Mapping) else {}


def _maps(value: object) -> list[Mapping[str, Any]]:
    listed = cast(list[object], value) if isinstance(value, list) else []
    return [cast(Mapping[str, Any], each) for each in listed if isinstance(each, Mapping)]
