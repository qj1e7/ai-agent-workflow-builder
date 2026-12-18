from dataclasses import replace
from datetime import UTC, date, datetime

from platform_api.auth import ApprovalChange, Me, RealPerson
from platform_api.builder.drafted_settings import ANY_APPROVER, TWO_APPROVERS
from platform_api.builder.team_defaults import LABELS
from platform_api.builder.team_defaults_http import (
    ASKED as ASKED_EACH_TIME,
)
from platform_api.builder.team_defaults_http import (
    TEAMS_CHANNEL,
    TIME_ZONE,
    USUAL_NUMBER,
    DefaultChangeOut,
    DefaultChoiceOut,
    TeamDefaultIn,
    TeamDefaultOut,
    TeamDefaultsOut,
)
from platform_api.orchestration.agents import Connected, FoundModel, ModelProblem
from platform_api.orchestration.approval_control import (
    AlwaysAsk,
    AskByRisk,
    ControlNow,
    Flip,
    LowerRequest,
    Off,
)
from platform_api.orchestration.confirmations import (
    Confirmation,
    ConfirmationId,
    ConfirmationKind,
    DecideRefusal,
    SettingsChange,
    digest_of,
)
from platform_api.orchestration.key_tests import OWN_TESTS
from platform_api.orchestration.keys_in_use import TokenEnd
from platform_api.orchestration.model_settings import (
    ModelChange,
    SettingsState,
    StoredModel,
)
from platform_api.orchestration.n8n_credentials import KeyState
from platform_api.orchestration.nobody_answers import NobodyAnswersNow
from platform_api.orchestration.people_http import history_out
from platform_api.orchestration.people_store import HistoryLine
from platform_api.orchestration.settings_http import (
    ApprovalChoiceIn,
    AwaitingConfirmationOut,
    ConnectionOut,
    ConnectionsView,
    SavedOut,
    TellSetupOut,
    approval_view,
    nobody_answers_view,
    view_of,
)
from platform_api.orchestration.sign_in_attempts import AppNow
from platform_api.orchestration.sign_in_http import FinishedOut, MoveOut
from platform_api.orchestration.sign_ins import PROVIDERS
from platform_api.orchestration.system_catalogue import (
    CATALOGUE,
    CONFLUENCE_CLOUD,
    TEAMS_ACCOUNT,
    NeedsSetup,
    OurForm,
    SignInForm,
    SystemForm,
    SystemId,
    Uses,
    form_of,
    uses_of,
)
from platform_api.orchestration.system_keys import ApprovedChanges, SystemRow
from platform_api.orchestration.systems_http import (
    OfferedOut,
    SystemIn,
    SystemsView,
    approved_changes_out,
    form_out,
    system_out,
    with_signing_in,
)
from platform_api.orchestration.systems_http import SavedOut as SystemSavedOut
from platform_api.shared import Principal, Role, UserId, may_change_settings
from platform_api.wire import ApproverRef, WireModel

# As the dev seed has them (ADR 0069): Alice and Bob are Admins, and Carol is an Operator who is
# no Admin, so she reads Settings only.
ALICE = Principal(UserId("alice"), frozenset({Role.OPERATOR, Role.APPROVER, Role.ADMIN}), "Alice")
BOB = Principal(UserId("bob"), frozenset({Role.APPROVER, Role.ADMIN}), "Bob")
CAROL = Principal(UserId("carol"), frozenset({Role.OPERATOR}), "Carol")
TURNED_ON = datetime(2026, 11, 2, 6, 2, tzinfo=UTC)
ASKED = datetime(2026, 11, 9, 3, 40, tzinfo=UTC)
SENTENCE = "Two new LangGraph releases came out after 1.2.14: 1.2.16 and 1.2.15."

