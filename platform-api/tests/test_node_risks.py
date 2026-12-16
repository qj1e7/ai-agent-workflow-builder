"""The risk labels (ADR 0070, section 2): every operation of every block n8n serves has one, and
the labels that look wrong by their names are named here, each with why."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from platform_api.orchestration.n8n_blocks import STARTS
from platform_api.orchestration.node_classes import NODE_CLASSES, OURS, OnType, Operations, Runs
from platform_api.orchestration.node_risks import (
    CUSTOM_CALL,
    NODE_RISKS,
    REST,
    Label,
    Labelled,
)

type Json = dict[str, Any]

CATALOGUE = Path(__file__).parents[2] / "contracts" / "n8n" / "catalogue.json"
BLOCKS: Mapping[str, Json] = {
    name: block
    for name, block in json.loads(CATALOGUE.read_text())["blocks"].items()
    if "tool_of" not in block and not name.startswith(OURS)
}
"""Every block n8n serves, without the tools it makes of them, whose labels are the block's."""
BASE = "n8n-nodes-base."
LOADED_LATER = {BASE + "theHive": {"alert", "case", "observable", "task"}}
"""TheHive's editor loads these resources' operations as it opens, so the catalogue has none. Their
labels are from its code, which deletes nothing."""
READ_IN = "n8nio/n8n:2.42.6@"
"""The image whose code that was."""


def operations(block: Json) -> dict[tuple[str, str], str]:
    """Each operation n8n offers, by resource and value, with n8n's words for it."""
    return {
        (str(o.get("resource") or ""), str(o["value"])): f"{o['name']} {o.get('action', '')}"
        for version in block["versions"]
        for o in version.get("operations", [])
        if CUSTOM_CALL not in (o["value"], o.get("resource"))
    }


def parameters(block: Json, name: str) -> list[Json]:
    return [p for v in block["versions"] for p in v["parameters"] if p["name"] == name]


def labels(entry: Label | Labelled | None) -> dict[tuple[str, str], Label]:
    if not isinstance(entry, Labelled):
        return {}
    return {(r, o): label for r, picks in entry.picks.items() for o, label in picks.labels}


def listed(default: str | tuple[str, ...]) -> set[str]:
    return {default} if isinstance(default, str) else set(default)


def test_every_block_is_labelled_and_a_trigger_only_when_it_has_operations():
    unlabelled = {
        name
        for name, block in BLOCKS.items()
        if name not in NODE_RISKS.types and (name not in STARTS or operations(block))
    }
    assert not unlabelled
    assert not NODE_RISKS.types.keys() - BLOCKS.keys(), "n8n serves none of these"


def test_operations_the_catalogue_can_t_show_were_read_in_this_n8n():
    image = json.loads(CATALOGUE.read_text())["image"]
    assert image.startswith(READ_IN), "read TheHive's loadOptions again, then say which image"


def test_every_operation_has_a_label_and_no_other_does():
    """A new n8n version that adds an operation fails here until a person labels it."""
    for name, block in BLOCKS.items():
        if not (offered := operations(block)):
            continue
        held = {
            pick
            for pick in labels(NODE_RISKS.types[name])
            if pick[0] not in LOADED_LATER.get(name, ())
        }
        assert held == offered.keys(), name


def test_every_block_that_picks_another_way_labels_each_choice():
    for name, entry in NODE_RISKS.types.items():
        if not isinstance(entry, Labelled) or entry.by == "operation" or entry.label is not None:
            continue
        bys = [entry.by] if isinstance(entry.by, str) else list(entry.by)
        props = [p for by in bys for p in parameters(BLOCKS[name], by)]
        offered = {str(o["value"]) for p in props for o in p["options"]}
        assert {o for _, o in labels(entry)} == offered, name
        assert listed(entry.picks[""].default) == {p["default"] for p in props}, name
    http = NODE_RISKS.types[BASE + "httpRequest"]
    assert isinstance(http, Labelled) and isinstance(http.by, dict)
    for by, versions in http.by.items():
        assert {
            v
            for served in BLOCKS[BASE + "httpRequest"]["versions"]
            if any(p["name"] == by for p in served["parameters"])
            for v in served["versions"]
        } == set(versions)


DELETES = re.compile(
    r"delet|trash|destroy|\bdrop(?!down)|truncate\b|eras[ei]|purg|wipe|\bclear", re.I
)


def test_a_block_that_could_pick_a_delete_another_way_is_not_labelled_whole():
    """HTTP Request picks DELETE as its method, and FileMaker as its action."""
    for name, entry in NODE_RISKS.types.items():
        if isinstance(entry, Labelled) and entry.label is None:
            continue
        for version in BLOCKS[name]["versions"]:
            for p in version["parameters"]:
                if p["type"] != "options" or (name, p["name"]) == (BASE + "wait", "httpMethod"):
                    continue  # Wait's method is the one it listens for.
                found = [o for o in p.get("options", []) if DELETES.search(str(o.get("value")))]
                assert not found, (name, p["name"], found)


def test_what_a_block_does_when_nothing_is_picked_is_n8n_s_default():
    """n8n leaves a default out as it saves, and some blocks delete by default."""
    for name, block in BLOCKS.items():
        entry = NODE_RISKS.types.get(name)
        if not isinstance(entry, Labelled) or entry.by != "operation" or not entry.picks:
            continue
        resources: set[str] = set()
        for version in block["versions"]:
            props = version["parameters"]
            if not version.get("operations") and name not in LOADED_LATER:
                continue
            resources |= {p["default"] for p in props if p["name"] == "resource"} or {""}
            for p in (p for p in props if p["name"] == "operation"):
                shown = (p.get("displayOptions") or {}).get("show", {}).get("resource") or [""]
                for resource in shown:
                    if resource in entry.picks:
                        assert p["default"] in listed(entry.picks[resource].default), name
        assert resources == listed(entry.default), name


