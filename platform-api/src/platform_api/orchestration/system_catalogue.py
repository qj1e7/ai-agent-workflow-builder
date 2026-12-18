"""The systems Settings, Systems offers, and the form for each, drawn from n8n (ADR 0061,
section 4, DG9, spike DG-S1).

The catalogue is the sketch's 21 systems. Each names the n8n credential type its key is, where the
key holds the system's address and account, which the deploy record keeps, and the n8n blocks
that use it, whose rows in the class file say what workflows can read and change with it. A
system that signs in through a provider app the platform doesn't have yet needs setup, and has no
form.

The form is n8n's own description of the credential type, `GET /types/credentials.json`, with each
parent type's fields first, as n8n merges them. The platform sets some fields itself and never
draws them: the allowed domains (every key may reach only its own system's host, spike DG-S1 Q6),
the sign-in token, n8n's insecure switches and the sign-in addresses. A field n8n shows with no
default is required, since n8n's own check lets most types be saved empty.

Pure."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Final, Literal, cast
from urllib.parse import urlsplit

from platform_api.orchestration.google_key import NotThis, account_email, private_key
from platform_api.orchestration.node_classes import NODE_CLASSES, OnType, Operations, Resources
from platform_api.orchestration.platform_addresses import host_of

type SystemId = Literal[
    "jira",
    "gitlab",
    "teams",
    "slack",
    "servicenow",
    "zendesk",
    "confluence",
    "sheets",
    "notion",
    "airtable",
    "pagerduty",
    "hubspot",
    "outlook",
    "linear",
    "asana",
    "trello",
    "salesforce",
    "datadog",
    "sentry",
    "postgres",
    "github",
]


@dataclass(frozen=True)
class UrlField:
    """The key holds the system's web address in this field, which takes any address."""

    name: str
    label: str | None = None
    """The field's name on the form, where n8n's would misname the product."""


@dataclass(frozen=True)
class Subdomain:
    """The key holds a subdomain, and n8n builds the address on a fixed domain."""

    name: str
    domain: str


@dataclass(frozen=True)
class Fixed:
    """The key holds no address. n8n's blocks call the system here, whatever the key says."""

    url: str


@dataclass(frozen=True)
class Database:
    """The key holds a database host, which n8n reaches outside its SSRF protection, so the
    platform writes the address it checked into the key (platform_addresses)."""

    host: str
    port: str
    database: str


@dataclass(frozen=True)
class Tenant:
    """The provider's id of the company's own directory, the one part of its sign-in addresses
    that differs (ADR 0071). Our form asks for it under this name."""

    name: str


type Address = UrlField | Subdomain | Fixed | Database

type FieldKind = Literal["text", "secret", "number", "switch", "choice", "date"]
type Value = str | float | bool


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


@dataclass(frozen=True)
class FormField:
    name: str
    label: str
    kind: FieldKind
    required: bool
    default: Value | None
    placeholder: str | None
    choices: tuple[Choice, ...] = ()
    shown_when: Mapping[str, tuple[Value, ...]] = field(
        default_factory=dict[str, tuple[Value, ...]]
    )
    """Shown only while each named field holds one of these values."""


@dataclass(frozen=True)
class Asked:
    """A field of n8n's that the form asks for by name, with the words and the check it needs."""

    name: str
    label: str
    placeholder: str | None
    read: Callable[[str], str | NotThis]
    """What a person pasted, as n8n takes it."""


@dataclass(frozen=True)
class SignsInBy:
    """The parameter that says how one of the system's blocks signs in, with its value for this
    key, where n8n starts the block on another way."""

    parameter: str
    value: str
    since: float
    """The first version of the block that n8n starts on another way. n8n's editor leaves a value
    out when it is the one the version starts on."""
    then: str
    """What a person does next, once the block signs in with the key."""


@dataclass(frozen=True)
class Form:
    kind: str
    """n8n's credential type."""
    address: Address
    account: str | None
    """The field that names the account the key signs in as, which the deploy record keeps."""
    optional: frozenset[str] = frozenset()
    """Fields n8n shows with no default that only its triggers use, such as Slack's signature
    secret, so a key works without them."""
    asks: tuple[Asked, ...] = ()
    """When given, the form asks for these fields of n8n's alone, so one a new n8n adds is never
    drawn until somebody puts it here."""
    sets: Mapping[str, bool] = field(default_factory=dict[str, bool])
    """The type's own switches, which the platform sets and never draws."""
    shared: bool = False
    """Many products share n8n's type for this key, so it goes on the system's own blocks alone,
    whatever n8n allows (ADR 0078, section 2, point 3)."""
    signs_in_by: SignsInBy | None = None
    hosted: HostedForm | None = None
    """How the same system connects where the company hosts it."""


