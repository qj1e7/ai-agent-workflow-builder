"""When an Ask an Approver step asks, as its version's document says (ADR 0070, section 5): above
its number only when code can show that each item changes at most one record, and else every time,
with the block that is why."""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any, cast

import pytest

from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.versions import run_digest
from platform_api.orchestration.ask_number import unchecked_id
from platform_api.orchestration.n8n_calls import (
    EVERY_TIME,
    Above,
    AskStep,
    AsksWhen,
    EveryTime,
    NotCounted,
)
from tests.test_scenarios import block, ours
from tests.test_workflow_report import fastapi

ASK = "Ask an Approver"
START = "Start"
READ = "Read tickets"
BASE = "n8n-nodes-base."


THE_STEPS_KEY = "={{ $('Ask an Approver').item.json.key }}"


def update(name: str = "Update ticket", key: object = "={{ $json.key }}") -> dict[str, Any]:
    return block(name, BASE + "jira", operation="update", issueKey=key)


def slack(name: str = "Post in Slack") -> dict[str, Any]:
    return block(name, BASE + "slack", 2.4, select="channel", text="={{ $json.key }}")


def document(
    nodes: Sequence[Mapping[str, Any]],
    links: Sequence[tuple[str, int, str] | tuple[str, int, str, int]],
    number: object = 20,
) -> dict[str, Any]:
    """Start, our Read and the step, whose Yes exit (1) leads on by `links`. Each link is a block,
    its exit, the block after it and the input there."""
    given = {} if number is None else {"askAbove": number}
    connections: dict[str, dict[str, list[list[dict[str, Any]]]]] = {}
    for source, exit_, target, *index in [(START, 0, READ), (READ, 0, ASK), *links]:
        outputs = connections.setdefault(source, {"main": []})["main"]
        while len(outputs) <= exit_:
            outputs.append([])
        outputs[exit_].append({"node": target, "type": "main", "index": index[0] if index else 0})
    return {
        "name": "Tidy tickets",
        "nodes": [
            ours(START, "StartFromPortal"),
            ours(READ, "Read", source="jira_tickets", place="OPS"),
            ours(ASK, "AskForYes", **given),
            *nodes,
        ],
        "connections": connections,
        "settings": {},
    }


def when(
    nodes: Sequence[Mapping[str, Any]],
    links: Sequence[tuple[str, int, str] | tuple[str, int, str, int]],
    number: object = 20,
) -> AsksWhen:
    return ask_steps(document(nodes, links, number))[ASK].when


def guards_an_update(number: object) -> AsksWhen:
    return when([update()], [(ASK, 1, "Update ticket")], number)


@pytest.mark.parametrize("number", [None, 0, 0.0, -0.0, "", "0"])
def test_a_step_with_no_number_asks_every_time(number: object):
    assert guards_an_update(number) == EVERY_TIME


@pytest.mark.parametrize(
    ("number", "records"), [(1, 1), (20, 20), (20.0, 20), (100, 100), ("20", 20)]
)
def test_a_whole_number_from_1_to_100_is_the_number(number: object, records: int):
    assert guards_an_update(number) == Above(records, (("key",),))


@pytest.mark.parametrize(
    "number",
    ["={{ 20 }}", "twenty", "20.5", "²", True, False, 20.5, "20.0", -1.0, 101.0, "101", [20], {}],
)
def test_safety_anything_else_asks_every_time_and_says_so(number: object):
    assert guards_an_update(number) == EveryTime(
        NotCounted(ASK, "has a number that isn’t a whole number from 1 to 100")
    )


def with_floats(value: Any) -> Any:
    """Each whole number as a float, which n8n gives back as a whole number."""
    match value:
        case bool():
            return value
        case int():
            return float(value)
        case dict():
            return {k: with_floats(v) for k, v in cast(dict[str, Any], value).items()}
        case list():
            return [with_floats(v) for v in cast(list[Any], value)]
        case _:
            return value


