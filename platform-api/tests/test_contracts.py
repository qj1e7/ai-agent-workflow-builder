import json
from pathlib import Path
from typing import Any, Literal, TypeAliasType, cast, get_args

import pytest
from pydantic import TypeAdapter

from platform_api.auth import DevUsers, Me
from platform_api.builder import TEMPLATES
from platform_api.builder.changes import ChangeView, WorkflowChangeOut
from platform_api.builder.drafted_views import (
    DraftAnswerIn,
    DraftedListView,
    NewerRevisionOut,
    PlaceChoicesOut,
)
from platform_api.builder.drafted_workflows import DeployApprovalView, DraftedWorkflowView
from platform_api.builder.home import HomeOut
from platform_api.builder.http import SuggestOut, TemplateList, UseCaseView
from platform_api.builder.models import (
    AddSoftware,
    CannotDo,
    CardChecked,
    CardList,
    CreateAgentUseCase,
    DraftIn,
    DraftList,
    NewAgent,
    PlanOut,
    ScheduleSaveIn,
    ToolList,
    UndoIn,
    UseCaseCreated,
    UseCaseDeleted,
    UseCaseScheduleIn,
    UseSaved,
    VersionList,
    WatchlistOut,
    WatchlistView,
)
from platform_api.builder.n8n_view import RunN8nView, UseCaseN8nView
from platform_api.builder.planner import (
    AnswerIn,
    CapabilitiesView,
    CheckPartIn,
    PartChecked,
    PlannerReply,
)
from platform_api.builder.planner_deploys import PlannerDeployView
from platform_api.builder.redeploys import DeployAgainView
from platform_api.builder.simulation_views import UseCaseSimulationView
from platform_api.builder.team_defaults_http import TeamDefaultIn, TeamDefaultsOut
from platform_api.builder.what_changed import WhatChangedView
from platform_api.contracts.decision_card_stories import decision_card_fixtures
from platform_api.contracts.explain_stories import explain_fixtures
from platform_api.decision_card import DecisionCard
from platform_api.monitoring.agent_events import AgentEventPost
from platform_api.monitoring.ai_usage_http import AiUsageOut
from platform_api.monitoring.events import (
    DeniedReason,
    RunFailedData,
    WireVerdict,
    activity_events_adapter,
)
from platform_api.monitoring.http import TroubleshootingOut
from platform_api.orchestration.agents import (
    AgentCards,
    AnswerRequest,
    CauseRequest,
    CheckPartRequest,
    ChooseRequest,
    CodeWording,
    ConnectRequest,
    DraftRequest,
    ExplainWordingRequest,
    FindSoftwareRequest,
    FixAccepted,
    FixStartRequest,
    ModelAccess,
    RefineStartRequest,
    ScenarioExplainRequest,
    ScenarioWriteRequest,
    TaskFinished,
    TaskOutput,
    TaskRequest,
    WatchlistInputs,
    answer_result_adapter,
    cause_result_adapter,
    check_part_result_adapter,
    choose_result_adapter,
    connect_result_adapter,
    draft_result_adapter,
    explain_wording_result_adapter,
    find_software_result_adapter,
    github_check_result_adapter,
    model_test_result_adapter,
    scenario_explain_result_adapter,
    scenario_write_result_adapter,
    task_result_adapter,
)
from platform_api.orchestration.agents import CapabilityList as AgentCapabilityList
from platform_api.orchestration.agents import ToolList as AgentToolList
from platform_api.orchestration.approvals import Refusal, Verdict
from platform_api.orchestration.confirmations import DecideRefusal
from platform_api.orchestration.decisions_http import DecisionsView
from platform_api.orchestration.http import (
    ApprovalView,
    DecisionOut,
    QuestionView,
    RefusalOut,
    StepResponseOut,
    TeamsStubMessages,
    run_view_adapter,
)
from platform_api.orchestration.people_http import (
    AddPersonIn,
    ConfirmationDecidedOut,
    ConfirmationDecisionIn,
    ConfirmationsOut,
    DecideRefusalOut,
    MyN8nOut,
    PeopleOut,
    PeopleRefusalOut,
    PersonOut,
    SettingsHistoryOut,
)
from platform_api.orchestration.runs import FailureReason, Leg, Outcome, Stage, StepName
from platform_api.orchestration.service import DENIED_ON_THE_WIRE
from platform_api.orchestration.settings_http import (
    ApprovalChoiceIn,
    ApprovalControlView,
    ConnectionOut,
    ConnectionsView,
    ModelSettingsView,
    NobodyAnswersView,
    SaveOut,
)
from platform_api.orchestration.sign_in_http import FinishedOut
from platform_api.orchestration.systems_http import SavedOut as SystemSavedOut
from platform_api.orchestration.systems_http import (
    SystemFormOut,
    SystemIn,
    SystemOut,
    SystemsView,
)
from platform_api.orchestration.write_actions import DenyReason
from platform_api.practice_jira.http import MockJiraTicket, MockJiraTickets
from platform_api.shared import Role
from platform_api.wire import FailureReason as WireFailureReason
from platform_api.wire import FailureStage, RunOutcome
from platform_api.wire import Leg as WireLeg
from platform_api.wire import StepName as WireStepName
from tests.support import FIXTURES

pytestmark = pytest.mark.skipif(
    not FIXTURES.exists(), reason="contracts/ is not in the test image. CI runs this on the host."
)