def settings(block: Json) -> list[tuple[str, Json, Json]]:
    """Every setting of a block by its dotted path, with what it shows for. One inside a list that
    a person adds rows to has `[]` in its path, which `at` can't follow."""

    def walk(props: list[Json], path: str, show: Json) -> list[tuple[str, Json, Json]]:
        found: list[tuple[str, Json, Json]] = []
        for p in props:
            here = f"{path}{p['name']}"
            shown = {**show, **((p.get("displayOptions") or {}).get("show") or {})}
            found.append((here, p, shown))
            inner = [o for o in p.get("options") or [] if isinstance(o, dict)]
            rows = "[]." if (p.get("typeOptions") or {}).get("multipleValues") else "."
            if p.get("type") == "collection":
                found += walk(inner, here + rows, shown)
            for group in inner if p.get("type") == "fixedCollection" else []:
                found += walk(group["values"], f"{here}.{group['name']}{rows}", shown)
        return found

    return [s for version in block["versions"] for s in walk(version["parameters"], "", {})]


def choices(setting: Json) -> list[Json]:
    """What a person can pick for it, in n8n's words."""
    if setting["type"] not in ("options", "multiOptions"):
        return []
    return [o for o in setting.get("options") or [] if isinstance(o, dict) and "value" in o]


def labelled_settings(entry: Labelled, pick: str, path: str) -> bool:
    """Whether the setting has a label there, or one it sits in does."""
    fields = entry.fields.get(pick, {})
    return any(path == at or path.startswith(at + ".") for at in fields)


@pytest.mark.parametrize(
    ("block", "resource", "operations", "risky", "label"),
    [
        ("slack", "userProfile", ["update"], {"additionalFields": {"user": "U1"}}, "access"),
        ("haloPSA", "user", ["create"], {"additionalFields": {"password": "x"}}, "access"),
        ("wooCommerce", "customer", ["create"], {"additionalFields": {"password": "x"}}, "access"),
        ("wooCommerce", "customer", ["update"], {"updateFields": {"password": "x"}}, "access"),
        ("magento2", "customer", ["create"], {"additionalFields": {"password": "x"}}, "access"),
        ("magento2", "customer", ["update"], {"updateFields": {"password": "x"}}, "access"),
        (
            "microsoftTeams",
            "onlineMeeting",
            ["update"],
            {"updateFields": {"lobbyBypassScope": "everyone"}},
            "access",
        ),
        (
            "zendesk",
            "organization",
            ["create"],
            {"additionalFields": {"domain_names": "example.com"}},
            "access",
        ),
        (
            "zendesk",
            "organization",
            ["update"],
            {"updateFields": {"domain_names": "example.com"}},
            "access",
        ),
        (
            "zammad",
            "organization",
            ["create"],
            {"additionalFields": {"domain": "example.com"}},
            "access",
        ),
        (
            "zammad",
            "organization",
            ["update"],
            {"updateFields": {"domain_assignment": True}},
            "access",
        ),
        ("gmail", "messageLabel", ["add"], {"labelIds": ["TRASH"]}, "delete"),
        ("gmail", "thread", ["addLabels"], {"labelIds": ["TRASH"]}, "delete"),
        ("serviceNow", "tableRecord", ["create", "update"], {"tableName": "sys_user"}, "access"),
        ("odoo", "custom", ["create", "update"], {"customResource": "res.groups"}, "access"),
        ("erpNext", "document", ["create", "update"], {"docType": "Has Role"}, "access"),
        (
            "microsoftDataverse",
            "row",
            ["create", "update", "upsert"],
            {"entitySet": {"__rl": True, "mode": "id", "value": "roles"}},
            "access",
        ),
    ],
)
def test_safety_the_setting_needs_two_on_every_operation_that_has_it(
    block: str, resource: str, operations: list[str], risky: Json, label: str
):
    for operation in operations:
        picks: Json = {"resource": resource, "operation": operation}
        assert NODE_RISKS.label(BASE + block, 1, picks) == "change"
        assert NODE_RISKS.label(BASE + block, 1, {**picks, **risky}) == label


def test_every_labelled_setting_and_value_is_one_n8n_has():
    for name, entry in NODE_RISKS.types.items():
        if not isinstance(entry, Labelled):
            continue
        offered = settings(BLOCKS[name])
        for pick, fields in entry.fields.items():
            resource, _, operation = pick.partition(".")
            assert entry.label or (resource, operation) in labels(entry), (name, pick)
            found: dict[str, list[Json]] = {}
            for path, setting, shown in offered:
                if all(
                    picked in shown.get(by, [picked])
                    for by, picked in (("resource", resource), ("operation", operation))
                ):
                    found.setdefault(path, []).append(setting)
            for path, label in fields.items():
                assert path in found, (name, pick, path)
                if isinstance(label, str):
                    continue
                values = {
                    str(value).casefold()
                    for p in found[path]
                    for value in (
                        [True, False]
                        if p["type"] == "boolean"
                        else [o["value"] for o in choices(p)]
                    )
                }
                if REST in label:
                    assert not values, (name, path, "n8n lists its values, so name each one")
                    assert all(value == value.casefold() for value in label), (name, path)
                else:
                    assert label.keys() == (values - {"false"}), (name, path)
                assert {"delete", "access"} & set(label.values()), (name, path)


