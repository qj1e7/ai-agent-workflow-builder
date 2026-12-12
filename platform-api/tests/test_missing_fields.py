"""Finding the fields a run's steps named that its data didn't have, from n8n's own record."""

import time
from typing import Any

import pytest

from platform_api.orchestration.missing_fields import MissingField, missing_fields

READ = "Fetch releases"
RELEASE = {"tag_name": "1.2.16", "prerelease": False, "name": None, "author": {"login": "ann"}}


def ran(*items: dict[str, Any], after: str | None = None, output: int = 0) -> list[dict[str, Any]]:
    source = [] if after is None else [{"previousNode": after, "previousNodeOutput": output}]
    return [{"source": source, "data": {"main": [[{"json": item} for item in items]]}}]


def step(value: Any, name: str = "Title", **node: Any) -> dict[str, Any]:
    return {"name": name, "parameters": {"value": value}, **node}


def condition(field: str, operation: str, kind: str = "boolean") -> dict[str, Any]:
    operator = {"type": kind, "operation": operation}
    left = f"={{{{ $json.{field} }}}}"
    return {"conditions": {"conditions": [{"leftValue": left, "operator": operator}]}}


def found(value: Any, *items: dict[str, Any]) -> tuple[MissingField, ...]:
    """What a step named Title, which ran on the items of Fetch releases, found missing."""
    run = {READ: ran(*items), "Title": ran({"done": True}, after=READ)}
    data = {"resultData": {"runData": run}}
    return missing_fields({"nodes": [{"name": READ}, step(value)]}, data)


@pytest.mark.parametrize(
    ("value", "field"),
    [
        ("={{ 'New release ' + $json.tag }}", "tag"),
        ("=New release {{ $json.tag }} is out", "tag"),
        ("={{ $json['release tag'] }}", "release tag"),
        ('={{ $json["tag"].toUpperCase() }}', "tag"),
        ("={{ $json.author.email }}", "author.email"),
        ("={{ $json.release.tag.name }}", "release"),
        ("={{ $input.first().json.tag }}", "tag"),
        ("={{ $input.item.json.tag }}", "tag"),
        ("={{ $('Fetch releases').item.json.tag }}", "tag"),
        ("={{ $('Fetch releases').all()[0].json.tag }}", "tag"),
        ('={{ $node["Fetch releases"].json.tag }}', "tag"),
        ("={{ $json.prerelease === false ? 'a' : $json.tag }}", None),
        (condition("pre_release", "equals"), "pre_release"),
        (condition("pre_release", "false"), "pre_release"),
        (condition("tag", "notEmpty", "string"), "tag"),
        (condition("tag", "empty", "string"), "tag"),
        ({"rows": [{"name": "Version", "value": "={{ $json.tag }}"}]}, "tag"),
    ],
)
def test_a_field_no_item_has_is_missing(value: Any, field: str | None) -> None:
    expected = () if field is None else (MissingField("Title", field, READ),)
    assert found(value, RELEASE) == expected


@pytest.mark.parametrize(
    "value",
    [
        "={{ 'New release ' + $json.tag_name }}",
        "={{ $json.tag_name.toUpperCase() }}",
        "={{ $json.tag_name.length }}",
        "={{ $json.author.login }}",
        "={{ $json.name }}",
        "={{ $json.name.first }}",
        "={{ $json.tag ?? 'no tag' }}",
        "={{ $json.tag || 'no tag' }}",
        "={{ $json.tag?.name }}",
        "={{ $json.tag ? 'tagged' : 'untagged' }}",
        "={{ $json.tag !== undefined }}",
        "={{ !$json.tag }}",
        "={{ $json.tag.isEmpty() }}",
        "={{ $ifEmpty($json.tag, 'none') }}",
        "={{ 'the $json.tag field' }}",
        "={{ $('Never ran').item.json.tag }}",
        "={{ $json[$json.tag_name] }}",
        "={{ $now.toISO() }}",
        "={{ 'Failed: ' + $json.error.message }}",
        condition("error", "empty", "string"),
        "={{ $json.tag ",
        "The text $json.tag as it is written",
        "return $json.tag",
        condition("tag", "exists", "string"),
        condition("tag", "notExists", "string"),
        7,
        None,
    ],
)
def test_a_field_that_is_there_or_done_without_is_not_missing(value: Any) -> None:
    assert found(value, RELEASE) == ()


def test_one_item_that_has_the_field_is_enough() -> None:
    assert found("={{ $json.thread }}", {"text": "a"}, {"text": "b", "thread": "1"}) == ()
    assert found("={{ $json.thread }}", {"text": "a"}, {"text": "b"}) == (
        MissingField("Title", "thread", READ),
    )


