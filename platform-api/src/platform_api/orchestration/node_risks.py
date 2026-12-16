"""What each operation of each of n8n's blocks risks, as `node_risks.json` labels it (ADR 0070,
section 2). AI read what each one does and gave it one label, and a person checks the ones that
matter most:

- `delete`: a record, a file or what a store holds is gone, or in the trash.
- `access`: it changes who has access: an account of the system, a member, a role, a share or a
  permission, added, changed or removed.
- `change`: it makes, edits, sends, moves or archives something, or puts a mark such as a tag, a
  star or a place on a mailing list on or off.
- `other`: neither, or what it does depends on what is written in it, such as a SQL query. Most of
  these only read, but nobody has held them to the class file's rules, so this label never says so.

In doubt between two, it takes the one listed first. The labels live beside the class file
(`node_classes.json`) and not in it: the class file alone says what only reads, and a label here
never lets a block run in a test run or go live without an Approver.

The file lists each type under its name, as one label, or with `picks`: each resource ("" for none)
with its default operation, and its operations by label. `default` is the resource n8n takes when
none is written. A default that differs by version lists each one, and n8n has a few that name
nothing it offers. `by` names the parameter that picks, when it isn't `operation`, or each one with
the versions that read it. A trigger isn't listed, as it only starts runs.

`fields` names the settings beside an operation that delete or change access. One with a label
counts whenever it is set, such as who may see a project that exists. One with labels by value
counts as its value says, such as Clear Namespace when it is on. It names every value n8n offers,
and any other counts as the strictest of them, since some blocks take one written another way, such
as S3's `public-read` for `publicRead`. On something new, a setting
counts only when it opens it to the outside or shares it, since nobody had access before.

Some settings pick from a list the system holds, such as ServiceNow's tables or Gmail's labels, so
n8n names no values. The file then names some, and `*` is every other. For labels and folders it
names the trash. For tables it names the ordinary ones, so one nobody thought of counts as a change
to access. A name may hold a pattern, such as a folder inside Deleted Items.

tests/test_node_risks.py holds the file to contracts/n8n/catalogue.json, which pack smoke holds to
the image, so a new n8n version can't add an operation nobody labelled.
"""

from collections.abc import Iterable, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal, cast
from urllib.parse import unquote

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from platform_api.orchestration.n8n_blocks import TOOL_SUFFIXES
from platform_api.orchestration.node_classes import expression

type Label = Literal["delete", "access", "change", "other"]
type HighRisk = Literal["delete", "access"]

RISKS_FILE = Path(__file__).with_name("node_risks.json")
REST = "*"
"""Every value of a system's own list that the file doesn't name."""
CUSTOM_CALL = "__CUSTOM_API_CALL__"
"""What n8n adds to the operations of a block with a key: a request the person writes."""


class Picks(BaseModel):
    """One resource's operations, by label."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    default: str | tuple[str, ...]
    delete: tuple[str, ...] = ()
    access: tuple[str, ...] = ()
    change: tuple[str, ...] = ()
    other: tuple[str, ...] = ()

    @property
    def labels(self) -> list[tuple[str, Label]]:
        return [
            *((name, "delete") for name in self.delete),
            *((name, "access") for name in self.access),
            *((name, "change") for name in self.change),
            *((name, "other") for name in self.other),
        ]

    @model_validator(mode="after")
    def _once(self) -> Picks:
        names = [name for name, _ in self.labels]
        if len(set(names)) != len(names):
            raise ValueError("an operation is labelled twice")
        return self


class Labelled(BaseModel):
    """A type with operations, or with fields that delete or change access."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    label: Label | None = None
    by: str | dict[str, tuple[float, ...]] = "operation"
    default: str | tuple[str, ...] = ""
    picks: dict[str, Picks] = Field(default_factory=dict[str, Picks])
    fields: dict[str, dict[str, HighRisk | dict[str, Label]]] = Field(
        default_factory=dict[str, dict[str, HighRisk | dict[str, Label]]]
    )
    """By resource and operation, as `project.update`: each setting, by its dotted path, with its
    label, or a label for each value. A switch names only `true`."""

    @model_validator(mode="after")
    def _whole(self) -> Labelled:
        if (self.label is None) != bool(self.picks):
            raise ValueError("a type has one label, or picks, never both")
        return self

    def reads(self, version: object) -> tuple[str, ...]:
        """The parameters a block of this version picks by: every one, for a version nobody
        listed."""
        if isinstance(self.by, str):
            return (self.by,)
        return tuple(name for name, versions in self.by.items() if version in versions) or tuple(
            self.by
        )


class NodeRisks:
    def __init__(self, types: Mapping[str, Label | Labelled]) -> None:
        self.types = dict(types)

    @classmethod
    def read(cls, path: Path = RISKS_FILE) -> NodeRisks:
        return cls(_FILE.validate_json(path.read_bytes()))

    def label(self, node_type: str, version: object, parameters: Mapping[str, object]) -> Label:
        """What a block risks as it is written. `other` too for a type or an operation the file
        doesn't list, and for one an expression picks, since code can't tell what either does. A
        tool n8n makes of a block does what that block does. Where versions differ in what they do
        when nothing is picked, any of them that is high risk counts."""
        entry = self._entry(node_type)
        if entry is None:
            return "other"
        if isinstance(entry, str):
            return entry
        if entry.label is not None:
            return _worst([entry.label, *_by_fields(entry, ".", parameters)])
        return _worst(_by_operation(entry, version, parameters))

    def _entry(self, node_type: str) -> Label | Labelled | None:
        if (entry := self.types.get(node_type)) is not None:
            return entry
        for suffix in TOOL_SUFFIXES:
            if node_type.endswith(suffix):
                return self.types.get(node_type.removesuffix(suffix))
        return None


