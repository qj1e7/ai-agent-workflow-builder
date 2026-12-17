"""The deploy records as the download of who approved what reads them (ADR 0070, building order 5).

Orchestration holds each deploy approval and its answers, and may not import the builder. So it
asks for the rest through its DeployRecords port, and wiring hands it this: which deploys asked
nobody and why, and each deploy's kind, version and risk level. It only reads."""

from collections.abc import Collection, Mapping
from typing import Any, Final, LiteralString

from platform_api.builder.deploys import COUNTS, NEVER_LIVE, KeptPath, is_again
from platform_api.db import Database
from platform_api.orchestration import (
    NOT_RECORDED,
    ApprovalWasOff,
    DecisionKind,
    DecisionRecord,
    DeployFacts,
    Kept,
    NoAnswer,
    RiskLevel,
    Span,
    ended_words,
    press_of,
    request_of,
)
from platform_api.shared import ApprovalId, UserId

ONLY_READS: Final = "The choice was Ask by risk, and this version only reads and reports."
BEFORE_IT_WAS_KEPT: Final = "It went live before the platform kept who approved each deploy."
NOT_SENT: Final = "It hasn’t reached an Approver yet."
CARRIED: Final[Mapping[KeptPath, tuple[DecisionKind, str]]] = {
    "save_schedule": (
        DecisionKind.NEW_SCHEDULE,
        "Only its schedule changed, so its last deploy still counts.",
    ),
    "engine_move": (
        DecisionKind.OWN_WORKFLOW,
        "The platform moved it as it was to a workflow of its own in n8n.",
    ),
    "add_the_yes_back": (
        DecisionKind.STEP_PUT_BACK,
        "Only its approval step was put back, so its last deploy still counts.",
    ),
}

_NAME: LiteralString = """
    coalesce(
        (
            SELECT n.name FROM builder.use_case_versions n WHERE n.use_case_id = p.use_case_id
            ORDER BY (n.version = p.version) DESC NULLS LAST, n.version DESC LIMIT 1
        ),
        (
            SELECT r.plan ->> 'name' FROM builder.drafted_workflows w
            JOIN builder.drafted_revisions r USING (drafted_id)
            WHERE w.use_case_id = p.use_case_id AND r.plan IS NOT NULL
            ORDER BY r.revision DESC LIMIT 1
        )
    ) AS name
"""
"""The workflow's name in the version of `p`, else its newest, else the one its draft has."""

# A record the platform filled in from before Deploy to live has no subject, and its approval is
# its own request in orchestration. A version put back at once has no deploy record of its own.
_ASKED_NOBODY: LiteralString = f"""
    WITH lines AS (
        SELECT d.deploy_id AS request_id, d.use_case_id, d.subject_id, d.pressed_by AS by,
            d.pressed_at AS at, d.version, d.level, d.state, d.words, d.approval,
            d.approval_off_by, d.approval_off_at, d.carried_path, c.back_to
        FROM builder.deploys d LEFT JOIN builder.changes c ON c.change_id = d.subject_id
        WHERE d.approval <> 'asked' OR d.carried_path IS NOT NULL
            OR (d.approval_id IS NULL AND d.subject_id IS NOT NULL)
        UNION ALL
        SELECT NULL, v.use_case_id, NULL, v.made_by, v.created_at, v.version,
            (
                SELECT t.level FROM builder.deploys t
                WHERE t.use_case_id = v.use_case_id AND t.version = v.back_to
                    AND t.state = ANY(%(counts)s)
                ORDER BY t.pressed_at DESC LIMIT 1
            ),
            'on', NULL, 'back_at_once', NULL, NULL, NULL, v.back_to
        FROM builder.use_case_versions v
        WHERE v.made = 'rolled_back' AND NOT EXISTS (
            SELECT 1 FROM builder.deploys d
            WHERE d.use_case_id = v.use_case_id AND d.version = v.version
        )
    ), picked AS (
        SELECT * FROM lines WHERE at >= %(start)s AND at < %(end)s
        ORDER BY at, request_id, use_case_id, version LIMIT %(most)s
    )
    SELECT p.*, {_NAME}
    FROM picked p
"""

