"""Requests that ended with no answer, told to whoever asked until they ask again or put the row
away (ADR 0076). Putting one away changes nothing but their own list: the request stays ended."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Final, LiteralString

from platform_api.db import Database
from platform_api.orchestration.approvals import Ended
from platform_api.orchestration.deploy_approvals import STORED_AS
from platform_api.orchestration.questions import asked_by
from platform_api.shared import ApprovalId, Principal, real_of

_THEIRS: Final[LiteralString] = f"""
    SELECT 1 FROM orchestration.setup_requests
    WHERE approval_id = %(approval_id)s AND ended = %(deploy_expired)s AND sent_by = %(person)s
    UNION ALL
    SELECT 1 FROM orchestration.approval_requests a JOIN orchestration.runs r USING (run_id)
    WHERE a.approval_id = %(approval_id)s AND a.ended = %(run_expired)s
      AND {asked_by("r")} = %(person)s
"""


@dataclass(frozen=True)
class UnansweredDeploy:
    approval_id: ApprovalId
    subject_id: str
    name: str
    ended_at: datetime


class Unanswered:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def deploys(self, sent: Collection[ApprovalId]) -> list[UnansweredDeploy]:
        """The deploy requests among these that ended with no answer and aren't put away."""
        async with self._db.connection("orchestration") as conn:
            rows = await (
                await conn.execute(
                    "SELECT approval_id, drafted_id, name, ended_at"
                    " FROM orchestration.setup_requests s"
                    " WHERE approval_id = ANY(%s) AND ended = %s AND NOT EXISTS ("
                    "SELECT 1 FROM orchestration.put_away p WHERE p.approval_id = s.approval_id)",
                    (list(sent), STORED_AS[Ended.EXPIRED]),
                )
            ).fetchall()
        return [
            UnansweredDeploy(
                ApprovalId(row["approval_id"]), row["drafted_id"], row["name"], row["ended_at"]
            )
            for row in rows
        ]

    async def put_away(self, approval_id: ApprovalId, person: Principal) -> bool:
        """False when this isn't a request of theirs that nobody answered. Putting it away again
        changes nothing."""
        async with self._db.transaction("orchestration") as uow:
            theirs = await uow.conn.execute(
                _THEIRS,
                {
                    "approval_id": approval_id,
                    "person": person.user_id,
                    "deploy_expired": STORED_AS[Ended.EXPIRED],
                    "run_expired": Ended.EXPIRED.value,
                },
            )
            if await theirs.fetchone() is None:
                return False
            await uow.conn.execute(
                "INSERT INTO orchestration.put_away (approval_id, by, by_real, at)"
                " VALUES (%s, %s, %s, %s) ON CONFLICT (approval_id) DO NOTHING",
                (approval_id, person.user_id, real_of(person), uow.now),
            )
        return True
