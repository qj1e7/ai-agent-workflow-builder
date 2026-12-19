import inspect
import re
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from agent_runtime import watchlist
from agent_runtime.abilities import (
    ABILITIES,
    ABILITY_OF,
    CAPABILITIES,
    EXAMPLES,
    IN_ONE_SENTENCE,
    OFFER_REQUESTS,
    UNSUPPORTED_WORDS,
    VULNERABILITIES_PLANNED,
    capabilities_here,
    why_not,
)
from agent_runtime.api import Settings, create_app
from agent_runtime.contract import CapabilityList
from agent_runtime.tools import MODEL_FREE_TOOLS, TOOLS, WATCHLIST_TOOLS

READY = [c for c in CAPABILITIES if c.state == "ready"]
NOT_READY = [c for c in CAPABILITIES if c.state != "ready"]
BY_ID = {c.id: c for c in CAPABILITIES}
KEY = "test-agent-key-not-a-secret"


def client() -> TestClient:
    settings = Settings.from_env(
        {"AGENT_API_KEY": KEY, "CALLBACK_ALLOWED_ORIGINS": "http://platform-api:8000"}
    )
    return TestClient(create_app(settings))


def test_ids_are_unique():
    assert [i for i, n in Counter(c.id for c in CAPABILITIES).items() if n > 1] == []


def test_a_ready_capability_with_tools_is_backed_by_an_ability_and_by_each_tool():
    tool_ids = {t.id for t in TOOLS}
    line_names = {a.plain for a in ABILITIES}
    for entry in READY:
        card_tools = set(entry.tools) - WATCHLIST_TOOLS
        if card_tools:
            assert ABILITY_OF.get(entry.id) in line_names, entry.id
        assert card_tools <= tool_ids, entry.id


def test_the_watchlist_tools_are_listed_but_no_card_or_model_gets_them():
    offered = {tool for c in READY for tool in c.tools}
    assert offered >= WATCHLIST_TOOLS
    assert {t.id for t in TOOLS} & WATCHLIST_TOOLS == set()
    assert BY_ID["packages.versions"].tools == sorted(WATCHLIST_TOOLS, reverse=True)


def test_every_ability_line_has_a_ready_capability():
    backed = {ABILITY_OF[c.id] for c in READY if c.id in ABILITY_OF}
    assert {a.plain for a in ABILITIES} - backed == set()


def test_only_a_ready_capability_has_tools_or_an_ability_line():
    for entry in NOT_READY:
        assert entry.tools == [], entry.id
        assert entry.id not in ABILITY_OF, entry.id


def test_every_tool_is_offered_by_a_ready_capability():
    offered = {tool for c in READY for tool in c.tools}
    assert {t.id for t in TOOLS} - offered == set()


def test_ability_lines_name_only_known_capabilities():
    assert set(ABILITY_OF) <= set(BY_ID)


def test_only_the_platform_duty_is_ready_without_an_ability_line():
    assert [c.id for c in READY if c.id not in ABILITY_OF] == [
        c.id for c in CAPABILITIES if c.platform
    ]
    assert [c.id for c in CAPABILITIES if c.platform] == [
        "teams.ask",
        "runs.explain",
        "workflows.change",
        "workflows.draft",
        "workflows.explain",
        "watchlist.remove",
        "approval.switch",
    ]


def test_a_ready_entry_needs_the_model_when_a_tool_only_the_card_runner_calls_is_its_tool():
    for entry in READY:
        if entry.tools:
            assert entry.needs_model == bool(set(entry.tools) - MODEL_FREE_TOOLS), entry.id


def test_the_tools_that_need_no_model_are_the_ones_the_watchlist_reads_by_itself():
    source = inspect.getsource(watchlist)
    assert "read_releases" in source
    assert "AdvisoryReader" in source
    assert "jira" not in source.lower()
    assert sorted(MODEL_FREE_TOOLS) == [
        "github.read_releases",
        "packages.find_vulnerabilities",
        "packages.read_versions",
    ]


def test_the_model_does_the_summary_and_the_draft_and_nothing_else_without_tools_does():
    assert [c.id for c in READY if not c.tools and c.needs_model] == [
        "summarise",
        "workflows.draft",
    ]


def test_a_refusal_has_words_and_a_ready_entry_has_none():
    for entry in CAPABILITIES:
        assert (entry.cant is None) == (entry.state == "ready"), entry.id
        assert (entry.why is None) == (entry.state == "ready"), entry.id


def test_a_write_capability_that_is_ready_is_the_one_ticket_tool():
    writers = [c for c in READY if c.kind == "write"]
    assert [(c.id, c.tools) for c in writers] == [("jira.create", ["jira.create_ticket"])]


