"""When an Ask an Approver step asks, as its version's document says (ADR 0070, section 5): above
its number only when code can show that each item changes at most one record, and else every time,
with the block that is why."""

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from platform_api.builder.asked_steps import ask_steps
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


def update(name: str = "Update ticket", **also: Any) -> dict[str, Any]:
    made = block(name, BASE + "jira", operation="update", issueKey="={{ $json.key }}")
    return {**made, **also}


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


@pytest.mark.parametrize("number", [None, 0, "", "0"])
def test_a_step_with_no_number_asks_every_time(number: object):
    assert guards_an_update(number) == EVERY_TIME


@pytest.mark.parametrize(("number", "records"), [(1, 1), (20, 20), (100, 100), ("20", 20)])
def test_a_whole_number_from_1_to_100_is_the_number(number: object, records: int):
    assert guards_an_update(number) == Above(records)


@pytest.mark.parametrize(
    "number",
    ["={{ 20 }}", "twenty", "20.5", "²", True, False, 20.5, 20.0, -1, 101, "101", [20], {}],
)
def test_safety_anything_else_asks_every_time_and_says_so(number: object):
    assert guards_an_update(number) == EveryTime(
        NotCounted(ASK, "has a number that isn't a whole number from 1 to 100")
    )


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


@pytest.mark.parametrize(
    ("nodes", "links"),
    [
        pytest.param([], [], id="nothing after Yes"),
        pytest.param(
            [IF, EDIT, update()],
            [
                (ASK, 1, IF["name"]),
                (IF["name"], 0, EDIT["name"]),
                (EDIT["name"], 0, "Update ticket"),
            ],
            id="an If and Edit Fields on the way",
        ),
        pytest.param(
            [IF, update("Close it"), update("Keep it")],
            [(ASK, 1, IF["name"]), (IF["name"], 0, "Close it"), (IF["name"], 1, "Keep it")],
            id="one change by each exit of an If",
        ),
        pytest.param(
            [IF, EDIT, JOIN, update()],
            [
                (ASK, 1, IF["name"]),
                (IF["name"], 0, EDIT["name"]),
                (EDIT["name"], 0, "Join", 0),
                (IF["name"], 1, "Join", 1),
                ("Join", 0, "Update ticket"),
            ],
            id="both exits joined again",
        ),
        pytest.param(
            [MAKE, slack()],
            [(ASK, 1, MAKE["name"]), (MAKE["name"], 0, "Post in Slack")],
            id="our own changes on the way",
        ),
        pytest.param(
            [update(), block("List comments", BASE + "splitOut"), TELL],
            [
                (ASK, 1, "Update ticket"),
                ("Update ticket", 0, "List comments"),
                ("List comments", 0, TELL["name"]),
            ],
            id="a split after the last change",
        ),
    ],
)
def test_the_number_counts_when_each_item_changes_at_most_one_record(
    nodes: Sequence[Mapping[str, Any]],
    links: Sequence[tuple[str, int, str] | tuple[str, int, str, int]],
):
    assert when(nodes, links) == Above(20)


def one(node: Mapping[str, Any]) -> Any:
    return [node], [(ASK, 1, node["name"])]


def on_the_way(node: Mapping[str, Any]) -> Any:
    return [node, update()], [(ASK, 1, node["name"]), (node["name"], 0, "Update ticket")]


MANY = "could change more than one record for an item"
MORE = "can give out more items than it gets"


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
    assert ask_steps(made)[ASK].when == Above(20)
