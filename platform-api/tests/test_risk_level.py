"""The risk level of a version (ADR 0070, section 2)."""

from typing import Any

import pytest

from platform_api.orchestration.node_classes import (
    NODE_CLASSES,
    OURS,
    OnType,
    Operations,
    Resources,
    Runs,
)
from platform_api.orchestration.risk_level import Reason, Risk, RiskBecause, risk_of
from platform_api.orchestration.workflow_check import Unreadable

type Json = dict[str, Any]
BASE = "n8n-nodes-base."


def node(name: str, node_type: str, version: float = 1, **more: Any) -> Json:
    return {
        "name": name,
        "type": node_type if "." in node_type else BASE + node_type,
        "typeVersion": version,
        "position": [0, 0],
        "parameters": {},
        **more,
    }


START = node("Every day", "scheduleTrigger", 1.2)
RECORD = node("Record the run", "CUSTOM.wabRecordTheRun")
READ = node("Read releases", "CUSTOM.wabRead", parameters={"source": "github_releases"})
AGENT = node("Summarise", "CUSTOM.wabAgent")
TELL = node("Tell the team", "CUSTOM.wabTell", parameters={"where": "channel"})
REPORT = [START, RECORD, READ, AGENT, TELL]
DELETE = node(
    "Remove old release",
    "gitlab",
    parameters={"resource": "release", "operation": "delete"},
)


def risk(*nodes: Json, tell_connected: bool = True, party: tuple[str, ...] = ()) -> Risk:
    document = {"nodes": list(nodes), "connections": {}, "settings": {}}
    return risk_of(document, tell_connected=tell_connected, connected_by_a_party=party)


def test_a_version_that_only_reads_and_tells_the_team_reads_and_reports():
    assert risk(*REPORT) == Risk("reads_and_reports")
    jira = node("Open tickets", "jira", parameters={"operation": "getAll"})
    tidy = node("Keep the late ones", "filter", 2.2)
    assert risk(*REPORT, jira, tidy) == Risk("reads_and_reports")


def test_a_report_needs_the_tell_flow_connected():
    assert risk(*REPORT, tell_connected=False) == Risk("normal", (Reason("tell_not_connected"),))
    assert risk(START, RECORD, READ, tell_connected=False) == Risk("reads_and_reports"), (
        "a version that tells nobody has no report to send anywhere"
    )


def test_a_party_who_connected_what_it_uses_leaves_it_at_normal():
    """Else one person could point a report at a place of their own and put it live alone."""
    assert risk(*REPORT, party=("the Tell flow", "Jira")) == Risk(
        "normal",
        (
            Reason("connected_by_a_party", "the Tell flow"),
            Reason("connected_by_a_party", "Jira"),
        ),
    )


@pytest.mark.parametrize(
    ("block", "because"),
    [
        (node("X", "CUSTOM.wabMakeApprovedChanges"), "change"),
        (node("X", "jira", parameters={"operation": "create"}), "change"),
        (node("X", "slack", 2.3, parameters={"operation": "post", "text": "Hi"}), "post"),
        (node("X", "gmail", 2.1, parameters={"operation": "send"}), "post"),
        (node("X", "httpRequest", 4.2, parameters={"url": "https://example.com"}), "cant_tell"),
        (node("X", "httpRequest", 4.2, parameters={"method": "POST"}), "cant_tell"),
        (node("X", "httpRequest", 4.2, parameters={"method": "={{ $json.m }}"}), "cant_tell"),
        (node("X", "code", 2), "cant_tell"),
        (node("X", "webhook", 2), "cant_tell"),
        (node("X", "jiraTrigger"), "cant_tell"),
        (node("X", "jira", parameters={"operation": "={{ $json.op }}"}), "cant_tell"),
        (node("X", "okta", parameters={"resource": "user", "operation": "getAll"}), "cant_tell"),
        (node("X", "nobodyMadeThis"), "cant_tell"),
        (node("X", "CUSTOM.wabNotOurs"), "cant_tell"),
        (node("X", "rssFeedRead", 1.2, parameters={"url": "={{ $json.link }}"}), "cant_tell"),
        (node("X", "rssFeedRead", 1.2, parameters={"url": "http://10.0.0.4/feed"}), "cant_tell"),
    ],
)
def test_anything_that_may_change_something_is_normal(block: Json, because: RiskBecause):
    assert risk(*REPORT, block) == Risk("normal", (Reason(because, "X"),))