_OF_REQUESTS: LiteralString = f"""
    SELECT p.*, c.back_to, {_NAME}
    FROM builder.deploys p LEFT JOIN builder.changes c ON c.change_id = p.subject_id
    WHERE p.carried_path IS NULL
        AND (p.approval_id = ANY(%(requests)s) OR p.deploy_id = ANY(%(presses)s))
"""


class DeployDecisions:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def asked_nobody(self, span: Span, most: int) -> list[DecisionRecord]:
        wanted = {"start": span.start, "end": span.end, "most": most, "counts": list(COUNTS)}
        return [_record(row) for row in await self._rows(_ASKED_NOBODY, wanted)]

    async def of_requests(
        self, requests: Collection[ApprovalId]
    ) -> Mapping[ApprovalId, DeployFacts]:
        wanted = {"requests": list(requests), "presses": [press_of(r) for r in requests]}
        return {
            ApprovalId(row["approval_id"] or request_of(row["deploy_id"])): DeployFacts(
                _kind(row),
                row["name"],
                row["version"],
                _level(row),
                _ended(row) if row["words"] else None,
            )
            for row in await self._rows(_OF_REQUESTS, wanted)
        }

    async def levels(self, deploys: Collection[str]) -> Mapping[str, RiskLevel]:
        rows = await self._rows(
            "SELECT deploy_id, level FROM builder.deploys"
            " WHERE deploy_id = ANY(%(deploys)s) AND level IS NOT NULL",
            {"deploys": list(deploys)},
        )
        return {row["deploy_id"]: row["level"] for row in rows}

    async def _rows(
        self, query: LiteralString, wanted: Mapping[str, object]
    ) -> list[dict[str, Any]]:
        async with self._db.transaction("builder") as uow:
            return await (await uow.conn.execute(query, wanted)).fetchall()


def _kind(row: Mapping[str, Any]) -> DecisionKind:
    if row["back_to"] is not None:
        return DecisionKind.GO_BACK
    return DecisionKind.DEPLOY_AGAIN if is_again(row["subject_id"]) else DecisionKind.DEPLOY


def _level(row: Mapping[str, Any]) -> Kept[RiskLevel]:
    return NOT_RECORDED if row["level"] is None else row["level"]


def _ended(row: Mapping[str, Any]) -> str | None:
    return ended_words(row["words"]) if row["state"] in NEVER_LIVE else None


def _record(row: Mapping[str, Any]) -> DecisionRecord:
    kind, ended = _kind(row), _ended(row)
    outcome: Kept[NoAnswer] = NoAnswer.NOT_NEEDED
    reason: str | ApprovalWasOff
    if row["carried_path"] is not None:
        kind, reason = CARRIED[row["carried_path"]]
    elif row["approval"] == "back_at_once":
        reason = (
            f"Version {row['back_to']} went live before, so going back to it asked nobody again."
        )
    elif row["approval"] == "off":
        by, at = UserId(row["approval_off_by"]), row["approval_off_at"]
        reason = ApprovalWasOff(by, at, ended)
    elif row["approval"] == "not_needed":
        reason = ONLY_READS if ended is None else f"{ONLY_READS} {ended}"
    elif row["approval"] == "before_adr_0061":
        outcome, reason = NOT_RECORDED, BEFORE_IT_WAS_KEPT
    elif ended is not None:
        outcome, reason = NoAnswer.ENDED, ended
    else:
        outcome, reason = NoAnswer.WAITING, NOT_SENT
    return DecisionRecord(
        at=row["at"],
        kind=kind,
        about=row["name"] or NOT_RECORDED,
        asked_by=UserId(row["by"]),
        asked_at=row["at"],
        outcome=outcome,
        request_id=row["request_id"],
        version=row["version"],
        level=_level(row),
        reason=reason,
    )
