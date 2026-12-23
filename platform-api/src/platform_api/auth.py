import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Annotated, Any, Protocol
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from platform_api.oidc import OidcAuth, OidcAuthenticator, is_trusted_url, origin_of
from platform_api.shared import (
    PERSON_ID_PATTERN,
    TEAM_TIME_ZONE,
    DevIdentity,
    ExternalIdentity,
    Identity,
    Principal,
    Role,
    SeedPerson,
    UserId,
    may_act_as,
    may_change_settings,
)
from platform_api.wire import Responses, WireModel, error_response

log = logging.getLogger(__name__)

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})
# Entra's issuers that serve every tenant at once. A user name is only unique within one tenant.
ANY_TENANT = frozenset({"common", "organizations", "consumers"})


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class DevAuth:
    public_base_url: str


type AuthConfig = DevAuth | OidcAuth


def auth_config(env: Mapping[str, str]) -> AuthConfig:
    match env.get("AUTH_MODE"):
        case None:
            raise ConfigError(
                "AUTH_MODE is not set. Set AUTH_MODE=dev for local mode "
                "or AUTH_MODE=oidc for real sign-in."
            )
        case "dev":
            return _dev_config(env)
        case "oidc":
            return _oidc_config(env)
        case mode:
            raise ConfigError(f"AUTH_MODE={mode!r} is not supported. Use 'dev' or 'oidc'.")


def _dev_config(env: Mapping[str, str]) -> DevAuth:
    base_url = env.get("PUBLIC_BASE_URL")
    if base_url is None:
        raise ConfigError("PUBLIC_BASE_URL is not set. Dev mode needs it to prove it is local.")
    if urlsplit(base_url).hostname not in LOCAL_HOSTS:
        raise ConfigError(
            f"AUTH_MODE=dev only runs on localhost or 127.0.0.1, not {base_url!r}. "
            "The dev sign-in stub must never reach a shared deployment."
        )
    return DevAuth(base_url)


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. AUTH_MODE=oidc needs it.")
    return value


def _test_only_http_origin(env: Mapping[str, str], issuer: str, base_url: str) -> str | None:
    allowance = env.get("OIDC_TEST_ONLY_HTTP_ISSUER", "").strip()
    if not allowance:
        return None
    if allowance != issuer:
        raise ConfigError(
            "OIDC_TEST_ONLY_HTTP_ISSUER must equal OIDC_ISSUER exactly. "
            "It allows plain http for that one issuer in local tests."
        )
    if urlsplit(base_url).hostname not in LOCAL_HOSTS:
        raise ConfigError(
            "OIDC_TEST_ONLY_HTTP_ISSUER only works with PUBLIC_BASE_URL on localhost or "
            f"127.0.0.1, not {base_url!r}. A plain-http issuer must never reach a shared "
            "deployment."
        )
    return origin_of(issuer) if urlsplit(issuer).scheme == "http" else None


