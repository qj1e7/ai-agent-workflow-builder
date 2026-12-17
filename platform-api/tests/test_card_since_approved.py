"""What a deploy's card starts from: the last version an Approver approved (ADR 0074, section 3)."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from platform_api.builder.deploy_compared import ApprovedVersion, BackTo, Since, edits_between
from platform_api.builder.deploy_decision import deploy_card
from platform_api.contracts.decision_card_stories import DEPLOYS
from tests.test_decision_card import lines

BOB_AND_DAN = ApprovedVersion(4, ("Bob", "Dan"), datetime(2026, 11, 3, 2, tzinfo=UTC))
EDITED = Since(BOB_AND_DAN, ("Added “Post in Slack”.",), 6, 2, (5, 6))
NOT_SHOWN = "The new value isn’t shown, because it may hold a secret."


def changed(since: Since | None, story: str = "change.waiting", **facts: Any) -> list[str]:
    page, asked = DEPLOYS[story]
    return lines(deploy_card(page.model_copy(update=facts), replace(asked, since=since)), "changed")


def test_the_list_starts_from_the_last_approved_version_and_says_who_approved_it():
    assert changed(EDITED) == [
        "Since version 4, approved by Bob and Dan on 3 Nov:",
        "Added “Post in Slack”.",
        "Versions 5 and 6 went live without an Approver."
        " 2 differences from version 6 are on the page.",
    ]


def test_an_approval_of_another_year_and_one_with_no_day_say_what_is_known():
    last_year = replace(BOB_AND_DAN, at=datetime(2025, 11, 3, 2, tzinfo=UTC))
    assert changed(replace(EDITED, approved=last_year))[0].endswith("on 3 Nov 2025:")
    unknown = replace(BOB_AND_DAN, at=None)
    said = changed(replace(EDITED, approved=unknown))[0]
    assert said == "Since version 4, approved by Bob and Dan:"


def test_the_version_in_use_that_was_approved_adds_no_line():
    assert changed(replace(EDITED, in_use=4, no_approver=())) == [
        "Since version 4, approved by Bob and Dan on 3 Nov:",
        "Added “Post in Slack”.",
    ]


def test_a_workflow_nobody_approved_before_says_so_and_points_to_the_page():
    assert changed(Since(None, None, 2, 1, (1, 2))) == [
        "No version of this workflow was approved before, so read all of it.",
        "Versions 1 and 2 went live without an Approver."
        " 1 difference from version 2 is on the page.",
    ]


def test_what_code_cant_compare_is_never_read_as_the_same():
    said = changed(replace(EDITED, edits=None, in_use_edits=None))
    assert said[1:] == [
        "We can’t compare this with version 4, so read all of it.",
        "Versions 5 and 6 went live without an Approver."
        " We can’t compare this with version 6, so read all of it.",
    ]


def test_going_back_says_whether_an_approver_approved_that_version():
    back = BackTo(2, None)
    assert changed(replace(EDITED, back_to=back))[0] == (
        "Goes back to version 2, as it was. No Approver approved that version."
    )
    bob = ApprovedVersion(2, ("Bob",), datetime(2026, 10, 12, 2, tzinfo=UTC))
    assert changed(replace(EDITED, back_to=replace(back, approved=bob)))[0] == (
        "Goes back to version 2, as it was. Bob approved that version on 12 Oct."
    )


def test_deploy_to_live_again_lists_the_edits_nobody_approved_and_never_the_same_version():
    said = changed(replace(EDITED, in_use=5, in_use_edits=0, no_approver=(5,)), "again.waiting")
    assert said[0].startswith("Jira: was https://acme.atlassian.net")
    assert said[1:] == [
        "Since version 4, approved by Bob and Dan on 3 Nov:",
        "Added “Post in Slack”.",
        "Version 5 went live without an Approver.",
    ]


def test_a_fix_still_says_what_it_is_for_before_the_list():
    said = changed(EDITED, "fix.waiting")
    assert said[:3] == [
        "A fix for a run that stopped.",
        "The cause: Jira has no project OLD.",
        "Since version 4, approved by Bob and Dan on 3 Nov:",
    ]


def test_a_request_from_before_the_last_approved_version_was_kept_draws_as_it_did():
    page, _ = DEPLOYS["change.waiting"]
    assert page.change is not None
    assert changed(None) == page.change.changes


def test_safety_a_name_in_an_edit_is_never_our_words():
    page, asked = DEPLOYS["change.waiting"]
    since = replace(EDITED, edits=("Added “<b>x</b>”.",))
    card = deploy_card(page, replace(asked, since=since))
    [edit] = [
        line
        for row in card.rows
        if row.about == "changed"
        for line in row.lines
        if "<b>" in "".join(piece.text for piece in line)
    ]
    assert [piece.ours for piece in edit] == [False]


def flow(*blocks: dict[str, Any], **connections: Any) -> dict[str, Any]:
    nodes = [{"typeVersion": 1, "position": [0, 0], "parameters": {}, **b} for b in blocks]
    return {"nodes": nodes, "connections": connections, "settings": {}}


def http(url: str, **parameters: Any) -> dict[str, Any]:
    kind = "n8n-nodes-base.httpRequest"
    return {"id": "h", "name": "Call it", "type": kind, "parameters": {"url": url, **parameters}}


@pytest.mark.parametrize(
    ("now", "said"),
    [
        (
            http("https://a.example", jsonBody="new words"),
            f"Changed “Call it”: jsonBody changed. {NOT_SHOWN}",
        ),
        (
            http("https://b.example"),
            "Changed “Call it”: the address changed from https://a.example to https://b.example.",
        ),
        (
            http("https://b.example/hook/abc"),
            "Changed “Call it”: the address changed from https://a.example to https://b.example."
            " The rest of the address isn’t shown, because it may hold a secret.",
        ),
        (
            http("={{ $json.where }}"),
            f"Changed “Call it”: the address changed from https://a.example. {NOT_SHOWN}",
        ),
    ],
)
def test_a_value_the_platform_wont_show_is_named_and_explained(now: dict[str, Any], said: str):
    assert edits_between(flow(http("https://a.example")), flow(now)) == (said,)


def test_a_key_with_another_id_is_a_changed_key():
    def with_key(key: str) -> dict[str, Any]:
        return flow({**http("https://a.example"), "credentials": {"jiraApi": {"id": key}}})

    assert edits_between(with_key("one"), with_key("two")) == ("Changed the key on “Call it”.",)


def test_a_setting_only_taken_away_has_no_new_value():
    before = flow(http("https://a.example", jsonBody="old"))
    assert edits_between(before, flow(http("https://a.example"))) == (
        "Changed “Call it”: jsonBody changed.",
    )


def test_a_version_the_platform_has_no_document_for_or_cant_read_is_not_compared():
    good = flow(http("https://a.example"))
    broken = flow(http("https://a.example"), http("https://b.example"))
    assert edits_between(good, deepcopy(good)) == ()
    assert edits_between(None, good) is None
    assert edits_between(broken, good) is None
    assert edits_between(good, broken) is None


def test_a_tool_moved_to_another_agent_is_not_the_same_workflow():
    agents = [
        {"id": n, "name": n, "type": "@n8n/n8n-nodes-langchain.agent"} for n in ("One", "Two")
    ]
    tool = {"id": "t", "name": "Tool", "type": "@n8n/n8n-nodes-langchain.toolHttpRequest"}

    def serves(agent: str) -> dict[str, Any]:
        link = {"node": agent, "type": "ai_tool", "index": 0}
        return flow(*agents, tool, Tool={"ai_tool": [[link]]})

    assert edits_between(serves("One"), serves("Two")) == ("Changed how the blocks connect.",)
