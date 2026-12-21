"""The one Jira adapter (ADR 0035). It speaks Jira's REST API, Data Center's v2 or Cloud's v3.

The same code talks to a real Jira and to the practice Jira, over HTTP, so the practice copy
proves the adapter that a move to the real Jira will use.
"""

import asyncio
import base64
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Final, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from platform_api.jira_format import from_adf, from_wiki, json_list, json_object, to_adf, to_wiki
from platform_api.orchestration.jira import (
    CreateMeta,
    CreateMetaResult,
    IssueSearch,
    JiraFlavor,
    JiraIssue,
    JiraNotSent,
    JiraProject,
    JiraRefused,
    JiraUnavailable,
    JiraUnreached,
    MetaAddressRefused,
    MetaField,
    MetaForbidden,
    MetaGone,
    MetaIssueType,
    MetaNoAnswer,
    MetaNotOffered,
    MetaRefused,
    NewIssue,
    SearchResult,
    TicketStatus,
    jira_summary,
)
from platform_api.orchestration.platform_addresses import AddressRefused

type Sleep = Callable[[float], Awaitable[None]]
type JiraReach = Literal["working", "token_refused", "address_refused", "not_answering"]

ADDRESS_REFUSED: Final = "Jira’s address on Settings, Systems can’t be used. {why}"
ATTEMPTS: Final = 3
"""Each call is tried at most three times when Jira is busy or down."""
MAX_WAIT_SECONDS: Final = 5.0
"""The longest the adapter waits between tries, whatever Retry-After asks. Three tries of up to
10 seconds and two waits can take 40 seconds, so a write's connector call has its own deadline
(CONNECTOR_DEADLINE, 20 seconds), well inside the gateway's 30 second in-flight timeout."""
FIELDS: Final = (
    "summary,description,status,project,labels,created,updated,resolutiondate,"
    "statuscategorychangedate,creator,issuetype,assignee"
)
KEYS_PER_SEARCH: Final = 50
_RETRY_STATUSES: Final = frozenset({429, 500, 502, 503, 504})
_STRANGERS_STATUSES: Final = frozenset({400, 403, 404})
"""What Cloud may answer a key it doesn't accept, besides a 401."""
_KEY_REFUSED_STATUSES: Final = frozenset({401, 403})
"""What /myself answers a key Jira refuses."""
META_CALL_SECONDS: Final = 3.0
"""The longest one create metadata call may take (ADR 0067). The live check gives up after it."""
META_PAGE_SIZE: Final = 50
"""Jira's default page on both flavors, so every Jira takes it."""
META_MAX_PAGES: Final = 20
"""A Jira still paging after this many pages answers nothing the check can read."""
OLDEST_CREATEMETA: Final = (8, 4)
"""Data Center's create metadata for one issue type came in Jira 8.4."""
_META_LISTS: Final = ("issueTypes", "fields", "values", "results")
"""Where a createmeta page holds its items: Cloud's issueTypes and fields, Data Center's values."""


@dataclass(frozen=True)
class JiraAuth:
    """How the adapter signs in: a Data Center personal access token, sent as Bearer, or a Cloud
    account's email and API token, sent as Basic."""

    header: str

    @classmethod
    def bearer(cls, token: str) -> JiraAuth:
        return cls(f"Bearer {token}")

    @classmethod
    def basic(cls, email: str, token: str) -> JiraAuth:
        return cls("Basic " + base64.b64encode(f"{email}:{token}".encode()).decode())

    @classmethod
    def of(cls, flavor: JiraFlavor, token: str, email: str | None) -> JiraAuth:
        if flavor == "cloud":
            return cls.basic(email or "", token)
        return cls.bearer(token)


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _listed(values: Sequence[str]) -> str:
    return ", ".join(_quoted(value) for value in values)


def _when(text: object) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    for shape in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(text, shape)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


_A_DAY: Final = timedelta(days=1)


def _zone(name: object) -> ZoneInfo | None:
    if not isinstance(name, str) or not name:
        return None
    try:
        return ZoneInfo(name)
    except ValueError, ZoneInfoNotFoundError:
        return None


def _display_name(raw: object) -> str | None:
    name = json_object(raw).get("displayName")
    return name if isinstance(name, str) and name else None