def _is_portal_url(url: str) -> bool:
    """The Portal's address, which Teams cards and sign-in send people to: https with a host and
    no query or fragment. Plain http only on this machine, for the local sign-in stack."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if not parts.hostname or parts.query or parts.fragment:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS)


def _oidc_config(env: Mapping[str, str]) -> OidcAuth:
    base_url = _required(env, "PUBLIC_BASE_URL")
    if not _is_portal_url(base_url):
        raise ConfigError(
            "PUBLIC_BASE_URL must be an absolute https URL with a host and no query or fragment, "
            f"not {base_url!r}. Plain http works only on localhost or 127.0.0.1."
        )
    issuer = _required(env, "OIDC_ISSUER")
    audience = _required(env, "OIDC_AUDIENCE")
    http_origin = _test_only_http_origin(env, issuer, base_url)
    jwks_url = env.get("OIDC_JWKS_URL", "").strip() or None
    for name, url in (("OIDC_ISSUER", issuer), ("OIDC_JWKS_URL", jwks_url)):
        if url is not None and not is_trusted_url(url, http_origin):
            raise ConfigError(
                f"{name} must be an absolute https URL with a host and no query or fragment, "
                f"not {url!r}."
            )
    if any(segment.lower() in ANY_TENANT for segment in urlsplit(issuer).path.split("/")):
        raise ConfigError(
            f"OIDC_ISSUER must name one tenant, not {issuer!r}. People are matched to the list "
            "by their user name, which is only unique within one tenant."
        )
    return OidcAuth(base_url, issuer, audience, jwks_url, http_origin)


class Authenticator(Protocol):
    """Checks the sign-in and says who the identity provider says this is. It grants no role."""

    async def __call__(self, request: Request) -> Identity: ...


class PeopleDirectory(Protocol):
    """The People list (ADR 0029). An identity becomes a person with roles only through it."""

    async def resolve(self, identity: Identity) -> Principal | None: ...

    async def person(self, person_id: UserId) -> Principal | None: ...

    async def listed(self) -> list[Principal]: ...


class DevUser(WireModel):
    id: UserId
    display: str
    roles: list[Role]


class DevUsers(WireModel):
    users: list[DevUser]


# Two Admins, as ADR 0069 asks, and carol stays an Operator who is no Admin, which tests need.
DEV_PEOPLE: tuple[SeedPerson, ...] = (
    SeedPerson(
        UserId("alice"),
        "alice@example.test",
        "Alice",
        frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN}),
    ),
    SeedPerson(UserId("bob"), "bob@example.test", "Bob", frozenset({Role.APPROVER, Role.ADMIN})),
    SeedPerson(UserId("carol"), "carol@example.test", "Carol", frozenset({Role.OPERATOR})),
)


def dev_users(people: Iterable[Principal]) -> DevUsers:
    return DevUsers(
        users=[
            DevUser(id=p.user_id, display=p.display, roles=[r for r in Role if r in p.roles])
            for p in people
        ]
    )


DEV_USERS = dev_users(Principal(p.id, p.roles, p.display) for p in DEV_PEOPLE)

DEV_USER_HEADER = "X-Dev-User"
NOT_ON_THE_LIST = "You are signed in, but you are not on the People list. Ask an Admin to add you."


def _unknown_dev_user() -> HTTPException:
    return HTTPException(status_code=401, detail=f"Unknown or missing {DEV_USER_HEADER}")


async def dev_authenticator(request: Request) -> Identity:
    user_id = request.headers.get(DEV_USER_HEADER)
    if not user_id:
        raise _unknown_dev_user()
    return DevIdentity(UserId(user_id))


def authenticator_for(config: AuthConfig) -> Authenticator:
    match config:
        case DevAuth():
            return dev_authenticator
        case OidcAuth():
            return OidcAuthenticator(config)


class InMemoryPeople:
    """The People list before the database opens, and in tests. The same binding rule as the
    stored one: a token matches a person by their bound subject, or once by email."""

    def __init__(self, seed: Iterable[SeedPerson] = ()) -> None:
        self._people = {p.id: Principal(p.id, p.roles, p.display) for p in seed}
        self._emails = {p.email.lower(): p.id for p in seed}
        self._subjects: dict[str, UserId] = {}

    async def resolve(self, identity: Identity) -> Principal | None:
        match identity:
            case DevIdentity(person_id):
                return self._people.get(person_id)
            case ExternalIdentity(subject, user_name):
                person_id = self._subjects.get(subject)
                if person_id is None and user_name:
                    person_id = self._emails.get(user_name.lower())
                    if person_id in self._subjects.values():
                        return None
                    if person_id is not None:
                        self._subjects[subject] = person_id
                return self._people.get(person_id) if person_id is not None else None

    async def person(self, person_id: UserId) -> Principal | None:
        return self._people.get(person_id)

    async def listed(self) -> list[Principal]:
        return list(self._people.values())

    def remove(self, person_id: UserId) -> None:
        self._people.pop(person_id, None)

    def put(self, person: Principal) -> None:
        """Adds the person, or changes their roles, as a change on the People list would."""
        self._people[person.user_id] = person


def people_for(config: AuthConfig) -> PeopleDirectory:
    match config:
        case DevAuth():
            return InMemoryPeople(DEV_PEOPLE)
        case OidcAuth():
            return InMemoryPeople()


dev_user_scheme = APIKeyHeader(
    name=DEV_USER_HEADER,
    scheme_name="DevUser",
    description=(
        "Dev-only sign-in for local mode. Send one of the ids from GET /api/v1/dev/users. "
        "A deployment with real sign-in does not use it."
    ),
    auto_error=False,
)


ACT_AS_HEADER = "X-Act-As"
act_as_scheme = APIKeyHeader(
    name=ACT_AS_HEADER,
    scheme_name="ActAs",
    description=(
        "Act as, on a test environment only (ADR 0069, section 5). It signs nobody in: send it "
        "beside a sign-in, with the id of a person on the People list, and the request works as "
        "that person. Only an Admin may, and only where the platform turns Act as on. Otherwise "
        "the request is refused with 403, never answered as the person signed in. Naming "
        "yourself changes nothing."
    ),
    auto_error=False,
)


oidc_bearer_scheme = HTTPBearer(
    scheme_name="OidcBearer",
    bearerFormat="JWT",
    description=(
        "Real sign-in (AUTH_MODE=oidc). Send an OpenID Connect access token whose audience is "
        "platform-api. The token only says who you are. Your roles come from the People list, "
        "and a roles claim in the token is ignored."
    ),
    auto_error=False,
)


@dataclass(frozen=True)
class SignedIn:
    identity: Identity
    person: Principal | None
    """Who the request works as: the chosen person while an Admin acts as them, else the person
    signed in. None when the sign-in is good but the person is not on the People list."""


ACT_AS_OFF = "Act as is off here."
ONLY_ADMINS_ACT_AS = "Only an Admin can act as someone."
NOT_LISTED_TO_ACT_AS = "That person isn’t on the People list."
ONE_ACT_AS = "Send one X-Act-As header, with a person’s id."


def act_as_on(request: Request) -> bool:
    on: bool = request.app.state.settings.act_as
    return on


async def _acting_as(
    request: Request, directory: PeopleDirectory, real: Principal | None, chosen: str
) -> Principal:
    """The chosen person, with the real one beside them, or 403. Never the real person alone."""
    if not act_as_on(request):
        raise HTTPException(status_code=403, detail=ACT_AS_OFF)
    if real is None:
        raise HTTPException(status_code=403, detail=NOT_ON_THE_LIST)
    if not may_act_as(real.roles):
        raise HTTPException(status_code=403, detail=ONLY_ADMINS_ACT_AS)
    if not PERSON_ID_PATTERN.match(chosen):
        raise HTTPException(status_code=403, detail=NOT_LISTED_TO_ACT_AS)
    person = await directory.person(UserId(chosen))
    if person is None:
        raise HTTPException(status_code=403, detail=NOT_LISTED_TO_ACT_AS)
    return replace(person, real=real)


async def current_sign_in(
    request: Request,
    dev_declared: Annotated[str | None, Security(dev_user_scheme)],
    bearer_declared: Annotated[HTTPAuthorizationCredentials | None, Security(oidc_bearer_scheme)],
    act_as_declared: Annotated[str | None, Security(act_as_scheme)],
) -> SignedIn:
    authenticator: Authenticator = request.app.state.authenticator
    identity = await authenticator(request)
    directory: PeopleDirectory = request.app.state.people
    # resolve reads the People list on every request, so the real person's roles are current.
    person = await directory.resolve(identity)
    if person is None and isinstance(identity, DevIdentity):
        raise _unknown_dev_user()
    # Every copy of the header, as the declared one drops an empty value and all but the first.
    # A blank or second header is refused, so the request never quietly answers as the real person.
    sent = request.headers.getlist(ACT_AS_HEADER)
    if not sent:
        return SignedIn(identity, person)
    if len(sent) != 1 or not sent[0].strip():
        raise HTTPException(status_code=403, detail=ONE_ACT_AS)
    chosen = sent[0]
    if person is not None and chosen == person.user_id:
        return SignedIn(identity, person)
    acting = await _acting_as(request, directory, person, chosen)
    _log_an_acted_change(request, acting)
    return SignedIn(identity, acting)


CHANGES: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
"""The methods that change something, so an acted request of one is logged."""


def _log_an_acted_change(request: Request, acting: Principal) -> None:
    """One line for each request that changes something while an Admin acts as someone (ADR
    0069, section 5; AGENTS.md: log who was really acting). It names the two people's ids, the
    method and the route's path as the code declares it, never the body, the query or the ids
    in the address."""
    if request.method not in CHANGES or acting.real is None:
        return
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    log.info(
        "Act as: %s, acting as %s, sent %s %s",
        acting.real.user_id,
        acting.user_id,
        request.method,
        path if isinstance(path, str) else "an unknown route",
    )


CurrentSignIn = Annotated[SignedIn, Depends(current_sign_in)]


async def current_principal(signed_in: CurrentSignIn) -> Principal:
    if signed_in.person is None:
        raise HTTPException(status_code=403, detail=NOT_ON_THE_LIST)
    return signed_in.person


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]

ACT_AS_REFUSED = (
    "Act as was refused: it is off here, the person signed in is no Admin on the People list, or "
    f"the person named in {ACT_AS_HEADER} is not on it"
)
SIGNED_IN: Responses = {
    401: error_response(
        f"Not signed in: no valid access token, or in local mode no known {DEV_USER_HEADER}"
    ),
    403: error_response(
        "Signed in, but not on the People list (ask an Admin to add you), or Act as was refused"
    ),
    503: error_response(
        "Sign-in could not be checked because the identity provider's keys are unavailable"
    ),
}
OPERATORS_ONLY: Responses = {
    **SIGNED_IN,
    403: error_response(
        "Only an Operator can do this, the person is not on the People list, or Act as was refused"
    ),
}
SETTINGS_EDITORS_ONLY: Responses = {
    **SIGNED_IN,
    403: error_response(
        "Only an Admin can change Settings, the person is not on the People list, or Act as was "
        "refused"
    ),
}
ONLY_ADMINS_CHANGE_SETTINGS = "Only an Admin can change Settings."
"""What a refused Settings change says (ADR 0069, Consequences)."""


def require_settings_editor(principal: CurrentPrincipal) -> Principal:
    if not may_change_settings(principal.roles):
        raise HTTPException(status_code=403, detail=ONLY_ADMINS_CHANGE_SETTINGS)
    return principal


SettingsEditor = Annotated[Principal, Depends(require_settings_editor)]


def _without_default(schema: dict[str, Any]) -> None:
    # The Portal's generated type treats a field with a default as required. Without the
    # default it stays optional there, so older Me values still type-check.
    schema.pop("default", None)


class ApprovalChange(WireModel):
    by: UserId = Field(description="Who moved to it, or who asked for it when it took two Admins.")
    by_name: str
    at: datetime
    confirmed_by: UserId | None = Field(
        default=None,
        json_schema_extra=_without_default,
        description="The second Admin who confirmed it (ADR 0070, section 1). Null for moving to "
        "Always ask, which one Admin does at once.",
    )
    confirmed_by_name: str | None = Field(default=None, json_schema_extra=_without_default)


class TurnedOff(Protocol):
    @property
    def by(self) -> UserId: ...
    @property
    def by_name(self) -> str: ...
    @property
    def at(self) -> datetime: ...
    @property
    def confirmed_by(self) -> UserId | None: ...
    @property
    def confirmed_by_name(self) -> str | None: ...


class ApprovalNow(Protocol):
    async def turned_off(self) -> TurnedOff | None: ...


class RealPerson(WireModel):
    id: UserId
    display: str


class Me(WireModel):
    planner_discovery: bool = Field(
        default=False,
        json_schema_extra=_without_default,
        exclude_if=lambda enabled: not enabled,
        description="The Operator can collect and review a plan in chat before creating a draft.",
    )
    id: UserId
    display: str
    roles: list[Role]
    on_list: bool = Field(
        default=True,
        json_schema_extra=_without_default,
        description="False when the sign-in is good but no Admin has added this person yet.",
    )
    n8n_access: bool = Field(
        default=False,
        json_schema_extra=_without_default,
        description="Whether this person may edit in n8n here: an Admin gave them n8n access, "
        "and the platform has an n8n for people to edit in, n8n where one is linked "
        "(ADR 0058). False where it has none. GET /api/v1/me/n8n says whether it can be opened "
        "now.",
    )
    time_zone: str = Field(
        default=TEAM_TIME_ZONE.key,
        json_schema_extra=_without_default,
        description="The team time zone, such as Asia/Singapore, from the TEAM_TIME_ZONE "
        "setting. Every time the Portal shows without naming a zone is in it.",
    )
    approval_off: ApprovalChange | None = Field(
        default=None,
        json_schema_extra=_without_default,
        description="Who asked to turn approval off, the second Admin who confirmed it, and when, "
        "while it is off, so every screen can say so. Null while it is on.",
    )
    real_person: RealPerson | None = Field(
        default=None,
        json_schema_extra=_without_default,
        description="The person really signed in, while they act as this one (ADR 0069, section "
        "5). Every other field describes the person acted as, whom the rules see. Null while "
        "nobody is acting.",
    )
    can_act_as: bool = Field(
        default=False,
        json_schema_extra=_without_default,
        description="Whether the person really signed in may act as someone here: Act as is on "
        "on this platform and they hold the Admin role now. It stays true while they act as "
        "someone who isn't an Admin.",
    )
    practice_jira: bool = Field(
        default=False,
        json_schema_extra=_without_default,
        description="Whether the platform serves its practice Jira here: PRACTICE_SYSTEMS is on "
        "and no real Jira is set (ADR 0035). The Portal shows its practice Jira page only then.",
    )


me_router = APIRouter(tags=["sign-in"])


@me_router.get(
    "/api/v1/me",
    responses={**SIGNED_IN, 403: error_response(ACT_AS_REFUSED)},
    description=(
        "Who the platform thinks you are. Someone signed in but not on the People list gets "
        "`on_list: false` and no roles; every other route answers them 403. While an Admin acts "
        f"as someone with {ACT_AS_HEADER}, it describes that person and names the Admin in "
        "`real_person`."
    ),
)
async def who_am_i(signed_in: CurrentSignIn, request: Request) -> Me:
    settings = request.app.state.settings
    zone: str = settings.team_time_zone.key
    practice_jira = bool(settings.practice_systems and settings.jira.practice)
    if signed_in.person is None:
        identity = signed_in.identity
        assert isinstance(identity, ExternalIdentity)
        return Me(
            id=UserId(identity.subject),
            display=identity.display,
            roles=[],
            on_list=False,
            time_zone=zone,
            practice_jira=practice_jira,
        )
    principal = signed_in.person
    # Set once the platform's services are wired. Before that, nobody edits in n8n here, and the
    # approval is on, as the platform is set up.
    editing = getattr(request.app.state, "n8n_editing", None)
    offered = bool(editing is not None and editing.offered)
    control: ApprovalNow | None = getattr(request.app.state, "approval_control", None)
    off = None if control is None else await control.turned_off()
    real = principal.real
    discovery = getattr(getattr(request.app.state, "planner_front", None), "discovery", None)
    return Me(
        id=principal.user_id,
        display=principal.display,
        roles=[role for role in Role if role in principal.roles],
        n8n_access=principal.n8n_access and offered,
        time_zone=zone,
        approval_off=None
        if off is None
        else ApprovalChange(
            by=off.by,
            by_name=off.by_name,
            at=off.at,
            confirmed_by=off.confirmed_by,
            confirmed_by_name=off.confirmed_by_name,
        ),
        real_person=None if real is None else RealPerson(id=real.user_id, display=real.display),
        can_act_as=act_as_on(request) and may_act_as((real or principal).roles),
        planner_discovery=discovery is not None and discovery.offered_to(principal),
        practice_jira=practice_jira,
    )


dev_router = APIRouter(tags=["dev"])


@dev_router.get("/api/v1/dev/users")
async def list_dev_users(request: Request) -> DevUsers:
    directory: PeopleDirectory = request.app.state.people
    return dev_users(await directory.listed())
