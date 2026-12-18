"""A workflow's versions. Changing when it runs publishes a new version, and Undo publishes the
version before again, so the list only grows. Version 1 is the one it was set up with. The
watchlist publishes its own versions when its software changes (watchlist.py), with no change
recorded here. For a workflow n8n carries, a roll back, the yes put back, a fix and a change are
versions too (ENGINE-PLAN 2.5), each with the workflow n8n holds for it and its run digest. A
change made in n8n is never kept as a version (ADR 0058, decision 5): versions published in
n8n's editor are only those kept before the drift check."""

import re
from collections.abc import Collection, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal, cast

from platform_api.builder.layout import (
    CRON_DAYS,
    ROW,
    TYPE_VERSIONS,
    schedule_rule,
    when_label,
    without_note_line,
)
from platform_api.builder.models import (
    ScheduleChangeView,
    VersionChange,
    VersionMade,
    VersionSchedule,
    VersionView,
    Via,
)
from platform_api.db import Connection, UnitOfWork, json
from platform_api.orchestration import (
    BLOCK_OPTIONS,
    HIDDEN,
    TYPE_OF,
    Block,
    Day,
    Flow,
    Grade,
    Schedule,
    Unreadable,
    address_host,
    block_id,
    free_name,
    named_as_n8n_holds_them,
    parameters_as_n8n_runs,
    read_flow,
    schedule_intervals,
    shaped_like_a_key,
    workflow_digest,
    zone_name,
)
from platform_api.shared import UserId

type Where = Literal["portal", "n8n"]


@dataclass(frozen=True)
class ScheduleChange:
    """A change of when the workflow runs. None is no schedule: a workflow set up without one,
    or an Undo back to that."""

    by: UserId
    via: Via
    before: Schedule | None
    after: Schedule | None
    undid: int | None = None


@dataclass(frozen=True)
class Made:
    """How a version that is not a schedule change came about. `by` and `via` are the Portal
    person and place, None for a version published in n8n."""

    kind: VersionMade
    by: UserId | None
    via: Via | None
    back_to: int | None = None


@dataclass(frozen=True)
class Publication:
    """Who put a version live, and from where (D5). `by` is None for a publish in n8n by
    someone the People list can't match."""

    by: UserId | None
    where: Where


@dataclass(frozen=True)
class Held:
    """The workflow n8n holds for a version, as the platform keeps it, and its grade."""

    version_id: str
    document: dict[str, Any]
    grade: Grade
    findings: tuple[str, ...] = ()
    """Why it is not safe, in the safety checker's words."""


@dataclass(frozen=True)
class Version:
    number: int
    at: datetime
    change: ScheduleChange | None
    """None for the version it was set up with, and for a version the watchlist published."""
    made: Made | None = None
    held: Held | None = None
    """None for a workflow on the shared n8n workflow."""
    published: Publication | None = None
    """None for a version nobody has put live."""
    also: tuple[Publication, ...] = ()
    """Every earlier author of the workflow it puts back in use (ADR 0026)."""
    drawn: dict[str, Any] | None = None
    """The workflow the platform keeps for it, also for a draft's version n8n never held."""


def authors_of(version: Version) -> tuple[Publication, ...]:
    """Whose work a version's workflow is: its earlier authors, then its publisher. A version
    that puts it back in use keeps them all, so none of them can approve its runs."""
    found = (*version.also, *(() if version.published is None else (version.published,)))
    return tuple(dict.fromkeys(found))


def with_author(authors: Sequence[Publication], by: UserId) -> tuple[Publication, ...]:
    """A version's authors and whoever changed it from the Portal, so they can't approve its
    Deploy to live (I8) or its runs (ADR 0026)."""
    return tuple(dict.fromkeys((*authors, Publication(by, "portal"))))


def authors_json(authors: Sequence[Publication]) -> object:
    return json([{"by": a.by, "in": a.where} for a in authors])


def authors_from(value: object) -> tuple[Publication, ...]:
    rows = cast(list[dict[str, Any]], value) if isinstance(value, list) else []
    return tuple(
        Publication(None if row.get("by") is None else UserId(row["by"]), row["in"]) for row in rows
    )


@dataclass(frozen=True)
class Publish:
    """Publish a new version that runs on this schedule."""

    after: Schedule | None
    undid: int | None = None


@dataclass(frozen=True)
class AlreadyUndone:
    """The newest version is the Undo of the one asked, so asking again changes nothing."""


@dataclass(frozen=True)
class NoSuchVersion:
    pass


@dataclass(frozen=True)
class NotAScheduleChange:
    pass


@dataclass(frozen=True)
class ChangedSince:
    """A later version exists than the one the change was made from, so making it would throw
    that version away."""


@dataclass(frozen=True)
class InUseChanged:
    """Another version is in use than the one the person saw, so nothing changed."""


@dataclass(frozen=True)
class NotSafeToPublish:
    """The version would not pass the safety check now, so it is not put in use."""

    findings: tuple[str, ...]


@dataclass(frozen=True)
class DeletedInN8n:
    """n8n no longer has the workflow, so nothing can change there."""


@dataclass(frozen=True)
class NotApproved:
    """No Approver approved the version, and ADR 0058's point 4 doesn't let the platform write it
    with no yes either, so Roll back, Undo and Put back leave it out of the platform's n8n."""


@dataclass(frozen=True)
class SameAs:
    """The version is version `number` with only its schedule, or a yes before each write,
    changed, so it counts as that one does."""

    number: int


type Standing = Literal["approved", "never", "as_set_up"] | SameAs
"""How a version counts under ADR 0058's point 4. as_set_up: version 1, which counts as the
workflow was set up."""