@dataclass(frozen=True)
class HostedForm:
    """The key of a system the company hosts itself, at any address but its provider's own
    (ADR 0079). n8n holds it under another credential type."""

    form: Form
    cloud: tuple[str, ...]
    """The provider's own domains, whose addresses take the system's other key."""
    notes: tuple[str, ...]


@dataclass(frozen=True)
class PersonForm:
    """What the form says where a person signs in, through an app the team registers once."""

    read: str
    """What workflows may do with Read picked."""
    change: str
    """What Read and change adds."""
    app_steps: tuple[str, ...] = ()
    """How to register the app at the provider, a step each, where one line doesn't say it."""


@dataclass(frozen=True)
class SignInForm:
    """A sign-in platform-api makes and keeps, and lends n8n a token from (ADR 0071). Its form is
    ours."""

    kind: str
    """The n8n credential type of the key that holds the lent token."""
    api: str
    """The one host a lent token may be sent to."""
    at: str | None
    """The domain whose sites sign in this way, or None for a system that has no sites."""
    label: str
    about: str
    address: UrlField | Tenant
    fields: tuple[FormField, ...]
    """What a service account asks besides the address. Empty where only a person signs in."""
    reads: tuple[str, ...]
    """What workflows read with it."""
    changes: tuple[str, ...]
    """What they change with it, where its access lets them."""
    notes: tuple[str, ...]
    as_a_person: PersonForm
    only_on: frozenset[str] = frozenset()
    """The only n8n blocks the key may go on. Empty where it may also go on a block such as HTTP
    Request, which n8n holds to `api`. That is too wide for a provider whose token may carry more
    access than the platform asked for, since such a block could use all of it."""
    account: None = None
    """No field names the account. The sign-in's own test does (sign_ins)."""


@dataclass(frozen=True)
class OurForm:
    """A key that stays in platform-api (ADR 0078): only our own blocks use it, and it never goes
    into an n8n. Its form is ours, since n8n has no key type for it."""

    kind: str
    """No n8n credential type, so an n8n refuses a key of this kind."""
    address: UrlField
    fields: tuple[FormField, ...]
    reads: tuple[str, ...]
    """What our blocks read with it. They change nothing with it."""
    n8n_cant: str
    """What a workflow with one of n8n's own blocks for the system is told."""
    signs_in: SignInForm | None = None
    """How the same system signs in at its provider's own addresses."""
    account: None = None
    """No field names the account. The key's own test does (key_tests)."""


@dataclass(frozen=True)
class NeedsSetup:
    why: str


@dataclass(frozen=True)
class System:
    id: SystemId
    name: str
    """As Settings, Systems shows it."""
    said: str
    """As the workflow report names it, so the deploy record and the Systems port agree."""
    blocks: tuple[str, ...]
    """The n8n node types that use the key."""
    setup: Form | OurForm | SignInForm | NeedsSetup
    notes: tuple[str, ...] = ()
    """What a person should know before giving the key, shown on its card and its form."""


READS_FOR_ANYONE: Final = (
    "Workflows read whatever this key can read, for anyone who builds them. Use a key that sees "
    "only what the team should read."
)
"""Our Read block reads any place a key reaches (ADR 0061, answer 5), so a key reads for every
Operator who builds a workflow, even a place they can't see themselves (the lead's security
review of DG13)."""


TOKEN_ENDS: Final = "tokenEnds"
TOKEN_ENDS_ON: Final = "tokenEndsOn"
TOKEN_END: Final = (
    FormField(
        TOKEN_ENDS,
        "Token end date",
        "choice",
        True,
        None,
        None,
        (
            Choice("day", "Pick a day"),
            Choice("never", "It has none"),
            Choice("unknown", "I don’t know"),
        ),
    ),
    FormField(
        TOKEN_ENDS_ON, "Day it ends", "date", True, None, None, shown_when={TOKEN_ENDS: ("day",)}
    ),
)
"""Asked of a token nobody can ask for its end (ADR 0071, build step 6). Nothing is picked for the
person, and neither answer is part of the key."""

CONFLUENCE_CLOUD: Final = SignInForm(
    "confluenceCloudOAuth2Api",
    api="api.atlassian.com",
    at="atlassian.net",
    label="With a service account",
    about="An Atlassian admin makes one for the platform. It keeps working when a person leaves.",
    address=UrlField("address"),
    fields=(
        FormField("clientId", "Client ID", "text", True, None, "Paste it here"),
        FormField("clientSecret", "Client secret", "secret", True, None, None),
    ),
    reads=("Read Confluence pages",),
    changes=("Add or edit Confluence pages",),
    notes=(
        READS_FOR_ANYONE,
        "Tested against a stand-in, not yet a real Atlassian site.",
    ),
    as_a_person=PersonForm("Read pages and spaces.", "Also add and edit pages."),
)

