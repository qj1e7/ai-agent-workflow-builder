"""A workflow drafted from Carol's words with the mock model, its questions answered one at a time,
deployed to live by Carol, approved by Bob, moved into the real n8n with the approved digest,
tested by the real test run, which writes nothing, and turned on in Carol's name (ADR 0061). The
drafter runs in the agent runtime against the pinned catalogue. Where no sandbox n8n is linked,
nobody edits a draft in n8n."""

import secrets
import time
import uuid
from typing import Any

from harness import N8N_OWNER, Api, Json, fail

WORDS = (
    "Draft an n8n workflow that every Monday at 09:00 checks langchain-ai/langgraph for a new "
    "release and raises a ticket in MOCK"
)
SETTLED = ("draft", "not_drafted")
APPROVERS = "approvers"
ANY_APPROVER = "Any Approver on the team"


def setting_of(view: Json, setting_id: str) -> Json:
    found: Json = next(s for s in view["settings"] if s["id"] == setting_id)
    return found


def answer(
    api: Api,
    user: str,
    view: Json,
    setting: str,
    *,
    choice: str | None = None,
    typed: str | None = None,
    expect: tuple[int, ...] = (200,),
) -> Any:
    body = {"revision": view["revision"], "setting": setting, "choice": choice, "typed": typed}
    path = f"/api/v1/drafted-workflows/{view['drafted_id']}/answers"
    return api.post(user, path, body, expect=expect).json()


def in_n8n(use_case_id: str) -> Json:
    """The workflow in n8n whose Sticky Note links to this workflow's page."""
    for listed in N8N_OWNER.call("GET", "/workflows"):
        held = N8N_OWNER.call("GET", f"/workflows/{listed['id']}")
        if any(f"/workflows/{use_case_id}" in str(n["parameters"]) for n in held["nodes"]):
            return held
    fail(f"n8n holds no workflow for {use_case_id}")


def drafted_now(api: Api, drafted_id: str, states: tuple[str, ...], seconds: float = 60) -> Json:
    deadline = time.monotonic() + seconds
    while True:
        view = api.get("bob", f"/api/v1/drafted-workflows/{drafted_id}")
        deploy: Json = view["deploy"] or {}
        if view["state"] in states or deploy.get("state") in states:
            return view
        if time.monotonic() > deadline:
            fail(f"drafted workflow {drafted_id} stayed {view['state']}: {view!r}"[:600])
        time.sleep(1)


def test_single_reservation_then_a_side_question_keeps_the_day_until_a_valid_change(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())

    def reply(text: str, *, session: str = chat) -> str:
        result = api.post(
            "alice",
            "/api/v1/planner/answer",
            {"chat": session, "text": text},
            headers={"Idempotency-Key": str(uuid.uuid4())},
            expect=(200,),
        ).json()
        assert result["answer"] == "reply" and "drafted_id" not in result
        assert "draft_focus" not in result and isinstance(result["text"], str)
        return result["text"]

    assert "Friday" in reply("Book a meeting room for 8 people on Friday at 9 am")
    other = reply("Who approves it?", session=str(uuid.uuid4()))
    assert "Approver" in other and "booking" not in other
    side = reply("Who approves it?")
    assert "booking system" in side and "approval" in side
    assert "Friday" in reply("Monday at 10 am, not Tuesday")
    assert "time" in reply("Monday at 17pm, not Friday")
    assert "8 people every week on Friday at 9 am" in reply("Can you do that every week?")
    assert "Monday at 9:15" in reply("Actually Monday at 9:15, not Friday.")
    final = reply("Can you do that every week?")
    assert "8 people every week on Monday at 9:15" in final and "Friday" not in final


