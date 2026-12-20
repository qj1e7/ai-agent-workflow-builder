"""Settings, Systems over HTTP (ADR 0061, section 4, DG9). Everyone signed in sees the systems.
Any Admin (ADR 0069) adds, renews or fixes one, with no approval. A key is sent once and never
sent back."""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from platform_api.auth import SETTINGS_EDITORS_ONLY, SIGNED_IN, CurrentPrincipal, SettingsEditor
from platform_api.orchestration.asks_first import AsksFirst
from platform_api.orchestration.connections import CONNECTION_IDS, Connections
from platform_api.orchestration.key_tests import NotPassed, TryLater
from platform_api.orchestration.n8n_calls import NODE_WRITES
from platform_api.orchestration.n8n_credentials import KeyState
from platform_api.orchestration.sign_in_attempts import AppNow, SignInAttempts
from platform_api.orchestration.sign_in_provider import Provider
from platform_api.orchestration.sign_ins import provider_of, signing_in_at
from platform_api.orchestration.system_catalogue import (
    FieldKind,
    FormField,
    OurForm,
    Refused,
    SignInForm,
    SystemForm,
    SystemId,
    sign_in_of,
    ways_of,
)
from platform_api.orchestration.system_keys import (
    UNTESTED,
    ApprovedChanges,
    AsksAboutRemoving,
    CantKeep,
    CantRead,
    NotAnAdmin,
    Removed,
    Saved,
    SystemKeys,
    SystemRow,
    Untested,
)
from platform_api.request_cause import not_set_up
from platform_api.shared import UserId, may_change_settings
from platform_api.wire import WireIn, WireModel, error_response

router = APIRouter()

NOT_CONNECTED: Final = "This platform is not connected to n8n, so it holds no System keys."
NO_SUCH_SYSTEM: Final = "No such system"
NOT_ADDED: Final = "That system isn’t added yet."
SIGNING_IN: Final = "By signing in"
SHARED_ACCOUNT: Final = "Use an account the team shares, such as a support bot, and never your own."


class SystemOut(WireModel):
    system: SystemId
    name: str
    address: str | None = Field(description="Where its key points, as the deploy record keeps it.")
    account: str | None = Field(
        description="Who its key signs in as, when the key names one, by the name people know."
    )
    from_settings: bool = Field(
        description="Key Vault gives it through the platform's settings, so no person added it."
    )
    state: KeyState
    state_words: str | None = Field(
        description="What its last test said, in plain words: why it isn't working, or, for one "
        "that works, what the test did and didn't check. Null when there is nothing to add."
    )
    key_ends: Literal["day", "never", "unknown"] | None = Field(
        description="What an Admin said about the day its key ends. Null where the form doesn't "
        "ask, or for a key saved before it did."
    )
    key_ends_on: date | None = Field(description="That day, when they gave one.")
    key_ends_with_app: bool = Field(
        description="It is the secret of the app at the provider that ends then, and no token."
    )
    key_ends_soon: bool = Field(
        description="That day is 14 days away or less, as Home says it, or has passed."
    )
    tested_at: datetime | None
    added_by: UserId | None
    added_by_name: str | None
    added_at: datetime
    updated_by: UserId | None
    updated_by_name: str | None
    updated_at: datetime | None
    reads: list[str] = Field(
        description="What workflows can read with it, in the class file's words."
    )
    changes: list[str] = Field(
        description="What workflows can change or post with it, in the class file's words."
    )
    notes: list[str] = Field(
        description="What to know before giving its key, one plain line each, as that workflows "
        "read whatever Jira's or GitHub's key can read."
    )
    ours_only: bool = Field(
        description="Its key stays in the platform and never goes into n8n, so only our own "
        "blocks use it, and they only read (ADR 0078)."
    )


class OfferedOut(WireModel):
    system: SystemId
    name: str
    added: bool
    needs_setup: str | None = Field(
        description="Why it can't be added yet, in one plain sentence. It has no form then."
    )


class ApprovedChangesOut(WireModel):
    system: SystemId = Field(description="The system whose card it stands beside.")
    name: str
    address: str = Field(
        description="Where approved changes are written, as deploy records name it."
    )
    account: str | None = Field(
        description="Who the write connector signs in as, when its key names one."
    )
    changes: list[str] = Field(
        description="What our Make the approved changes block can change there, in the write "
        "registry's words."
    )


