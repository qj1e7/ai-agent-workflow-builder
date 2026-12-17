"""How risky a version is, which Deploy to live will hold against the approval control (ADR 0070,
section 2). Code sets it from the whole version, and no model or person changes it.

Every version starts at Normal. It is high risk when any block in it deletes something or changes
who has access, and it only reads and reports when code can show that of every block. A block turned
off counts too, as it does in a deploy record.

Pure. Deploy to live asks only whether a version is high risk, which needs two Approvers. Nothing
asks for the other two levels yet: issue #515's third step does, with Ask by risk.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from platform_api.orchestration.node_classes import NODE_CLASSES, OURS, Runs
from platform_api.orchestration.node_risks import NODE_RISKS, HighRisk, at
from platform_api.orchestration.workflow_check import Block, public_address, read_flow

type RiskLevel = Literal["reads_and_reports", "normal", "high"]
type RiskBecause = Literal[
    "delete",
    "access",
    "change",
    "post",
    "cant_tell",
    "tell_not_connected",
    "connected_by_a_party",
]
"""Why a version isn't at a lower level. `post` is one of n8n's own blocks that posts or emails,
which can take the team's data anywhere, and `cant_tell` a block code can't judge."""


@dataclass(frozen=True)
class Reason:
    because: RiskBecause
    about: str | None = None
    """The block, or what a party connected."""


@dataclass(frozen=True)
class Risk:
    level: RiskLevel
    reasons: tuple[Reason, ...] = ()
    """What put it there, in the version's order. None when it only reads and reports."""


def risk_of(
    document: Mapping[str, Any], *, tell_connected: bool, connected_by_a_party: Collection[str]
) -> Risk:
    """The level of a version, and why. `tell_connected` says the Tell flow is connected now, and
    `connected_by_a_party` names each system the version uses, and the Tell flow if it tells, that
    a party to the version connected. One person could otherwise point a report at a place of
    their own and put it live alone. Raises Unreadable for a document that is not an n8n
    workflow's shape, which the checker stops."""
    if high := high_risk(document):
        return Risk("high", high)
    blocks = list(read_flow(document).blocks.values())
    reasons = [Reason(r, b.name) for b in blocks if (r := _not_a_read(b)) is not None]
    if not tell_connected and any(_kind(b) == "tell" for b in blocks):
        reasons.append(Reason("tell_not_connected"))
    reasons += [Reason("connected_by_a_party", what) for what in connected_by_a_party]
    return Risk("normal", tuple(reasons)) if reasons else Risk("reads_and_reports")


def high_risk(document: Mapping[str, Any]) -> tuple[Reason, ...]:
    """Each block that deletes something or changes who has access. None when the version isn't
    high risk. Raises Unreadable as `risk_of` does."""
    blocks = read_flow(document).blocks.values()
    return tuple(Reason(r, b.name) for b in blocks if (r := _high(b)) is not None)


def risks_of_blocks(document: Mapping[str, Any]) -> frozenset[Reason]:
    """Why each block isn't a read by today's labels, whatever the version's level, so one version's
    blocks can be held against another's. Raises Unreadable as `risk_of` does."""
    blocks = read_flow(document).blocks.values()
    return frozenset(Reason(r, b.name) for b in blocks if (r := _high(b) or _not_a_read(b)))


def _high(block: Block) -> HighRisk | None:
    label = NODE_RISKS.label(block.type, block.version, block.parameters)
    return label if label in ("delete", "access") else None


def _not_a_read(block: Block) -> RiskBecause | None:
    """Why a block isn't on ADR 0070's list of what only reads and reports, or None when it is.
    The class file decides, never a risk label."""
    if block.type.startswith(OURS):
        kind = _kind(block)
        return "cant_tell" if kind is None else "change" if kind == "write" else None
    verdict = NODE_CLASSES.verdict(block.type, block.version, block.parameters)
    if isinstance(verdict, Runs):
        if verdict.on == "notice":
            return "post"
        addresses = () if verdict.use is None else verdict.use.address
        if all(public_address(at(block.parameters, path)) for path in addresses):
            return None
    label = NODE_RISKS.label(block.type, block.version, block.parameters)
    return "change" if label == "change" else "cant_tell"


def _kind(block: Block) -> str | None:
    return None if block.spec is None else block.spec.kind