PARSERS: dict[str, TypeAdapter[Any]] = {
    "runs/success.json": activity_events_adapter,
    "runs/failure.json": activity_events_adapter,
    "runs/rejected.json": activity_events_adapter,
    "runs/expired.json": activity_events_adapter,
    "runs/lost.json": activity_events_adapter,
    "runs/watchlist.json": activity_events_adapter,
    "runs/card.json": activity_events_adapter,
    "runs/live-check.json": activity_events_adapter,
    "cards/tools.json": TypeAdapter(ToolList),
    "cards/list.json": TypeAdapter(CardList),
    "cards/check.json": TypeAdapter(CardChecked),
    "cards/plan.use-one.json": TypeAdapter(PlanOut),
    "cards/plan.new-agent.json": TypeAdapter(PlanOut),
    "cards/plan.cannot-do.json": TypeAdapter(PlanOut),
    "cards/use-case.json": TypeAdapter(UseCaseView),
    "cards/use-case.left-out.json": TypeAdapter(UseCaseView),
    "cards/agent-use-case.in.json": TypeAdapter(CreateAgentUseCase),
    "agent/tools.json": TypeAdapter(AgentToolList),
    "agent/capabilities.json": TypeAdapter(AgentCapabilityList),
    "agent/card-task-request.json": TypeAdapter(TaskRequest),
    "agent/card-task-finished.json": task_result_adapter,
    "agent/card-draft-request.json": TypeAdapter(DraftRequest),
    "agent/card-drafted.json": draft_result_adapter,
    "agent/key-shapes.json": TypeAdapter(
        dict[Literal["shapes", "kept", "secret_name_ends", "code_parameters"], list[str] | str]
    ),
    "agent/fix-scope.json": TypeAdapter(dict[Literal["may_change"], dict[str, list[str]]]),
    "agent/planner-choose-request.json": TypeAdapter(ChooseRequest),
    "agent/planner-chosen.json": choose_result_adapter,
    "agent/software-find-request.json": TypeAdapter(FindSoftwareRequest),
    "agent/software-found.json": find_software_result_adapter,
    "agent/software-found-by-search.json": find_software_result_adapter,
    "agent/planner-answer-request.json": TypeAdapter(AnswerRequest),
    "agent/planner-answered-card.json": answer_result_adapter,
    "agent/planner-answered-card-24-hour.json": answer_result_adapter,
    "agent/planner-answered-card-no-step.json": answer_result_adapter,
    "agent/planner-answered-cant.json": answer_result_adapter,
    "agent/planner-answered-watchlist.json": answer_result_adapter,
    "agent/planner-answered-refused.json": answer_result_adapter,
    "agent/planner-answered-refused-switch.json": answer_result_adapter,
    "agent/planner-answered-edit.json": answer_result_adapter,
    "agent/planner-answered-pause.json": answer_result_adapter,
    "agent/planner-answered-remove.json": answer_result_adapter,
    "agent/planner-answered-explain.json": answer_result_adapter,
    "agent/planner-question-request.json": TypeAdapter(AnswerRequest),
    "agent/planner-answered-question.json": answer_result_adapter,
    "agent/planner-answered-reply.json": answer_result_adapter,
    "agent/planner-answered-reply-clarify.json": answer_result_adapter,
    "agent/planner-answered-reply-cant.json": answer_result_adapter,
    "agent/planner-answered-reply-about.json": answer_result_adapter,
    "agent/planner-answered-didnt-follow.json": answer_result_adapter,
    "agent/explain-wording-request.json": TypeAdapter(ExplainWordingRequest),
    "agent/explain-wording-reworded.json": explain_wording_result_adapter,
    "agent/explain-wording-kept.json": explain_wording_result_adapter,
    "agent/troubleshooter-cause-request.json": TypeAdapter(CauseRequest),
    "agent/troubleshooter-cause-found.json": cause_result_adapter,
    "agent/troubleshooter-cause-kept.json": cause_result_adapter,
    "agent/scenario-write-request.json": TypeAdapter(ScenarioWriteRequest),
    "agent/scenario-write-written.json": scenario_write_result_adapter,
    "agent/scenario-write-kept.json": scenario_write_result_adapter,
    "agent/scenario-explain-request.json": TypeAdapter(ScenarioExplainRequest),
    "agent/scenario-explain-explained.json": scenario_explain_result_adapter,
    "agent/fix-start-request.json": TypeAdapter(FixStartRequest),
    "agent/refine-start-request.json": TypeAdapter(RefineStartRequest),
    "agent/scenario-write-cover-request.json": TypeAdapter(ScenarioWriteRequest),
    "agent/fix-accepted.json": TypeAdapter(FixAccepted),
    "agent/planner-check-part-request.json": TypeAdapter(CheckPartRequest),
    "agent/planner-check-part-cant.json": check_part_result_adapter,
    "agent/planner-check-part-fits.json": check_part_result_adapter,
    "views/success.awaiting_approval.json": run_view_adapter,
    "views/success.final.json": run_view_adapter,
    "views/failure.working.json": run_view_adapter,
    "views/failure.final.json": run_view_adapter,
    "views/rejected.awaiting_approval.json": run_view_adapter,
    "views/rejected.final.json": run_view_adapter,
    "views/watchlist.awaiting_approval.json": run_view_adapter,
    "approvals/apr_01JB8.alice.json": TypeAdapter(ApprovalView),
    "approvals/apr_01JB8.bob.json": TypeAdapter(ApprovalView),
    "approvals/apr_01JB8.alice.asked.json": TypeAdapter(ApprovalView),
    "approvals/apr_01JB8.bob.answered.json": TypeAdapter(ApprovalView),
    "approvals/access_review.bob.json": TypeAdapter(ApprovalView),
    "approvals/access_review.erin.json": TypeAdapter(ApprovalView),
    "approvals/question.asked.json": TypeAdapter(QuestionView),
    "approvals/question.answered.json": TypeAdapter(QuestionView),
    "approvals/decision.approved.json": TypeAdapter(DecisionOut),
    "approvals/refusal.own_work.json": TypeAdapter(RefusalOut),
    "approvals/refusal.live_check.json": TypeAdapter(RefusalOut),
    "approvals/decisions.bob.json": TypeAdapter(DecisionsView),
    "approvals/decisions.none.json": TypeAdapter(DecisionsView),
    "builder/templates.json": TypeAdapter(TemplateList),
    "builder/use-case.json": TypeAdapter(UseCaseView),
    "builder/suggest.json": TypeAdapter(SuggestOut),
    "planner/answer.text.json": TypeAdapter(AnswerIn),
    "planner/answer.text.follow_up.json": TypeAdapter(AnswerIn),
    "planner/answer.intent.json": TypeAdapter(AnswerIn),
    "planner/answer.setup_card.json": TypeAdapter(PlannerReply),
    "planner/answer.setup_card.cross.json": TypeAdapter(PlannerReply),
    "planner/answer.setup_card.clash.json": TypeAdapter(PlannerReply),
    "planner/answer.part.json": TypeAdapter(PlannerReply),
    "planner/answer.cant.json": TypeAdapter(PlannerReply),
    "planner/answer.cant.own_time.json": TypeAdapter(PlannerReply),
    "planner/answer.watchlist.json": TypeAdapter(PlannerReply),
    "planner/answer.watchlist.also.json": TypeAdapter(PlannerReply),
    "planner/answer.watchlist.covers.json": TypeAdapter(PlannerReply),
    "planner/answer.watchlist.own_time.json": TypeAdapter(PlannerReply),
    "planner/answer.which_software.json": TypeAdapter(PlannerReply),
    "planner/answer.refused.json": TypeAdapter(PlannerReply),
    "planner/answer.refused.switch.json": TypeAdapter(PlannerReply),
    "planner/answer.setup_card.no_step.json": TypeAdapter(PlannerReply),
    "planner/answer.abilities.json": TypeAdapter(PlannerReply),
    "planner/answer.abilities.how_to_start.json": TypeAdapter(PlannerReply),
    "planner/answer.ideas.json": TypeAdapter(PlannerReply),
    "planner/answer.check_workflows.json": TypeAdapter(PlannerReply),
    "planner/answer.check_workflows.leftover.json": TypeAdapter(PlannerReply),
    "planner/answer.why_stopped.json": TypeAdapter(PlannerReply),
    "planner/answer.needs_me.json": TypeAdapter(PlannerReply),
    "planner/answer.needs_me.operators.json": TypeAdapter(PlannerReply),
    "planner/answer.operators.json": TypeAdapter(PlannerReply),
    "planner/answer.decided.json": TypeAdapter(PlannerReply),
    "planner/answer.decided.declines.json": TypeAdapter(PlannerReply),
    "planner/answer.decide.json": TypeAdapter(PlannerReply),
    "planner/answer.decide.question.json": TypeAdapter(PlannerReply),
    "planner/answer.question.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.missing.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.cant.json": TypeAdapter(PlannerReply),
    "planner/answer.pause.json": TypeAdapter(PlannerReply),
    "planner/answer.remove_software.json": TypeAdapter(PlannerReply),
    "planner/answer.remove_software.none.json": TypeAdapter(PlannerReply),
    "planner/answer.explain.json": TypeAdapter(PlannerReply),
    "planner/answer.explain.choices.json": TypeAdapter(PlannerReply),
    "planner/answer.explain.missing.json": TypeAdapter(PlannerReply),
    "planner/answer.explain.it.json": TypeAdapter(PlannerReply),
    "planner/answer.pause.choices.json": TypeAdapter(PlannerReply),
    "planner/answer.resume.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.unclear.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.hour.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.clash.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.choices.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.watchlist.json": TypeAdapter(PlannerReply),
    "planner/answer.edit.how_often.json": TypeAdapter(PlannerReply),
    "planner/answer.offline.json": TypeAdapter(PlannerReply),
    "planner/answer.offline.too_slow.json": TypeAdapter(PlannerReply),
    "planner/answer.offline.trouble.json": TypeAdapter(PlannerReply),
    "planner/answer.offline.model_failing.json": TypeAdapter(PlannerReply),
    "planner/answer.offline.model_failing.bob.json": TypeAdapter(PlannerReply),
    "planner/check-part.in.json": TypeAdapter(CheckPartIn),
    "planner/check-part.cant.json": TypeAdapter(PartChecked),
    "planner/check-part.fits.json": TypeAdapter(PartChecked),
    "planner/capabilities.json": TypeAdapter(CapabilitiesView),
    "planner/capabilities.trouble.json": TypeAdapter(CapabilitiesView),
    "builder/use-case.paused.json": TypeAdapter(UseCaseView),
    "builder/use-case.changed-outside.json": TypeAdapter(UseCaseView),
    "builder/use-case.changed-outside.approval-off.json": TypeAdapter(UseCaseView),
    "builder/use-case.put-back.json": TypeAdapter(UseCaseView),
    "builder/use-case.held.json": TypeAdapter(UseCaseView),
    "builder/use-case.declined.json": TypeAdapter(UseCaseView),
    "builder/use-case.waiting.json": TypeAdapter(UseCaseView),
    "builder/use-case.stopped.json": TypeAdapter(UseCaseView),
    "builder/use-case.deleted.json": TypeAdapter(UseCaseDeleted),
    "builder/draft.in.json": TypeAdapter(DraftIn),
    "builder/drafts.json": TypeAdapter(DraftList),
    "builder/schedule.in.json": TypeAdapter(UseCaseScheduleIn),
    "builder/undo.in.json": TypeAdapter(UndoIn),
    "builder/use-case.versioned.json": TypeAdapter(UseCaseView),
    "builder/use-case.undone.json": TypeAdapter(UseCaseView),
    "builder/versions.json": TypeAdapter(VersionList),
    "builder/versions.undone.json": TypeAdapter(VersionList),
    "builder/versions.needs-two.json": TypeAdapter(VersionList),
    "builder/agent-use-case.off.in.json": TypeAdapter(CreateAgentUseCase),
    "builder/agent-use-case.off.created.json": TypeAdapter(UseCaseCreated),
    "builder/use-case.draft.json": TypeAdapter(UseCaseView),
    "builder/use-case.turned-on.json": TypeAdapter(UseCaseView),
    "builder/use-case.live-approval-off.json": TypeAdapter(UseCaseView),
    "builder/use-case.live-reads-only.json": TypeAdapter(UseCaseView),
    "builder/use-case.ask-above.json": TypeAdapter(UseCaseView),
    "builder/home.bob.json": TypeAdapter(HomeOut),
    "builder/home.alice.json": TypeAdapter(HomeOut),
    "builder/home.alice.declined-test.json": TypeAdapter(HomeOut),
    "builder/home.alice.question.json": TypeAdapter(HomeOut),
    "builder/home.alice.no-answer.json": TypeAdapter(HomeOut),
    "builder/home.alice.settings-news.json": TypeAdapter(HomeOut),
    "builder/home.alice.live-check.json": TypeAdapter(HomeOut),
    "builder/home.day-one.json": TypeAdapter(HomeOut),
    "internal/step-responses.json": TypeAdapter(list[StepResponseOut]),
    "stubs/dev-users.json": TypeAdapter(DevUsers),
    "stubs/teams-messages.json": TypeAdapter(TeamsStubMessages),
    "stubs/teams-messages.decided.json": TypeAdapter(TeamsStubMessages),
    "stubs/teams-messages.declined.json": TypeAdapter(TeamsStubMessages),
    "stubs/mock-jira-tickets.json": TypeAdapter(MockJiraTickets),
    "stubs/mock-jira-ticket.done.json": TypeAdapter(MockJiraTicket),
    "troubleshooting/failure.json": TypeAdapter(TroubleshootingOut),
    "troubleshooting/missing-repo.json": TypeAdapter(TroubleshootingOut),
    "troubleshooting/nobody-asked.json": TypeAdapter(TroubleshootingOut),
    "troubleshooting/what-changed.changed.json": TypeAdapter(WhatChangedView),
    "troubleshooting/what-changed.never-worked.json": TypeAdapter(WhatChangedView),
    "troubleshooting/what-changed.nothing-recorded.json": TypeAdapter(WhatChangedView),
    "troubleshooting/what-changed.unknown.json": TypeAdapter(WhatChangedView),
    "agent/task-request.json": TypeAdapter(TaskRequest),
    "agent/task-finished.json": task_result_adapter,
    "agent/task-failed.json": task_result_adapter,
    "agent/watchlist-task-request.json": TypeAdapter(TaskRequest),
    "agent/watchlist-task-finished.json": task_result_adapter,
    "agent/watchlist-urgent-request.json": TypeAdapter(TaskRequest),
    "agent/watchlist-urgent-output.json": TypeAdapter(TaskOutput),
    "agent/callback-event.json": TypeAdapter(AgentEventPost),
    "agent/agent-cards.json": TypeAdapter(AgentCards),
    "agent/model-connect-request.json": TypeAdapter(ConnectRequest),
    "agent/model-connected.json": connect_result_adapter,
    "agent/model-test-request.json": TypeAdapter(ModelAccess),
    "agent/model-test-passed.json": model_test_result_adapter,
    "agent/model-problem.json": model_test_result_adapter,
    "agent/github-check-working.json": github_check_result_adapter,
    "agent/github-check-expiring.json": github_check_result_adapter,
    "agent/github-check-refused.json": github_check_result_adapter,
    "settings/model.empty.json": TypeAdapter(ModelSettingsView),
    "settings/model.active.json": TypeAdapter(ModelSettingsView),
    "settings/model.pending.alice.json": TypeAdapter(ModelSettingsView),
    "settings/model.pending.bob.json": TypeAdapter(ModelSettingsView),
    "settings/connections.json": TypeAdapter(ConnectionsView),
    "settings/connection.checked.json": TypeAdapter(ConnectionOut),
    "settings/connection.not_checked.json": TypeAdapter(ConnectionOut),
    "settings/connect.connected.json": connect_result_adapter,
    "settings/connect.problem.json": connect_result_adapter,
    "settings/save.saved.json": TypeAdapter(SaveOut),
    "settings/save.awaiting_confirmation.json": TypeAdapter(SaveOut),
    "settings/save.too_slow.json": TypeAdapter(SaveOut),
    "settings/ai-usage.so_far.json": TypeAdapter(AiUsageOut),
    "settings/ai-usage.no_price.json": TypeAdapter(AiUsageOut),
    "settings/ai-usage.not_read.json": TypeAdapter(AiUsageOut),
    "settings/ai-usage.not_counted.json": TypeAdapter(AiUsageOut),
    "settings/approval.always.carol.json": TypeAdapter(ApprovalControlView),
    "settings/unanswered.alice.json": TypeAdapter(NobodyAnswersView),
    "settings/unanswered.carol.json": TypeAdapter(NobodyAnswersView),
    "settings/approval.by-risk.alice.json": TypeAdapter(ApprovalControlView),
    "settings/approval.waiting-by-risk.alice.json": TypeAdapter(ApprovalControlView),
    "settings/approval.off.bob.json": TypeAdapter(ApprovalControlView),
    "settings/approval.off.carol.json": TypeAdapter(ApprovalControlView),
    "settings/approval.waiting.alice.json": TypeAdapter(ApprovalControlView),
    "settings/approval.waiting.bob.json": TypeAdapter(ApprovalControlView),
    "settings/approval.off.in.json": TypeAdapter(ApprovalChoiceIn),
    "settings/approval.always.in.json": TypeAdapter(ApprovalChoiceIn),
    "settings/approval.by-risk.in.json": TypeAdapter(ApprovalChoiceIn),
    "settings/history.approval.json": TypeAdapter(SettingsHistoryOut),
    "settings/me.approval_off.json": TypeAdapter(Me),
    "settings/me.acting.json": TypeAdapter(Me),
    "settings/team-defaults.alice.json": TypeAdapter(TeamDefaultsOut),
    "settings/team-defaults.carol.json": TypeAdapter(TeamDefaultsOut),
    "settings/team-default.in.json": TypeAdapter(TeamDefaultIn),
    "settings/team-default.ask.in.json": TypeAdapter(TeamDefaultIn),
    "settings/team-default.number.in.json": TypeAdapter(TeamDefaultIn),
    "settings/systems.alice.json": TypeAdapter(SystemsView),
    "settings/systems.carol.json": TypeAdapter(SystemsView),
    "settings/system.form.zendesk.json": TypeAdapter(SystemFormOut),
    "settings/system.form.postgres.json": TypeAdapter(SystemFormOut),
    "settings/system.form.confluence.json": TypeAdapter(SystemFormOut),
    "settings/system.form.jira.json": TypeAdapter(SystemFormOut),
    "settings/system.form.confluence-signing-in.json": TypeAdapter(SystemFormOut),
    "settings/system.form.teams.json": TypeAdapter(SystemFormOut),
    "settings/sign-in.moves.json": TypeAdapter(FinishedOut),
    "settings/sign-in.less.json": TypeAdapter(FinishedOut),
    "settings/system.saved.asks.json": TypeAdapter(SystemSavedOut),
    "settings/system.form.sheets.json": TypeAdapter(SystemFormOut),
    "settings/system.form.pagerduty.json": TypeAdapter(SystemFormOut),
    "settings/system.in.json": TypeAdapter(SystemIn),
    "settings/system.saved.json": TypeAdapter(SystemSavedOut),
    "settings/system.saved.confluence.json": TypeAdapter(SystemSavedOut),
    "settings/system.saved.confluence-cloud.json": TypeAdapter(SystemSavedOut),
    "settings/system.saved.teams.json": TypeAdapter(SystemSavedOut),
    "settings/system.saved.sheets.json": TypeAdapter(SystemSavedOut),
    "settings/system.saved.not_available.json": TypeAdapter(SystemSavedOut),
    "settings/system.not_working.json": TypeAdapter(SystemOut),
    "watchlist/none.json": TypeAdapter(WatchlistOut),
    "watchlist/empty.json": TypeAdapter(WatchlistView),
    "watchlist/statuses.json": TypeAdapter(WatchlistView),
    "watchlist/moved.json": TypeAdapter(WatchlistView),
    "watchlist/add-software.json": TypeAdapter(AddSoftware),
    "watchlist/schedule.in.json": TypeAdapter(ScheduleSaveIn),
    "watchlist/schedule.saved.json": TypeAdapter(WatchlistView),
    "watchlist/schedule.off.json": TypeAdapter(WatchlistView),
    "watchlist/schedule.held.json": TypeAdapter(WatchlistView),
    "watchlist/paused.json": TypeAdapter(WatchlistView),
    "views/scheduled.pending.json": run_view_adapter,
    "watchlist/before-check.json": TypeAdapter(WatchlistView),
    "people/list.json": TypeAdapter(PeopleOut),
    "people/add.in.json": TypeAdapter(AddPersonIn),
    "people/person.pending.json": TypeAdapter(PersonOut),
    "people/person.approver.json": TypeAdapter(PersonOut),
    "people/refusal.two_approvers.json": TypeAdapter(PeopleRefusalOut),
    "people/refusal.two_admins.json": TypeAdapter(PeopleRefusalOut),
    "people/confirmations.alice.json": TypeAdapter(ConfirmationsOut),
    "people/confirmations.bob.json": TypeAdapter(ConfirmationsOut),
    "people/decision.in.json": TypeAdapter(ConfirmationDecisionIn),
    "people/decision.confirmed.json": TypeAdapter(ConfirmationDecidedOut),
    "people/decide-refusal.you_asked.json": TypeAdapter(DecideRefusalOut),
    "people/decide-refusal.breaks_a_rule.json": TypeAdapter(DecideRefusalOut),
    "settings/history.json": TypeAdapter(SettingsHistoryOut),
    "people/person.n8n-access.json": TypeAdapter(PersonOut),
    "people/refusal.n8n_operators_only.json": TypeAdapter(PeopleRefusalOut),
    "people/me-n8n.invited.json": TypeAdapter(MyN8nOut),
    "people/me-n8n.ready.json": TypeAdapter(MyN8nOut),
    "builder/use-case.n8n.json": TypeAdapter(UseCaseN8nView),
    "builder/use-case.simulation.json": TypeAdapter(UseCaseSimulationView),
    "builder/run.n8n.waiting.json": TypeAdapter(RunN8nView),
    "builder/run.n8n.ended.json": TypeAdapter(RunN8nView),
    **{
        f"builder/planner-deploy.{state}.json": TypeAdapter(PlannerDeployView)
        for state in (
            "ready",
            "approval-off",
            "reads-only",
            "waiting",
            "deploying",
            "on",
            "on-approval-off",
            "test-failed",
            "declined",
            "checks",
        )
    },
    **{
        f"builder/deploy-again.{state}.json": TypeAdapter(DeployAgainView)
        for state in (
            "ready",
            "approval-off",
            "waiting",
            "deploying",
            "changed-in-n8n",
            "on",
            "test-failed",
            "nothing-moved",
        )
    },
    **{
        f"builder/drafted.{state}.json": TypeAdapter(DraftedWorkflowView)
        for state in (
            "drafting",
            "ready",
            "left-out",
            "sandbox-built",
            "sandbox-open",
            "sandbox-read-back",
            "sandbox-refused",
            "sandbox-unavailable",
            "simulating",
            "simulated",
            "question",
            "in-n8n",
            "not-drafted",
            "not-changed",
            "waiting",
            "deployed",
            "deployed-off",
            "deploying",
            "approval-off",
            "waiting-approval-off",
            "test-failed",
            "declined",
            "discarded",
            "defaults",
            "defaults-two",
            "link",
            "checks",
            "check-not-found",
            "check-writes",
            "two-approvers",
            "two-approvers-off",
            "reads-only",
            "by-risk",
            "deployed-reads",
            "too-few-approvers",
            "nobody-else",
        )
    },
    "builder/drafted.answer.link.json": TypeAdapter(DraftAnswerIn),
    "builder/drafted.answer.offered-number.json": TypeAdapter(DraftAnswerIn),
    "builder/drafted.answer.number.json": TypeAdapter(DraftAnswerIn),
    "builder/drafted.answer.every-time.json": TypeAdapter(DraftAnswerIn),
    "builder/drafted.ask-above.json": TypeAdapter(DraftedWorkflowView),
    "builder/drafted.ask-above-question.json": TypeAdapter(DraftedWorkflowView),
    "builder/drafted.ask-above-chosen.json": TypeAdapter(DraftedWorkflowView),
    "builder/drafted.ask-every-time.json": TypeAdapter(DraftedWorkflowView),
    "builder/drafted.ask-not-counted.json": TypeAdapter(DraftedWorkflowView),
    "builder/place-choices.github_repo.json": TypeAdapter(PlaceChoicesOut),
    "builder/place-choices.confluence_page.json": TypeAdapter(PlaceChoicesOut),
    "builder/drafted.list.json": TypeAdapter(DraftedListView),
    "builder/drafted.newer-revision.json": TypeAdapter(NewerRevisionOut),
    "builder/deploy-approval.bob.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.ask-above.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.change.bob.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.again.bob.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.since-approved.json": TypeAdapter(DeployApprovalView),
    "builder/workflow-change.json": TypeAdapter(WorkflowChangeOut),
    "builder/workflow-change.unavailable.json": TypeAdapter(WorkflowChangeOut),
    **{
        f"builder/change.{state}.json": TypeAdapter(ChangeView)
        for state in (
            "open",
            "read-back",
            "checked",
            "failed-practice",
            "fix-offered",
            "fixing",
            "fixed",
            "flagged",
            "checks",
            "waiting",
            "going-back",
            "goes-back",
            "approval-off",
            "deploying-approval-off",
            "live",
            "declined",
        )
    },
    "builder/deploy-approval.carol.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.first-of-two.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.second-of-two.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.you-were-first.json": TypeAdapter(DeployApprovalView),
    "builder/deploy-approval.withdrawn.json": TypeAdapter(DeployApprovalView),
    **{path: TypeAdapter(CodeWording) for path in explain_fixtures()},
    **{path: TypeAdapter(DecisionCard) for path in decision_card_fixtures()},
}