class SystemsView(WireModel):
    added: list[SystemOut]
    offered: list[OfferedOut] = Field(description="Every system, in the sketch's order.")
    you_can_change: bool = Field(description="True for an Operator.")
    approved_changes: ApprovedChangesOut | None = Field(
        description="The account our Make the approved changes block writes with. It is set in "
        "the platform's settings, so nobody changes it here. Null when the platform has none."
    )
    certificate_warnings: list[str] = Field(
        description="Each company certificate that ends within 14 days, or has ended, in one plain "
        "text. Empty for anyone who can't change systems."
    )


class ChoiceOut(WireModel):
    value: str
    label: str


class ShownWhen(WireModel):
    field: str
    values: list[str | float | bool]


class FieldOut(WireModel):
    name: str
    label: str
    kind: FieldKind
    required: bool
    default: str | float | bool | None
    placeholder: str | None
    choices: list[ChoiceOut]
    shown_when: list[ShownWhen] = Field(
        description="Shown only while each named field holds one of its values."
    )


class SignsInOut(WireModel):
    provider: str
    name: str
    returns_to: str = Field(
        description="The exact address the app at the provider sends people back to."
    )
    app_set_by: str | None = Field(description="Who set up the app here, or null before anyone.")
    app_set_at: datetime | None
    app_steps: list[str] = Field(
        description="How a person registers that app at the provider, one step each. Empty where "
        "one line says it."
    )
    app_secret_ends: bool = Field(
        description="The app's secret ends on a day there, so the form asks for it."
    )
    reads: str = Field(description="What workflows may do with Read.")
    changes: str = Field(description="What Read and change adds.")
    may_change: bool = Field(
        description="The sign-in in use may change something, so the form starts at Read and "
        "change. It starts at Read otherwise."
    )


class WayOut(WireModel):
    at: str | None = Field(
        description="The domain whose addresses connect this way, or null for any other address."
    )
    label: str | None = Field(description="What this way is called, when it has a name.")
    about: str | None = Field(description="What it is, in a line, when it has a name.")
    notes: list[str] = Field(description="What to know before connecting this way.")
    fields: list[FieldOut] = Field(description="What this way asks besides the address.")
    signs_in: SignsInOut | None = Field(
        description="Where a person signs in, for a way that asks no key. Null for any other."
    )


class SystemFormOut(WireModel):
    system: SystemId
    name: str
    notes: list[str] = Field(
        description="The same as the system's card says, shown first. What adding it pauses, if "
        "anything, comes before them."
    )
    ours_only: bool = Field(
        description="The platform asks for these fields itself, not n8n, which never gets the key."
    )
    fields: list[FieldOut] = Field(description="What the system needs, in n8n's order.")
    ways: list[WayOut] = Field(
        description="The ways to connect it, for a system whose address decides what its form "
        "asks next. The fields above are then only the address. Empty for any other system."
    )
    used_by: list[str] = Field(
        description="The live workflows that use the system now, from their deploy records. With "
        "the same address and account they use the new key, and with another they pause until each "
        "is deployed again."
    )


class SystemIn(WireIn):
    fields: dict[str, str | int | float | bool] = Field(
        description="Each field's value by its name. Sent once: a secret is never sent back."
    )
    yes: str | None = Field(
        default=None,
        max_length=100,
        description="What the last save gave back with its question, sent when the Admin agrees. "
        "It answers no other question.",
    )
    keep_untested: bool = Field(
        default=False,
        description="Keep the key as Not tested when nothing can test it. Without it, such a key "
        "is not saved and the call answers 409, so the Admin is asked first.",
    )


class MoveOut(WireModel):
    """Asked first, with nothing changed yet."""

    address: str | None
    account: str | None
    was_address: str | None
    was_account: str | None
    less: str | None = Field(
        description="What the new sign-in can do, when the one in use can do more."
    )
    pauses: list[str] = Field(
        description="The live workflows that pause until deployed again, if the Admin agrees."
    )


