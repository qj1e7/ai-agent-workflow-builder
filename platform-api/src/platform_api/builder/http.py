from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.builder.card_store import NoSuchCard, StarterCard
from platform_api.builder.home import (
    NEEDS_LISTS,
    WAITING_LIST,
    Home,
    HomeOut,
    NeedsPage,
    WaitingPage,
)
from platform_api.builder.models import (
    BlockView,
    CardChecked,
    CardDefinition,
    CardList,
    CardRefused,
    CardView,
    CreateAgentUseCase,
    CreateUseCase,
    ParamSpec,
    PlanIn,
    PlanOut,
    RunStarted,
    StartRunIn,
    SuggestIn,
    SuggestOut,
    TemplateList,
    TemplateView,
    ToolList,
    UseCaseCreated,
    UseCaseList,
    UseCaseView,
)
from platform_api.builder.n8n_draft import DraftRefused
from platform_api.builder.paging import Place, parse_cursor
from platform_api.builder.planning import NoModelConnected, RuntimeNotAnswering
from platform_api.builder.service import (
    NO_START,
    TURNED_OFF,
    AgentUseCaseRefused,
    Builder,
    CardsRefused,
    N8nNotReady,
    NoModelToRun,
    NoStart,
    NoTestRun,
    NothingToCheck,
    NotMovedYet,
    NotOnYet,
    TurnedOff,
    UseCasePaused,
)
from platform_api.builder.simulation_views import UseCaseSimulationIn, UseCaseSimulationView
from platform_api.builder.simulations import SIMULATING
from platform_api.builder.team_requests import FOLLOWING_UP, FollowingUpPage
from platform_api.builder.templates import (
    AGENT_CARDS,
    SOFTWARE_WATCHLIST,
    TEMPLATES,
)
from platform_api.builder.use_case_simulations import NotTried, UseCaseSimulations
from platform_api.builder.views import template_view
from platform_api.shared import ApprovalId, Principal, Role, UseCaseId
from platform_api.wire import error_response

__all__ = [
    "BlockView",
    "CardChecked",
    "CardDefinition",
    "CardList",
    "CardRefused",
    "CardView",
    "CreateAgentUseCase",
    "CreateUseCase",
    "ParamSpec",
    "PlanIn",
    "PlanOut",
    "RunStarted",
    "SuggestIn",
    "SuggestOut",
    "TemplateList",
    "TemplateView",
    "ToolList",
    "UseCaseCreated",
    "UseCaseList",
    "UseCaseView",
    "router",
]


def current_builder(request: Request) -> Builder:
    builder: Builder = request.app.state.builder
    return builder


CurrentBuilder = Annotated[Builder, Depends(current_builder)]


def current_home(request: Request) -> Home:
    home: Home = request.app.state.home
    return home


CurrentHome = Annotated[Home, Depends(current_home)]


def current_use_case_simulations(request: Request) -> UseCaseSimulations:
    simulations: UseCaseSimulations = request.app.state.use_case_simulations
    return simulations


CurrentUseCaseSimulations = Annotated[UseCaseSimulations, Depends(current_use_case_simulations)]


def operators_only(refusal: str) -> Callable[[Principal], Principal]:
    def require_operator(principal: CurrentPrincipal) -> Principal:
        if Role.OPERATOR not in principal.roles:
            raise HTTPException(403, refusal)
        return principal

    return require_operator


SET_UP_OR_RUN = "Only an Operator can set up workflows or start runs. Ask an Operator on the team."
CHANGE_WORKFLOWS = "Only an Operator can change workflows."

Operator = Annotated[Principal, Depends(operators_only(SET_UP_OR_RUN))]
WorkflowOperator = Annotated[Principal, Depends(operators_only(CHANGE_WORKFLOWS))]

router = APIRouter(prefix="/api/v1", tags=["builder"])

NO_SUCH = "No such workflow"
NOT_FOUND = error_response("No such workflow, or it is deleted")
NO_MODEL = "Connect an AI model in Settings first."
NO_MODEL_TO_RUN = "Connect an AI model in Settings to run agents."
NOT_ON_YET = "This workflow isn’t on yet. Do a check, or turn it on to run it."
NOT_OFFERED = {
    SOFTWARE_WATCHLIST.key: "Add software on the Software page",
    AGENT_CARDS.key: "Describe the task on the Builder page",
}
CARD_NOT_FOUND = error_response("No such agent")


