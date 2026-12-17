"""What a stopped run's steps passed on, beside the last run that worked (#516, step 3)."""

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from platform_api.orchestration.inputs_compared import (
    AgentsRead,
    Emptied,
    FarFrom,
    FieldGone,
    FieldRetyped,
    InputsCompared,
    NoLongerEmpty,
    NotRunThen,
    inputs_compared,
)

GET = {"name": "Get releases", "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2}
NEWER = {"name": "Newer?", "type": "n8n-nodes-base.if", "typeVersion": 2}
TITLE = {
    "name": "Propose",
    "type": "CUSTOM.wabProposeChange",
    "parameters": {"title": "=New release {{ $json.tag }}"},
}


def ran(*items: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"data": {"main": [[{"json": dict(item)} for item in items]]}}]


FAILED = [{"error": {"message": "GitHub didn’t answer"}, "data": None}]


def record(nodes: Sequence[Mapping[str, Any]], **tries: Any) -> dict[str, Any]:
    """n8n's record of a run whose blocks are joined in a line, with what each passed on."""
    names = [str(node["name"]) for node in nodes]
    joined = {
        before: {"main": [[{"node": after, "type": "main", "index": 0}]]}
        for before, after in zip(names, names[1:], strict=False)
    }
    by_name = {name: tries[name.split()[0].strip("?").lower()] for name in names
               if name.split()[0].strip("?").lower() in tries}  # fmt: skip
    return {
        "workflowData": {"nodes": list(nodes), "connections": joined},
        "data": {"resultData": {"runData": by_name}},
    }


def releases(count: int) -> list[dict[str, Any]]:
    return ran(*({"tag": f"v{n}"} for n in range(count)))


def one_read(then: Any, now: Any) -> InputsCompared:
    return inputs_compared(record([GET], get=then), record([GET], get=now))


@pytest.mark.parametrize(
    ("then", "now", "found"),
    [
        (14, 0, (Emptied("Get releases", 14),)),
        (0, 3, (NoLongerEmpty("Get releases", 3),)),
        (2, 40, (FarFrom("Get releases", 2, 40),)),
        (40, 2, (FarFrom("Get releases", 40, 2),)),
        (1, 5, ()),
        (90, 100, ()),
        (3, 3, ()),
    ],
)
def test_a_count_is_said_only_when_it_is_empty_or_far_from_the_last_one(
    then: int, now: int, found: tuple[Any, ...]
):
    assert one_read(releases(then), releases(now)) == InputsCompared(found)


def test_an_empty_item_is_a_read_that_found_nothing():
    assert one_read(releases(2), ran({})).changes == (Emptied("Get releases", 2),)


def test_a_field_a_step_names_that_every_record_lost():
    then = record([GET, NEWER, TITLE], get=ran({"tag": "v1"}), newer=ran({"tag": "v1"}))
    now = record([GET, NEWER, TITLE], get=ran({"tag_name": "v2"}))
    assert inputs_compared(then, now).changes == (FieldGone("Get releases", "tag"),)


def test_a_field_no_step_names_says_nothing():
    then, now = ran({"tag": "v1", "draft": False}), ran({"tag": "v2"})
    nodes = [GET, TITLE]
    assert inputs_compared(record(nodes, get=then), record(nodes, get=now)) == InputsCompared()


def test_a_field_named_from_another_block_is_a_field_of_that_block():
    note = {
        "name": "Note it",
        "type": "n8n-nodes-base.set",
        "typeVersion": 3.4,
        "parameters": {"value": "={{ $('Get releases').item.json.release.tag }}"},
    }
    then = record([GET, TITLE, note], get=ran({"tag": "a", "release": {"tag": "v1"}}))
    now = record([GET, TITLE, note], get=ran({"tag": "a", "release": {}}))
    assert inputs_compared(then, now).changes == (FieldGone("Get releases", "release.tag"),)


def test_a_field_whose_type_changed():
    nodes = [GET, TITLE]
    then, now = ran({"tag": "12"}, {"tag": None}), ran({"tag": 12})
    found = inputs_compared(record(nodes, get=then), record(nodes, get=now))
    assert found.changes == (FieldRetyped("Get releases", "tag", "text", "a number"),)


def test_a_field_that_came_in_two_types_has_no_type_to_compare():
    nodes = [GET, TITLE]
    then, now = ran({"tag": "12"}, {"tag": 3}), ran({"tag": 12})
    assert inputs_compared(record(nodes, get=then), record(nodes, get=now)) == InputsCompared()


def test_a_block_the_run_stopped_at_or_before_has_nothing_to_compare():
    then = record([GET], get=releases(1))
    assert inputs_compared(then, record([GET], get=FAILED)).not_reached == ("Get releases",)
    assert inputs_compared(then, record([GET])).not_reached == ("Get releases",)


def test_only_the_first_block_that_differs_is_said():
    code = {"name": "Tidy", "type": "n8n-nodes-base.code", "typeVersion": 2}
    then = record([code, GET], tidy=releases(20), get=releases(20))
    now = record([code, GET], tidy=releases(0), get=releases(0))
    assert inputs_compared(then, now).changes == (Emptied("Tidy", 20),)
    # The same blocks listed the other way round, joined as before.
    for each in (then, now):
        each["workflowData"]["nodes"].reverse()
    assert inputs_compared(then, now).changes == (Emptied("Tidy", 20),)


def test_a_block_that_did_not_run_when_it_last_worked_is_unknown():
    found = inputs_compared(record([GET]), record([GET], get=releases(1)))
    assert found == InputsCompared(unknown=(NotRunThen("Get releases"),))


def test_what_an_agent_read_is_unknown():
    agent = {"name": "Version checker", "type": "CUSTOM.wabAgent"}
    both = record([agent], version=ran({"answer": "ok"}))
    assert inputs_compared(both, both).unknown == (AgentsRead("Version checker"),)


@pytest.mark.parametrize(
    "block",
    [
        {"name": "Get releases", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2},
        {"name": "Get releases", "type": "n8n-nodes-base.if", "typeVersion": 2},
        {"name": "Get releases", "type": "CUSTOM.wabRecordTheRun"},
        {**GET, "disabled": True},
        {
            "name": "Get releases",
            "type": "n8n-nodes-base.slack",
            "typeVersion": 2.2,
            "parameters": {"resource": "message", "operation": "post"},
        },
    ],
)
def test_a_block_that_brings_no_records_in_is_left_out(block: dict[str, Any]):
    then, now = record([block], get=releases(20)), record([block], get=releases(0))
    assert inputs_compared(then, now) == InputsCompared()


def test_a_block_the_last_version_did_not_have_is_a_change_of_its_steps_not_its_input():
    found = inputs_compared(record([NEWER]), record([GET], get=releases(1)))
    assert found == InputsCompared()


def test_a_record_n8n_sent_in_a_shape_we_do_not_know_compares_nothing():
    assert inputs_compared({}, {"data": "gone", "workflowData": []}) == InputsCompared()