def test_no_label_calls_what_the_class_file_reads_or_posts_high_risk():
    for name in NODE_CLASSES.names():
        entry = NODE_CLASSES.entry(name)
        if name.startswith(OURS) or not isinstance(entry, OnType) or name in STARTS:
            continue
        for version, classed in entry.versions.items():
            by = classed.by if isinstance(classed, Operations) else "operation"
            picks: list[Json] = [{}]
            if isinstance(classed, Operations):
                picks = [{by: o} for o in classed.classes]
            elif not isinstance(classed, str):
                picks = [
                    {"resource": r, "operation": o}
                    for r, at in classed.operations.items()
                    if at != "off"
                    for o in at.classes
                ]
            for picked in picks:
                verdict = NODE_CLASSES.verdict(name, float(version), picked)
                if isinstance(verdict, Runs):
                    label = NODE_RISKS.label(name, float(version), picked)
                    assert label == ("change" if verdict.on == "notice" else "other"), (
                        name,
                        version,
                        picked,
                    )


SOUNDS_HIGH = re.compile(
    r"delet|remov|trash|destroy|\bdrop|truncat|eras[ei]|purg|wipe|\bclear|\bpop\b|\bvoid\b|revok"
    r"|\bshar[ei]|invit|\bkick|\bban\b|unban|permission|\brole|suspend|deactiv|\breset",
    re.I,
)


ACCOUNTS = re.compile(
    r"(user|member|admin|group|team|worker|agent|requester|requesterGroup|userGroup|invite|collaborator|panelist)s?",
    re.I,
)
"""Resources that may be an account of the system, or who is in what."""


def spaced(value: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value)


MARK = "It puts a mark on or off, and what was marked stays."
A_LIST = "It puts a contact on or off a mailing list or a segment, and the contact stays."
A_LINK = "It unlinks two records, and both stay."
UNDO = "It brings something back."
DATA = "It only reshapes the run's own items."
CONTACT = "It is a contact or a customer, not an account of the system."
A_LOGIN = "It is a customer. A password, or switching one off or on, counts as a field."
THE_GROUP = "It changes the group itself, not who is in it."
A_DRIVE = "It makes a drive, or renames or restyles it. Its restrictions count as a field."

NOT_HIGH: Mapping[str, str] = {
    "actionNetwork personTag.remove": MARK,
    "activeCampaign contactList.remove": A_LIST,
    "activeCampaign contactTag.remove": MARK,
    "asana taskProject.remove": A_LINK,
    "asana taskTag.remove": MARK,
    "autopilot contactList.remove": A_LIST,
    "awsElb listenerCertificate.remove": A_LINK,
    "clickUp taskList.remove": A_LINK,
    "clickUp taskTag.remove": MARK,
    "clickUp timeEntryTag.remove": MARK,
    "confluence page.removeLabel": MARK,
    "convertKit tagSubscriber.delete": MARK,
    "currents run.reset": "It runs the tests that failed again.",
    "customerIo segment.remove": A_LIST,
    "discourse group.create": THE_GROUP,
    "discourse group.update": THE_GROUP,
    "elasticSecurity caseTag.remove": MARK,
    "freshservice requester.create": CONTACT,
    "freshservice requester.update": CONTACT,
    "freshservice requesterGroup.create": THE_GROUP,
    "freshservice requesterGroup.update": THE_GROUP,
    "gmail message.removeLabels": MARK,
    "gmail messageLabel.remove": MARK,
    "gmail thread.removeLabels": MARK,
    "gmail thread.untrash": UNDO,
    "goToWebinar panelist.create": "It asks someone to speak at a webinar.",
    "goToWebinar panelist.reinvite": "It asks someone to speak at a webinar.",
    "googleBooks bookshelfVolume.remove": A_LINK,
    "googleDrive drive.create": A_DRIVE,
    "googleDrive drive.update": A_DRIVE,
    "grafana team.create": THE_GROUP,
    "grafana team.update": THE_GROUP,
    "haloPSA user.create": A_LOGIN,
    "haloPSA user.update": A_LOGIN,
    "hubspot contactList.remove": A_LIST,
    "intercom user.create": CONTACT,
    "intercom user.update": CONTACT,
    "itemLists .removeDuplicates": DATA,
    "itemLists itemList.removeDuplicates": DATA,
    "iterable user.upsert": CONTACT,
    "iterable userList.remove": A_LIST,
    "keap contactTag.delete": MARK,
    "mailchimp member.create": CONTACT,
    "mailchimp member.update": CONTACT,
    "mailchimp memberTag.delete": MARK,
    "mattermost channel.restore": UNDO,
    "mattermost reaction.delete": MARK,
    "mautic campaignContact.remove": A_LIST,
    "mautic companyContact.remove": A_LINK,
    "mautic contact.editDoNotContactList": A_LIST,
    "mautic contactSegment.remove": A_LIST,
    "microsoftTeams channelMessage.undoSoftDeleteMessage": UNDO,
    "microsoftTeams chatMessage.undoSoftDeleteMessage": UNDO,
    "misp eventTag.remove": MARK,
    "monicaCrm contactTag.remove": MARK,
    "n8n workflow.deactivate": "It turns a workflow off, and the block is held.",
    "onfleet team.autoDispatch": "It hands tasks out to a team.",
    "orbit member.update": CONTACT,
    "orbit member.upsert": CONTACT,
    "pipedrive dealProduct.remove": A_LINK,
    "rabbitmq .deleteMessage": "It says a message is dealt with, as each reader of a queue does.",
    "redis .pop": "It takes the next item off a list, as each reader of a queue does.",
    "removeDuplicates .clearDeduplicationHistory": "It clears only what n8n remembers for the run.",
    "removeDuplicates .removeDuplicateInputItems": DATA,
    "removeDuplicates .removeItemsSeenInPreviousExecutions": DATA,
    "seaTable link.remove": A_LINK,
    "seaTable row.unlock": MARK,
    "securityScorecard portfolioCompany.remove": A_LINK,
    "segment group.add": CONTACT,
    "sendy subscriber.remove": A_LIST,
    "sentryIo team.create": THE_GROUP,
    "sentryIo team.update": THE_GROUP,
    "slack reaction.remove": MARK,
    "slack star.delete": MARK,
    "slack user.updateProfile": "It is your own name or status. An email, or another person, counts"
    " as a field.",
    "slack userGroup.create": THE_GROUP,
    "slack userGroup.disable": THE_GROUP,
    "slack userGroup.enable": THE_GROUP,
    "slack userGroup.update": THE_GROUP,
    "trello label.removeLabel": MARK,
    "vero user.addTags": MARK,
    "vero user.alias": CONTACT,
    "vero user.create": CONTACT,
    "vero user.removeTags": MARK,
    "vero user.resubscribe": A_LIST,
    "vero user.unsubscribe": A_LIST,
    "zammad group.create": THE_GROUP,
    "zammad group.update": THE_GROUP,
}
"""Each operation whose words sound like a delete or an access change but that isn't high risk."""


