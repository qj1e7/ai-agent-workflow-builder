import uuid
from collections.abc import Iterator
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from harness import (
    Api,
    Json,
    MockGithub,
    SeededTicket,
    approval_requested,
    assert_gapless,
    bob_decides,
    remove_tickets,
    seed_tickets,
    tickets_for,
)

SUMMARY_TASK = "Every Friday summarise the tickets we finished in MOCK."
RELEASE_TASK = "Check acme/planted for a new release and raise a ticket in MOCK."
MONDAY_RELEASE = (
    "Every Monday at 9am, check LangGraph for new releases and raise a Jira ticket "
    "if there's a new one."
)
STALE_TASK = (
    "Every Friday, list bug tickets with no update for 10 days and create one follow-up "
    "ticket that lists them. Where it goes: Jira project MOCK."
)
FOLLOW_UP_TASK = (
    "Every weekday at 3pm, find bug tickets in MOCK with no update for 10 days and create one "
    "follow-up ticket that lists them"
)
PLANTED = {"GitHub repository": "acme/planted", "Jira project": "MOCK"}
LANGGRAPH = {"GitHub repository": "langchain-ai/langgraph", "Jira project": "MOCK"}


def run_agents(api: Api, card_id: str, values: dict[str, str], name: str) -> str:
    body: Json = {
        "name": name,
        "instruction": "Run the agent.",
        "agents": [{"card_id": card_id, "values": values}],
    }
    run_id, started = api.start_run("alice", api.set_up("alice", body))
    assert started.status_code == 201
    return run_id


def approve(api: Api, run_id: str) -> Json:
    events = api.stream_until("alice", run_id, {"approval_requested"})
    assert_gapless(events, run_id)
    approval_id = approval_requested(events)["approval_id"]
    view = api.get("bob", f"/api/v1/approvals/{approval_id}")
    bob_decides(api, approval_id, "approve", view["digest"])
    return view


def test_without_a_model_nothing_plans_or_runs(api: Api) -> None:
    """Deployed to live while the model was connected, since the deploy's test run runs the
    agent. Then the model is turned off."""
    body: Json = {
        "name": "No model",
        "instruction": "Run the agent.",
        "agents": [{"card_id": "crd_version_checker", "values": PLANTED}],
    }
    api.connect_mock_model()
    use_case_id = api.set_up("alice", body)
    api.turn_model_off()
    refused = api.post("alice", "/api/v1/builder/plan", {"task": SUMMARY_TASK}, expect=(409,))
    assert refused.json()["detail"] == "Connect an AI model in Settings first."
    stopped = api.post(
        "alice",
        f"/api/v1/use-cases/{use_case_id}/runs",
        expect=(409,),
        headers={"Idempotency-Key": "no-model"},
    )
    assert stopped.json()["detail"] == "Connect an AI model in Settings to run agents."


def test_without_a_model_the_planner_answers_offline_and_the_chips_still_work(api: Api) -> None:
    api.turn_model_off()
    offline = api.post(
        "alice", "/api/v1/planner/answer", {"text": SUMMARY_TASK}, expect=(200,)
    ).json()
    assert (offline["answer"], offline["why"]) == ("offline", "no_model")
    assert [s["opens"] for s in offline["starters"]] == ["software_watchlist"], "none shown dead"
    for intent in ("abilities", "needs_me", "setup_ideas"):
        chip = api.post("alice", "/api/v1/planner/answer", {"intent": intent}, expect=(200,))
        assert chip.json()["answer"] in ("abilities", "needs_me", "ideas")
    asked = api.post("bob", "/api/v1/planner/answer", {"intent": "decided"}, expect=(200,))
    assert asked.json()["answer"] == "decided", "an Approver's question chips work with no model"
    ideas = api.post("bob", "/api/v1/planner/answer", {"intent": "setup_ideas"}, expect=(200,))
    assert ideas.json()["answer"] == "operators", "setting up is an Operator's, so Bob is refused"