def load(relative: str) -> object:
    return json.loads((FIXTURES / relative).read_text())


@pytest.mark.parametrize("relative", sorted(PARSERS))
def test_fixture_parses(relative: str):
    PARSERS[relative].validate_python(load(relative))


@pytest.mark.parametrize(
    ("story", "answered"),
    [
        ("planner/answer.refused.json", "agent/planner-answered-refused.json"),
        ("planner/answer.refused.switch.json", "agent/planner-answered-refused-switch.json"),
    ],
)
def test_the_planner_stories_say_the_runtimes_notes(story: str, answered: str):
    def notes(relative: str) -> set[str]:
        parts = cast(dict[str, list[dict[str, str | None]]], load(relative))["parts"]
        return {p["note"] for p in parts if p["note"] is not None}

    assert notes(story) == notes(answered)


def test_the_watchlist_sends_the_tag_pattern_the_agent_api_was_recorded_with():
    request = TypeAdapter(TaskRequest).validate_python(load("agent/watchlist-task-request.json"))
    assert isinstance(request.inputs, WatchlistInputs)
    assert request.inputs.tag_pattern == TEMPLATES["software_watchlist"].tag_pattern


def test_every_fixture_file_has_a_parser():
    # jira/ and jira-createmeta/ hold Jira's own answers, not ours. test_jira_fixtures.py and
    # test_practice_jira_createmeta.py read each of them.
    files = [p.relative_to(FIXTURES) for p in FIXTURES.rglob("*.json")]
    on_disk = {p.as_posix() for p in files if p.parts[0] not in {"jira", "jira-createmeta"}}
    assert on_disk == set(PARSERS)


