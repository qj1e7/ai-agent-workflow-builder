"""Recorded samples (ADR 0054, section 6). A real answer is kept only as its allow list says: every
field the list doesn't name is left out, text people wrote is replaced, a value that breaks its
field's shape becomes a made-up one of the same type (ADR 0072), and key shapes are masked. Code
varies the samples for odd data.

Every person here is made up at run time, and none is a real person."""

import json
import secrets
import time
from typing import Any

import pytest

from platform_api.orchestration.recorded_samples import (
    ALLOW_LISTS,
    FAKE_LINK,
    LONG_TEXT_LENGTH,
    MADE_UP,
    MASKED,
    PAGE_ID,
    PAGE_TITLE,
    RELEASE_NOTES,
    SAMPLE_ITEMS,
    SUFFIX,
    UNLISTED_TEXT,
    AnswerKind,
    RecordedSamples,
    Sample,
    answer_of,
    made_up_like,
    record_run,
    scrub,
    vary,
)


def person() -> dict[str, str]:
    tag = secrets.token_hex(4)
    return {
        "name": f"Person {tag}",
        "email": f"person.{tag}@example.com",
        "login": f"user-{tag}",
        "id": str(secrets.randbelow(10**9) + 10**8),
    }


def github_release(tag: str = "1.2.16", someone: dict[str, str] | None = None) -> dict[str, Any]:
    """GitHub's answer for one release, with a person in each place GitHub puts one."""
    who = someone or person()
    return {
        "url": "https://api.github.com/repos/acme/tool/releases/1",
        "html_url": f"https://github.com/{who['login']}/tool/releases/tag/{tag}",
        "id": int(who["id"]),
        "node_id": "RE_made_up",
        "tag_name": tag,
        "target_commitish": "main",
        "name": tag,
        "body": f"Thanks {who['name']} ({who['email']}) for this one.",
        "draft": False,
        "prerelease": True,
        "created_at": "2026-10-28T08:00:00Z",
        "published_at": "2026-10-28T09:00:00Z",
        "author": {"login": who["login"], "id": int(who["id"]), "avatar_url": "https://a/u/1"},
        "assets": [{"uploader": {"login": who["login"], "email": who["email"]}}],
    }


def read_release(tag: str = "1.2.16") -> dict[str, Any]:
    return {"kind": "release", "id": tag, "name": tag, "published_at": "2026-10-28T09:00:00Z"}


def page(someone: dict[str, str]) -> dict[str, Any]:
    return {
        "kind": "page",
        "id": "40001",
        "title": f"Notes by {someone['name']}",
        "version": 7,
        "url": f"https://wiki.example/spaces/{someone['login']}/pages/40001",
        "text": f"Ask {someone['email']} before you patch.",
    }


def jira_issue(someone: dict[str, str]) -> dict[str, Any]:
    return {
        "id": someone["id"],
        "key": "SUP-12",
        "self": f"https://jira.example/rest/api/2/issue/{someone['id']}",
        "fields": {
            "summary": f"Patch the servers for {someone['name']}",
            "description": f"Call {someone['email']}.",
            "status": {"name": "In Progress", "id": "3"},
            "assignee": {"displayName": someone["name"], "emailAddress": someone["email"]},
            "reporter": {"accountId": someone["id"]},
            "created": "2026-10-28T09:00:00.000+0800",
            "updated": "2026-10-29T10:30:00.000+0800",
        },
    }


def holds_any(scrubbed: object, someone: dict[str, str]) -> list[str]:
    text = json.dumps(scrubbed)
    return [value for value in someone.values() if value in text]


# The allow lists


def test_a_github_release_keeps_the_values_on_its_allow_list_and_the_other_fields_names() -> None:
    [kept] = scrub("github.release", [github_release()])
    assert kept == {
        "tag_name": "1.2.16",
        "name": "1.2.16",
        "published_at": "2026-10-28T09:00:00Z",
        "created_at": "2026-10-28T08:00:00Z",
        "html_url": "https://github.com/sample/sample/releases/tag/1.2.16",
        "prerelease": True,
        "draft": False,
        "body": RELEASE_NOTES,
        "url": UNLISTED_TEXT,
        "id": 0,
        "node_id": UNLISTED_TEXT,
        "target_commitish": UNLISTED_TEXT,
        "author": None,
        "assets": [],
    }


