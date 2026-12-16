"""The part of JQL the practice Jira understands (ADR 0035).

Fields: project, key (or issuekey), labels, text, statusCategory, issuetype, assignee, created,
updated and resolutiondate (or resolved). Operators: =, !=, in, not in, ~, >=, >, <=, <. A date
is written out, counted back or on from now (-3d, "-1w", 4h, 30m), now(), or startOfDay() or
startOfWeek() with an optional offset (startOfDay(-3d)), read in the account's time zone, with the
week starting on Sunday as Jira's does by default. Clauses join with AND, and OR inside brackets.
One ORDER BY on created, updated, resolved or key, where a ticket with no such date comes last.
Anything else is refused the way Jira refuses it, with a message naming it.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from platform_api.practice_jira.store import PracticeTicket

type Predicate = Callable[[PracticeTicket], bool]


class JqlError(ValueError):
    """The query is not one the practice Jira understands. The message is Jira's own wording."""


@dataclass(frozen=True)
class Query:
    where: Predicate
    order: str
    descending: bool
    keys: tuple[str, ...]
    """Every key the query names with key = or key in, which must exist, as in Jira."""
    by_word: bool
    """Whether the query searches the tickets' text."""


_TOKEN = re.compile(
    r'\s*(?:(?P<string>"(?:[^"\\]|\\.)*")|(?P<op>!=|>=|<=|~|=|>|<|\(|\)|,)|(?P<word>[^\s"(),=!~<>]+))'
)
_CATEGORIES = {
    "done": "Done",
    "to do": "To Do",
    "new": "To Do",
    "in progress": "To Do",
    "indeterminate": "To Do",
}
_DAY = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?: (\d{1,2}):(\d{2}))?$")
_SAME_FIELD = {"resolved": "resolutiondate"}
_OFFSET = re.compile(r"^([+-]?)(\d+)([wdhm])$")
_UNITS = {"w": "weeks", "d": "days", "h": "hours", "m": "minutes"}
_ORDERS = {"key", "created", "updated", "resolutiondate"}


def _tokens(text: str) -> list[str]:
    tokens: list[str] = []
    at = 0
    while at < len(text):
        if text[at:].strip() == "":
            break
        match = _TOKEN.match(text, at)
        if match is None or match.end() == at:
            raise JqlError(
                f"Error in the JQL Query: the character at position {at} is not allowed."
            )
        tokens.append(match.group(0).strip())
        at = match.end()
    return tokens


def _value(token: str) -> str:
    if token.startswith('"'):
        return re.sub(r"\\(.)", r"\1", token[1:-1])
    return token


def _when(text: str, zone: ZoneInfo, field: str) -> datetime:
    """A JQL date, read in the account's time zone, as Jira reads it."""
    match = _DAY.match(text)
    if match is None:
        raise JqlError(f"Date value '{text}' for field '{field}' is invalid.")
    year, month, day, hour, minute = match.groups()
    at = time(int(hour or 0), int(minute or 0))
    return datetime.combine(date(int(year), int(month), int(day)), at, zone)


def _offset(text: str) -> timedelta | None:
    """A span counted from now as Jira writes it, -3d or 2w, where m is minutes."""
    match = _OFFSET.match(text)
    if match is None:
        return None
    sign, amount, unit = match.groups()
    span = timedelta(**{_UNITS[unit]: int(amount)})
    return -span if sign == "-" else span


def _start_of(function: str, now: datetime) -> datetime | None:
    """The moment a date function names, in now's zone: now, today's start, or Sunday's."""
    day = datetime.combine(now.date(), time(), now.tzinfo)
    match function.lower():
        case "now":
            return now
        case "startofday":
            return day
        case "startofweek":
            return day - timedelta(days=(now.weekday() + 1) % 7)
        case _:
            return None


