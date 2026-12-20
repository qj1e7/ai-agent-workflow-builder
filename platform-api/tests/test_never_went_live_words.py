"""Walk 8, W10e: the words of a deploy or fix that did not go live are true whether the workflow
is Off or On, so none says "stays off" and each says what happened to the workflow."""

from typing import cast

import pytest

from platform_api.builder import deploys, fixes, planner_deploys, redeploys
from platform_api.builder.deploys import Stop
from platform_api.builder.service import (
    Builder,
    NoModelToRun,
    NoStart,
    NothingToCheck,
    UseCasePaused,
)
from platform_api.orchestration.deploy_approvals import ended_words
from platform_api.orchestration.service import Orchestrator
from platform_api.wiring import BuilderTrials
from tests.support import ALICE

STAYS = "The workflow stays as it was."

WORDS = {
    "deploys.TEST_FAILED": (
        deploys.TEST_FAILED,
        f"The check stopped, so it never went live. {STAYS}",
    ),
    "deploys.TEST_DIDNT_START": (
        deploys.TEST_DIDNT_START,
        f"The check didn’t start, so it never went live. {STAYS}",
    ),
    "deploys.TEST_NEEDS_A_MODEL": (
        deploys.TEST_NEEDS_A_MODEL,
        "The check needs an AI model, and none is connected, so it never went live. "
        f"{STAYS} Connect one in Settings, then press Deploy to live again.",
    ),
    "deploys.TEST_NOTHING_TO_CHECK": (
        deploys.TEST_NOTHING_TO_CHECK,
        "The watchlist is empty, so the check had nothing to do and it never went live. "
        f"{STAYS} Add software, then press Deploy to live again.",
    ),
    "deploys.TEST_NO_START": (
        deploys.TEST_NO_START,
        "It has no Start from the Portal block, so the check couldn’t start and it never went "
        f"live. {STAYS} Add the block, then press Deploy to live again.",
    ),
    "deploys.NOT_SAFE_NOW": (
        deploys.NOT_SAFE_NOW,
        f"It no longer passes the safety check, so it never went live. {STAYS}",
    ),
    "deploys.NOT_THE_MOVED_VERSION": (
        deploys.NOT_THE_MOVED_VERSION,
        f"A newer version was saved meanwhile, so it never went live. {STAYS} "
        "Press Deploy to live again.",
    ),
    "deploys.NO_LONGER_AN_OPERATOR": (
        deploys.NO_LONGER_AN_OPERATOR,
        "The person who pressed Deploy to live is no longer an Operator, so it never went live. "
        f"{STAYS} An Operator can press Deploy to live again.",
    ),
    "deploys.PRESSED_BEFORE_THE_UPGRADE": (
        deploys.PRESSED_BEFORE_THE_UPGRADE,
        "It was pressed before an upgrade, so it never went live. "
        f"{STAYS} Press Deploy to live again.",
    ),
    "redeploys.CHANGED": (
        redeploys.CHANGED,
        f"The live version changed after the press, so this deploy never went live. {STAYS}",
    ),
    "planner_deploys.CHANGED": (
        planner_deploys.CHANGED,
        "It changed since Deploy to live was pressed, so it never went live.",
    ),
    "planner_deploys.CHANGED_IN_N8N": (
        planner_deploys.CHANGED_IN_N8N,
        "It was changed in n8n since it was laid out, so it never went live. "
        "Delete it and set it up again.",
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


@pytest.mark.anyio
async def test_a_test_run_with_no_model_says_so_and_what_to_do() -> None:
    """Deploy to live's test run of an agent workflow needs an AI model (I17). With none, the deploy
    says so and how to go on, never only that the test run didn't start."""

    class NoModel:
        async def start_run(self, *_: object, **__: object) -> NoModelToRun:
            return NoModelToRun()

    trials = BuilderTrials(cast(Builder, NoModel()), cast(Orchestrator, None))
    stopped = await trials.start("uc_1", ALICE, "key")
    assert stopped == Stop(deploys.TEST_NEEDS_A_MODEL)


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (NothingToCheck(), deploys.TEST_NOTHING_TO_CHECK),
        (NoStart(), deploys.TEST_NO_START),
        (UseCasePaused(), deploys.TEST_DIDNT_START),
    ],
    ids=["empty watchlist", "no start block", "anything else"],
)
@pytest.mark.anyio
async def test_a_test_run_that_cant_start_says_why_when_the_platform_knows(
    answer: object, words: str
) -> None:
    """An Approver's yes on a Software watchlist with nothing on it went nowhere, and the deploy
    said only that the check didn't start. Where the reason has a next step, the deploy names it,
    as Check now does. Any other stop keeps the general words."""

    class Refuses:
        async def start_run(self, *_: object, **__: object) -> object:
            return answer

    trials = BuilderTrials(cast(Builder, Refuses()), cast(Orchestrator, None))
    stopped = await trials.start("uc_1", ALICE, "key")
    assert stopped == Stop(words)
