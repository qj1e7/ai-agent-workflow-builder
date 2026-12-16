"""Downloads the file of who approved what through the route, as an Admin's browser does, and reads
it back as a spreadsheet would."""

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta

import httpx

from platform_api.app import create_app
from platform_api.builder.deploy_decisions import DeployDecisions
from platform_api.db import Database
from platform_api.monitoring import ActivityLog
from platform_api.orchestration import DecisionRecords
from platform_api.orchestration.decision_records import MOST_ROWS
from platform_api.orchestration.people_store import People
from tests.support import LOCAL_ENV
from tests.test_drafted_workflows import TEAM_TIME_ZONE

PATH = "/api/v1/settings/approval/records"


@dataclass(frozen=True)
class DecisionFile:
    response: httpx.Response

    @property
    def lines(self) -> list[list[str]]:
        text = self.response.content.decode("utf-8-sig")
        return list(csv.reader(io.StringIO(text, newline="")))

    @property
    def rows(self) -> list[dict[str, str]]:
        header, *rows, _ = self.lines
        return [dict(zip(header, row, strict=True)) for row in rows]

    @property
    def end(self) -> str:
        return self.lines[-1][0]

    def cells(self, *columns: str) -> list[tuple[str, ...]]:
        return [tuple(row[c] for c in columns) for row in self.rows]


def decision_records_for(db: Database, most: int = MOST_ROWS) -> DecisionRecords:
    return DecisionRecords(db, ActivityLog(db), DeployDecisions(db), TEAM_TIME_ZONE, most=most)


async def ask(
    db: Database,
    user: str | None = "alice",
    first: date | str | None = None,
    last: date | str | None = None,
    *,
    act_as: str | None = None,
    most: int = MOST_ROWS,
) -> httpx.Response:
    """A GET of the file, for today and the days around it unless days are given."""
    today = db.clock().date()
    app = create_app({**LOCAL_ENV, "ACT_AS": "on"})
    app.state.people = People(db)
    app.state.decision_records = decision_records_for(db, most)
    headers = {} if user is None else {"X-Dev-User": user}
    if act_as is not None:
        headers["X-Act-As"] = act_as
    days = {
        "from": str(first or today - timedelta(days=2)),
        "to": str(last or today + timedelta(days=2)),
    }
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(PATH, headers=headers, params=days)


async def download(
    db: Database,
    user: str = "alice",
    first: date | str | None = None,
    last: date | str | None = None,
    *,
    act_as: str | None = None,
    most: int = MOST_ROWS,
) -> DecisionFile:
    answered = await ask(db, user, first, last, act_as=act_as, most=most)
    assert answered.status_code == 200, answered.text
    return DecisionFile(answered)