READS = re.compile(r"(?i:get|list|read|search|find|count|lookup|fetch)(?!.*(And|Or)[A-Z])")
"""One that reads and then does something, such as findOneAndDelete, is no read."""


def test_an_operation_that_sounds_high_risk_is_unless_a_person_said_why_not():
    """Catches a wrong label, and a new operation labelled in a hurry."""
    sounds = {
        f"{name.rpartition('.')[2]} {resource}.{operation}"
        for name, block in BLOCKS.items()
        for (resource, operation), words in operations(block).items()
        if not READS.match(operation)
        and labels(NODE_RISKS.types[name])[resource, operation] not in ("delete", "access")
        and (
            SOUNDS_HIGH.search(f"{spaced(operation)} {words}")
            or (
                ACCOUNTS.fullmatch(resource)
                and labels(NODE_RISKS.types[name])[resource, operation] == "change"
            )
        )
    }
    assert sorted(sounds - NOT_HIGH.keys()) == [], "label it, or say here why it isn't high risk"
    assert sorted(NOT_HIGH.keys() - sounds) == [], "these need no reason any more"


SWITCHES = re.compile(r"\b(delet|trash|clear|purg|wip(e|ing)|eras|destroy|remov)", re.I)
OPENS = re.compile(
    r"\b(acl|public|privacy|private|visib|shar(e|ed|ing)|permission|grant|role|admin|anyone"
    r"|restrict|access|collaborat|distribution)",
    re.I,
)
NEW = re.compile(r"create|upload|copy|install|addNote", re.I)


def said(*lines: str) -> list[str]:
    return " ".join(lines).split()


ON_SOMETHING_NEW = said(
    "asana:additionalFields.privacy_setting citrixAdc:caPrivateKeyFileFormat",
    "citrixAdc:caPrivateKeyFileName citrixAdc:privateKeyFileName citrixAdc:privateKeyFormat",
    "clockify:additionalFields.isPublic cloudflare:privateKey confluence:options.private",
    "egoi:additionalFields.status freshservice:additionalFields.visible_from",
    "freshservice:additionalFields.visible_till freshservice:visibility freshservice:visibleFrom",
    "googleCalendar:additionalFields.visibility",
    "googleDrive:options.capabilities.canChangeCopyRequiresWriterPermissionRestriction",
    "googleDrive:options.capabilities.canChangeDomainUsersOnlyRestriction",
    "googleDrive:options.capabilities.canChangeDriveMembersOnlyRestriction",
    "googleDrive:options.capabilities.canDeleteChildren",
    "googleDrive:options.capabilities.canDeleteDrive",
    "googleDrive:options.capabilities.canManageMembers",
    "googleDrive:options.capabilities.canShare googleDrive:options.capabilities.canTrashChildren",
    "googleDrive:options.copyRequiresWriterPermission",
    "googleDrive:options.restrictions.adminManagedRestrictions",
    "googleDrive:options.restrictions.copyRequiresWriterPermission",
    "googleTasks:additionalFields.deleted microsoftTeams:members.member[].role",
    "misp:additionalFields.sharing_group_id pipedrive:additionalFields.status",
    "pipedrive:additionalFields.visible_to salesforce:additionalFields.isPrivate",
    "salesforce:options.isPrivate securityScorecard:privacy slack:additionalFields.isPrivate",
    "slack:channelVisibility theHive:status twist:additionalFields.public",
    "wekan:additionalFields.isAdmin wooCommerce:additionalFields.status",
    "zammad:additionalFields.shared zulip:additionalFields.historyPublicToSubscribers",
)
"""On something the operation makes. Nothing that was there is gone, and nobody outside gets in:
each sets who inside the system sees it, or marks it deleted from the start."""
NOT_A_RISK = {
    "who may answer, or what happens to the message they answer": said(
        "slack:approvers slack:postDecisionBehavior telegram:approverIds",
        "telegram:postDecisionBehavior",
    ),
    "how a message, a post or a ticket looks and who reads it, which is sending it": said(
        "ciscoWebex:additionalFields.attachmentsUi.attachmentValues[].elementsUi"
        ".elementValues[].isVisible",
        "jira:notificationRecipientsRestrictionsJson linkedIn:additionalFields.visibility",
        "linkedIn:shareMediaCategory mandrill:options.viewContentLink medium:publication",
        "medium:publicationId telegram:replyKeyboardRemove.remove_keyboard telegram:replyMarkup",
        "urlScanIo:additionalFields.visibility zammad:article.articleDetails.visibility",
        "zendesk:updateFields.publicReply",
    ),
    "a detail of the record that only sounds like access": said(
        "discord:options.nsfw goToWebinar:additionalFields.purchasingRole",
        "hubspot:additionalFields.buyingRole hubspot:additionalFields.employmentRole",
        "hubspot:additionalFields.employmentSubRole hubspot:additionalFields.isPublic",
        "hubspot:updateFields.isPublic invoiceNinja:additionalFields.privateNotes",
        "invoiceNinja:additionalFields.publicNotes magento2:additionalFields.visibility",
        "magento2:updateFields.visibility microsoftDynamicsCrm:additionalFields.sharesoutstanding",
        "microsoftDynamicsCrm:updateFields.sharesoutstanding npm:distTagName",
        "pipedrive:updateFields.public_description",
        "wooCommerce:additionalFields.catalogVisibility",
        "wooCommerce:updateFields.catalogVisibility youTube:options.publicStatsViewable",
        "youTube:updateFields.publicStatsViewable",
    ),
    "how or where the block works, not what it leaves behind": said(
        "awsTranscribe:options.vocabularyFilterMethod azureStorage:options.accessTier",
        "databricks:directAccessIndexSpec gmail:labelListVisibility gmail:messageListVisibility",
        "gmail:options.labelListVisibility gmail:options.messageListVisibility",
        "googleDrive:driveId googleDrive:options.fields googleDrive:options.keepRevisionForever",
        "googleDrive:updateFields.keepRevisionForever",
        "googleDrive:options.useDomainAdminAccess microsoftExcel:resourceTarget",
        "microsoftOneDrive:parentReference.shareId microsoftOneDrive:resourceTarget",
        "mySql:options.selectDistinct openAi:messages.values[].role rabbitmq:options.autoDelete",
        "removeDuplicates:options.removeOtherFields",
    ),
    "part of an edit to a record that stays": said(
        "cortex:parameters.values.status googleDocs:actionsUi.actionFields[].action",
        "mautic:action microsoftDataverse:upsertOptions.allowElasticTableReplacement",
        "microsoftTeams:attendees.attendee[].role microsoftTeams:updateFields.removeAllAttendees",
        "microsoftTeams:updateFields.attendees.attendee[].role openAi:options.removeCustomTools",
        "seaTable:options.append",
        "sentryIo:additionalFields.commits.commitProperties[].patchSet.patchSetProperties[].type",
        "sentryIo:updateFields.commits.commitProperties[].patchSet.patchSetProperties[].type",
    ),
    "read only when the ownership of a file is handed over, which is access already": said(
        "googleDrive:options.moveToNewOwnersRoot"
    ),
}
"""Each setting whose words sound like a delete or an access change but that isn't high risk."""