class _Parser:
    def __init__(self, text: str, zone: ZoneInfo, now: datetime) -> None:
        self._zone = zone
        self._now = now.astimezone(zone)
        self._tokens = _tokens(text)
        self._at = 0
        self.keys: list[str] = []
        self.by_word = False

    def _peek(self) -> str | None:
        return self._tokens[self._at] if self._at < len(self._tokens) else None

    def _next(self) -> str:
        token = self._peek()
        if token is None:
            raise JqlError("Error in the JQL Query: Expecting more of the query.")
        self._at += 1
        return token

    def _keyword(self, word: str) -> bool:
        token = self._peek()
        if token is not None and token.lower() == word:
            self._at += 1
            return True
        return False

    def parse(self) -> Query:
        where: Predicate = lambda _: True  # noqa: E731
        if self._peek() is not None and (self._peek() or "").lower() != "order":
            where = self._and()
        order, descending = "created", True
        if self._keyword("order"):
            if not self._keyword("by"):
                raise JqlError("Error in the JQL Query: Expecting 'by' after 'order'.")
            named = self._next().lower()
            order = _SAME_FIELD.get(named, named)
            if order not in _ORDERS:
                raise JqlError(f"Not able to sort using field '{named}'.")
            descending = not self._keyword("asc")
            self._keyword("desc")
        if self._peek() is not None:
            raise JqlError(f"Error in the JQL Query: '{self._peek()}' was not expected here.")
        return Query(where, order, descending, tuple(self.keys), self.by_word)

    def _and(self) -> Predicate:
        parts = [self._term()]
        while self._keyword("and"):
            parts.append(self._term())
        return lambda ticket: all(part(ticket) for part in parts)

    def _term(self) -> Predicate:
        if self._peek() == "(":
            self._next()
            parts = [self._and()]
            while self._keyword("or"):
                parts.append(self._and())
            if self._next() != ")":
                raise JqlError("Error in the JQL Query: Expecting ')'.")
            return lambda ticket: any(part(ticket) for part in parts)
        return self._clause()

    def _list(self) -> list[str]:
        if self._next() != "(":
            raise JqlError("Error in the JQL Query: Expecting '(' after 'in'.")
        values = [_value(self._next())]
        while self._peek() == ",":
            self._next()
            values.append(_value(self._next()))
        if self._next() != ")":
            raise JqlError("Error in the JQL Query: Expecting ')'.")
        return values

    def _moment(self, value: str, field: str) -> datetime:
        """A written date, a span from now as -3d, or a date function, as startOfDay(-3d)."""
        if self._peek() != "(":
            offset = _offset(value)
            return self._now + offset if offset is not None else _when(value, self._zone, field)
        self._next()
        shift = timedelta()
        if self._peek() != ")":
            argument = _value(self._next())
            offset = _offset(argument)
            if offset is None or value.lower() == "now":
                raise JqlError(f"Unable to use '{argument}' as an argument to '{value}()'.")
            shift = offset
        if self._next() != ")":
            raise JqlError("Error in the JQL Query: Expecting ')'.")
        moment = _start_of(value, self._now + shift)
        if moment is None:
            raise JqlError(f"Unable to find JQL function '{value}()'.")
        return moment

    def _clause(self) -> Predicate:
        named = self._next().lower()
        name = _SAME_FIELD.get(named, named)
        negated = False
        if self._keyword("not"):
            negated = True
            if not self._keyword("in"):
                raise JqlError("Error in the JQL Query: Expecting 'in' after 'not'.")
            op = "in"
        elif self._keyword("in"):
            op = "in"
        else:
            op = self._next()
        values = self._list() if op == "in" else [_value(self._next())]
        match name, op:
            case "project", "=" | "!=" | "in":
                wanted = {value.upper() for value in values}
                test: Predicate = lambda t: t.project in wanted  # noqa: E731
            case (("key" | "issuekey"), "=" | "!=" | "in"):
                self.keys.extend(value.upper() for value in values)
                keys = {value.upper() for value in values}
                test = lambda t: t.key in keys  # noqa: E731
            case "labels", "=" | "!=" | "in":
                labels = set(values)
                test = lambda t: bool(labels.intersection(t.labels))  # noqa: E731
            case "text", "~":
                self.by_word = True
                needle = values[0].casefold()
                test = lambda t: needle in t.title.casefold() or needle in t.body.casefold()  # noqa: E731
            case "statuscategory", "=" | "!=" | "in":
                try:
                    statuses = {_CATEGORIES[value.lower()] for value in values}
                except KeyError as unknown:
                    raise JqlError(
                        f"The value '{unknown.args[0]}' does not exist for the field "
                        "'statusCategory'."
                    ) from None
                test = lambda t: t.status in statuses  # noqa: E731
            case "issuetype", "=" | "!=" | "in":
                kinds = {value.casefold() for value in values}
                test = lambda t: t.issue_type.casefold() in kinds  # noqa: E731
            case "assignee", "=" | "!=" | "in":
                people = {value.casefold() for value in values}
                test = lambda t: t.assignee is not None and t.assignee.casefold() in people  # noqa: E731
            case (("resolutiondate" | "created" | "updated"), ">=" | ">" | "<=" | "<"):
                return _dated(name, op, self._moment(values[0], named))
            case (
                (
                    "project"
                    | "key"
                    | "issuekey"
                    | "labels"
                    | "text"
                    | "statuscategory"
                    | "issuetype"
                    | "assignee"
                    | "created"
                    | "updated"
                    | "resolutiondate"
                ),
                _,
            ):
                raise JqlError(f"The operator '{op}' is not supported by the '{named}' field.")
            case _:
                raise JqlError(
                    f"Field '{named}' does not exist or you do not have permission to view it."
                )
        if op == "!=" or negated:
            return lambda ticket: not test(ticket)
        return test


def _date(ticket: PracticeTicket, field: str) -> datetime | None:
    return {
        "created": ticket.created_at,
        "updated": ticket.updated_at,
        "resolutiondate": ticket.done_at,
    }[field]


def _dated(field: str, op: str, at: datetime) -> Predicate:
    def test(ticket: PracticeTicket) -> bool:
        day = _date(ticket, field)
        if day is None:
            return False
        match op:
            case ">=":
                return day >= at
            case ">":
                return day > at
            case "<=":
                return day <= at
            case _:
                return day < at

    return test


def parse(text: str, zone: str, now: datetime) -> Query:
    """`now` is when the query is read, for startOfDay() and startOfWeek()."""
    return _Parser(text, ZoneInfo(zone), now).parse()


def ordered(tickets: Sequence[PracticeTicket], query: Query) -> list[PracticeTicket]:
    if query.order == "key":
        return sorted(tickets, key=lambda t: (t.project, t.number), reverse=query.descending)
    dated = [(day, t) for t in tickets if (day := _date(t, query.order)) is not None]
    undated = [t for t in tickets if _date(t, query.order) is None]
    by_date = sorted(dated, key=lambda pair: (pair[0], pair[1].number), reverse=query.descending)
    return [ticket for _, ticket in by_date] + undated
