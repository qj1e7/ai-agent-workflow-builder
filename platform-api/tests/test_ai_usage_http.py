from datetime import UTC, datetime

import pytest
from fastapi import FastAPI

from platform_api.builder.workflows_by_run import WorkflowsByRun
from platform_api.monitoring import AiUsage, LangfuseCalls, RanWorkflow
from platform_api.settings import settings_from_env
from platform_api.shared import RunId, UseCaseId
from platform_api.wiring import ai_calls_for
from tests.declared import ALICE, BOB, CAROL, app_with, declared_status
from tests.fake_langfuse import PUBLIC_KEY, SECRET_KEY, FakeLangfuse
from tests.support import LOCAL_ENV, MovingClock, TestClient
from tests.test_ai_usage import NOW, RUNS, SINGAPORE, NothingSaved, chat, judged, step
from tests.test_builder_lifecycle import Lab, agent_workflow, lab, start_run

__all__ = ["lab"]

PATH = "/api/v1/settings/ai-usage"


def app_for(langfuse: LangfuseCalls | None) -> FastAPI:
    app = app_with()
    app.state.ai_usage = AiUsage(langfuse, NothingSaved(), RUNS, SINGAPORE, MovingClock(NOW))
    return app


def test_an_admin_reads_a_month_of_calls_tokens_and_cost():
    december = datetime(2026, 12, 4, 4, tzinfo=UTC)
    langfuse = FakeLangfuse(
        [
            step(december, "run_1", cost="0.0213"),
            step(december, "run_9", model="a-model-with-no-price", cost="0"),
            chat(december, cost="0.4"),
            judged(december, model="claude-opus-5-5", cost="0.2"),
        ]
    )
    app = app_for(langfuse.reader())
    response = TestClient(app).get(PATH, params={"month": "2026-12"}, headers=ALICE)
    assert response.status_code == 200
    declared_status(app, "GET", PATH, response)
    assert response.json() == {
        "state": "counted",
        "month": "2026-12",
        "so_far": True,
        "months": ["2026-12"],
        "workflows": [
            {
                "use_case_id": "uc_releases",
                "name": "LangGraph release check",
                "deleted": False,
                "usage": {
                    "calls": 1,
                    "tokens_in": 1000,
                    "tokens_out": 100,
                    "cost_usd": 0.0213,
                    "calls_without_cost": 0,
                },
            },
            {
                "use_case_id": "uc_leavers",
                "name": "Leavers report",
                "deleted": True,
                "usage": {
                    "calls": 1,
                    "tokens_in": 1000,
                    "tokens_out": 100,
                    "cost_usd": None,
                    "calls_without_cost": 1,
                },
            },
        ],
        "planner_chat": {
            "calls": 1,
            "tokens_in": 1000,
            "tokens_out": 100,
            "cost_usd": 0.4,
            "calls_without_cost": 0,
        },
        "judge": {
            "calls": 1,
            "tokens_in": 1000,
            "tokens_out": 100,
            "cost_usd": 0.2,
            "calls_without_cost": 0,
        },
        "untied": None,
        "total": {
            "calls": 4,
            "tokens_in": 4000,
            "tokens_out": 400,
            "cost_usd": 0.6213,
            "calls_without_cost": 1,
        },
        "models_without_price": ["a-model-with-no-price"],
        "failed_without_cost": 0,
        "no_calls_before": "2026-12-04",
    }


def test_someone_who_is_no_admin_is_refused_and_langfuse_is_not_asked():
    langfuse = FakeLangfuse()
    app = app_for(langfuse.reader())
    response = TestClient(app).get(PATH, headers=CAROL)
    assert response.status_code == 403
    assert response.json() == {"detail": "Only an Admin can change Settings."}
    declared_status(app, "GET", PATH, response)
    assert langfuse.seen == []


def test_langfuse_off_and_langfuse_not_answering_are_answers_of_their_own():
    off = TestClient(app_for(None)).get(PATH, headers=BOB)
    assert (off.status_code, off.json()) == (200, {"state": "not_counted"})
    down = TestClient(app_for(FakeLangfuse(status=502).reader())).get(PATH, headers=BOB)
    assert (down.status_code, down.json()) == (200, {"state": "not_read"})


def test_the_answer_holds_no_key():
    response = TestClient(app_for(FakeLangfuse(status=401).reader())).get(PATH, headers=ALICE)
    assert PUBLIC_KEY not in response.text and SECRET_KEY not in response.text


def test_the_three_langfuse_settings_turn_it_on():
    on = {
        "LANGFUSE_BASE_URL": "http://langfuse-web:3000",
        "LANGFUSE_PUBLIC_KEY": PUBLIC_KEY,
        "LANGFUSE_SECRET_KEY": SECRET_KEY,
    }
    assert ai_calls_for(settings_from_env(LOCAL_ENV)) is None
    assert ai_calls_for(settings_from_env({**LOCAL_ENV, **on})) is not None


@pytest.mark.parametrize(
    "month",
    ["2026-13", "2026-00", "december", "2026-12-01", "0000-01", "2025-11", "2027-01", "2099-12"],
)
def test_a_month_that_is_none_or_that_no_one_can_pick_is_refused(month: str):
    langfuse = FakeLangfuse()
    app = app_for(langfuse.reader())
    response = TestClient(app).get(PATH, params={"month": month}, headers=ALICE)
    assert response.status_code == 422
    declared_status(app, "GET", PATH, response)
    assert langfuse.seen == []


@pytest.mark.anyio
async def test_a_run_is_tied_to_its_workflow_by_the_name_it_has_now_and_a_deleted_one_stays(
    lab: Lab,
):
    kept = await agent_workflow(lab, "Watch LangGraph")
    gone = await agent_workflow(lab, "Watch Redis")
    kept_run, gone_run = await start_run(lab, kept), await start_run(lab, gone)
    assert (await lab.move("alice", "delete", gone)).status_code == 200
    async with lab.h.db.connection("builder") as conn:
        await conn.execute(
            "UPDATE builder.use_case_versions SET name = %s WHERE use_case_id = %s",
            ("LangGraph releases", kept),
        )

    workflows = await WorkflowsByRun(lab.h.db, lab.h.orchestrator).workflows_of(
        {kept_run, gone_run, RunId("run_from_elsewhere")}
    )

    assert workflows == {
        kept_run: RanWorkflow(UseCaseId(kept), "LangGraph releases", deleted=False),
        gone_run: RanWorkflow(UseCaseId(gone), "Watch Redis", deleted=True),
    }
