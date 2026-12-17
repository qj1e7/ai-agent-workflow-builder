"""The practice Jira's routes (ADR 0035).

Under /practice-jira it answers the part of Jira's REST API the platform uses, as Data Center
(/rest/api/2) and as Cloud (/rest/api/3), so the one Jira adapter calls it exactly as it calls a
real Jira. Those routes are Jira's API, not ours, so they stay out of our OpenAPI document.

Under /api/v1/mock-jira are its own pages for the Portal: the list of tickets, and Mark done,
which a person does in Jira's own screens.
"""

import base64
import binascii
import hmac
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from platform_api.auth import OPERATORS_ONLY, SIGNED_IN, CurrentPrincipal
from platform_api.jira_format import from_adf, from_wiki, json_list, json_object, to_adf, to_wiki
from platform_api.practice_jira import createmeta
from platform_api.practice_jira.jql import JqlError, ordered, parse
from platform_api.practice_jira.store import (
    PRACTICE_ACCOUNT,
    PRACTICE_EMAIL,
    PracticeJira,
    PracticeTicket,
)
from platform_api.shared import (
    JIRA_KEY_PATTERN,
    JIRA_PROJECT_PATTERN,
    Principal,
    Role,
    TicketStatus,
)
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter()
API = "/practice-jira/rest/api/{version}"
DONE_TRANSITION = "31"
MAX_RESULTS = 100


def current_practice(request: Request) -> PracticeJira:
    practice: PracticeJira = request.app.state.practice_jira
    return practice


Practice = Annotated[PracticeJira, Depends(current_practice)]


def _errors(status: int, messages: list[str], errors: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"errorMessages": messages, "errors": errors or {}}, status_code=status)


NO_SUCH_ISSUE = "Issue does not exist or you do not have permission to see it."


def _no_such_issue() -> JSONResponse:
    return _errors(404, [NO_SUCH_ISSUE])


type Account = Literal["platform", "reader"]


def _signed_in(practice: PracticeJira, header: str) -> Account | None:
    """The platform's own account, or the second one, which may only browse."""
    scheme, _, value = header.partition(" ")
    match scheme.lower():
        case "bearer":
            token = value.strip()
        case "basic":
            try:
                _, _, token = base64.b64decode(value.strip(), validate=True).decode().partition(":")
            except binascii.Error, UnicodeDecodeError:
                return None
        case _:
            return None
    if not token:
        return None
    if hmac.compare_digest(token.encode(), practice.token.encode()):
        return "platform"
    reader = practice.reader_token
    if reader is not None and hmac.compare_digest(token.encode(), reader.encode()):
        return "reader"
    return None


def _browses(request: Request) -> bool:
    return request.method == "GET" or request.url.path.endswith(("/search", "/search/jql"))


def _gate(
    request: Request, practice: PracticeJira, version: str, stranger: JSONResponse | None = None
) -> JSONResponse | None:
    """What every REST call meets first: a failure a test asked for, the API version, sign-in.

    `stranger` is what Cloud answers somebody who isn't signed in, on a call Cloud lets anyone
    make. A wrong key gets the same answer there, where Data Center says 401 (issue #341)."""
    failure = practice.take_failure()
    if failure is not None:
        headers = {} if failure.retry_after is None else {"Retry-After": str(failure.retry_after)}
        response = _errors(failure.status, ["The practice Jira was told to fail this call."])
        response.headers.update(headers)
        return response
    if not practice.answering:
        return _errors(503, ["The practice Jira is switched off."])
    if version not in {"2", "3"}:
        return _errors(404, ["No such API version."])
    header = request.headers.get("authorization", "")
    if version == "3" and header.lower().startswith("bearer "):
        return JSONResponse(
            {"error": "Failed to parse Connect Session Auth Token"}, status_code=403
        )
    account = _signed_in(practice, header)
    if account is None:
        if version == "3" and stranger is not None:
            return stranger
        return _errors(
            401, ["You are not authenticated. Authentication required to perform this operation."]
        )
    if account == "reader" and not _browses(request):
        return _errors(403, ["You do not have permission to do this."])
    practice.calls.append(f"{request.method} {request.url.path.removeprefix('/practice-jira')}")
    return None


def _stamp(at: datetime | None) -> str | None:
    if at is None:
        return None
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond // 1000:03d}" + at.strftime("%z")


