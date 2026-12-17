"""What a version's risks were in the last approved version (ADR 0074, section 2). Each reason and
each risk note is new, or was there too with what changed around it: the step itself, a step or a
link that leads to it, or the address, the account or the key of a system any of them uses. What
the records miss is said and never read as unchanged. Code compares the stored versions and the
deploy records, never a model. The level and the number of Approvers aren't worked out here.
Pure."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal

from platform_api.builder.deploys import (
    APPROVED_JIRA,
    TELL_SYSTEMS,
    Deploy,
    Described,
    SystemPlace,
    tell_mark,
)
from platform_api.builder.explain import ExplainFlag, ExplainTouch
from platform_api.builder.versions import (
    Link,
    as_n8n_runs,
    key_ids,
    links_of,
    paired_blocks,
    settings_that_differ,
    written,
)
from platform_api.orchestration import (
    Block,
    Flow,
    Reason,
    RenewalUnsure,
    RiskLevel,
    Save,
    SaveNotRead,
    read_flow,
    risk_of,
    risks_of_blocks,
    systems_keyed,
)

type Part = Literal["address", "account", "key", "flow"]
type Change = tuple[str, Part]
"""One part of a system's place, with the system as the workflow report names it."""

NO_NAME: Final = ""
"""The system of a step that uses a key, when code can't tell which system the key is for."""
LEVELS: Final[tuple[RiskLevel, ...]] = ("reads_and_reports", "normal", "high")


@dataclass(frozen=True)
class Was:
    """The last approved version had it too."""

    moved: tuple[Change, ...] = ()
    unsure: tuple[Change, ...] = ()
    """What the records miss, so code can't tell if it is the same."""
    itself: bool = False
    """The step runs another way than it did."""
    step_before: bool = False
    """A step or a link that leads to it changed."""
    settings: tuple[str, ...] = ()
    """Each setting of the workflow that changed, in plain words."""
    workflow: bool = False
    """For a note about the whole workflow: something in it changed."""


@dataclass(frozen=True)
class New:
    pass


@dataclass(frozen=True)
class NotKnown:
    """The old record doesn't say, so the card claims nothing."""


type Then = Was | New | NotKnown


@dataclass(frozen=True)
class RiskSince:
    kept: RiskLevel | None
    """The level the last approved version's record kept, or None when it kept none."""
    today: RiskLevel
    """That version's level by today's labels."""
    reasons: tuple[Then, ...]
    """For each of the request's reasons, in its order."""
    notes: tuple[Then, ...]
    """For each of the report's risk notes, in its order."""

    @property
    def counts_higher(self) -> bool:
        return self.kept is not None and LEVELS.index(self.today) > LEVELS.index(self.kept)


@dataclass(frozen=True)
class KeySaves:
    """What the settings history says of keys since the last approved version was pressed."""

    saves: Sequence[Save]
    not_noted: Collection[str]
    """Each system whose new key nothing notes."""
    without_key: Collection[str] = ()
    """Each system the platform reads with no key now, so it signs in as no account."""

    def until(self, at: datetime | None) -> KeySaves:
        """Without what was saved after the last answer, which no Approver read."""
        if at is None:
            return self
        later = {save.connection for save in self.saves if save.at > at}
        return KeySaves(
            [save for save in self.saves if save.at <= at],
            self.not_noted,
            () if None in later else frozenset(self.without_key) - later,
        )

    def never_had_a_key(self, system: str) -> bool:
        """Whether it was read with no key all along. A key may name no account, so once there
        was one, an account the records miss is a doubt."""
        return system in self.without_key and self.of(system) == "same"

    def of(self, system: str) -> Literal["same", "changed", "unsure"]:
        found = [save for save in self.saves if save.connection in (system, None)]
        unsure = [save for save in found if isinstance(save, SaveNotRead | RenewalUnsure)]
        if len(unsure) < len(found):
            return "changed"
        return "unsure" if unsure or system in self.not_noted else "same"