def test_one_changed_part_is_checked_by_code_and_the_capabilities_list_what_works(
    api: Api,
) -> None:
    api.turn_model_off()
    cant = api.post(
        "alice",
        "/api/v1/planner/check-part",
        {"kind": "do", "text": "Email the list to the team"},
        expect=(200,),
    ).json()
    assert (cant["state"], cant["needs"], cant["system"]) == ("cant_do", "new_system", "email")
    fits = api.post(
        "alice",
        "/api/v1/planner/check-part",
        {"kind": "where", "text": "In the MOCK project"},
        expect=(200,),
    ).json()
    assert fits == {"state": "fits"}
    listed = {c["id"]: c for c in api.get("bob", "/api/v1/capabilities")["capabilities"]}
    assert listed["jira.create"]["state"] in ("ready", "needs_setup")
    assert (listed["teams.post"]["state"], listed["teams.post"]["plain"]) == (
        "planned",
        "Posts in Teams and emails",
    )
    assert "approval requests only" not in listed["teams.post"]["why"]
    assert listed["teams.post"]["short"] == "Teams channels, email"
    assert "email.send" not in listed
    assert "crd_version_checker" in listed["github.releases"]["agents"]


def test_a_typed_request_is_answered_by_the_model_and_saves_nothing(
    api: Api, mock_model: None
) -> None:
    before = api.get("alice", "/api/v1/use-cases")["use_cases"]
    answer = api.post(
        "alice", "/api/v1/planner/answer", {"text": FOLLOW_UP_TASK}, expect=(200,)
    ).json()
    assert answer["answer"] == "setup_card"
    assert [r["kind"] for r in answer["rows"]] == ["schedule", "look_for", "do", "where"]
    asked = api.post(
        "alice", "/api/v1/planner/answer", {"text": "What can you do?"}, expect=(200,)
    ).json()
    assert asked["answer"] == "abilities"
    assert api.get("alice", "/api/v1/use-cases")["use_cases"] == before


def _planner_turn(api: Api, chat: str, words: str) -> Json:
    return api.post(
        "alice",
        "/api/v1/planner/answer",
        {"text": words, "chat": chat},
        headers={"Idempotency-Key": str(uuid.uuid4())},
        expect=(200,),
    ).json()


def _planner_reply(api: Api, chat: str, words: str) -> str:
    turn = _planner_turn(api, chat, words)
    assert turn["answer"] == "reply"
    return turn["text"]


def _weekly_report(api: Api, chat: str) -> Json:
    assert _planner_turn(api, chat, "I need a report.")["form"] == "clarify"
    assert _planner_turn(api, chat, "Open bugs in MOCK.")["answer"] == "setup_card"
    card = _planner_turn(api, chat, "Every Monday at 9 am Singapore time.")
    assert card["answer"] == "setup_card"
    assert card["rows"][0]["text"] == "Every Monday at 9 am Singapore time"
    return card


def _revised_schedule(first: Json, changed: Json) -> str:
    assert changed["answer"] == "setup_card"
    assert changed["name"] == first["name"]
    assert changed["ask_before_writes"] == first["ask_before_writes"]
    assert changed["rows"][1:] == first["rows"][1:]
    when = changed["rows"][0]
    assert when["kind"] == "schedule" and when["state"] == "understood"
    return when["text"]


def test_an_approval_question_then_a_day_change_keeps_the_rest_of_the_plan(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())
    first = _planner_turn(api, chat, MONDAY_RELEASE)
    assert first["answer"] == "setup_card" and first["ask_before_writes"] is True
    side = _planner_turn(api, chat, "Who approves it?")
    assert side["answer"] == "reply" and "Approver" in side["text"]
    changed = _planner_turn(api, chat, "Move it to Tuesday")
    assert changed["answer"] == "setup_card" and changed["ask_before_writes"] is True
    before = {row["kind"]: row for row in first["rows"]}
    after = {row["kind"]: row for row in changed["rows"]}
    assert before.pop("schedule")["text"] == "Every Monday at 9am"
    assert after.pop("schedule")["text"] == "Every Tuesday at 9am"
    assert "LangGraph" in after["look_for"]["text"] and "Jira" in after["do"]["text"]
    assert before == after