def _category(status: TicketStatus) -> dict[str, Any]:
    if status == "Done":
        return {"id": 3, "key": "done", "name": "Done", "colorName": "green"}
    return {"id": 2, "key": "new", "name": "To Do", "colorName": "blue-gray"}


def _account(version: str, account: str) -> dict[str, Any]:
    """A user as Jira shows one: Cloud names it by accountId, Data Center by name and key."""
    shown = {"displayName": account, "active": True}
    if version == "3":
        return {"accountId": account, **shown}
    return {"name": account, "key": account, **shown}


def _issue(request: Request, version: str, ticket: PracticeTicket) -> dict[str, Any]:
    description: object
    if not ticket.body:
        description = None
    elif version == "3":
        description = to_adf(ticket.body)
    else:
        description = to_wiki(ticket.body)
    api = str(request.base_url).rstrip("/") + f"/practice-jira/rest/api/{version}"
    return {
        "id": str(ticket.number),
        "key": ticket.key,
        "self": f"{api}/issue/{ticket.number}",
        "fields": {
            "summary": ticket.title,
            "description": description,
            "project": {"id": ticket.project, "key": ticket.project, "name": ticket.project},
            "issuetype": {"name": ticket.issue_type},
            "labels": list(ticket.labels),
            "creator": None if ticket.creator is None else _account(version, ticket.creator),
            "reporter": None if ticket.creator is None else _account(version, ticket.creator),
            "assignee": None if ticket.assignee is None else _account(version, ticket.assignee),
            "status": {"name": ticket.status, "statusCategory": _category(ticket.status)},
            "resolution": None if ticket.done_at is None else {"name": "Done"},
            "created": _stamp(ticket.created_at),
            "updated": _stamp(ticket.updated_at),
            "resolutiondate": _stamp(ticket.done_at),
            "statuscategorychangedate": _stamp(ticket.done_at or ticket.created_at),
        },
    }


@router.post(API + "/issue", include_in_schema=False)
async def create_issue(version: str, request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, version)) is not None:
        return refused
    body = await _json(request)
    if body is None:
        return _errors(400, ["The request body is not JSON."])
    if not isinstance(json_object(body).get("fields"), dict):
        return _errors(400, ["The request needs fields."])
    fields = json_object(json_object(body).get("fields"))
    problems: dict[str, str] = {}
    project = json_object(fields.get("project")).get("key")
    if not isinstance(project, str) or not _exists(practice, project):
        problems["project"] = "valid project is required"
        project = ""
    summary = fields.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        problems["summary"] = "You must specify a summary of the issue."
        summary = ""
    elif "\n" in summary or "\r" in summary or len(summary) > 255:
        problems["summary"] = "Summary must be one line of less than 255 characters."
    issue_type = json_object(fields.get("issuetype")).get("name")
    if not isinstance(issue_type, str) or not issue_type:
        problems["issuetype"] = "issue type is required"
        issue_type = ""
    raw_labels = fields.get("labels", [])
    listed = json_list(raw_labels)
    labels = [label for label in listed if isinstance(label, str)]
    whole = isinstance(raw_labels, list) and len(labels) == len(listed)
    if not whole or not all(label and " " not in label and len(label) <= 255 for label in labels):
        problems["labels"] = "A label must be one word of 255 characters or fewer."
    description = fields.get("description")
    if version == "3":
        if description is not None and json_object(description).get("type") != "doc":
            problems["description"] = "Operation value must be an Atlassian Document."
        text = from_adf(description)
    else:
        if description is not None and not isinstance(description, str):
            problems["description"] = "Operation value must be a string."
        text = from_wiki(description)
    if not problems:
        problems = _off_the_screen(practice, version, project, issue_type, fields)
    if problems:
        # Cloud names a field the create left out in errorMessages, and any other in errors.
        left_out = [name for name in problems if version == "3" and name not in fields]
        named = {name: said for name, said in problems.items() if name not in left_out}
        return _errors(400, [f"Field '{name}' is required" for name in left_out], named)
    ticket = await practice.create(project, summary, text, labels, issue_type)
    issue = _issue(request, version, ticket)
    return JSONResponse(
        {"id": issue["id"], "key": issue["key"], "self": issue["self"]}, status_code=201
    )


FILLED_BY_JIRA = frozenset({"reporter"})
"""A field Jira fills with the account making the ticket when a create leaves it out."""


def _flavor(version: str) -> createmeta.Flavor:
    return "cloud" if version == "3" else "datacenter"