def _by_operation(
    entry: Labelled, version: object, parameters: Mapping[str, object]
) -> list[Label]:
    """The label of what the block is set to do, and of each setting beside it. Some blocks, such
    as AWS Transcribe, name a resource and list their operations under none. An operation the
    resource doesn't offer, or beside one an expression picks, counts as any resource's that does,
    and so does a default, so nothing written in `resource` hides a delete."""
    found: list[Label] = []
    for resource in _picked(parameters, "resource", entry.default) or [""]:
        own = [r for r in (resource, "") if r in entry.picks]
        default = (
            entry.picks[own[0]].default
            if own
            else tuple(d for picks in entry.picks.values() for d in _listed(picks.default))
        )
        for by in entry.reads(version):
            for operation in _picked(parameters, by, default):
                offered = _offered(entry, own, operation)[:1]
                if not offered and (not own or parameters.get(by) is not None):
                    offered = _offered(entry, entry.picks, operation)
                for pick, label in offered:
                    found.append(label)
                    found += _by_fields(entry, pick, parameters)
    return found


def _offered(entry: Labelled, resources: Iterable[str], operation: str) -> list[tuple[str, Label]]:
    """The operation in each of these resources that offers it. n8n sends an HTTP method in
    whatever case it is written."""
    return [
        (f"{resource}.{name}", label)
        for resource in resources
        for name, label in entry.picks[resource].labels
        if name.casefold() == operation.casefold()
    ]


def _by_fields(entry: Labelled, pick: str, parameters: Mapping[str, object]) -> list[Label]:
    found: list[Label] = []
    for path, label in entry.fields.get(pick, {}).items():
        value = at(parameters, path)
        if _hidden(parameters, path):
            found.append("other")
        elif value in (None, "", {}, []):
            continue
        elif isinstance(label, str):
            found.append(label)
        elif REST in label:
            several = cast(list[object], value) if isinstance(value, list) else [value]
            found.extend(_in_a_list(label, each) for each in several)
        elif expression(value) is not None:
            found.append("other")
        elif "true" in label:
            if value:
                found.append(label["true"])
        else:
            found.append(label.get(_written(value)) or _worst(label.values()))
    return found


def _in_a_list(labels: Mapping[str, Label], value: object) -> Label:
    """The label of what a setting picks from a system's own list. n8n may keep the name it showed
    beside the value, which can only add a risk, as an Outlook folder's id says nothing. A value
    an expression picks is none the file names."""
    shown: object = None
    if isinstance(value, Mapping) and "__rl" in value:
        kept = cast(Mapping[str, object], value)
        value, shown = kept.get("value"), kept.get("cachedResultName")
    if value in (None, ""):
        return "other"
    if not isinstance(value, str) or expression(value) is not None:
        return _worst(["other", labels[REST]])
    name = _named(labels, shown) if isinstance(shown, str) else None
    return name if name in ("delete", "access") else _named(labels, value) or labels[REST]


def _named(labels: Mapping[str, Label], value: str) -> Label | None:
    """The label the file gives this value by name, read as a web address would be."""
    written = unquote(value).strip().casefold()
    for name, label in labels.items():
        if name != REST and fnmatchcase(written, name):
            return label
    return None


def _written(value: object) -> str:
    """A setting's value as the file writes it. n8n takes 1.0 as 1."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).casefold()


def _hidden(parameters: Mapping[str, object], path: str) -> bool:
    """Whether something else, such as an expression, stands where the settings around this one
    do, so code can't tell what they hold."""
    holder = path.rpartition(".")[0]
    if not holder:
        return False
    around = at(parameters, holder)
    return not (around is None or isinstance(around, Mapping)) or _hidden(parameters, holder)


def at(parameters: Mapping[str, object], path: str) -> object:
    """The value at a dotted path into a block's parameters."""
    first, _, rest = path.partition(".")
    value = parameters.get(first)
    if not rest:
        return value
    return at(cast(Mapping[str, object], value), rest) if isinstance(value, Mapping) else None


def _picked(
    parameters: Mapping[str, object], name: str, default: str | tuple[str, ...]
) -> Sequence[str]:
    """What a parameter picks, or n8n's defaults when it is left out, as n8n leaves out a default.
    Nothing when an expression picks it, or when it isn't text."""
    value = parameters.get(name)
    if value is None:
        return _listed(default)
    return [value] if isinstance(value, str) and expression(value) is None else []


def _listed(default: str | tuple[str, ...]) -> tuple[str, ...]:
    return (default,) if isinstance(default, str) else default


def _worst(labels: Iterable[Label]) -> Label:
    """The one label they all have, or the high risk one among them. `other` when they differ any
    other way, or there are none."""
    found = set(labels)
    if "delete" in found:
        return "delete"
    if "access" in found:
        return "access"
    return found.pop() if len(found) == 1 else "other"


_FILE: TypeAdapter[dict[str, Label | Labelled]] = TypeAdapter(dict[str, Label | Labelled])
NODE_RISKS = NodeRisks.read()