def standing(version: Version) -> Standing:
    """approved: an Approver's yes to a fix (ADR 0055) or a change (ADR 0058, decision 5), then
    its test run, or a move onto a Planner layout from our own blocks. never: a change kept from
    n8n's editor before the drift check. Save schedule, Undo, Roll back and Add the yes back
    count as the version they were made from."""
    change, made = version.change, version.made
    if change is not None:
        return SameAs(version.number - 1 if change.undid is None else change.undid - 1)
    if made is None:
        return "as_set_up"
    match made.kind:
        case "fixed" | "changed" | "repository_renamed" | "moved_to_n8n":
            return "approved"
        case "published_in_n8n" | "settings_changed_in_n8n":
            return "never"
        case "rolled_back":
            return "never" if made.back_to is None else SameAs(made.back_to)
        case "yes_put_back":
            return SameAs(version.number - 1)


def approved(versions: Sequence[Version], number: int, set_up_approved: bool) -> bool:
    """Whether version `number` is one an Approver approved, or one point 4 lets the platform
    write with no new yes. `set_up_approved` says how version 1 came about: a set-up approval or
    a Planner layout from our own blocks, never a workflow made in n8n's editor."""
    by_number = {version.number: version for version in versions}
    while (version := by_number.get(number)) is not None:
        match standing(version):
            case "approved":
                return True
            case "never":
                return False
            case "as_set_up":
                return set_up_approved
            case SameAs(number=earlier) if earlier < number:
                number = earlier
            case SameAs():
                return False
    return False


def standing_source(versions: Sequence[Version], number: int) -> int | None:
    """The version whose own standing version `number` has: itself, or the one Save schedule,
    Undo, Roll back or Add the yes back made it from. None when nothing it came from stands."""
    by_number = {version.number: version for version in versions}
    while (version := by_number.get(number)) is not None:
        match standing(version):
            case "approved" | "as_set_up":
                return number
            case SameAs(number=earlier) if earlier < number:
                number = earlier
            case _:
                return None
    return None


type Undo = (
    Publish | AlreadyUndone | NoSuchVersion | NotAScheduleChange | ChangedSince | NotApproved
)


def undo(versions: Sequence[Version], asked: int, set_up_approved: bool) -> Undo:
    """What Undo of version `asked` does, given the versions newest first. Only the newest
    version is undone, so Undo never throws away someone else's later change. It puts back the
    version before, so only one an Approver approved (see `approved`)."""
    target = next((version for version in versions if version.number == asked), None)
    if target is None:
        return NoSuchVersion()
    if target.change is None:
        return NotAScheduleChange()
    newest = versions[0]
    if newest.number == asked:
        if not approved(versions, asked - 1, set_up_approved):
            return NotApproved()
        return Publish(target.change.before, undid=asked)
    if newest.change is not None and newest.change.undid == asked:
        return AlreadyUndone()
    return ChangedSince()


def _schedule_view(schedule: Schedule | None) -> VersionSchedule | None:
    if schedule is None:
        return None
    return VersionSchedule(day=schedule.day, at=schedule.at, time_zone=schedule.time_zone)


COMPARED: Final[frozenset[VersionMade]] = frozenset(
    {"published_in_n8n", "settings_changed_in_n8n", "fixed", "changed", "repository_renamed"}
)
"""The versions that say what they changed from the one before."""


def version_view(
    version: Version, running: int | None, before: Version | None = None
) -> VersionView:
    """`before` is the version before it, whose workflow a version made in n8n, or put live by a
    fix or a change through a sandbox copy, is compared with, in the words a change's approval
    leads with. A draft's version made through a sandbox copy is compared the same way, from the
    workflow the platform keeps for it. `running` is None for a draft, which runs none."""
    change, made, held, published = version.change, version.made, version.held, version.published
    published_there = made is not None and made.kind == "published_in_n8n"
    compared = made is not None and made.kind in COMPARED
    by = change.by if change is not None else made.by if made is not None else None
    if published_there and published is not None:
        by = published.by
    changes: list[str] = []
    # A draft's version is held by no n8n, so it is compared from the workflow drawn for it.
    after = held.document if held is not None else version.drawn if running is None else None
    if compared and after is not None:
        changes = changes_between(None if before is None else _document(before), after)
    return VersionView(
        version=version.number,
        at=version.at,
        by=by,
        via=change.via if change is not None else None if made is None else made.via,
        change=None
        if change is None
        else VersionChange(
            schedule=ScheduleChangeView(
                before=_schedule_view(change.before), after=_schedule_view(change.after)
            )
        ),
        undid=None if change is None else change.undid,
        running=version.number == running,
        made=None if made is None else made.kind,
        grade=None if held is None else held.grade,
        changes=changes,
        rolled_back_to=None if made is None else made.back_to,
        publisher_unknown=published_there and published is not None and published.by is None,
    )


def _document(version: Version) -> dict[str, Any] | None:
    return version.drawn if version.held is None else version.held.document


SCHEDULE_TYPE = "n8n-nodes-base.scheduleTrigger"
DAY_WORDS: Mapping[str, str] = {
    "every_day": "every day",
    "weekdays": "every weekday",
    "monday": "every Monday",
    "tuesday": "every Tuesday",
    "wednesday": "every Wednesday",
    "thursday": "every Thursday",
    "friday": "every Friday",
    "saturday": "every Saturday",
    "sunday": "every Sunday",
}
_DAY_OF_CRON: Mapping[tuple[object, ...], Day] = {
    tuple(days): day for day, days in CRON_DAYS.items()
}


def schedule_of(document: Mapping[str, Any] | None, team_zone: str) -> Schedule | None:
    """When the workflow runs, read back from its one Schedule Trigger and the zone it runs on,
    for a rule the Planner could have laid out: every day, or on days of the week, at an hour and
    minute. None for no schedule, or for a rule the Portal's schedule can't hold."""
    when = when_of(document)
    if when is None or document is None:
        return None
    return Schedule(*when, zone_name(_object(document.get("settings")), team_zone))