def in_another_order(document: Mapping[str, Any]) -> dict[str, Any]:
    connections = dict(reversed(document["connections"].items()))
    return {**document, "nodes": document["nodes"][::-1], "connections": connections}


def with_what_the_digest_drops(document: Mapping[str, Any]) -> dict[str, Any]:
    nodes = [{**n, "id": f"n{i}", "position": [i, 0]} for i, n in enumerate(document["nodes"])]
    note = block("A note", BASE + "stickyNote", 1, content="Ask above 50")
    return {**document, "name": "Renamed", "pinData": {ASK: []}, "nodes": [*nodes, note]}


def with_defaults_written(document: Mapping[str, Any]) -> dict[str, Any]:
    nodes = deepcopy(document["nodes"])
    step = next(n for n in nodes if n["name"] == ASK)
    step["parameters"] = {"approvers": 1, "askAbove": 0, **step["parameters"]}
    return {**document, "settings": {"binaryMode": "separate"}, "nodes": nodes}


def locks(number: object) -> dict[str, Any]:
    """The step guards a change whose address holds a whole number and a field of its items."""
    issue = {"owner": "octo", "repository": "={{ $json.repo }}", "issueNumber": 12}
    lock = block("Lock it", BASE + "github", 1, operation="lock", **issue)
    links = [(ASK, 1, IF["name"]), (IF["name"], 0, "Lock it"), (IF["name"], 1, "Update ticket")]
    return document([{**IF, "typeVersion": 2}, lock, update()], links, number)


@pytest.mark.parametrize("number", [None, 0, 20, 101, "20", "twenty"])
@pytest.mark.parametrize(
    "again",
    [with_floats, in_another_order, with_what_the_digest_drops, with_defaults_written],
)
def test_safety_two_versions_with_one_digest_ask_alike(again: Any, number: object):
    """Save schedule carries a record to a version with the same run digest and asks nobody, so
    the number must count in both or in neither."""

    def reads(version: Mapping[str, Any]) -> object:
        match ask_steps(version)[ASK].when:
            case Above(records, ids):
                return records, set(ids)
            case EveryTime() as every_time:
                return every_time

    was = locks(number)
    assert run_digest(again(was)) == run_digest(was)
    assert reads(again(was)) == reads(was)


def test_an_older_record_asks_every_time():
    assert AskStep(1, ()).when == EVERY_TIME


def test_our_own_changes_always_count():
    fixture = fastapi()
    next(n for n in fixture["nodes"] if n["name"] == ASK)["parameters"]["askAbove"] = 5
    assert ask_steps(fixture)[ASK].when == Above(5)


IF = block("Is it old?", BASE + "if", 2.2)
EDIT = block("Set the fields", BASE + "set", 3.4)
JOIN = block("Join", BASE + "merge", 3.2)
MAKE = ours("Make the approved changes", "MakeApprovedChanges")
TELL = ours("Tell the team", "Tell", where="channel", what="result")


KEY = (("key",),)


