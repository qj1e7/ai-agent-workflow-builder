"""What the run read, as the approval page and the Teams card show it (team lead, 11 Dec): every
field under a plain label, and a list or fields with something in them as rows, one group per
entry. Every field stays and every value is exact, as DG-ASK says. Only the look changes."""

from dataclasses import replace

import pytest

from platform_api.orchestration.dispatch import ApprovalNotice, AskedStep
from platform_api.orchestration.n8n_calls import (
    Asked,
    ShownField,
    ShownRow,
    plain_label,
    shown_fields,
)
from platform_api.orchestration.teams import approval_card
from platform_api.orchestration.write_actions import Json
from platform_api.shared import ApprovalId, RunId

FINDING: dict[str, Json] = {
    "software_id": "sw_01M9",
    "state": "behind",
    "newest": "1.2.16",
    "new_versions": ["1.2.16", "1.2.15"],
    "not_found": False,
    "vulnerabilities": [],
    "detail": None,
    "count": 2.0,
}
SUMMARY = "Two new releases came out after 1.2.14: 1.2.16 and 1.2.15."
WATCHLIST_ITEM: dict[str, Json] = {
    "summary": SUMMARY,
    "findings": [FINDING],
}
"""What the release check's Agent block hands its Ask an Approver step, cut down."""


@pytest.mark.parametrize(
    ("key", "label"),
    [
        ("software_id", "Software id"),
        ("userPrincipalName", "User principal name"),
        ("new_versions", "New versions"),
        ("summary", "Summary"),
        ("HTTPStatus", "HTTP status"),
        ("userID", "User ID"),
        ("full-name", "Full name"),
        ("a.b", "A b"),
        ("__private", "Private"),
        ("2fa_code", "2fa code"),
        ("x", "X"),
        ("_", "_"),
        ("", ""),
    ],
)
def test_a_field_name_reads_as_plain_words(key: str, label: str):
    assert plain_label(key) == label


def test_a_list_of_fields_is_rows_with_plain_labels_and_exact_values():
    summary, findings = shown_fields(WATCHLIST_ITEM)
    assert summary == ShownField("summary", SUMMARY, "text", "Summary", ())
    assert (findings.name, findings.label, findings.kind) == ("findings", "Findings", "list")
    assert findings.value.startswith('[{"software_id": "sw_01M9", "state": "behind"'), (
        "the whole value stays, as the platform wrote it"
    )
    assert findings.parts == (
        (
            ShownRow("Software id", "sw_01M9", "text"),
            ShownRow("State", "behind", "text"),
            ShownRow("Newest", "1.2.16", "text"),
            ShownRow("New versions", '["1.2.16", "1.2.15"]', "list"),
            ShownRow("Not found", "false", "true_or_false"),
            ShownRow("Vulnerabilities", "[]", "list"),
            ShownRow("Detail", "null", "empty"),
            ShownRow("Count", "2.0", "number"),
        ),
    )


def test_each_entry_of_a_list_is_its_own_group_and_a_lone_value_has_no_label():
    [ids] = shown_fields({"ids": [1, "two", None, {}, [3]]})
    assert ids.parts == (
        (ShownRow(None, "1", "number"),),
        (ShownRow(None, "two", "text"),),
        (ShownRow(None, "null", "empty"),),
        (ShownRow(None, "{}", "fields"),),
        (ShownRow(None, "[3]", "list"),),
    )


def test_fields_are_one_group_of_rows():
    [owner] = shown_fields({"owner": {"login": "alee", "id": 7, "teams": {"a": 1}}})
    assert owner.parts == (
        (
            ShownRow("Login", "alee", "text"),
            ShownRow("Id", "7", "number"),
            ShownRow("Teams", '{"a": 1}', "fields"),
        ),
    )


def test_a_value_with_nothing_in_it_has_no_rows():
    for value in ([], {}, "", 0, None, True):
        [field] = shown_fields({"v": value})
        assert field.parts == ()


def test_the_teams_card_line_says_the_rows_in_plain_text():
    asked = Asked(items=(WATCHLIST_ITEM, {"username": "alee", "name": "Ann Lee"}))
    assert asked.item_lines == (
        "Summary: Two new releases came out after 1.2.14: 1.2.16 and 1.2.15. · Findings: "
        'Software id: sw_01M9, State: behind, Newest: 1.2.16, New versions: ["1.2.16", "…',
        "Username: alee · Name: Ann Lee",
    )


def test_a_list_s_entries_follow_one_another_on_the_card():
    asked = Asked(items=({"groups": [{"id": "g1"}, {"id": "g2"}], "tags": ["a", "b"]},))
    assert asked.item_lines == ("Groups: Id: g1; Id: g2 · Tags: a; b",)


def test_the_approval_card_shows_the_rows_and_no_raw_list():
    notice = ApprovalNotice(
        run_id=RunId("run_1"),
        approval_id=ApprovalId("apr_1"),
        use_case_name="Software watchlist",
        actions=(),
        link="/approvals/apr_1",
        open_url="https://portal.example.test/approvals/apr_1",
        summary="",
        lines=(),
        digest="sha256:abc",
        steps=(AskedStep("Approver"),),
        not_deciding=("Alice",),
        owner_name="Alice",
    )
    asked = Asked(items=(WATCHLIST_ITEM,))
    card = approval_card(replace(notice, read=asked.item_lines, read_count=1))
    said = card.model_dump_json()
    assert "Findings: Software id: sw_01M9, State: behind" in said
    assert "software_id" not in said
