"""platform-api's own checks, which `/healthz/ready` answers and the metrics page shows as
`wab_check_ok` (ADR 0073, section 3)."""

from pydantic import Field

from platform_api.db import Database, UnitOfWork
from platform_api.monitoring import old_traces_line
from platform_api.orchestration import self_test
from platform_api.orchestration.n8n_credentials import key_test_line
from platform_api.settings import LangfuseSettings
from platform_api.wire import WireModel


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


async def readiness_of(
    db: Database,
    listening: bool,
    copying: bool | None = None,
    *,
    copy_behind: bool = False,
    langfuse: LangfuseSettings | None = None,
) -> Readiness:
    checks = listening_checks(listening, copying, copy_behind=copy_behind)
    async with db.transaction("orchestration") as uow:
        checks += await recorded_checks(uow, langfuse=langfuse)
    return Readiness(ready=all(c.ok for c in checks if c.counts_for_ready), checks=checks)


def listening_checks(
    listening: bool, copying: bool | None, *, copy_behind: bool = False
) -> list[ReadinessCheck]:
    """The checks platform-api answers from its own memory, so they still answer while PostgreSQL
    is down."""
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
    return checks


async def recorded_checks(
    uow: UnitOfWork, *, langfuse: LangfuseSettings | None
) -> list[ReadinessCheck]:
    """The checks PostgreSQL holds the answer to. Without Langfuse there are no traces to delete."""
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
    checks: list[ReadinessCheck] = []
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
    ok, detail = self_test.ready_line(seen, uow.now)
    checks.append(ReadinessCheck(name="self_test", ok=ok, detail=detail, counts_for_ready=False))
    last = None if planted is None else (planted["planted_at"], planted["gone_at"])
    ok, detail = key_test_line(last, uow.now)
    checks.append(ReadinessCheck(name="key_sweep", ok=ok, detail=detail, counts_for_ready=False))
    if langfuse is not None:
        ok, detail = await old_traces_line(uow, langfuse.environment)
        checks.append(
            ReadinessCheck(name="old_traces", ok=ok, detail=detail, counts_for_ready=False)
        )
    return checks


def _copy_detail(copying: bool, behind: bool) -> str:
    if not copying:
        return "not listening for events to copy to Cosmos DB"
    if behind:
        return "listening for events to copy to Cosmos DB, but the copy is behind and retrying"
    return "listening for events to copy to Cosmos DB"
