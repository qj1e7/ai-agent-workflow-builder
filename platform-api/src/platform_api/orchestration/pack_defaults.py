"""The parameters of our node pack's blocks and their defaults, as n8n-node-pack declares them, and
each block's parameters as n8n runs it.

n8n's editor leaves every parameter at its default out as it saves, so a block read back from n8n
can hold fewer parameters than the platform laid out: a Read with only its place, a Tell with none.
n8n runs a block with each parameter it shows at its default where the block leaves it out, so
every reader of our blocks reads them that way. A parameter n8n doesn't show is left as it is:
n8n ignores it, and keeping it keeps a change to it a change.

tests/test_pack_defaults.py keeps the table true to contracts/n8n/catalogue.json, which is made
from what n8n serves of the pack, and to n8n's own code (tests/golden/pack_saves.json).

Pure."""

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, cast

from pydantic import JsonValue


@dataclass(frozen=True)
class Declared:
    """One parameter a block of the pack declares."""

    name: str
    default: JsonValue
    shown_when: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    """n8n shows it only while each parameter named holds one of these values."""
    groups: Mapping[str, tuple[Declared, ...]] = field(
        default_factory=dict[str, tuple["Declared", ...]]
    )
    """A fixed collection's groups, each with the fields its items hold."""


PACK: Mapping[str, tuple[Declared, ...]] = {
    "CUSTOM.wabStartFromPortal": (),
    "CUSTOM.wabRecordTheRun": (),
    "CUSTOM.wabRead": (
        Declared("source", "github_releases"),
        Declared("place", ""),
        Declared("query", "", shown_when={"source": ("jira_tickets",)}),
    ),
    "CUSTOM.wabAgent": (
        Declared("agent", ""),
        Declared("inputs", {}, groups={"input": (Declared("name", ""), Declared("value", ""))}),
    ),
    "CUSTOM.wabProposeChange": (
        Declared("action", ""),
        Declared("place", ""),
        Declared("title", ""),
        Declared("body", ""),
        Declared("subject", ""),
    ),
    "CUSTOM.wabAskForYes": (Declared("approvers", 1), Declared("askAbove", 0)),
    "CUSTOM.wabMakeApprovedChanges": (),
    "CUSTOM.wabTell": (Declared("where", "channel"), Declared("what", "result")),
    "CUSTOM.wabReportFailure": (),
}
"""Every block of the pack, by its type in n8n, each in its one version."""


def parameters_as_n8n_runs(node_type: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """The parameters of one of our blocks with each one n8n shows at its default where the
    block leaves it out, in every item of a fixed collection too. Any other block's as given."""
    declared = PACK.get(node_type)
    return dict(parameters) if declared is None else _filled(declared, parameters)


def _filled(declared: tuple[Declared, ...], given: Mapping[str, Any]) -> dict[str, Any]:
    filled = dict(given)
    for parameter in declared:
        value = filled.get(parameter.name)
        if parameter.name not in filled:
            if all(filled.get(name) in values for name, values in parameter.shown_when.items()):
                filled[parameter.name] = deepcopy(parameter.default)
        elif parameter.groups and isinstance(value, dict):
            groups = cast(dict[str, Any], value)
            filled[parameter.name] = {
                group: _items(parameter.groups.get(group, ()), items)
                for group, items in groups.items()
            }
    return filled


def _items(fields: tuple[Declared, ...], items: Any) -> Any:
    """A fixed collection group's items, one or a list of them, each with its fields filled."""
    if isinstance(items, dict):
        return _filled(fields, cast(dict[str, Any], items))
    if isinstance(items, list):
        return [_items(fields, item) for item in cast(list[Any], items)]
    return items