def test_every_jira_answer_is_read_by_the_jira_fixture_tests():
    read = (Path(__file__).parent / "test_jira_fixtures.py").read_text()
    names = {p.name for p in (FIXTURES / "jira").rglob("*.json")}
    assert names and all(f'"{name}"' in read for name in names)


@pytest.mark.parametrize(
    "story", ["success", "failure", "rejected", "watchlist", "card", "live-check"]
)
def test_run_events_are_gapless_and_in_time_order(story: str):
    events = activity_events_adapter.validate_python(load(f"runs/{story}.json"))
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert all(a.ts <= b.ts for a, b in zip(events, events[1:], strict=False))
    assert len({e.run_id for e in events}) == 1


AGENT_KINDS = {
    "agent_joined",
    "agent_step_started",
    "agent_step_finished",
    "agent_failed",
    "agent_message",
}


@pytest.mark.parametrize(
    ("story", "result"),
    [("success", "task-finished"), ("failure", "task-failed"), ("card", "card-task-finished")],
)
def test_agent_events_in_the_run_match_the_agent_result(story: str, result: str):
    run_events = activity_events_adapter.validate_python(load(f"runs/{story}.json"))
    from_run = [e for e in run_events if e.kind in AGENT_KINDS]
    task = task_result_adapter.validate_python(load(f"agent/{result}.json"))
    assert [e.agent_seq for e in task.events] == list(range(1, len(task.events) + 1))
    assert len(from_run) == len(task.events)
    for run_event, agent_event in zip(from_run, task.events, strict=True):
        assert run_event.kind == agent_event.kind
        assert run_event.ts == agent_event.ts
        assert run_event.summary == agent_event.summary
        assert (run_event.actor.id, run_event.actor.display) == (
            agent_event.agent.id,
            agent_event.agent.display,
        )
        assert run_event.data.model_dump() == agent_event.data.model_dump()


