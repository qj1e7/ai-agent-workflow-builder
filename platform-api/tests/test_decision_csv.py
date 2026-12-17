"""The file of who approved what, read back the ways a spreadsheet may read it: split at each
separator, with and without its quotes."""

import csv
import io
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from itertools import product
from zoneinfo import ZoneInfo

import pytest

from platform_api.orchestration.decision_csv import csv_of, safe
from platform_api.orchestration.decision_records import (
    Answer,
    Answered,
    DecisionKind,
    DecisionList,
    DecisionRecord,
)
from platform_api.orchestration.people import Person
from platform_api.shared import Principal, UserId

AT = datetime(2026, 12, 17, 4, tzinfo=UTC)
ASKER, APPROVER = UserId("asker"), UserId("approver")
SIGNS = tuple("=+-@＝＋－＠")
LINE_ENDS = "\r\n\v\f\x85  "
UNSEEN = '\t\r\n\v\f "\xa0​﻿'
"""What a spreadsheet may drop from the start of a cell before it looks for a formula."""


def person(user: UserId, display: str) -> Person:
    return Person(
        id=user,
        email=f"{user}@example.test",
        display=display,
        is_operator=True,
        is_approver=True,
        added_by=user,
        added_at=AT,
    )


def file_of(*names: str, person_name: str = "Alice", reason: str | None = None) -> str:
    """The file with one row for each workflow name."""
    found = DecisionList(
        records=tuple(
            DecisionRecord(
                at=AT,
                kind=DecisionKind.DEPLOY,
                about=name,
                asked_by=ASKER,
                asked_at=AT,
                outcome=Answered(Answer.APPROVED, APPROVER, APPROVER),
                request_id="apr_1",
                reason=reason,
            )
            for name in names
        ),
        first=date(2026, 12, 1),
        last=date(2026, 12, 31),
        zone=ZoneInfo("Asia/Singapore"),
        stopped_at=None,
        by=Principal(user_id=ASKER, display=person_name, roles=frozenset()),
        at=AT,
        people={ASKER: person(ASKER, person_name), APPROVER: person(APPROVER, person_name)},
    )
    return csv_of(found).decode("utf-8-sig")


def every_reading(text: str) -> Iterator[str]:
    """Each cell of the file, for each way to read it."""
    for separator in ";\t,|":
        for quoting in (csv.QUOTE_MINIMAL, csv.QUOTE_NONE):
            lines = io.StringIO(text, newline="")
            for row in csv.reader(lines, delimiter=separator, quoting=quoting):
                yield from row
    yield from re.split(f"[;\t,|；，｜{LINE_ENDS}]", text)


def formulas(text: str) -> list[str]:
    return [cell for cell in every_reading(text) if cell.lstrip(UNSEEN).startswith(SIGNS)]


def test_safety_no_separator_in_a_name_starts_a_formula():
    befores = ["", *(f"Report{end}" for end in (*";,|；，｜\t", *LINE_ENDS, "\r\n", ";;"))]
    gaps = ["", "  ", "\t", '"', ' "" ', "\xa0", "\u200b"]
    names = [f"{before}{gap}{sign}1+1" for before, gap, sign in product(befores, gaps, SIGNS)]
    assert formulas(file_of(*names)) == []


def test_safety_no_mix_of_separators_quotes_and_signs_starts_a_formula():
    names = ["".join(letters) for letters in product('=-;\t\n," a', repeat=4)]
    assert formulas(file_of(*names)) == []


def test_safety_a_person_s_name_never_starts_a_formula_in_a_row_or_the_last_line():
    text = file_of("Release check", person_name="Alice;=1+1")
    assert text.count("Alice;'=1+1") == 4, "asked by, decided by, really decided by, last line"
    assert formulas(text) == []


def test_safety_a_reason_never_starts_a_formula():
    assert formulas(file_of("Release check", reason="No\n=1+1\t@SUM(A1)|-2")) == []


def test_every_cell_is_quoted():
    for line in file_of("Release check").splitlines():
        assert re.fullmatch(r'"[^"]*"(,"[^"]*")*', line), line


@pytest.mark.parametrize(
    "name",
    [
        "Release check - LangGraph",
        "Follow-up, then re-check; twice",
        "Alice (alice+work@example.test)",
        "a=b, c@d",
        'Rapport, "été"\n软件版本检查',
        "",
    ],
)
def test_an_ordinary_name_stays_as_it_is(name: str):
    rows = list(csv.reader(io.StringIO(file_of(name), newline="")))
    assert rows[1][2] == name


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("=1+1", "'=1+1"),
        ("  =1+1", "  '=1+1"),
        ("\t=1+1", "\t'=1+1"),
        ("\r=1+1", "\r'=1+1"),
        ("＝1+1", "'＝1+1"),
        ("=cmd|' /C calc'!A0", "'=cmd|' /C calc'!A0"),
        ("Report;=1+1", "Report;'=1+1"),
        ("Report; =1+1|@SUM(A1)", "Report; '=1+1|'@SUM(A1)"),
    ],
)
def test_safety_the_apostrophe_goes_right_before_the_sign(text: str, shown: str):
    assert safe(text) == shown