def test_the_jira_filters_n5_built_are_ready_and_older_tickets_are_not():
    assert BY_ID["jira.find_by_update"].state == "ready"
    assert BY_ID["jira.find_by_update"].tools == ["jira.search"]
    assert BY_ID["jira.find_older"].state == "planned"


def test_component_and_priority_are_named_as_something_the_agents_cannot_see():
    entry = BY_ID["jira.find_by_detail"]
    assert entry.state == "planned"
    assert entry.cant == "see a ticket’s component or priority"


def test_every_example_needs_only_ready_capabilities():
    for example in EXAMPLES:
        for needed in example.needs:
            assert BY_ID[needed].state == "ready", (example.text, needed)


def test_home_offers_the_examples_the_platform_can_do_now_with_its_chips_first():
    assert [(e.text, e.kind) for e in EXAMPLES] == [
        ("Keep track of the LangGraph version", "monitor"),
        ("What can you do?", "learn"),
        ("Watch Kubernetes for new versions", "monitor"),
        (
            "If LangGraph has a new release, raise an upgrade ticket after an Approver says yes",
            "automate",
        ),
        ("Every Friday, sum up the tickets we closed this week", "automate"),
    ]


def test_a_cant_offers_only_ready_capabilities_of_the_workflows_own():
    for capability in OFFER_REQUESTS:
        assert BY_ID[capability].state == "ready" and not BY_ID[capability].platform, capability


def test_what_the_platform_can_do_is_marked_focus_since_the_drafter_builds_any_task():
    """ADR 0057: What it can do, Home's lists, the chat's What I can do and the Planner's "I can"
    name every read our blocks make, the one write, the yes in Teams and the drafter, never only
    software versioning. Walk 3 of 3 Dec 2026: the chat's own work, explaining and changing,
    joins them, so every list names the same lines."""
    assert {c.id for c in CAPABILITIES if c.focus} == {
        "jira.read",
        "summarise",
        "github.releases",
        "confluence.read",
        "packages.versions",
        "jira.create",
        "teams.ask",
        "runs.explain",
        "workflows.change",
        "workflows.draft",
        "workflows.explain",
    }
    assert all(c.state == "ready" for c in CAPABILITIES if c.focus)
    assert BY_ID["workflows.draft"].needs_model, "the drafter is a model, so no model is setup"


def test_posts_in_teams_and_emails_is_one_entry_planned_until_the_planner_lays_out_a_tell():
    """platform-api serves it as it is here, so every screen says planned, set flow or not (E14)."""
    entry = BY_ID["teams.post"]
    assert (entry.plain, entry.state, entry.short) == (
        "Posts in Teams and emails",
        "planned",
        "Teams channels, email",
    )
    assert "email.send" not in BY_ID


def test_a_request_for_email_is_still_refused_in_words_though_it_is_not_a_focus_capability():
    assert not BY_ID["teams.post"].focus
    refusal = why_not("do", "Send email to the team")
    assert refusal is not None
    assert refusal.startswith("I can’t send email to the team yet.")


def test_a_request_for_slack_is_refused_without_a_yet():
    refusal = why_not("do", "Send a Slack message to the team")
    assert refusal is not None
    assert "yet" not in refusal.split(".")[0]


def test_the_vulnerability_pre_check_stays_while_its_capability_is_not_ready():
    entry = BY_ID["registries.check"]
    assert entry.state == "planned"
    assert why_not("do", "Check for known vulnerabilities") == VULNERABILITIES_PLANNED


def test_the_route_needs_the_key():
    assert client().get("/v1/capabilities").status_code == 401


def test_the_route_serves_the_registry_and_the_examples():
    response = client().get("/v1/capabilities", headers={"X-Agent-Key": KEY})
    assert response.status_code == 200
    served = CapabilityList.model_validate(response.json())
    assert served.capabilities == list(CAPABILITIES)
    assert served.examples == list(EXAMPLES)


@pytest.mark.parametrize("entry", NOT_READY, ids=lambda c: c.id)
def test_every_entry_that_is_not_ready_is_refused_when_its_own_words_are_asked_for(entry):
    assert any(why_not(kind, entry.plain) for kind in ("look_for", "do")), entry.id


def test_a_search_older_than_some_days_is_a_filter_and_past_the_newest_is_not():
    assert why_not("look_for", "Bug tickets older than 10 days") is None
    refused = why_not("look_for", "Tickets beyond the newest 50")
    assert refused is not None and refused.startswith(
        f"I can’t {BY_ID['jira.find_older'].cant} yet."
    )


