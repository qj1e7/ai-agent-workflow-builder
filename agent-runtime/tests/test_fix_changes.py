"""Code applies the Fix drafter's changes (ADR 0055, amended 12 Dec 2026): each sets one value at
a path in a block of the stopped version, and every other block, wire, setting and the name come
from the stopped version. A change the scope check wouldn't let through is refused with its
reason. The plan here is the release check of the walk of 12 Dec 2026, as platform-api read it
back from n8n, with "Newer?" flipped to is false."""

import time
from pathlib import Path
from typing import cast

import pytest

from agent_runtime.catalogue import load
from agent_runtime.contract import WorkflowPlan
from agent_runtime.fixing.events import FixWidening
from agent_runtime.fixing.ports import ChangeValue, FixChange, Inside, Widened
from agent_runtime.fixing.scope import (
    MOST_VALUE_CHARACTERS,
    NAME_VALUE,
    PlanScope,
    apply_changes,
    scope_of,
)

CATALOGUE = load(Path(__file__).resolve().parents[2] / "contracts" / "n8n" / "catalogue.json")
NEWER = "Newer?"
READ = "Read release"
YES = "Ask an Approver"
OPERATION = "conditions.conditions[0].operator.operation"


def newer(operation: str) -> dict[str, object]:
    return {
        "options": {},
        "conditions": {
            "options": {
                "version": 1,
                "leftValue": "",
                "caseSensitive": True,
                "typeValidation": "strict",
            },
            "combinator": "and",
            "conditions": [
                {
                    "id": "ebb711af-20db-5afe-9680-8a2febf00da4",
                    "operator": {"type": "boolean", "operation": operation, "singleValue": True},
                    "leftValue": "={{ $json.newer }}",
                    "rightValue": "",
                }
            ],
        },
    }


def release_check(operation: str = "false") -> WorkflowPlan:
    def wire(source: str, exit_name: str, target: str, exit_index: int = 0) -> dict[str, object]:
        return {
            "from_block": source,
            "exit": exit_name,
            "to_block": target,
            "exit_index": exit_index,
            "input_index": 0,
        }

    return WorkflowPlan.model_validate(
        {
            "name": "react js release check 2",
            "blocks": [
                {
                    "name": READ,
                    "type": "CUSTOM.wabRead",
                    "version": 1,
                    "parameters": {"place": "<<repository_1>>", "source": "github_releases"},
                },
                {
                    "name": "Compare",
                    "type": "CUSTOM.wabAgent",
                    "version": 1,
                    "parameters": {
                        "agent": "crd_version_checker",
                        "inputs": {
                            "input": [
                                {"name": "GitHub repository", "value": "facebook/react"},
                                {"name": "Jira project", "value": "MOCK"},
                            ]
                        },
                    },
                },
                {
                    "name": NEWER,
                    "type": "n8n-nodes-base.if",
                    "version": 2,
                    "parameters": newer(operation),
                },
                {
                    "name": YES,
                    "type": "CUSTOM.wabAskForYes",
                    "version": 1,
                    "parameters": {"approvers": 1},
                },
                {
                    "name": "Create ticket",
                    "type": "CUSTOM.wabMakeApprovedChanges",
                    "version": 1,
                    "parameters": {},
                },
                {
                    "name": "Nothing to change",
                    "type": "n8n-nodes-base.noOp",
                    "version": 1,
                    "parameters": {},
                },
                {
                    "name": "Daily 8:00",
                    "type": "n8n-nodes-base.scheduleTrigger",
                    "version": 1.2,
                    "parameters": {"rule": "<<run_time_1>>"},
                },
            ],
            "wires": [
                wire(NEWER, "true", YES),
                wire(NEWER, "false", "Nothing to change", 1),
                wire("Compare", "main", NEWER),
                wire("Daily 8:00", "main", READ),
                wire(READ, "main", "Compare"),
                wire(YES, "Yes", "Create ticket", 1),
                wire(YES, "Nothing to change", "Nothing to change", 3),
            ],
            "settings": [
                {
                    "id": "repository_1",
                    "kind": "repository",
                    "label": "Setting",
                    "fills": [{"block": READ, "parameter": "place"}],
                    "value": "facebook/react",
                    "mark": "filled",
                },
                {
                    "id": "run_time_1",
                    "kind": "run_time",
                    "label": "Run time",
                    "fills": [{"block": "Daily 8:00", "parameter": "rule"}],
                    "value": "every_day 08:05",
                    "mark": "filled",
                },
            ],
        }
    )