def when_of(document: Mapping[str, Any] | None) -> tuple[Day, str] | None:
    """The day and time of day of its one Schedule Trigger."""
    triggers = [
        node
        for node in _objects(None if document is None else document.get("nodes"))
        if node.get("type") == SCHEDULE_TYPE and not node.get("disabled")
    ]
    if len(triggers) != 1:
        return None
    intervals = schedule_intervals(_object(triggers[0].get("parameters")))
    if len(intervals) != 1:
        return None
    interval = intervals[0]
    hour, minute = interval.get("triggerAtHour"), interval.get("triggerAtMinute")
    if not isinstance(hour, int) or not isinstance(minute, int):
        return None
    at = f"{hour:02d}:{minute:02d}"
    field = interval.get("field", "days")
    if field == "days" and interval.get("daysInterval", 1) == 1:
        return "every_day", at
    days = interval.get("triggerAtDay")
    if field == "weeks" and interval.get("weeksInterval", 1) == 1 and isinstance(days, list):
        day = _DAY_OF_CRON.get(tuple(cast(list[object], days)))
        return None if day is None else (day, at)
    return None


def with_schedule(
    document: Mapping[str, Any], schedule: Schedule, use_case_id: str, error_workflow: str
) -> dict[str, Any] | None:
    """The workflow with its one Schedule Trigger running on `schedule`, on the schedule's time
    zone and the platform's error workflow, and every other block as it is, so saving a schedule
    never drops a step an Approver approved (ADR 0058, point 4). A trigger named for the time it
    ran at is named for the new one. With no trigger on yet, one goes beside Start from the
    Portal, joined to what that starts. None when more than one is on, or when there is neither
    one nor Start from the Portal to put one beside."""
    changed = deepcopy(dict(document))
    nodes = cast(list[dict[str, Any]], changed.setdefault("nodes", []))
    connections = cast(dict[str, Any], changed.setdefault("connections", {}))
    names = {str(node.get("name")) for node in nodes}
    triggers = [n for n in nodes if n.get("type") == SCHEDULE_TYPE and not n.get("disabled")]
    if len(triggers) > 1:
        return None
    if triggers:
        trigger, was = triggers[0], when_of(document)
        old = str(trigger.get("name"))
        trigger["parameters"] = {**_object(trigger.get("parameters")), **schedule_rule(schedule)}
        named_for_its_time = was is not None and old == when_label(Schedule(*was, ""))
        if named_for_its_time and when_label(schedule) not in names:
            trigger["name"] = when_label(schedule)
            if old in connections:
                connections[trigger["name"]] = connections.pop(old)
    else:
        start = next((n for n in nodes if n.get("type") == TYPE_OF["start"]), None)
        if start is None:
            return None
        name = free_name(when_label(schedule), names)
        x, y = cast(list[float], start.get("position") or [0, 0])
        nodes.append(
            {
                "id": block_id(use_case_id, name),
                "name": name,
                "type": SCHEDULE_TYPE,
                "typeVersion": TYPE_VERSIONS["schedule"],
                "position": [x, y - ROW],
                "parameters": schedule_rule(schedule),
            }
        )
        starts: dict[str, Any] = connections.get(str(start.get("name"))) or {"main": [[]]}
        connections[name] = deepcopy(starts)
    changed["settings"] = {
        **_object(changed.get("settings")),
        "timezone": schedule.time_zone,
        "errorWorkflow": error_workflow,
    }
    return changed