def _off_the_screen(
    practice: PracticeJira, version: str, project: str, issue_type: str, sent: Mapping[str, object]
) -> dict[str, str]:
    """What Jira says about a create that doesn't fit the project's create screen: an issue type
    the project lacks, a field that is not on the screen, or a required field left out."""
    flavor = _flavor(version)
    found = next(
        (t for t in practice.issue_types(flavor, project) if t["name"] == issue_type), None
    )
    if found is None:
        return {"issuetype": "Specify a valid issue type"}
    screen = {field["fieldId"]: field for field in practice.fields(flavor, project, found)}
    problems = {
        name: f"Field '{name}' cannot be set. It is not on the appropriate screen, or unknown."
        for name in sent
        if name not in screen
    }
    for field_id, field in screen.items():
        needed = field.get("required") is True and field.get("hasDefaultValue") is not True
        if needed and field_id not in sent and field_id not in FILLED_BY_JIRA:
            problems[field_id] = f"{field.get('name') or field_id} is required."
    return problems


def _older_than_createmeta(practice: PracticeJira, version: str) -> bool:
    """Whether the practice Jira plays a Data Center older than 8.4, which has no createmeta for
    one issue type."""
    numbers = [int(n) for n in (practice.server_version or "").split(".")[:2] if n.isdigit()]
    return version == "2" and len(numbers) == 2 and (numbers[0], numbers[1]) < (8, 4)


def _paging(request: Request, version: str, practice: PracticeJira) -> tuple[int, int] | Response:
    try:
        start = int(request.query_params.get("startAt", "0"))
        size = int(request.query_params.get("maxResults", "50"))
    except ValueError:
        return _errors(400, ["startAt and maxResults must be whole numbers."])
    if start < 0 or size < 0:
        return _errors(400, ["startAt and maxResults may not be below 0."])
    if version == "3" and size > 200:
        return _errors(400, ["Parameter 'maxResults' must not exceed the limit '200'"])
    if practice.createmeta_page_limit is not None:
        size = min(size, practice.createmeta_page_limit)
    return start, size


def _sent(answer: createmeta.Answer) -> JSONResponse:
    return JSONResponse(dict(answer.body), status_code=answer.status)


def _exists(practice: PracticeJira, project: str) -> bool:
    """Every project whose key Jira would allow exists, but those a test took away."""
    return (
        JIRA_PROJECT_PATTERN.match(project) is not None and project not in practice.dropped_projects
    )


def _reader(request: Request, practice: PracticeJira) -> bool:
    return _signed_in(practice, request.headers.get("authorization", "")) == "reader"


@router.get(API + "/issue/createmeta/{project}/issuetypes", include_in_schema=False)
async def createmeta_issue_types(
    version: str, project: str, request: Request, practice: Practice
) -> Response:
    """The issue types the account may create in the project, a page at a time (ADR 0067)."""
    stranger = _sent(createmeta.sample("cloud").unknown_project)
    if (refused := _gate(request, practice, version, stranger)) is not None:
        return refused
    if _older_than_createmeta(practice, version):
        return Response(status_code=404)
    paging = _paging(request, version, practice)
    if isinstance(paging, Response):
        return paging
    sample = createmeta.sample(_flavor(version))
    if _reader(request, practice):
        return _sent(sample.browse_only_issue_types)
    if not _exists(practice, project):
        return _sent(sample.unknown_project)
    listed = practice.issue_types(_flavor(version), project)
    return JSONResponse(createmeta.page(sample.issue_types.body, listed, *paging))


@router.get(API + "/issue/createmeta/{project}/issuetypes/{issue_type_id}", include_in_schema=False)
async def createmeta_fields(
    version: str, project: str, issue_type_id: str, request: Request, practice: Practice
) -> Response:
    """The project's create screen for one issue type, a page at a time (ADR 0067)."""
    stranger = _sent(createmeta.sample("cloud").unknown_project)
    if (refused := _gate(request, practice, version, stranger)) is not None:
        return refused
    if _older_than_createmeta(practice, version):
        return Response(status_code=404)
    paging = _paging(request, version, practice)
    if isinstance(paging, Response):
        return paging
    flavor = _flavor(version)
    sample = createmeta.sample(flavor)
    if _reader(request, practice):
        return _sent(sample.browse_only_fields)
    listed = practice.issue_types(flavor, project) if _exists(practice, project) else []
    found = next((t for t in listed if t.get("id") == issue_type_id), None)
    if found is None:
        return _sent(sample.unknown_project)
    screen = practice.fields(flavor, project, found)
    return JSONResponse(createmeta.page(sample.fields_of(found).body, screen, *paging))


