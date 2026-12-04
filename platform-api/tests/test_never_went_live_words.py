"""Walk 8, W10e: the words of a deploy or fix that did not go live are true whether the workflow
is Off or On, so none says "stays off" and each says what happened to the workflow."""

import pytest

from platform_api.builder import deploys, fixes, planner_deploys, redeploys
from platform_api.orchestration.deploy_approvals import ended_words

STAYS = "The workflow stays as it was."

WORDS = {
    "deploys.TEST_FAILED": (
        deploys.TEST_FAILED,
        f"The test run didn’t pass, so it never went live. {STAYS}",
    ),
    "deploys.TEST_DIDNT_START": (
        deploys.TEST_DIDNT_START,
        f"The test run didn’t start, so it never went live. {STAYS}",
    ),
    "deploys.NOT_SAFE_NOW": (
        deploys.NOT_SAFE_NOW,
        f"It no longer passes the safety check, so it never went live. {STAYS}",
    ),
    "deploys.NOT_THE_MOVED_VERSION": (
        deploys.NOT_THE_MOVED_VERSION,
        f"Another version was saved after it moved into n8n, so it never went live. {STAYS} "
        "Press Deploy to live again.",
    ),
    "deploys.NO_LONGER_AN_OPERATOR": (
        deploys.NO_LONGER_AN_OPERATOR,
        "The person who pressed Deploy to live is no longer an Operator, so it never went live. "
        f"{STAYS} An Operator can press Deploy to live again.",
    ),
    "deploys.PRESSED_BEFORE_THE_UPGRADE": (
        deploys.PRESSED_BEFORE_THE_UPGRADE,
        "It was pressed before an upgrade changed how Jira is recorded, so it never went live. "
        f"{STAYS} Press Deploy to live again.",
    ),
    "redeploys.CHANGED": (
        redeploys.CHANGED,
        "Its version in use changed since Deploy to live again was pressed, so this deploy never "
        f"went live. {STAYS}",
    ),
    "planner_deploys.CHANGED": (
        planner_deploys.CHANGED,
        f"It changed since Deploy to live was pressed, so it never went live. {STAYS}",
    ),
    "planner_deploys.CHANGED_IN_N8N": (
        planner_deploys.CHANGED_IN_N8N,
        "It was changed in n8n since it was laid out, so it never went live. "
        f"{STAYS} Delete it and set it up again.",
    ),
    "fixes.DECLINED": (
        fixes.DECLINED,
        f"An Approver said no, so the fix never went live. {STAYS}",
    ),
    "fixes.EXPIRED": (
        fixes.EXPIRED,
        f"Nobody approved it in time, so the fix never went live. {STAYS}",
    ),
}


@pytest.mark.parametrize("name", WORDS)
def test_each_says_it_never_went_live_and_nothing_about_being_off(name: str) -> None:
    said, want = WORDS[name]
    assert said == want
    assert "stays off" not in said


def test_the_ended_words_of_a_deploy_say_it_once() -> None:
    assert ended_words(None) == "Nothing went live."
    assert ended_words(deploys.TEST_FAILED) == deploys.TEST_FAILED
    assert ended_words("n8n didn’t take it.") == "n8n didn’t take it. Nothing went live."
