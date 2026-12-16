"""The one-record list (ADR 0070, section 5): each entry names a block, versions and operations
n8n serves, in the image its code was read in, and none of them deletes or changes access in a way
the risk labels know unless it is named here."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from platform_api.orchestration.node_classes import OURS
from platform_api.orchestration.node_risks import CUSTOM_CALL, NODE_RISKS, Labelled
from platform_api.orchestration.one_record import ONE_RECORD, Operation, plain_id
from platform_api.orchestration.system_catalogue import CATALOGUE as SYSTEMS

CATALOGUE = json.loads(
    (Path(__file__).parents[2] / "contracts" / "n8n" / "catalogue.json").read_text()
)
BLOCKS: dict[str, dict[str, Any]] = CATALOGUE["blocks"]
READ_IN = "n8nio/n8n:2.42.6@"
"""The image whose code each entry was read in."""
BASE = "n8n-nodes-base."
JIRA = BASE + "jira"
DELETES = {
    (JIRA, "issueComment.remove"),
    (BASE + "trello", "card.delete"),
    (BASE + "trello", "cardComment.delete"),
    (BASE + "asana", "taskComment.remove"),
}
"""Each deletes the one comment or card its id names, with nothing under it but the card's own."""


def versions_of(node_type: str) -> dict[float, dict[str, Any]]:
    return {v: group for group in BLOCKS[node_type]["versions"] for v in group["versions"]}


def test_the_code_was_read_in_this_n8n():
    assert CATALOGUE["image"].startswith(READ_IN), "read each entry again, then say which image"


def offered_by(group: dict[str, Any]) -> set[str]:
    return {f"{o.get('resource') or ''}.{o['value']}" for o in group["operations"]}


@pytest.mark.parametrize("node_type", ONE_RECORD.changes)
def test_each_change_is_one_n8n_offers_in_each_version_it_names(node_type: str):
    entry = ONE_RECORD.changes[node_type]
    served = versions_of(node_type)
    for version in entry.versions:
        assert entry.operations.keys() <= offered_by(served[version]), version


def test_each_change_is_in_a_system_settings_offers():
    assert ONE_RECORD.changes.keys() <= {t for s in SYSTEMS.values() for t in s.blocks}


def test_each_change_is_labelled_as_one_and_no_entry_is_a_custom_call_or_changes_access():
    deletes: set[tuple[str, str]] = set()
    for node_type, entry in ONE_RECORD.changes.items():
        labelled = NODE_RISKS.types[node_type]
        assert isinstance(labelled, Labelled) and labelled.by == "operation"
        for does in entry.operations:
            resource, _, operation = does.partition(".")
            assert CUSTOM_CALL not in (resource, operation)
            label = dict(labelled.picks[resource].labels)[operation]
            assert label in ("change", "delete"), (node_type, does)
            if label == "delete":
                deletes.add((node_type, does))
    assert deletes == DELETES


def test_safety_an_operation_that_doesn_t_say_what_it_puts_in_an_address_is_refused():
    """Even one that puts nothing there says so, with an empty list."""
    with pytest.raises(ValidationError):
        Operation.model_validate({"makes": "edits"})
    assert Operation.model_validate({"makes": "edits", "address": []}).address == ()


NOT_IN_AN_ADDRESS = {
    ("slack", "channelId"),
    ("pagerDuty", "serviceId"),
    ("trello", "listId"),
    ("asana", "id"),
    ("asana", "projectId"),
    ("linear", "teamId"),
    ("linear", "issueId"),
}
"""The settings that name a record but go in a request's body, or as a GraphQL variable, which n8n
writes as JSON. Asana's move sends its task's `id` so, and reads `projectId` only to list sections
in the editor."""
NAMES_A_RECORD = re.compile(r"(Id|Key|Number)$|^(id|owner|repository|section)$")


@pytest.mark.parametrize("node_type", ONE_RECORD.changes)
def test_safety_each_setting_that_names_a_record_is_held_to_a_plain_id_or_goes_in_a_body(
    node_type: str,
):
    """A setting n8n offers for the operation, by its name, that the list says nothing of."""
    entry = ONE_RECORD.changes[node_type]
    short = node_type.removeprefix(BASE)
    for version in entry.versions:
        group = versions_of(node_type)[version]
        for does, operation in entry.operations.items():
            resource, _, picked = does.partition(".")
            shown = {
                p["name"]
                for p in group["parameters"]
                if resource
                in p.get("displayOptions", {}).get("show", {}).get("resource", [resource])
                and picked in p.get("displayOptions", {}).get("show", {}).get("operation", [picked])
                and NAMES_A_RECORD.search(p["name"])
            }
            unsaid = {
                name
                for name in shown - set(operation.address)
                if (short, name) not in NOT_IN_AN_ADDRESS
            }
            assert not unsaid, does
            names = {p["name"] for p in group["parameters"]}
            assert {path.partition(".")[0] for path in operation.address} <= names


