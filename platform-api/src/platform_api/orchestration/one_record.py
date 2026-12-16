"""The blocks code can count by: the operations of n8n's blocks that change one record for each
item, and the blocks that give out at most one item for each item they get (ADR 0070, section 5).
An Ask an Approver step with a number asks every time unless each block after it is here, since a
wrong entry would let a run go past the number with nobody asked. So the list is short, names exact
versions, and leaves out whatever is in doubt.

Each entry of `one_record.json` was read in n8n 2.42.6's own code:

- `creates`: the block sends one request for each item, which makes one record. A block set to
  retry runs all its items again, so it can make a record twice and doesn't count then.
- `edits`: it sends its requests to the one record its setting names, so a retry changes nothing
  more.
- `passes`: it gives each item out at most once, by one exit. `only` names the value a setting must
  hold, and `unless` a setting that must be off, since it copies an item.

Left out on purpose, though they look like one record: Zendesk's update and delete, since an id
holding "update_many.json?ids=" reaches many tickets. Airtable, since its Typecast can make linked
records too. Deleting a Jira, Linear or Asana parent, or a ServiceNow record, since what is under it
can go too.

tests/test_one_record.py holds the file to contracts/n8n/catalogue.json and to the image the code
was read in.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from platform_api.orchestration.node_classes import expression
from platform_api.orchestration.node_risks import NODE_RISKS, Labelled

type Makes = Literal["creates", "edits"]

LIST_FILE = Path(__file__).with_name("one_record.json")


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    versions: tuple[float, ...] = Field(min_length=1)

    def of(self, version: object) -> bool:
        return not isinstance(version, bool) and version in self.versions


class Change(_Entry):
    """What one of n8n's blocks does to one record for each item: its operations by resource."""

    creates: dict[str, tuple[str, ...]] = Field(default_factory=dict[str, tuple[str, ...]])
    edits: dict[str, tuple[str, ...]] = Field(default_factory=dict[str, tuple[str, ...]])

    @property
    def operations(self) -> dict[tuple[str, str], Makes]:
        sides: tuple[tuple[Makes, dict[str, tuple[str, ...]]], ...] = (
            ("creates", self.creates),
            ("edits", self.edits),
        )
        return {(r, o): makes for makes, by in sides for r, names in by.items() for o in names}

    @model_validator(mode="after")
    def _once(self) -> Change:
        if len(self.operations) != sum(
            len(names) for by in (self.creates, self.edits) for names in by.values()
        ):
            raise ValueError("an operation is listed twice")
        return self


class Passes(_Entry):
    only: dict[str, str] = Field(default_factory=dict[str, str])
    unless: tuple[str, ...] = ()


class OneRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    changes: dict[str, Change]
    passes: dict[str, Passes]

    def change(
        self, node_type: str, version: object, parameters: Mapping[str, object]
    ) -> Makes | None:
        """How the block, as it is written, changes one record for each item, or None when code
        can't show that it does."""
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
        return None if operation is None else entry.operations.get((resource, operation))

    def passes_one(self, node_type: str, version: object, parameters: Mapping[str, object]) -> bool:
        """Whether the block, as it is written, gives out at most one item for each it gets."""
        entry = self.passes.get(node_type)
        return (
            entry is not None
            and entry.of(version)
            and all(parameters.get(name, value) == value for name, value in entry.only.items())
            and all(_off(parameters, path) for path in entry.unless)
        )


def _picked(
    parameters: Mapping[str, object], name: str, default: str | tuple[str, ...]
) -> str | None:
    """What a setting picks, or n8n's default when it is left out. None when an expression picks
    it, or when versions differ in their default."""
    value = parameters.get(name, default)
    return value if isinstance(value, str) and expression(value) is None else None


def _off(parameters: Mapping[str, object], path: str) -> bool:
    """A switch at a dotted path is off or left out. An expression there, or around it, could turn
    it on."""
    here: object = parameters
    for name in path.split("."):
        if not isinstance(here, Mapping):
            return False
        here = here.get(name)  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
        if here is None or here is False:
            return True
    return False


ONE_RECORD = OneRecord.model_validate_json(LIST_FILE.read_bytes())