@router.get(
    "/home",
    responses=SIGNED_IN,
    description="What needs the signed-in person, what they wait on, their drafts and what "
    "runs next. The platform decides each item with the same rules as the page it opens.",
)
async def home(principal: CurrentPrincipal, home: CurrentHome) -> HomeOut:
    return await home.for_person(principal)


BAD_CURSOR = "This isn’t a page this list gave out. Read the list again from its first page."
PAGED = {**SIGNED_IN, 422: error_response(BAD_CURSOR)}
AFTER = Query(
    description="The `next` of the page before, or Home's cursor for the list. Leave it out for "
    "the first page."
)


NOT_YOURS = "No such request of yours that nobody answered"
NOT_TOLD = "No such change that you were told of"


def _after(after: str | None, lists: tuple[str, ...]) -> dict[str, Place] | None:
    if after is None:
        return None
    cursor = parse_cursor(after, lists)
    if cursor is None:
        raise HTTPException(422, BAD_CURSOR)
    return cursor


@router.get(
    "/home/needs",
    responses=PAGED,
    description="A page of the parts of Needs you that can run long: runs waiting for this "
    "person's approval, stopped runs, declined checks and questions, each the newest first. "
    "Home answers the first page. Each total counts every row, so the pages reach every one.",
)
async def home_needs(
    principal: CurrentPrincipal,
    home: CurrentHome,
    after: Annotated[str | None, AFTER] = None,
) -> NeedsPage:
    return await home.needs(principal, _after(after, NEEDS_LISTS))


@router.post(
    "/home/unanswered/{approval_id}/put-away",
    status_code=204,
    responses={**SIGNED_IN, 404: error_response(NOT_YOURS)},
    description="Takes a request nobody answered off this person's Needs you. Only whoever asked "
    "can, and only once it ended with no answer. It stays ended, and nothing else changes.",
)
async def put_unanswered_away(
    approval_id: ApprovalId, principal: CurrentPrincipal, home: CurrentHome
) -> Response:
    if not await home.put_away(approval_id, principal):
        raise HTTPException(404, NOT_YOURS)
    return Response(status_code=204)


@router.post(
    "/home/settings-news/{change_id}/put-away",
    status_code=204,
    responses={**SIGNED_IN, 404: error_response(NOT_TOLD)},
    description="Takes a change another Admin made off this Admin's Needs you. The settings "
    "history keeps it, and nothing else changes.",
)
async def put_settings_news_away(
    change_id: int, principal: CurrentPrincipal, home: CurrentHome
) -> Response:
    if not await home.put_news_away(change_id, principal):
        raise HTTPException(404, NOT_TOLD)
    return Response(status_code=204)


@router.get(
    "/home/waiting-on-others",
    responses=PAGED,
    description="A page of the runs waiting for someone else's approval that this person is part "
    "of, the newest first.",
)
async def home_waiting_on_others(
    principal: CurrentPrincipal,
    home: CurrentHome,
    after: Annotated[str | None, AFTER] = None,
) -> WaitingPage:
    return await home.waiting_on_others(principal, _after(after, (WAITING_LIST,)))


@router.get(
    "/home/following-up",
    responses=PAGED,
    description="A page of this person's own requests to the team, the newest first.",
)
async def home_following_up(
    principal: CurrentPrincipal,
    home: CurrentHome,
    after: Annotated[str | None, AFTER] = None,
) -> FollowingUpPage:
    return await home.following_up(principal, _after(after, (FOLLOWING_UP,)))


@router.get("/templates", responses=SIGNED_IN)
def list_templates(principal: CurrentPrincipal) -> TemplateList:
    return TemplateList(templates=[template_view(t) for t in TEMPLATES.values()])


@router.post("/use-cases", status_code=201, responses=OPERATORS_ONLY)
async def create_use_case(
    body: CreateUseCase, principal: Operator, builder: CurrentBuilder
) -> UseCaseCreated:
    template = TEMPLATES.get(body.template)
    if template is None:
        raise HTTPException(
            422, [{"loc": ["body", "template"], "msg": f"Unknown template {body.template!r}"}]
        )
    raise HTTPException(
        422, [{"loc": ["body", "template"], "msg": NOT_OFFERED.get(template.key, "Not offered")}]
    )


NO_BODY = StartRunIn()
"""What a start with no body means: Run now or a check, not a test."""


