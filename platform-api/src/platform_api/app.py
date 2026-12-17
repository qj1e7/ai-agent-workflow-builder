import logging
import os
import sys
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field

from platform_api import auth, wiring
from platform_api.body_guard import RefuseDeepJson, refuse_invalid_request
from platform_api.builder import (
    change_refine_http,
    changes_http,
    drafted_workflows_http,
    drafts_http,
    fix_http,
    fixes_http,
    lifecycle_http,
    n8n_http,
    planner_http,
    refine_http,
    team_defaults_http,
    team_requests_http,
    watchlist_http,
    what_changed_http,
)
from platform_api.builder import http as builder_http
from platform_api.builder.answer_limit import AnswerLimit
from platform_api.db import Database
from platform_api.dev_live_check import dev_router as live_check_dev_router
from platform_api.monitoring import Copier
from platform_api.monitoring import http as monitoring_http
from platform_api.n8n_door import OnlyN8nRoutes, door_for
from platform_api.nul_guard import RefuseNul
from platform_api.orchestration import (
    confluence_reads_http,
    decision_records_http,
    decisions_http,
    github_reads_http,
    jira_reads_http,
    n8n_calls_http,
    people_http,
    self_test,
    settings_http,
    sign_in_http,
    systems_http,
    teams_http,
)
from platform_api.orchestration import http as orchestration_http
from platform_api.orchestration.n8n_credentials import key_test_line
from platform_api.practice_jira import dev_router as practice_jira_dev_router
from platform_api.practice_jira import router as practice_jira_router
from platform_api.security_headers import SecurityHeaders
from platform_api.settings import Settings, sandbox_editor_off_warning, settings_from_env
from platform_api.wire import WireModel


class Health(WireModel):
    status: Literal["ok"] = "ok"


class ReadinessCheck(WireModel):
    name: str
    ok: bool
    detail: str
    counts_for_ready: bool = Field(
        default=True,
        description="False for a check that only warns. Ready does not wait for it, so a probe "
        "never takes the platform out of traffic over it.",
    )


class Readiness(WireModel):
    ready: bool
    checks: list[ReadinessCheck]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings: Settings = app.state.settings
    services = await wiring.build(settings)
    wiring.install(app, services)
    runner = wiring.Runner(services)
    runner.start()
    try:
        yield
    finally:
        await runner.stop()


_LOG_HANDLER = "platform_api"


