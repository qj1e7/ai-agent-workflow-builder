"""Read the real starter, repositories and Jira write destinations for an Operator plan."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace

from platform_api.builder.discovery_checks import Bindings, Checked, Gap
from platform_api.builder.models import FoundProjects, NoProjectChecked
from platform_api.builder.names import NAME_LIMIT, free_name
from platform_api.builder.planner import ConnectionStates, DiscoveryChoice, SimilarWorkflow
from platform_api.builder.service import Builder
from platform_api.builder.watchlist import Watchlist
from platform_api.orchestration import (
    VERSION_CHECKER_ID,
    ApprovalControl,
    DiscoveryPlan,
    GitHubNotRead,
    SystemGitHub,
    check_value,
    choice_of,
)

type ReadProjects = Callable[[], Awaitable[Mapping[str, str] | None]]


def _unavailable(name: str) -> Gap:
    return Gap(
        "connection",
        f"I can’t check {name} right now. Can you try again when it’s available?",
        "I need to check what this workflow can use before offering a draft.",
        True,
    )


def _name(plan: DiscoveryPlan) -> str:
    if plan.kind == "release":
        subject = (plan.subject or "GitHub").split("/")[-1]
        return f"{subject[:1].upper()}{subject[1:]} release check"[:NAME_LIMIT]
    if plan.kind == "reminder":
        return plan.title or "Jira reminder"
    return "Workflow request"


@dataclass(frozen=True)
class DiscoveryLookup:
    builder: Builder
    watchlist: Watchlist
    github: SystemGitHub
    projects: ReadProjects
    connections: ConnectionStates
    approval: ApprovalControl
    zone: str
    layout_ready: bool
    routes: frozenset[str] = frozenset({"release", "reminder", "general"})

    async def check(
        self, plan: DiscoveryPlan, known: Bindings | None = None, *, fresh: bool = False
    ) -> Checked:
        """Re-use a resolved source across follow-ups. Check its immutable id on endorsement.
        No locks are held over a network request. No connection checks send a test notice."""
        name = _name(plan)
        if plan.kind == "release":
            name = free_name(name, await self.builder.names_in_use())
        bound = Bindings(
            zone=self.zone,
            name=name,
            deployment=choice_of(await self.approval.state()),
            # Retain the previously verified id across a failed lookup. Only a new
            # selection may bind the same name to a different repository.
            repository_id=known.repository_id if known else None,
        )
        if plan.kind not in self.routes:
            name_of_route = {
                "release": "Release checks",
                "reminder": "Jira reminders",
                "general": "General draft requests",
            }[plan.kind]
            return Checked(
                bound,
                problem=Gap(
                    "route",
                    f"{name_of_route} are paused for this team. Would you like to pause here?",
                    "Your answers stay in this chat for up to two hours. Check again when "
                    "your team makes this type of draft available.",
                    True,
                ),
            )
        result = Checked(bound)
        needed = {"model"}
        if plan.kind == "release":
            needed.add("github")
        if plan.ask:
            needed.add("teams")
        ticket = plan.kind == "reminder" or plan.outcome in {"ticket", "both"}
        if ticket or plan.project:
            needed.add("jira")
        for connection in await self.connections.view():
            if connection.id in needed and connection.state not in ("working", "not_checked"):
                return replace(result, problem=_unavailable(connection.name))
        try:
            async with asyncio.timeout(10):
                if plan.kind == "release":
                    result = await self._source(plan, result, known, fresh)
                    if result.problem:
                        return result
                    card = await self.builder.get_card(VERSION_CHECKER_ID)
                    if card and card.starter:
                        result.bound.agent_version = card.version
                if ticket or plan.project:
                    result = await self._project(plan, result)
                if plan.kind == "release" and bound.repository and bound.project:
                    match = await self.builder.release_check_for(bound.repository, bound.project)
                    if match:
                        bound.similar = SimilarWorkflow(use_case_id=match[0], name=match[1])
                if not self.layout_ready and (ticket or plan.kind != "release"):
                    return replace(result, problem=_unavailable("the workflow builder"))
        except TimeoutError:
            return replace(result, problem=_unavailable("the connection"))
        return result

    async def _project(self, plan: DiscoveryPlan, result: Checked) -> Checked:
        listed = await self.projects()
        if listed is None:
            return replace(result, problem=_unavailable("Jira"))
        # A Jira read key can see many more projects than a write may target.
        choices = tuple(
            DiscoveryChoice(value=key, label=listed[key])
            for key in self.builder.tools().jira_projects
            if key in listed
        )
        if not choices:
            return replace(result, problem=_unavailable("a writable Jira project"))
        for choice in choices:
            if choice.value == plan.project:
                result.bound.project = choice.value
                result.bound.project_name = choice.label
        return replace(result, projects=choices)

    async def _source(
        self, plan: DiscoveryPlan, result: Checked, known: Bindings | None, fresh: bool
    ) -> Checked:
        subject = plan.subject
        if not subject:
            return result
        repo = subject
        if known and known.repository and known.repository_id:
            repo = known.repository
            result.bound.matched = known.matched
            if not fresh:
                result.bound.repository = repo
                result.bound.repository_id = known.repository_id
                return result
        elif "/" not in subject:
            found = await self.watchlist.find(subject)
            if isinstance(found, NoProjectChecked):
                return replace(result, problem=_unavailable("GitHub"))
            if not isinstance(found, FoundProjects):
                return result
            options = [
                item
                for item in found.matches
                if item.kind == "github" and not check_value("github_repo", item.repo)
            ]
            if len(found.matches) != 1 or not options or options[0].found_by != "reviewed_list":
                return replace(
                    result,
                    repositories=tuple(
                        DiscoveryChoice(value=item.repo, label=item.what) for item in options
                    ),
                )
            repo = options[0].repo
            result.bound.matched = True
        if check_value("github_repo", repo):
            return result
        resolved = await self.github.found(repo)
        if isinstance(resolved, GitHubNotRead):
            if resolved.failure == "not_found":
                return result
            return replace(result, problem=_unavailable("GitHub"))
        if check_value("github_repo", resolved.full_name):
            return result
        if repo.casefold() != resolved.full_name.casefold():
            return replace(
                result,
                repositories=(DiscoveryChoice(value=resolved.full_name, label="Moved on GitHub"),),
            )
        if known and known.repository_id and known.repository_id != resolved.id:
            return replace(
                result,
                problem=Gap(
                    "source",
                    f"{repo} now refers to a different repository. Which one should I check?",
                    "The GitHub repository ID changed. Choose the current match or give me "
                    "another owner/name before reviewing this plan again.",
                    True,
                ),
                repositories=(DiscoveryChoice(value=repo, label="Different repository on GitHub"),),
            )
        result.bound.repository = resolved.full_name
        result.bound.repository_id = resolved.id
        return result