@router.get(API + "/serverInfo", include_in_schema=False)
async def server_info(version: str, request: Request, practice: Practice) -> Response:
    """Data Center's version, from the sample, or the one a test set."""
    if (refused := _gate(request, practice, version)) is not None:
        return refused
    info = createmeta.sample("datacenter").server_info
    if version != "2" or info is None:
        return _errors(404, ["The practice Jira answers serverInfo only as Data Center."])
    answer = dict(info)
    if practice.server_version is not None:
        answer["version"] = practice.server_version
        answer["versionNumbers"] = [
            int(n) for n in practice.server_version.split(".") if n.isdigit()
        ]
    return JSONResponse(answer)


@router.get(API + "/issue/{key}", include_in_schema=False)
async def get_issue(version: str, key: str, request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, version, _no_such_issue())) is not None:
        return refused
    ticket = await practice.get(key.upper())
    if ticket is None:
        return _no_such_issue()
    return JSONResponse(_issue(request, version, ticket))


async def _search(
    request: Request, practice: PracticeJira, version: str, jql: str, max_results: int
) -> dict[str, Any] | JSONResponse:
    try:
        query = parse(jql, practice.time_zone, practice.now())
    except JqlError as error:
        return _errors(400, [str(error)])
    tickets = await practice.newest_first()
    known = {ticket.key for ticket in tickets}
    if version == "3" and query.by_word:
        tickets = practice.indexed(tickets)
    for key in query.keys:
        if JIRA_KEY_PATTERN.match(key) is None:
            return _errors(400, [f"The issue key '{key}' for field 'key' is invalid."])
        if key not in known:
            return _errors(400, [f"An issue with key '{key}' does not exist for field 'key'."])
    found = ordered([t for t in tickets if query.where(t)], query)
    limit = max(0, min(max_results, MAX_RESULTS))
    return {
        "total": len(found),
        "issues": [_issue(request, version, ticket) for ticket in found[:limit]],
    }


async def _json(request: Request) -> object | None:
    try:
        body: object = await request.json()
    except ValueError:
        return None
    return body


async def _search_params(request: Request) -> tuple[str, int] | JSONResponse:
    if request.method == "POST":
        body = await _json(request)
        given = json_object(body)
        if not isinstance(body, dict):
            return _errors(400, ["The request body is not a JSON object."])
        jql: object = given.get("jql", "")
        wanted: object = given.get("maxResults", 50)
    else:
        jql = request.query_params.get("jql", "")
        wanted = request.query_params.get("maxResults", "50")
    if not isinstance(wanted, int | str):
        return _errors(400, ["maxResults must be a number."])
    try:
        return str(jql), int(wanted)
    except ValueError:
        return _errors(400, ["maxResults must be a number."])


@router.api_route(
    "/practice-jira/rest/api/2/search", methods=["GET", "POST"], include_in_schema=False
)
async def search_datacenter(request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, "2")) is not None:
        return refused
    params = await _search_params(request)
    if isinstance(params, JSONResponse):
        return params
    answer = await _search(request, practice, "2", *params)
    if isinstance(answer, JSONResponse):
        return answer
    return JSONResponse({"startAt": 0, "maxResults": params[1], **answer})


@router.api_route(
    "/practice-jira/rest/api/3/search/jql", methods=["GET", "POST"], include_in_schema=False
)
async def search_cloud(request: Request, practice: Practice) -> Response:
    stranger = JSONResponse({"issues": [], "isLast": True})
    if (refused := _gate(request, practice, "3", stranger)) is not None:
        return refused
    params = await _search_params(request)
    if isinstance(params, JSONResponse):
        return params
    answer = await _search(request, practice, "3", *params)
    if isinstance(answer, JSONResponse):
        return answer
    return JSONResponse(
        {"issues": answer["issues"], "isLast": answer["total"] <= len(answer["issues"])}
    )


@router.api_route(
    "/practice-jira/rest/api/3/search", methods=["GET", "POST"], include_in_schema=False
)
async def search_cloud_retired(request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, "3")) is not None:
        return refused
    return _errors(
        410,
        ["The requested API has been removed. Please migrate to the /rest/api/3/search/jql API."],
    )


def _transitions() -> dict[str, Any]:
    return {
        "expand": "transitions",
        "transitions": [
            {
                "id": DONE_TRANSITION,
                "name": "Done",
                "to": {"name": "Done", "statusCategory": _category("Done")},
            }
        ],
    }


