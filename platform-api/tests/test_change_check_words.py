"""A change's check says what happened: the badge and the words come from the same fact (walk 9, m5)."""

import pytest

from platform_api.builder.changes import check_words


@pytest.mark.parametrize(
    ("check", "passed", "words"),
    [
        ("every_scenario_passed", True, "Every scenario passed on practice systems."),
        ("every_scenario_passed", False, "Not every scenario passed on practice systems."),
        ("safety_check", True, "It passes the safety check."),
        ("safety_check", False, "It does not pass the safety check."),
    ],
)
def test_the_words_follow_the_result(check: str, passed: bool, words: str) -> None:
    assert check_words(check, passed) == words
