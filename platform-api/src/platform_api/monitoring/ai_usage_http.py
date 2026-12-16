from datetime import date
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import Field

from platform_api.auth import SETTINGS_EDITORS_ONLY, SettingsEditor
from platform_api.monitoring.ai_usage import (
    AiUsage,
    MonthNotOffered,
    MonthUsage,
    NotCounted,
    UsageNotRead,
)
from platform_api.monitoring.langfuse_calls import Tally
from platform_api.shared import UseCaseId
from platform_api.wire import WireModel

MONTH: Final = r"^20\d\d-(0[1-9]|1[0-2])$"
PRICE_PLACES: Final = 6


class UsageOut(WireModel):
    calls: int
    tokens_in: int
    tokens_out: int
    cost_usd: float | None = Field(
        description="An estimate in US dollars, from the list prices Langfuse holds. Null when "
        "Langfuse worked out no cost for any of the calls, which is never a cost of 0."
    )
    calls_without_cost: int = Field(description="How many of the calls have no known cost.")


class WorkflowUsageOut(WireModel):
    use_case_id: UseCaseId
    name: str
    deleted: bool
    usage: UsageOut


class AiUsageNotCounted(WireModel):
    """Langfuse isn't set up here, so nothing records the platform's AI calls."""

    state: Literal["not_counted"] = "not_counted"


class AiUsageNotRead(WireModel):
    """Langfuse didn't answer."""

    state: Literal["not_read"] = "not_read"


class AiUsageCounted(WireModel):
    state: Literal["counted"] = "counted"
    month: str = Field(description="YYYY-MM, in the team's time zone.")
    so_far: bool = Field(description="The month is still going.")
    months: list[str] = Field(
        description="The months that may be picked, newest first, so the first is this month."
    )
    workflows: list[WorkflowUsageOut] = Field(description="The dearest first.")
    planner_chat: UsageOut | None
    judge: UsageOut | None = Field(
        description="The calls of the judge, the model that scores the Planner's answers."
    )
    untied: UsageOut | None = Field(
        description="Calls that are neither the Planner's chat nor of a workflow the platform "
        "knows."
    )
    total: UsageOut
    models_without_price: list[str] = Field(
        description="Models Langfuse had no price for when this month's calls were made."
    )
    failed_without_cost: int = Field(description="Failed calls, which Langfuse gives no cost.")
    no_calls_before: date | None = Field(
        description="The day Langfuse's calls start, when the month began before it."
    )


type AiUsageOut = Annotated[
    AiUsageCounted | AiUsageNotCounted | AiUsageNotRead, Field(discriminator="state")
]


def _ai_usage(request: Request) -> AiUsage:
    return request.app.state.ai_usage


router = APIRouter()


@router.get(
    "/api/v1/settings/ai-usage",
    responses=SETTINGS_EDITORS_ONLY,
    tags=["settings"],
    summary="AI calls, tokens and estimated cost in a month, for each workflow",
)
async def read_ai_usage(
    principal: SettingsEditor,
    usage: Annotated[AiUsage, Depends(_ai_usage)],
    month: Annotated[
        str | None,
        Query(
            pattern=MONTH,
            description="YYYY-MM, this month or one of the 12 before it. This month when left out.",
        ),
    ] = None,
) -> AiUsageOut:
    match await usage.month(None if month is None else date.fromisoformat(f"{month}-01")):
        case MonthNotOffered():
            raise RequestValidationError(
                [
                    {
                        "type": "month_not_offered",
                        "loc": ("query", "month"),
                        "msg": "Month should be this month or one of the 12 before it",
                        "input": month,
                    }
                ]
            )
        case NotCounted():
            return AiUsageNotCounted()
        case UsageNotRead():
            return AiUsageNotRead()
        case MonthUsage() as read:
            return counted_out(read)


def counted_out(read: MonthUsage) -> AiUsageCounted:
    return AiUsageCounted(
        month=_month(read.month),
        so_far=read.so_far,
        months=[_month(month) for month in read.months],
        workflows=[
            WorkflowUsageOut(
                use_case_id=line.workflow.use_case_id,
                name=line.workflow.name,
                deleted=line.workflow.deleted,
                usage=_usage(line.tally),
            )
            for line in read.workflows
        ],
        planner_chat=None if read.planner_chat is None else _usage(read.planner_chat),
        judge=None if read.judge is None else _usage(read.judge),
        untied=None if read.untied is None else _usage(read.untied),
        total=_usage(read.total),
        models_without_price=list(read.models_without_price),
        failed_without_cost=read.failed_without_cost,
        no_calls_before=read.no_calls_before,
    )


def _month(month: date) -> str:
    return month.isoformat()[:7]


def _usage(tally: Tally) -> UsageOut:
    known = bool(tally.cost) or not tally.calls_without_cost
    return UsageOut(
        calls=tally.calls,
        tokens_in=tally.tokens_in,
        tokens_out=tally.tokens_out,
        cost_usd=round(float(tally.cost), PRICE_PLACES) if known else None,
        calls_without_cost=tally.calls_without_cost,
    )
