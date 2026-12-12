"""A fix's check words follow its result, so a failed check never reads as passed (walk 9, m5)."""

import pytest

from platform_api.builder.fixes import CHECK_WORDS, fix_check_words


@pytest.mark.parametrize(
    ("check", "words"),
    [
        ("inside_the_failed_part", "The change reaches past the blocks where the run stopped."),
        (
            "every_scenario_passed",
            "Practice didn’t show that every case passed and that a case ran the blocks where "
            "the run stopped.",
        ),
        ("safety_check", "It fails the safety check."),
        ("settings_unchanged", "A setting a person filled changed."),
        ("approvers_kept", "An Ask an Approver step was removed or asks fewer Approvers."),
    ],
)
def test_a_failed_check_says_it_failed(check: str, words: str) -> None:
    assert fix_check_words(check, passed=False) == words


@pytest.mark.parametrize("check", sorted(CHECK_WORDS))
def test_a_passed_check_keeps_its_words(check: str) -> None:
    assert fix_check_words(check, passed=True) == CHECK_WORDS[check]