class SavedOut(WireModel):
    system: SystemOut | None = Field(description="The system, once the key is in use.")
    test: Literal["passed", "not_available"] | None = Field(
        description="The connection test passed, or nothing could test it, as when an upgrade of "
        "n8n drops its test for the system. Null when nothing was saved."
    )
    moves: MoveOut | None = Field(
        description="Asked first, with nothing saved: live workflows would pause."
    )
    yes: str | None = Field(description="What to send with the same fields to say yes to that.")


class RemoveIn(WireIn):
    yes: str | None = Field(
        default=None,
        max_length=100,
        description="What the last press asked the Admin to confirm, as that answer gave it. "
        "It answers no other question.",
    )


class RemoveAsksOut(WireModel):
    """Asked first, with nothing removed yet."""

    pauses: list[str] = Field(
        description="The live workflows this pauses until each is deployed again: every one that "
        "uses the system."
    )
    notes: list[str] = Field(
        description="What to know before saying yes, one plain line each, such as where to end the "
        "key at the system itself."
    )
    yes: str = Field(description="What to send to say yes to this.")


class RemovedOut(WireModel):
    removed: bool = Field(description="Neither the platform nor n8n holds the key any more.")
    asks: RemoveAsksOut | None = Field(description="Null once the key is removed.")


def move_out(asks: AsksFirst) -> MoveOut:
    now, was = asks.moves.now, asks.moves.was
    return MoveOut(
        address=now.address,
        account=now.account_name or now.account,
        was_address=None if was is None else was.points.address,
        was_account=None if was is None else was.points.account_name or was.points.account,
        less=None
        if not asks.moves.less
        else signing_in_at(asks.system).can(asks.moves.gives or ()),
        pauses=list(asks.pauses),
    )


def current_system_keys(request: Request) -> SystemKeys:
    keys: SystemKeys | None = getattr(request.app.state, "system_keys", None)
    if keys is None:
        raise HTTPException(status_code=503, detail=not_set_up(NOT_CONNECTED))
    return keys


CurrentSystemKeys = Annotated[SystemKeys, Depends(current_system_keys)]


def offered_attempts(request: Request) -> SignInAttempts | None:
    attempts: SignInAttempts | None = getattr(request.app.state, "sign_in_attempts", None)
    return attempts if attempts is not None and attempts.offered else None


def system_out(row: SystemRow) -> SystemOut:
    return SystemOut(
        system=row.system.id,
        name=row.system.name,
        address=row.address,
        account=row.account_name or row.account,
        from_settings=row.from_settings,
        state=row.state,
        state_words=row.state_words,
        key_ends=None if row.ends is None else row.ends.said,
        key_ends_on=None if row.ends is None else row.ends.on,
        key_ends_with_app=row.ends is not None and row.gives is not None,
        key_ends_soon=row.ends_soon,
        tested_at=row.tested_at,
        added_by=row.added_by,
        added_by_name=row.added_by_name,
        added_at=row.added_at,
        updated_by=row.updated_by,
        updated_by_name=row.updated_by_name,
        updated_at=row.updated_at,
        reads=list(row.uses.reads),
        changes=list(row.uses.changes),
        notes=list(row.notes),
        ours_only=row.ours_only,
    )


def form_out(drawn: SystemForm, used_by: Sequence[str] = ()) -> SystemFormOut:
    ways = ways_of(drawn)
    asked_by_a_way = {f.name for way in ways for f in way.fields}
    return SystemFormOut(
        system=drawn.system.id,
        name=drawn.system.name,
        notes=[*drawn.first, *(() if ways else drawn.system.notes)],
        ours_only=isinstance(drawn.form, OurForm),
        fields=[_field_out(f) for f in drawn.fields if f.name not in asked_by_a_way],
        ways=[
            WayOut(
                at=way.at,
                label=way.label,
                about=way.about,
                notes=list(way.notes),
                fields=[_field_out(f) for f in way.fields],
                signs_in=None,
            )
            for way in ways
        ],
        used_by=list(used_by),
    )