def sounds_high(setting: Json) -> bool:
    if setting["type"] in ("collection", "fixedCollection"):
        return False  # It holds nothing itself, and each setting in it is asked about.
    words = f"{spaced(setting['name'].replace('_', ' '))} {setting.get('displayName', '')}"
    if setting["type"] == "boolean" and SWITCHES.search(
        f"{words} {setting.get('description', '')}"
    ):
        return True
    picks = [f"{spaced(str(o['value']))} {o.get('name', '')}" for o in choices(setting)]
    return bool(OPENS.search(words)) or any(
        DELETES.search(pick) or re.search(r"\bremove", pick, re.I) for pick in picks
    )


def test_a_setting_that_sounds_high_risk_is_unless_a_person_said_why_not():
    """Catches Move to Trash beside an update, and the next one n8n adds."""
    found: dict[str, set[str]] = {}
    for name, block in BLOCKS.items():
        held = NODE_RISKS.types.get(name, "other")
        entry = Labelled(label=held) if isinstance(held, str) else held
        bys = {entry.by} if isinstance(entry.by, str) else entry.by.keys()
        changes = [
            (r, o)
            for (r, o), label in (labels(entry) or {("", ""): entry.label}).items()
            if label == "change"
        ]
        for path, setting, show in settings(block):
            if path in {"resource", *bys} or not sounds_high(setting):
                continue
            for resource, operation in changes:
                shown = (not resource or resource in (show.get("resource") or [resource])) and all(
                    operation in (show.get(by) or [operation]) for by in bys
                )
                pick = f"{resource}.{operation}"
                if shown and not labelled_settings(entry, pick, path):
                    found.setdefault(f"{name.rpartition('.')[2]}:{path}", set()).add(operation)
    excused = [*ON_SOMETHING_NEW, *(each for group in NOT_A_RISK.values() for each in group)]
    assert len(excused) == len(set(excused))
    assert sorted(found.keys() - set(excused)) == [], (
        "label it, or say above why it isn't high risk"
    )
    assert sorted(set(excused) - found.keys()) == [], "these need no reason any more"
    old = {
        name: ops
        for name in ON_SOMETHING_NEW
        for ops in [found[name]]
        if not all(NEW.search(o) for o in ops)
    }
    assert not old, "it sets something that was there already"