@dataclass(frozen=True)
class SystemsThen:
    """Where each system was and is, by the two deploy records."""

    before: Described | None
    now: Described | None
    keys: KeySaves | None
    """None when the platform has no settings history to read."""

    def of(self, system: str) -> tuple[list[Change], list[Change]]:
        """What moved of a system both versions use, and what the records can't say."""
        was, now = place_of(self.before, system), place_of(self.now, system)
        if system in TELL_SYSTEMS:
            marks = [None if place is None else tell_mark(place) for place in (was, now)]
            if None in marks:
                return [], [(system, "flow")]
            return ([(system, "flow")], []) if marks[0] != marks[1] else ([], [])
        moved: list[Change] = []
        unsure: list[Change] = []
        pairs: list[tuple[Part, str | None, str | None]] = [
            ("address", was and was.address, now and now.address)
        ]
        accounts = (was and was.account, now and now.account)
        no_key = self.keys is not None and self.keys.never_had_a_key(system)
        if not (no_key and accounts == (None, None)):
            pairs.append(("account", *accounts))
        for part, then, today in pairs:
            if then is None or today is None:
                unsure.append((system, part))
            elif then != today:
                moved.append((system, part))
        key = "unsure" if self.keys is None else self.keys.of(system)
        if key != "same":
            (moved if key == "changed" else unsure).append((system, "key"))
        return moved, unsure


def place_of(described: Described | None, system: str) -> SystemPlace | None:
    places = () if described is None else described.systems
    return next((place for place in places if place.system == system), None)


@dataclass(frozen=True)
class Read:
    """One version as n8n runs it, with what its steps use."""

    flow: Flow
    links: tuple[Link, ...]
    systems: Mapping[str, Collection[str]]
    """Each step's systems, as its report and its deploy record name them."""

    def leading_to(self, name: str) -> frozenset[str]:
        """Every other step that leads to it. An agent and its tools, model and memory lead to
        each other."""
        found, left = {name}, [name]
        while left:
            led = left.pop()
            for source, kind, _, target, _, _ in self.links:
                leads = source if target == led else target if source == led else None
                if leads is None or leads in found or (kind == "main" and target != led):
                    continue
                found.add(leads)
                left.append(leads)
        return frozenset(found - {name})

    def links_to(self, name: str, leading: Collection[str]) -> set[Link]:
        """The links among the steps that lead to it, with no name for the step itself, which
        may be renamed."""
        ends = {name: "", **{step: step for step in leading}}
        return {
            (ends[source], kind, at, ends[target], into, index)
            for source, kind, at, target, into, index in self.links
            if source in ends and target in ends
        }


def read_version(
    document: Mapping[str, Any], touches: Iterable[ExplainTouch], described: Described | None
) -> Read:
    """Raises Unreadable for a document that is not an n8n workflow's shape."""
    document = as_n8n_runs(document)
    ours = {w.block for w in described.writes if w.ours} if described is not None else set[str]()
    systems: dict[str, set[str]] = {}
    for t in touches:
        system = APPROVED_JIRA if t.action == "writes" and t.block in ours else t.system
        if system is not None:
            systems.setdefault(t.block, set()).add(system)
    flow = read_flow(document)
    for name, block in flow.blocks.items():
        if block.credentials and name not in systems:
            systems[name] = {
                system
                for kind, key in block.credentials.items()
                for system in systems_keyed({"nodes": [{"credentials": {kind: key}}]}) or (NO_NAME,)
            }
    return Read(flow, tuple(links_of(document)), systems)


def _alike(one: Block, other: Block) -> bool:
    """Whether n8n runs the two steps the same way, their names and keys aside."""
    return (one.type, one.version, one.disabled, dict(one.options), written(one)) == (
        other.type,
        other.version,
        other.disabled,
        dict(other.options),
        written(other),
    )