@pytest.mark.parametrize(
    "name",
    ["priya@example.com", "priya.tan", "Priya Tan.x", "Priya Tan", "Priya\n", "48x48", "a" * 65],
)
def test_a_field_whose_name_is_not_a_plain_one_is_left_out(name: str) -> None:
    release = {**github_release(), name: "value"}
    kept = RecordedSamples().record("github.release", [release], "real_run", whole=True)
    plain = RecordedSamples().record("github.release", [github_release()], "real_run")
    assert kept.fields == plain.fields
    assert not kept.whole, "a step that names it is never said to miss it"


def test_a_jira_issue_with_hundreds_of_fields_is_whole() -> None:
    issue = jira_issue(person())
    issue["fields"].update({f"customfield_{n}": None for n in range(900)})
    kept = RecordedSamples().record("jira.issue", [issue] * 50, "real_run", whole=True)
    assert kept.whole
    assert len(json.dumps(kept.items)) < 200_000


def test_a_field_outside_the_list_keeps_a_time_a_time_and_a_yes_or_no_as_text_one() -> None:
    release = {**github_release(), "updated_at": "2026-11-01T10:00:00Z", "immutable": "true"}
    [kept] = scrub("github.release", [release])
    assert (kept["updated_at"], kept["immutable"]) == ("2026-10-28T09:00:00Z", "false")


def test_a_field_named_like_a_key_is_left_out() -> None:
    made_up_key = "k" + secrets.token_hex(20)
    [kept] = scrub("github.release", [{**github_release(), made_up_key: 1}])
    assert made_up_key not in json.dumps(kept)


def test_a_read_is_whole_only_when_what_is_kept_names_each_field_of_every_item() -> None:
    def whole(*items: dict[str, Any]) -> bool:
        return RecordedSamples().record("github.release", items, "real_run", whole=True).whole

    release = github_release()
    assert whole(release)
    many = [release] * SAMPLE_ITEMS
    assert whole(*many, release)
    assert not whole(*many, {**release, "only_here": 1})
    assert not RecordedSamples().record("github.release", [release], "real_run").whole


@pytest.mark.parametrize(
    ("answer", "raw"),
    [
        ("github.release", lambda who: github_release(someone=who)),
        ("read.page", page),
        ("jira.issue", jira_issue),
    ],
)
def test_no_name_email_or_account_id_survives_a_scrub(answer: AnswerKind, raw: Any) -> None:
    someone = person()
    scrubbed = scrub(answer, [raw(someone)])
    assert holds_any(scrubbed, someone) == []
    assert set(scrubbed[0]) == set(raw(someone)), "each field's name stays"


@pytest.mark.parametrize("answer", list(ALLOW_LISTS))
def test_a_person_in_every_allowed_field_is_left_out_or_replaced(answer: AnswerKind) -> None:
    """Even where the allow list keeps a value, a person can't pass its shape."""
    someone = person()
    raw: dict[str, Any] = {}
    for path in ALLOW_LISTS[answer].fields:
        for value in someone.values():
            *parents, last = path.split(".")
            where = raw
            for part in parents:
                where = where.setdefault(part, {})
            where[last] = value
            assert holds_any(scrub(answer, [raw]), someone) == [], (path, value)


def test_the_text_people_wrote_is_replaced_by_a_fixed_value() -> None:
    someone = person()
    [scrubbed] = scrub("read.page", [page(someone)])
    assert scrubbed["title"] == PAGE_TITLE
    assert scrubbed["url"] == FAKE_LINK
    assert scrubbed["id"] == PAGE_ID, "a number alone can't show what it names"
    assert scrubbed["version"] == 7


def test_a_release_name_is_kept_only_when_it_is_its_tag() -> None:
    release = {**github_release(), "name": "Spring release, thanks to all"}
    assert scrub("github.release", [release])[0]["name"] == "1.2.16"
    item = {**read_release("2.0.1"), "name": "2.0.1"}
    assert scrub("read.release", [item])[0]["name"] == "2.0.1"


def test_a_jira_status_outside_the_fixed_words_becomes_to_do() -> None:
    issue = jira_issue(person())
    issue["fields"]["status"]["name"] = "Waiting on a person"
    fields: Any = scrub("jira.issue", [issue])[0]["fields"]
    assert fields["status"] == {"name": "To Do", "id": UNLISTED_TEXT}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("published_at", "yesterday"),
        ("published_at", 1_793_000_000),
        ("published_at", 1.5),
        ("prerelease", "ask Priya"),
        ("prerelease", 1),
        ("draft", ["someone"]),
        ("tag_name", "release with spaces"),
        ("tag_name", "no-version-here"),
        ("tag_name", True),
        ("body", {"by": "someone"}),
    ],
)
def test_a_value_that_breaks_its_fields_shape_becomes_a_made_up_one_of_its_type(
    field: str, value: object
) -> None:
    [kept] = scrub("github.release", [{**github_release(), field: value}])
    assert kept[field] != value
    assert isinstance(kept[field], int if isinstance(value, float) else type(value))


