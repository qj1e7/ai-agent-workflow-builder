"""How many runs there are, for the metrics page (ADR 0073, section 3). Test runs are left out, so
the numbers match what the team did."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta

from platform_api.db import UnitOfWork
from platform_api.orchestration.runs import STATE_NAMES, AwaitingApproval
from platform_api.orchestration.store import not_a_test
from platform_api.wire import RunState

DAY = timedelta(days=1)


@dataclass(frozen=True)
class RunNumbers:
    last_day: Mapping[RunState, int]
    """The runs started in the last 24 hours, by the state each is in now, 0 for a state none
    is in."""
    waiting: int
    """The runs waiting for an Approver now, however long ago they started."""
    requests_last_day: int
    """The times a run asked an Approver in the last 24 hours."""


async def run_numbers(uow: UnitOfWork) -> RunNumbers:
    since = uow.now - DAY
    waiting_state = AwaitingApproval.__name__
    rows = await (
        await uow.conn.execute(
            "SELECT state, count(*) FILTER (WHERE started_at > %(since)s) AS last_day, "
            "count(*) FILTER (WHERE state = %(waiting)s) AS waiting FROM orchestration.runs r "
            f"WHERE (started_at > %(since)s OR state = %(waiting)s) AND {not_a_test('r')} "
            "GROUP BY state",
            {"since": since, "waiting": waiting_state},
        )
    ).fetchall()
    asked = await (
        await uow.conn.execute(
            "SELECT count(*) AS n FROM orchestration.approval_requests a "
            "JOIN orchestration.runs r USING (run_id) "
            f"WHERE a.created_at > %s AND {not_a_test('r')}",
            (since,),
        )
    ).fetchone()
    assert asked is not None
    found = {row["state"]: row for row in rows}
    return RunNumbers(
        last_day={
            name: found[kind.__name__]["last_day"] if kind.__name__ in found else 0
            for kind, name in STATE_NAMES.items()
        },
        waiting=sum(row["waiting"] for row in rows),
        requests_last_day=asked["n"],
    )
