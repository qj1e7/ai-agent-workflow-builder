"""ADR 0055, amended 6 Dec 2026: what counts as no write. A version is graded strictly when it has
an Ask an Approver step and a known write step. Each test here is one the amendment's list
names, by its number."""

import pytest

from tests.invariants.known_writes_snapshot import answers, load

SNAPSHOT = load()


@pytest.mark.parametrize(
    ("document", "before"),
    SNAPSHOT,
    ids=[f"{n:03}-{document.get('name', '')}" for n, (document, _) in enumerate(SNAPSHOT)],
)
def test_4_only_the_grader_changes(document: dict[str, object], before: dict[str, object]):
    """The deploy record's writes, the steps each Ask guards, the test run's pins and the workflow
    report give the answers they gave before the amendment, for every document the checker's and
    the grader's tests read. The report may gain the amendment's own risk note, and nothing
    else."""
    assert answers(document) == before
