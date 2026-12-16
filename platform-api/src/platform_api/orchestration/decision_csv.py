"""The CSV file of who approved what: one row for each decision record, in plain words, then one
last line that says what the file covers. Excel opens it as UTF-8, and no cell runs as a formula."""

import csv
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from platform_api.orchestration.decision_records import (
    NOT_RECORDED,
    Answered,
    ApprovalWasOff,
    DecisionList,
    DecisionRecord,
    Kept,
    NotRecorded,
    day_words,
)
from platform_api.orchestration.people import DEPLOY
from platform_api.orchestration.risk_level import RiskLevel
from platform_api.shared import UserId

type Cell = str | int | NotRecorded | None

LEVELS: Final[Mapping[RiskLevel, str]] = {
    "reads_and_reports": "Only reads and reports",
    "normal": "Normal",
    "high": "High risk",
}
NOBODY: Final = "Nobody"
EMPTY_MEANS: Final = (
    f"An empty cell means the column doesn’t apply. “{NOT_RECORDED.value}” means the platform "
    "didn’t keep it."
)
FORMULA_STARTS: Final = tuple("=+-@\t\r＝＋－＠")
"""What makes a spreadsheet read a cell as a formula, full-width signs included."""


def safe(text: str) -> str:
    """The text as a cell that no spreadsheet runs: an apostrophe first makes it plain text. A
    space before the sign doesn't stop every spreadsheet, so it isn't trusted to."""
    risky = text.startswith(FORMULA_STARTS) or text.lstrip().startswith(FORMULA_STARTS)
    return f"'{text}" if risky else text


def file_name(found: DecisionList) -> str:
    return f"who-approved-what-{found.first}-to-{found.last}.csv"


def csv_of(found: DecisionList) -> bytes:
    words = _Words(found)
    columns = words.columns
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(columns)
    writer.writerows(
        [safe(_cell(column(record))) for column in columns.values()] for record in found.records
    )
    writer.writerow([words.last_line])
    return text.getvalue().encode("utf-8-sig")


def _cell(value: Cell) -> str:
    match value:
        case None:
            return ""
        case NotRecorded():
            return value.value
        case _:
            return str(value)


@dataclass(frozen=True)
class _Words:
    found: DecisionList

    @property
    def columns(self) -> dict[str, Callable[[DecisionRecord], Cell]]:
        zone = self.found.zone.key
        return {
            f"When ({zone})": lambda r: self.when(r.at),
            "What kind": lambda r: r.kind.value,
            "Workflow or setting": lambda r: r.about,
            "Version": lambda r: r.version,
            "Risk level": lambda r: LEVELS[r.level] if isinstance(r.level, str) else r.level,
            "Asked by": lambda r: self.who(r.asked_by) + (r.by_schedule * ", by its schedule"),
            "Really asked by (Act as)": lambda r: self.kept(r.asked_by_real),
            f"Asked at ({zone})": lambda r: self.when(r.asked_at),
            "Approver": lambda r: r.approver and "{} of {}".format(*r.approver),
            "Decided by": self.decided_by,
            "Really decided by (Act as)": self.really_decided_by,
            "Decision": self.decision,
            "Reason or comment": self.reason,
            "Records": lambda r: r.records,
            "How it was answered": self.how,
            "Request id": lambda r: r.request_id,
        }

    @property
    def last_line(self) -> str:
        found = self.found
        rows = len(found.records)
        days = f"for {day_words(found.first)} to {day_words(found.last)}, {found.zone.key} time"
        took = f"Downloaded by {self.who(found.by.user_id)} on {self.when(found.at)}."
        if found.stopped_at is None:
            return f"End of file. {rows} {'row' if rows == 1 else 'rows'}, {days}. {took} " + (
                EMPTY_MEANS
            )
        day = day_words(found.stopped_at.astimezone(found.zone).date())
        return (
            f"This file stops here, at its limit of {rows} rows, and there are more. Download "
            f"again from {day} to get the rest. It was asked {days}. {took} {EMPTY_MEANS}"
        )

    def when(self, at: datetime) -> str:
        here = at.astimezone(self.found.zone)
        return f"{here:%Y-%m-%d %H:%M:%S} {here:%:z}"

    def who(self, person: UserId) -> str:
        """The name and the email, as two people may share a name."""
        if person == DEPLOY:
            return "The platform"
        known = self.found.people.get(person)
        return person if known is None else f"{known.display} ({known.email})"

    def kept(self, person: Kept[UserId]) -> Cell:
        return person if isinstance(person, NotRecorded) else self.who(person)

    def decided_by(self, record: DecisionRecord) -> Cell:
        match record.outcome:
            case Answered(by=by):
                return self.who(by)
            case NotRecorded():
                return NOT_RECORDED
            case _:
                return NOBODY

    def really_decided_by(self, record: DecisionRecord) -> Cell:
        return self.kept(record.outcome.real) if isinstance(record.outcome, Answered) else None

    def decision(self, record: DecisionRecord) -> Cell:
        outcome = record.outcome
        return outcome.answer.value if isinstance(outcome, Answered) else outcome.value

    def reason(self, record: DecisionRecord) -> Cell:
        match record.reason:
            case ApprovalWasOff(by=by, at=at, then=then):
                off = f"Approval was off. It was turned off by {self.who(by)} on {self.when(at)}."
                return off if then is None else f"{off} {then}"
            case reason:
                return reason

    def how(self, record: DecisionRecord) -> Cell:
        """No store keeps whether an answer came in the app or in Teams."""
        return NOT_RECORDED if isinstance(record.outcome, Answered) else None