ACTIVE = StoredModel(
    provider="AI Singapore gateway",
    style="anthropic",
    base_url="https://llm-gateway.aisg.sg",
    model="claude-haiku-5-5",
    sealed_key="not stored in fixtures",
    key_hint="x7",
    test_seconds=1.4,
    by=ALICE.user_id,
    by_name=ALICE.display,
    at=TURNED_ON,
)
PENDING = StoredModel(
    provider="ai-gateway.ncs.example",
    style="openai",
    base_url="https://ai-gateway.ncs.example/v1",
    model="ncs-llm-small",
    sealed_key="not stored in fixtures",
    key_hint="q4",
    test_seconds=1.8,
    by=ALICE.user_id,
    by_name=ALICE.display,
    at=ASKED,
)
TURNED_ON_CHANGE = ModelChange(
    TURNED_ON,
    ALICE.user_id,
    "Alice turned on claude-haiku-5-5 (AI Singapore gateway), with a key ending in x7.",
)
ASKED_CHANGE = ModelChange(
    ASKED,
    ALICE.user_id,
    "Alice asked to use ncs-llm-small at ai-gateway.ncs.example. "
    "Another Admin must confirm the new address.",
)
ACTIVE_STATE = SettingsState(True, ACTIVE, None, [TURNED_ON_CHANGE])
PENDING_STATE = SettingsState(True, ACTIVE, PENDING, [ASKED_CHANGE, TURNED_ON_CHANGE])


CHECKED = datetime(2026, 11, 9, 1, 0, tzinfo=UTC)

APPROVAL_ON = datetime(2026, 12, 2, 1, 30, tzinfo=UTC)
APPROVAL_OFF = datetime(2026, 12, 3, 2, 12, tzinfo=UTC)
WHO_APPROVED_WHAT_TAKEN = datetime(2026, 12, 3, 2, 20, tzinfo=UTC)
BOB_TURNED_IT_OFF = Flip(BOB.user_id, BOB.display, APPROVAL_OFF, ALICE.user_id, ALICE.display)
"""Bob asked to turn approval off, and Alice, a second Admin, confirmed it (ADR 0070)."""
OFF_CHANGE = {"choice": "off"}
OFF_ASKED_AT = datetime(2026, 12, 3, 1, 50, tzinfo=UTC)
OFF_ASKED = Confirmation(
    id=ConfirmationId("cfm_01JOFF"),
    kind=ConfirmationKind.APPROVAL,
    about=None,
    change=OFF_CHANGE,
    digest=digest_of(ConfirmationKind.APPROVAL, None, BOB.user_id, OFF_ASKED_AT, OFF_CHANGE),
    asked_by=BOB.user_id,
    asked_at=OFF_ASKED_AT,
)
MOVED_TO_ALWAYS = Flip(ALICE.user_id, ALICE.display, APPROVAL_ON)
BY_RISK_CHANGE = {"choice": "ask_by_risk"}
BY_RISK_ASKED = Confirmation(
    id=ConfirmationId("cfm_01JBYRISK"),
    kind=ConfirmationKind.APPROVAL,
    about=None,
    change=BY_RISK_CHANGE,
    digest=digest_of(ConfirmationKind.APPROVAL, None, BOB.user_id, OFF_ASKED_AT, BY_RISK_CHANGE),
    asked_by=BOB.user_id,
    asked_at=OFF_ASKED_AT,
)
"""Bob asked to move to Ask by risk (ADR 0070)."""
BOB_MOVED_BY_RISK = BOB_TURNED_IT_OFF


NOBODY_ANSWERS = NobodyAnswersNow(
    "4_hours",
    tuple(ApproverRef(id=UserId(name.lower()), display=name) for name in ("Alice", "Bob", "Dave")),
    frozenset({UserId("dave")}),
)
"""When nobody answers: the usual wait, and Dave as the backup (ADR 0076, section 7)."""


def approval_history() -> list[HistoryLine]:
    """Newest first: Alice downloaded who approved what, after Bob asked to turn approval off and
    she confirmed it. Before that she had moved to Always ask."""
    return [
        HistoryLine(
            SettingsChange(
                WHO_APPROVED_WHAT_TAKEN,
                "downloads",
                ALICE.user_id,
                None,
                None,
                "Alice downloaded who approved what, 3 Sep 2026 to 3 Dec 2026.",
            ),
            ALICE.display,
            None,
        ),
        HistoryLine(
            SettingsChange(
                APPROVAL_OFF,
                "approval",
                BOB.user_id,
                ALICE.user_id,
                OFF_ASKED.id,
                "Alice confirmed turning approval off, as Bob asked. Deploy to live no longer "
                "waits for an Approver.",
            ),
            BOB.display,
            ALICE.display,
        ),
        HistoryLine(
            SettingsChange(
                OFF_ASKED_AT,
                "approval",
                BOB.user_id,
                None,
                OFF_ASKED.id,
                "Bob asked to turn approval off. Another Admin must confirm within 24 hours.",
            ),
            BOB.display,
            None,
        ),
        HistoryLine(
            SettingsChange(
                APPROVAL_ON, "approval", ALICE.user_id, None, None, "Alice moved to Always ask."
            ),
            ALICE.display,
            None,
        ),
    ]