@router.get(API + "/issue/{key}/transitions", include_in_schema=False)
async def list_transitions(
    version: str, key: str, request: Request, practice: Practice
) -> Response:
    if (refused := _gate(request, practice, version, _no_such_issue())) is not None:
        return refused
    if await practice.get(key.upper()) is None:
        return _no_such_issue()
    return JSONResponse(_transitions())


@router.post(API + "/issue/{key}/transitions", include_in_schema=False)
async def make_transition(version: str, key: str, request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, version, _no_such_issue())) is not None:
        return refused
    body = await _json(request)
    wanted = json_object(json_object(body).get("transition")).get("id")
    if await practice.get(key.upper()) is None:
        return _no_such_issue()
    if str(wanted) != DONE_TRANSITION:
        return _errors(400, [f"Transition id '{wanted}' is not valid for this issue."])
    await practice.mark_done(key.upper())
    return Response(status_code=204)


PERMISSIONS = (
    "BROWSE_PROJECTS",
    "CREATE_ISSUES",
    "EDIT_ISSUES",
    "TRANSITION_ISSUES",
    "ADD_COMMENTS",
    "ADMINISTER_PROJECTS",
    "USER_PICKER",
)
"""The practice Jira's permissions, enough for both its accounts to answer what they may do."""


@router.get(API + "/permissions", include_in_schema=False)
async def all_permissions(version: str, request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, version)) is not None:
        return refused
    listed = {name: {"key": name, "name": name.replace("_", " ").title()} for name in PERMISSIONS}
    return JSONResponse({"permissions": listed})


@router.get(API + "/mypermissions", include_in_schema=False)
async def my_permissions(version: str, request: Request, practice: Practice) -> Response:
    """Whether the account may do each thing asked about, in any project, as Jira answers with
    no project named. The platform's account may do everything; the second may only browse."""
    if (refused := _gate(request, practice, version)) is not None:
        return refused
    asked = [p for p in request.query_params.get("permissions", "").split(",") if p]
    if not asked:
        return _errors(400, ["The permissions query parameter is required."])
    platform = _signed_in(practice, request.headers.get("authorization", "")) == "platform"
    held = {
        name: {
            "id": str(number),
            "key": name,
            "name": name.replace("_", " ").title(),
            "type": "PROJECT",
            "havePermission": platform or name in ("BROWSE_PROJECTS", "USER_PICKER"),
        }
        for number, name in enumerate(asked, start=1)
    }
    return JSONResponse({"permissions": held})


@router.get(API + "/myself", include_in_schema=False)
async def myself(version: str, request: Request, practice: Practice) -> Response:
    """The account the token signs in as. Every token the practice Jira accepts is the
    platform's own account."""
    if (refused := _gate(request, practice, version)) is not None:
        return refused
    return JSONResponse(
        {
            **_account(version, PRACTICE_ACCOUNT),
            "emailAddress": PRACTICE_EMAIL,
            "timeZone": practice.time_zone,
        }
    )


@router.get(API + "/project", include_in_schema=False)
async def list_projects(version: str, request: Request, practice: Practice) -> Response:
    if (refused := _gate(request, practice, version, JSONResponse([]))) is not None:
        return refused
    listed = [{"id": key, "key": key, "name": key} for key in await practice.projects()]
    return JSONResponse(listed)


@router.get(API + "/project/{key}", include_in_schema=False)
async def get_project(version: str, key: str, request: Request, practice: Practice) -> Response:
    """The practice Jira has every project whose key Jira would allow."""
    unknown = _errors(404, [f"No project could be found with key '{key}'."])
    if (refused := _gate(request, practice, version, unknown)) is not None:
        return refused
    if not _exists(practice, key):
        return unknown
    return JSONResponse({"id": key, "key": key, "name": key})


@router.get("/practice-jira/browse/{key}", include_in_schema=False)
async def browse(key: str, practice: Practice) -> Response:
    """Where a person opens a ticket: the Portal's Practice Jira page."""
    return RedirectResponse(f"{practice.portal_url}/jira/{quote(key, safe='')}", status_code=302)


class MockJiraTicket(WireModel):
    key: str
    project: str
    title: str
    body: str
    created_at: datetime
    run_id: str | None
    proposal_id: str | None
    status: TicketStatus
    done_at: datetime | None


class MockJiraTickets(WireModel):
    tickets: list[MockJiraTicket]