def _log_platform_api() -> None:
    """Sends platform_api's lines at INFO and above to stderr. Uvicorn sets up only its own
    loggers, so without this an INFO line, such as a skipped scheduled check, is dropped.
    Uvicorn's loggers and the root logger are left alone, so no line prints twice. Building the
    app again adds no second handler."""
    # httpx and httpcore log each request's full address at INFO, and a webhook's address or n8n's
    # resume address carries its own signature. Their warnings and errors still show.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logger = logging.getLogger("platform_api")
    if any(handler.name == _LOG_HANDLER for handler in logger.handlers):
        return
    # sys.__stderr__, because a test runner swaps sys.stderr for a copy it closes later.
    handler = logging.StreamHandler(sys.__stderr__)
    handler.set_name(_LOG_HANDLER)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def create_app(env: Mapping[str, str] | None = None) -> FastAPI:
    _log_platform_api()
    settings = settings_from_env(os.environ if env is None else env)
    if (editor_off := sandbox_editor_off_warning(settings)) is not None:
        logging.getLogger("platform_api").warning(editor_off)
    if settings.act_as:
        logging.getLogger("platform_api").warning(
            "ACT_AS is on: an Admin may act as anyone on the People list (ADR 0069, section 5)."
        )
    app = FastAPI(
        title="AI workflow builder platform API",
        version="0.1.0",
        lifespan=lifespan,
        # A slash redirect puts the request's Host in an absolute Location.
        # Behind the Portal's nginx that is the internal name platform-api:8000.
        redirect_slashes=False,
    )
    app.state.settings = settings
    app.state.step_key = settings.step_key
    app.state.answer_limit = AnswerLimit(per_minute=settings.planner_answers_per_minute)
    app.state.authenticator = auth.authenticator_for(settings.auth)
    app.add_middleware(RefuseNul)
    app.add_middleware(RefuseDeepJson, max_bytes=settings.max_body_bytes)
    app.add_exception_handler(RequestValidationError, refuse_invalid_request)
    app.state.people = auth.people_for(settings.auth)
    if settings.blocks_api is not None:
        door = door_for(settings.blocks_api)
        logging.getLogger("platform_api").info("%s", door)
        app.add_middleware(OnlyN8nRoutes, door=door)
    app.add_middleware(SecurityHeaders)
    app.include_router(builder_http.router)
    app.include_router(lifecycle_http.router)
    app.include_router(drafted_workflows_http.router)
    app.include_router(team_defaults_http.router)
    app.include_router(fix_http.router)
    app.include_router(fixes_http.router)
    app.include_router(what_changed_http.router)
    app.include_router(changes_http.router)
    app.include_router(refine_http.router)
    app.include_router(change_refine_http.router)
    app.include_router(n8n_http.router)
    app.include_router(drafts_http.router)
    app.include_router(planner_http.router)
    app.include_router(watchlist_http.router)
    app.include_router(team_requests_http.router)
    app.include_router(orchestration_http.router)
    app.include_router(decisions_http.router)
    app.include_router(n8n_calls_http.router)
    # The practice Jira, its REST API and its own pages, only while it is the Jira in use.
    if settings.practice_systems and settings.jira.practice:
        app.include_router(practice_jira_router)
    app.include_router(jira_reads_http.router)
    app.include_router(confluence_reads_http.router)
    app.include_router(github_reads_http.router)
    app.include_router(settings_http.router)
    app.include_router(decision_records_http.router)
    app.include_router(systems_http.router)
    app.include_router(sign_in_http.router)
    app.include_router(teams_http.router)
    app.include_router(people_http.router)
    app.include_router(monitoring_http.router)

    @app.get("/healthz", tags=["health"])
    def healthz() -> Health:
        return Health()

    @app.get(
        "/healthz/ready",
        tags=["health"],
        response_model=Readiness,
        responses={503: {"model": Readiness, "description": "Not ready to take traffic"}},
    )
    async def ready(request: Request) -> JSONResponse:
        # From the request, not the enclosing app: FastAPI caches this function, and a closure
        # over the app would keep every app made in one process alive.
        state = request.app.state
        copier: Copier | None = state.copier
        readiness = await readiness_of(
            state.db,
            state.activity_log.listening,
            None if copier is None else copier.listening,
            copy_behind=copier is not None and copier.behind,
        )
        return JSONResponse(
            status_code=200 if readiness.ready else 503,
            content=readiness.model_dump(mode="json"),
        )

    app.include_router(auth.me_router)
    match settings.auth:
        case auth.DevAuth():
            app.include_router(auth.dev_router)
            if settings.practice_systems and settings.jira.practice:
                app.include_router(practice_jira_dev_router)
                app.include_router(live_check_dev_router)
        case auth.OidcAuth():
            pass
    return app


async def readiness_of(
    db: Database, listening: bool, copying: bool | None = None, *, copy_behind: bool = False
) -> Readiness:
    checks = [
        ReadinessCheck(
            name="activity_log",
            ok=listening,
            detail="listening for run events" if listening else "not listening for run events",
        )
    ]
    if copying is not None:
        checks.append(
            ReadinessCheck(
                name="activity_copy", ok=copying, detail=_copy_detail(copying, copy_behind)
            )
        )
    async with db.transaction("orchestration") as uow:
        row = await (
            await uow.conn.execute(
                "SELECT ready, detail, loaded_at, workflows "
                "FROM orchestration.engine_status WHERE id = 1"
            )
        ).fetchone()
        seen = await self_test.SelfTests().seen(uow)
        planted = await (
            await uow.conn.execute(
                "SELECT planted_at, gone_at FROM orchestration.n8n_key_tests"
                " ORDER BY planted_at DESC LIMIT 1"
            )
        ).fetchone()
        now = uow.now
    if row is None:
        checks.append(
            ReadinessCheck(name="workflows", ok=False, detail="bootstrap has not run yet")
        )
    else:
        loaded = ", ".join(
            f"{w['name']} {'active' if w['active'] else 'inactive'}" for w in row["workflows"]
        )
        detail = f"{row['detail']} (bootstrap at {row['loaded_at'].isoformat()})"
        if loaded:
            detail += f"; loaded: {loaded}"
        checks.append(ReadinessCheck(name="workflows", ok=bool(row["ready"]), detail=detail))
    ok, detail = self_test.ready_line(seen, now)
    checks.append(ReadinessCheck(name="self_test", ok=ok, detail=detail, counts_for_ready=False))
    last = None if planted is None else (planted["planted_at"], planted["gone_at"])
    ok, detail = key_test_line(last, now)
    checks.append(ReadinessCheck(name="key_sweep", ok=ok, detail=detail, counts_for_ready=False))
    return Readiness(ready=all(c.ok for c in checks if c.counts_for_ready), checks=checks)


def _copy_detail(copying: bool, behind: bool) -> str:
    if not copying:
        return "not listening for events to copy to Cosmos DB"
    if behind:
        return "listening for events to copy to Cosmos DB, but the copy is behind and retrying"
    return "listening for events to copy to Cosmos DB"