@pytest.mark.parametrize(
    ("nodes", "links", "ids"),
    [
        pytest.param([], [], (), id="nothing after Yes"),
        pytest.param(
            [IF, TELL, update()],
            [
                (ASK, 1, IF["name"]),
                (IF["name"], 0, TELL["name"]),
                (TELL["name"], 0, "Update ticket"),
            ],
            KEY,
            id="an If and a Tell on the way",
        ),
        pytest.param(
            [IF, update("Close it"), update("Keep it", "MOCK-1")],
            [(ASK, 1, IF["name"]), (IF["name"], 0, "Close it"), (IF["name"], 1, "Keep it")],
            KEY,
            id="one change by each exit of an If",
        ),
        pytest.param(
            [IF, TELL, JOIN, update(key=THE_STEPS_KEY)],
            [
                (ASK, 1, IF["name"]),
                (IF["name"], 0, TELL["name"]),
                (TELL["name"], 0, "Join", 0),
                (IF["name"], 1, "Join", 1),
                ("Join", 0, "Update ticket"),
            ],
            KEY,
            id="both exits joined again",
        ),
        pytest.param(
            [MAKE, slack()],
            [(ASK, 1, MAKE["name"]), (MAKE["name"], 0, "Post in Slack")],
            (),
            id="our own changes on the way",
        ),
        pytest.param(
            [update(), block("List comments", BASE + "splitOut"), TELL],
            [
                (ASK, 1, "Update ticket"),
                ("Update ticket", 0, "List comments"),
                ("List comments", 0, TELL["name"]),
            ],
            KEY,
            id="a split after the last change",
        ),
    ],
)
def test_the_number_counts_when_each_item_changes_at_most_one_record(
    nodes: Sequence[Mapping[str, Any]],
    links: Sequence[tuple[str, int, str] | tuple[str, int, str, int]],
    ids: tuple[tuple[str, ...], ...],
):
    assert when(nodes, links) == Above(20, ids)


SELECTED = block(
    "Set the fields",
    BASE + "set",
    3.4,
    includeOtherFields=True,
    include="selected",
    includeFields="ticket",
)
"""Edit Fields that keeps some fields by reference, so what it sets inside them, such as
`ticket.key`, is written into the step's own item (n8n 2.42.6)."""
SPLIT = block("List the comments", BASE + "splitOut")
OFF = {**block("Turned off", BASE + "noOp"), "disabled": True}


@pytest.mark.parametrize(
    ("nodes", "links", "why"),
    [
        pytest.param(
            [SELECTED, update(key=THE_STEPS_KEY)],
            [(ASK, 1, SELECTED["name"]), (SELECTED["name"], 0, "Update ticket")],
            SELECTED["name"],
            id="on the way to the change",
        ),
        pytest.param(
            [SELECTED, update()],
            [(ASK, 1, SELECTED["name"]), (ASK, 1, "Update ticket")],
            SELECTED["name"],
            id="beside it",
        ),
        pytest.param(
            [IF, SELECTED, update()],
            [(ASK, 1, "Update ticket"), (ASK, 1, IF["name"]), (IF["name"], 0, SELECTED["name"])],
            SELECTED["name"],
            id="beside it, further on",
        ),
        pytest.param(
            [OFF, SELECTED, update()],
            [(ASK, 1, "Update ticket"), (ASK, 1, OFF["name"]), (OFF["name"], 0, SELECTED["name"])],
            None,
            id="beside it, after a block turned off",
        ),
        pytest.param(
            [SPLIT, update()],
            [(ASK, 1, SPLIT["name"]), (ASK, 1, "Update ticket")],
            SPLIT["name"],
            id="a block code knows nothing about, beside it",
        ),
    ],
)
def test_safety_a_block_that_could_write_to_the_items_before_the_change_asks_every_time(
    nodes: Sequence[Mapping[str, Any]], links: Sequence[tuple[str, int, str]], why: str | None
):
    """n8n hands one item to each block without copying it, so a block on any branch after Yes
    could change an id our API checked before the change reads it."""
    asks = when(nodes, links)
    assert isinstance(asks, EveryTime)
    if why is not None:
        assert asks.because == NotCounted(why, MORE)


@pytest.mark.parametrize("parameters", [{}, {"include": "all"}, {"mode": "raw"}])
def test_safety_edit_fields_never_runs_before_a_change_that_reads_its_id_from_the_items(
    parameters: Mapping[str, Any],
):
    """It sets one field after another, so one could hold an object of the item and the next write
    into it. Which of its settings copy the item first is n8n's to change."""
    edit = block("Set the fields", BASE + "set", 3.4, **parameters)
    links = [(ASK, 1, "Set the fields"), ("Set the fields", 0, "Update ticket")]
    assert when([edit, update(key=THE_STEPS_KEY)], links) == EveryTime(
        NotCounted("Set the fields", MORE)
    )