def with_signing_in(
    form: SystemFormOut,
    signs_in: SignInForm,
    provider: Provider,
    returns_to: str,
    app: AppNow | None,
    *,
    may_change: bool,
) -> SystemFormOut:
    """The form with signing in as a person after the service account at the same addresses, as
    the simpler way comes first (ADR 0071, section 2), or as the one way where a system takes no
    service account."""
    person = signs_in.as_a_person
    by = next((i for i, way in enumerate(form.ways) if way.at == signs_in.at), -1)
    signing_in = WayOut(
        at=signs_in.at,
        label=SIGNING_IN,
        about=SHARED_ACCOUNT if form.ways else f"{signs_in.about} {SHARED_ACCOUNT}",
        notes=list(signs_in.notes),
        fields=[],
        signs_in=SignsInOut(
            provider=provider.id,
            name=provider.name,
            returns_to=returns_to,
            app_set_by=None if app is None else app.set_by,
            app_set_at=None if app is None else app.set_at,
            app_steps=list(person.app_steps),
            app_secret_ends=provider.secret_ends,
            reads=person.read,
            changes=person.change,
            may_change=may_change,
        ),
    )
    ways = [*form.ways[: by + 1], signing_in, *form.ways[by + 1 :]]
    return form.model_copy(update={"ways": ways})


def _field_out(f: FormField) -> FieldOut:
    return FieldOut(
        name=f.name,
        label=f.label,
        kind=f.kind,
        required=f.required,
        default=f.default,
        placeholder=f.placeholder,
        choices=[ChoiceOut(value=c.value, label=c.label) for c in f.choices],
        shown_when=[ShownWhen(field=k, values=list(v)) for k, v in f.shown_when.items()],
    )


@router.get(
    "/api/v1/settings/systems",
    tags=["settings"],
    description="The systems added on Settings, Systems, and every system the platform offers.",
    responses={**SIGNED_IN, 503: error_response(NOT_CONNECTED)},
)
async def get_systems(principal: CurrentPrincipal, keys: CurrentSystemKeys) -> SystemsView:
    now = await keys.view()
    return SystemsView(
        added=[system_out(row) for row in now.added],
        offered=[
            OfferedOut(
                system=o.system.id,
                name=o.system.name,
                added=o.added,
                needs_setup=o.needs_setup,
            )
            for o in now.offered
        ],
        you_can_change=may_change_settings(principal.roles),
        approved_changes=approved_changes_out(now.approved_changes),
        certificate_warnings=list(now.certificate_warnings)
        if may_change_settings(principal.roles)
        else [],
    )


def approved_changes_out(found: ApprovedChanges | None) -> ApprovedChangesOut | None:
    if found is None:
        return None
    return ApprovedChangesOut(
        system="jira",
        name=found.name,
        address=found.address,
        account=found.account,
        changes=[write.name for write in NODE_WRITES if write.connector == "jira"],
    )


@router.get(
    "/api/v1/settings/systems/{system}/form",
    tags=["settings"],
    description="What the system's key needs, drawn from n8n's own description, or ours for a key "
    "n8n never gets.",
    responses={
        **SIGNED_IN,
        404: error_response(NO_SUCH_SYSTEM),
        409: error_response("The system needs setup the platform doesn't have yet"),
        503: error_response("n8n can't be read now"),
    },
)
async def get_system_form(
    system: str, principal: CurrentPrincipal, keys: CurrentSystemKeys, request: Request
) -> SystemFormOut:
    match await keys.form_to_fill(system):
        case None:
            raise HTTPException(status_code=404, detail=NO_SUCH_SYSTEM)
        case Refused(words):
            raise HTTPException(status_code=409, detail=words)
        case CantRead(words):
            raise HTTPException(status_code=503, detail=words)
        case drawn:
            form = form_out(drawn, await keys.used_by(drawn.system))
    attempts, provider = offered_attempts(request), provider_of(system)
    signs_in = sign_in_of(drawn.system)
    if attempts is None or provider is None or signs_in is None:
        return form
    app = await attempts.app_now(provider)
    row = await keys.row(drawn.system.id)
    may_change = row is not None and provider.changes in (row.gives or ())
    returns_to = attempts.returns_to(provider)
    return with_signing_in(form, signs_in, provider, returns_to, app, may_change=may_change)