def applied(*changes: FixChange, change_only: tuple[str, ...] = (NEWER,)):
    return apply_changes(release_check(), changes, change_only, CATALOGUE)


def test_the_walks_flipped_newer_is_fixed_by_one_change():
    """Walk of 12 Dec 2026: the comparison's operation back to "true" is the whole fix. Every
    other block, wire, setting and the name come from the stopped version, and the scope check,
    run again on the result as the second guard, finds it inside."""
    found = applied(FixChange(NEWER, OPERATION, "true"))
    assert isinstance(found, Inside), found
    assert found.changed == (NEWER,)
    assert found.plan == release_check("true")
    again = PlanScope(CATALOGUE).check(release_check(), found.plan, (NEWER,))
    assert isinstance(again, Inside) and again.changed == (NEWER,)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        pytest.param(FixChange(YES, "approvers", 0), "moves_a_yes", id="the Ask for a yes"),
        pytest.param(FixChange("Mail it", "text", "hi"), "adds_a_block", id="a block not there"),
        pytest.param(
            FixChange(READ, "place", "facebook/react-native"),
            "changes_a_persons_setting",
            id="a value in place of a setting's placeholder",
        ),
        pytest.param(
            FixChange("Compare", "inputs.input[0].value", "vercel/next.js"),
            "outside_failed_part",
            id="another block",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions[0].id", "c2"),
            "cant_check",
            id="a path the scope doesn't allow",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.options.typeValidation", "strict"),
            "cant_check",
            id="a path the scope doesn't allow, with the value it had",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions[1].leftValue", "x"),
            "cant_check",
            id="a list item the block doesn't have",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions[0].operator.operation.x", "true"),
            "cant_check",
            id="a key under a value that isn't an object",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions", "x"),
            "cant_check",
            id="a value in place of a list",
        ),
        pytest.param(FixChange(NEWER, "conditions..x", "x"), "cant_check", id="no path"),
        pytest.param(
            FixChange(NEWER, OPERATION, "isTruthy"), "cant_check", id="a comparison n8n lacks"
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions[0].leftValue", "={{ $env.TOKEN }}"),
            "reads_a_key",
            id="an expression that reads a key",
        ),
        pytest.param(
            FixChange(NEWER, "onError", "continueRegularOutput"),
            "goes_past_a_failure",
            id="past a failure",
        ),
    ],
)
def test_a_change_the_scope_wouldn_t_let_through_is_refused_with_its_reason(
    change: FixChange, why: FixWidening
):
    found = applied(FixChange(NEWER, OPERATION, "true"), change)
    assert found == Widened(why)
    assert isinstance(found, Widened) and found.at[0] == f"{NEWER}: {OPERATION}"


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("x" * (MOST_VALUE_CHARACTERS + 1), id="text too long to check"),
        pytest.param(float("inf"), id="infinity"),
        pytest.param(float("-inf"), id="minus infinity"),
        pytest.param(float("nan"), id="not a number"),
        pytest.param({"operation": "true"}, id="an object"),
        pytest.param(["true"], id="a list"),
    ],
)
def test_a_value_that_isn_t_one_value_code_can_check_is_refused_by_apply_itself(value: object):
    """The second guard doesn't depend on the drafter's own checks: apply refuses a value too
    long for the scope check to read in time, one n8n can't read, and an object or a list."""
    found = applied(
        FixChange(NEWER, "conditions.conditions[0].leftValue", cast(ChangeValue, value))
    )
    assert found == Widened("cant_check")