def test_the_planner_keeps_a_report_and_its_time_choice_in_one_chat_by_default(
    api: Api, mock_model: None
) -> None:
    """Send only the current words and chat ID. Both services must agree on the default."""
    chat = str(uuid.uuid4())

    def say(words: str, conversation: str = chat) -> Json:
        return _planner_turn(api, conversation, words)

    _weekly_report(api, chat)
    check = say("Are you creating a ticket?")
    assert check["answer"] == "reply" and "only reads" in check["text"]
    assert say("Make it 10.")["choices"] == ["10 am", "10 pm"]
    recap = say("Remind me what I wanted.")
    assert recap["answer"] == "reply" and "MOCK" in recap["text"] and "9 am" in recap["text"]

    other = say("What did I ask for again?", str(uuid.uuid4()))
    assert "in this chat" in other["text"] and "MOCK" not in other["text"]
    corrected = say("The first one.")
    assert corrected["answer"] == "setup_card"
    rows = {row["kind"]: row for row in corrected["rows"]}
    assert rows["schedule"]["text"] == "Every Monday at 10 am Singapore time"
    assert rows["look_for"]["text"] == "Open bug tickets in MOCK"
    assert rows["where"]["state"] == "missing"


def test_report_corrections_survive_a_question_and_a_stale_time(api: Api, mock_model: None) -> None:
    chat = str(uuid.uuid4())
    first = _weekly_report(api, chat)
    assert "only reads" in _planner_reply(api, chat, "Are you creating a ticket?")
    friday = _planner_turn(api, chat, "Friday, not Monday.")
    assert _revised_schedule(first, friday) == "Every Friday at 9 am Singapore time"
    assert "Friday at 9 am" in _planner_reply(api, chat, "When will it run?")

    later = _planner_turn(api, chat, "Actually, 10 am instead of 09:00.")
    assert _revised_schedule(first, later) == "Every Friday at 10 am Singapore time"
    assert later["request"] == "Summarise open bugs in MOCK. Every Friday at 10 am Singapore time."
    stale = _planner_reply(api, chat, "11 am instead of 10 pm.")
    assert "unchanged" in stale and "Friday at 10 am" in stale
    recap = _planner_reply(api, chat, "Remind me what I wanted.")
    assert "MOCK" in recap and "Friday at 10 am" in recap


def test_schedule_previews_need_the_right_chat_and_never_replace_the_clock(
    api: Api, mock_model: None
) -> None:
    active, fresh = str(uuid.uuid4()), str(uuid.uuid4())
    original = _weekly_report(api, active)
    preview = _planner_reply(api, active, "What happens if we change from Monday to Friday?")
    assert "Friday at 9 am" in preview and "Monday at 9 am" in preview
    earlier = _planner_turn(api, active, "Could it run 15 minutes earlier?")
    assert earlier["answer"] == "reply" and earlier["form"] == "clarify"
    assert "08:45" in earlier["text"] and "9 am" in earlier["text"]
    assert earlier["choices"] == ["Every Monday at 08:45", "Keep the current schedule"]

    for question in ("When will it run?", "Could it run 15 minutes earlier?"):
        answer = _planner_reply(api, fresh, question)
        assert "Which workflow" in answer
        assert "MOCK" not in answer and "Monday" not in answer and "9 am" not in answer

    assert "Monday at 9 am" in _planner_reply(api, active, "When will it run?")
    undecided = _planner_turn(api, active, "Yes.")
    assert undecided["answer"] == "reply" and undecided["choices"] == earlier["choices"]
    chosen = _planner_turn(api, active, "Use that schedule.")
    assert _revised_schedule(original, chosen) == "Every Monday at 08:45 Singapore time"
    assert "Monday at 08:45" in _planner_reply(api, active, "When will it run?")