@pytest.mark.parametrize("value", [None, ""])
@pytest.mark.parametrize("field", ["tag_name", "name", "published_at", "prerelease", "body"])
def test_a_field_that_is_there_and_empty_stays_so(field: str, value: object) -> None:
    [kept] = scrub("github.release", [{**github_release(), field: value}])
    assert kept[field] == value


@pytest.mark.parametrize("value", ["true", "false"])
def test_a_yes_or_no_that_comes_as_text_is_kept(value: str) -> None:
    [kept] = scrub("github.release", [{**github_release(), "prerelease": value}])
    assert kept["prerelease"] == value


def test_a_releases_name_stays_when_its_tag_is_gone() -> None:
    release = github_release("2.0.1")
    del release["tag_name"]
    [kept] = scrub("github.release", [release])
    assert "tag_name" not in kept
    assert kept["name"] == MADE_UP["github.release"].items[0]["name"], "never the text itself"


@pytest.mark.parametrize(
    ("answer", "path", "value"),
    [
        ("github.release", "tag_name", "1" * 100_000),
        ("github.release", "tag_name", "1" * 100_000 + " "),
        ("github.release", "tag_name", "1." * 50_000),
        ("github.release", "published_at", "2026-10-28T" + "0" * 100_000),
        ("read.release", "id", "1" * 100_000),
        ("jira.issue", "key", "A" * 100_000 + "-1"),
        ("jira.issue", "key", "A-" + "1" * 100_000),
    ],
    ids=["digits", "digits-then-space", "dotted", "time", "read-id", "key-letters", "key-digits"],
)
def test_a_long_value_is_replaced_at_once_whatever_its_shape(
    answer: AnswerKind, path: str, value: str
) -> None:
    """A value longer than its field ever is is replaced before any pattern reads it, so a long
    run of digits can't make a pattern take long. The body may be 2 MB."""
    *parents, last = path.split(".")
    item: dict[str, Any] = {}
    where = item
    for part in parents:
        where = where.setdefault(part, {})
    where[last] = value
    started = time.perf_counter()
    [kept] = scrub(answer, [item])
    assert time.perf_counter() - started < 0.05
    assert value not in json.dumps(kept)


def test_a_value_with_the_shape_of_a_key_is_masked() -> None:
    made_up_key = "1.0.0+" + secrets.token_hex(20)
    [kept] = scrub("github.release", [github_release(tag=made_up_key)])
    assert kept["tag_name"] == MASKED
    assert made_up_key not in json.dumps(kept)
    assert scrub("github.release", [kept]) == (kept,), "the gateway removes them a second time"


@pytest.mark.parametrize("tag", ["n8n@2.4.2", "n8n@v2.4.2", "cli==0.4.37"])
def test_a_package_and_its_version_are_kept(tag: str) -> None:
    [kept] = scrub("github.release", [github_release(tag=tag)])
    assert kept["tag_name"] == tag


def test_a_tag_that_names_an_account_is_not_kept() -> None:
    [kept] = scrub("github.release", [github_release(tag="someone@corp.1.2")])
    assert (kept["tag_name"], kept["name"]) == ("1.2.16", "1.2.16")


def test_a_scrub_of_a_scrubbed_answer_changes_nothing() -> None:
    for answer, sample in MADE_UP.items():
        assert scrub(answer, sample.items) == sample.items, answer
        assert scrub(answer, scrub(answer, sample.items)) == sample.items


def test_anything_but_an_object_is_left_out() -> None:
    assert scrub("read.release", [read_release(), "1.2.16", None, [1]]) == (
        scrub("read.release", [read_release()])
    )


# What each read block gives


def node(node_type: str, **parameters: Any) -> dict[str, Any]:
    return {"name": "Block", "type": node_type, "typeVersion": 1, "parameters": parameters}


