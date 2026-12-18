"""What Fix it for me set on a change, as its pages say it (ADR 0055, amended 13 Dec 2026, I27).
The values come from comparing the plan the fix started from with the plan it kept, and each
block it changed gets one line in plain words."""

import json
from pathlib import Path
from typing import Any

import pytest

from platform_api.builder.fixed_values import fixed_lines, fixed_values, logged, setting_words
from platform_api.orchestration import WorkflowPlan

IF = "n8n-nodes-base.if"
FIX_SCOPE = Path(__file__).parents[2] / "contracts/fixtures/agent/fix-scope.json"


def plan(*blocks: tuple[str, str, dict[str, Any]]) -> WorkflowPlan:
    return WorkflowPlan.model_validate(
        {
            "name": "Release check",
            "blocks": [
                {"name": name, "type": kind, "version": 1, "parameters": parameters}
                for name, kind, parameters in blocks
            ],
            "wires": [],
            "settings": [],
        }
    )


def newer(operation: str, right: str = "") -> tuple[str, str, dict[str, Any]]:
    condition = {
        "id": "c1",
        "leftValue": "={{ $json.newer }}",
        "rightValue": right,
        "operator": {"type": "boolean", "operation": operation, "singleValue": True},
    }
    return ("Newer?", IF, {"conditions": {"conditions": [condition], "combinator": "and"}})


def test_the_walk_s_flipped_check_put_back_says_it_is_true_again():
    live, broken, fixed = plan(newer("true")), plan(newer("false")), plan(newer("true"))

    lines = fixed_lines(fixed_values(broken, fixed, live))

    assert lines == ["Fix it for me changed “Newer?”: the check is “is true” again."]


def test_a_value_the_version_in_use_doesn_t_hold_is_never_said_again():
    lines = fixed_lines(
        fixed_values(plan(newer("true")), plan(newer("false")), plan(newer("true")))
    )

    assert lines == ["Fix it for me changed “Newer?”: the check is “is false”."]


def test_only_the_values_the_fix_set_are_named():
    broken = plan(newer("false"), ("Tell", "CUSTOM.wabTell", {"what": "result"}))
    fixed = plan(newer("false", "2.0"), ("Tell", "CUSTOM.wabTell", {"what": "result"}))

    lines = fixed_lines(fixed_values(broken, fixed, None))

    assert lines == ["Fix it for me changed “Newer?”: the value the check compares with changed."]


@pytest.mark.parametrize(
    ("kind", "parameters"),
    [
        ("CUSTOM.wabProposeChange", {"title": "Bump to 2.0 for Acme"}),
        ("CUSTOM.wabProposeChange", {"body": "Bump to 2.0 for Acme"}),
        ("n8n-nodes-base.slack", {"text": "Bump to 2.0 for Acme"}),
        ("n8n-nodes-base.httpRequest", {"queryParameters": {"parameters": [{"value": "Acme"}]}}),
        ("n8n-nodes-base.set", {"assignments": {"assignments": [{"value": "Acme"}]}}),
        ("CUSTOM.wabAgent", {"inputs": {"release": "Acme"}}),
        (IF, newer("true", "Acme")[2]),
        (IF, {"unnamed": "Acme"}),
    ],
)
def test_a_free_text_value_is_named_and_never_shown_or_logged(kind: str, parameters: Any):
    """Only a setting whose value is never secret shows its value, as a change line's
    allow-list has it: a condition operand, a Set value, a query value, a title, a text, a
    message, an agent's input or a path no list names may hold what a person typed."""
    before = plan(("Step", kind, newer("true")[2] if "conditions" in parameters else {}))
    values = fixed_values(before, plan(("Step", kind, parameters)), None)

    [line] = fixed_lines(values)

    assert "Acme" not in line and "Acme" not in logged(values)
    assert line.endswith(" changed.") and " is " not in line, line


def test_a_never_secret_value_shows_whole_and_each_setting_is_named():
    kind = "CUSTOM.wabProposeChange"
    broken = plan(("Propose", kind, {"title": "a", "body": "b", "subject": "c", "place": "d"}))
    fixed = plan(("Propose", kind, {"title": "e", "body": "f", "subject": "g", "place": "h" * 60}))

    [line] = fixed_lines(fixed_values(broken, fixed, None))
    [repository] = fixed_lines(
        fixed_values(
            plan(("Read", "n8n-nodes-base.github", {"repository": "old"})),
            plan(("Read", "n8n-nodes-base.github", {"repository": "langgraph"})),
            plan(("Read", "n8n-nodes-base.github", {"repository": "langgraph"})),
        )
    )

    assert line == (
        "Fix it for me changed “Propose”: the title changed, the text changed, "
        f"the subject changed, the place it proposes in is “{'h' * 60}”."
    )
    assert repository == "Fix it for me changed “Read”: the repository is “langgraph” again."
    removed = fixed_values(broken, plan(("Propose", kind, {"title": "a", "body": "b"})), None)
    assert fixed_lines(removed) == [
        "Fix it for me changed “Propose”: the subject was removed, "
        "the place it proposes in was removed."
    ]


@pytest.mark.parametrize(
    ("kind", "path"),
    [
        (kind, path)
        for kind, paths in json.loads(FIX_SCOPE.read_text())["may_change"].items()
        for path in paths
    ],
)
def test_every_setting_a_fix_may_change_has_plain_words(kind: str, path: str):
    """The runtime's scope check (fixing/scope.py MAY_CHANGE, written to fix-scope.json) and
    these words are one list: a setting a fix may change is never said by its n8n name."""
    concrete = path.replace("[]", "[0]")

    assert setting_words(kind, concrete) is not None
