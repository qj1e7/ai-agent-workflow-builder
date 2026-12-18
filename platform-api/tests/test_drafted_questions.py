"""A drafted workflow's questions and Edit in n8n (ADR 0051, build step 7), in platform-api with
the drafter, n8n, the sandbox n8n and Teams faked: one question at a time, each answer a new
revision made by code with no model, the never-guessed kinds read only by code, the approval held
until nothing is needed, and a copy changed in the sandbox n8n read back and checked again (ADR
0058, decision 3)."""

from typing import Any

import pytest

from platform_api.builder.drafted_settings import (
    ANY_APPROVER,
    APPROVERS,
    NO_FLOW,
    TWO_APPROVERS,
)
from platform_api.builder.drafted_workflows import (
    IN_N8N_NOW,
    KEY_IN_N8N,
    KEY_PASTED,
    KEYS_WAIT,
    NO_EDITING,
)
from platform_api.orchestration import WorkflowPlan
from platform_api.orchestration.sandbox_staff import DIDNT_ANSWER, SET_PASSWORD
from tests.test_drafted_layout import block, release_check, setting, wire
from tests.test_drafted_workflows import EDITOR, Lab, drafted, lab

pytestmark = pytest.mark.anyio

__all__ = ["lab"]


def setting_of(view: dict[str, Any], setting_id: str) -> dict[str, Any]:
    return next(s for s in view["settings"] if s["id"] == setting_id)


async def test_the_run_time_is_asked_how_often_then_at_what_time_and_never_guessed(lab: Lab):
    lab.drafter.answers = [drafted(release_check(run_time=None))]
    view = await lab.start(answered=False)

    assert (view["question"], view["revision"]) == ("run_time", 1)
    asked = setting_of(view, "run_time")
    assert asked["question"] == "How often should it run?"
    assert [c["label"] for c in asked["choices"]] == ["Every day", "Weekdays", "Mondays", "Fridays"]

    view = await lab.answer(view, "run_time", choice="monday")
    asked = setting_of(view, "run_time")
    assert (view["revision"], view["card_revision"], view["question"]) == (2, 1, "run_time")
    assert (asked["question"], asked["typed"]) == ("Mondays, at what time?", "Type a time")

    unread = await lab.answer(view, "run_time", typed="9", status=409)
    assert unread["detail"].startswith("I couldn’t read a time in that.")
    view = await lab.answer(view, "run_time", typed="9:30")

    asked = setting_of(view, "run_time")
    assert (asked["mark"], asked["value"], asked["said"]) == (
        "filled",
        "every Monday at 9:30",
        "You typed it",
    )
    assert view["question"] == APPROVERS
    assert len(lab.drafter.asked) == 1, "an answer never asks the model"


async def test_the_approval_is_held_until_nothing_is_needed(lab: Lab):
    view = await lab.start(answered=False)

    assert (view["question"], view["needed"], view["can_deploy"]) == (APPROVERS, 1, False)
    assert view["why_not_deploy"] == "Answer 1 question first"
    assert (await lab.deploy(view["drafted_id"], view["revision"])).status_code == 409
    approvers = setting_of(view, APPROVERS)
    assert approvers["question"] == "Who approves “Make the ticket” on each run?"
    assert [c["value"] for c in approvers["choices"]] == [ANY_APPROVER, TWO_APPROVERS]

    view = await lab.mine((await lab.answer(view, APPROVERS, choice=ANY_APPROVER))["drafted_id"])

    assert (view["needed"], view["can_deploy"], view["question"]) == (0, True, None)
    assert (await lab.deploy(view["drafted_id"], view["revision"])).status_code == 200


async def test_a_choice_the_question_doesn_t_offer_is_refused(lab: Lab):
    plan = release_check().model_dump()
    plan["settings"][2].update({"value": None, "mark": "needed"})
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start(answered=False)

    assert view["question"] == "jira_project"
    assert [c["value"] for c in setting_of(view, "jira_project")["choices"]] == ["MOCK"]
    refused = await lab.answer(view, "jira_project", choice="SECRET", status=409)
    assert refused["detail"] == "Pick one of the choices."
    view = await lab.answer(view, "jira_project", choice="MOCK")
    assert setting_of(view, "jira_project")["mark"] == "filled"


