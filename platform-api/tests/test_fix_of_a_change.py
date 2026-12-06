"""Fix it for me on a change whose test run failed (ADR 0055, amended 6 Dec 2026). A change's
Deploy to live tried its version beside the version in use, and that test run stopped. A fix
starts from the change's version, keeps the change's edits and changes only the failed part. It
goes live as any fix does, beside the version in use it was made from, with the change's people
among its parties. A new workflow's draft, a fix of a fix and a version that isn't live stay
refused, each in its own words."""

import pytest

from platform_api.builder.fixes import NOT_DEPLOYED, NOT_IN_THE_WORKFLOW
from platform_api.monitoring import RunFailedData
from platform_api.shared import OLD_VERSION_NOT_DEPLOYED, VERSION_NOT_DEPLOYED
from tests.test_fix_approval import RUN, FixLab, fix_lab

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]


@pytest.mark.parametrize("message", [VERSION_NOT_DEPLOYED, OLD_VERSION_NOT_DEPLOYED])
async def test_a_stop_because_the_version_isn_t_live_says_so(fix_lab: FixLab, message: str):
    """Test 8 (W16d, follow-up 8). The cause is which version ran, not a block, so the offer
    says so in the run page's own words, never the general refusal. The run's next step says
    what to do."""
    stop = RunFailedData.model_validate(
        {"stage": "pending", "reason": "SafetyDenied", "retryable": False, "message": message}
    )
    await fix_lab.set_up_and_stop(failed=stop)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_DEPLOYED, None)
    assert NOT_DEPLOYED == "This version isn’t live, so a fix can’t help."
    assert offer.why_not != NOT_IN_THE_WORKFLOW
    assert (await fix_lab.ask(status=409))["detail"] == NOT_DEPLOYED
    assert fix_lab.runtime.started == []