TENANT: Final = FormField(
    "address",
    "Directory (tenant) ID",
    "text",
    True,
    None,
    "00000000-0000-0000-0000-000000000000",
)
TEAMS_ACCOUNT: Final = SignInForm(
    "microsoftTeamsOAuth2Api",
    only_on=frozenset(f"n8n-nodes-base.microsoftTeams{form}" for form in ("", "Tool", "Trigger")),
    api="graph.microsoft.com",
    at=None,
    label="By signing in",
    about="Only for n8n’s own Teams block, which posts as the account you sign in with.",
    address=Tenant("address"),
    fields=(),
    reads=("Read the names of its teams and channels",),
    changes=("Post in a Teams channel",),
    notes=(
        "Notices and approval requests don’t use this. They go through Teams posts, as before.",
        "Tested against a stand-in, not yet a real Microsoft account.",
    ),
    as_a_person=PersonForm(
        "Read the names of its teams and channels.",
        "Also post in a channel.",
        (
            "In the Microsoft Entra admin center, register an app for this directory only. A "
            "person does this once.",
            "Under Authentication, add a Web platform with the address below.",
            "Under API permissions, add these delegated Microsoft Graph permissions and no "
            "others: User.Read, Team.ReadBasic.All, Channel.ReadBasic.All, ChannelMessage.Send "
            "and offline_access.",
            "Under Certificates & secrets, make a client secret and note the day it ends.",
            "Copy the app’s client ID and the secret’s value here.",
        ),
    ),
)
"""n8n's own Teams block signs in as a person, as Microsoft lets no app post in a channel by itself
(ADR 0071). The platform's own posts (ADR 0063) have their own key and place."""

HOSTED_JIRA: Final = HostedForm(
    Form("jiraSoftwareServerPatApi", UrlField("domain", "Web address"), None),
    cloud=("atlassian.net", "jira.com", "api.atlassian.com"),
    notes=(
        READS_FOR_ANYONE,
        "The token can do all its owner can. Use a shared account that can do only what workflows "
        "need.",
        "It needs Jira 8.14 or later. For Jira Cloud, use its atlassian.net address.",
        "Tested against a stand-in, not yet a real Jira your company hosts.",
    ),
)

N8N_CANT_REACH_CONFLUENCE: Final = (
    "n8n’s Confluence block can’t reach this server. Use our Read block."
)


def _signs_in(provider: str) -> NeedsSetup:
    return NeedsSetup(f"Signing in to {provider} needs an app the platform doesn’t have yet.")


def _system(
    id_: SystemId,
    name: str,
    blocks: Sequence[str],
    setup: Form | OurForm | SignInForm | NeedsSetup,
    said: str = "",
    notes: tuple[str, ...] = (),
) -> System:
    return System(
        id_, name, said or name, tuple(f"n8n-nodes-base.{b}" for b in blocks), setup, notes
    )


