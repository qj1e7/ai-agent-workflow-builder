"""After a draft's deploy moved it into the platform's n8n and its test run failed, an Operator may
test-run it again (ADR 0061, amended 6 Dec 2026, which replaces W16c's refusal). Each press keeps
one record bound to its run. While a deploy tests the draft, only that deploy's own test run
starts, and an Operator's press says why not."""

from datetime import timedelta
from typing import Any

import pytest

from platform_api.builder import versions
from platform_api.builder.deploys import TEST_FAILED
from platform_api.builder.draft_tests import CHOICE_CHANGED, DEPLOY_TESTING, TEST_GOING, no_longer
from platform_api.orchestration import RunStarted
from platform_api.shared import Principal, Role, UseCaseId, UserId
from tests.support import BOB, ask_by_risk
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


async def test_a_draft_whose_deploy_test_failed_starts_a_test_run_bound_to_its_record(
    n8n_lab: N8nLab,
):
    use_case_id = await deploy_whose_test_fails(n8n_lab)
    deploy = await n8n_lab.row(
        "SELECT deploy_id, state, words FROM builder.deploys WHERE use_case_id = %s", use_case_id
    )
    view = (await n8n_lab.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert deploy is not None and (deploy["state"], deploy["words"]) == ("test_failed", TEST_FAILED)
    assert (view["state"], view["test_run_refused"]) == ("draft", None)

    pressed = await n8n_lab.lab.call(
        "carol", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True}
    )

    assert pressed.status_code == 201, pressed.text
    [run] = await runs_of(n8n_lab, use_case_id)
    record = await n8n_lab.row(
        "SELECT deploy_id, run_id, pressed_by, ended_at FROM builder.draft_tests"
        " WHERE use_case_id = %s",
        use_case_id,
    )
    assert record == {
        "deploy_id": deploy["deploy_id"],
        "run_id": run["run_id"],
        "pressed_by": "carol",
        "ended_at": None,
    }
    again = (await n8n_lab.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")).json()
    assert again["test_run_refused"] == TEST_GOING, "the page offers no second press meanwhile"


async def test_one_nobody_had_to_approve_is_tried_again_only_while_ask_by_risk_stays(
    n8n_lab: N8nLab,
):
    """ADR 0070: it went with nobody asked as it only reads and reports. Any other choice since
    means an Admin wanted another look, even if it is Ask by risk again."""
    use_case_id = await deploy_whose_test_fails(n8n_lab)
    control = n8n_lab.planner.control
    await control.always_ask(BOB)
    await ask_by_risk(control)
    async with n8n_lab.lab.h.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET approval = 'not_needed', choice = 'ask_by_risk',"
            " level = 'reads_and_reports', reasons = '[]', approval_off_by = NULL,"
            " approval_off_at = NULL, pressed_at = %s WHERE use_case_id = %s",
            (uow.now, use_case_id),
        )

    async def refused() -> str | None:
        shown = await n8n_lab.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")
        return shown.json()["test_run_refused"]

    assert await refused() is None
    n8n_lab.lab.h.advance(timedelta(minutes=5))
    await control.always_ask(BOB)
    assert await refused() == no_longer(CHOICE_CHANGED)
    await ask_by_risk(control)
    assert await refused() == no_longer(CHOICE_CHANGED)


async def test_the_deploy_s_own_test_run_starts_while_it_tests_the_version(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved(BODY)

    started = await n8n_lab.lab.builder.start_run(
        UseCaseId(use_case_id), CAROL, "deploy-test", test=True, by_deploy=True
    )

    assert isinstance(started, RunStarted), started


async def test_an_operator_s_test_run_waits_while_a_deploy_tests_the_draft(n8n_lab: N8nLab):
    use_case_id = await n8n_lab.moved(BODY)

    pressed = await n8n_lab.lab.call(
        "carol", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True}
    )
    view = (await n8n_lab.lab.call("carol", "GET", f"/api/v1/use-cases/{use_case_id}")).json()

    assert (pressed.status_code, pressed.json().get("detail")) == (409, DEPLOY_TESTING)
    assert view["test_run_refused"] == DEPLOY_TESTING, "the page says what the press would"
    assert await runs_of(n8n_lab, use_case_id) == []


async def test_a_draft_digested_again_by_a_release_may_still_be_test_run(
    n8n_lab: N8nLab, monkeypatch: pytest.MonkeyPatch
):
    """A release that reads n8n's defaults otherwise digests each stored version again
    (`digest_again`). Nobody changed the draft, so it is still the version its deploy tested."""
    with monkeypatch.context() as earlier_release:
        earlier_release.setattr(versions, "SETTING_FILLS", {})
        use_case_id = await deploy_whose_test_fails(n8n_lab)
    digest = "SELECT digest FROM builder.use_case_versions WHERE use_case_id = %s AND version = 1"
    before = await n8n_lab.row(digest, use_case_id)
    assert n8n_lab.lab.builder.sweep is not None
    await n8n_lab.lab.builder.sweep.sweep(use_case_id)
    assert await n8n_lab.row(digest, use_case_id) != before, "this release digests it otherwise"

    pressed = await n8n_lab.lab.call(
        "carol", "POST", f"/api/v1/use-cases/{use_case_id}/runs", {"test": True}
    )

    assert pressed.status_code == 201, pressed.text