CLOSED_THIS_WEEK = "statusCategory = Done AND resolved >= startOfWeek() ORDER BY resolved DESC"
"""The JQL the drafter wrote for the walkthrough's request (3 Dec 2026)."""


def told_after_a_read(source: str, kind: str, query: str | None = None) -> WorkflowPlan:
    """A read of a place nobody has named yet, then our Tell: the walkthrough's "Every Friday at
    5pm, read the Jira tickets closed this week and tell the team in Teams", as drafted."""
    read = {"source": source, "place": f"<<{kind}>>"} | ({"query": query} if query else {})
    return WorkflowPlan.model_validate(
        {
            "name": "Closed this week",
            "blocks": [
                block("Every Friday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block("Read it", "CUSTOM.wabRead", 1, **read),
                block("Tell the team", "CUSTOM.wabTell", 1, where="channel", what="result"),
            ],
            "wires": [wire("Every Friday", "Read it"), wire("Read it", "Tell the team")],
            "settings": [
                setting("run_time", "run_time", "friday 17:00", "Every Friday", "rule"),
                setting(kind, kind, None, "Read it", "place"),
            ],
        }
    )


@pytest.mark.parametrize(
    ("source", "kind", "query", "place"),
    [
        ("jira_tickets", "jira_project", CLOSED_THIS_WEEK, "MOCK"),
        ("confluence_page", "confluence_page", None, "123456"),
    ],
)
async def test_a_read_asks_for_a_place_the_team_may_read_and_the_answer_is_not_flagged(
    lab: Lab, source: str, kind: str, query: str | None, place: str
):
    """The one Jira question also asks for a change's project, so it offers the team's projects
    until DG14's lists read Jira's. A Confluence page comes from the listed pages."""
    lab.drafter.answers = [drafted(told_after_a_read(source, kind, query))]
    view = await lab.start(answered=False)

    asked = setting_of(view, kind)
    assert (view["question"], asked["waits"]) == (kind, None)
    assert [c["value"] for c in asked["choices"]] == [place]
    view = await lab.answer(view, kind, choice=place)
    # The one thing that looks risky is that Teams isn't connected here, so the Tell posts nothing.
    assert (view["needed"], view["risky"], view["report"]["flags"]) == (0, 1, [])


async def test_a_flag_a_needed_place_causes_is_not_counted_while_it_is_asked(lab: Lab):
    plan = release_check(run_time=None).model_dump()
    plan["settings"][2].update({"value": None, "mark": "needed"})
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start(answered=False)

    assert (view["risky"], view["needed"]) == (0, 3)
    assert view["report"]["flags"] == []


async def test_a_typed_answer_shaped_like_a_key_is_refused_before_anything_is_kept(lab: Lab):
    plan = release_check().model_dump()
    plan["blocks"][1]["parameters"]["place"] = "<<repository>>"
    plan["settings"][1].update({"value": "fastapi/fastapi", "mark": "guessed"})
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start(answered=False)

    typed = "ghp_abcdefghijklmnopqrstuvwxyz0123"
    refused = await lab.answer(view, "repository", typed=typed, status=409)

    assert refused["detail"] == KEY_PASTED
    after = await lab.read(view["drafted_id"])
    assert after["revision"] == view["revision"]
    async with lab.db.connection("builder") as conn:
        rows = await (await conn.execute("SELECT words FROM builder.drafted_revisions")).fetchall()
    assert all(typed not in str(row["words"]) for row in rows)


async def test_a_guessed_setting_shows_as_a_guess_that_can_be_changed(lab: Lab):
    plan = release_check().model_dump()
    plan["settings"][1].update({"value": "fastapi/fastapi", "mark": "guessed"})
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start()

    guess = setting_of(view, "repository")
    assert (guess["mark"], guess["said"], guess["typed"]) == ("guessed", "I guessed", "Type one")
    view = await lab.answer(view, "repository", typed="langchain-ai/langgraph")

    changed = setting_of(view, "repository")
    assert (changed["mark"], changed["value"], changed["said"]) == (
        "filled",
        "langchain-ai/langgraph",
        "You typed it",
    )
    seen_by_bob = setting_of(await lab.read(view["drafted_id"]), "repository")
    assert seen_by_bob["said"] == "Alice typed it"


async def test_whoever_answers_is_a_party_to_the_set_up_approval(lab: Lab):
    view = await lab.start(user="carol", answered=False)
    view = await lab.answer(view, APPROVERS, user="alice", choice=ANY_APPROVER)
    sent = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()

    page = await lab.call(
        "alice", "GET", f"/api/v1/deploy-approvals/{sent['approval']['approval_id']}"
    )
    assert page.json()["you_can_decide"] is False


async def test_the_approval_page_tells_the_sender_what_the_card_tells_her(lab: Lab):
    """Walk, 12 Dec 2026: after Carol pressed Deploy to live on her own draft, its card said
    "You sent it, and only an Approver can decide it." and the approval page "Only an Approver
    can decide a deploy." One fact, one line."""
    view = await lab.start(user="carol")
    sent = (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).json()
    card = await lab.call("carol", "GET", f"/api/v1/drafted-workflows/{view['drafted_id']}")
    path = f"/api/v1/deploy-approvals/{sent['approval']['approval_id']}"

    page = (await lab.call("carol", "GET", path)).json()

    said = "Waiting for an Approver. You sent it, and only an Approver can decide it."
    assert card.json()["why_not_deploy"] == said
    assert (page["you_can_decide"], page["why_not"]) == (False, said)


async def test_whoever_only_answered_reads_a_reason_that_is_true_of_them(lab: Lab):
    """Review, 12 Dec 2026: Alice only answered a question on Carol's draft, so "You changed it"
    wasn't true. One line holds for every kind of party who neither made nor sent it."""
    view = await lab.start(user="carol", answered=False)
    view = await lab.answer(view, APPROVERS, user="alice", choice=ANY_APPROVER)
    assert (await lab.deploy(view["drafted_id"], view["revision"], user="carol")).status_code == 200

    alice = await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{view['drafted_id']}")

    assert alice.json()["why_not_deploy"] == (
        "Waiting for an Approver. You helped shape it, so you can’t approve it."
    )


async def test_a_write_by_one_of_n8n_s_own_blocks_waits_for_a_write_key_and_is_never_asked(
    lab: Lab,
):
    plan = release_check().model_dump()
    plan["blocks"].append(
        block("Close the issue", "n8n-nodes-base.github", 1.1, resource="issue", operation="edit")
    )
    plan["wires"].append(wire("Make the ticket", "Close the issue"))
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start()

    key = setting_of(view, "key:Close the issue")
    assert (key["mark"], key["choices"], key["typed"]) == ("needed", [], None)
    assert "later step" in key["waits"]
    assert view["question"] is None
    assert view["can_deploy"] is False
    assert view["why_not_deploy"] == KEYS_WAIT


async def test_a_block_that_can_t_run_here_is_never_asked_for_where_it_sends(lab: Lab):
    """Walk 18 Dec, polish 9: the card asked "Which email address should it send to?" for an
    Outlook block, which the platform can't add, so the email would never go."""
    plan = release_check().model_dump()
    plan["blocks"].append(
        block(
            "Email open bugs",
            "n8n-nodes-base.microsoftOutlook",
            2,
            resource="message",
            operation="send",
            subject="Open bugs",
            toRecipients="<<address>>",
        )
    )
    plan["wires"].append(wire("Read new releases", "Email open bugs"))
    plan["settings"].append(setting("address", "address", None, "Email open bugs", "toRecipients"))
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start()

    address = setting_of(view, "address")
    assert (address["mark"], address["choices"], address["typed"]) == ("needed", [], None)
    assert address["waits"] == "“Email open bugs” can’t run on this platform, so it isn’t asked."
    assert view["question"] != "address"
    assert "no_platform_key" in [f["rule"] for f in view["report"]["flags"]]


async def opened(lab: Lab, view: dict[str, Any], user: str = "alice") -> dict[str, Any]:
    r = await lab.call(
        user,
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n",
        {"revision": view["revision"]},
    )
    assert r.status_code == 200, r.text
    return r.json()


def copy_of(lab: Lab, view: dict[str, Any]) -> dict[str, Any]:
    """The copy open in the sandbox n8n, as it holds it now, for a test to change."""
    return lab.sandbox.held[view["sandbox"]["workflow_id"]]


async def test_edit_in_n8n_opens_the_sandbox_copy_and_done_reads_it_back_checked_again(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id = view["drafted_id"]
    assert (view["can_edit_in_n8n"], view["sandbox"]["state"]) == (True, "built")
    assert (await lab.read(drafted_id))["can_edit_in_n8n"] is False, "Bob is an Approver"

    workflow_id = view["sandbox"]["workflow_id"]
    held = (await opened(lab, view))["in_n8n"]
    assert held["by"] == "alice" and held["editor_url"] == f"{EDITOR}/workflow/{workflow_id}"
    assert lab.sandbox.spaces[workflow_id] == "alice@example.test", "in her own space there"
    assert all("credentials" not in node for node in copy_of(lab, view)["nodes"])
    assert lab.n8n.saved == [], "never the platform's n8n"
    assert (await lab.read(drafted_id))["in_n8n"]["editor_url"] is None, "only for the opener"
    again = await opened(lab, view)
    assert again["in_n8n"]["since"] == held["since"], "opening it again changes nothing"

    for refused in (
        await lab.deploy(drafted_id, view["revision"]),
        await lab.call(
            "alice",
            "POST",
            f"/api/v1/drafted-workflows/{drafted_id}/changes",
            {"words": "post at 10:00 instead", "revision": view["revision"]},
        ),
    ):
        assert (refused.status_code, refused.json()["detail"]) == (409, IN_N8N_NOW)

    for node in copy_of(lab, view)["nodes"]:
        if node["name"] == "Every Monday":
            node["parameters"]["rule"]["interval"][0]["triggerAtHour"] = 17
    by_carol = await lab.call("carol", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")
    assert by_carol.status_code == 403
    carol_answers = await lab.answer(
        await lab.read(drafted_id), APPROVERS, "carol", choice=ANY_APPROVER, status=409
    )
    assert carol_answers["detail"].startswith("Alice has it open in n8n since ")
    done = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")

    assert done.status_code == 200, done.text
    after = done.json()
    assert (after["made_by"], after["revision"], after["card_revision"]) == ("n8n", 3, 3)
    assert after["in_n8n"] is None
    assert (await lab.mine(drafted_id))["can_deploy"] is True, "once its copy is built"
    run_time = setting_of(after, "run_time")
    assert (run_time["value"], run_time["said"]) == ("every Monday at 17:00", "You typed it in n8n")
    assert setting_of(after, APPROVERS)["said"] == "You chose"
    assert len(lab.drafter.asked) == 1, "a read-back never asks the model"
    final = await lab.mine(drafted_id)
    assert final["sandbox"]["workflow_id"] == workflow_id, "her copy is the new revision's"
    assert final["can_edit_in_n8n"] is True
    assert lab.sandbox.removed == [] and lab.n8n.saved == []


async def test_what_n8n_holds_that_a_plan_can_t_comes_back_as_words_and_stays_there(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    await opened(lab, view)
    for node in copy_of(lab, view)["nodes"]:
        if node["name"] == "Read new releases":
            node["onError"] = "continueRegularOutput"

    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n/done"
    done = await lab.call("alice", "POST", path)

    assert done.status_code == 409
    assert "onError" in done.json()["detail"]
    assert (await lab.read(view["drafted_id"]))["in_n8n"] is not None
    assert lab.sandbox.removed == [] and len(lab.sandbox.adopted) <= 1


TOKEN = "ghp_" + "Zx9" * 12
"""Shaped like a GitHub token, made at run time so no scanner reads it as a leaked one."""


def nested(nodes: list[dict[str, Any]]) -> None:
    for node in nodes:
        if node["name"] == "Propose a ticket":
            node["parameters"]["options"] = {"labels": [{"text": f"see {TOKEN}"}]}


def in_a_header(nodes: list[dict[str, Any]]) -> None:
    nodes.append(
        {
            "id": "n-http",
            "name": "Call it",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [0, 0],
            "parameters": {
                "method": "GET",
                "url": "https://api.example.com/x",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [{"name": "Authorization", "value": f"Bearer {TOKEN}"}]
                },
            },
        }
    )


def in_code(nodes: list[dict[str, Any]]) -> None:
    nodes.append(
        {
            "id": "n-code",
            "name": "Shape it",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [0, 0],
            "parameters": {"jsCode": f"const key = '{TOKEN}';\nreturn items;"},
        }
    )


def in_an_expression(nodes: list[dict[str, Any]]) -> None:
    for node in nodes:
        if node["name"] == "Propose a ticket":
            node["parameters"]["title"] = f"={{{{ 'token=' + '{TOKEN}' }}}}"


def in_a_name(nodes: list[dict[str, Any]]) -> None:
    for node in nodes:
        if node["type"] == "CUSTOM.wabAskForYes":
            node["name"] = f"Ask {TOKEN}"


@pytest.mark.parametrize("hide", [nested, in_a_header, in_code, in_an_expression, in_a_name])
async def test_a_key_typed_in_the_sandbox_is_never_read_back_kept_or_echoed(lab: Lab, hide: Any):
    view = await lab.mine((await lab.start())["drafted_id"])
    drafted_id = view["drafted_id"]
    await opened(lab, view)
    hide(copy_of(lab, view)["nodes"])
    async with lab.db.connection("builder") as conn:
        before = await (
            await conn.execute("SELECT count(*) AS n FROM builder.drafted_revisions")
        ).fetchone()

    done = await lab.call("alice", "POST", f"/api/v1/drafted-workflows/{drafted_id}/n8n/done")

    assert done.status_code == 409
    assert TOKEN not in done.text
    assert done.json()["detail"] == KEY_IN_N8N
    async with lab.db.connection("builder") as conn:
        rows = await (await conn.execute("SELECT * FROM builder.drafted_revisions")).fetchall()
    assert before is not None and len(rows) == before["n"], "nothing new was kept"
    assert all(TOKEN not in str(dict(row)) for row in rows)
    assert lab.sandbox.removed == [], "it stays in n8n, to be put right there"
    assert (await lab.read(drafted_id))["in_n8n"] is not None


async def test_a_value_shaped_like_a_key_is_never_shown_even_if_one_slips_in(lab: Lab):
    plan = release_check().model_dump()
    plan["settings"][1].update({"value": TOKEN, "mark": "guessed"})
    lab.drafter.answers = [drafted(WorkflowPlan.model_validate(plan))]
    view = await lab.start()

    assert TOKEN not in str(view)
    assert setting_of(view, "repository")["value"] == "(hidden, looks like a key)"


async def test_only_an_operator_with_n8n_access_can_edit_in_n8n(lab: Lab):
    lab.editors.with_access = frozenset({"carol"})
    view = await lab.mine((await lab.start())["drafted_id"])

    assert view["can_edit_in_n8n"] is False
    assert (await lab.mine(view["drafted_id"], "carol"))["can_edit_in_n8n"] is True
    refused = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n",
        {"revision": view["revision"]},
    )
    assert refused.status_code == 403
    assert lab.sandbox.spaces == {} and lab.n8n.saved == []


async def test_edit_in_n8n_isn_t_offered_or_taken_where_there_is_no_sandbox(lab: Lab):
    lab.editors.offered = False
    view = await lab.mine((await lab.start())["drafted_id"])

    assert view["can_edit_in_n8n"] is False
    refused = await lab.call(
        "alice",
        "POST",
        f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n",
        {"revision": view["revision"]},
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, NO_EDITING)
    assert lab.sandbox.spaces == {} and lab.n8n.saved == []


async def test_edit_in_n8n_waits_for_a_ready_account_and_says_why(lab: Lab):
    lab.editors.waiting = frozenset({"alice"})
    view = await lab.mine((await lab.start())["drafted_id"])
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/n8n"
    body = {"revision": view["revision"]}

    assert view["can_edit_in_n8n"] is True, "the button says why when pressed"
    waiting = await lab.call("alice", "POST", path, body)
    assert (waiting.status_code, waiting.json()["detail"]) == (409, SET_PASSWORD)
    lab.editors.waiting = frozenset()
    lab.sandbox.accounts = frozenset()
    gone = await lab.call("alice", "POST", path, body)
    assert gone.status_code == 409 and "made no account" in gone.json()["detail"]
    lab.sandbox.down = True
    down = await lab.call("alice", "POST", path, body)
    assert (down.status_code, down.json()["detail"]) == (503, DIDNT_ANSWER)
    assert (await lab.read(view["drafted_id"]))["in_n8n"] is None


async def test_a_copy_lost_since_it_was_built_is_made_again_when_opened(lab: Lab):
    view = await lab.mine((await lab.start())["drafted_id"])
    lost = view["sandbox"]["workflow_id"]
    lab.sandbox.n8n.pop(lost)

    held = (await opened(lab, view))["in_n8n"]

    assert held["editor_url"] != f"{EDITOR}/workflow/{lost}"
    after = await lab.call("alice", "GET", f"/api/v1/drafted-workflows/{view['drafted_id']}")
    workflow_id = after.json()["sandbox"]["workflow_id"]
    assert held["editor_url"] == f"{EDITOR}/workflow/{workflow_id}"
    assert lab.sandbox.spaces == {workflow_id: "alice@example.test"}


def told(where: str = "channel") -> WorkflowPlan:
    """Every Monday, new releases, then our Tell where the drafter put it: the walk's "tell me"
    became the team's Teams channel (18 Dec 2026, polish 8)."""
    return WorkflowPlan.model_validate(
        {
            "name": "Release news",
            "blocks": [
                block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block(
                    "Read new releases",
                    "CUSTOM.wabRead",
                    1,
                    source="github_releases",
                    place="<<repository>>",
                ),
                block("Tell me", "CUSTOM.wabTell", 1, where=where, what="result"),
            ],
            "wires": [
                wire("Every Monday", "Read new releases"),
                wire("Read new releases", "Tell me"),
            ],
            "settings": [
                setting("run_time", "run_time", "monday 09:00", "Every Monday", "rule"),
                setting(
                    "repository",
                    "repository",
                    "langchain-ai/langgraph",
                    "Read new releases",
                    "place",
                ),
            ],
        }
    )


TELL_ME = "tell:Tell me"
NEW_RELEASES = "Every Monday at 9am, tell me about new releases of langchain-ai/langgraph"


async def test_where_a_tell_posts_is_a_guess_changed_only_to_a_place_the_tell_flow_posts_to(
    lab: Lab,
):
    lab.drafter.answers = [drafted(told())]
    view = await lab.start(words=NEW_RELEASES)

    guess = setting_of(view, TELL_ME)
    assert (guess["kind"], guess["key"], guess["mark"], guess["said"], guess["value"]) == (
        "tell",
        "Posts to",
        "guessed",
        "I guessed",
        "The team’s Teams channel",
    )
    assert (guess["choices"], guess["typed"], guess["waits"]) == ([], None, NO_FLOW)
    refused = await lab.answer(view, TELL_ME, choice="email", status=409)
    assert refused["detail"] == NO_FLOW, "no flow and no email list, so no email"

    lab.tell.flow = lab.tell.email = True
    view = await lab.mine(view["drafted_id"])
    guess = setting_of(view, TELL_ME)
    assert [(c["value"], c["label"]) for c in guess["choices"]] == [
        ("channel", "The team’s Teams channel"),
        ("email", "The team’s email list"),
        ("both", "Teams and the email list"),
    ]
    asked = (view["report"]["approval"], view["report"]["approves"], view["approval_steps"])
    view = await lab.answer(view, TELL_ME, choice="email")

    chosen = setting_of(view, TELL_ME)
    assert (chosen["mark"], chosen["value"], chosen["said"]) == (
        "filled",
        "The team’s email list",
        "You chose",
    )
    said = " ".join(s["text"] for s in view["report"]["summary"])
    assert "emails" in said and "Teams" not in said, said
    after = (view["report"]["approval"], view["report"]["approves"], view["approval_steps"])
    assert after == asked, "still a Tell, which only reports what was read"
    assert len(lab.drafter.asked) == 1, "an answer never asks the model"


@pytest.mark.parametrize(
    ("words", "where"),
    [
        (
            "Every Monday at 9am, read new langchain-ai/langgraph releases and post them in Teams",
            "channel",
        ),
        ("Every Monday at 9am, email me new langchain-ai/langgraph releases", "email"),
    ],
)
async def test_a_place_the_words_named_is_filled_from_them(lab: Lab, words: str, where: str):
    lab.tell.flow = lab.tell.email = True
    lab.drafter.answers = [drafted(told(where))]
    view = await lab.start(words=words)

    named = setting_of(view, TELL_ME)
    assert (named["mark"], named["said"]) == ("filled", "From Alice’s words")