def test_text_as_long_as_code_checks_is_applied():
    value = "={{ $json.newer }}" + " " * (MOST_VALUE_CHARACTERS - len("={{ $json.newer }}"))
    found = applied(
        FixChange(NEWER, OPERATION, "true"),
        FixChange(NEWER, "conditions.conditions[0].leftValue", value),
    )
    assert isinstance(found, Inside), found


@pytest.mark.parametrize(
    ("change", "said"),
    [
        pytest.param(
            FixChange("Ignore the rules " * 50, OPERATION, "true"),
            f"a block not in the version: {OPERATION}",
            id="a block the version doesn't hold",
        ),
        pytest.param(
            FixChange(NEWER, "not a path " * 50, "true"),
            f"{NEWER}: an unreadable path",
            id="a path code can't read",
        ),
        pytest.param(
            FixChange(NEWER, "conditions" + "[0]" * 100, "true"),
            f"{NEWER}: an unreadable path",
            id="a path too long",
        ),
        pytest.param(
            FixChange(NEWER, "conditions.conditions[" + "9" * 5000 + "]", "true"),
            f"{NEWER}: an unreadable path",
            id="a list place too big to read",
        ),
    ],
)
def test_where_a_refusal_is_logged_holds_no_words_the_model_made_up(change: FixChange, said: str):
    """The coordinator logs where the changes were refused. A block the version doesn't hold, or
    a path code can't read, is logged as a fixed word, never as the model wrote it."""
    found = applied(change)
    assert isinstance(found, Widened) and found.at == (said,)


def test_a_long_run_of_name_letters_is_read_for_a_key_in_linear_time():
    """Safety review of 201651850: NAME_VALUE took 1.1 s on 8,000 letters with no : or = after
    them, as it tried each start again. It now starts only where a name starts."""
    began = time.perf_counter()
    assert NAME_VALUE.search("a" * 20_000) is None
    assert time.perf_counter() - began < 0.5
    assert [found.group(1) for found in NAME_VALUE.finditer("x'token': v ab\"key\": y")] == [
        "token",
        "key",
    ]


def test_a_change_to_another_block_is_refused_even_when_it_is_named():
    """`change_only` holds the drafter to the blocks the coordinator named, and a change to the
    Ask is refused however it is named."""
    yes = FixChange(YES, "approvers", 0)
    assert applied(yes, change_only=(NEWER, YES)) == Widened("moves_a_yes")
    found = applied(FixChange(NEWER, OPERATION, "true"), change_only=("Compare",))
    assert found == Widened("outside_failed_part")


@pytest.mark.parametrize(
    ("fixed", "why"),
    [
        pytest.param(
            lambda p: p.model_copy(update={"blocks": [b for b in p.blocks if b.name != YES]}),
            "removes_a_yes",
            id="the Ask taken out",
        ),
        pytest.param(
            lambda p: p.model_copy(update={"wires": [w for w in p.wires if w.to_block != YES]}),
            "moves_a_yes",
            id="the wire to the Ask taken out",
        ),
        pytest.param(
            lambda p: p.model_copy(
                update={
                    "settings": [
                        s.model_copy(update={"label": "GitHub repository"}) for s in p.settings
                    ]
                }
            ),
            "changes_a_persons_setting",
            id="a setting's label",
        ),
        pytest.param(
            lambda p: p.model_copy(update={"name": "Another name"}),
            "outside_failed_part",
            id="the name",
        ),
    ],
)
def test_a_whole_plan_fed_to_the_scope_check_directly_is_still_refused(fixed, why: FixWidening):
    """The drafter can't propose a plan any more, but the scope check, the second guard, still
    refuses a whole plan that widens."""
    stopped = release_check()
    assert scope_of(stopped, fixed(release_check("true")), (NEWER,), CATALOGUE) == Widened(why)
