"""A drafted workflow's one-time check is a Needs you row for the Approvers who can say yes, and
the chat counts it as Home does (ADR 0053, item 3)."""

from datetime import UTC, datetime

import pytest

from platform_api.builder.drafted_workflows import CHANGED
from platform_api.builder.home import DeployApprovalItem, RepositoryMovedItem, UnansweredItem
from platform_api.builder.models import RepositoryMoveView
from platform_api.builder.planner_facts import needs_you_fact
from platform_api.contracts.home_stories import DAY_ONE, LIVE_CHECK_STOPPED
from platform_api.shared import ApprovalId

CHECK = DeployApprovalItem(
    approval_id="apr_01JDRAFTRELEASE",
    drafted_id="dw_01JDRAFTRELEASE",
    name="Release check",
    kind="draft",
    sent_by_name="Carol",
    sent_at=datetime(2026, 11, 17, 1, 3, tzinfo=UTC),
    expires_at=None,
    link="/deploy-approvals/apr_01JDRAFTRELEASE",
)

UNANSWERED = UnansweredItem(
    approval_id=ApprovalId("apr_01JDRAFTRELEASE"),
    kind="draft",
    name="Release check",
    use_case_id="uc_01JDRAFTRELEASE",
    ended_at=datetime(2026, 11, 19, 1, 3, tzinfo=UTC),
)

MOVED = RepositoryMovedItem(
    use_case_id="uc_01JMOVED",
    use_case_name="React release check",
    lines=["facebook/react moved to react/react."],
    moves=[RepositoryMoveView(repository="facebook/react", moved_to="react/react")],
    renaming=None,
)

[LIVE_CHECK] = LIVE_CHECK_STOPPED.live_checks


def test_the_chat_counts_a_one_time_check_as_home_does():
    quiet = needs_you_fact(DAY_ONE)
    fact = needs_you_fact(DAY_ONE.model_copy(update={"deploy_approvals": [CHECK]}))
    assert fact.setups == 1
    assert fact.total == quiet.total + 1
    parts = fact.model_dump(exclude={"total"})
    assert sum(parts.values()) == fact.total, f"every part of the total is named: {parts}"


def test_a_version_changed_after_the_check_names_the_button_beside_it():
    assert CHANGED == (
        "It changed since Deploy to live was pressed, so nothing went live. Press Deploy to live "
        "again."
    )


@pytest.mark.parametrize(
    ("part", "row"),
    [("unanswered", UNANSWERED), ("repositories_moved", MOVED), ("live_checks", LIVE_CHECK)],
)
def test_the_chat_names_and_counts_each_of_home_s_other_rows(part: str, row: object):
    quiet = needs_you_fact(DAY_ONE)
    fact = needs_you_fact(DAY_ONE.model_copy(update={part: [row]}))
    parts = fact.model_dump(exclude={"total"})
    assert parts[part] == 1
    assert fact.total == quiet.total + 1
    assert sum(parts.values()) == fact.total, f"every part of the total is named: {parts}"


def test_a_count_of_none_is_left_out_so_an_older_agent_runtime_takes_the_facts():
    sent = needs_you_fact(DAY_ONE).model_dump(mode="json")
    assert {"unanswered", "repositories_moved", "live_checks"}.isdisjoint(sent)
