"""A change to a drafted workflow that only moves the hour it runs at, made by code with no model
(C05), behind `PLANNER_TASK_STATE`.

"Make it 10 am instead." asked of a draft set to Monday at 9 am gives the plan as it stands with
its one run time at Monday 10:00, marked filled, and nothing else changed. The drafter already
takes a run time only from code's reading of the words (`plan_settings.run_time_in`), but it
returns a whole new plan, so a model could change a block the words never named. Here no model
is asked, so nothing else can change.

Code makes the change only when it is sure: the words say only when it runs, with no time zone,
and code reads a whole run time from them on the day it runs now; the plan has one run time; and
every block still passes the catalogue's check, so the catalogue the answer names checked it. Any
other change goes to the drafter as before. The platform's change route, its revision check and
its Idempotency-Key are the same either way, as the next revision is laid out and checked there.

Pure."""

import json
from typing import Final

from agent_runtime.catalogue import Catalogue
from agent_runtime.composed import change_of
from agent_runtime.contract import WorkflowDrafted, WorkflowDraftRequest, WorkflowPlan
from agent_runtime.plan_settings import run_time_in
from agent_runtime.schedule_names import DAY_NAMES
from agent_runtime.workflow_plan import ProposedBlock, check_block

ONLY_THE_TIME: Final = ("schedule",)


def run_time_edit(request: WorkflowDraftRequest, catalogue: Catalogue) -> WorkflowDrafted | None:
    """The plan as it stands with only its run time's hour changed, when the words ask for no
    more, or None for the drafter to answer."""
    plan = request.current
    if plan is None:
        return None
    change = change_of(" ".join(request.words.split()))
    if change is None or change.fields != ONLY_THE_TIME or change.when is None:
        return None
    if change.when.zone is not None or change.when.time is None:
        # A time zone is the team's, not the run time's, and a day alone moves no hour.
        return None
    timed = [s for s in plan.settings if s.kind == "run_time"]
    if len(timed) != 1:
        return None
    setting = timed[0]
    day = (setting.value or "").partition(" ")[0]
    if day not in DAY_NAMES:
        # The run time is the person's own words for one code couldn't read, or not given.
        return None
    reading, _ = run_time_in(request.words, setting.value)
    if reading is None or reading.partition(" ")[0] != day:
        # A new day renames the schedule, which the drafter does.
        return None
    if not _still_checks(plan, catalogue):
        return None
    moved = setting.model_copy(update={"value": reading, "mark": "filled"})
    settings = [moved if s is setting else s for s in plan.settings]
    return WorkflowDrafted(
        plan=plan.model_copy(update={"settings": settings}),
        catalogue=catalogue.image,
        sent_back=[],
        turns=0,
    )


def _still_checks(plan: WorkflowPlan, catalogue: Catalogue) -> bool:
    """Whether every block passes the catalogue's check as a drafted one does."""
    for block in plan.blocks:
        proposed = ProposedBlock(
            name=block.name,
            type=block.type,
            version=block.version,
            parameters=json.dumps(block.parameters),
        )
        if isinstance(check_block(proposed, catalogue), list):
            return False
    return True