def test_single_reservation_then_a_recurring_workflow_reaches_a_final_answer(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())

    def say(text: str, **fields: object) -> Json:
        return api.post(
            "alice",
            "/api/v1/planner/answer",
            {"chat": chat, "text": text, **fields},
            headers={"Idempotency-Key": str(uuid.uuid4())},
            expect=(200,),
        ).json()

    capability = say("Could you book room B for 5 people each Tuesday at 2 pm?")
    assert capability["answer"] == "reply" and "drafted_id" not in capability
    assert "room B for 5 people each Tuesday at 2 pm" in capability["text"]
    assert "booking system" in capability["text"] and "a time" not in capability["text"]

    first = say("book me a meeting room for friday")
    assert first["answer"] == "reply" and first["form"] == "cant"
    assert "booking system" in first["text"] and "Friday" in first["text"]
    assert "Jira" not in first["text"] and "drafted_id" not in first

    question = say("Can you do that every week?")
    assert question["answer"] == "reply" and "drafted_id" not in question
    assert "booking system" in question["text"] and "workflow" in question["text"]

    follow_up = say("Actually, every Monday")
    assert follow_up["answer"] == "draft_started" and follow_up["drafted_id"]
    assert follow_up["parts"] == []
    final = drafted_now(api, follow_up["drafted_id"], SETTLED)
    assert final["state"] == "not_drafted"
    assert final["words"] == "Book a meeting room every Monday"
    assert "Which booking system" in final["said"] and final["said"].count("?") == 1
    assert not final["deploy"]
    assert final["missing"] == "booking_system" and not final.get("progress")
    target = follow_up["draft_focus"]
    unsure = say("I don’t know", answering=target)
    assert unsure["answer"] == "question" and unsure["draft_focus"] == target
    assert "app or website" in unsure["text"] and "Nothing was booked" in unsure["text"]
    answer = say("Outlook", answering=target)
    assert answer["answer"] == "question" and answer["draft_focus"] == target
    assert "Outlook" in answer["text"] and final["words"] in answer["text"]
    assert "Nothing was booked" in answer["text"]
    assert "drafted_id" not in answer
    corrected = say("Actually, Google Calendar", answering=target)
    assert "Google Calendar" in corrected["text"] and final["words"] in corrected["text"]
    assert "Outlook" not in corrected["text"]
    stopped = say("Never mind", answering=target)
    assert "stop asking" in stopped["text"] and "draft_focus" not in stopped
    assert "no longer open" in say("Outlook", answering=target)["text"]
    assert say("Outlook")["text"] == "What would you like to do with Outlook?"
    unchanged = drafted_now(api, follow_up["drafted_id"], SETTLED)
    assert unchanged["revision"] == 1 and not unchanged["can_deploy"]
    assert unchanged["words"] == final["words"] and not unchanged["approval"]


def test_a_drafted_release_check_is_approved_by_another_and_deployed_to_live(
    api: Api, mock_model: None
) -> None:
    started = api.post("carol", "/api/v1/planner/answer", {"text": WORDS}, expect=(200,)).json()
    assert started["answer"] == "draft_started", started
    drafted_id = started["drafted_id"]

    view = drafted_now(api, drafted_id, SETTLED)
    assert view["state"] == "draft", view.get("said")
    # The rail counts what Workflows lists: the team's workflows, and for her the drafts she
    # described. Bob sets none up, so he sees, and counts, the workflows alone (I12).
    team = len(api.get("carol", "/api/v1/use-cases")["use_cases"])
    hers = api.get("carol", "/api/v1/drafted-workflows")["drafted"]
    assert drafted_id in [d["drafted_id"] for d in hers]
    assert api.get("carol", "/api/v1/home")["workflows"] == team + len(hers)
    assert api.get("bob", "/api/v1/home")["workflows"] == team
    assert (view["needed"], view["risky"], view["can_deploy"]) == (1, 0, False), view["report"]
    assert (view["question"], view["why_not_deploy"]) == (APPROVERS, "Answer 1 question first")
    names = [b["name"] for b in view["blocks"]]
    assert names[:2] == ["Every Monday", "Start from the Portal"]

    answer(api, "bob", view, APPROVERS, choice=ANY_APPROVER, expect=(403,))
    view = answer(api, "carol", view, APPROVERS, choice=ANY_APPROVER)
    assert (view["revision"], view["card_revision"], view["can_deploy"]) == (2, 1, True)
    assert setting_of(view, APPROVERS)["said"] == "You chose"

    revision = {"revision": view["revision"]}
    api.post("bob", f"/api/v1/drafted-workflows/{drafted_id}/deploy", revision, expect=(403,))
    tickets = len(api.tickets())
    sent = api.post(
        "carol", f"/api/v1/drafted-workflows/{drafted_id}/deploy", revision, expect=(200,)
    ).json()
    approval_id = sent["approval"]["approval_id"]
    assert sent["state"] == "waiting"

    as_carol = api.get("carol", f"/api/v1/deploy-approvals/{approval_id}")
    assert as_carol["you_can_decide"] is False, "the person who pressed is a party"
    page = api.get("bob", f"/api/v1/deploy-approvals/{approval_id}")
    assert page["you_can_decide"] is True
    api.post(
        "bob",
        f"/api/v1/deploy-approvals/{approval_id}/decisions",
        {"verdict": "approve", "digest": page["digest"]},
        expect=(201,),
    )

    done = drafted_now(api, drafted_id, ("on", "test_failed", "failed"), seconds=120)
    assert done["deploy"]["state"] == "on", done["deploy"]
    assert (done["deploy"]["pressed_by"], done["deploy"]["approved_by"]) == ("Carol", "Bob")
    use_case_id = done["deploy"]["use_case_id"]
    workflow = api.get("alice", f"/api/v1/use-cases/{use_case_id}")
    assert workflow["state"] == "on"

    held = in_n8n(use_case_id)
    assert held["activeVersionId"] is not None, "published once the test run passed"
    types = {node["name"]: node["type"] for node in held["nodes"]}
    assert "CUSTOM.wabAskForYes" in types.values()
    assert types["Start from the Portal"] == "CUSTOM.wabStartFromPortal"
    assert len(api.tickets()) == tickets, "the deploy's test run writes nothing"

    messages = api.get("bob", "/api/v1/teams-stub/messages")["messages"]
    [card] = [m for m in messages if m["approval_id"] == approval_id]
    assert (card["run_id"], card["link"]) == (None, f"/deploy-approvals/{approval_id}")
    api.delete("alice", f"/api/v1/use-cases/{use_case_id}", expect=(200,))