def test_edit_fields_before_a_change_with_no_id_from_the_items_still_counts():
    links = [(ASK, 1, SELECTED["name"]), (SELECTED["name"], 0, "Post in Slack")]
    assert when([SELECTED, slack()], links) == Above(20, ())


@pytest.mark.parametrize("after", [(), (SELECTED,)], ids=["alone", "with Edit Fields after it"])
def test_safety_a_second_step_beside_the_change_asks_every_time(
    after: tuple[Mapping[str, Any], ...],
):
    """Its exit for nothing to change passes on the very items it got."""
    again = ours("Ask again", "AskForYes")
    links = [(ASK, 1, "Update ticket"), (ASK, 1, "Ask again")]
    links += [("Ask again", 3, block_["name"]) for block_ in after]
    assert when([update(), again, *after], links) == EveryTime(NotCounted("Ask again", MORE))


def test_a_block_beside_a_change_whose_id_is_written_out_has_nothing_to_write_to():
    links = [(ASK, 1, SPLIT["name"]), (ASK, 1, "Update ticket")]
    assert when([SPLIT, update(key="MOCK-1")], links) == Above(20, ())


@pytest.mark.parametrize(
    ("written", "ids"),
    [
        pytest.param("MOCK-12", (), id="written out"),
        pytest.param("={{$json.key}}", (("key",),), id="with no spaces"),
        pytest.param("={{ $json.fields.parent.key }}", (("fields", "parent", "key"),), id="nested"),
        pytest.param(
            """={{ $json["Ticket key"]['id'] }}""", (("Ticket key", "id"),), id="names in quotes"
        ),
        pytest.param(THE_STEPS_KEY, (("key",),), id="the step's own item"),
        pytest.param(
            """={{ $("Ask an Approver").item.json.key }}""", (("key",),), id="in other quotes"
        ),
    ],
)
def test_an_id_is_written_out_or_one_field_of_the_step_s_items(
    written: str, ids: tuple[tuple[str, ...], ...]
):
    assert when([update(key=written)], [(ASK, 1, "Update ticket")]) == Above(20, ids)


@pytest.mark.parametrize(
    "written",
    [
        "",
        None,
        "../../B-2",
        "MOCK-1?x=1",
        "MOCK-1\n",
        "={{ $json.key }} ",
        "=MOCK-{{ $json.number }}",
        "={{ $json.key }}/comment/{{ $json.comment }}",
        "={{ $json.key.trim() }}",
        "={{ $json.key || 'MOCK-1' }}",
        "={{ $json.keys[0] }}",
        "={{ $json?.key }}",
        "={{ $json[$json.field] }}",
        "={{ $json }}",
        "={{ $('Read tickets').item.json.key }}",
        "={{ $('Ask an Approver').first().json.key }}",
        "={{ $now }}",
    ],
)
def test_safety_an_id_from_anywhere_else_asks_every_time(written: object):
    assert when([update(key=written)], [(ASK, 1, "Update ticket")]) == EveryTime(
        NotCounted("Update ticket", unchecked_id("issueKey"))
    )


@pytest.mark.parametrize(
    "between",
    [
        pytest.param(EDIT, id="a Set that could rewrite it"),
        pytest.param(JOIN, id="a Merge"),
        pytest.param(MAKE, id="our own changes, whose answer is a new item"),
        pytest.param(
            {**IF, "onError": "continueRegularOutput"}, id="an If that goes on past an error"
        ),
    ],
)
def test_safety_the_item_after_a_block_that_changes_it_isn_t_the_step_s(
    between: Mapping[str, Any],
):
    links = [(ASK, 1, between["name"]), (between["name"], 0, "Update ticket")]
    assert when([between, update()], links) == EveryTime(
        NotCounted("Update ticket", unchecked_id("issueKey"))
    )