def test_stories_end_as_their_names_say():
    assert activity_events_adapter.validate_python(load("runs/success.json"))[-1].kind == (
        "run_succeeded"
    )
    failed = activity_events_adapter.validate_python(load("runs/failure.json"))[-1]
    assert failed.kind == "run_failed"
    assert (failed.data.reason, failed.data.retryable) == ("AgentError", True)
    rejected = activity_events_adapter.validate_python(load("runs/rejected.json"))[-1]
    assert rejected.kind == "run_rejected"
    assert rejected.data.by == "bob"
    live = activity_events_adapter.validate_python(load("runs/live-check.json"))
    assert [e.kind for e in live][-3:] == ["live_check_asked", "live_check_stopped", "run_failed"]
    stopped = live[-1].data
    assert isinstance(stopped, RunFailedData)
    assert (stopped.reason, stopped.retryable) == ("LiveCheck", True)


def test_the_watchlist_fixtures_show_a_moved_and_a_not_found_repository():
    moved = WatchlistView.model_validate(load("watchlist/moved.json"))
    [lost] = [row for row in moved.software if row.not_found]
    assert (lost.status, lost.moved_to) == ("cant_check", None)
    [row] = [row for row in moved.software if row.moved_to]
    assert row.source.ref == "tiangolo/fastapi"
    assert row.moved_to == "fastapi/fastapi"
    assert not row.not_found