def test_a_refusal_ends_with_the_ready_focus_lines_one_sentence_holds():
    refused = why_not("do", "Delete them") or ""
    said = [c for c in READY if c.focus and c.id in IN_ONE_SENTENCE]
    assert [c.id for c in said] == list(IN_ONE_SENTENCE), "each is a Ready focus line"
    for entry in said:
        assert entry.plain[0].lower() + entry.plain[1:] in refused
    for entry in (c for c in READY if c not in said):
        assert entry.plain[0].lower() + entry.plain[1:] not in refused


def test_a_refusal_says_yet_for_what_is_planned_and_not_for_what_the_registry_will_not_do():
    assert (why_not("do", "Post a message in Teams") or "").startswith(
        "I can’t post a message in Teams yet."
    )
    for wont in ("Email the list to the team", "Delete every closed ticket"):
        said = why_not("do", wont) or ""
        assert said.startswith("I can’t") and " yet." not in said.split(". I can ")[0]
    assert {c.id for c in CAPABILITIES if c.state == "unsupported"} == set(UNSUPPORTED_WORDS)


def test_teams_post_names_run_results_so_it_is_not_approval_only():
    why = BY_ID["teams.post"].why or ""
    assert "approval requests only" not in why
    assert "run results" in why


def test_reading_confluence_is_ready_only_through_the_confluence_connection():
    entry = BY_ID["confluence.read"]
    assert (entry.state, entry.connection, entry.kind, entry.needs_model) == (
        "ready",
        "confluence",
        "read",
        True,
    )
    assert entry.tools == ["confluence.read_page"]
    assert (entry.focus, entry.short) == (True, None)
    assert entry.plain == "Read Confluence pages"
    assert BY_ID["confluence.change"].state == "planned"


def test_changing_confluence_gives_a_reason_that_holds_once_confluence_is_connected():
    why = BY_ID["confluence.change"].why or ""
    assert "connected" not in why
    assert why == "There’s no tool for that yet."


def test_simulation_mode_is_planned_until_the_platform_says_it_is_set_up_here():
    """ADR 0054, PR 7. Simulation mode needs a simulation n8n, which most places don't have, so
    the registry says it is planned there. Only where platform-api says it is set up is it Ready.
    It has no short words, so the chat's What I can do card stays as the sketch draws it."""
    entry = BY_ID["workflows.simulate"]
    assert (entry.state, entry.platform, entry.needs_model, entry.short) == (
        "planned",
        False,
        False,
        None,
    )
    assert entry.plain == "Try each new workflow on practice copies before it is sent"
    assert entry.cant == "try a workflow on practice copies before it is sent"
    assert entry.why == "Practice copies aren’t set up here."
    assert capabilities_here(()) == CAPABILITIES
    here = {c.id: c for c in capabilities_here(["workflows.simulate"])}
    assert (here["workflows.simulate"].state, here["workflows.simulate"].platform) == (
        "ready",
        True,
    )
    assert (here["workflows.simulate"].cant, here["workflows.simulate"].why) == (None, None)
    assert [
        c for c in capabilities_here(["workflows.simulate"]) if c.id != "workflows.simulate"
    ] == [c for c in CAPABILITIES if c.id != "workflows.simulate"]


def test_the_approval_switch_is_ready_so_the_portal_shows_its_tab_and_banner():
    """ADR 0061, DG6. Every way to go live reads the switch, so the Portal shows the Approval tab
    and the banner while it is off. No short words, so the chat's What I can do card stays as
    the sketch draws it. A platform duty with no tool, since an Approver flips it in Settings,
    never in the chat."""
    entry = BY_ID["approval.switch"]
    assert (entry.state, entry.platform, entry.focus, entry.short, entry.tools) == (
        "ready",
        True,
        False,
        None,
        [],
    )
    assert (entry.cant, entry.why) == (None, None)


def test_no_capability_names_an_internal_part_and_teams_posts_say_what_runs_say():
    """W16d item 3: the registry's words reach Home's lists and the Planner's answers, so they
    never name an internal part such as the Tell flow. Posting run results says what a run's
    page says when nothing was posted: Teams isn’t connected."""
    said = [
        (spec.id, value)
        for spec in CAPABILITIES
        for value in spec.model_dump().values()
        if isinstance(value, str) and "tell flow" in value.lower()
    ]
    assert said == []
    assert BY_ID["teams.post"].why == "Teams isn’t connected for run results or email."


def test_a_line_the_lists_show_never_speaks_as_the_planner():
    """What it can do, a page about agents, shows these lines too, so none says "I" (walk 18 Dec,
    polish 13): "Sum up what I find" read as if the page were talking."""
    first_person = re.compile(r"\b(?:I|me|my)\b")
    assert [c.plain for c in CAPABILITIES if c.focus and first_person.search(c.plain)] == []