@router.get("/use-cases", responses=SIGNED_IN)
async def list_use_cases(principal: CurrentPrincipal, builder: CurrentBuilder) -> UseCaseList:
    return await builder.list_use_cases(principal)


@router.post("/use-cases/suggest", responses=SIGNED_IN)
def suggest_template(
    body: SuggestIn, principal: CurrentPrincipal, builder: CurrentBuilder
) -> SuggestOut:
    return builder.suggest(body.text)


@router.get("/use-cases/{use_case_id}", responses={**SIGNED_IN, 404: NOT_FOUND})
async def get_use_case(
    use_case_id: str, principal: CurrentPrincipal, builder: CurrentBuilder
) -> UseCaseView:
    view = await builder.get_use_case(use_case_id, principal)
    if view is None:
        raise HTTPException(404, NO_SUCH)
    return view


@router.get(
    "/use-cases/{use_case_id}/simulation",
    responses={**SIGNED_IN, 404: NOT_FOUND},
    description="The current version tried on practice copies, by its digest (ADR 0054), for "
    "a workflow the Planner built from our blocks. Its try starts where the safety checker "
    "grades the version, never here: this only reads. simulation is null when the version has "
    "nothing to try. A simulation is not a run: it is never in Recent runs or the activity log, "
    "a pass turns nothing on, and Turn on still runs the real check.",
)
async def get_use_case_simulation(
    use_case_id: str, principal: CurrentPrincipal, simulations: CurrentUseCaseSimulations
) -> UseCaseSimulationView:
    view = await simulations.view(use_case_id, principal)
    if view is None:
        raise HTTPException(404, NO_SUCH)
    return view


@router.post(
    "/use-cases/{use_case_id}/simulation",
    responses={**OPERATORS_ONLY, 404: NOT_FOUND, 409: error_response(SIMULATING)},
    description="Tries the current version on practice copies again, once it was never tried, "
    "its last try wasn't run or it didn't finish, and a draft's once its try finished too. It "
    "answers at once with the simulation running. 409, with words to show, where there is no "
    "simulation n8n, while it is being tried, when it has nothing to try, while a deploy of the "
    "draft is on its way or once its deploy's check failed, or when the version named is not "
    "the current one.",
)
async def simulate_use_case_again(
    use_case_id: str,
    body: UseCaseSimulationIn,
    principal: Operator,
    simulations: CurrentUseCaseSimulations,
) -> UseCaseSimulationView:
    match await simulations.again(use_case_id, principal, body.version):
        case None:
            raise HTTPException(404, NO_SUCH)
        case NotTried(words):
            raise HTTPException(409, words)
        case UseCaseSimulationView() as view:
            return view


@router.post(
    "/use-cases/{use_case_id}/runs",
    status_code=201,
    responses={
        **OPERATORS_ONLY,
        200: {"model": RunStarted, "description": "This Idempotency-Key started the run before"},
        404: NOT_FOUND,
        409: error_response(
            "The watchlist is empty, so there is nothing to check, an agent use case has no "
            "AI model connected, the workflow is paused, or it is a draft and this is not a "
            "check. A draft in the platform's n8n has no check but its deploy's. A "
            "check also waits while someone holds the workflow in n8n, or while its n8n draft has "
            "a block the platform can't check. Neither starts a workflow with no Start from the "
            "Portal block"
        ),
    },
    description="Starts a run. On a draft only a check starts, and it stops at the approval "
    "gate: it asks nobody for approval and writes nothing (ADR 0044).",
)
async def start_run(
    use_case_id: str,
    principal: Operator,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    builder: CurrentBuilder,
    response: Response,
    body: Annotated[StartRunIn, Body()] = NO_BODY,
) -> RunStarted:
    started = await builder.start_run(
        UseCaseId(use_case_id), principal, idempotency_key, test=body.test
    )
    if started is None:
        raise HTTPException(404, NO_SUCH)
    if isinstance(started, NothingToCheck):
        raise HTTPException(409, "The watchlist is empty. Add software before starting a check.")
    if isinstance(started, NoModelToRun):
        raise HTTPException(409, NO_MODEL_TO_RUN)
    if isinstance(started, UseCasePaused):
        raise HTTPException(409, "This workflow is paused. Resume it to start a run.")
    if isinstance(started, TurnedOff):
        raise HTTPException(409, TURNED_OFF)
    if isinstance(started, NotOnYet):
        raise HTTPException(409, NOT_ON_YET)
    if isinstance(started, NotMovedYet | NoTestRun):
        raise HTTPException(409, started.words)
    if isinstance(started, NoStart):
        raise HTTPException(409, NO_START)
    if not started.created:
        response.status_code = 200
    return RunStarted(run_id=started.run_id, events_url=f"/api/v1/runs/{started.run_id}/events")