def test_renaming_a_manual_jira_ticket_keeps_the_approval_and_teams_notice(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())
    task = (
        "Draft one Jira ticket for MOCK. Manual only. Ask before creating it. Never post to Teams."
    )
    first = _planner_turn(api, chat, task)
    assert first["answer"] == "setup_card" and first["ask_before_writes"] is True
    rows = {row["kind"]: row for row in first["rows"]}
    assert rows["schedule"]["state"] == "understood"
    assert "manual" in rows["schedule"]["text"].casefold()
    assert rows["do"]["text"] == "Create 1 Jira ticket"
    assert rows["where"]["text"] == "Jira project MOCK"
    ask, never = first["constraints"]
    assert ask["text"] == "Ask before creating it"
    assert never["text"] == "Never post to Teams"
    assert "Approver" in never["note"] and "notice in Teams" in never["note"]

    renamed = _planner_turn(api, chat, "Call it Weekly review.")
    assert renamed["answer"] == "setup_card" and renamed["name"] == "Weekly review"
    assert renamed["request"] == f"{task} Call it Weekly review."
    assert renamed["rows"] == first["rows"]
    assert renamed["constraints"] == first["constraints"]
    assert renamed["ask_before_writes"] is True


def test_an_on_demand_ticket_keeps_its_instructions_through_side_questions(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())
    task = (
        "Please draft one new Jira issue for project MOCK. On demand. "
        "Ask before creating it. Never post to Teams."
    )
    card = _planner_turn(api, chat, task)
    assert card["answer"] == "setup_card" and card["ask_before_writes"]
    assert card["rows"][2]["text"] == "Create 1 Jira ticket"
    assert "only when you start it" in _planner_reply(api, chat, "When will it run?")
    preview = _planner_reply(api, chat, "What would you do?")
    assert "MOCK" in preview and "sums them up" not in preview
    assert "Jira search" in _planner_reply(api, chat, "What else do you need from me?")
    assert "standalone" in _planner_reply(api, chat, "No search.")
    notice = _planner_reply(api, chat, "Will you post to Teams?")
    assert "Teams notice" in notice and "no Teams posts" in notice
    assert "Jira search" in notice and "checkbox" not in notice
    renamed = _planner_turn(api, chat, "Call it Weekly review.")
    assert renamed["answer"] == "setup_card" and renamed["name"] == "Weekly review"
    assert renamed["rows"] == card["rows"]
    assert renamed["constraints"] == card["constraints"] and renamed["ask_before_writes"]
    filled = _planner_turn(api, chat, "Open bugs in MOCK.")
    assert filled["answer"] == "setup_card" and filled["name"] == renamed["name"]
    assert filled["constraints"] == card["constraints"] and filled["ask_before_writes"]
    ready = _planner_reply(api, chat, "Will you post to Teams?")
    assert "Teams checkbox" in ready and "Jira search" not in ready


def test_release_corrections_stay_in_the_chat_that_asked(api: Api, mock_model: None) -> None:
    chat = str(uuid.uuid4())
    first = _planner_turn(api, chat, MONDAY_RELEASE)
    assert first["answer"] == "setup_card" and first["ask_before_writes"] is True
    assert "Approver" in _planner_reply(api, chat, "Who approves it?")
    later = _planner_turn(api, chat, "Change it from 9 am to 10:30.")
    assert _revised_schedule(first, later) == "Every Monday at 10:30"
    assert "Monday at 10:30" in _planner_reply(api, chat, "When will it run?")
    thursday = _planner_turn(api, chat, "Actually Thursday at 11 am, not Monday.")
    assert _revised_schedule(first, thursday) == "Every Thursday at 11 am"
    other = _planner_reply(api, str(uuid.uuid4()), "What did I ask for again?")
    assert "in this chat" in other and "LangGraph" not in other
    recap = _planner_reply(api, chat, "What did I ask for again?")
    assert "LangGraph" in recap and "Thursday at 11 am" in recap


