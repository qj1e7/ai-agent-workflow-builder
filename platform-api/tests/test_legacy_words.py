"""ADR 0066 changed the words the platform writes. What it saved before is still read as it was
written: a note's maker line, a use case's instruction and a draft check's reason."""

from platform_api.builder.layout import (
    BUILT_BY_HAND,
    BUILT_IN_SANDBOX,
    NoteLine,
    made_words,
    with_note_line,
    without_note_line,
)
from platform_api.legacy_words import (
    BUILT_BY_A_PERSON_BEFORE,
    BUILT_BY_HAND_BEFORE,
    BUILT_IN_N8N_BEFORE,
)


def note(maker_line: str) -> dict[str, object]:
    return {
        "nodes": [
            {
                "type": "n8n-nodes-base.stickyNote",
                "parameters": {"content": f"## Digest\n{maker_line}\nOurs."},
            }
        ]
    }


def test_a_use_case_saved_with_the_old_words_is_still_read_as_built_by_a_person() -> None:
    assert made_words(BUILT_IN_N8N_BEFORE) == BUILT_BY_HAND
    assert made_words(BUILT_IN_SANDBOX) == BUILT_BY_HAND
    assert made_words("Check the releases.") is None


def test_a_note_saved_with_either_old_maker_line_is_still_the_platform_s_line() -> None:
    for old in (BUILT_BY_HAND_BEFORE, BUILT_BY_A_PERSON_BEFORE):
        [node] = note(old)["nodes"]  # type: ignore[index]
        assert without_note_line(node["parameters"]) == {"content": "## Digest\nOurs."}
        [changed] = with_note_line(note(old), NoteLine(None, "Carol Lim"))["nodes"]  # type: ignore[arg-type]
        assert changed["parameters"]["content"] == (  # type: ignore[index]
            f"## Digest\n{BUILT_BY_HAND} Changed by Carol Lim in n8n.\nOurs."
        )