def connections_view() -> ConnectionsView:
    return ConnectionsView(
        connections=[
            ConnectionOut(
                id="jira",
                name="Jira",
                practice=True,
                state="working",
                checked_at=CHECKED,
                last_ok_at=CHECKED,
                problem=None,
                key_ends_in=None,
                expires_at=None,
                fix=None,
            ),
            ConnectionOut(
                id="github",
                name="GitHub",
                practice=False,
                state="working",
                checked_at=CHECKED,
                last_ok_at=CHECKED,
                problem="The key runs out soon.",
                key_ends_in=None,
                expires_at=datetime(2026, 11, 18, 9, 0, tzinfo=UTC),
                fix="Ask whoever set up GitHub for a new key before this one runs out.",
            ),
            ConnectionOut(
                id="teams",
                name="Teams",
                practice=False,
                state="not_answering",
                checked_at=CHECKED,
                last_ok_at=datetime(2026, 11, 8, 3, 0, tzinfo=UTC),
                problem="Teams did not take the last message.",
                key_ends_in=None,
                expires_at=None,
                fix="Ask whoever set up the Teams address to check that it still works.",
            ),
            ConnectionOut(
                id="confluence",
                name="Confluence",
                practice=False,
                state="not_set_up",
                checked_at=None,
                last_ok_at=None,
                problem="Confluence is not connected.",
                key_ends_in=None,
                expires_at=None,
                fix="An Admin can add it under Settings, Systems.",
            ),
            ConnectionOut(
                id="model",
                name="AI model",
                practice=False,
                state="not_set_up",
                checked_at=None,
                last_ok_at=None,
                problem="No AI model is turned on.",
                key_ends_in=None,
                expires_at=None,
                fix="Add an AI model under Settings, AI model.",
            ),
        ],
        you_can_check=True,
        tell=TellSetupOut(
            flow_set=True,
            channel="CODESparks Ops",
            email_to=["ops-lead@codesparks.example", "support@codesparks.example"],
        ),
    )


SYSTEM_ADDED = datetime(2026, 12, 3, 2, 2, tzinfo=UTC)
SYSTEM_UPDATED = datetime(2026, 12, 3, 2, 7, tzinfo=UTC)
SECRET = {"typeOptions": {"password": True}}
DESCRIBED: dict[str, dict[str, object]] = {
    "zendeskApi": {
        "name": "zendeskApi",
        "properties": [
            {"displayName": "Subdomain", "name": "subdomain", "type": "string", "default": ""},
            {"displayName": "Email", "name": "email", "type": "string", "default": ""},
            {"displayName": "API Token", "name": "apiToken", "type": "string", "default": ""}
            | SECRET,
        ],
    },
    "googleApi": {
        "name": "googleApi",
        "properties": [
            {"displayName": "Region", "name": "region", "type": "options", "default": "global"},
            {"displayName": "Service Account Email", "name": "email", "type": "string"},
            {"displayName": "Private Key", "name": "privateKey", "type": "string"} | SECRET,
            {
                "displayName": "Impersonate a User",
                "name": "inpersonate",
                "type": "boolean",
                "default": False,
            },
        ],
    },
    "postgres": {
        "name": "postgres",
        "properties": [
            {"displayName": "Host", "name": "host", "type": "string", "default": "localhost"},
            {
                "displayName": "Database",
                "name": "database",
                "type": "string",
                "default": "postgres",
            },
            {"displayName": "User", "name": "user", "type": "string", "default": "postgres"},
            {"displayName": "Password", "name": "password", "type": "string", "default": ""}
            | SECRET,
            {
                "displayName": "Ignore SSL Issues (Insecure)",
                "name": "allowUnauthorizedCerts",
                "type": "boolean",
                "default": False,
            },
            {
                "displayName": "SSL",
                "name": "ssl",
                "type": "options",
                "default": "disable",
                "options": [
                    {"name": "Allow", "value": "allow"},
                    {"name": "Disable", "value": "disable"},
                    {"name": "Require", "value": "require"},
                ],
                "displayOptions": {"show": {"allowUnauthorizedCerts": [False]}},
            },
            {"displayName": "Port", "name": "port", "type": "number", "default": 5432},
            {"displayName": "SSH Tunnel", "name": "sshTunnel", "type": "boolean", "default": False},
        ],
    },
    "jiraSoftwareCloudApi": {
        "name": "jiraSoftwareCloudApi",
        "properties": [
            {"displayName": "Email", "name": "email", "type": "string", "default": ""},
            {"displayName": "API Token", "name": "apiToken", "type": "string", "default": ""}
            | SECRET,
            {
                "displayName": "Domain",
                "name": "domain",
                "type": "string",
                "default": "",
                "placeholder": "https://example.atlassian.net",
            },
        ],
    },
    "jiraSoftwareServerPatApi": {
        "name": "jiraSoftwareServerPatApi",
        "properties": [
            {
                "displayName": "Personal Access Token",
                "name": "personalAccessToken",
                "type": "string",
                "default": "",
            }
            | SECRET,
            {"displayName": "Domain", "name": "domain", "type": "string", "default": ""},
        ],
    },
    "pagerDutyApi": {
        "name": "pagerDutyApi",
        "properties": [
            {"displayName": "API Token", "name": "apiToken", "type": "string", "default": ""}
            | SECRET
        ],
    },
}
"""n8n 2.42.6's own descriptions of six types, in short."""