def test_the_watchlist_fixture_shows_every_status_attention_first():
    view = WatchlistView.model_validate(load("watchlist/statuses.json"))
    assert [row.status for row in view.software] == [
        "cant_check",
        "behind",
        "awaiting_approval",
        "ticket_open",
        "not_checked",
        "up_to_date",
    ]
    assert view.schedule is not None
    none = WatchlistOut.model_validate(load("watchlist/none.json"))
    assert none.watchlist is None


def test_the_recorded_check_reads_every_watched_software_and_tickets_the_behind_ones():
    before = WatchlistView.model_validate(load("watchlist/before-check.json"))
    events = activity_events_adapter.validate_python(load("runs/watchlist.json"))
    read = [
        e.data.result
        for e in events
        if e.kind == "agent_step_finished" and e.data.step == "read_source"
    ]
    assert sorted(r["software_id"] for r in read) == sorted(row.id for row in before.software)
    behind = [r["software_id"] for r in read if r["state"] == "behind"]
    view = run_view_adapter.validate_python(load("views/watchlist.awaiting_approval.json"))
    assert view.state == "awaiting_approval"
    names = {row.id: row.name for row in before.software}
    titles = [str(action.fields["title"]) for action in view.proposal.actions]
    assert [title.split(" ")[1] for title in titles] == [names[sid] for sid in behind]
    written = [e.data.external_reference for e in events if e.kind == "write_action_done"]
    assert len(written) == len(behind)
    assert events[-1].kind == "run_succeeded"