@router.put(
    "/api/v1/settings/systems/{system}",
    tags=["settings"],
    description=(
        "Adds or renews a system's key. It is tested first, by n8n under a key of its own or, for "
        "a system n8n can't test well enough, by the platform with calls that only read. Nothing "
        "changes unless the test passes, or nothing can test it and the call says keep_untested. "
        "An address of the platform's own is refused before anything is asked. When live "
        "workflows would pause, it names them first and saves nothing until the same call comes "
        "with that yes. Any Operator may, with no approval."
    ),
    responses={
        **SETTINGS_EDITORS_ONLY,
        404: error_response(NO_SUCH_SYSTEM),
        409: error_response(UNTESTED),
        422: error_response("What was filled in, or the test, says the key won't work"),
        503: error_response(
            "It couldn't be tested now, the answer didn't say if the key works, or the key can't "
            "be kept"
        ),
    },
)
async def put_system(
    system: str, body: SystemIn, principal: SettingsEditor, keys: CurrentSystemKeys
) -> SavedOut:
    match await keys.save(system, body.fields, principal, body.yes, body.keep_untested):
        case None:
            raise HTTPException(status_code=404, detail=NO_SUCH_SYSTEM)
        case NotAnAdmin(words):
            raise HTTPException(status_code=403, detail=words)
        case Untested(words):
            raise HTTPException(status_code=409, detail=words)
        case Refused(words) | NotPassed(words):
            raise HTTPException(status_code=422, detail=words)
        case TryLater(words) | CantRead(words) | CantKeep(words):
            raise HTTPException(status_code=503, detail=words)
        case Saved(row, tested):
            return SavedOut(system=system_out(row), test=tested, moves=None, yes=None)
        case AsksFirst() as asks:
            return SavedOut(system=None, test=None, moves=move_out(asks), yes=asks.yes)


@router.post(
    "/api/v1/settings/systems/{system}/remove",
    tags=["settings"],
    description=(
        "Removes a system's key, with everything a sign-in holds: from n8n first, then from the "
        "platform. It always asks first, naming the live workflows that use the system, and "
        "removes nothing until the same call comes with that yes. Those workflows pause until each "
        "is deployed again. Any Admin may, with no approval."
    ),
    responses={
        **SETTINGS_EDITORS_ONLY,
        404: error_response(NOT_ADDED),
        409: error_response("Its key is set in the platform's settings"),
        503: error_response("It couldn't be removed now, so nothing changed"),
    },
)
async def remove_system(
    system: str, body: RemoveIn, principal: SettingsEditor, keys: CurrentSystemKeys
) -> RemovedOut:
    match await keys.remove(system, principal, body.yes):
        case None:
            raise HTTPException(status_code=404, detail=NOT_ADDED)
        case NotAnAdmin(words):
            raise HTTPException(status_code=403, detail=words)
        case Refused(words):
            raise HTTPException(status_code=409, detail=words)
        case TryLater(words):
            raise HTTPException(status_code=503, detail=words)
        case Removed():
            return RemovedOut(removed=True, asks=None)
        case AsksAboutRemoving(asks, notes):
            out = RemoveAsksOut(pauses=list(asks.pauses), notes=list(notes), yes=asks.yes)
            return RemovedOut(removed=False, asks=out)


@router.post(
    "/api/v1/settings/systems/{system}/check",
    tags=["settings"],
    description="Tests the key an added system has now, and keeps what it finds. It makes "
    "the platform call out to the system, so only an Operator may, as for adding it. A system "
    "the platform also checks as a connection, such as Jira, is checked there too once its key "
    "was found, so Home's Needs you says the same.",
    responses={
        **SETTINGS_EDITORS_ONLY,
        404: error_response(NOT_ADDED),
        503: error_response(
            "It couldn't be tested now, or the answer didn't say if the key works. The last "
            "result stays"
        ),
    },
)
async def check_system(
    system: str, principal: SettingsEditor, keys: CurrentSystemKeys, request: Request
) -> SystemOut:
    checked = await keys.check(system)
    if checked is None:
        raise HTTPException(status_code=404, detail=NOT_ADDED)
    connections: Connections | None = getattr(request.app.state, "connections", None)
    if connections is not None and system in CONNECTION_IDS:
        await connections.check_now(system)
    if isinstance(checked, TryLater):
        raise HTTPException(status_code=503, detail=checked.words)
    return system_out(checked)