def system_form(system: SystemId) -> SystemForm:
    drawn = form_of(CATALOGUE[system], DESCRIBED)
    assert drawn is not None
    return drawn


def system_row(
    system: SystemId,
    address: str,
    account: str | None = None,
    from_settings: bool = False,
    state: KeyState = "working",
    state_words: str | None = None,
    updated: Principal | None = None,
    account_name: str | None = None,
    signs_in: SignInForm | None = None,
) -> SystemRow:
    return SystemRow(
        CATALOGUE[system],
        address=address,
        account=account,
        account_name=account_name,
        from_settings=from_settings,
        state=state,
        state_words=state_words,
        tested_at=None if state == "not_tested" else SYSTEM_UPDATED,
        added_by=None if from_settings else ALICE.user_id,
        added_by_name=None if from_settings else ALICE.display,
        added_at=SYSTEM_ADDED,
        updated_by=None if updated is None else updated.user_id,
        updated_by_name=None if updated is None else updated.display,
        updated_at=None if updated is None else SYSTEM_UPDATED,
        uses=uses_of(CATALOGUE[system]) if signs_in is None else Uses(signs_in.reads, ()),
        notes=CATALOGUE[system].notes if signs_in is None else signs_in.notes,
        ours_only=signs_in is None and isinstance(CATALOGUE[system].setup, OurForm),
    )


JIRA_ROW = system_row(
    "jira",
    "https://codesparks.atlassian.net",
    "workflows@codesparks.example",
    from_settings=True,
    updated=CAROL,
)
ZENDESK_ROW = system_row("zendesk", "https://codesparks.zendesk.com", "ops@codesparks.example")
PAGERDUTY_ROW = system_row(
    "pagerduty", "https://api.pagerduty.com", state_words=OWN_TESTS["pagerduty"].worked
)
CONFLUENCE_ROW = replace(
    system_row(
        "confluence",
        "https://wiki.codesparks.example",
        "8a7f808a5c1d2e3f015c1d2e4a5b0001",
        account_name="Workflow reader",
        state_words=OWN_TESTS["confluence"].worked,
    ),
    ends=TokenEnd("day", date(2027, 6, 30)),
)
SIGNING_IN_FORM = with_signing_in(
    form_out(system_form("confluence")),
    CONFLUENCE_CLOUD,
    PROVIDERS["atlassian"],
    "http://localhost:8080/connect/atlassian",
    AppNow("Alice", TURNED_ON),
    may_change=False,
)
MOVES_CONFLUENCE = MoveOut(
    address="https://codesparks.atlassian.net",
    account="Support bot",
    was_address="https://codesparks.atlassian.net",
    was_account="Workflow builder",
    less=None,
    pauses=["Release notes page", "Weekly support summary"],
)
CONFLUENCE_CLOUD_ROW = system_row(
    "confluence",
    "https://codesparks.atlassian.net",
    "712020:5c1d2e4a5b00",
    account_name="Workflow builder",
    state_words="Can read pages and spaces. Can’t change anything.",
    signs_in=CONFLUENCE_CLOUD,
)
TEAMS_FORM = with_signing_in(
    form_out(system_form("teams")),
    TEAMS_ACCOUNT,
    PROVIDERS["microsoft"],
    "http://localhost:8080/connect/microsoft",
    None,
    may_change=False,
)
TEAMS_ROW = replace(
    system_row(
        "teams",
        "2f6b1c9e-3a47-4d0b-9f11-5c7d8e0a1b23",
        "9d3e7a10-64c2-4b8e-a1f5-0b2c4d6e8f90",
        account_name="Support bot",
        state_words="Can read the names of its teams and channels. Can’t change anything.",
        signs_in=TEAMS_ACCOUNT,
    ),
    gives=PROVIDERS["microsoft"].reads,
    ends=TokenEnd("day", date(2027, 6, 30)),
)
SHEETS_ROW = system_row(
    "sheets",
    "https://sheets.googleapis.com",
    "workflows@codesparks-made-up.iam.gserviceaccount.com",
)
ADDED = (
    JIRA_ROW,
    system_row(
        "slack",
        "https://slack.com/api",
        from_settings=True,
        state_words=OWN_TESTS["slack"].worked,
    ),
    ZENDESK_ROW,
    PAGERDUTY_ROW,
)