def _object(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _objects(value: object) -> list[dict[str, Any]]:
    items = cast(list[object], value) if isinstance(value, list) else []
    return [_object(item) for item in items if _object(item)]


def schedule_words(day: Day, at: str) -> str:
    """As "every day at 7:30"."""
    hour, minute = at.split(":")
    return f"{DAY_WORDS[day]} at {int(hour)}:{minute}"


SETTING_WORDS: Mapping[str, str] = {
    "errorWorkflow": "the error workflow",
    "timezone": "the time zone",
    "saveManualExecutions": "keeping its checks",
    "saveExecutionProgress": "saving its progress",
    "callerPolicy": "who may call it",
    "executionTimeout": "its time limit",
    "executionOrder": "the order its blocks run in",
}


SETTING_FILLS: Mapping[str, Any] = {"binaryMode": "separate"}
"""Settings n8n's editor writes in on every save, at the value n8n runs a workflow without them.
It writes executionOrder "v1" too, but n8n runs a workflow without one in the old order."""

PARAMETER_FILLS: Mapping[str, Mapping[str, Any]] = {
    "n8n-nodes-base.if": {"conditions": {"options": {"leftValue": ""}}},
}
"""n8n's own value for a parameter one of its blocks leaves out, which n8n fills in before it
runs. Its editor leaves a parameter at that value out as it saves, or writes it in, so a block
nobody touched would read as changed. Only n8n's blocks a layout writes otherwise than the editor
saves them, as docs/evidence/n8n-editor-save shows. Our own blocks read as n8n runs them from
the defaults the pack declares (`parameters_as_n8n_runs`)."""


def settings_as_n8n_runs(settings: Mapping[str, Any] | None) -> dict[str, Any]:
    """Settings as n8n runs with them: a setting with no value is one left out."""
    given = {key: value for key, value in (settings or {}).items() if value is not None}
    return {**SETTING_FILLS, **given}


def same_settings(ran: Mapping[str, Any] | None, deployed: Mapping[str, Any] | None) -> bool:
    """Whether an execution runs with the settings a version was deployed with, each as n8n runs
    with them: n8n fills in the ones it runs with by default, such as binaryMode (spike DG-S2)."""
    return settings_as_n8n_runs(ran) == settings_as_n8n_runs(deployed)


def as_n8n_runs(document: Mapping[str, Any]) -> dict[str, Any]:
    """The workflow with n8n's own value wherever a block leaves one out, and each of the platform's
    keys under the name n8n holds it by (`named_as_n8n_holds_them`), so two workflows n8n runs the
    same way compare equal however its editor saved them."""
    document = named_as_n8n_holds_them(document)
    nodes = document.get("nodes")
    if not isinstance(nodes, list):
        return document
    return {**document, "nodes": [_node_as_n8n_runs(node) for node in cast(list[object], nodes)]}


def _node_as_n8n_runs(node: object) -> object:
    given = _object(node)
    kind, parameters = given.get("type"), given.get("parameters")
    if not isinstance(kind, str) or not isinstance(parameters, dict):
        return node
    ours = parameters_as_n8n_runs(kind, cast(dict[str, Any], parameters))
    filled = _filled(PARAMETER_FILLS.get(kind, {}), ours)
    if kind == SCHEDULE_TYPE:
        filled["rule"] = {**_object(filled.get("rule")), "interval": schedule_intervals(filled)}
    return {**given, "parameters": filled}


def _filled(fills: Mapping[str, Any], given: Mapping[str, Any]) -> dict[str, Any]:
    filled = {**fills, **given}
    for key, fill in fills.items():
        value = given.get(key)
        if isinstance(fill, Mapping) and isinstance(value, Mapping):
            filled[key] = _filled(cast(Mapping[str, Any], fill), cast(Mapping[str, Any], value))
    return filled


def settings_changed(
    before: Mapping[str, Any] | None, after: Mapping[str, Any] | None
) -> str | None:
    """Which settings differ, in plain words, or None when none do."""
    return ", ".join(settings_that_differ(before, after)) or None


def settings_that_differ(
    before: Mapping[str, Any] | None, after: Mapping[str, Any] | None
) -> list[str]:
    """Each setting that differs, in plain words, the safety checker's first. The order n8n keeps
    them in is no change."""
    old, new = settings_as_n8n_runs(before), settings_as_n8n_runs(after)
    keys = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
    named = [key for key in SETTING_WORDS if key in keys]
    others = sorted(keys - set(SETTING_WORDS))
    return [*(SETTING_WORDS[key] for key in named), *(f"“{key}”" for key in others)]


NO_CHANGE = "No change to its blocks."


def is_yes_to(
    digest: str, digests_before: Collection[str], asked: str, pressed: str | None
) -> bool:
    """Whether a yes asked with `asked`, on a deploy pressed with `pressed`, is a yes to a version
    whose digest is `digest` now: the deploy stands on that digest, as `digest_again` keeps it,
    and `asked` is it or one the same stored document had before a release worked it out again
    (ADR 0061, amended for I28). A statement that puts a new document in a version clears
    those."""
    return pressed == digest and (asked == digest or asked in digests_before)


def run_digest(document: Mapping[str, Any]) -> str:
    """The digest of a workflow as n8n runs it: its blocks, how they connect and its settings,
    each with n8n's own value wherever it is left out. Its name and its pinned output are left
    out, as n8n runs neither. The platform records it with each version it writes to its n8n,
    and the versions sweep compares what n8n runs with it (ADR 0058, decision 5)."""
    shown = as_n8n_runs(document)
    return workflow_digest(
        {
            "nodes": shown.get("nodes") or [],
            "connections": shown.get("connections") or {},
            "settings": settings_as_n8n_runs(_object(shown.get("settings"))),
        }
    )


async def digest_again(conn: Connection, use_case_id: str) -> dict[str, str]:
    """Each run digest stored for the workflow's versions, worked out again from the version's own
    record under this release's rule, and each deploy record's with it, so a record still finds
    its version (`deploys.counted_for`). A deploy that ended without going live gets its press's
    digest worked out again too, so the draft's page and a test run after a failed test still
    find the version it was pressed on. A deploy still on its way moves to the new digest of the
    stored version it names and keeps its yes, and so does the record of a version put back over
    n8n's draft. The version keeps its old digest among `digests_before`. Every
    writer stores a version's digest from the record it keeps with it, so only a release that
    reads n8n's defaults otherwise, as one that fills in a block's new parameter, makes them
    differ. What n8n holds is never read, so a change in n8n still differs from the record. A
    digest some version has no readable record for, or whose versions now digest differently,
    stays as it is. Hold the workflow's row. The digests that changed, old to new."""
    rows = await (
        await conn.execute(
            "SELECT digest, document FROM builder.use_case_versions"
            " WHERE use_case_id = %s AND digest IS NOT NULL",
            (use_case_id,),
        )
    ).fetchall()
    now: dict[str, set[str | None]] = {}
    for row in rows:
        document = _object(row["document"])
        readable = isinstance(document.get("nodes"), list)
        now.setdefault(row["digest"], set()).add(run_digest(document) if readable else None)
    again: dict[str, str] = {}
    for old, digests in now.items():
        new = digests.pop() if len(digests) == 1 else None
        if new is not None and new != old:
            again[old] = new
    if again:
        # One statement each, so a digest changed here is never changed again by another's turn.
        mapping = (list(again), list(again.values()), use_case_id)
        await conn.execute(
            "UPDATE builder.use_case_versions v SET digest = m.new,"
            " digests_before = array_append(v.digests_before, m.old)"
            " FROM unnest(%s::text[], %s::text[]) AS m(old, new)"
            " WHERE v.use_case_id = %s AND v.digest = m.old",
            mapping,
        )
        # A deploy keeps its yes on the new digest only when the version it names is stored, its
        # press digest is the one that version had last, stored with its document, and the new
        # one is worked out from that same document (ADR 0061, amended for I28). The request and
        # its decisions keep the digest the Approver saw, which the version keeps as one before.
        await conn.execute(
            "UPDATE builder.deploys d SET digest = v.digest"
            " FROM unnest(%s::text[], %s::text[]) AS m(old, new), builder.use_case_versions v"
            " WHERE d.use_case_id = %s AND d.digest = m.old"
            " AND v.use_case_id = d.use_case_id AND v.version = d.revision AND v.digest = m.new"
            " AND m.old = v.digests_before[array_upper(v.digests_before, 1)]",
            mapping,
        )
        await conn.execute(
            "UPDATE builder.drafts_put_back p SET digest = v.digest"
            " FROM unnest(%s::text[], %s::text[]) AS m(old, new), builder.use_case_versions v"
            " WHERE p.use_case_id = %s AND p.digest = m.old"
            " AND v.use_case_id = p.use_case_id AND v.version = p.version AND v.digest = m.new",
            mapping,
        )
        await conn.execute(
            "UPDATE builder.deploys d SET run_digest = m.new"
            " FROM unnest(%s::text[], %s::text[]) AS m(old, new)"
            " WHERE d.use_case_id = %s AND d.run_digest = m.old",
            mapping,
        )
        await conn.execute(
            "UPDATE builder.deploys d SET digest = m.new"
            " FROM unnest(%s::text[], %s::text[]) AS m(old, new)"
            " WHERE d.use_case_id = %s AND d.digest = m.old"
            " AND d.state IN ('test_failed', 'failed', 'declined', 'withdrawn', 'expired')",
            mapping,
        )
    return again


def changes_between(
    before: Mapping[str, Any] | None, after: Mapping[str, Any], say_hidden: bool = False
) -> list[str]:
    """What differs from one workflow to the next, in plain words: when it runs, each block
    deleted, added, turned off or on, or changed by name, with a new version of its block, a new
    key or other options, then how the blocks connect and its settings. A plain comparison of
    the two workflows as n8n runs them, never a guess at why. `say_hidden` says when a new value
    isn't shown (`not_shown`)."""
    after = as_n8n_runs(after)
    before = None if before is None else as_n8n_runs(before)
    try:
        new = read_flow(after)
        old = None if before is None else read_flow(before)
    except Unreadable:
        return ["Changed in a way our platform can’t read."]
    if before is None or old is None:
        return ["Published in n8n."]
    lines: list[str] = []
    when_before, when_after = when_of(before), when_of(after)
    if when_before != when_after:
        lines.append(
            "No longer runs on a schedule."
            if when_after is None
            else f"Now runs {schedule_words(*when_after)}."
        )
    schedule_said = when_before != when_after and when_after is not None
    paired = paired_blocks(old, new)
    kept = set(paired.values())
    lines.extend(f"Deleted “{name}”." for name in old.blocks if name not in kept)
    for name, block in new.blocks.items():
        if name not in paired:
            lines.append(f"Added “{name}”.")
            continue
        was = old.blocks[paired[name]]
        if was.name != name:
            lines.append(f"Renamed “{was.name}” to “{name}”.")
        if was.disabled != block.disabled:
            lines.append(f"Turned {'off' if block.disabled else 'on'} “{name}”.")
        changed = (was.type, written(was)) != (block.type, written(block))
        said = schedule_said and block.type == SCHEDULE_TYPE == was.type
        if changed and not said:
            held_back = not_shown(was, block) if say_hidden else ""
            lines.append(f"{changed_words(name, was, block)}{held_back}")
        if was.type != block.type:
            continue
        if was.version != block.version:
            lines.append(f"Changed “{name}” to another version of its block.")
        if key_ids(was) != key_ids(block):
            lines.append(f"Changed the key on “{name}”.")
        if (options := _options_changed(was, block)) is not None:
            lines.append(f"Changed {options} on “{name}”.")
    if _rewired(before, after, paired):
        lines.append("Changed how the blocks connect.")
    if (settings := settings_changed(old.settings, new.settings)) is not None:
        lines.append(f"Changed its settings: {settings}.")
    return lines or [NO_CHANGE]


def runs_as(base: Mapping[str, Any], copy: Mapping[str, Any]) -> bool:
    """Whether a copy, changed and put back as it was or not changed at all, is what it was
    copied from as n8n runs it, so there is nothing to keep or approve (walks, 12 Dec 2026).
    Done compares the two then, never what was done in between."""
    same_name = copy.get("name") == base.get("name")
    return same_name and changes_between(base, copy) == [NO_CHANGE]


SHOWN_SETTINGS: Final[Mapping[str, frozenset[str]]] = {
    "CUSTOM.wabRead": frozenset({"place"}),
    "CUSTOM.wabProposeChange": frozenset({"place"}),
    "CUSTOM.wabTell": frozenset({"what"}),
    "n8n-nodes-base.github": frozenset({"owner", "repository"}),
    "n8n-nodes-base.httpRequest": frozenset({"url"}),
}
"""The only settings whose old and new value a change line shows, by block type: names and places
that are never secret by design (a repository, where our block reads or proposes, how our block
tells) and an address, which shows only its scheme and host. A path allows what is under
it. Every other setting is named and never shown: a Set value, a condition operand, a query
parameter, a header, a password, a title or a message may hold what a person typed, and a secret
with it. A test holds this within the paths a fix may change (fixing/scope.py MAY_CHANGE)."""


def leaves(value: object, path: str = "") -> dict[str, object]:
    """Every setting of a block as a dotted path to its value. A list or a mapping with nothing
    in it is a value of its own."""
    match value:
        case Mapping() if value:
            found: dict[str, object] = {}
            for key, inner in cast(Mapping[str, object], value).items():
                found.update(leaves(inner, f"{path}.{key}" if path else str(key)))
            return found
        case list() if value:
            found = {}
            for at, inner in enumerate(cast(list[object], value)):
                found.update(leaves(inner, f"{path}[{at}]"))
            return found
        case _:
            return {path: value} if path else {}


def may_show(kind: str, path: str) -> bool:
    flat = re.sub(r"\[\d+\]", "[]", path)
    return any(
        flat == shown or flat.startswith((f"{shown}.", f"{shown}["))
        for shown in SHOWN_SETTINGS.get(kind, ())
    )


def _setting_name(path: str, shown: bool) -> str:
    """A setting as a line names it: its whole path where its value is shown, else only the
    top of it, since a path below a setting can hold anything a person typed. Never a name
    shaped like a key."""
    named = path if shown else re.split(r"[.\[]", path, maxsplit=1)[0]
    return "a setting" if shaped_like_a_key(named) or not named else named


def host_of(value: object) -> str | None:
    """An address as its scheme and its whole host, with no user, port, path, query or fragment: a
    webhook address holds its secret in the path. None for one that isn't a plain address, such as
    an expression, and for one n8n may read another way, such as a host with a letter that only
    looks like ours. A host written as xn-- shows so, which is the name it really has."""
    if not isinstance(value, str) or value.startswith("="):
        return None
    scheme, marked, _ = value.strip().partition("://")
    host = address_host(value)
    if not marked or scheme.lower() not in ("http", "https") or host is None:
        return None
    return f"{scheme.lower()}://{f'[{host}]' if ':' in host else host}"


def _address_words(old: object, new: object) -> str:
    """What changed in an address: each host that can be read, or the one host both have. Never a
    host shaped like a key."""
    before, after = (
        None if host is None or shaped_like_a_key(host) else host
        for host in (host_of(old), host_of(new))
    )
    if before and before == after:
        return f"the address changed, still at {after}"
    from_ = f" from {before}" if before else ""
    to = f" to {after}" if after else ""
    return f"the address changed{from_}{to}"


def shown_value(path: str, value: object) -> str | None:
    """A value of a setting that may be shown, as the line says it, or None when it is no plain
    value. A value shaped like a key is never shown."""
    if shaped_like_a_key(value):
        return HIDDEN
    match value:
        case bool():
            return "true" if value else "false"
        case int() | float():
            return str(value)
        case str():
            return f"“{value}”"
        case _:
            return None


SET_TYPE: Final = "n8n-nodes-base.set"
IF_TYPE: Final = "n8n-nodes-base.if"
NOTE_TYPE: Final = "n8n-nodes-base.stickyNote"
FIELDS: Final = "assignments"
"""Where a Set block keeps the fields it sets, each with n8n's id, its name, its type and its
value."""


def _fields(parameters: Mapping[str, object]) -> dict[str, Mapping[str, object]]:
    """A Set block's fields, each by n8n's id for it, else by its name."""
    held = parameters.get(FIELDS)
    listed = cast(Mapping[str, object], held).get(FIELDS) if isinstance(held, Mapping) else None
    found: dict[str, Mapping[str, object]] = {}
    for field in cast(list[object], listed) if isinstance(listed, list) else []:
        if isinstance(field, Mapping):
            one = cast(Mapping[str, object], field)
            found[str(one.get("id") or one.get("name"))] = one
    return found


def _field_name(field: Mapping[str, object]) -> str | None:
    """A field's name, which is safe to show, as its value isn't. None for a name shaped like a
    key."""
    named = field.get("name")
    if not isinstance(named, str) or not named or shaped_like_a_key(named):
        return None
    return f"“{named}”"


def _field_words(was: Mapping[str, object], now: Mapping[str, object]) -> list[str]:
    """Each field a Set block's change touched, by its name: changed, removed or new."""
    old, new = _fields(was), _fields(now)
    parts: list[str] = []
    for key in [*old, *(k for k in new if k not in old)]:
        if old.get(key) == new.get(key):
            continue
        named = _field_name(new.get(key) or old[key])
        field = f"the field {named}" if named else "a field"
        if key not in new:
            parts.append(f"{field} was removed")
        elif key not in old:
            parts.append(f"a new field {named}" if named else "a new field")
        else:
            parts.append(field)
    return parts


def written(block: Block) -> dict[str, Any]:
    """A block's parameters as a person wrote them: a note without the line the platform puts
    under its heading, which says who made the workflow and who changed it."""
    if block.type == NOTE_TYPE:
        return without_note_line(block.parameters)
    parameters = dict(block.parameters)
    if block.type == IF_TYPE and isinstance(conditions := parameters.get("conditions"), Mapping):
        # Our If layout writes the filter's version 2, and n8n's editor writes its own newer version
        # whenever a condition is touched. That is n8n's rewrite, never a condition a person changed
        # (walk, 12 Dec 2026).
        held = cast(Mapping[str, Any], conditions)
        if isinstance(options := held.get("options"), Mapping):
            kept = {k: v for k, v in cast(Mapping[str, Any], options).items() if k != "version"}
            parameters["conditions"] = {**held, "options": kept}
    return parameters


TELL_WHAT: Final[Mapping[str, str]] = {
    "result": "posts the run’s result",
    "only_when_something_to_report": "posts only when there is something to report",
}
"""A Tell's `what` option in the words its label has, not its value (W16h B8)."""
TELL_TYPE: Final = "CUSTOM.wabTell"


def changed_words(name: str, was: Block, now: Block) -> str:
    """Every changed setting of a block by name, whole: what draws the line cuts it. The old and
    new value come only for a setting a change may show (`SHOWN_SETTINGS`). A Set block's fields
    are named one by one. A note is words for people, so its change is said in one line. A block
    of another kind has no settings to compare."""
    if was.type != now.type:
        return f"Changed “{name}”."
    if now.type == NOTE_TYPE:
        return "Changed the note."
    old, new = leaves(written(was)), leaves(written(now))
    named = [
        path
        for path in [*old, *(p for p in new if p not in old)]
        if old.get(path, _GONE) != new.get(path, _GONE)
    ]
    parts: list[str] = []
    for path in dict.fromkeys(
        _setting_name(p, may_show(was.type, p)) if not may_show(was.type, p) else p for p in named
    ):
        if was.type == SET_TYPE and path == FIELDS:
            fields = _field_words(was.parameters, now.parameters)
            parts.extend(fields or [f"{path} changed"])
            continue
        if not may_show(was.type, path):
            parts.append(f"{path} changed")
            continue
        before, after = (
            shown_value(path, old[path]) if path in old else None,
            shown_value(path, new[path]) if path in new else None,
        )
        if was.type == TELL_TYPE and path == "what" and new.get(path) in TELL_WHAT:
            parts.append(TELL_WHAT[str(new[path])])
        elif path == "url" and was.type == "n8n-nodes-base.httpRequest":
            parts.append(_address_words(old.get(path), new.get(path)))
        elif path not in new:
            parts.append(f"{_setting_name(path, True)} was removed")
        elif path not in old:
            parts.append(f"{_setting_name(path, True)} was set")
        elif before and after:
            parts.append(f"{_setting_name(path, True)} from {before} to {after}")
        else:
            parts.append(f"{_setting_name(path, True)} changed")
    return f"Changed “{name}”: {', '.join(parts)}." if parts else f"Changed “{name}”."


_GONE: Final = object()
NOT_SHOWN: Final = "The new value isn’t shown, because it may hold a secret."
NOT_ALL_SHOWN: Final = "The rest of the address isn’t shown, because it may hold a secret."


def not_shown(was: Block, now: Block) -> str:
    """The sentence after `changed_words` when a setting has a new value the line leaves out
    (ADR 0074, section 3). Empty when every new value shows, and for a setting only taken away."""
    if was.type != now.type or now.type == NOTE_TYPE:
        return ""
    old, new = leaves(written(was)), leaves(written(now))
    rest = False
    for path, value in new.items():
        if old.get(path, _GONE) == value:
            continue
        if was.type == SET_TYPE and path.startswith(FIELDS):
            before, after = _fields(was.parameters), _fields(now.parameters)
            if any(before.get(key) != field for key, field in after.items()):
                return f" {NOT_SHOWN}"
        elif not may_show(was.type, path) or shown_value(path, value) == HIDDEN:
            return f" {NOT_SHOWN}"
        elif path == "url" and was.type == "n8n-nodes-base.httpRequest":
            host = host_of(value)
            if host is None or shaped_like_a_key(host):
                return f" {NOT_SHOWN}"
            rest = rest or str(value).strip().rstrip("/").lower() != host
    return f" {NOT_ALL_SHOWN}" if rest else ""


def paired_blocks(old: Flow, new: Flow) -> dict[str, str]:
    """Each block of `new` that `old` has, with its name in `old`. A block is found by the id
    n8n keeps as its editor renames it, then by its name, which it keeps when a move between
    n8ns gives it another id."""
    by_id = {block.id: name for name, block in old.blocks.items() if block.id is not None}
    paired: dict[str, str] = {}
    for name, block in new.blocks.items():
        was = None if block.id is None else by_id.get(block.id)
        if was is not None and was not in paired.values():
            paired[name] = was
    for name in new.blocks:
        if name not in paired and name in old.blocks and name not in paired.values():
            paired[name] = name
    return paired


type Link = tuple[str, str, int, str, str, int]
"""From a block's exit to another's input: the block, the kind of link, the exit, then the block it
leads to, the kind of input and which one."""


def links_of(document: Mapping[str, Any]) -> list[Link]:
    """Every link n8n holds between two blocks, the ai_ links of an agent's tools, model and memory
    included."""
    return [
        (source, kind, at, target["node"], target.get("type", "main"), target.get("index", 0))
        for source, kinds in _object(document.get("connections")).items()
        for kind, exits in _object(kinds).items()
        for at, targets in enumerate(cast(list[object], exits or []))
        for target in _objects(targets)
    ]


def _rewired(
    before: Mapping[str, Any], after: Mapping[str, Any], paired: Mapping[str, str]
) -> bool:
    """Whether two blocks both versions have are linked in one of them and not in the other, not
    even through a block only the other has. A link lost or won with such a block is that block's
    own line, which says it was added or deleted."""
    then = {was: name for name, was in paired.items()}
    now = {name: name for name in paired}
    direct_then, all_then = _links_between(before, then)
    direct_now, all_now = _links_between(after, now)
    return not (direct_then <= all_now and direct_now <= all_then)


def _links_between(
    document: Mapping[str, Any], names: Mapping[str, str]
) -> tuple[set[Link], set[Link]]:
    """The links straight from one block in `names` to another, and those with the ones that go
    there through any other blocks, under the names in `names`."""
    links = links_of(document)
    direct: set[Link] = set()
    through: set[Link] = set()
    for link in links:
        source, kind, at = link[:3]
        if source not in names:
            continue
        left = [link]
        passed = set[str]()
        while left:
            leads, _, _, target, into, index = left.pop()
            if target in names:
                found = (names[source], kind, at, names[target], into, index)
                (direct if leads == source else through).add(found)
            elif target not in passed:
                passed.add(target)
                left += [then for then in links if then[0] == target]
    return direct, direct | through


def _options_changed(was: Block, block: Block) -> str | None:
    """Which of a block's options differ, by the names n8n's editor shows them under. An option
    left out is one n8n runs it without."""
    keys = {
        key
        for key in was.options.keys() | block.options.keys()
        if was.options.get(key) != block.options.get(key)
    }
    if not keys:
        return None
    named = [label for key, label in BLOCK_OPTIONS.items() if key in keys]
    others = sorted(keys - set(BLOCK_OPTIONS))
    return ", ".join([*named, *(f"“{key}”" for key in others)])


def key_ids(block: Block) -> dict[str, object]:
    """The keys a block names, by credential type, each by its id. n8n keeps a key's name beside
    it, which can change while the key stays the same."""
    return {
        kind: named.get("id") if isinstance(named, dict) else named
        for kind, named in block.credentials.items()
    }


def _schedule_json(schedule: Schedule | None) -> object:
    if schedule is None:
        return None
    return json({"day": schedule.day, "at": schedule.at, "time_zone": schedule.time_zone})


def _schedule_of(value: Mapping[str, Any] | None) -> Schedule | None:
    if value is None:
        return None
    return Schedule(value["day"], value["at"], value["time_zone"])


def _version_of(row: Mapping[str, Any]) -> Version:
    change = (
        None
        if row["changed_by"] is None
        else ScheduleChange(
            UserId(row["changed_by"]),
            row["via"],
            _schedule_of(row["schedule_before"]),
            _schedule_of(row["schedule_after"]),
            row["undid"],
        )
    )
    return Version(row["version"], row["created_at"], change)


def _made_of(row: Mapping[str, Any]) -> Made | None:
    if row["made"] is None:
        return None
    by = None if row["made_by"] is None else UserId(row["made_by"])
    return Made(row["made"], by, row["made_via"], row["back_to"])


async def versions_of(conn: Connection, use_case_id: str) -> list[Version]:
    """Newest first."""
    rows = await (
        await conn.execute(
            "SELECT v.version, v.created_at, c.changed_by, c.via, c.schedule_before,"
            " c.schedule_after, c.undid, v.made, v.made_by, v.made_via, v.back_to,"
            " v.n8n_version_id, v.document, v.grade, v.published_by, v.published_in, v.findings,"
            " v.also"
            " FROM builder.use_case_versions v"
            " LEFT JOIN builder.use_case_version_changes c"
            " ON c.use_case_id = v.use_case_id AND c.version = v.version"
            " WHERE v.use_case_id = %s ORDER BY v.version DESC",
            (use_case_id,),
        )
    ).fetchall()
    versions: list[Version] = []
    for row in rows:
        held = None
        if row["n8n_version_id"] is not None:
            findings = tuple(row["findings"] or ())
            held = Held(row["n8n_version_id"], row["document"], row["grade"], findings)
        published = None
        if row["published_in"] is not None:
            by = None if row["published_by"] is None else UserId(row["published_by"])
            published = Publication(by, row["published_in"])
        versions.append(
            Version(
                row["version"],
                row["created_at"],
                _version_of(row).change,
                _made_of(row),
                held,
                published,
                authors_from(row["also"]),
                row["document"],
            )
        )
    return versions


async def add_version(
    uow: UnitOfWork,
    use_case_id: str,
    newest: int,
    source: int,
    held: Held,
    made: Made,
    published: Publication | None,
    also: Sequence[Publication],
    draft: str,
) -> int:
    """Writes the version after `newest`, the current one, as a copy of version `source`, its
    agents included, holding the workflow n8n holds now, and makes it the current one. `also` is
    every author of the workflow it puts back, who join its runs (ADR 0026). `draft` is n8n's
    draft after it. The caller holds the use case's row."""
    version = newest + 1
    await uow.conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, document, digest, grade, published_by,"
        " published_in, made, made_by, made_via, back_to, also, findings)"
        " SELECT use_case_id, %s, template, name, instruction, params, %s, %s, %s, %s, %s, %s,"
        " %s, %s, %s, %s, %s, %s, %s FROM builder.use_case_versions"
        " WHERE use_case_id = %s AND version = %s",
        (
            version,
            uow.now,
            held.version_id,
            json(held.document),
            run_digest(held.document),
            held.grade,
            None if published is None else published.by,
            None if published is None else published.where,
            made.kind,
            made.by,
            made.via,
            made.back_to,
            authors_json(also),
            json(list(held.findings)),
            use_case_id,
            source,
        ),
    )
    await uow.conn.execute(
        "INSERT INTO builder.use_case_cards (use_case_id, version, position, card_id,"
        ' card_version, "values") SELECT use_case_id, %s, position, card_id, card_version,'
        ' "values" FROM builder.use_case_cards WHERE use_case_id = %s AND version = %s',
        (version, use_case_id, source),
    )
    await uow.conn.execute(
        "UPDATE builder.use_cases SET current_version = %s, n8n_draft_id = %s"
        " WHERE use_case_id = %s",
        (version, draft, use_case_id),
    )
    return version


