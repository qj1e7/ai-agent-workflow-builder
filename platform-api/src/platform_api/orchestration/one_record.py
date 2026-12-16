"""The blocks code can count by: the operations of n8n's blocks that change one record for each
item, and the blocks that give out at most one item for each item they get (ADR 0070, section 5).
An Ask an Approver step with a number asks every time unless each block after it is here, since a
wrong entry would let a run go past the number with nobody asked. So the list is short, names exact
versions, and leaves out whatever is in doubt.

Each entry of `one_record.json` was read in n8n 2.42.6's own code. An operation, written
`resource.operation`, says:

- `makes`: `creates` when the block sends one request for each item, which makes one record. A
  block set to retry runs all its items again, so it can make a record twice and doesn't count then.
  `edits` when its requests go to the one record its settings name, so a retry changes nothing more.
- `address`: each setting n8n puts in the web address, the query string or the text of a GraphQL
  query, even when there is none. n8n escapes none of them, and `..` folds, so a Trello card delete
  with the id `../boards/1` deletes a board. `if_set` is one that has a safe default. A setting sent
  in a body, or as a GraphQL variable, can name one record only.

A block that passes items on gives each out at most once, by one exit. `keeps` says that it leaves
the item as it was, so `$json` after it still reads the step's item. `only` names the value a
setting must hold, and `unless` one that must be off, since it copies an item. `writes` says
that it could write to the item it gets. n8n hands that same item to other blocks, which could then
read another id from it than the one our API checked, so such a block never runs before a change
that reads its id from the items.

Left out on purpose, though they look like one record:

- Zendesk: an id holding `update_many.json?ids=` reaches many tickets.
- Trello's update of a card or a comment: it sends its text in the query string.
- GitLab: a line such as `/relate #1 #2` or `/move` in an issue's or a comment's text is a command.
- Airtable: its Typecast makes linked records too.
- ServiceNow's update of an incident, which can close its child incidents, and Asana's update of a
  task, which makes the next one when a repeating task is done.
- Deleting a Jira, Linear or Asana parent, or a ServiceNow record, since what is under it goes too.

tests/test_one_record.py holds the file to contracts/n8n/catalogue.json and to the image the code
was read in.
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from platform_api.orchestration.node_classes import expression
from platform_api.orchestration.node_risks import NODE_RISKS, Labelled
from platform_api.orchestration.version_digest import whole_numbers

LIST_FILE = Path(__file__).with_name("one_record.json")

_PLAIN_ID: Final = re.compile(r"[A-Za-z0-9_.-]{1,128}")


def plain_id(value: object) -> bool:
    """Whether n8n can put the value in a web address and reach only what it names: 1 to 128
    letters, digits, `_`, `.` and `-`, and never a `.` or `..` that folds the address. 12.0 is 12,
    as n8n writes it and the run digest reads it."""
    value = whole_numbers(value)
    if isinstance(value, bool) or not isinstance(value, str | int):
        return False
    text = str(value)
    return _PLAIN_ID.fullmatch(text) is not None and text != "." and ".." not in text


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    makes: Literal["creates", "edits"]
    address: tuple[str, ...]
    if_set: tuple[str, ...] = ()

    def unfolded(self, parameters: Mapping[str, object]) -> dict[str, object]:
        """Each setting n8n puts in an address, with what is written there. One with a safe default
        is left out when it isn't set."""
        written = {path: _written(parameters, path) for path in (*self.address, *self.if_set)}
        return {p: v for p, v in written.items() if p in self.address or v not in (None, "")}


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    versions: tuple[float, ...] = Field(min_length=1)

    def of(self, version: object) -> bool:
        return not isinstance(version, bool) and version in self.versions


class Change(_Entry):
    operations: dict[str, Operation]


class Passes(_Entry):
    keeps: bool
    writes: bool = False
    only: dict[str, str] = Field(default_factory=dict[str, str])
    unless: tuple[str, ...] = ()


class OneRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    changes: dict[str, Change]
    passes: dict[str, Passes]

    def changing(
        self, node_type: str, version: object, parameters: Mapping[str, object]
    ) -> Operation | None:
        """What the block, as it is written, does to one record for each item, or None when code
        can't show that it changes only one."""
        entry = self.changes.get(node_type)
        if entry is None or not entry.of(version):
            return None
        labelled = NODE_RISKS.types.get(node_type)
        if not isinstance(labelled, Labelled):
            return None
        resource = _picked(parameters, "resource", labelled.default)
        if resource is None or resource not in labelled.picks:
            return None
        operation = _picked(parameters, "operation", labelled.picks[resource].default)
        return None if operation is None else entry.operations.get(f"{resource}.{operation}")

    def passing(
        self, node_type: str, version: object, parameters: Mapping[str, object]
    ) -> Passes | None:
        """The block's entry when, as it is written, it gives out at most one item for each it
        gets."""
        entry = self.passes.get(node_type)
        if (
            entry is not None
            and entry.of(version)
            and all(parameters.get(name, value) == value for name, value in entry.only.items())
            and all(_written(parameters, path) in (None, False) for path in entry.unless)
        ):
            return entry
        return None


def _picked(
    parameters: Mapping[str, object], name: str, default: str | tuple[str, ...]
) -> str | None:
    """What a setting picks, or n8n's default when it is left out. None when an expression picks
    it, or when versions differ in their default."""
    value = parameters.get(name, default)
    return value if isinstance(value, str) and expression(value) is None else None


def _written(parameters: Mapping[str, object], path: str) -> object:
    """What is written at a dotted path: a resource locator's own value, or whatever stands around
    the setting when that isn't a group of settings, such as an expression for all of them."""
    holder, _, name = path.rpartition(".")
    around: object = _written(parameters, holder) if holder else parameters
    if not isinstance(around, Mapping):
        return around
    value = cast(Mapping[str, object], around).get(name)
    if isinstance(value, Mapping):
        group = cast(Mapping[str, object], value)
        return group.get("value") if "__rl" in group else group
    return value


ONE_RECORD = OneRecord.model_validate_json(LIST_FILE.read_bytes())