@pytest.mark.parametrize(
    ("node_type", "version", "parameters", "label"),
    [
        ("gitlab", 1, {"resource": "release", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "release", "operation": "create"}, "change"),
        ("gitlab", 1, {}, "change"),
        ("microsoftEntra", 1, {"resource": "user", "operation": "removeGroup"}, "access"),
        ("okta", 1, {"resource": "user", "operation": "delete"}, "access"),
        ("okta", 1, {"resource": "user", "operation": "getAll"}, "other"),
        # BambooHR says who may see the file on every edit, even when nobody set it.
        ("bambooHr", 1, {"resource": "file", "operation": "update"}, "access"),
        ("bambooHr", 1, {"resource": "employeeDocument", "operation": "update"}, "access"),
        ("bambooHr", 1, {"resource": "file", "operation": "upload"}, "access"),
        # So does SecurityScorecard, and n8n leaves its default, shared, out of what it keeps.
        ("securityScorecard", 1, {"resource": "portfolio", "operation": "update"}, "access"),
        # What others outside, or everyone in Metabase, can read from then on.
        ("misp", 1, {"resource": "event", "operation": "publish"}, "access"),
        ("metabase", 1, {"resource": "databases", "operation": "addNewDatasource"}, "access"),
        # Its history is gone, and Firebase's Create replaces all that is stored at the path.
        ("uptimeRobot", 1, {"resource": "monitor", "operation": "reset"}, "delete"),
        ("googleFirebaseRealtimeDatabase", 1, {}, "delete"),
        ("googleFirebaseRealtimeDatabase", 1, {"operation": "push"}, "change"),
        # Keap's file resource and BambooHR's delete when no operation is written.
        ("keap", 1, {"resource": "file"}, "delete"),
        ("bambooHr", 1, {"resource": "file"}, "delete"),
        ("keap", 1, {"resource": "={{ 'file' }}"}, "delete"),
        ("bambooHr", 1, {"resource": "={{ 'file' }}"}, "delete"),
        # Postgres has no resource in version 1, and a hidden one later.
        ("postgres", 2.6, {"operation": "deleteTable"}, "delete"),
        ("postgres", 2.6, {"resource": "database", "operation": "deleteTable"}, "delete"),
        ("postgres", 2.6, {"operation": "upsert"}, "change"),
        ("postgres", 1, {"operation": "executeQuery"}, "other"),
        # AWS Transcribe names a resource, and lists its operations under none.
        ("awsTranscribe", 1, {"resource": "transcriptionJob", "operation": "delete"}, "delete"),
        ("awsTranscribe", 1, {"operation": "delete"}, "delete"),
        # ConvertKit's default here is an operation it doesn't offer, so n8n does nothing.
        ("convertKit", 1, {"resource": "tagSubscriber"}, "other"),
        ("gitlabTool", 1, {"resource": "file", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "release", "operation": "={{ $json.op }}"}, "other"),
        ("gitlab", 1, {"resource": "={{ 'release' }}", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "={{ 'release' }}", "operation": "create"}, "change"),
        ("httpRequest", 4.2, {"resource": "={{ 1 }}", "method": "DELETE"}, "delete"),
        ("ftp", 1, {"resource": ["x"], "operation": "delete"}, "delete"),
        ("awsTranscribe", 1, {"resource": "={{ 1 }}", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "bogus", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "release", "operation": CUSTOM_CALL}, "other"),
        ("gitlab", 1, {"resource": CUSTOM_CALL}, "other"),
        ("gitlab", 1, {"resource": "release", "operation": ["delete"]}, "other"),
        ("gitlab", 9, {"resource": "release", "operation": "delete"}, "delete"),
        ("httpRequest", 4.2, {"method": "DELETE"}, "delete"),
        ("httpRequest", 4.2, {"method": "delete"}, "delete"),
        ("httpRequest", 2, {"requestMethod": "DELETE"}, "delete"),
        ("httpRequest", 4.2, {"requestMethod": "DELETE"}, "other"),
        ("httpRequest", 2, {"method": "DELETE"}, "other"),
        ("httpRequest", 99, {"requestMethod": "DELETE"}, "delete"),
        ("httpRequest", 4.2, {"method": "POST"}, "other"),
        ("httpRequest", 4.2, {"method": "={{ $json.method }}"}, "other"),
        ("httpRequest", 4.2, {}, "other"),
        ("httpRequestTool", 4.2, {"method": "DELETE"}, "delete"),
        ("facebookGraphApi", 1, {"httpRequestMethod": "DELETE"}, "delete"),
        ("filemaker", 1, {"action": "delete"}, "delete"),
        ("code", 2, {"jsCode": "delete everything"}, "other"),
        ("kafka", 1, {}, "change"),
        ("nobodyMadeThis", 1, {"operation": "delete"}, "other"),
    ],
)
def test_a_block_is_labelled_by_what_it_is_set_to_do(
    node_type: str, version: float, parameters: Json, label: Label
):
    assert NODE_RISKS.label(BASE + node_type, version, parameters) == label


PINECONE = "@n8n/n8n-nodes-langchain.vectorStorePinecone"
ASANA = {"resource": "project", "operation": "update"}
PROFILE = {"resource": "user", "operation": "updateProfile"}
HALO = {"resource": "user", "operation": "update"}
MEETING = {"resource": "onlineMeeting", "operation": "create"}
LABELS = {"resource": "message", "operation": "addLabels"}
MOVE = {"resource": "message", "operation": "move"}
RECORD = {"resource": "tableRecord", "operation": "update"}
MODEL = {"resource": "custom", "operation": "create"}
DOCUMENT = {"resource": "document", "operation": "create"}
NAMED = {"resource": "document", "operation": "update"}
INCIDENT = {"resource": "incident", "operation": "update"}
CONTACT_EDIT = {"resource": "contact", "operation": "update"}
CHROMEBOOK = {"resource": "device", "operation": "changeStatus"}
ROW = {"resource": "row", "operation": "upsert"}


def picked(value: str, name: str | None = None) -> Json:
    """What n8n keeps of something picked from a list: its value, and the name that was shown."""
    kept = {"__rl": True, "mode": "list" if name else "id", "value": value}
    return {**kept, "cachedResultName": name} if name else kept


