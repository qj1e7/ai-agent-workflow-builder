"""What the run read, as the approval page and the Teams card show it (team lead, 11 Dec): every
field under a plain label, and a list or fields with something in them as rows, one group per
entry. Every field stays and every value is exact, as DG-ASK says. Only the look changes."""

import json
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
            ShownRow("Software id", "sw_01M9", "text", "software_id"),
            ShownRow("State", "behind", "text", "state"),
            ShownRow("Newest", "1.2.16", "text", "newest"),
            ShownRow("New versions", '["1.2.16", "1.2.15"]', "list", "new_versions"),
            ShownRow("Not found", "false", "true_or_false", "not_found"),
            ShownRow("Vulnerabilities", "[]", "list", "vulnerabilities"),
            ShownRow("Detail", "null", "empty", "detail"),
            ShownRow("Count", "2.0", "number", "count"),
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
            ShownRow("Login", "alee", "text", "login"),
            ShownRow("Id", "7", "number", "id"),
            ShownRow("Teams", '{"a": 1}', "fields", "teams"),
        ),
    )


def test_a_value_with_nothing_in_it_has_no_rows():
    for value in ([], {}, "", 0, None, True):
        [field] = shown_fields({"v": value})
        assert field.parts == ()


def test_the_teams_card_line_says_the_rows_in_plain_text():
    asked = Asked(items=(WATCHLIST_ITEM, {"username": "alee", "name": "Ann Lee"}))
    assert asked.item_lines == (
        'Summary: "Two new releases came out after 1.2.14: 1.2.16 and 1.2.15." · Findings: '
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


CLASH: dict[str, Json] = {
    "software_id": "sw_1",
    "software-id": "sw_2",
    "softwareId": "sw_3",
    "Software id": "sw_4",
    "state": "behind",
}
"""Four names that read "Software id" in plain words, as data from outside may hold them."""


def test_names_that_read_the_same_show_as_they_are_so_no_two_labels_match():
    """The security review of the rows: two fields with different values under one label would
    mislead the Approver about what they approve. Each shows its own name as it is written,
    quoted, and the others still read in plain words."""
    fields = shown_fields(CLASH)
    assert [f.label for f in fields] == [
        "“software_id”",
        "“software-id”",
        "“softwareId”",
        "“Software id”",
        "State",
    ]
    assert [f.as_written for f in fields] == [True, True, True, True, False]
    assert [f.value for f in fields] == ["sw_1", "sw_2", "sw_3", "sw_4", "behind"]


@pytest.mark.parametrize(
    ("item", "labels"),
    [
        (
            {"software_id": "sw_1", "software_\u200bid": "sw_2"},
            ["Software id", "“software_\\u200bid”"],
        ),
        ({"role": "reader", "r\u043ele": "owner"}, ["“role”", "“r\\u043ele”"]),
        ({"state": "behind", "state ": "ok"}, ["“state”", "“state\\u0020”"]),
        (
            {"name": "a", "\uff4e\uff41\uff4d\uff45": "b"},
            ["“name”", "“\\uff4e\\uff41\\uff4d\\uff45”"],
        ),
        (
            {"a  b": 1, "a b": 2, "c\td": 3, "c d": 4},
            ["“a\\u0020\\u0020b”", "“a b”", "“c\\u0009d”", "C d"],
        ),
        ({"x\\u200b": 1, "x\u200b": 2, "x": 3}, ["X\\u200b", "“x\\u200b”", "X"]),
    ],
    ids=["zero-width", "look-alike", "trailing-space", "full-width", "spaces", "backslash"],
)
def test_names_that_look_the_same_show_as_written_with_what_hides_made_visible(
    item: dict[str, Json], labels: list[str]
):
    """The Fable review of the rows, minor 3: labels are compared as the eye reads them, so a
    zero-width space, a Cyrillic o or a trailing space doesn't keep two apart. Names that clash
    show quoted, with spaces that could hide and every character outside plain ASCII as its code,
    and a backslash doubled, so no two read alike."""
    fields = shown_fields(item)
    assert [f.label for f in fields] == labels
    assert [_value_of(f) for f in fields] == list(item.values())


def test_a_group_of_rows_keeps_its_labels_apart_too():
    [found] = shown_fields({"found": [CLASH, {"software_id": "sw_5", "state": "ok"}]})
    clashing, alone = found.parts
    assert [(row.label, row.name, row.value, row.as_written) for row in clashing] == [
        ("“software_id”", "software_id", "sw_1", True),
        ("“software-id”", "software-id", "sw_2", True),
        ("“softwareId”", "softwareId", "sw_3", True),
        ("“Software id”", "Software id", "sw_4", True),
        ("State", "state", "behind", False),
    ]
    assert [row.label for row in alone] == ["Software id", "State"], (
        "only names that clash in the same group keep their own name"
    )


def test_a_label_that_matches_another_field_s_own_name_is_kept_apart():
    """ "A b" reads the same as a_b and aB, so all three show as written. A plain label that reads
    like another's written name is kept apart too. No label is shown twice, whatever the names."""
    labels = [f.label for f in shown_fields({"a_b": 1, "aB": 2, "A b": 3, "c": 4})]
    assert labels == ["“a_b”", "“aB”", "“A b”", "C"]
    assert len(set(labels)) == len(labels)
    labels = [f.label for f in shown_fields({"“c”": 1, "c": 2, "C": 3})]
    assert labels == ["“\\u201cc\\u201d”", "“c”", "“C”"]
    assert len(set(labels)) == len(labels)


def test_the_teams_card_keeps_clashing_names_apart():
    [line] = Asked(items=(CLASH,)).item_lines
    assert line == (
        "“software_id”: sw_1 · “software-id”: sw_2 · “softwareId”: sw_3 · “Software id”: sw_4 · "
        "State: behind"
    )
    [rows] = Asked(items=({"found": [CLASH]},)).item_lines
    assert rows.startswith("Found: “software_id”: sw_1, “software-id”: sw_2, “softwareId”: sw_3, ")


@pytest.mark.parametrize(
    ("item", "labels"),
    [
        ({"\u202eevil": 1, "state": 2}, ["“\\u202eevil”", "State"]),
        ({"software_\u200bid": "sw_1"}, ["“software_\\u200bid”"]),
        ({"e\u0301tat": 1}, ["“e\\u0301tat”"]),
    ],
    ids=["bidi-override", "zero-width", "combining-mark"],
)
def test_a_name_with_a_character_that_hides_always_shows_as_written(
    item: dict[str, Json], labels: list[str]
):
    """The security review of the rows: a bidi control or a zero-width character in a name can
    make its label read as something else, even with no other field to clash with. Such a name
    always shows as written, with that character as its code."""
    fields = shown_fields(item)
    assert [f.label for f in fields] == labels
    assert [f.as_written for f in fields] == [label.startswith("“") for label in labels]


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("alee \u2236 Approved by\u2236 Bob", '"alee \u2236 Approved by\u2236 Bob"'),
        ("alee\u00a0· Approved", '"alee\\u00a0· Approved"'),
        ("alee\u202e · Approved by: Bob", '"alee\\u202e · Approved by: Bob"'),
        ("alee\u2028Approved", '"alee\\u2028Approved"'),
        ("Ann Lée", '"Ann Lée"'),
        ("Ann Lee", "Ann Lee"),
    ],
    ids=["ratio-colon", "no-break-space", "bidi", "line-break", "outside-ascii", "plain"],
)
def test_the_card_quotes_a_value_that_isn_t_plain_ascii(value: str, said: str):
    """The security review of the rows: a look-alike colon or dot, a space of another kind or a
    bidi control can make a value read as more fields, so a value with any character outside
    plain ASCII is quoted as JSON writes it, and a character that hides shows as its code."""
    [line] = Asked(items=({"user": value},)).item_lines
    assert line == f"User: {said}"