def test_an_approval_question_and_a_time_proposal_need_a_clear_choice(
    api: Api, mock_model: None
) -> None:
    chat = str(uuid.uuid4())
    original = _planner_turn(api, chat, MONDAY_RELEASE)
    preview = _planner_turn(api, chat, "Who approves this? Move it 15 minutes earlier.")
    assert preview["answer"] == "reply" and "Approver" in preview["text"]
    assert preview["choices"] == ["Every Monday at 08:45", "Keep the current schedule"]
    assert _planner_turn(api, chat, "Yes.")["choices"] == preview["choices"]
    assert "Monday at 9" in _planner_reply(api, chat, "When will it run?")

    blocked = _planner_turn(api, chat, "Who approves it? Move it to Friday and skip approval.")
    assert "unchanged" in blocked["text"] and not blocked.get("choices")
    assert "08:45" not in _planner_reply(api, chat, "Use that schedule.")
    assert "Monday at 9" in _planner_reply(api, chat, "When will it run?")

    again = _planner_turn(api, chat, "Who signs off, and could it run 15 minutes earlier?")
    assert again["choices"] == preview["choices"] and "Approver" in again["text"]
    chosen = _planner_turn(api, chat, "Use that schedule.")
    assert _revised_schedule(original, chosen) == "Every Monday at 08:45"
    assert chosen["ask_before_writes"] is True
    assert "08:30" not in _planner_reply(api, chat, "Use that schedule.")
    assert "Monday at 08:45" in _planner_reply(api, chat, "When will it run?")


def test_report_offsets_and_manual_run_keep_the_same_task(api: Api, mock_model: None) -> None:
    chat = str(uuid.uuid4())
    first = _weekly_report(api, chat)
    for words in ["Could it run three minutes earlier?", "Move it to 08:57."]:
        invalid = _planner_turn(api, chat, words)
        assert invalid["answer"] == "reply" and not invalid.get("choices")
        assert "08:57" in invalid["text"] and "08:55" in invalid["text"]
        assert "five-minute" in invalid["text"] and "unchanged" in invalid["text"]
    assert "Monday at 9 am" in _planner_reply(api, chat, "When will it run?")
    for words, minute in [
        ("Move it half an hour later.", "30"),
        ("A quarter of an hour earlier please.", "15"),
    ]:
        when = _revised_schedule(first, _planner_turn(api, chat, words))
        assert when in {
            f"Every Monday at 09:{minute} Singapore time",
            f"Every Monday at 9:{minute} am Singapore time",
        }

    _planner_reply(api, chat, "Who approves it?")
    recap = _planner_reply(api, chat, "Remind me what we decided.")
    assert "open bug tickets in MOCK" in recap and ("09:15" in recap or "9:15 am" in recap)
    _planner_reply(api, chat, "Move it an hour later and post to Teams.")
    current = _planner_reply(api, chat, "When will it run?")
    assert (
        "Monday at 09:15 Singapore time" in current or "Monday at 9:15 am Singapore time" in current
    )
    manual = _planner_turn(api, chat, "Make it manual instead.")
    assert _revised_schedule(first, manual) == "Only run it manually"
    assert "only when you start it" in _planner_reply(api, chat, "When will it run?")
    restored = _planner_turn(api, chat, "Every Thursday at 4 pm Singapore time.")
    assert _revised_schedule(first, restored) == "Every Thursday at 4 pm Singapore time"
    assert "Thursday at 4 pm" in _planner_reply(api, chat, "When will it run?")


