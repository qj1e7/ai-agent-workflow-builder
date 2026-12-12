"""Whose work each part of a version is (ADR 0061, amended for I28): only work still in the
version makes an author, and nothing that stays in it loses one."""

from copy import deepcopy
from typing import Any

from platform_api.builder.versions import Publication
from platform_api.builder.work import WHEN, Kept, Work, authors_in, work_after
from platform_api.shared import UserId

TRIGGER = "Every day at 9:00"


def by(*people: str) -> tuple[Publication, ...]:
    return tuple(Publication(UserId(p), "portal") for p in people)


def at(hour: int, name: str = TRIGGER) -> dict[str, Any]:
    return {
        "id": "trigger",
        "name": name,
        "type": "n8n-nodes-base.scheduleTrigger",
        "typeVersion": 1.2,
        "position": [0, 0],
        "parameters": {
            "rule": {"interval": [{"field": "days", "triggerAtHour": hour, "triggerAtMinute": 0}]}
        },
    }


def workflow(hour: int | None = 9, post: str = "Hello", extra: bool = False) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = [
        {
            "id": "post",
            "name": "Post",
            "type": "n8n-nodes-base.noOp",
            "typeVersion": 1,
            "position": [200, 0],
            "parameters": {"text": post},
        }
    ]
    connections: dict[str, Any] = {}
    if hour is not None:
        nodes.append(at(hour))
        connections[TRIGGER] = {"main": [[{"node": "Post", "type": "main", "index": 0}]]}
    if extra:
        nodes.append(
            {
                "id": "extra",
                "name": "Extra",
                "type": "n8n-nodes-base.noOp",
                "typeVersion": 1,
                "position": [400, 0],
                "parameters": {},
            }
        )
    return {
        "nodes": nodes,
        "connections": connections,
        "settings": {"timezone": "Asia/Singapore", "errorWorkflow": "err"},
    }


def worked(*args: Any, **kwargs: Any) -> Work:
    work = work_after(*args, **kwargs)
    assert work is not None
    return work


def kept(version: int, document: dict[str, Any], work: Work | None, *also: str) -> Kept:
    return Kept(version, document, work, by(*also))


def test_a_new_time_replaces_whoever_set_the_old_one_and_keeps_the_blocks_authors():
    v1 = kept(1, workflow(), {WHEN: by("dave"), "block:Post": by("alice")})

    work = work_after([], v1, workflow(10), by("carol"))

    assert work == {WHEN: by("carol"), "block:Post": by("alice")}


def test_a_new_time_on_a_trigger_named_for_its_time_still_replaces_it():
    before = workflow()
    after = deepcopy(before)
    after["nodes"][1] = at(10, "Every day at 10:00")
    after["connections"] = {"Every day at 10:00": after["connections"].pop(TRIGGER)}
    v1 = kept(1, before, {WHEN: by("dave"), "block:Post": by("alice")})

    assert worked([], v1, after, by("carol"))[WHEN] == by("carol")


def test_a_changed_block_keeps_its_authors_and_adds_who_changed_it():
    v1 = kept(1, workflow(), {WHEN: by("dave"), "block:Post": by("alice")})

    work = work_after([], v1, workflow(post="Bye"), by("bob"))

    assert work == {WHEN: by("dave"), "block:Post": by("alice", "bob")}


def test_a_deleted_block_takes_its_authors_with_it():
    v1 = kept(
        1,
        workflow(extra=True),
        {WHEN: by("dave"), "block:Post": by("alice"), "block:Extra": by("erin")},
    )

    work = work_after([], v1, workflow(), by("bob"))

    assert work is not None and "erin" not in {a.by for a in authors_in(work)}


def test_a_block_added_as_another_goes_keeps_the_gone_block_s_authors():
    """It may be the same block under a new name and a new id."""
    before = workflow()
    after = deepcopy(before)
    after["nodes"][0] = {**after["nodes"][0], "id": "new", "name": "Post it"}
    after["connections"][TRIGGER]["main"][0][0]["node"] = "Post it"
    v1 = kept(1, before, {WHEN: by("dave"), "block:Post": by("alice")})

    work = work_after([], v1, after, by("bob"))

    assert work is not None and work["block:Post it"] == by("bob", "alice")


