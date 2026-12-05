"""A draft's only test run is the one Deploy to live runs (ADR 0061). Once a deploy moved it into
the platform's n8n and its test run failed, no deploy is testing its version, so the version check
would stop any other test run of it at its first call, as "This version failed the check." (W16c,
5 Dec). A Test run pressed then is refused before any run is made, in words that say what to do,
and the deploy's own test run still starts while it tests the version."""

from typing import Any

import pytest

from platform_api.builder.deploys import TEST_FAILED
from platform_api.builder.service import DEPLOY_TESTS_A_DRAFT
from platform_api.orchestration import RunStarted
from platform_api.shared import Principal, Role, UseCaseId, UserId
from tests.test_n8n_builder import BODY, N8nLab, lab, n8n_lab

pytestmark = pytest.mark.anyio

__all__ = ["lab", "n8n_lab"]

CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")


async def deploy_whose_test_fails(own: N8nLab) -> str:
    created = await own.create(BODY)
    assert created.status_code == 201, created.text
    use_case_id = created.json()["use_case_id"]
    await own.planner.approval_off()
    own.planner.runs.fails = True
    pressed = await own.planner.press(use_case_id)
    assert pressed.status_code == 200, pressed.text
    await own.planner.work()
    return use_case_id


async def runs_of(own: N8nLab, use_case_id: str) -> list[dict[str, Any]]:
    async with own.lab.h.db.connection("orchestration") as conn:
        rows = await (
            await conn.execute(
                "SELECT run_id FROM orchestration.runs WHERE spec ->> 'use_case_id' = %s",
                (use_case_id,),
            )
        ).fetchall()
    return [dict(row) for row in rows]


async def test_a_draft_whose_deploy_test_failed_starts_no_test_run_and_says_what_to_do(
    n8n_lab: N8nLab,
):
    use_case_id = await deploy_whose_test_fails(n8n_lab)
    deploy = await n8n_lab.row(
        "SELECT state, words FROM builder.deploys WHERE use_case_id = %s", use_case_id
    )
    view = (await n8n_lab.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert (deploy, view["state"]) == ({"state": "test_failed", "words": TEST_FAILED}, "draft")

    pressed = await n8n_lab.lab.call(
        "carol", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True}
    )

    assert (pressed.status_code, pressed.json().get("detail")) == (409, DEPLOY_TESTS_A_DRAFT)
    assert await runs_of(n8n_lab, use_case_id) == [], "no run is made for the version check to stop"


async def test_the_deploy_s_own_test_run_starts_while_it_tests_the_version(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved(BODY)

    started = await n8n_lab.lab.builder.start_run(
        UseCaseId(use_case_id), CAROL, "deploy-test", test=True
    )

    assert isinstance(started, RunStarted), started