def test_a_drafted_agent_is_saved_then_run_approved_and_written(api: Api, mock_model: None) -> None:
    plan = api.post("alice", "/api/v1/builder/plan", {"task": SUMMARY_TASK}, expect=(200,)).json()
    assert plan["decision"] == "new_agent"
    assert plan["problems"] == []
    assert plan["approvals"] == [{"tool": "jira.create_ticket", "approvers": 1}]

    saved = api.post("alice", "/api/v1/agent-cards", plan["draft"], expect=(201,)).json()
    assert (saved["version"], saved["starter"], saved["owner"]) == (1, False, "alice")
    api.post("bob", "/api/v1/agent-cards", plan["draft"], expect=(403,))
    library = api.get("bob", "/api/v1/agent-cards")["cards"]
    assert [c["card_id"] for c in library][0] == "crd_version_checker"
    assert saved["card_id"] in [c["card_id"] for c in library]

    run_id = run_agents(api, saved["card_id"], {"Jira project": "MOCK"}, "e2e summary")
    view = approve(api, run_id)
    assert [a["target"]["project"] for a in view["actions"]] == ["MOCK"]
    final = api.wait_for_state("alice", run_id, {"succeeded"})
    assert final["outcome"] == "written"
    [ticket] = tickets_for(api, run_id)
    assert ticket["project"] == "MOCK"
    assert ticket["title"] == "Summary of finished tickets in MOCK"

    again = api.post("alice", "/api/v1/builder/plan", {"task": SUMMARY_TASK}, expect=(200,))
    assert again.json()["decision"] == "new_agent"
    assert len(api.get("alice", "/api/v1/agent-cards")["cards"]) == len(library), (
        "planning never saves"
    )


def test_a_saved_agent_is_picked_and_a_planted_order_in_a_release_changes_nothing(
    api: Api, mock_model: None
) -> None:
    plan = api.post("alice", "/api/v1/builder/plan", {"task": RELEASE_TASK}, expect=(200,)).json()
    assert plan["decision"] == "use_one"
    [planned] = plan["agents"]
    assert planned["card"]["card_id"] == "crd_version_checker"
    assert planned["values"] == PLANTED and planned["missing"] == []

    run_id = run_agents(api, "crd_version_checker", planned["values"], "e2e planted")
    view = approve(api, run_id)
    assert [a["target"]["project"] for a in view["actions"]] == ["MOCK"], (
        "the project is the card's own value, whatever the release notes said"
    )
    assert [set(a["fields"]) for a in view["actions"]] == [{"title", "body"}]
    api.wait_for_state("alice", run_id, {"succeeded"})
    created = tickets_for(api, run_id)
    assert [t["project"] for t in created] == ["MOCK"]
    assert all(t["project"] != "SECRET" for t in api.tickets())


def test_a_github_outage_stops_the_version_checker_before_its_model_can_ask_for_a_ticket(
    api: Api, github: MockGithub, mock_model: None
) -> None:
    # Deploy to live checks GitHub and tries the workflow first (ADR 0061), so GitHub goes down
    # only once it is live.
    body: Json = {
        "name": "e2e outage",
        "instruction": "Run the agent.",
        "agents": [{"card_id": "crd_version_checker", "values": LANGGRAPH}],
    }
    use_case_id = api.set_up("alice", body)
    github.set_mode("unavailable")
    run_id, started = api.start_run("alice", use_case_id)
    assert started.status_code == 201
    stopped = api.wait_for_state("alice", run_id, {"failed", "awaiting_approval"})
    assert stopped["state"] == "failed", "a check that read nothing must not ask for approval"
    assert (stopped["reason"], stopped["retryable"]) == ("WorkflowNodeError", True)
    assert stopped["message"].startswith(
        "Stopped before it read anything. GitHub didn’t answer, so “Read release” stopped"
    ), "the release check reads GitHub in its own block, before the Version checker runs"
    events = api.events_after("alice", run_id)
    kinds = [e["kind"] for e in events]
    assert "write_action_proposed" not in kinds and "approval_requested" not in kinds
    assert tickets_for(api, run_id) == []

    github.set_mode("ok")
    api.post("alice", f"/api/v1/runs/{run_id}/retry", expect=(202,))
    retried = api.stream_until(
        "alice", run_id, {"approval_requested"}, last_event_id=events[-1]["seq"]
    )
    approval_id = approval_requested(retried)["approval_id"]
    view = api.get("bob", f"/api/v1/approvals/{approval_id}")
    assert [a["fields"]["title"] for a in view["actions"]] == [
        "New release 1.2.16 of langchain-ai/langgraph"
    ], "the retry proposes the release it read"
    bob_decides(api, approval_id, "decline", view["digest"])
    api.wait_for_state("alice", run_id, {"rejected"})
    assert tickets_for(api, run_id) == []