@pytest.mark.parametrize("node_type", ONE_RECORD.passes)
def test_each_block_that_passes_items_on_changes_nothing_and_its_settings_are_n8n_s(
    node_type: str,
):
    entry = ONE_RECORD.passes[node_type]
    served = versions_of(node_type)
    for version in entry.versions:
        parameters = {p["name"]: p for p in served[version]["parameters"]}
        for name, value in entry.only.items():
            assert parameters[name]["default"] == value, "n8n leaves its default out"
        for path in entry.unless:
            head, _, rest = path.partition(".")
            found = parameters[head]
            if rest:
                found = next(o for o in found["options"] if o["name"] == rest)
            assert found["type"] == "boolean" and found["default"] in (False, None), path
    if not node_type.startswith(OURS):
        classes = {g.get("class") or g["class_by"]["classes"]["append"] for g in served.values()}
        assert classes == {"read"}


@pytest.mark.parametrize(
    ("version", "parameters", "makes"),
    [
        pytest.param(1, {"resource": "issue", "operation": "update"}, "edits", id="an update"),
        pytest.param(1, {}, "creates", id="n8n leaves its defaults out"),
        pytest.param(1, {"resource": "issueComment"}, "creates", id="the resource's own default"),
        pytest.param(1, {"resource": "issue", "operation": "delete"}, None, id="not on the list"),
        pytest.param(1, {"operation": "={{ $json.do }}"}, None, id="an operation by expression"),
        pytest.param(1, {"resource": "=issue"}, None, id="a resource by expression"),
        pytest.param(1, {"resource": ["issue"]}, None, id="a resource that isn't text"),
        pytest.param(2, {"operation": "update"}, None, id="a version nobody read"),
        pytest.param(True, {"operation": "update"}, None, id="true is no version"),
        pytest.param(None, {"operation": "update"}, None, id="no version"),
    ],
)
def test_safety_a_change_counts_only_as_it_is_written(
    version: object, parameters: dict[str, object], makes: str | None
):
    operation = ONE_RECORD.changing(JIRA, version, parameters)
    assert (operation and operation.makes) == makes


def test_safety_a_block_not_on_the_list_never_counts():
    for node_type in ("httpRequest", "code", "postgres", "googleSheets", "jiraTool", "airtable"):
        assert ONE_RECORD.changing(BASE + node_type, 1, {"operation": "update"}) is None
    for node_type in ("splitOut", "code", "jira", "splitInBatches"):
        assert ONE_RECORD.passing(BASE + node_type, 1, {}) is None


@pytest.mark.parametrize(
    ("node_type", "version", "parameters", "passes"),
    [
        pytest.param("switch", 3.2, {}, True, id="each item by its first rule"),
        pytest.param("switch", 3.2, {"options": {"allMatchingOutputs": False}}, True, id="off"),
        pytest.param("switch", 3.2, {"options": {"allMatchingOutputs": True}}, False, id="by all"),
        pytest.param(
            "switch",
            3.2,
            {"options": {"allMatchingOutputs": "={{ 1 }}"}},
            False,
            id="by expression",
        ),
        pytest.param("switch", 3.2, {"options": "={{ $json }}"}, False, id="options by expression"),
        pytest.param("switch", 2, {}, False, id="a version nobody read"),
        pytest.param("merge", 3.2, {}, True, id="a merge appends"),
        pytest.param("merge", 3.2, {"mode": "combine"}, False, id="a merge that combines"),
        pytest.param("merge", 3.2, {"mode": "=append"}, False, id="a mode by expression"),
        pytest.param("set", 3.4, {"duplicateItem": True}, False, id="an item duplicated"),
    ],
)
def test_safety_a_block_passes_items_on_only_as_it_is_written(
    node_type: str, version: float, parameters: dict[str, object], passes: bool
):
    assert (ONE_RECORD.passing(BASE + node_type, version, parameters) is not None) is passes


@pytest.mark.parametrize("value", ["MOCK-12", "a", "a.b_c-1", 12, 12.0, "x" * 128])
def test_a_plain_id(value: object):
    assert plain_id(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "../boards/1",
        "a/b",
        ".",
        "..",
        "a..b",
        "%2e%2e",
        "a?b=1",
        "a#b",
        "a b",
        "MOCK-12\n",
        "\u0661",
        "x" * 129,
        True,
        None,
        1.5,
        ["MOCK-12"],
        {"id": "MOCK-12"},
    ],
)
def test_safety_not_a_plain_id(value: object):
    assert not plain_id(value)
