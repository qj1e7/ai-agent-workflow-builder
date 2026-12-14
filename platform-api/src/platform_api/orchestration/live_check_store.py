"""The live check's readings of Jira's create screens (ADR 0067, section 5).

A reading belongs to the account asked, the project and the issue type, as the line names them:
a project key and an issue type name for our block, ids for n8n's. Only a Fits reading, a create
screen Jira gave, newer than the reuse time answers another check. Every other reading is kept
as it is, with words chosen in code, and never reused.

So that ten checks at once on two replicas ask Jira once, a replica claims the reading with a
lease before it asks. The others wait for its Fits while their own budget still leaves time to
ask Jira themselves, and read the store once more before they say No answer (`live_checks`).
Each call here is a short transaction of its own, never the run's."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from platform_api.db import UnitOfWork, json
from platform_api.jira_format import json_list, json_object
from platform_api.orchestration.dispatch import Identity
from platform_api.orchestration.jira import CreateMeta
from platform_api.orchestration.live_check_lines import AsksAs

type KeptState = Literal["doesnt_fit", "key_refused", "no_answer", "not_checked"]


@dataclass(frozen=True)
class ReadingKey:
    asks_as: AsksAs
    identity: Identity
    """The account's identity: the practice copy, or a one-way fingerprint of the address and
    the key."""
    project: str
    issue_type: str

    @property
    def stored(self) -> str:
        """The account as the table keeps it, so the writer and a System key never share a
        reading, even at one address."""
        return f"{self.asks_as}:{self.identity}"


@dataclass(frozen=True)
class ScreenField:
    field_id: str
    name: str
    required: bool
    has_default: bool


@dataclass(frozen=True)
class Screen:
    """A Fits reading: the issue type's create screen, as Jira gave it."""

    fields: tuple[ScreenField, ...]


@dataclass(frozen=True)
class Kept:
    """Any other reading, kept with its words and never reused."""

    state: KeptState
    words: str
    issue_type_missing: bool = False
    """A Doesn't fit because the project has no such issue type. Not kept: no such reading is
    reused."""


type Reading = Screen | Kept


def screen_of(meta: CreateMeta) -> Screen:
    return Screen(
        tuple(ScreenField(f.field_id, f.name, f.required, f.has_default) for f in meta.fields)
    )


_READING: Final = (
    "SELECT state, read_at, fields FROM orchestration.live_check_readings "
    "WHERE identity = %s AND project = %s AND issue_type = %s"
)


class LiveCheckStore:
    async def fits(
        self, uow: UnitOfWork, key: ReadingKey, since: datetime, *, lock: bool = False
    ) -> Screen | None:
        """The Fits reading read at `since` or later, or None. With `lock`, the reading's row is
        locked until the transaction ends, whatever it holds, so no other check keeps a reading
        between this read and a save after it."""
        query = _READING + " FOR UPDATE" if lock else _READING
        row = await (
            await uow.conn.execute(query, (key.stored, key.project, key.issue_type))
        ).fetchone()
        if row is None or row["state"] != "fits" or row["read_at"] < since:
            return None
        return _screen(row["fields"])

    async def give_back(self, uow: UnitOfWork, key: ReadingKey, lease: datetime | None) -> None:
        """Gives back `lease` if it is still this one's, and keeps the reading there."""
        if lease is None:
            return
        await uow.conn.execute(
            "UPDATE orchestration.live_check_readings SET leased_until = NULL "
            "WHERE identity = %s AND project = %s AND issue_type = %s AND leased_until = %s",
            (key.stored, key.project, key.issue_type, lease),
        )

    async def claim(
        self, uow: UnitOfWork, key: ReadingKey, since: datetime, until: datetime
    ) -> datetime | None:
        """Takes the lease to ask Jira until `until`, and returns it. None while another replica
        holds an unexpired lease, or once a Fits reading read at `since` or later is there."""
        row = await (
            await uow.conn.execute(
                "INSERT INTO orchestration.live_check_readings AS r "
                "(identity, project, issue_type, leased_until) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (identity, project, issue_type) DO UPDATE "
                "SET leased_until = EXCLUDED.leased_until "
                "WHERE (r.leased_until IS NULL OR r.leased_until < %s) "
                "AND NOT COALESCE(r.state = 'fits' AND r.read_at >= %s, false) "
                "RETURNING leased_until",
                (key.stored, key.project, key.issue_type, until, uow.now, since),
            )
        ).fetchone()
        return None if row is None else row["leased_until"]

    async def save(
        self, uow: UnitOfWork, key: ReadingKey, reading: Reading, lease: datetime | None
    ) -> None:
        """Keeps the reading, read now, and gives back `lease` if it is still this one's."""
        if isinstance(reading, Screen):
            state, words, fields = "fits", None, json([_field(f) for f in reading.fields])
        else:
            state, words, fields = reading.state, reading.words, None
        await uow.conn.execute(
            "INSERT INTO orchestration.live_check_readings AS r "
            "(identity, project, issue_type, state, words, fields, read_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (identity, project, issue_type) DO UPDATE SET state = EXCLUDED.state, "
            "words = EXCLUDED.words, fields = EXCLUDED.fields, read_at = EXCLUDED.read_at, "
            "leased_until = CASE WHEN r.leased_until = %s THEN NULL ELSE r.leased_until END",
            (key.stored, key.project, key.issue_type, state, words, fields, uow.now, lease),
        )


def _field(field: ScreenField) -> dict[str, Any]:
    return {
        "id": field.field_id,
        "name": field.name,
        "required": field.required,
        "default": field.has_default,
    }


def _screen(raw: object) -> Screen:
    fields: list[ScreenField] = []
    for item in json_list(raw):
        found: Mapping[str, Any] = json_object(item)
        field_id, name = found.get("id"), found.get("name")
        if isinstance(field_id, str) and isinstance(name, str):
            fields.append(
                ScreenField(
                    field_id, name, found.get("required") is True, found.get("default") is True
                )
            )
    return Screen(tuple(fields))