def renamed(workflow: Json, old: str, new: str) -> None:
    """As n8n's editor renames a block: its id stays, and every link follows the name."""
    for node in workflow["nodes"]:
        if node["name"] == old:
            node["name"] = new
    links: Json = workflow["connections"]
    if old in links:
        links[new] = links.pop(old)
    for outputs in links.values():
        for targets in outputs.get("main", []):
            for target in targets:
                if target["node"] == old:
                    target["node"] = new


NO_TIME = (
    "Draft an n8n workflow that every Monday checks langchain-ai/langgraph for a new release and "
    "raises a ticket in MOCK"
)


def drafted_by(api: Api, user: str, words: str) -> Json:
    started = api.post(
        user,
        "/api/v1/drafted-workflows",
        {"words": words},
        expect=(202,),
        headers={"Idempotency-Key": str(uuid.uuid4())},
    ).json()
    view = drafted_now(api, started["drafted_id"], SETTLED)
    assert view["state"] == "draft", view.get("said")
    return view


def test_a_run_time_the_words_left_out_is_asked_and_never_guessed(api: Api, mock_model: None):
    view = drafted_by(api, "carol", NO_TIME)

    asked = setting_of(view, "run_time")
    assert (view["question"], asked["question"]) == ("run_time", "Mondays, at what time?")
    assert view["report"]["flags"] == [], "the place still needed is the question, not a flag"
    unread = answer(api, "carol", view, "run_time", typed="9", expect=(409,))
    assert unread["detail"].startswith("I couldn’t read a time in that.")
    key = answer(api, "carol", view, "run_time", typed="ghp_" + "a" * 36, expect=(409,))
    assert key["detail"] == "Don’t paste keys here. An Admin adds keys in Settings."

    view = answer(api, "carol", view, "run_time", choice="09:00")
    assert setting_of(view, "run_time")["value"] == "every Monday at 9:00"
    view = answer(api, "carol", view, APPROVERS, choice=ANY_APPROVER)
    assert (view["needed"], view["can_deploy"], view["revision"]) == (0, True, 3)
    assert "".join(s["text"] for s in view["report"]["in_short"]).startswith("Every Monday at 9:00")


def with_n8n_access(api: Api, name: str) -> tuple[str, str]:
    """A new Operator to whom Alice gives n8n access on the People list: their id and email."""
    email = f"{name.lower()}-{secrets.token_hex(4)}@example.test"
    body = {"email": email, "display": name, "operator": True}
    person = str(api.post("alice", "/api/v1/people", body, expect=(201,)).json()["id"])
    path = f"/api/v1/people/{person}/n8n-access"
    api.request("alice", "PUT", path, expect=(200,), json_body={"n8n_access": True})
    return person, email


def test_a_draft_is_never_edited_in_the_platforms_n8n(api: Api, mock_model: None):
    """ADR 0058, decisions 3, 5 and 6: people edit a draft's copy in the sandbox n8n, never in the
    platform's, where nobody has an account but the platform. This stack links no sandbox editor
    (neither the default stack nor E2E_SIMULATION=on sets SANDBOX_EDITOR_URL), so even an
    Operator with n8n access isn't offered Edit in n8n or Build it in the sandbox, and asking for
    either is refused with nothing put in n8n. platform-api's own tests cover both in the
    sandbox."""
    erin, _ = with_n8n_access(api, "Erin")
    assert api.get(erin, "/api/v1/me")["n8n_access"] is False, "no n8n to edit in here"
    view = drafted_by(api, erin, NO_TIME)
    view = answer(api, erin, view, "run_time", choice="09:00")
    drafted_id = view["drafted_id"]
    assert view["can_edit_in_n8n"] is False
    refused = api.post(
        erin,
        f"/api/v1/drafted-workflows/{drafted_id}/n8n",
        {"revision": view["revision"]},
        expect=(409,),
    )
    assert refused.json()["detail"] == "Editing a draft in n8n isn’t available here."
    assert api.get(erin, f"/api/v1/drafted-workflows/{drafted_id}")["in_n8n"] is None
    built = api.post(erin, "/api/v1/drafted-workflows/in-sandbox", expect=(409,))
    assert built.json()["detail"] == "Editing a draft in n8n isn’t available here."