@pytest.mark.parametrize(
    ("block", "because"),
    [
        (DELETE, "delete"),
        (node("X", "httpRequest", 4.2, parameters={"method": "DELETE"}), "delete"),
        (node("X", "httpRequest", 1, parameters={"requestMethod": "DELETE"}), "delete"),
        (
            node("X", "microsoftEntra", parameters={"resource": "user", "operation": "addGroup"}),
            "access",
        ),
        (
            node("X", "googleDrive", 3, parameters={"resource": "file", "operation": "share"}),
            "access",
        ),
        (
            node("X", "gitlabTool", parameters={"resource": "file", "operation": "delete"}),
            "delete",
        ),
        ({**DELETE, "disabled": True}, "delete"),
    ],
)
def test_one_delete_or_access_change_anywhere_is_high_risk(block: Json, because: RiskBecause):
    code = node("Tidy", "code", 2)
    found = risk(*REPORT, code, block, tell_connected=False, party=("Jira",))
    assert found == Risk("high", (Reason(because, block["name"]),)), "only what put it there"


def test_every_delete_and_access_change_is_named():
    share = node("Share it", "box", parameters={"resource": "file", "operation": "share"})
    assert risk(START, DELETE, share).reasons == (
        Reason("delete", "Remove old release"),
        Reason("access", "Share it"),
    )


def test_an_ask_an_approver_step_never_lowers_the_level():
    ask = node("Ask an Approver", "CUSTOM.wabAskForYes")
    assert risk(*REPORT, ask, DELETE).level == "high"


def test_a_document_that_is_no_workflow_has_no_level():
    with pytest.raises(Unreadable):
        risk_of({"nodes": "none"}, tell_connected=True, connected_by_a_party=())


NO_APPROVER: dict[str, str] = {
    "executionData": "save",
    "extractFromFile": "binaryToPropery csv fromIcs fromJson html ods pdf rtf text xls xlsx xml",
    "dateTime": (
        "addToDate extractDate formatDate getCurrentDate getTimeBetweenDates roundDate"
        " subtractFromDate"
    ),
    "github": (
        "file.get file.list issue.get organization.getMembers organization.getRepositories"
        " pullRequest.get pullRequest.getDiff pullRequest.getPatch release.get release.getAll"
        " repository.get repository.getIssues repository.getLicense repository.getProfile"
        " repository.getPullRequests repository.listPopularPaths repository.listReferrers"
        " review.get review.getAll user.getRepositories user.getUserIssues workflow.get"
        " workflow.getUsage workflow.list"
    ),
    "googleDrive": "drive.get drive.list file.download file.list fileFolder.search",
    "googleSheets": "sheet.read",
    "hackerNews": "all.getAll article.get user.get",
    "jira": (
        "issue.changelog issue.get issue.getAll issue.transitions issueAttachment.get"
        " issueAttachment.getAll issueComment.get issueComment.getAll user.get"
    ),
    "merge": (
        "append chooseBranch combine keepKeyMatches mergeByIndex mergeByKey multiplex passThrough"
        " removeKeyMatches wait"
    ),
    "removeDuplicates": "removeDuplicateInputItems removeItemsSeenInPreviousExecutions whole",
    "aggregate": "whole",
    "compareDatasets": "whole",
    "errorTrigger": "whole",
    "filter": "whole",
    "if": "whole",
    "limit": "whole",
    "manualTrigger": "whole",
    "markdown": "whole",
    "noOp": "whole",
    "renameKeys": "whole",
    "rssFeedRead": "whole",
    "scheduleTrigger": "whole",
    "set": "whole",
    "splitInBatches": "whole",
    "splitOut": "whole",
    "stickyNote": "whole",
    "stopAndError": "whole",
    "summarize": "whole",
    "switch": "whole",
    "xml": "whole",
}
"""Every block of n8n's, and what it may do, in a version that can go live with no Approver under
Ask by risk. Add one only after reading what it does."""


def test_every_operation_that_can_lead_to_no_approver_is_listed_here():
    found: dict[str, set[str]] = {}
    for name in NODE_CLASSES.names():
        entry = NODE_CLASSES.entry(name)
        if name.startswith(OURS) or not isinstance(entry, OnType):
            continue
        for version, classed in entry.versions.items():
            match classed:
                case Operations():
                    picks = {o: {classed.by: o} for o in classed.classes}
                case Resources():
                    picks = {
                        f"{r}.{o}": {"resource": r, "operation": o}
                        for r, offered in classed.operations.items()
                        if offered != "off"
                        for o in offered.classes
                    }
                case _:
                    picks = {"whole": {}}
            for said, picked in picks.items():
                verdict = NODE_CLASSES.verdict(name, float(version), picked)
                if isinstance(verdict, Runs) and verdict.on == "read":
                    found.setdefault(name.removeprefix(BASE), set()).add(said)
    assert {name: " ".join(sorted(said)) for name, said in found.items()} == NO_APPROVER