def systems_view(principal: Principal) -> SystemsView:
    added = {row.system.id for row in ADDED}
    return SystemsView(
        added=[system_out(row) for row in ADDED],
        offered=[
            OfferedOut(
                system=system.id,
                name=system.name,
                added=system.id in added,
                needs_setup=system.setup.why if isinstance(system.setup, NeedsSetup) else None,
            )
            for system in CATALOGUE.values()
        ],
        you_can_change=may_change_settings(principal.roles),
        approved_changes=approved_changes_out(APPROVED_CHANGES),
        certificate_warnings=[],
    )


APPROVED_CHANGES = ApprovedChanges(
    "Jira, for approved changes", "https://codesparks.atlassian.net", "changes@codesparks.example"
)
"""The JIRA_ account approved changes are written with, apart from Jira's read key (DG13)."""

DEFAULT_CHANGED = datetime(2026, 12, 4, 2, 5, tzinfo=UTC)
NUMBER_MOVED = datetime(2026, 12, 16, 2, 20, tzinfo=UTC)


def team_defaults(principal: Principal) -> TeamDefaultsOut:
    """The team's defaults as an Admin, Alice, or an Operator who is no Admin, Carol, reads them
    (DG14): the Jira project from the watchlist's, who approves asked each time, and the usual
    number, which Alice moved from 20 to 25 (ADR 0070, section 5)."""
    can = may_change_settings(principal.roles)
    projects = [("MOCK", "Practice board"), ("SUP", "Support"), ("OPS", "Operations")]
    return TeamDefaultsOut(
        rows=[
            TeamDefaultOut(
                key="jira_project",
                label="Jira project",
                value="OPS",
                words="Operations",
                choices=[DefaultChoiceOut(value=k, label=f"{k}, {n}") for k, n in projects],
                can_change=can,
                why_short=None,
            ),
            TeamDefaultOut(
                key="approvers",
                label="Who approves",
                value=None,
                words=ASKED_EACH_TIME,
                choices=[
                    DefaultChoiceOut(value=who, label=who) for who in (ANY_APPROVER, TWO_APPROVERS)
                ],
                can_change=can,
                why_short=None,
            ),
            TeamDefaultOut(
                key="teams_channel",
                label="Teams channel",
                value=None,
                words=TEAMS_CHANNEL,
                choices=[],
                can_change=False,
                why_short=None,
            ),
            TeamDefaultOut(
                key="time_zone",
                label="Time zone",
                value="Asia/Singapore",
                words=TIME_ZONE,
                choices=[],
                can_change=False,
                why_short=None,
            ),
            TeamDefaultOut(
                key="ask_above",
                label=LABELS["ask_above"],
                value="25",
                words=USUAL_NUMBER,
                choices=[],
                can_change=can,
                why_short=None,
                first_value="20",
            ),
        ],
        you_can_change=can,
        changes=[
            DefaultChangeOut(
                key="ask_above",
                label=LABELS["ask_above"],
                was="20",
                value="25",
                by="Alice",
                summary="Alice moved the records before an Approver is asked from 20 to 25.",
                at=NUMBER_MOVED,
            ),
            DefaultChangeOut(
                key="jira_project",
                label=LABELS["jira_project"],
                was=None,
                value="OPS",
                by="Alice",
                summary="Alice set the Jira project to OPS.",
                at=DEFAULT_CHANGED,
            ),
        ],
    )