def _moment(at: datetime, zone: ZoneInfo | None, widen: timedelta) -> str:
    """A moment as a quoted JQL date. Without the account's zone it is written in UTC and moved
    by `widen`, a day, which is more than any zone is away from UTC."""
    shown = at.astimezone(zone) if zone else at.astimezone(UTC) + widen
    return _quoted(shown.strftime("%Y-%m-%d %H:%M"))


def _inside(issue: JiraIssue, query: IssueSearch) -> bool:
    """Whether a ticket is inside the dates of a search that Jira read in an unknown zone."""
    if query.done_since is not None and (issue.done_at is None or issue.done_at < query.done_since):
        return False
    if query.created_since is not None and issue.created_at < query.created_since:
        return False
    return query.updated_before is None or issue.updated_at < query.updated_before


def _one_line(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def _body(response: httpx.Response) -> Mapping[str, object]:
    try:
        return json_object(response.json())
    except ValueError:
        return {}


def _messages(response: httpx.Response) -> str:
    """Jira's own words from its error shape, {"errorMessages": [...], "errors": {...}}."""
    body = _body(response)
    parts = [str(message) for message in json_list(body.get("errorMessages")) if message]
    parts.extend(f"{name}: {text}" for name, text in json_object(body.get("errors")).items())
    return _one_line("; ".join(parts), 300)


def _meta_issue_type(raw: object) -> MetaIssueType | None:
    item = json_object(raw)
    id_, name = item.get("id"), item.get("name")
    if isinstance(id_, int) and not isinstance(id_, bool):
        id_ = str(id_)
    if not isinstance(id_, str) or not id_ or not isinstance(name, str):
        return None
    return MetaIssueType(id_, name)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _meta_field(raw: object) -> MetaField | None:
    item = json_object(raw)
    field_id = _text(item.get("fieldId")) or _text(item.get("key"))
    if field_id is None:
        return None
    schema = json_object(item.get("schema"))
    operations = json_list(item.get("operations"))
    return MetaField(
        field_id=field_id,
        name=_text(item.get("name")) or field_id,
        required=item.get("required") is True,
        has_default=item.get("hasDefaultValue") is True,
        operations=tuple(op for op in operations if isinstance(op, str)),
        schema_type=_text(schema.get("type")),
        system=_text(schema.get("system")),
        custom=_text(schema.get("custom")),
    )


def _wait(response: httpx.Response | None) -> float:
    if response is None:
        return 1.0
    raw = response.headers.get("retry-after", "").strip()
    if not raw:
        return 1.0
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = (parsedate_to_datetime(raw) - datetime.now(UTC)).total_seconds()
        except TypeError, ValueError:
            return 1.0
    return min(max(seconds, 0.0), MAX_WAIT_SECONDS)


type MetaFailed = MetaRefused | MetaAddressRefused | MetaForbidden | MetaGone | MetaNoAnswer


class JiraRestAdapter:
    """The JiraPort over Jira's REST API."""

    def __init__(
        self,
        base_url: str,
        flavor: JiraFlavor,
        auth: JiraAuth,
        client: httpx.AsyncClient,
        issue_type: str = "Task",
        browse_url: str | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._base = base_url.rstrip("/")
        self.flavor: JiraFlavor = flavor
        self._auth = auth
        self._client = client
        self._issue_type = issue_type
        self._browse = browse_url or f"{self._base}/browse/{{key}}"
        self._sleep = sleep
        self._api = f"{self._base}/rest/api/{'3' if flavor == 'cloud' else '2'}"
        self._me: str | None = None
        self._zone: ZoneInfo | None = None

    @property
    def auth_header(self) -> str:
        return self._auth.header

    def browse_url(self, key: str) -> str:
        return self._browse.replace("{key}", quote(key, safe=""))

    async def _call(
        self,
        method: str,
        path: str,
        *,
        json: object = None,
        params: Mapping[str, str | int] | None = None,
        repeatable: bool = True,
    ) -> httpx.Response:
        """One call to Jira, and what Jira says of the key when the answer may be a stranger's.

        A write that Jira refused keeps Jira's answer, which names what to fix, unless /myself
        refuses the key. A read with no word on the key fails, as it can be asked again."""
        response = await self._tried(method, path, json=json, params=params, repeatable=repeatable)
        if response.status_code not in _STRANGERS_STATUSES:
            return response
        try:
            problem = await self._key_problem(repeatable=repeatable)
        except JiraUnreached:
            if repeatable:
                raise
            return response
        if problem is None or not (repeatable or problem.status_code in _KEY_REFUSED_STATUSES):
            return response
        return problem

    async def _key_problem(self, *, repeatable: bool = True) -> httpx.Response | None:
        """What /myself answers when it isn't 200, on Cloud.

        Cloud doesn't refuse a wrong or expired key on a call anyone may make. It answers as it
        would a stranger: no such ticket, no projects, or a search that found nothing, with a 200
        (JRACLOUD-97088). Only /myself says 401. So on Cloud an answer that nothing is there
        counts only once /myself has answered. After a write that Jira refused, a /myself that is
        down is asked once, so the refusal gets out inside the connector's deadline."""
        if self.flavor != "cloud":
            return None
        who = await self._tried(
            "GET", "/myself", repeatable=repeatable, attempts=ATTEMPTS if repeatable else 1
        )
        return None if who.status_code == 200 else who

    async def _tried(
        self,
        method: str,
        path: str,
        *,
        json: object = None,
        params: Mapping[str, str | int] | None = None,
        repeatable: bool = True,
        attempts: int = ATTEMPTS,
    ) -> httpx.Response:
        """A busy Jira (429) is always tried again after its Retry-After, as it did not act. A Jira
        that is down or out of reach is tried again only for a call that can safely run twice; a
        create could have been made, so its caller looks first."""
        response: httpx.Response | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = await self._client.request(
                    method,
                    f"{self._api}{path}",
                    json=json,
                    params=params,
                    headers={"Authorization": self._auth.header, "Accept": "application/json"},
                    follow_redirects=False,
                )
            except AddressRefused as refused:
                raise JiraNotSent(ADDRESS_REFUSED.format(why=refused)) from refused
            except httpx.HTTPError as error:
                if not repeatable or attempt == attempts:
                    message = f"Jira could not be reached: {type(error).__name__}."
                    if isinstance(
                        error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
                    ):
                        raise JiraNotSent(message) from error
                    raise JiraUnreached(message) from error
                response = None
                await self._sleep(_wait(None))
                continue
            status = response.status_code
            again = status == 429 or (repeatable and status in _RETRY_STATUSES)
            if not again or attempt == attempts:
                return response
            await self._sleep(_wait(response))
        assert response is not None
        return response

    def _failure(self, response: httpx.Response, doing: str) -> JiraRefused | JiraUnavailable:
        status = response.status_code
        said = _messages(response)
        detail = f" Jira said: {said}" if said else ""
        if status == 401:
            return JiraUnavailable(
                f"Jira refused the token, so it could not {doing}. Replace the Jira token "
                "(JIRA_API_TOKEN), then retry.",
                status,
            )
        if status in {400, 403, 404, 405, 409, 410, 422}:
            return JiraRefused(f"Jira refused to {doing}.{detail}", status)
        return JiraUnavailable(f"Jira could not {doing}.{detail}", status)

    def _account(self, raw: object) -> str | None:
        """A user's id: Cloud's accountId, or Data Center's user name (its key as a fallback)."""
        user = json_object(raw)
        names = ("accountId",) if self.flavor == "cloud" else ("name", "key")
        for name in names:
            value = user.get(name)
            if isinstance(value, str) and value:
                return value
        return None

    async def check(self) -> JiraReach:
        """Asks Jira who the token is, once and with no retry, so the answer is what Jira says
        now. It reads and writes nothing."""
        try:
            response = await self._client.get(
                f"{self._api}/myself",
                headers={"Authorization": self._auth.header, "Accept": "application/json"},
                follow_redirects=False,
            )
        except AddressRefused:
            return "address_refused"
        except httpx.HTTPError, httpx.InvalidURL:
            return "not_answering"
        if response.status_code in _KEY_REFUSED_STATUSES:
            return "token_refused"
        if response.status_code == 200 and self._account(_body(response)) is not None:
            return "working"
        return "not_answering"

    async def create_metadata(
        self,
        project: str,
        issue_type: str,
        *,
        by: Literal["name", "id"] = "name",
        timeout: float = META_CALL_SECONDS,
    ) -> CreateMetaResult:
        """What Jira's create screen asks of a new ticket of this issue type in this project, for
        the live check (ADR 0067). It reads the project's issue types and that issue type's
        fields, every page. Its calls are its own: one try each, no wait for Retry-After, and at
        most `timeout` seconds each. It never raises, and it keeps none of Jira's words. On Cloud,
        a project or issue types that aren't there may mean a refused key (`_key_problem`), so
        /myself is asked too."""
        base = f"/issue/createmeta/{quote(project, safe='')}/issuetypes"
        listed = await self._meta_pages(base, timeout)
        if isinstance(listed, MetaGone) and listed.status == 404 and self.flavor == "datacenter":
            return await self._older_than_createmeta(timeout) or listed
        if self.flavor == "cloud" and (
            listed == [] or isinstance(listed, MetaGone | MetaForbidden)
        ):
            who = await self._meta_call("/myself", {}, timeout)
            if isinstance(who, MetaRefused | MetaForbidden):
                return MetaRefused()
            if isinstance(who, MetaAddressRefused | MetaNoAnswer):
                return who
        if not isinstance(listed, list):
            return listed
        types = tuple(t for raw in listed if (t := _meta_issue_type(raw)) is not None)
        wanted = next((t for t in types if (t.name if by == "name" else t.id) == issue_type), None)
        if wanted is None:
            return CreateMeta(types, None, ())
        fields = await self._meta_pages(f"{base}/{quote(wanted.id, safe='')}", timeout)
        if not isinstance(fields, list):
            return fields
        return CreateMeta(
            types, wanted, tuple(f for raw in fields if (f := _meta_field(raw)) is not None)
        )

    async def _meta_call(
        self, path: str, params: Mapping[str, int], timeout: float
    ) -> Mapping[str, object] | MetaFailed:
        try:
            async with asyncio.timeout(timeout):
                response = await self._client.get(
                    f"{self._api}{path}",
                    params=params,
                    headers={"Authorization": self._auth.header, "Accept": "application/json"},
                    follow_redirects=False,
                    timeout=timeout,
                )
        except TimeoutError, httpx.TimeoutException:
            return MetaNoAnswer("timeout")
        except AddressRefused:
            return MetaAddressRefused()
        except httpx.HTTPError, httpx.InvalidURL:
            return MetaNoAnswer("unreachable")
        status = response.status_code
        if status == 200:
            try:
                body: object = response.json()
            except ValueError:
                return MetaNoAnswer("unreadable", status)
            answer = json_object(body)
            return answer if isinstance(body, dict) else MetaNoAnswer("unreadable", status)
        if status == 401:
            return MetaRefused()
        if status == 403:
            return MetaForbidden()
        if status in {400, 404, 410}:
            return MetaGone(status)
        if status == 429:
            return MetaNoAnswer("busy", status)
        if status >= 500:
            return MetaNoAnswer("down", status)
        return MetaNoAnswer("unreadable", status)

    async def _meta_pages(self, path: str, timeout: float) -> list[object] | MetaFailed:
        """Every item of a paged createmeta answer. Cloud pages by total, Data Center by isLast."""
        items: list[object] = []
        for _ in range(META_MAX_PAGES):
            page = await self._meta_call(
                path, {"startAt": len(items), "maxResults": META_PAGE_SIZE}, timeout
            )
            if not isinstance(page, Mapping):
                return page
            listed = [k for k in _META_LISTS if isinstance(page.get(k), list)]
            chunk = json_list(page[listed[0]]) if listed else None
            if chunk is None:
                return MetaNoAnswer("unreadable", 200)
            items.extend(chunk)
            total = page.get("total")
            last = page.get("isLast", page.get("last"))
            if not chunk or last is True or (isinstance(total, int) and len(items) >= total):
                return items
            if last is None and not isinstance(total, int) and len(chunk) < META_PAGE_SIZE:
                return items
        return MetaNoAnswer("unreadable", 200)

    async def _older_than_createmeta(self, timeout: float) -> MetaNotOffered | None:
        """A Data Center Jira older than 8.4, whose answer to the createmeta call is 404."""
        info = await self._meta_call("/serverInfo", {}, timeout)
        if not isinstance(info, Mapping):
            return None
        numbers = [n for n in json_list(info.get("versionNumbers")) if isinstance(n, int)]
        version = info.get("version")
        if len(numbers) >= 2 and tuple(numbers[:2]) < OLDEST_CREATEMETA:
            return MetaNotOffered(
                version if isinstance(version, str) else ".".join(map(str, numbers))
            )
        return None

    async def whoami(self) -> str:
        """The platform's own Jira account, from Jira's /myself. Asked once."""
        if self._me is None:
            response = await self._tried("GET", "/myself")
            if response.status_code != 200:
                raise self._failure(response, "say which account the token is")
            body = _body(response)
            me = self._account(body)
            if me is None:
                raise JiraUnavailable("Jira gave an account that could not be read.")
            self._me = me
            self._zone = _zone(body.get("timeZone"))
        return self._me

    async def _time_zone(self) -> ZoneInfo | None:
        """The account's time zone, from /myself. Jira reads JQL dates in it."""
        await self.whoami()
        return self._zone

    def _issue(self, raw: object) -> JiraIssue:
        issue = json_object(raw)
        fields = json_object(issue.get("fields"))
        category = json_object(json_object(fields.get("status")).get("statusCategory"))
        done = category.get("key") == "done"
        state: TicketStatus = "Done" if done else "To Do"
        created = _when(fields.get("created"))
        key = issue.get("key")
        if not isinstance(key, str) or created is None:
            raise JiraUnavailable("Jira gave an issue that could not be read.")
        done_at = None
        if done:
            # A Jira workflow may reach Done without setting a resolution.
            done_at = (
                _when(fields.get("resolutiondate"))
                or _when(fields.get("statuscategorychangedate"))
                or _when(fields.get("updated"))
            )
        description = fields.get("description")
        return JiraIssue(
            key=key,
            project=str(json_object(fields.get("project")).get("key", "")),
            title=str(fields.get("summary") or ""),
            body=from_adf(description) if self.flavor == "cloud" else from_wiki(description),
            status=state,
            created_at=created,
            done_at=done_at,
            updated_at=_when(fields.get("updated")) or created,
            labels=tuple(str(label) for label in json_list(fields.get("labels"))),
            # Only the creator says who made a ticket. Anyone allowed to modify the reporter can
            # name any account there, so the reporter proves nothing.
            creator=self._account(fields.get("creator")),
            issue_type=str(json_object(fields.get("issuetype")).get("name") or ""),
            assignee=_display_name(fields.get("assignee")),
        )

    async def create_issue(self, issue: NewIssue) -> str:
        fields: dict[str, Any] = {
            "project": {"key": issue.project},
            "summary": jira_summary(issue.title),
            "issuetype": {"name": self._issue_type},
        }
        if issue.body:
            fields["description"] = (
                to_adf(issue.body) if self.flavor == "cloud" else to_wiki(issue.body)
            )
        if issue.labels:
            fields["labels"] = list(issue.labels)
        response = await self._call("POST", "/issue", json={"fields": fields}, repeatable=False)
        if response.status_code not in {200, 201}:
            raise self._failure(response, "create the ticket")
        key = _body(response).get("key")
        if not isinstance(key, str) or not key.strip():
            raise JiraUnavailable("Jira made the ticket but gave no key that could be read.")
        return key

    async def get_issue(self, key: str) -> JiraIssue | None:
        response = await self._call(
            "GET", f"/issue/{quote(key, safe='')}", params={"fields": FIELDS}
        )
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise self._failure(response, "read the ticket")
        return self._issue(response.json())

    async def projects(self) -> list[JiraProject]:
        """Every project the key can see, as Jira lists them."""
        response = await self._call("GET", "/project")
        if response.status_code != 200:
            raise self._failure(response, "list the projects")
        try:
            body: object = response.json()
        except ValueError:
            body = None
        projects = [json_object(raw) for raw in json_list(body)]
        if not isinstance(body, list):
            raise JiraUnavailable("Jira gave projects that could not be read.")
        if not projects and (problem := await self._key_problem()) is not None:
            raise self._failure(problem, "list the projects")
        return [
            JiraProject(str(project["key"]), str(project["name"]))
            for project in projects
            if isinstance(project.get("key"), str) and isinstance(project.get("name"), str)
        ]

    async def jql(self, jql: str, limit: int) -> SearchResult:
        """The first page of a search. Jira may send fewer tickets than the limit and still have
        more, so `cut_off` is Jira's own word for that: Cloud's isLast, Data Center's total."""
        params: dict[str, str | int] = {"jql": jql, "maxResults": limit, "fields": FIELDS}
        path = "/search/jql" if self.flavor == "cloud" else "/search"
        response = await self._call("GET", path, params=params)
        if response.status_code != 200:
            raise self._failure(response, "search")
        body = _body(response)
        if not isinstance(body.get("issues"), list):
            raise JiraUnavailable("Jira gave search results that could not be read.")
        issues = [self._issue(raw) for raw in json_list(body.get("issues"))]
        if self.flavor == "cloud":
            more = body.get("isLast") is False
            if not issues and not more and (problem := await self._key_problem()) is not None:
                raise self._failure(problem, "search")
            return SearchResult(issues, cut_off=more)
        total = body.get("total")
        return SearchResult(issues, cut_off=isinstance(total, int) and total > len(issues))

    async def search(self, query: IssueSearch) -> SearchResult:
        """Words match as any of them, because Jira's text ~ "a b" may need every word.

        Jira applies every clause before it cuts the list at the limit. The search was cut off
        when Jira says it has more, or when it sends the one ticket more than the limit asked."""
        clauses = [f"project in ({_listed(query.projects)})"]
        if query.words:
            clauses.append("(" + " OR ".join(f"text ~ {_quoted(w)}" for w in query.words) + ")")
        if query.status == "Done":
            clauses.append("statusCategory = Done")
        elif query.status == "To Do":
            clauses.append("statusCategory != Done")
        if query.issue_types:
            clauses.append(f"issuetype in ({_listed(query.issue_types)})")
        dated = (query.done_since, query.created_since, query.updated_before)
        zone = await self._time_zone() if any(at is not None for at in dated) else None
        # Jira reads a date in the account's zone. With no zone, ask a day wider and keep only the
        # tickets inside the moment asked for, after Jira has cut the list.
        if query.done_since is not None:
            clauses.append(f"resolutiondate >= {_moment(query.done_since, zone, -_A_DAY)}")
        if query.created_since is not None:
            clauses.append(f"created >= {_moment(query.created_since, zone, -_A_DAY)}")
        if query.updated_before is not None:
            clauses.append(f"updated < {_moment(query.updated_before, zone, _A_DAY)}")
        page = await self.jql(" AND ".join(clauses) + " ORDER BY created DESC", query.limit + 1)
        found = page.issues if zone else [i for i in page.issues if _inside(i, query)]
        cut_off = page.cut_off or len(page.issues) > query.limit
        return SearchResult(found[: query.limit], cut_off=cut_off)

    async def find_by_label(self, project: str, label: str) -> JiraIssue | None:
        """Recovery needs a unique match, even if Jira returns a shortened first page."""
        jql = f"project = {_quoted(project)} AND labels = {_quoted(label)} ORDER BY created ASC"
        page = await self.jql(jql, 2)
        if page.cut_off or len(page.issues) > 1:
            raise JiraUnavailable("More than one ticket may have this label. Check Jira.")
        return page.issues[0] if page.issues else None

    async def done_tickets(self, keys: Collection[str]) -> Mapping[str, datetime]:
        """Which of these tickets are Done, and when. A key Jira no longer has is skipped: Jira
        refuses a key in (...) search that names one, so those tickets are read one by one."""
        wanted = list(dict.fromkeys(keys))
        done: dict[str, datetime] = {}
        for start in range(0, len(wanted), KEYS_PER_SEARCH):
            left = wanted[start : start + KEYS_PER_SEARCH]
            cut_off = True
            while left and cut_off:
                jql = f"key in ({_listed(left)}) AND statusCategory = Done"
                try:
                    page = await self.jql(jql, len(left))
                except JiraRefused:
                    page = SearchResult(
                        [i for key in left if (i := await self.get_issue(key)) is not None]
                    )
                found = {i.key for i in page.issues} & set(left)
                for issue in page.issues:
                    if issue.status == "Done" and issue.done_at is not None:
                        done[issue.key] = issue.done_at
                left = [key for key in left if key not in found]
                cut_off = page.cut_off and bool(found)
        return done

    async def move_to_done(self, key: str) -> None:
        path = f"/issue/{quote(key, safe='')}/transitions"
        response = await self._call("GET", path)
        if response.status_code != 200:
            raise self._failure(response, "list the ticket’s transitions")
        target: str | None = None
        for item in json_list(_body(response).get("transitions")):
            transition = json_object(item)
            category = json_object(json_object(transition.get("to")).get("statusCategory"))
            if category.get("key") == "done":
                target = str(transition.get("id"))
                break
        if target is None:
            raise JiraRefused(f"Jira offers no transition to Done for {key}.")
        moved = await self._call(
            "POST", path, json={"transition": {"id": target}}, repeatable=False
        )
        if moved.status_code not in {200, 204}:
            raise self._failure(moved, "move the ticket to Done")
