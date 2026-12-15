"""The risk labels (ADR 0070, section 2): every operation of every block n8n serves has one, and
the labels that look wrong by their names are named here, each with why."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from platform_api.orchestration.n8n_blocks import STARTS
from platform_api.orchestration.node_classes import NODE_CLASSES, OURS, OnType, Operations, Runs
from platform_api.orchestration.node_risks import (
    CUSTOM_CALL,
    NODE_RISKS,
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
labels are from its code in n8n 2.42.6, which deletes nothing."""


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


DELETES = re.compile(r"delet|trash|destroy|\bdrop|truncate\b|eras[ei]|purg|wipe|\bclear", re.I)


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


def test_every_field_is_one_n8n_has():
    for name, entry in NODE_RISKS.types.items():
        if not isinstance(entry, Labelled):
            continue
        for pick, fields in entry.fields.items():
            resource, _, operation = pick.partition(".")
            assert entry.label or (resource, operation) in labels(entry), (name, pick)
            for path in fields:
                assert field_exists(BLOCKS[name], path), (name, path)


def field_exists(block: Json, path: str) -> bool:
    for version in block["versions"]:
        found: list[Json] = version["parameters"]
        for part in path.split("."):
            at = [p for p in found if p.get("name") == part]
            found = [
                cast(Json, inner)
                for p in at
                for inner in (p.get("options") or [])
                if isinstance(inner, dict)
            ]
            if not at:
                break
        else:
            return True
    return False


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
    r"|\bshar[ei]|invit|\bkick|\bban\b|unban|permission|\brole|suspend|deactiv",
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
    "haloPSA user.create": CONTACT,
    "haloPSA user.update": CONTACT,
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
    "slack user.updateProfile": "It changes a name, a photo or a status.",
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


READS = re.compile(r"get|list|read|search|find|count|lookup|fetch", re.I)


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
    assert sounds == NOT_HIGH.keys()


@pytest.mark.parametrize(
    ("node_type", "version", "parameters", "label"),
    [
        ("gitlab", 1, {"resource": "release", "operation": "delete"}, "delete"),
        ("gitlab", 1, {"resource": "release", "operation": "create"}, "change"),
        ("gitlab", 1, {}, "change"),
        ("microsoftEntra", 1, {"resource": "user", "operation": "removeGroup"}, "access"),
        ("okta", 1, {"resource": "user", "operation": "delete"}, "access"),
        ("okta", 1, {"resource": "user", "operation": "getAll"}, "other"),
        # Keap's file resource and BambooHR's delete when no operation is written.
        ("keap", 1, {"resource": "file"}, "delete"),
        ("bambooHr", 1, {"resource": "file"}, "delete"),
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