def settings_fixtures() -> dict[str, WireModel]:
    return {
        "settings/team-defaults.alice.json": team_defaults(ALICE),
        "settings/team-defaults.carol.json": team_defaults(CAROL),
        "settings/team-default.in.json": TeamDefaultIn(value="OPS"),
        "settings/team-default.ask.in.json": TeamDefaultIn(value=None),
        "settings/team-default.number.in.json": TeamDefaultIn(value="25"),
        "settings/systems.alice.json": systems_view(ALICE),
        "settings/systems.carol.json": systems_view(CAROL),
        "settings/system.form.zendesk.json": form_out(
            system_form("zendesk"), ["Ticket summary", "Weekly support summary"]
        ),
        "settings/system.form.postgres.json": form_out(system_form("postgres")),
        "settings/system.form.confluence.json": form_out(system_form("confluence")),
        "settings/system.form.confluence-signing-in.json": SIGNING_IN_FORM,
        "settings/system.form.jira.json": form_out(system_form("jira")),
        "settings/system.form.teams.json": TEAMS_FORM,
        "settings/sign-in.moves.json": FinishedOut(
            system=None,
            moves=MOVES_CONFLUENCE,
        ),
        "settings/sign-in.less.json": FinishedOut(
            system=None,
            moves=MOVES_CONFLUENCE.model_copy(
                update={
                    "was_account": "Support bot",
                    "less": PROVIDERS["atlassian"].can(PROVIDERS["atlassian"].reads),
                    "pauses": ["Weekly support summary"],
                }
            ),
        ),
        "settings/system.saved.asks.json": SystemSavedOut(
            system=None,
            test=None,
            moves=MoveOut(
                address="https://jira.codesparks.example",
                account="svc-workflows",
                was_address="https://jira.codesparks.example",
                was_account="ops",
                less=None,
                pauses=["React release check"],
            ),
            yes="a-made-up-mark",
        ),
        "settings/system.form.sheets.json": form_out(system_form("sheets")),
        "settings/system.form.pagerduty.json": form_out(system_form("pagerduty")),
        "settings/system.in.json": SystemIn(
            fields={"subdomain": "codesparks", "email": "ops@codesparks.example", "apiToken": "…"}
        ),
        "settings/system.saved.json": SystemSavedOut(
            system=system_out(ZENDESK_ROW), test="passed", moves=None, yes=None
        ),
        "settings/system.saved.confluence.json": SystemSavedOut(
            system=system_out(CONFLUENCE_ROW), test="passed", moves=None, yes=None
        ),
        "settings/system.saved.confluence-cloud.json": SystemSavedOut(
            system=system_out(CONFLUENCE_CLOUD_ROW), test="passed", moves=None, yes=None
        ),
        "settings/system.saved.teams.json": SystemSavedOut(
            system=system_out(TEAMS_ROW), test="passed", moves=None, yes=None
        ),
        "settings/system.saved.sheets.json": SystemSavedOut(
            system=system_out(SHEETS_ROW), test="passed", moves=None, yes=None
        ),
        "settings/system.saved.not_available.json": SystemSavedOut(
            system=system_out(
                system_row("airtable", "https://api.airtable.com", state="not_tested")
            ),
            test="not_available",
            moves=None,
            yes=None,
        ),
        "settings/system.not_working.json": system_out(
            system_row(
                "zendesk",
                "https://codesparks.zendesk.com",
                "ops@codesparks.example",
                state="not_working",
                state_words="Zendesk didn’t accept it. n8n said: Couldn't connect with these "
                "settings",
            )
        ),
        "settings/model.empty.json": view_of(SettingsState(True, None, None, []), ALICE),
        "settings/model.active.json": view_of(ACTIVE_STATE, ALICE),
        "settings/model.pending.alice.json": view_of(PENDING_STATE, ALICE),
        "settings/model.pending.bob.json": view_of(PENDING_STATE, BOB),
        "settings/approval.always.carol.json": approval_view(
            ControlNow(AlwaysAsk(None), None), CAROL
        ),
        "settings/approval.waiting.alice.json": approval_view(
            ControlNow(
                AlwaysAsk(MOVED_TO_ALWAYS), LowerRequest(OFF_ASKED, "off", BOB.display, None)
            ),
            ALICE,
        ),
        "settings/approval.waiting.bob.json": approval_view(
            ControlNow(
                AlwaysAsk(MOVED_TO_ALWAYS),
                LowerRequest(OFF_ASKED, "off", BOB.display, DecideRefusal.YOU_ASKED),
            ),
            BOB,
        ),
        "settings/approval.waiting-by-risk.alice.json": approval_view(
            ControlNow(
                AlwaysAsk(None), LowerRequest(BY_RISK_ASKED, "ask_by_risk", BOB.display, None)
            ),
            ALICE,
        ),
        "settings/approval.by-risk.alice.json": approval_view(
            ControlNow(AskByRisk(BOB_MOVED_BY_RISK), None), ALICE
        ),
        "settings/approval.off.bob.json": approval_view(
            ControlNow(Off(BOB_TURNED_IT_OFF), None), BOB
        ),
        "settings/approval.off.carol.json": approval_view(
            ControlNow(Off(BOB_TURNED_IT_OFF), None), CAROL
        ),
        "settings/approval.off.in.json": ApprovalChoiceIn(choice="off", confirmed=True),
        "settings/approval.by-risk.in.json": ApprovalChoiceIn(choice="ask_by_risk", confirmed=True),
        "settings/approval.always.in.json": ApprovalChoiceIn(choice="always_ask"),
        "settings/unanswered.alice.json": nobody_answers_view(NOBODY_ANSWERS, ALICE),
        "settings/unanswered.carol.json": nobody_answers_view(NOBODY_ANSWERS, CAROL),
        "settings/history.approval.json": history_out(approval_history()),
        "settings/me.approval_off.json": Me(
            id=ALICE.user_id,
            display=ALICE.display,
            roles=[Role.OPERATOR, Role.APPROVER, Role.ADMIN],
            approval_off=ApprovalChange(
                by=BOB.user_id,
                by_name=BOB.display,
                at=APPROVAL_OFF,
                confirmed_by=ALICE.user_id,
                confirmed_by_name=ALICE.display,
            ),
        ),
        "settings/me.acting.json": Me(
            id=CAROL.user_id,
            display=CAROL.display,
            roles=[Role.OPERATOR],
            real_person=RealPerson(id=ALICE.user_id, display=ALICE.display),
            can_act_as=True,
        ),
        "settings/connections.json": connections_view(),
        "settings/connection.checked.json": connections_view().connections[0],
        "settings/connection.not_checked.json": ConnectionOut(
            id="teams",
            name="Teams",
            practice=False,
            state="not_checked",
            checked_at=None,
            last_ok_at=None,
            problem="Not checked yet. Teams is tried when the first approval request is sent.",
            key_ends_in=None,
            expires_at=None,
            fix=None,
        ),
        "settings/connect.connected.json": Connected(
            style="anthropic",
            base_url="https://llm-gateway.aisg.sg",
            models=[
                FoundModel(id="claude-haiku-5-5", display="Claude Haiku 5.5", suggested=True),
                FoundModel(id="claude-sonnet-5-5", display="Claude Sonnet 5.5", suggested=False),
                FoundModel(id="claude-opus-5-5", display="Claude Opus 5.5", suggested=False),
            ],
        ),
        "settings/connect.problem.json": ModelProblem(
            reason="key_refused",
            message="The address answered, but it refused this key. Check that you copied all of "
            "it.",
        ),
        "settings/save.saved.json": SavedOut(seconds=1.4, text=SENTENCE),
        "settings/save.awaiting_confirmation.json": AwaitingConfirmationOut(
            seconds=1.8, text=SENTENCE
        ),
        "settings/save.too_slow.json": ModelProblem(
            reason="too_slow",
            message="The model answered in 11.2 seconds. Summaries wait 10 seconds, so runs would "
            "use the built-in sentence. Pick a faster model.",
        ),
    }
