"""Check what the first generated draft does against the review that started it.

The drafter owns the steps for a general request. Its timing and explicit
exclusions still have to match. A recurring Jira reminder has one exact recipe.
Only a fingerprint of its literal Jira fields is needed outside the draft.
"""

from hashlib import sha256
from itertools import pairwise
from json import dumps

from platform_api.builder.drafted_settings import run_time_of
from platform_api.builder.versions import SCHEDULE_TYPE
from platform_api.orchestration import TYPE_OF, DiscoveryPlan, PlanBlock, PlanSetting, WorkflowPlan
from platform_api.wire import WireModel


def _literal(project: str | None, title: object, details: object, ask: bool | None) -> str:
    return sha256(dumps([project, title, details, ask], ensure_ascii=True).encode()).hexdigest()


def _fills(setting: PlanSetting, block: PlanBlock, parameter: str) -> bool:
    return (
        setting.mark == "filled"
        and len(setting.fills) == 1
        and setting.fills[0].block == block.name
        and setting.fills[0].parameter == parameter
        and block.parameters.get(parameter) == f"<<{setting.id}>>"
    )


def _posts(block: PlanBlock, allow_notice: bool) -> bool:
    if block.type == TYPE_OF["ask"]:
        return not allow_notice
    if block.type == TYPE_OF["tell"]:
        return block.parameters.get("where") != "email"
    return "microsoftteams" in block.type.casefold()


def _ticket(block: PlanBlock) -> bool:
    if block.type == TYPE_OF["propose"]:
        return block.parameters.get("action") == "jira.create_ticket"
    return block.type == "n8n-nodes-base.jira" and block.parameters.get("operation") not in {
        "get",
        "getAll",
        "getMany",
    }


class ReviewedEffects(WireModel):
    day: str
    at: str | None
    zone: str
    no_teams: bool
    no_jira: bool
    allow_notice: bool
    reminder: str | None

    @classmethod
    def of(cls, plan: DiscoveryPlan, zone: str, allow_notice: bool) -> ReviewedEffects:
        if not plan.day or plan.day == "weekly" or plan.kind == "release":
            raise ValueError("Expected a reviewed drafting request")
        return cls(
            day=plan.day,
            at=plan.at,
            zone=zone,
            no_teams=plan.no_teams,
            no_jira=plan.no_jira,
            allow_notice=allow_notice,
            reminder=(
                _literal(plan.project, plan.title, plan.details or "", plan.ask)
                if plan.kind == "reminder"
                else None
            ),
        )

    def mismatch(self, draft: WorkflowPlan, zone: str) -> str | None:
        """No sandbox copy or simulation should see a conflicting first revision."""
        if not self._timing(draft, zone):
            return "The draft didn’t keep the schedule you reviewed."
        if self.no_teams and any(_posts(b, self.allow_notice) for b in draft.blocks):
            return "The draft included a Teams notice or post you ruled out."
        if self.no_jira and any(_ticket(b) for b in draft.blocks):
            return "The draft included a Jira ticket you ruled out."
        if self.reminder and not self._matches_reminder(draft):
            return (
                "The steps didn’t match the single Jira reminder and approval choice you reviewed."
            )
        return None

    def _timing(self, plan: WorkflowPlan, zone: str) -> bool:
        triggers = [b for b in plan.blocks if b.type == SCHEDULE_TYPE]
        settings = [s for s in plan.settings if s.kind == "run_time"]
        if self.day == "manual":
            return not triggers and not settings
        return (
            self.zone == zone
            and len(settings) == len(triggers) == 1
            and _fills(settings[0], triggers[0], "rule")
            and run_time_of(settings[0].value) == (self.day, self.at)
        )

    def _matches_reminder(self, plan: WorkflowPlan) -> bool:
        # The only accepted path is schedule, propose, optional yes, create.
        # Reject extra branches, bypasses and changes to any literal field.
        steps = plan.blocks
        ask = len(steps) == 4
        expected = [SCHEDULE_TYPE, TYPE_OF["propose"]]
        if ask:
            expected.append(TYPE_OF["ask"])
        expected.append(TYPE_OF["write"])
        if [s.type for s in steps] != expected or len(plan.settings) != 2:
            return False
        if len(set(s.name for s in steps)) != len(steps) or len(plan.wires) != len(steps) - 1:
            return False
        for wire, (left, right) in zip(plan.wires, pairwise(steps), strict=True):
            yes = left.type == TYPE_OF["ask"]
            if (
                wire.from_block != left.name
                or wire.to_block != right.name
                or wire.input_index != 0
                or wire.exit_index != int(yes)
                or wire.exit != ("Yes" if yes else "main")
            ):
                return False
        project = next((s for s in plan.settings if s.kind == "jira_project"), None)
        if not project or not _fills(project, steps[1], "place"):
            return False
        if ask and steps[2].parameters != {"approvers": 1, "askAbove": 0}:
            return False
        proposal = steps[1].parameters
        return (
            set(steps[0].parameters) == {"rule"}
            and not steps[-1].parameters
            and set(proposal) == {"action", "place", "title", "body"}
            and proposal["action"] == "jira.create_ticket"
            and _literal(project.value, proposal["title"], proposal["body"], ask) == self.reminder
        )
