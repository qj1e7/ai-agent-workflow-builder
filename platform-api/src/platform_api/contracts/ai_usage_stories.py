from datetime import date
from decimal import Decimal

from platform_api.monitoring import MonthUsage, RanWorkflow, Tally, WorkflowUsage
from platform_api.monitoring.ai_usage_http import AiUsageNotCounted, AiUsageNotRead, counted_out
from platform_api.shared import UseCaseId
from platform_api.wire import WireModel

RELEASES = RanWorkflow(UseCaseId("uc_01JB7"), "LangGraph release check", deleted=False)
TICKETS = RanWorkflow(UseCaseId("uc_01JC3"), "Weekly closed-ticket summary", deleted=False)
OLD = RanWorkflow(UseCaseId("uc_01JA1"), "React release check", deleted=True)
MONTHS = (date(2026, 12, 1), date(2026, 11, 1))


def month_usage(
    month: date,
    workflows: dict[RanWorkflow, Tally],
    planner_chat: Tally,
    judge: Tally,
    untied: Tally | None = None,
    models_without_price: tuple[str, ...] = (),
    failed_without_cost: int = 0,
    no_calls_before: date | None = None,
) -> MonthUsage:
    return MonthUsage(
        month=month,
        so_far=month == MONTHS[0],
        months=MONTHS,
        workflows=tuple(WorkflowUsage(workflow, tally) for workflow, tally in workflows.items()),
        planner_chat=planner_chat,
        judge=judge,
        untied=untied,
        total=sum([*workflows.values(), planner_chat, judge, untied or Tally()], Tally()),
        models_without_price=models_without_price,
        failed_without_cost=failed_without_cost,
        no_calls_before=no_calls_before,
    )


DECEMBER = month_usage(
    MONTHS[0],
    {
        RELEASES: Tally(34, 212_400, 17_900, Decimal("0.6038")),
        TICKETS: Tally(17, 96_200, 8_120, Decimal("0.2736")),
    },
    planner_chat=Tally(128, 1_104_000, 60_800, Decimal("2.816")),
    judge=Tally(74, 81_400, 22_200, Decimal("0.7696")),
)
NOVEMBER = month_usage(
    MONTHS[1],
    {
        RELEASES: Tally(21, 131_000, 11_200, Decimal("0.374")),
        OLD: Tally(12, 67_300, 5_700, Decimal(0), 12),
    },
    planner_chat=Tally(64, 540_000, 30_100, Decimal("1.381"), 3),
    judge=Tally(31, 34_100, 9_300, Decimal("0.3224")),
    untied=Tally(1, 9_400, 800, Decimal("0.0031")),
    models_without_price=("azure_ai/claude-haiku-5-5",),
    failed_without_cost=3,
    no_calls_before=date(2026, 11, 14),
)


def ai_usage_fixtures() -> dict[str, WireModel]:
    return {
        "settings/ai-usage.so_far.json": counted_out(DECEMBER),
        "settings/ai-usage.no_price.json": counted_out(NOVEMBER),
        "settings/ai-usage.not_read.json": AiUsageNotRead(),
        "settings/ai-usage.not_counted.json": AiUsageNotCounted(),
    }
