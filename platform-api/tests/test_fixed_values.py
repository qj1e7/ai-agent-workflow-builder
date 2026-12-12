"""What Fix it for me set on a change, as its pages say it (ADR 0055, amended 13 Dec 2026, I27).
The values come from comparing the plan the fix started from with the plan it kept, and each
block it changed gets one line in plain words."""

import json
from pathlib import Path
from typing import Any

import pytest

from platform_api.builder.fixed_values import fixed_lines, fixed_values, setting_words
from platform_api.orchestration import WorkflowPlan
from platform_api.orchestration.key_shapes import HIDDEN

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

    assert lines == ["Fix it for me changed “Newer?”: the value the check compares with is “2.0”."]


def test_a_value_shaped_like_a_key_is_hidden_and_a_long_one_is_cut():
    key = "sk-" + "ant-" + "api03-" + "A" * 40
    words = "a release name that runs well past what a line shows"
    kind = "CUSTOM.wabProposeChange"
    broken = plan(("Propose", kind, {"title": "old", "body": "old"}))
    fixed = plan(("Propose", kind, {"title": key, "body": words}))

    [line] = fixed_lines(fixed_values(broken, fixed, None))

    assert key not in line
    assert line == (
        f"Fix it for me changed “Propose”: the title is {HIDDEN}, the text is “{words[:39]}…”."
    )


def test_a_removed_value_says_so_and_more_than_three_are_counted():
    kind = "CUSTOM.wabProposeChange"
    broken = plan(("Propose", kind, {"title": "a", "body": "b", "subject": "c", "place": "d"}))
    fixed = plan(("Propose", kind, {"title": "e", "body": "f", "subject": "g"}))

    [line] = fixed_lines(fixed_values(broken, fixed, None))

    assert line == (
        "Fix it for me changed “Propose”: the title is “e”, the text is “f”, "
        "the subject is “g”, and 1 more setting."
    )
    [removed] = fixed_lines(fixed_values(broken, plan(("Propose", kind, {})), None)[3:])
    assert removed == "Fix it for me changed “Propose”: the place it proposes in was removed."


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