@pytest.mark.parametrize(
    ("node_type", "parameters", "label"),
    [
        (PINECONE, {"mode": "insert"}, "change"),
        (PINECONE, {"mode": "insert", "options": {"clearNamespace": True}}, "delete"),
        (PINECONE, {"mode": "insert", "options": {"clearNamespace": False}}, "change"),
        (PINECONE, {"mode": "insert", "options": {"clearNamespace": "={{ $json.all }}"}}, "other"),
        (PINECONE, {"mode": "load", "options": {"clearNamespace": True}}, "other"),
        (PINECONE + "Insert", {"clearNamespace": True}, "delete"),
        (PINECONE + "Insert", {}, "change"),
        (BASE + "asana", {**ASANA, "updateFields": {"name": "Plan"}}, "change"),
        (BASE + "asana", {**ASANA, "updateFields": {"privacy_setting": "private"}}, "access"),
        (
            BASE + "asana",
            {**ASANA, "updateFields": {"privacy_setting": "={{ $json.p }}"}},
            "access",
        ),
        (
            BASE + "clockify",
            {"resource": "project", "operation": "update", "updateFields": {"isPublic": False}},
            "access",
        ),
        (BASE + "keap", {"resource": "file", "operation": "upload", "isPublic": False}, "change"),
        (BASE + "keap", {"resource": "file", "operation": "upload", "isPublic": True}, "access"),
        (BASE + "awsS3", {"operation": "upload"}, "change"),
        (
            BASE + "awsS3",
            {"operation": "upload", "additionalFields": {"acl": "private"}},
            "change",
        ),
        (
            BASE + "googleDrive",
            {"resource": "file", "operation": "update", "options": {"trashed": True}},
            "delete",
        ),
        (
            BASE + "googleDrive",
            {"resource": "file", "operation": "update", "updateFields": {"trashed": True}},
            "delete",
        ),
        (
            BASE + "googleDrive",
            {"resource": "file", "operation": "update", "options": {"trashed": False}},
            "change",
        ),
        (
            BASE + "pipedrive",
            {"resource": "deal", "operation": "update", "updateFields": {"status": "deleted"}},
            "delete",
        ),
        (
            BASE + "pipedrive",
            {"resource": "deal", "operation": "update", "updateFields": {"status": "won"}},
            "change",
        ),
        (
            BASE + "misp",
            {
                "resource": "feed",
                "operation": "create",
                "additionalFields": {"distribution": 3.0},
            },
            "access",
        ),
        # S3 takes the name AWS gives it too, so a value n8n doesn't offer is the strictest.
        (
            BASE + "awsS3",
            {"operation": "upload", "additionalFields": {"acl": "public-read"}},
            "access",
        ),
        (
            BASE + "googleCalendar",
            {
                "resource": "event",
                "operation": "update",
                "updateFields": {"visibility": "default"},
            },
            "access",
        ),
        # What the team lead decided on 16 Dec 2026: two people only when the setting is risky.
        (BASE + "slack", {**PROFILE, "options": {"status": {}}}, "change"),
        (BASE + "slack", {**PROFILE, "options": {"email": "a@example.com"}}, "access"),
        (BASE + "slack", {**PROFILE, "options": {"user": "U1"}}, "access"),
        (BASE + "haloPSA", {**HALO, "updateFields": {"name": "Ann"}}, "change"),
        (BASE + "haloPSA", {**HALO, "updateFields": {"inactive": False}}, "access"),
        (BASE + "haloPSA", {**HALO, "updateFields": {"password": "={{ $json.p }}"}}, "access"),
        (
            BASE + "microsoftTeams",
            {**MEETING, "options": {"lobbyBypassScope": "everyone"}},
            "access",
        ),
        (
            BASE + "microsoftTeams",
            {**MEETING, "options": {"lobbyBypassScope": "invited"}},
            "change",
        ),
        # A list the system holds, so the file names what is risky in it. `*` is the rest.
        (BASE + "gmail", {**LABELS, "labelIds": ["INBOX", "TRASH"]}, "delete"),
        (BASE + "gmail", {**LABELS, "labelIds": ["INBOX", "Label_7"]}, "change"),
        (BASE + "gmail", {**LABELS, "labelIds": ["INBOX", "={{ $json.label }}"]}, "other"),
        (BASE + "gmail", {**LABELS, "labelIds": ["TRASH", "={{ $json.label }}"]}, "delete"),
        (BASE + "gmail", {**LABELS, "labelIds": "={{ $json.labels }}"}, "other"),
        (BASE + "microsoftOutlook", {**MOVE, "folderId": "deleteditems"}, "delete"),
        (
            BASE + "microsoftOutlook",
            {**MOVE, "folderId": picked("AAMk1", "Deleted Items")},
            "delete",
        ),
        (
            BASE + "microsoftOutlook",
            {**MOVE, "folderId": picked("AAMk1", "Deleted Items/Old")},
            "delete",
        ),
        (BASE + "microsoftOutlook", {**MOVE, "folderId": picked("AAMk2", "Archive")}, "other"),
        (
            BASE + "microsoftOutlook",
            {**MOVE, "folderId": picked("https://outlook.office365.com/mail/deleteditems/id/AA")},
            "delete",
        ),
        (BASE + "microsoftOutlook", {**MOVE, "folderId": "recoverableitemsdeletions"}, "delete"),
        (BASE + "microsoftOutlook", {**MOVE, "folderId": picked("={{ $json.to }}")}, "other"),
        (
            BASE + "microsoftOutlook",
            {**MOVE, "operation": "update", "updateFields": {"folderId": "deleteditems"}},
            "delete",
        ),
        (
            BASE + "microsoftOutlook",
            {**MOVE, "operation": "update", "updateFields": {"isRead": True}},
            "change",
        ),
        (BASE + "serviceNow", {**RECORD, "tableName": "sys_user_has_role"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "SYS_USER"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "change_request"}, "change"),
        (BASE + "serviceNow", {**RECORD, "tableName": "={{ $json.table }}"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "u_our_own_table"}, "access"),
        (BASE + "microsoftDataverse", {**ROW, "entitySet": picked("")}, "other"),
        # The table's name is put in a web address as it is, so one that could lead to another
        # table counts as the strictest.
        (BASE + "serviceNow", {**RECORD, "tableName": "incident/../sys_user"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "sys%5Fuser"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "sys_\tuser"}, "access"),
        # So does the record's id, beside an ordinary table.
        (BASE + "serviceNow", {**RECORD, "tableName": "incident", "id": "5f2a"}, "change"),
        (
            BASE + "serviceNow",
            {**RECORD, "tableName": "incident", "id": "../sys_user/5f"},
            "access",
        ),
        (BASE + "serviceNow", {**RECORD, "tableName": "..", "id": "5f"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": ".", "id": "5f"}, "access"),
        (BASE + "erpNext", {**NAMED, "docType": "Task", "documentName": "SINV/2026/001"}, "change"),
        (BASE + "erpNext", {**NAMED, "docType": "Task", "documentName": "../User/ann"}, "access"),
        (BASE + "erpNext", {**NAMED, "docType": "Task", "documentName": ".%2E/User/ann"}, "access"),
        (BASE + "serviceNow", {**INCIDENT, "id": "5f2a"}, "change"),
        (BASE + "serviceNow", {**INCIDENT, "id": "../sys_user/5f"}, "access"),
        # n8n keeps a document type as it goes in the address, with %20 for a space.
        (BASE + "erpNext", {**DOCUMENT, "docType": "Sales%20Order"}, "change"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "User%20Permission"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "Custom%20Role"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "%55ser"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "User%20"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "%53YS_USER"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "Task%252F..%252FUser"}, "access"),
        # ServiceNow keeps its contacts among its users.
        (BASE + "serviceNow", {**RECORD, "tableName": "customer_contact"}, "access"),
        # A record that is code can change who has access, whoever runs it.
        (BASE + "erpNext", {**DOCUMENT, "docType": "Server%20Script"}, "access"),
        (BASE + "odoo", {**MODEL, "customResource": picked("ir.actions.server")}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "sys_script_include"}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "sysevent_script_action"}, "access"),
        (BASE + "odoo", {**MODEL, "customResource": picked("ir.config_parameter")}, "access"),
        (BASE + "odoo", {**MODEL, "customResource": picked("auth.oauth.provider")}, "access"),
        (BASE + "serviceNow", {**RECORD, "tableName": "oauth_entity"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "Social%20Login%20Key"}, "access"),
        # One can be made public.
        (BASE + "odoo", {**MODEL, "customResource": picked("ir.attachment")}, "access"),
        # Whether a contact may see all the tickets of their company.
        (BASE + "freshdesk", {**CONTACT_EDIT, "additionalFields": {"job_title": "Lead"}}, "change"),
        (
            BASE + "freshdesk",
            {**CONTACT_EDIT, "additionalFields": {"view_all_tickets": False}},
            "access",
        ),
        (BASE + "gSuiteAdmin", {**CHROMEBOOK, "action": "disable"}, "access"),
        (BASE + "gSuiteAdmin", {**CHROMEBOOK, "action": "reenable"}, "change"),
        (BASE + "gSuiteAdmin", CHROMEBOOK, "change"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "Sales Order"}, "change"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "User"}, "access"),
        (BASE + "erpNext", {**DOCUMENT, "docType": "Task\\..\\User"}, "access"),
        (
            BASE + "microsoftDataverse",
            {**ROW, "entitySet": picked("accounts", "Account")},
            "change",
        ),
        (
            BASE + "microsoftDataverse",
            {**ROW, "entitySet": picked("systemusers", "User")},
            "access",
        ),
        (BASE + "microsoftDataverse", {**ROW, "entitySet": picked("x/../teams")}, "access"),
        (BASE + "microsoftDataverse", {**ROW, "entitySet": picked(" systemusers ")}, "access"),
        (BASE + "odoo", {**MODEL, "customResource": picked("res.users", "User")}, "access"),
        (BASE + "odoo", {**MODEL, "customResource": picked("res.partner", "Contact")}, "change"),
        # An expression in place of all the settings may hold anything.
        (BASE + "asana", {**ASANA, "updateFields": "={{ $json.changes }}"}, "other"),
        (PINECONE, {"mode": "insert", "options": "={{ $json.options }}"}, "other"),
        (PINECONE, {"mode": "insert", "options": [{"clearNamespace": True}]}, "other"),
        (
            BASE + "awsS3",
            {"operation": "upload", "additionalFields": {"acl": "publicRead"}},
            "access",
        ),
    ],
)
def test_a_field_that_deletes_or_changes_access_counts_when_it_is_set(
    node_type: str, parameters: Json, label: Label
):
    assert NODE_RISKS.label(node_type, 1, parameters) == label


@pytest.mark.parametrize(
    ("entry", "says"),
    [
        ({"picks": {"": {"default": "a", "delete": ["a"], "other": ["a"]}}}, "labelled twice"),
        ({"label": "change", "picks": {"": {"default": "a", "delete": ["a"]}}}, "never both"),
        ({"fields": {}}, "never both"),
    ],
)
def test_the_file_may_not_say_two_things_of_one_operation(entry: Json, says: str):
    with pytest.raises(ValueError, match=says):
        Labelled.model_validate(entry)