@pytest.mark.parametrize(
    ("block", "answer"),
    [
        (node("CUSTOM.wabRead"), "read.release"),
        (node("CUSTOM.wabRead", source="github_releases"), "read.release"),
        (node("CUSTOM.wabRead", source="confluence_page"), "read.page"),
        (node("CUSTOM.wabRead", source="jira_tickets"), None),
        (node("n8n-nodes-base.github", resource="release", operation="getAll"), "github.release"),
        (node("n8n-nodes-base.github", resource="issue", operation="get"), None),
        (node("n8n-nodes-base.github"), None),
        (node("n8n-nodes-base.jira", resource="issue", operation="getAll"), "jira.issue"),
        (node("n8n-nodes-base.jira", operation="get"), "jira.issue"),
        (node("n8n-nodes-base.jira", operation="changelog"), None),
        (node("n8n-nodes-base.slack"), None),
        (node("n8n-nodes-base.httpRequest", url="https://api.github.com"), None),
    ],
)
def test_each_read_block_gives_one_answer_kind_or_none(
    block: dict[str, Any], answer: str | None
) -> None:
    assert answer_of(block) == answer


# Variations, which code makes


def test_each_variation_changes_the_newest_item_only() -> None:
    sample = MADE_UP["github.release"]
    varied = vary(sample.items, "github.release", ["suffix", "empty_field", "long_text"])
    assert isinstance(varied, tuple)
    first, *rest = varied
    assert first["tag_name"] == str(sample.items[0]["tag_name"]) + SUFFIX
    assert first["name"] == ""
    assert len(str(first["body"])) == LONG_TEXT_LENGTH
    assert rest == list(sample.items[1:])
    assert vary(sample.items, "github.release", []) == sample.items


@pytest.mark.parametrize("answer", list(ALLOW_LISTS))
def test_every_variation_an_answer_takes_keeps_it_a_valid_item(answer: AnswerKind) -> None:
    sample = MADE_UP[answer]
    for variation in ALLOW_LISTS[answer].varies:
        varied = vary(sample.items, answer, [variation])
        assert isinstance(varied, tuple) and varied != sample.items, (answer, variation)


def test_a_variation_leaves_out_a_field_the_item_does_not_have() -> None:
    varied = vary(({"name": "1.2.16", "prerelease": True},), "github.release", ["suffix"])
    assert varied == ({"name": "1.2.16", "prerelease": True},)


# The made-up twin of a real read (ADR 0072)


def real(answer: AnswerKind, *items: dict[str, Any]) -> Sample:
    return RecordedSamples().record(answer, items, "real_run", block="Read it")


@pytest.mark.parametrize("answer", list(ALLOW_LISTS))
def test_a_read_in_the_shape_we_know_gets_the_made_up_values(answer: AnswerKind) -> None:
    made_up = made_up_like(real(answer, *map(dict, MADE_UP[answer].items)))
    assert made_up.items == MADE_UP[answer].items
    assert (made_up.block, made_up.origin) == ("Read it", "made_up")


def test_a_made_up_sample_takes_the_real_reads_fields_and_types_never_its_values() -> None:
    release = {**github_release("9.9.9"), "prerelease": "true"}
    del release["published_at"]
    made_up = made_up_like(real("github.release", release))
    assert made_up.id != real("github.release", release).id
    for item, usual in zip(made_up.items, MADE_UP["github.release"].items, strict=True):
        assert item == {
            **{k: v for k, v in usual.items() if k != "published_at"},
            "prerelease": "false",
            "url": UNLISTED_TEXT,
            "id": 0,
            "node_id": UNLISTED_TEXT,
            "target_commitish": UNLISTED_TEXT,
            "author": None,
            "assets": [],
        }


def test_a_field_one_item_has_is_there_and_an_empty_one_keeps_its_made_up_value() -> None:
    first, second = github_release("2.0.1"), github_release("2.0.0")
    del first["body"]
    first["name"] = second["name"] = None
    made_up = made_up_like(real("github.release", first, second))
    assert made_up.items[0]["body"] == RELEASE_NOTES
    assert made_up.items[0]["name"] == MADE_UP["github.release"].items[0]["name"]


def test_a_nested_field_takes_the_real_reads_shape_too() -> None:
    issue = jira_issue(person())
    del issue["fields"]["status"]
    fields: Any = made_up_like(real("jira.issue", issue)).items[0]["fields"]
    assert set(fields) == {
        *("summary", "created", "updated"),
        *("description", "assignee", "reporter"),
    }


def test_a_variation_an_answer_has_no_field_for_is_refused_in_words() -> None:
    refused = vary(MADE_UP["read.page"].items, "read.page", ["suffix"])
    assert refused == "A Confluence page has no version to vary with “suffix”."
    assert vary((), "read.release", ["long_text"]) == "This sample has nothing to vary."


