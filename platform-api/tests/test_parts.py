"""CI runs the suite in parts, one job each. Every test file lands in exactly one part, the same one
in every job, and the parts take about as long as each other."""

import pytest

from tests.parts import assign, parse_part

FILES = [f"tests/test_{n}.py" for n in "abcdefgh"]
DURATIONS = {"tests/test_a.py": 90.0, "tests/test_b.py": 60.0, "tests/test_c.py": 30.0}


def test_every_file_lands_in_exactly_one_part() -> None:
    parts = assign(FILES, DURATIONS, 3)

    assert len(parts) == 3
    assert sorted(f for part in parts for f in part) == sorted(FILES)


def test_a_file_with_no_recorded_time_still_lands_in_a_part() -> None:
    new = "tests/test_written_today.py"

    assert any(new in part for part in assign([*FILES, new], DURATIONS, 4))


def test_every_job_works_out_the_same_parts_whatever_order_it_collects_in() -> None:
    assert assign(FILES, DURATIONS, 3) == assign(list(reversed(FILES)), DURATIONS, 3)


def test_the_parts_take_about_as_long_as_each_other() -> None:
    durations = {f"tests/test_{n}.py": float(n) for n in range(1, 41)}
    loads = [sum(durations[f] for f in part) for part in assign(list(durations), durations, 4)]

    assert max(loads) - min(loads) <= 2


@pytest.mark.parametrize("given", ["0/4", "5/4", "2", "two/4", "1/0", ""])
def test_a_part_outside_its_count_is_refused(given: str) -> None:
    with pytest.raises(ValueError, match="PLATFORM_TEST_PART"):
        parse_part(given)


def test_a_part_reads_as_its_number_and_count() -> None:
    assert parse_part("2/4") == (2, 4)