CATALOGUE: Final[Mapping[SystemId, System]] = {
    s.id: s
    for s in (
        _system(
            "jira",
            "Jira",
            ["jira"],
            Form(
                "jiraSoftwareCloudApi",
                UrlField("domain", "Web address"),
                "email",
                hosted=HOSTED_JIRA,
            ),
            notes=(READS_FOR_ANYONE,),
        ),
        _system("gitlab", "GitLab", ["gitlab"], Form("gitlabApi", UrlField("server"), None)),
        _system(
            "teams",
            "Microsoft Teams",
            ["microsoftTeams"],
            TEAMS_ACCOUNT,
            # "Teams" in a deploy record is a Tell's place, which this key must never take.
            said="Microsoft Teams account",
        ),
        _system(
            "slack",
            "Slack",
            ["slack"],
            Form(
                "slackApi",
                Fixed("https://slack.com/api"),
                None,
                optional=frozenset({"signatureSecret"}),
            ),
        ),
        _system(
            "servicenow",
            "ServiceNow",
            ["serviceNow"],
            Form("serviceNowBasicApi", Subdomain("subdomain", "service-now.com"), "user"),
        ),
        _system(
            "zendesk",
            "Zendesk",
            ["zendesk"],
            Form("zendeskApi", Subdomain("subdomain", "zendesk.com"), "email"),
        ),
        _system(
            "confluence",
            "Confluence",
            ["confluence"],
            OurForm(
                "confluenceServerToken",
                UrlField("address"),
                (
                    FormField(
                        "address", "Web address", "text", True, None, "wiki.codesparks.example"
                    ),
                    FormField("accessToken", "Access token", "secret", True, None, None),
                    *TOKEN_END,
                ),
                reads=("Read Confluence pages",),
                n8n_cant=N8N_CANT_REACH_CONFLUENCE,
                signs_in=CONFLUENCE_CLOUD,
            ),
            notes=(
                "Only our own Read block reads it. n8n’s Confluence block can’t reach this server.",
                READS_FOR_ANYONE,
                "The token can do all its owner can. Use a shared account with read access only.",
                "Tested against a stand-in, not yet a real Confluence server.",
            ),
        ),
        _system(
            "sheets",
            "Google Sheets",
            ["googleSheets"],
            Form(
                "googleApi",
                Fixed("https://sheets.googleapis.com"),
                "email",
                asks=(
                    Asked(
                        "email",
                        "Service account email",
                        "workflows@your-project.iam.gserviceaccount.com",
                        account_email,
                    ),
                    Asked("privateKey", "Private key", None, private_key),
                ),
                # n8n's own spelling of "impersonate". With httpNode on, HTTP Request could send
                # the account's token.
                sets={"inpersonate": False, "httpNode": False},
                shared=True,
                signs_in_by=SignsInBy(
                    "authentication",
                    "serviceAccount",
                    2,
                    "Share the sheet with the service account’s email.",
                ),
            ),
            notes=(
                "Make a service account for this alone. Give it no roles and no domain-wide "
                "delegation. Its key has no end date, and can do all the account can.",
                "Share only the sheets workflows need with its email. Viewer lets them read a "
                "sheet, and Editor lets them change it.",
                "Workflows can use any sheet shared with this account, for anyone who builds them.",
                "The test only signs in. It opens no sheet.",
                "Tested against a stand-in, not yet a real Google account.",
            ),
        ),
        _system(
            "notion", "Notion", ["notion"], Form("notionApi", Fixed("https://api.notion.com"), None)
        ),
        _system(
            "airtable",
            "Airtable",
            ["airtable"],
            Form("airtableTokenApi", Fixed("https://api.airtable.com"), None),
        ),
        _system(
            "pagerduty",
            "PagerDuty",
            ["pagerDuty"],
            Form("pagerDutyApi", Fixed("https://api.pagerduty.com"), None),
        ),
        _system(
            "hubspot",
            "HubSpot",
            ["hubspot"],
            Form("hubspotAppToken", Fixed("https://api.hubapi.com"), None),
        ),
        _system("outlook", "Outlook", ["microsoftOutlook"], _signs_in("Microsoft")),
        _system(
            "linear",
            "Linear",
            ["linear"],
            Form(
                "linearApi",
                Fixed("https://api.linear.app"),
                None,
                optional=frozenset({"signingSecret"}),
            ),
        ),
        _system(
            "asana", "Asana", ["asana"], Form("asanaApi", Fixed("https://app.asana.com"), None)
        ),
        _system(
            "trello",
            "Trello",
            ["trello"],
            Form(
                "trelloApi",
                Fixed("https://api.trello.com"),
                None,
                optional=frozenset({"oauthSecret"}),
            ),
        ),
        _system("salesforce", "Salesforce", ["salesforce"], _signs_in("Salesforce")),
        _system("datadog", "Datadog", [], Form("datadogApi", UrlField("url"), None)),
        _system("sentry", "Sentry", ["sentryIo"], Form("sentryIoServerApi", UrlField("url"), None)),
        _system(
            "postgres",
            "Postgres",
            ["postgres"],
            Form("postgres", Database("host", "port", "database"), "user"),
        ),
        _system(
            "github",
            "GitHub",
            ["github"],
            # n8n's GitHub key signs in with its token alone, and one set up from the
            # environment names no user, so a renewal may leave User empty and keep the account.
            Form(
                "githubApi",
                UrlField("server", "GitHub server"),
                "user",
                optional=frozenset({"user"}),
            ),
            notes=(READS_FOR_ANYONE,),
        ),
    )
}
SYSTEM_IDS: Final = tuple(CATALOGUE)


def stays_here(system_id: str, kind: str) -> bool:
    """The system's key stays in platform-api, and no n8n ever gets it (ADR 0078). A sign-in is
    no such key: n8n is lent its token (ADR 0071)."""
    system = CATALOGUE.get(cast(SystemId, system_id))
    return (
        system is not None
        and isinstance(system.setup, OurForm)
        and signs_in_with(system, kind) is None
    )


def kept_from(block_type: str) -> str | None:
    """The system one of n8n's own blocks calls and n8n never gets a key for, by the name the
    workflow report gives it, or None. The block's tool form calls the same system."""
    plain = block_type.removesuffix("Tool")
    return next(
        (s.said for s in CATALOGUE.values() if plain in s.blocks and isinstance(s.setup, OurForm)),
        None,
    )


def system_called(block_type: str) -> str | None:
    """The system one of n8n's own blocks needs a key for in n8n, by the name the workflow report
    gives it, or None. Confluence, whose key n8n may never get, is `kept_from`'s."""
    return next(
        (
            s.said
            for s in CATALOGUE.values()
            if block_type in s.blocks and not isinstance(s.setup, OurForm)
        ),
        None,
    )