# The store


def test_the_store_starts_with_the_made_up_samples() -> None:
    store = RecordedSamples()
    for answer, sample in MADE_UP.items():
        assert store.for_block("Any block", answer) == sample
        assert store.get(sample.id) == sample
        assert sample.origin == "made_up"


def test_the_store_scrubs_before_it_keeps() -> None:
    someone = person()
    store = RecordedSamples()
    kept = store.record("github.release", [github_release(someone=someone)], "real_run")
    assert holds_any(kept.items, someone) == []
    assert store.get(kept.id) == kept
    assert kept.id.startswith("smp_")


def test_the_store_prefers_a_blocks_own_sample_then_one_of_its_kind() -> None:
    store = RecordedSamples()
    any_block = store.record("read.release", [read_release("3.0.0")], "mock")
    assert store.for_block("Read releases", "read.release") == any_block
    own = store.record("read.release", [read_release("3.1.0")], "real_run", block="Read releases")
    assert store.for_block("Read releases", "read.release") == own
    assert store.for_block("Other", "read.release") == own, "the newest of its kind"
    store.record("read.release", [read_release("3.2.0")], "real_run", block="Other")
    assert store.for_block("Read releases", "read.release") == own


def test_a_sample_keeps_at_most_its_limit_of_items() -> None:
    many = [read_release(f"1.{n}.0") for n in range(SAMPLE_ITEMS + 5)]
    kept = RecordedSamples().record("read.release", many, "real_run")
    assert len(kept.items) == SAMPLE_ITEMS
    assert kept.items[0]["id"] == "1.0.0", "newest first, as read"


def test_the_store_forgets_its_oldest_recorded_sample_past_its_limit() -> None:
    store = RecordedSamples(limit=2)
    first = store.record("read.release", [read_release("1.0.0")], "real_run")
    store.record("read.release", [read_release("2.0.0")], "real_run")
    store.record("read.release", [read_release("3.0.0")], "real_run")
    assert store.get(first.id) is None
    assert store.get(MADE_UP["read.release"].id) is not None, "made-up samples stay"


def test_a_given_id_names_the_sample() -> None:
    kept = RecordedSamples().record(
        "read.release", [read_release()], "real_run", sample_id="langgraph-1"
    )
    assert kept.id == "langgraph-1"


# A real run's reads


def test_a_real_run_records_what_each_read_block_returned_scrubbed() -> None:
    someone = person()
    version = {
        "nodes": [
            {**node("CUSTOM.wabRead", source="github_releases"), "name": "Read releases"},
            {
                **node("n8n-nodes-base.github", resource="release", operation="getAll"),
                "name": "GitHub releases",
            },
            {**node("n8n-nodes-base.slack"), "name": "Post in Slack"},
            {**node("CUSTOM.wabRead", source="jira_tickets"), "name": "Read tickets"},
        ]
    }

    def ran(*items: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"data": {"main": [[{"json": item} for item in items]]}}]

    run_data = {
        "Read releases": ran(read_release("1.2.16")),
        "GitHub releases": ran(github_release(someone=someone)),
        "Post in Slack": ran({"ok": True, "channel": someone["login"]}),
        "Read tickets": ran({"key": "SUP-1", "summary": someone["name"]}),
    }
    store = RecordedSamples()
    kept = record_run(store, version, run_data)
    assert [(s.block, s.answer, s.origin) for s in kept] == [
        ("Read releases", "read.release", "real_run"),
        ("GitHub releases", "github.release", "real_run"),
    ]
    assert holds_any([s.items for s in kept], someone) == []
    assert store.for_block("GitHub releases", "github.release") == kept[1]


def test_a_block_that_ran_with_nothing_or_failed_records_nothing() -> None:
    version = {"nodes": [{**node("CUSTOM.wabRead"), "name": "Read releases"}]}
    for run_data in ({}, {"Read releases": []}, {"Read releases": [{"error": {"message": "x"}}]}):
        assert record_run(RecordedSamples(), version, run_data) == ()


def test_an_error_a_read_passes_on_is_not_a_read() -> None:
    version = {"nodes": [{**node("CUSTOM.wabRead"), "name": "Read releases"}]}
    passed_on = [{"data": {"main": [[{"json": {"error": "GitHub didn't answer"}}]]}}]
    assert record_run(RecordedSamples(), version, {"Read releases": passed_on}) == ()