async def publish(uow: UnitOfWork, use_case_id: str, newest: int, change: ScheduleChange) -> None:
    """Writes the version after `newest` as a copy of it, agents included, with the change, and
    makes it the current one. The caller holds the use case's row."""
    version = newest + 1
    await uow.conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at) SELECT use_case_id, %s, template, name, instruction,"
        " params, %s FROM builder.use_case_versions WHERE use_case_id = %s AND version = %s",
        (version, uow.now, use_case_id, newest),
    )
    await uow.conn.execute(
        "INSERT INTO builder.use_case_cards (use_case_id, version, position, card_id,"
        ' card_version, "values") SELECT use_case_id, %s, position, card_id, card_version,'
        ' "values" FROM builder.use_case_cards WHERE use_case_id = %s AND version = %s',
        (version, use_case_id, newest),
    )
    await uow.conn.execute(
        "INSERT INTO builder.use_case_version_changes (use_case_id, version, changed_by, via,"
        " schedule_before, schedule_after, undid) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            use_case_id,
            version,
            change.by,
            change.via,
            _schedule_json(change.before),
            _schedule_json(change.after),
            change.undid,
        ),
    )
    await uow.conn.execute(
        "UPDATE builder.use_cases SET current_version = %s WHERE use_case_id = %s",
        (version, use_case_id),
    )