@router.get("/tools", responses=SIGNED_IN)
def list_tools(principal: CurrentPrincipal, builder: CurrentBuilder) -> ToolList:
    return builder.tools()


@router.get("/agent-cards", responses=SIGNED_IN)
async def list_agent_cards(principal: CurrentPrincipal, builder: CurrentBuilder) -> CardList:
    return await builder.list_cards()


@router.post(
    "/agent-cards/check",
    description="Checks a card without saving it, for the editor to call as the Operator types.",
    responses=SIGNED_IN,
)
def check_agent_card(
    body: CardDefinition, principal: CurrentPrincipal, builder: CurrentBuilder
) -> CardChecked:
    return builder.check_card(body)


@router.get("/agent-cards/{card_id}", responses={**SIGNED_IN, 404: CARD_NOT_FOUND})
async def get_agent_card(
    card_id: str, principal: CurrentPrincipal, builder: CurrentBuilder
) -> CardView:
    card = await builder.get_card(card_id)
    if card is None:
        raise HTTPException(404, "No such agent")
    return card


@router.post(
    "/agent-cards",
    status_code=201,
    response_model=CardView,
    responses={
        **OPERATORS_ONLY,
        422: {"model": CardRefused, "description": "The card has problems, so it was not saved"},
    },
)
async def create_agent_card(
    body: CardDefinition, principal: Operator, builder: CurrentBuilder
) -> CardView | JSONResponse:
    match await builder.create_card(principal, body):
        case CardView() as card:
            return card
        case CardsRefused(refused):
            return JSONResponse(status_code=422, content=refused.model_dump(mode="json"))


@router.put(
    "/agent-cards/{card_id}",
    response_model=CardView,
    description="Saves the next version of a card. Use cases made before keep the version they "
    "were made with.",
    responses={
        **OPERATORS_ONLY,
        404: CARD_NOT_FOUND,
        409: error_response("Starter agents cannot be changed. Copy it instead."),
        422: {"model": CardRefused, "description": "The card has problems, so it was not saved"},
    },
)
async def update_agent_card(
    card_id: str, body: CardDefinition, principal: Operator, builder: CurrentBuilder
) -> CardView | JSONResponse:
    match await builder.update_card(principal, card_id, body):
        case CardView() as card:
            return card
        case CardsRefused(refused):
            return JSONResponse(status_code=422, content=refused.model_dump(mode="json"))
        case NoSuchCard():
            raise HTTPException(404, "No such agent")
        case StarterCard():
            raise HTTPException(409, "Starter agents cannot be changed. Copy it instead.")


@router.post(
    "/builder/plan",
    description="The Planner reads the task and picks saved agents, or drafts a new one. "
    "Nothing is saved.",
    responses={
        **OPERATORS_ONLY,
        409: error_response(NO_MODEL),
        503: error_response("The agent runtime did not answer"),
    },
)
async def plan_task(body: PlanIn, principal: Operator, builder: CurrentBuilder) -> PlanOut:
    planned = await builder.plan(body.task)
    match planned:
        case NoModelConnected():
            raise HTTPException(409, NO_MODEL)
        case RuntimeNotAnswering():
            raise HTTPException(503, "The agent runtime did not answer. Try again in a minute.")
        case _:
            return planned


@router.post(
    "/agent-use-cases",
    status_code=201,
    responses=OPERATORS_ONLY,
    description="Sets up an agent use case, on unless the body says on: false. A draft never "
    "runs on its schedule until an Operator turns it on (ADR 0044).",
)
async def create_agent_use_case(
    body: CreateAgentUseCase, principal: Operator, builder: CurrentBuilder
) -> UseCaseCreated:
    match await builder.create_agent_use_case(principal, body):
        case UseCaseCreated() as created:
            return created
        case AgentUseCaseRefused(errors):
            raise HTTPException(
                422, [{"loc": list(where), "msg": message} for where, message in errors]
            )
        case DraftRefused(findings):
            raise HTTPException(
                422, [{"loc": ["body"], "msg": finding.text} for finding in findings]
            )
        case N8nNotReady(detail):
            raise HTTPException(503, detail)