def test_a_roll_back_gets_the_older_version_s_authors_and_an_owner_who_joined_later():
    """Dave took the 9:00 time over in version 2 without changing it. Carol moved it in version
    3. A roll back to version 1, with 9:00, gets Dave back, though version 1 never named him."""
    v1 = kept(1, workflow(), {WHEN: by("alice"), "block:Post": by("alice")})
    v2 = kept(2, workflow(), {WHEN: by("alice", "dave"), "block:Post": by("alice")})
    v3 = kept(3, workflow(10), {WHEN: by("carol"), "block:Post": by("alice")})

    work = work_after([v2, v3], v1, workflow(), ())

    assert work == {WHEN: by("alice", "dave"), "block:Post": by("alice")}


def test_a_time_set_back_to_an_earlier_one_gets_its_authors_back():
    v1 = kept(1, workflow(), {WHEN: by("dave"), "block:Post": by("alice")})
    v2 = kept(2, workflow(10), {WHEN: by("carol"), "block:Post": by("alice")})

    assert worked([v1], v2, workflow(), by("erin"))[WHEN] == by("erin", "dave")


def test_a_version_kept_before_names_everyone_on_every_part():
    v1 = kept(1, workflow(), None, "alice", "dave")

    work = work_after([], v1, workflow(10), by("carol"))

    assert work == {WHEN: by("carol"), "block:Post": by("alice", "dave")}


def test_a_trigger_turned_off_keeps_its_authors():
    before = workflow()
    after = deepcopy(before)
    after["nodes"][1]["disabled"] = True
    v1 = kept(1, before, {WHEN: by("dave"), "block:Post": by("alice")})

    work = work_after([], v1, after, by("carol"))

    assert work is not None and work[f"block:{TRIGGER}"] == by("dave", "carol")


def test_a_new_time_zone_is_a_new_time():
    after = workflow()
    after["settings"]["timezone"] = "UTC"
    v1 = kept(1, workflow(), {WHEN: by("dave"), "block:Post": by("alice")})

    assert worked([], v1, after, by("carol"))[WHEN] == by("carol")


def test_only_the_time_for_the_watchlist():
    v1 = kept(1, workflow(), None, "carol")

    assert worked([], v1, workflow(10), by("alice"), only_when=True) == {WHEN: by("alice")}


def test_nothing_to_read_leaves_the_writer_s_authors():
    v1 = kept(1, {"nodes": None}, None, "carol")

    assert work_after([], v1, workflow(), by("alice")) is None


def test_who_only_deleted_a_block_is_an_author_of_the_version_without_it():
    """Security review, 13 Dec 2026: a removal is work too, so whoever made it never approves a
    version that holds it."""
    v1 = kept(1, workflow(extra=True), {WHEN: by("dave"), "block:Post": by("alice")})

    assert "bob" in {a.by for a in authors_in(worked([], v1, workflow(), by("bob")))}


def test_who_only_reset_a_setting_is_an_author_of_the_version_without_it():
    before = workflow()
    before["settings"]["saveExecutionProgress"] = True
    v1 = kept(1, before, {WHEN: by("dave"), "block:Post": by("alice")})

    assert "bob" in {a.by for a in authors_in(worked([], v1, workflow(), by("bob")))}


def test_a_removal_stays_its_maker_s_work_while_the_part_stays_gone():
    v1 = kept(1, workflow(extra=True), {WHEN: by("dave"), "block:Post": by("alice")})
    v2 = kept(2, workflow(), worked([], v1, workflow(), by("bob")))

    kept_on = worked([v1], v2, workflow(post="Bye"), by("carol"))
    put_back = worked([v1], v2, workflow(extra=True), by("carol"))

    assert "bob" in {a.by for a in authors_in(kept_on)}
    assert "bob" not in {a.by for a in authors_in(put_back)}