def test_approval_views_follow_the_own_work_rule():
    alice = ApprovalView.model_validate(load("approvals/apr_01JB8.alice.json"))
    bob = ApprovalView.model_validate(load("approvals/apr_01JB8.bob.json"))
    assert (alice.you_can_decide, alice.why_not) == (False, Refusal.OWN_WORK)
    assert (bob.you_can_decide, bob.why_not) == (True, None)
    assert alice.digest == bob.digest


def test_a_decider_asks_the_requester_answers_and_nothing_is_decided():
    bob = ApprovalView.model_validate(load("approvals/apr_01JB8.bob.json"))
    asked = ApprovalView.model_validate(load("approvals/apr_01JB8.alice.asked.json"))
    answered = ApprovalView.model_validate(load("approvals/apr_01JB8.bob.answered.json"))
    (question,) = asked.questions
    (done,) = answered.questions
    assert bob.you_can_decide and question.asked_by == "bob"
    assert asked.requester == asked.started_by == "alice"
    assert question.answer is None
    assert done.answer is not None and done.answer.by == answered.requester
    assert [step.status for step in answered.steps] == ["open"], "an answer decides nothing"
    home = HomeOut.model_validate(load("builder/home.alice.question.json"))
    (item,) = home.questions_for_me
    assert (item.question_id, item.approval_id, item.text) == (
        question.question_id,
        asked.approval_id,
        question.text,
    )


def test_home_fixtures_follow_the_own_work_rule():
    bob = HomeOut.model_validate(load("builder/home.bob.json"))
    alice = HomeOut.model_validate(load("builder/home.alice.json"))
    (ask,) = bob.approvals
    (waits,) = alice.waiting_on_others
    assert ask.run_id == waits.run_id
    assert (ask.started_by, waits.because) == ("alice", "started")
    assert alice.approvals == []
    assert (bob.stopped, bob.drafts) == ([], [])


def test_a_run_the_live_check_stopped_is_one_item_with_its_workflow_s_row():
    home = HomeOut.model_validate(load("builder/home.alice.live-check.json"))
    (row,) = home.live_checks
    assert row.run_stopped and row.live_check.stopped_run_id is not None
    assert (home.stopped, home.stopped_total) == ([], 0)


def test_a_yes_the_live_check_kept_out_names_the_field_and_says_it_wasn_t_taken():
    refused = RefusalOut.model_validate(load("approvals/refusal.live_check.json"))
    assert refused.refusal is Refusal.LIVE_CHECK
    assert refused.message == (
        "Jira project MOCK now needs Component/s on new tickets, so your yes wasn’t taken."
    )


def _literal_values(alias: TypeAliasType) -> set[str]:
    return set(get_args(alias.__value__))


def test_wire_sets_cover_the_domain_enums():
    assert set(DENIED_ON_THE_WIRE) == set(DenyReason)
    assert set(DENIED_ON_THE_WIRE.values()) <= _literal_values(DeniedReason)
    assert {v.value for v in Verdict} == _literal_values(WireVerdict)
    assert {r.value for r in FailureReason} == _literal_values(WireFailureReason)
    assert {s.value for s in Stage} == _literal_values(FailureStage)
    assert {s.value for s in StepName} == _literal_values(WireStepName)
    assert {leg.value for leg in Leg} == _literal_values(WireLeg)
    assert {o.value for o in Outcome} == _literal_values(RunOutcome)