def test_safety_every_id_in_the_address_is_held_to_the_same_rule():
    def remove(comment: str) -> dict[str, Any]:
        return block(
            "Remove it",
            BASE + "jira",
            resource="issueComment",
            operation="remove",
            issueKey="={{ $json.key }}",
            commentId=comment,
        )

    links = [(ASK, 1, "Remove it")]
    assert when([remove("={{ $json.comment.id }}")], links) == Above(
        20, (("key",), ("comment", "id"))
    )
    assert when([remove("../../B-2")], links) == EveryTime(
        NotCounted("Remove it", unchecked_id("commentId"))
    )


def test_safety_an_id_picked_in_a_list_is_held_to_it_too():
    def delete(card: object) -> dict[str, Any]:
        located = {"__rl": True, "mode": "id", "value": card}
        return block("Delete card", BASE + "trello", operation="delete", id=located)

    links = [(ASK, 1, "Delete card")]
    assert when([delete("={{ $json.card }}")], links) == Above(20, (("card",),))
    assert when([delete("../boards/abc123")], links) == EveryTime(
        NotCounted("Delete card", unchecked_id("id"))
    )


def test_a_setting_with_a_safe_default_counts_only_when_it_is_set():
    def lock(**also: object) -> dict[str, Any]:
        given = {"owner": "octo", "repository": "hello", "issueNumber": 12, "operation": "lock"}
        return block("Lock it", BASE + "github", 1.1, **given, **also)

    links = [(ASK, 1, "Lock it")]
    assert when([lock()], links) == Above(20)
    assert when([lock(lockReason="spam")], links) == Above(20)
    assert when([lock(lockReason="={{ $json.why || 'spam' }}")], links) == EveryTime(
        NotCounted("Lock it", unchecked_id("lockReason"))
    )


def one(node: Mapping[str, Any]) -> Any:
    return [node], [(ASK, 1, node["name"])]


def on_the_way(node: Mapping[str, Any]) -> Any:
    return [node, update(key=THE_STEPS_KEY)], [
        (ASK, 1, node["name"]),
        (node["name"], 0, "Update ticket"),
    ]


MANY = "could change more than one record for an item"
MORE = "could add to the items or change them"