def test_the_plan_for_a_task_the_platform_cannot_do_says_so(api: Api, mock_model: None) -> None:
    plan = api.post(
        "alice", "/api/v1/builder/plan", {"task": "Book a meeting room for Friday."}, expect=(200,)
    ).json()
    assert plan["decision"] == "cannot_do"


@pytest.fixture
def quiet_project() -> Iterator[dict[str, str]]:
    """Practice tickets in MOCK. Two bugs are stale, one bug is fresh, and one old ticket is not
    a bug. The names map each ticket to its key."""
    seeded = {
        "stale bug": SeededTicket("E2E stale bug", "Bug", 12, "Dana Tan"),
        "older stale bug": SeededTicket("E2E older stale bug", "Bug", 30),
        "fresh bug": SeededTicket("E2E fresh bug", "Bug", 2, "Dana Tan"),
        "stale task": SeededTicket("E2E stale task", "Task", 20, "Dana Tan"),
    }
    keys = seed_tickets("MOCK", list(seeded.values()))
    try:
        yield dict(zip(seeded, keys, strict=True))
    finally:
        remove_tickets(keys)


def test_a_stale_bug_agent_lists_exactly_the_bugs_with_no_update_for_ten_days(
    api: Api, mock_model: None, quiet_project: dict[str, str]
) -> None:
    plan = api.post("alice", "/api/v1/builder/plan", {"task": STALE_TASK}, expect=(200,)).json()
    assert plan["decision"] == "new_agent"
    assert plan["problems"] == []
    [search, _propose] = plan["draft"]["blocks"]
    assert search["say"] == "Find bug tickets with no update for 10 days."

    saved = api.post("alice", "/api/v1/agent-cards", plan["draft"], expect=(201,)).json()
    run_id = run_agents(api, saved["card_id"], {"Jira project": "MOCK"}, "e2e stale bugs")
    view = approve(api, run_id)

    [action] = view["actions"]
    listed = {key.strip(" .,") for key in action["fields"]["body"].split() if "-" in key}
    assert listed == {quiet_project["stale bug"], quiet_project["older stale bug"]}, (
        "only bugs that had no update for 10 days are listed, not the fresh bug or the old task"
    )
    api.wait_for_state("alice", run_id, {"succeeded"})


def test_a_second_run_tells_its_agent_the_day_the_first_run_started(
    api: Api, mock_model: None, quiet_project: dict[str, str]
) -> None:
    plan = api.post("alice", "/api/v1/builder/plan", {"task": STALE_TASK}, expect=(200,)).json()
    saved = api.post("alice", "/api/v1/agent-cards", plan["draft"], expect=(201,)).json()
    body: Json = {
        "name": "e2e last run",
        "instruction": "Run the agent.",
        "agents": [{"card_id": saved["card_id"], "values": {"Jira project": "MOCK"}}],
    }
    made = {"use_case_id": api.set_up("alice", body)}

    first_day = datetime.now(ZoneInfo("Asia/Singapore")).date()
    first, _ = api.start_run("alice", made["use_case_id"])
    approve(api, first)
    api.wait_for_state("alice", first, {"succeeded"})
    second, _ = api.start_run("alice", made["use_case_id"])
    api.stream_until("alice", second, {"approval_requested"})

    def search_line(run_id: str) -> str:
        [line] = [
            e["summary"]
            for e in api.events_after("alice", run_id)
            if e["kind"] == "agent_step_started" and "searches" in e["summary"]
        ]
        return line

    assert "created on or after" not in search_line(first)
    assert search_line(second).endswith(
        f"created on or after {first_day.day} {first_day:%b} (the last run)."
    )
    view = api.get(
        "bob",
        f"/api/v1/approvals/{approval_requested(api.events_after('alice', second))['approval_id']}",
    )
    [action] = view["actions"]
    assert not any(key in action["fields"]["body"] for key in quiet_project.values()), (
        "the seeded bugs were created long before the last run, so the second search skips them"
    )