def test_the_schedule_fixtures_show_the_owner_and_the_next_check():
    statuses = WatchlistView.model_validate(load("watchlist/statuses.json"))
    saved = WatchlistView.model_validate(load("watchlist/schedule.saved.json"))
    off = WatchlistView.model_validate(load("watchlist/schedule.off.json"))
    paused = WatchlistView.model_validate(load("watchlist/paused.json"))
    held = WatchlistView.model_validate(load("watchlist/schedule.held.json"))
    assert statuses.schedule is not None and saved.schedule is not None
    assert (statuses.schedule.held, saved.schedule.held) == (None, None)
    assert held.state == "on" and held.schedule is not None
    assert (held.schedule.owner, held.schedule.held, held.schedule.next_at) == (
        "alice",
        "owner_removed",
        None,
    )
    assert (statuses.schedule.day, statuses.schedule.owner_name) == ("monday", "Alice")
    assert (saved.schedule.day, saved.schedule.at, saved.schedule.owner) == (
        "every_day",
        "06:30",
        "carol",
    )
    assert saved.schedule.next_at is not None
    assert saved.schedule.next_at > saved.schedule.saved_at
    assert off.schedule is None
    assert (statuses.state, paused.state) == ("on", "paused")
    assert paused.schedule is not None and paused.schedule.next_at is None
    scheduled = run_view_adapter.validate_python(load("views/scheduled.pending.json"))
    assert (scheduled.trigger, scheduled.started_by) == ("schedule", "alice")
    ran = run_view_adapter.validate_python(load("views/success.final.json"))
    assert ran.trigger == "person"


def test_the_use_case_fixtures_say_whose_schedule_it_is_and_why_a_held_one_runs_nothing():
    views = [
        UseCaseView.model_validate(load(f"builder/use-case{name}.json"))
        for name in ("", ".paused", ".held")
    ]
    shown = [
        (v.state, v.next_run_at is None, v.schedule.owner_name, v.schedule.held)
        for v in views
        if v.schedule is not None
    ]
    assert shown == [
        ("on", False, "Alice", None),
        ("paused", True, "Alice", None),
        ("on", True, "Alice", "owner_removed"),
    ]


def test_the_card_run_is_what_the_agent_sent_and_the_platform_bound():
    request = TypeAdapter(TaskRequest).validate_python(load("agent/card-task-request.json"))
    run = activity_events_adapter.validate_python(load("runs/card.json"))
    assert request.run_id == run[0].run_id
    finished = task_result_adapter.validate_python(load("agent/card-task-finished.json"))
    assert isinstance(finished, TaskFinished)
    proposed = next(e for e in run if e.kind == "write_action_proposed")
    [intent] = finished.output.proposed
    assert proposed.data.actions[0].line.endswith(str(intent.fields["title"]))
    assert run[-1].kind == "run_succeeded"


def test_the_three_plans_are_the_three_kinds_of_answer():
    plans = TypeAdapter(PlanOut)
    got = [
        plans.validate_python(load(f"cards/plan.{name}.json"))
        for name in ("use-one", "new-agent", "cannot-do")
    ]
    assert [type(p) for p in got] == [UseSaved, NewAgent, CannotDo]
    assert isinstance(got[1], NewAgent) and got[1].problems != []


def test_the_card_use_case_draws_agents_then_the_gate_then_the_write():
    view = UseCaseView.model_validate(load("cards/use-case.json"))
    assert [b.kind for b in view.plan] == ["agent", "approval", "write_action"]
    assert view.agents[0].values["Jira project"] == "MOCK"


def test_the_people_fixtures_follow_the_second_person_rule():
    alice = ConfirmationsOut.model_validate(load("people/confirmations.alice.json"))
    bob = ConfirmationsOut.model_validate(load("people/confirmations.bob.json"))
    assert [(c.kind.value, c.you_can_decide, c.why_not) for c in alice.confirmations] == [
        ("approver", False, DecideRefusal.YOU_ASKED),
        ("admin", True, None),
        ("model_address", False, DecideRefusal.YOU_ASKED),
    ]
    assert [(c.kind.value, c.you_can_decide, c.why_not) for c in bob.confirmations] == [
        ("approver", True, None),
        ("admin", False, DecideRefusal.YOU_ASKED),
        ("model_address", True, None),
    ]
    people = PeopleOut.model_validate(load("people/list.json"))
    dave = next(p for p in people.people if p.display == "Dave")
    assert dave.approver is False
    assert [w.confirmation_id for w in dave.pending_roles] == [bob.confirmations[0].confirmation_id]
    carol = next(p for p in people.people if p.display == "Carol")
    assert carol.admin is False
    assert [(w.role, w.on) for w in carol.pending_roles] == [(Role.ADMIN, True)]
    history = SettingsHistoryOut.model_validate(load("settings/history.json"))
    assert (history.changes[0].by, history.changes[0].confirmed_by) == ("alice", "bob")


def test_an_ask_with_nothing_proposed_shows_what_it_guards_and_every_item_in_full():
    """DG-ASK: the Portal draws the access review's approval page from these."""
    erin = ApprovalView.model_validate(load("approvals/access_review.erin.json"))
    bob = ApprovalView.model_validate(load("approvals/access_review.bob.json"))
    assert erin.actions == [] and [s.label for s in erin.steps] == [
        "Team approver",
        "Second approver",
    ]
    assert [g.block for g in erin.guards if g.changes] == ["Remove from group"]
    assert erin.you_can_decide and not bob.you_can_decide
    assert [len(item.fields) for item in erin.read] == [5, 5]
    assert {f.kind for item in erin.read for f in item.fields} == {"text", "number", "list"}
    groups = [field for field in erin.read[0].fields if field.name == "memberOf"]
    assert [f.label for f in erin.read[0].fields] == [
        "Id",
        "User principal name",
        "Display name",
        "Days since sign in",
        "Member of",
    ]
    assert [[row.label for row in part] for part in groups[0].parts] == [
        ["Group id", "Display name", "Roles"],
        ["Group id", "Display name", "Roles"],
    ], "a list of fields reads as rows, one group per entry, every field kept"
    assert [f.parts for f in erin.read[1].fields if f.name == "memberOf"] == [[]]