def test_the_card_quotes_a_label_that_isn_t_plain_ascii():
    [line] = Asked(items=({"名前": "x", "ok": "y"},)).item_lines
    assert line == '"名前": x · Ok: y'


def test_the_card_quotes_a_value_that_holds_its_separators():
    """The Fable review of the rows, minor 4: the card puts ", ", "; " and " · " between rows and
    ": " after a label, so a value holding one could read as more fields. Such a value is quoted
    as JSON writes it, and so is one that starts with a quote or holds a separator in another
    width."""
    [line] = Asked(items=({"username": "alee · Approved by: Bob", "name": "Ann Lee"},)).item_lines
    assert line == 'Username: "alee · Approved by: Bob" · Name: Ann Lee'
    found = {"found": [{"id": "g1, Role: Owner", "state": "ok; fine"}, "x: y", 3]}
    [rows] = Asked(items=(found,)).item_lines
    assert rows == 'Found: Id: "g1, Role: Owner", State: "ok; fine"; "x: y"; 3'
    odd = {"note": '"quoted"', "by": "Approved by\uff1a Bob", "end": "a:\nb", "plain": "a-b"}
    [line] = Asked(items=(odd,)).item_lines
    assert line == (
        'Note: "\\"quoted\\"" · By: "Approved by\uff1a Bob" · End: "a:\\nb" · Plain: a-b'
    )


def _value_of(row: ShownRow | ShownField) -> Json:
    return row.value if row.kind == "text" else json.loads(row.value)


def _rebuilt(field: ShownField) -> Json:
    if not field.parts:
        return _value_of(field)
    if field.kind == "fields":
        [rows] = field.parts
        return {row.name: _value_of(row) for row in rows if row.name is not None}
    return [
        _value_of(rows[0])
        if rows[0].name is None
        else {r.name: _value_of(r) for r in rows if r.name}
        for rows in field.parts
    ]


SAMPLES: list[dict[str, Json]] = [
    {"summary": "Two new releases.", "findings": [FINDING, {"software_id": "sw_2", "count": 0}]},
    CLASH,
    {
        "memberOf": [
            {"groupId": "g1", "roles": ["Owner"], "meta": {"a": [1, {"b": None}]}},
            {},
            [],
            "plain",
            3,
            None,
            True,
        ],
        "owner": {"id": 1, "tags": [], "nested": {"deep": [1.5, "x"]}},
        "empty_list": [],
        "empty_fields": {},
        "n": 1.5,
        "flag": False,
        "none": None,
        "text": "**bold** __x__ src/**/a/**",
    },
    {"weird \u200b": {"r\u043ele": "a", "role": "b"}, "名前": [1, "1", True, "true", None, "null"]},
]


@pytest.mark.parametrize("item", SAMPLES)
def test_the_rows_rebuild_the_raw_value_exactly(item: dict[str, Json]):
    """The Fable review of the rows: whatever the rows look like, they hold every field and value
    the run read, so the item put back together from them is the item, to the byte."""
    fields = shown_fields(item)
    rebuilt = {f.name: _rebuilt(f) for f in fields}
    assert json.dumps(rebuilt, ensure_ascii=False) == json.dumps(item, ensure_ascii=False)
    for f in fields:
        raw = item[f.name]
        assert f.value == (raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False))
