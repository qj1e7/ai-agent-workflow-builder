"""What each operation of each of n8n's blocks risks, as `node_risks.json` labels it (ADR 0070,
section 2). A person reads what the operation does and gives it one label:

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
the versions that read it. `fields` names what else in an operation deletes or changes access, such
as Clear Namespace before an insert. A trigger isn't listed, as it only starts runs.

tests/test_node_risks.py holds the file to contracts/n8n/catalogue.json, which pack smoke holds to
the image, so a new n8n version can't add an operation nobody labelled.
"""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from platform_api.orchestration.n8n_blocks import TOOL_SUFFIXES
from platform_api.orchestration.node_classes import expression

type Label = Literal["delete", "access", "change", "other"]
type HighRisk = Literal["delete", "access"]

RISKS_FILE = Path(__file__).with_name("node_risks.json")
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
    fields: dict[str, dict[str, HighRisk]] = Field(default_factory=dict[str, dict[str, HighRisk]])
    """By resource and operation, as `project.update`: each field, by its dotted path."""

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
        when nothing is picked, or an expression picks only the resource, any of them that is high
        risk counts."""
        entry = self._entry(node_type)
        if entry is None:
            return "other"
        if isinstance(entry, str):
            return entry
        if entry.label is not None:
            return _worst([entry.label, *_by_fields(entry, ".", parameters)])
        return _worst(
            label
            for resource in _resources(entry, parameters)
            for label in _by_resource(entry, resource, version, parameters)
        )

    def _entry(self, node_type: str) -> Label | Labelled | None:
        if (entry := self.types.get(node_type)) is not None:
            return entry
        for suffix in TOOL_SUFFIXES:
            if node_type.endswith(suffix):
                return self.types.get(node_type.removesuffix(suffix))
        return None


def _resources(entry: Labelled, parameters: Mapping[str, object]) -> Iterable[str]:
    """The resources a block may act on. One that has none reads no such parameter, so whatever
    stands there hides nothing."""
    if entry.picks.keys() == {""}:
        return [""]
    return _picked(parameters, "resource", entry.default) or entry.picks


def _by_resource(
    entry: Labelled, resource: str, version: object, parameters: Mapping[str, object]
) -> list[Label]:
    """Some blocks, such as AWS Transcribe, name a resource and list their operations under
    none, so what a resource doesn't list is looked for there. n8n sends an HTTP method in
    whatever case it is written."""
    offers = [(r, picks) for r in (resource, "") if (picks := entry.picks.get(r)) is not None]
    named: dict[str, tuple[str, Label]] = {
        name.casefold(): (f"{r}.{name}", label)
        for r, picks in reversed(offers)
        for name, label in picks.labels
    }
    found: list[Label] = []
    for by in entry.reads(version) if offers else ():
        for operation in _picked(parameters, by, offers[0][1].default):
            if (picked := named.get(operation.casefold())) is not None:
                pick, label = picked
                found.append(label)
                found += _by_fields(entry, pick, parameters)
    return found


def _by_fields(entry: Labelled, pick: str, parameters: Mapping[str, object]) -> list[Label]:
    found: list[Label] = []
    for path, label in entry.fields.get(pick, {}).items():
        value = at(parameters, path)
        if label == "delete" and expression(value) is not None:
            found.append("other")
        elif _sets(value, path, label):
            found.append(label)
    return found


def _sets(value: object, path: str, label: HighRisk) -> bool:
    """Whether a field does what its label says. A delete is a switch that is on. A field for
    access inside a collection is there only when a person added it, and off takes access away, so
    it counts too. n8n may save one at the top of a block whatever it says."""
    if value in (None, "", {}, []):
        return False
    return value is not False or (label == "access" and "." in path)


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