def outside_ssrf(system_id: str) -> bool:
    """n8n reaches the system by no web address, outside its SSRF protection, as a database."""
    system = CATALOGUE.get(cast(SystemId, system_id))
    form = None if system is None else system.setup
    return isinstance(form, Form) and isinstance(form.address, Database)


PLATFORM_SETS: Final[Mapping[str, object]] = {
    "allowUnauthorizedCerts": False,
    "sshTunnel": False,
}
"""n8n's insecure switches, which the platform keeps off and never draws."""
NEVER_DRAWN: Final = frozenset(
    {
        *PLATFORM_SETS,
        "allowedHttpRequestDomains",
        "allowedDomains",
        "oauthTokenData",
        "authUrl",
        "accessTokenUrl",
    }
)
"""Fields the platform sets itself, or leaves as n8n's default, and no person types: the
allowed domains, the sign-in token and sign-in addresses, and the insecure switches."""
DRAWN: Final = frozenset({"string", "number", "boolean", "options"})


@dataclass(frozen=True)
class SystemForm:
    system: System
    form: Form | OurForm | SignInForm
    fields: tuple[FormField, ...]
    first: tuple[str, ...] = ()
    """What a person should know before the system's own notes."""
    hosted: SystemForm | None = None
    """The form for an address the company hosts the system at (`Form.hosted`)."""


@dataclass(frozen=True)
class Way:
    """One way to connect a system whose address decides what its form asks."""

    at: str | None
    """The domain whose addresses connect this way, or None for any other address."""
    label: str | None
    about: str | None
    fields: tuple[FormField, ...]
    notes: tuple[str, ...]


def sign_in_of(system: System) -> SignInForm | None:
    """How the system signs in at its provider's addresses."""
    match system.setup:
        case SignInForm() as signs_in:
            return signs_in
        case OurForm(signs_in=signs_in):
            return signs_in
        case _:
            return None


def signs_in_with(system: System, kind: str) -> SignInForm | None:
    """The sign-in a key of this kind is, or None for a key that is no sign-in."""
    signs_in = sign_in_of(system)
    return signs_in if signs_in is not None and signs_in.kind == kind else None


def hosted_with(system: System, kind: str) -> HostedForm | None:
    """The form a key of this kind came from, when it is for a system the company hosts."""
    hosted = system.setup.hosted if isinstance(system.setup, Form) else None
    return hosted if hosted is not None and hosted.form.kind == kind else None


def ways_of(drawn: SystemForm) -> tuple[Way, ...]:
    """The ways the form's address picks from, or none for a form that always asks the same."""
    if drawn.hosted is not None and isinstance(hosted := drawn.hosted.form, Form):
        theirs = hosted_with(drawn.system, hosted.kind)
        assert theirs is not None
        asks = _besides_address(drawn)
        return (
            *(Way(at, None, None, asks, drawn.system.notes) for at in theirs.cloud),
            Way(None, None, None, _besides_address(drawn.hosted), theirs.notes),
        )
    signs_in = sign_in_of(drawn.system)
    if signs_in is None or signs_in.at is None:
        return ()
    others = tuple(f for f in drawn.fields if f.name != signs_in.address.name)
    return (
        Way(signs_in.at, signs_in.label, signs_in.about, signs_in.fields, signs_in.notes),
        Way(None, None, None, others, drawn.system.notes),
    )


def _besides_address(drawn: SystemForm) -> tuple[FormField, ...]:
    address = drawn.form.address
    return tuple(
        f for f in drawn.fields if not isinstance(address, UrlField) or f.name != address.name
    )


def at_its_address(drawn: SystemForm, given: Mapping[str, object]) -> SystemForm:
    """The form for the address a person typed: the sign-in's own at its provider's addresses,
    and the hosted one at any address that isn't its provider's."""
    if drawn.hosted is not None and isinstance(drawn.form.address, UrlField):
        theirs = hosted_with(drawn.system, drawn.hosted.form.kind)
        host = host_of(_with_scheme(str(given.get(drawn.form.address.name) or "").strip()))
        # With no address yet, either form asks for it first.
        cloud = theirs is None or host is None or any(_under(host, at) for at in theirs.cloud)
        return drawn if cloud else drawn.hosted
    signs_in = sign_in_of(drawn.system)
    if signs_in is None or signs_in.at is None:
        return drawn
    host = host_of(_with_scheme(str(given.get(signs_in.address.name) or "").strip()))
    if host is None or not _under(host, signs_in.at):
        return drawn
    address = tuple(f for f in drawn.fields if f.name == signs_in.address.name)
    return SystemForm(drawn.system, signs_in, (*address, *signs_in.fields))


def _with_scheme(raw: str) -> str:
    return raw if "://" in raw else f"https://{raw}"