@pytest.mark.parametrize("nothing", [{}, {"error": "GitHub didn't answer"}])
def test_a_step_that_decides_on_nothing_found_may_go_on(nothing: dict[str, Any]) -> None:
    assert found(condition("tag_name", "notEmpty", "string"), nothing) == ()
    assert found(condition("prerelease", "equals"), nothing) == ()


def test_a_step_with_no_items_is_not_judged() -> None:
    assert found("={{ $json.tag }}") == ()


def test_only_the_exit_the_step_hangs_on_is_read() -> None:
    sorted_ = [{"data": {"main": [[{"json": {"old": 1}}], [{"json": {"new": 1}}]]}}]
    run = {"Sort": sorted_, "Title": ran({}, after="Sort", output=1)}
    data = {"resultData": {"runData": run}}
    workflow = {"nodes": [{"name": "Sort"}, step("={{ $json.old }}")]}
    assert missing_fields(workflow, data) == (MissingField("Title", "old", "Sort"),)


def test_a_block_that_never_ran_or_is_off_is_not_judged() -> None:
    data = {"resultData": {"runData": {READ: ran(RELEASE), "Off": ran(RELEASE, after=READ)}}}
    nodes = [step("={{ $json.tag }}"), step("={{ $json.tag }}", "Off", disabled=True)]
    assert missing_fields({"nodes": nodes}, data) == ()


def test_nothing_read_from_a_made_up_output_is_judged() -> None:
    """A test run uses a block's pinned output in place of running it, so its fields, and those
    of the blocks after it, aren't the real ones. n8n 2.42.6 keeps the pins a run used in its
    resultData, also while it runs, and none in its workflowData (seen live, 11 Dec 2026)."""
    skipped = {"skipped": "Post skipped in the test run."}
    run = {
        READ: ran(RELEASE),
        "Post": ran(skipped, after=READ),
        "Pass on": ran(skipped, after="Post"),
        "Title": ran({}, after="Pass on"),
    }
    from_the_pin = {"nodes": [step("={{ $json.ts }}")]}
    past_the_pin = {"nodes": [step("={{ $('Fetch releases').item.json.tag }}")]}
    used = {"resultData": {"runData": run, "pinData": {"Post": [{"json": skipped}]}}}
    assert missing_fields(from_the_pin, used) == ()
    assert missing_fields(past_the_pin, used) == (MissingField("Title", "tag", READ),)
    ran_for_real = {"resultData": {"runData": run}}
    assert missing_fields(from_the_pin, ran_for_real) == (MissingField("Title", "ts", "Pass on"),)


def running(value: str, *items: dict[str, Any]) -> dict[str, Any]:
    """n8n's record while Title runs: the block isn't in its run data yet, only on its stack."""
    head = {
        "node": {"name": "Title"},
        "data": {"main": [[{"json": item} for item in items]]},
        "source": {"main": [{"previousNode": READ}]},
    }
    run = {"runData": {READ: ran(*items)}}
    return {"resultData": run, "executionData": {"nodeExecutionStack": [head]}}


def test_the_block_that_runs_now_is_judged_by_the_input_n8n_holds_for_it() -> None:
    value = "={{ 'New release ' + $json.tag }}"
    workflow = {"nodes": [{"name": READ}, step(value)]}
    missing = (MissingField("Title", "tag", READ),)
    assert missing_fields(workflow, running(value, RELEASE), now_at="Title") == missing
    assert missing_fields(workflow, running(value, RELEASE)) == ()
    assert missing_fields(workflow, running(value, {"tag": "1"}), now_at="Title") == ()


def test_the_block_that_runs_now_may_not_send_words_from_an_empty_item() -> None:
    value = "={{ 'New release ' + $json.tag }}"
    workflow = {"nodes": [{"name": READ}, step(value)]}
    missing = (MissingField("Title", "tag", READ),)
    assert missing_fields(workflow, running(value, {}), now_at="Title") == missing


def test_a_long_setting_with_braces_left_open_takes_no_time() -> None:
    started = time.monotonic()
    assert found("=" + "{{ " * 50_000, RELEASE) == ()
    assert time.monotonic() - started < 2


ODD_LINK = {"source": [{"previousNode": READ, "previousNodeRun": -7, "previousNodeOutput": 9}]}
ODD = [
    {},
    {"resultData": None},
    {"resultData": {"runData": {READ: 1}}},
    {"resultData": {"runData": {READ: ran(RELEASE), "Title": [ODD_LINK]}}},
]


@pytest.mark.parametrize("odd", ODD)
def test_a_record_in_another_shape_finds_nothing(odd: dict[str, Any]) -> None:
    assert missing_fields({"nodes": [step("={{ $json.tag }}")]}, odd, now_at="Title") == ()