@dataclass(frozen=True)
class Comparison:
    old: Read
    new: Read
    names: Mapping[str, str]
    """Each step of the new version that the old one has, with its name there."""
    places: SystemsThen
    record: Deploy
    """The last approved version's deploy record."""

    def reason(self, reason: Reason, labels: Collection[Reason]) -> Then:
        if reason.because in ("tell_not_connected", "connected_by_a_party"):
            return self._as_recorded(reason)
        was = None if reason.about is None else self.names.get(reason.about)
        if reason.about is None or was is None or replace(reason, about=was) not in labels:
            return New()
        return self._step(reason.about, was)

    def note(self, flag: ExplainFlag, flags: Iterable[ExplainFlag]) -> Then:
        if flag.block is None:
            if not any((f.rule, f.block, f.what) == (flag.rule, None, flag.what) for f in flags):
                return New()
            steps = self.new.flow.blocks
            same = steps.keys() == self.old.flow.blocks.keys() and all(map(self._same, steps))
            moved, unsure = self._systems(steps)
            links = set(self.old.links) != set(self.new.links)
            return Was(moved, unsure, settings=self._settings(), workflow=links or not same)
        was = self.names.get(flag.block)
        if was is None or not any((f.rule, f.block) == (flag.rule, was) for f in flags):
            return New()
        return self._step(flag.block, was)

    def _step(self, name: str, was: str) -> Was:
        """What changed around a step both versions have."""
        leading, led = self.new.leading_to(name), self.old.leading_to(was)
        before_it = (
            leading != led
            or not all(map(self._same, leading))
            or self.new.links_to(name, leading) != self.old.links_to(was, led)
        )
        old, new = self.old.flow.blocks[was], self.new.flow.blocks[name]
        moved, unsure = self._systems([name, *sorted(leading)])
        if key_ids(old) != key_ids(new):
            used = sorted(self.new.systems.get(name, {NO_NAME}))
            keyed: list[Change] = [(system, "key") for system in used]
            moved = tuple(dict.fromkeys([*keyed, *moved]))
            unsure = tuple(change for change in unsure if change not in moved)
        itself = not _alike(old, new)
        return Was(moved, unsure, itself, before_it, self._settings())

    def _settings(self) -> tuple[str, ...]:
        """What changed for every step of the workflow, such as the order they run in."""
        return tuple(settings_that_differ(self.old.flow.settings, self.new.flow.settings))

    def _same(self, step: str) -> bool:
        """Whether the old version has the same step under the same name, with the same keys."""
        old, new = self.old.flow.blocks.get(step), self.new.flow.blocks[step]
        return old is not None and _alike(old, new) and key_ids(old) == key_ids(new)

    def _systems(self, steps: Iterable[str]) -> tuple[tuple[Change, ...], tuple[Change, ...]]:
        moved: dict[Change, None] = {}
        unsure: dict[Change, None] = {}
        for step in steps:
            for system in sorted(self.new.systems.get(step, ())):
                if system == NO_NAME:
                    unsure[(NO_NAME, "key")] = None
                    continue
                changed, unknown = self.places.of(system)
                moved.update(dict.fromkeys(changed))
                unsure.update(dict.fromkeys(unknown))
        return tuple(moved), tuple(unsure)

    def _as_recorded(self, reason: Reason) -> Then:
        """A reason about no step, which only the old record can say. A high risk record keeps
        the steps that made it so and no other reason."""
        kept = self.record.risk
        if kept is None or kept.level == "high":
            return NotKnown()
        if reason not in kept.reasons:
            return New()
        if reason.about is None:
            return Was()
        moved, unsure = self.places.of(reason.about)
        return Was(tuple(moved), tuple(unsure))


def comparison(old: Read, new: Read, places: SystemsThen, record: Deploy) -> Comparison:
    return Comparison(old, new, paired_blocks(old.flow, new.flow), places, record)


def risk_since(
    compared: Comparison,
    document: Mapping[str, Any],
    old_flags: Sequence[ExplainFlag],
    reasons: Iterable[Reason],
    notes: Iterable[ExplainFlag],
) -> RiskSince:
    """`document` is the last approved version's, read with today's labels."""
    labels = risks_of_blocks(document)
    risk = compared.record.risk
    return RiskSince(
        None if risk is None else risk.level,
        risk_of(document, tell_connected=True, connected_by_a_party=()).level,
        tuple(compared.reason(reason, labels) for reason in reasons),
        tuple(compared.note(flag, old_flags) for flag in notes),
    )