def _under(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def merged_properties(kind: str, types: Mapping[str, Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The type's fields with each parent's first, a field of the child's own taking the place of
    a parent's of the same name, as n8n's credentials helper merges them."""
    described = types.get(kind)
    if described is None:
        return []
    merged: dict[str, Mapping[str, Any]] = {}
    for parent in cast(list[str], described.get("extends") or []):
        for prop in merged_properties(parent, types):
            merged[str(prop.get("name"))] = prop
    for prop in cast(list[Mapping[str, Any]], described.get("properties") or []):
        merged[str(prop.get("name"))] = prop
    return list(merged.values())


def form_of(system: System, types: Mapping[str, Mapping[str, Any]]) -> SystemForm | None:
    """The form for a system with a form, drawn from n8n's description of its type. None when
    n8n describes no such type, so the system can't be offered. Our own form is drawn without
    asking n8n."""
    form = system.setup
    if isinstance(form, OurForm):
        return SystemForm(system, form, form.fields)
    if isinstance(form, SignInForm):
        return SystemForm(system, form, (TENANT, *form.fields))
    if not isinstance(form, Form):
        return None
    drawn = _drawn(system, form, types)
    if drawn is None or form.hosted is None:
        return drawn
    hosted = _drawn(system, form.hosted.form, types)
    if hosted is None:
        return None
    # The address comes first, as it picks the rest, and nobody can ask a token for its end.
    ordered = replace(hosted, fields=(*_address_first(hosted), *TOKEN_END))
    return replace(drawn, fields=_address_first(drawn), hosted=ordered)


def _address_first(drawn: SystemForm) -> tuple[FormField, ...]:
    rest = _besides_address(drawn)
    return (*(f for f in drawn.fields if f not in rest), *rest)


def _drawn(system: System, form: Form, types: Mapping[str, Mapping[str, Any]]) -> SystemForm | None:
    if form.kind not in types:
        return None
    props = merged_properties(form.kind, types)
    if form.asks:
        by_name = {str(p.get("name")): p for p in props}
        if any(asked.name not in by_name for asked in form.asks):
            return None
        return SystemForm(
            system,
            form,
            tuple(
                replace(
                    _field(by_name[asked.name], {}, form),
                    label=asked.label,
                    placeholder=asked.placeholder,
                )
                for asked in form.asks
            ),
        )
    drawn = {
        str(p["name"]): p for p in props if p.get("type") in DRAWN and p["name"] not in NEVER_DRAWN
    }
    defaults = {str(p.get("name")): p.get("default") for p in props}
    fields: list[FormField] = []
    for prop in drawn.values():
        shown = _shown_when(prop, drawn, defaults)
        if shown is None:
            continue
        fields.append(_field(prop, shown, form))
    return SystemForm(system, form, tuple(fields))


def _shown_when(
    prop: Mapping[str, Any], drawn: Mapping[str, Any], defaults: Mapping[str, Any]
) -> dict[str, tuple[Value, ...]] | None:
    """The conditions on fields the form draws. A condition on a field the platform sets, or that
    no person sees, is settled here with the value the field will hold. None when the field is
    never shown. A hide condition on a drawn field can't be drawn, so that field is left out."""
    options = cast(Mapping[str, Any], prop.get("displayOptions") or {})
    shown: dict[str, tuple[Value, ...]] = {}
    for name, values in cast(Mapping[str, list[Any]], options.get("show") or {}).items():
        if name in drawn:
            shown[name] = tuple(values)
        elif PLATFORM_SETS.get(name, defaults.get(name)) not in values:
            return None
    for name, values in cast(Mapping[str, list[Any]], options.get("hide") or {}).items():
        if name in drawn or PLATFORM_SETS.get(name, defaults.get(name)) in values:
            return None
    return shown


def _field(
    prop: Mapping[str, Any], shown: Mapping[str, tuple[Value, ...]], form: Form
) -> FormField:
    name = str(prop["name"])
    options = cast(Mapping[str, Any], prop.get("typeOptions") or {})
    # n8n's database host is localhost, the platform's own machine, never the team's database.
    database = isinstance(form.address, Database) and name == form.address.host
    default = None if database else prop.get("default")
    kind: FieldKind = {"number": "number", "boolean": "switch", "options": "choice"}.get(
        str(prop.get("type")), "secret" if options.get("password") else "text"
    )  # type: ignore[assignment]
    empty = default is None or default == ""
    required = bool(prop.get("required")) or (empty and name not in form.optional)
    choices = tuple(
        Choice(str(c.get("value")), str(c.get("name")))
        for c in cast(list[Mapping[str, Any]], prop.get("options") or [])
    )
    placeholder = prop.get("placeholder")
    address = form.address
    own_label = address.label if isinstance(address, UrlField) and address.name == name else None
    return FormField(
        name,
        own_label or str(prop.get("displayName") or name),
        kind,
        required,
        None if empty or kind == "secret" else cast(Value, default),
        str(placeholder) if placeholder else None,
        choices,
        dict(shown),
    )


@dataclass(frozen=True)
class Refused:
    words: str


def values_of(drawn: SystemForm, given: Mapping[str, object]) -> dict[str, Value] | Refused:
    """What a person filled in, held to the form: no field the form doesn't draw, every
    required field that is shown, and each value of the field's kind. Text is trimmed, and an
    empty field is left out, so n8n uses its default."""
    by_name = {f.name: f for f in drawn.fields}
    if set(given) - set(by_name):
        # Never the name: a key pasted as one would come back in the answer and the log.
        return Refused(f"The form for {drawn.system.name} doesn’t ask for a field you sent.")
    asks = drawn.form.asks if isinstance(drawn.form, Form) else ()
    read = {asked.name: asked.read for asked in asks}
    values: dict[str, Value] = {}
    for f in drawn.fields:
        raw = given.get(f.name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        parsed = _parsed(f, raw)
        if parsed is None:
            return Refused(f"{f.label} isn’t a {_kind_words(f)}.")
        if f.name in read:
            parsed = read[f.name](str(parsed))
            if isinstance(parsed, NotThis):
                return Refused(parsed.words)
        values[f.name] = parsed
    for f in drawn.fields:
        if f.required and f.name not in values and _is_shown(f, values, by_name):
            return Refused(f"Fill in {f.label} first.")
    return values


def _parsed(f: FormField, raw: object) -> Value | None:
    match f.kind:
        case "text" | "secret":
            return raw.strip() if isinstance(raw, str) else None
        case "number":
            if isinstance(raw, bool) or not isinstance(raw, int | float):
                return None
            return raw
        case "switch":
            return raw if isinstance(raw, bool) else None
        case "choice":
            return raw if isinstance(raw, str) and raw in {c.value for c in f.choices} else None
        case "date":
            return raw.strip() if isinstance(raw, str) and day_of(raw.strip()) else None


def day_of(text: str) -> date | None:
    """A day written as 2027-01-31, and nothing else Python reads as one."""
    try:
        return date.fromisoformat(text) if _DAY.fullmatch(text) else None
    except ValueError:
        return None


_DAY: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _kind_words(f: FormField) -> str:
    return {
        "number": "number",
        "switch": "yes or no",
        "choice": "choice n8n offers",
        "date": "day",
    }.get(f.kind, "text")


def _is_shown(f: FormField, values: Mapping[str, Value], by_name: Mapping[str, FormField]) -> bool:
    for name, allowed in f.shown_when.items():
        other = by_name.get(name)
        value = values.get(name, None if other is None else other.default)
        if value not in allowed:
            return False
    return True


@dataclass(frozen=True)
class Place:
    address: str
    """What the deploy record keeps, and Settings, Systems shows."""
    host: str
    """The one host every request with the key may reach."""
    account: str | None


_TENANT: Final = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NOT_A_TENANT: Final = (
    "{label} is 32 letters and numbers with dashes between them. Copy it from the app’s Overview "
    "page at Microsoft."
)
"""Only the id. Microsoft also takes a domain, or a word for anyone's account, and either would
let one directory go by two addresses."""
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def place_of(drawn: SystemForm, values: Mapping[str, Value]) -> Place | Refused:
    """Where the key points, and as whom. An address the platform can't read one host from is
    refused, as a host list or an odd scheme would be read differently by n8n."""
    form = drawn.form
    defaults = {f.name: f.default for f in drawn.fields}
    account = values.get(form.account) if form.account is not None else None
    who = str(account) if account is not None else None
    match form.address:
        case UrlField(name):
            raw = str(values.get(name) or defaults.get(name) or "").strip()
            if not raw:
                return Refused(f"Fill in {_label(drawn, name)} first.")
            address = _with_scheme(raw).rstrip("/")
            host = host_of(address)
            if host is None or not address.lower().startswith(("https://", "http://")):
                can_use = " n8n can use" if isinstance(form, Form) else ""
                return Refused(f"{_label(drawn, name)} isn’t a web address{can_use}.")
            if "?" in address or "#" in address:
                # A path added after either one would be read as part of it.
                return Refused(
                    f"{_label(drawn, name)} has a ? or a # in it. Put only the address there, "
                    "without them and what follows."
                )
            if "@" in address.partition("://")[2].partition("/")[0]:
                # Everyone signed in sees the address, and deploy records keep it unsealed.
                return Refused(
                    f"{_label(drawn, name)} holds a user name or password. Put only the address "
                    "there, and the sign-in in its own fields."
                )
            return Place(address, host, who)
        case Tenant(name):
            directory = str(values.get(name) or "").strip().lower()
            if not _TENANT.fullmatch(directory):
                return Refused(NOT_A_TENANT.format(label=_label(drawn, name)))
            assert isinstance(form, SignInForm)
            return Place(directory, form.api, who)
        case Subdomain(name, domain):
            label = str(values.get(name) or "").strip().lower()
            if not _LABEL.fullmatch(label):
                return Refused(
                    f"{_label(drawn, name)} is only the first part of the address, such as "
                    f"codesparks in codesparks.{domain}."
                )
            return Place(f"https://{label}.{domain}", f"{label}.{domain}", who)
        case Fixed(url):
            host = host_of(url)
            assert host is not None
            return Place(url, host, who)
        case Database(host_field, port_field, database_field):
            raw = str(values.get(host_field) or defaults.get(host_field) or "").strip()
            host = host_of(raw)
            if host is None or host != raw.lower().rstrip("."):
                return Refused(f"{_label(drawn, host_field)} is a host name or address alone.")
            port = values.get(port_field) or defaults.get(port_field) or 5432
            if isinstance(port, float) and port.is_integer():
                port = int(port)
            database = values.get(database_field) or defaults.get(database_field) or ""
            return Place(f"postgres://{host}:{port}/{database}", host, who)


NOT_ONE_SITE: Final = (
    "{label} isn’t one Atlassian site. Use your site’s own address, such as "
    "codesparks.atlassian.net."
)


def site_of(drawn: SystemForm, place: Place) -> Place | Refused:
    """The one site a sign-in is for, as one address however it was typed, since deploy records
    compare it. Nothing is ever sent to it (sign_ins)."""
    assert isinstance(drawn.form, SignInForm)
    if isinstance(drawn.form.address, Tenant):
        return place
    name, _, rest = place.host.partition(".")
    port = urlsplit(place.address).port
    if rest != drawn.form.at or not _LABEL.fullmatch(name) or port not in (None, 443):
        return Refused(NOT_ONE_SITE.format(label=_label(drawn, drawn.form.address.name)))
    return replace(place, address=f"https://{place.host}")


def _label(drawn: SystemForm, name: str) -> str:
    return next((f.label for f in drawn.fields if f.name == name), name)


def platform_fields(
    form: Form | OurForm | SignInForm | NeedsSetup, host: str, sendable: frozenset[str]
) -> dict[str, Value]:
    """What the platform sets in every key: the allowed domains, the system's own host alone,
    the insecure switches off, and the type's own switches its form names, each only when n8n's
    type has the field (`sendable`, from n8n's public schema). Without the allowed domains, an HTTP
    Request block could send the key to any host n8n reaches (spike DG-S1, Q6)."""
    set_by_platform: dict[str, Value] = {}
    if "allowedHttpRequestDomains" in sendable:
        set_by_platform["allowedHttpRequestDomains"] = "domains"
        set_by_platform["allowedDomains"] = host
    switches = {**PLATFORM_SETS, **(form.sets if isinstance(form, Form) else {})}
    for name, value in switches.items():
        if name in sendable:
            set_by_platform[name] = cast(Value, value)
    return set_by_platform


def host_in(system: System, data: Mapping[str, Any]) -> str | None:
    """The host a key's own fields send it to, for a key Key Vault gives through the platform's
    settings, whose fields the form never checked."""
    form = system.setup
    if not isinstance(form, Form):
        return None
    match form.address:
        case UrlField(name) | Database(host=name):
            raw = str(data.get(name) or "")
            return host_of(
                raw if "://" in raw or isinstance(form.address, Database) else f"https://{raw}"
            )
        case Subdomain(name, domain):
            return f"{data.get(name)}.{domain}"
        case Fixed(url):
            return host_of(url)


@dataclass(frozen=True)
class Uses:
    reads: tuple[str, ...]
    changes: tuple[str, ...]


def uses_of(system: System) -> Uses:
    """What workflows can read and change with the system, in the class file's own words for its
    blocks, so a row never claims what the checker doesn't let run (principle 5). A block the
    class file doesn't class says nothing yet."""
    if isinstance(system.setup, OurForm | SignInForm):
        return Uses(system.setup.reads, ())
    reads: list[str] = []
    changes: list[str] = []
    for node_type in system.blocks:
        entry = NODE_CLASSES.entry(node_type)
        if not isinstance(entry, OnType):
            continue
        for version, classed in entry.versions.items():
            use = entry.uses.get(version)
            if use is None:
                continue
            classes = _classes(classed)
            if "read" in classes and use.says not in reads:
                reads.append(use.says)
            if classes & {"notice", "write"} and use.says not in changes:
                changes.append(use.says)
    return Uses(tuple(reads), tuple(changes))


def _classes(classed: object) -> set[str]:
    match classed:
        case Operations(classes=classes):
            return {str(c) for c in classes.values()} - {"off"}
        case Resources(operations=operations):
            return {
                c
                for ops in operations.values()
                if isinstance(ops, Operations)
                for c in map(str, ops.classes.values())
                if c != "off"
            }
        case str() as whole:
            return {whole} - {"off"}
        case _:
            return set()
