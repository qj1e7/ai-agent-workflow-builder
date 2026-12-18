"""The AI usage of the days whose traces may be deleted (ADR 0050). A saved day is never changed."""

from dataclasses import astuple, dataclass
from datetime import date, datetime
from typing import LiteralString, Protocol

from platform_api.db import Database, UnitOfWork
from platform_api.monitoring.langfuse_calls import Tally
from platform_api.monitoring.usage_lines import Usage, UsageLine
from platform_api.shared import UseCaseId


class DayNotSaved(Exception):
    """The day was not saved, so its traces stay."""


@dataclass(frozen=True)
class SavedMonth:
    until: datetime | None
    """Where the saved days end. Every call from then on is still in Langfuse."""
    first_day: date | None
    """The first day, from `since` on, with a call the platform made."""
    lines: Usage


class SavedUsage(Protocol):
    async def until(self) -> datetime | None:
        """Where the saved days end."""
        ...

    async def month(self, month: date, next_month: date, since: date) -> SavedMonth: ...


class SavedDays:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def until(self) -> datetime | None:
        async with self._db.transaction("monitoring") as uow:
            return await _until(uow)

    async def month(self, month: date, next_month: date, since: date) -> SavedMonth:
        async with self._db.transaction("monitoring") as uow:
            until = await _until(uow)
            if until is None:
                return SavedMonth(None, None, {})
            first = await (
                await uow.conn.execute(
                    "SELECT min(day) AS day FROM monitoring.ai_usage_days"
                    " JOIN monitoring.ai_usage_lines USING (starts_at)"
                    " WHERE day >= %s AND ends_at <= %s AND kind <> 'judge'",
                    (since, until),
                )
            ).fetchone()
            # A day saved since `until` was read is left to Langfuse, so it isn't counted twice.
            lines = await _lines(
                uow, "day >= %s AND day < %s AND ends_at <= %s", (month, next_month, until)
            )
        return SavedMonth(until, None if first is None else first["day"], lines)

    async def save(self, starts_at: datetime, ends_at: datetime, day: date, lines: Usage) -> None:
        """Saves the day that starts where the saved days end, all of it or nothing. It holds
        only when what PostgreSQL kept is what was given."""
        async with self._db.transaction("monitoring") as uow:
            await uow.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext('monitoring.ai_usage_days'))"
            )
            until = await _until(uow)
            if until is not None and until != starts_at:
                raise DayNotSaved("another copy saved it first")
            await uow.conn.execute(
                "INSERT INTO monitoring.ai_usage_days (starts_at, ends_at, day, saved_at)"
                " VALUES (%s, %s, %s, %s)",
                (starts_at, ends_at, day, uow.now),
            )
            for line, tally in lines.items():
                await uow.conn.execute(
                    "INSERT INTO monitoring.ai_usage_lines (starts_at, kind, use_case_id, model,"
                    " failed, without_price, calls, tokens_in, tokens_out, cost_usd,"
                    " calls_without_cost) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (starts_at, *astuple(line), *astuple(tally)),
                )
            if await _lines(uow, "starts_at = %s", (starts_at,)) != lines:
                raise DayNotSaved("the totals PostgreSQL kept are not the ones it was given")


async def _until(uow: UnitOfWork) -> datetime | None:
    row = await (
        await uow.conn.execute("SELECT max(ends_at) AS until FROM monitoring.ai_usage_days")
    ).fetchone()
    return None if row is None else row["until"]


async def _lines(uow: UnitOfWork, where: LiteralString, given: tuple[object, ...]) -> Usage:
    rows = await (
        await uow.conn.execute(
            "SELECT kind, use_case_id, model, failed, without_price, sum(calls)::bigint AS calls,"
            " sum(tokens_in)::bigint AS tokens_in, sum(tokens_out)::bigint AS tokens_out,"
            " sum(cost_usd) AS cost_usd, sum(calls_without_cost)::bigint AS calls_without_cost"
            " FROM monitoring.ai_usage_lines JOIN monitoring.ai_usage_days USING (starts_at)"
            f" WHERE {where} GROUP BY kind, use_case_id, model, failed, without_price",
            given,
        )
    ).fetchall()
    return {
        UsageLine(
            row["kind"],
            None if row["use_case_id"] is None else UseCaseId(row["use_case_id"]),
            row["model"],
            row["failed"],
            row["without_price"],
        ): Tally(
            row["calls"],
            row["tokens_in"],
            row["tokens_out"],
            row["cost_usd"],
            row["calls_without_cost"],
        )
        for row in rows
    }