def mock_jira_ticket(ticket: PracticeTicket) -> MockJiraTicket:
    return MockJiraTicket(
        key=ticket.key,
        project=ticket.project,
        title=ticket.title,
        body=ticket.body,
        created_at=ticket.created_at,
        run_id=ticket.run_id,
        proposal_id=ticket.proposal_id,
        status=ticket.status,
        done_at=ticket.done_at,
    )


def _operator(principal: CurrentPrincipal) -> Principal:
    if Role.OPERATOR not in principal.roles:
        raise HTTPException(
            status_code=403, detail="Only an Operator can do this. Ask an Operator on the team."
        )
    return principal


@router.get("/api/v1/mock-jira/tickets", tags=["stubs"], responses=SIGNED_IN)
async def list_mock_jira_tickets(
    principal: CurrentPrincipal, practice: Practice
) -> MockJiraTickets:
    return MockJiraTickets(tickets=[mock_jira_ticket(t) for t in await practice.tickets()])


@router.post(
    "/api/v1/mock-jira/tickets/{key}/done",
    tags=["stubs"],
    description=(
        "Marks a practice Jira ticket Done, as a person would in Jira. The watchlist then "
        "moves our version to the version the ticket named, so only an Operator may do it. "
        "Marking a Done ticket again changes nothing."
    ),
    responses={**OPERATORS_ONLY, 404: error_response("No such ticket")},
)
async def mark_mock_jira_ticket_done(
    key: str, principal: Annotated[Principal, Depends(_operator)], practice: Practice
) -> MockJiraTicket:
    ticket = await practice.mark_done(key)
    if ticket is None:
        raise HTTPException(status_code=404, detail="No such ticket")
    return mock_jira_ticket(ticket)


class AnsweringIn(WireIn):
    answering: bool


class Answering(WireModel):
    answering: bool


dev_router = APIRouter(tags=["dev"])


@dev_router.post(
    "/api/v1/dev/practice-jira/answering",
    description=(
        "Dev sign-in only. Turns the practice Jira's answers off and on, so a browser lane or a "
        "test can show a connection that is not working right now, and its recovery. Only an "
        "Operator may use it."
    ),
    responses=OPERATORS_ONLY,
    include_in_schema=False,
)
async def set_practice_jira_answering(
    body: AnsweringIn, principal: Annotated[Principal, Depends(_operator)], practice: Practice
) -> Answering:
    practice.answering = body.answering
    return Answering(answering=practice.answering)


type FieldChange = Literal[
    "required", "required_with_default", "off_screen", "issue_type_dropped", "reset"
]
_FIELD_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}\Z")
_ISSUE_TYPE = re.compile(r"^[^\x00-\x1f]{1,60}\Z")


class PracticeFieldsIn(WireIn):
    change: FieldChange
    project: str | None = None
    issue_type: str | None = None
    field: str | None = None


def _wrong(detail: str) -> HTTPException:
    return HTTPException(status_code=422, detail=detail)


@dev_router.post(
    "/api/v1/dev/practice-jira/fields",
    description=(
        "Dev sign-in only. Changes a project's create screen in the practice Jira, so a browser "
        "lane can show a write that no longer fits (ADR 0067): a field made required, with or "
        "without a default, a field taken off the screen, an issue type dropped, or all of it "
        "put back. Only an Operator may use it."
    ),
    responses=OPERATORS_ONLY,
    status_code=204,
    response_class=Response,
    include_in_schema=False,
)
async def change_practice_jira_fields(
    body: PracticeFieldsIn, principal: Annotated[Principal, Depends(_operator)], practice: Practice
) -> None:
    if body.change == "reset":
        practice.reset_fields()
        return
    if body.project is None or JIRA_PROJECT_PATTERN.match(body.project) is None:
        raise _wrong("project must be a Jira project key, such as MOCK.")
    if body.issue_type is None or _ISSUE_TYPE.match(body.issue_type) is None:
        raise _wrong("issue_type must be an issue type name of 60 characters or fewer.")
    if body.change == "issue_type_dropped":
        practice.drop_issue_type(body.project, body.issue_type)
        return
    if body.field is None or _FIELD_ID.match(body.field) is None:
        raise _wrong("field must be a Jira field id, such as components or customfield_10050.")
    if body.change == "off_screen":
        practice.off_screen(body.project, body.issue_type, body.field)
    else:
        default = body.change == "required_with_default"
        practice.require_field(body.project, body.issue_type, body.field, default=default)
