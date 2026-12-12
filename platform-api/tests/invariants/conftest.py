"""The five safety properties that hold after every unit of the deploy gate build
(docs/design/chat-first/DEPLOY-GATE-PLAN.md, "Hold the safety properties after every unit"):

- P1. Only a deployed version runs live (test_only_deployed_runs.py), and nothing on the
  approval request of a deploy that ended puts it live (test_no_ended_deploy_goes_live.py).
- P2. No real key is in the sandbox (test_no_real_keys_in_sandbox.py).
- P3. Every action is logged with who did it (test_actions_logged.py).
- P4. An Approver never approves their own deploy while the switch is on (test_no_self_approval.py),
  nor a scheduled run of a workflow whose time they set or moved
  (test_no_self_approval_of_a_moved_time.py).
- P5. A test run writes nothing and posts nothing (test_test_run_writes_nothing.py).

ADR 0055's amendment of 6 Dec 2026, what counts as no write, has its own invariant tests:
test_known_writes.py for the rule and test_known_writes_live.py end to end.

Each test states today's form of its rule. A unit that changes the form changes the test in the
same pull request, and no unit ends with this suite red. A part of a rule that holds only once a
later unit lands is written as that unit will make it hold and marked with `until`, which expects
it to fail today and fails the suite the day it passes, so that unit must take the mark off."""

import pytest


def until(unit: str, change: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(
        strict=True, raises=AssertionError, reason=f"Holds once {unit} lands: {change}"
    )