@pytest.mark.parametrize(
    ("laid_out", "because"),
    [
        pytest.param(
            one(block("Delete old rows", BASE + "postgres", 2.6, operation="deleteTable")),
            NotCounted("Delete old rows", MANY),
            id="a filtered delete",
        ),
        pytest.param(
            one(block("Clear the sheet", BASE + "googleSheets", 4.7, operation="clear")),
            NotCounted("Clear the sheet", MANY),
            id="a sheet cleared",
        ),
        pytest.param(
            one(block("Call the API", BASE + "httpRequest", 4.2, method="DELETE")),
            NotCounted("Call the API", MANY),
            id="HTTP Request",
        ),
        pytest.param(
            one(block("My code", BASE + "code", 2)), NotCounted("My code", MANY), id="Code"
        ),
        pytest.param(
            one({**slack(), "retryOnFail": True}),
            NotCounted(
                "Post in Slack", "could make a record twice, as it tries again when it fails"
            ),
            id="a create that tries again",
        ),
        pytest.param(
            on_the_way(block("Split Out", BASE + "splitOut")),
            NotCounted("Split Out", MORE),
            id="Split Out on the way",
        ),
        pytest.param(
            on_the_way(ours("Read more", "Read", source="jira_tickets", place="OPS")),
            NotCounted("Read more", MORE),
            id="a read on the way",
        ),
        pytest.param(
            on_the_way({**IF, "alwaysOutputData": True}),
            NotCounted(IF["name"], MORE),
            id="an empty item given out",
        ),
        pytest.param(
            (
                [IF, update()],
                [
                    (ASK, 1, IF["name"]),
                    (IF["name"], 0, "Update ticket"),
                    ("Update ticket", 0, IF["name"]),
                ],
            ),
            NotCounted(IF["name"], "can run again, as the steps after Yes loop back"),
            id="a loop after the step",
        ),
        pytest.param(
            ([update()], [(ASK, 1, "Update ticket"), ("Update ticket", 0, ASK)]),
            NotCounted(ASK, "can run again, as the steps after Yes loop back"),
            id="a loop back to the step",
        ),
        pytest.param(
            (
                [update(), slack()],
                [(ASK, 1, "Update ticket"), ("Update ticket", 0, "Post in Slack")],
            ),
            NotCounted("Post in Slack", "can change one more record for the same item"),
            id="two changes one after the other",
        ),
        pytest.param(
            ([update(), slack()], [(ASK, 1, "Update ticket"), (ASK, 1, "Post in Slack")]),
            NotCounted("Post in Slack", "can change one more record for the same item"),
            id="two changes side by side",
        ),
        pytest.param(
            (
                [IF, EDIT, update()],
                [
                    (ASK, 1, IF["name"]),
                    (ASK, 1, EDIT["name"]),
                    (IF["name"], 0, "Update ticket"),
                    (EDIT["name"], 0, "Update ticket"),
                ],
            ),
            NotCounted("Update ticket", "can change one more record for the same item"),
            id="an item copied to the same change",
        ),
        pytest.param(
            ([update()], [(ASK, 1, "Update ticket"), (READ, 0, "Update ticket")]),
            NotCounted("Update ticket", "can run without this step"),
            id="a change some path reaches without the step",
        ),
        pytest.param(
            ([update()], [(ASK, 1, "Update ticket"), (ASK, 2, "Update ticket")]),
            NotCounted("Update ticket", "can run without this step"),
            id="a change after No too",
        ),
        pytest.param(
            (
                [EDIT, update()],
                [(START, 0, EDIT["name"]), (EDIT["name"], 0, ASK), (ASK, 1, "Update ticket")],
            ),
            NotCounted(ASK, "can run more than once in a run"),
            id="two paths to the step",
        ),
        pytest.param(
            (
                [block("Each batch", BASE + "splitInBatches", 3), EDIT, update()],
                [
                    (START, 0, "Each batch"),
                    ("Each batch", 1, EDIT["name"]),
                    (EDIT["name"], 0, "Each batch"),
                    (EDIT["name"], 0, ASK),
                    (ASK, 1, "Update ticket"),
                ],
            ),
            NotCounted("Each batch", "can run more than once in a run"),
            id="a loop before the step",
        ),
    ],
)
def test_safety_a_count_code_can_t_trust_asks_every_time_and_names_the_block(
    laid_out: tuple[
        Sequence[Mapping[str, Any]],
        Sequence[tuple[str, int, str] | tuple[str, int, str, int]],
    ],
    because: NotCounted,
):
    assert when(*laid_out) == EveryTime(because)


def test_a_tool_an_agent_runs_after_the_step_can_t_be_counted():
    made = document(
        [
            block("AI Agent", "@n8n/n8n-nodes-langchain.agent", 2),
            block("Update a ticket", BASE + "jiraTool", operation="update"),
        ],
        [(ASK, 1, "AI Agent")],
    )
    made["connections"]["Update a ticket"] = {
        "ai_tool": [[{"node": "AI Agent", "type": "ai_tool", "index": 0}]]
    }
    assert ask_steps(made)[ASK].when == EveryTime(NotCounted("AI Agent", MANY))


def test_two_reads_joined_before_the_step_reach_it_once():
    made = document(
        [ours("Read more", "Read", source="jira_tickets", place="OPS"), JOIN, update()],
        [
            (START, 0, "Read more"),
            (READ, 0, "Join", 0),
            ("Read more", 0, "Join", 1),
            ("Join", 0, ASK),
            (ASK, 1, "Update ticket"),
        ],
    )
    made["connections"][READ]["main"] = [[{"node": "Join", "type": "main", "index": 0}]]
    assert ask_steps(made)[ASK].when == Above(20, KEY)
