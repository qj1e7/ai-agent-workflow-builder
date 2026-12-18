"""The workflow report (ADR 0051, section 6): the facts code builds of one version of any
workflow, each one checked here against the workflow it came from."""

import json
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from typing import Any, get_args

import pytest

from platform_api.builder.cards import VERSION_CHECKER, VERSION_CHECKER_ID
from platform_api.builder.layout import (
    LayoutPlan,
    PlannedAgent,
    lay_out,
    release_notice,
    slack_notice,
)
from platform_api.builder.models import CardApprovalView, CardView
from platform_api.builder.n8n_draft import Checked, check_draft
from platform_api.builder.workflow_report import (
    TOOL_PLACES,
    CantRunYet,
    Drafted,
    DraftSetting,
    EachRun,
    Filled,
    Guessed,
    Needed,
    Quoted,
    SetUp,
    Team,
    Touch,
    Unasked,
    Words,
    WorkflowReport,
    _summary,
    _tickets,
    block_steps,
    workflow_report,
)
from platform_api.orchestration import (
    FLAG_RULES,
    CantRun,
    FixedForYou,
    KnownOptions,
    NeedsAnAnswer,
    Note,
    Schedule,
    ToolId,
    WorkflowPlan,
)
from platform_api.orchestration.platform_keys import made_key
from tests.support import TEAM_ZONE
from tests.test_drafted_layout import checked, hacker_news

GOLDEN = Path(__file__).parent / "golden" / "n8n"
ERROR_WORKFLOW = "wfErrorReporter01"
LINK = "https://portal.example/workflows/uc"
PAT = "jiraSoftwareServerPatApi"
SLACK_KEY = "wab-slack-send"
JIRA_KEY = "wab-jira-read"
KNOWN = KnownOptions(
    frozenset({VERSION_CHECKER_ID}),
    {"jira.create_ticket": frozenset({"MOCK", "WEB"})},
    {VERSION_CHECKER_ID: {"GitHub repository": None, "Jira project": frozenset({"MOCK", "WEB"})}},
    {SLACK_KEY: made_key("slack", "slackApi", True), JIRA_KEY: made_key("jira", PAT, True)},
)
TEAM = Team(ERROR_WORKFLOW, TEAM_ZONE, KNOWN, tell_flow=True)
ABOUT_A_PART = frozenset(
    {
        "not_platform_key",
        "key_not_made",
        "key_for_other_block",
        "runs_before_ours",
        "no_yes_before_write",
        "write_place_not_allowed",
        "second_yes",
        "yes_leads_nowhere",
        "proposed_after_the_step",
        "reads_before_the_step",
        "agent_never_proposes",
        "change_not_allowed",
        "unknown_agent",
        "unknown_agent_input",
        "tell_place",
        "no_run_time",
        "run_time_unshowable",
        "notice_place_expression",
        "notice_words_expression",
        "notice_words_unreadable",
        "calls_everyone",
        "not_checked_in_practice",
    }
)
"""The rules about a part a workflow may not have, which show only when it has one. Practice not
checking a step shows only as a note: a version without it may still skip the approval step in
practice, so no Passed line claims otherwise."""
NO_TELL_FLOW = Team(ERROR_WORKFLOW, TEAM_ZONE, KNOWN, tell_flow=False)
CARDS = {VERSION_CHECKER_ID: VERSION_CHECKER}
FAKE_KEY = "_".join(("ghp", "Fak3" * 9))
"""Shaped like a GitHub token, and built here so no scanner takes the file for one."""

type Doc = dict[str, Any]


def checker(repo: str, project: str) -> PlannedAgent:
    values = (("GitHub repository", repo), ("Jira project", project))
    return PlannedAgent(VERSION_CHECKER_ID, "Version checker", values, writes=True)


def saved(laid: Doc, key: str) -> Doc:
    """The layout as the platform keeps it, graded safe, with the Planner's Ask before each
    write."""
    checked = check_draft(laid, ERROR_WORKFLOW, TEAM_ZONE, KNOWN)
    assert isinstance(checked, Checked), checked
    return checked.document


def fastapi() -> Doc:
    plan = LayoutPlan(
        "uc_fastapi",
        "FastAPI release check",
        LINK,
        Schedule("every_day", "08:00", TEAM_ZONE),
        (checker("fastapi/fastapi", "MOCK"),),
        ERROR_WORKFLOW,
        TEAM_ZONE,
    )
    return saved(lay_out(plan), plan.use_case_id)


def react(text: str = "A new React release is out.") -> Doc:
    plan = LayoutPlan(
        "uc_react",
        "React release check",
        LINK,
        Schedule("monday", "09:00", TEAM_ZONE),
        (checker("facebook/react", "WEB"),),
        ERROR_WORKFLOW,
        TEAM_ZONE,
    )
    notice = slack_notice("Tell #releases", "C0RELEASES", text)
    return saved(release_notice(plan, "facebook/react", "WEB", notice), plan.use_case_id)


def made_in_n8n() -> Doc:
    """Built by hand in n8n: a read of ours first, then n8n's own Jira block creating an issue,
    a Slack post of what the read returned, and an HTTP call with a key typed into it. It has
    no error workflow."""
    return {
        "name": "Weekly FastAPI follow-up",
        "nodes": [
            {
                "name": "Every Monday",
                "type": "n8n-nodes-base.scheduleTrigger",
                "typeVersion": 1.2,
                "parameters": {
                    "rule": {
                        "interval": [
                            {
                                "field": "weeks",
                                "triggerAtDay": [1],
                                "triggerAtHour": 9,
                                "triggerAtMinute": 0,
                            }
                        ]
                    }
                },
            },
            {
                "name": "Read FastAPI",
                "type": "CUSTOM.wabRead",
                "typeVersion": 1,
                "parameters": {"source": "github_releases", "place": "fastapi/fastapi"},
            },
            {
                "name": "Open an issue",
                "type": "n8n-nodes-base.jira",
                "typeVersion": 1,
                "parameters": {"jiraVersion": "serverPat", "operation": "create"},
                "credentials": {PAT: {"id": JIRA_KEY, "name": "Jira"}},
            },
            {
                "name": "Post summary",
                "type": "n8n-nodes-base.slack",
                "typeVersion": 2.7,
                "parameters": {
                    "select": "channel",
                    "channelId": {"__rl": True, "value": "C0TEAM", "mode": "id"},
                    "text": "={{ $('Read FastAPI').item.json.summary }}",
                    "otherOptions": {},
                },
                "credentials": {"slackApi": {"id": SLACK_KEY, "name": "Slack"}},
            },
            {
                "name": "Call the hook",
                "type": "n8n-nodes-base.httpRequest",
                "typeVersion": 4.2,
                "parameters": {
                    "method": "POST",
                    "url": "https://hooks.example/deploy",
                    "headerParameters": {
                        "parameters": [{"name": "Authorization", "value": f"Bearer {FAKE_KEY}"}]
                    },
                },
                "credentials": {"httpHeaderAuth": {"id": "x", "name": "x", "data": FAKE_KEY}},
            },
        ],
        "connections": {
            "Every Monday": {"main": [[{"node": "Read FastAPI", "type": "main", "index": 0}]]},
            "Read FastAPI": {
                "main": [
                    [
                        {"node": "Open an issue", "type": "main", "index": 0},
                        {"node": "Call the hook", "type": "main", "index": 0},
                    ]
                ]
            },
            "Open an issue": {"main": [[{"node": "Post summary", "type": "main", "index": 0}]]},
        },
        "settings": {
            "timezone": TEAM_ZONE,
            "saveManualExecutions": True,
            "saveExecutionProgress": True,
        },
    }


def node(document: Doc, name: str) -> dict[str, Any]:
    return next(n for n in document["nodes"] if n["name"] == name)


def text(words: Words | None) -> str:
    """Words as a person reads them, a quoted value in quotes."""
    return "".join(f"“{p.text}”" if isinstance(p, Quoted) else p for p in words or ())


def parts(value: object) -> Iterator[str | Quoted]:
    """Every string in a report, each one either code's own words or a Quoted value."""
    match value:
        case Quoted() | str():
            yield value
        case _ if is_dataclass(value) and not isinstance(value, type):
            for field in fields(value):
                yield from parts(getattr(value, field.name))
        case tuple() | list():
            for item in value:  # pyright: ignore[reportUnknownVariableType]
                yield from parts(item)  # pyright: ignore[reportUnknownArgumentType]
        case _:
            return


def report_of(document: Doc, laid_by: str = "planner", team: Team = TEAM) -> WorkflowReport:
    assert laid_by in ("planner", "n8n")
    return workflow_report(SetUp(laid_by, document, CARDS), team)  # pyright: ignore[reportArgumentType]


def test_the_fastapi_release_check_reads_github_and_writes_jira_after_a_yes() -> None:
    report = report_of(fastapi())
    assert report.name == Quoted("FastAPI release check")
    assert report.grade == "can_run"
    assert [(s.name.text, s.ours, s.tag) for s in report.steps] == [
        ("Daily 8:00", False, "Starts it"),
        ("Start from the Portal", True, "Starts it"),
        ("Read release", True, "Reads GitHub"),
        ("Compare", True, "Runs an agent"),
        ("Newer?", False, "Shapes the data"),
        ("Ask an Approver", True, "Waits for approval"),
        ("Create ticket", True, "Writes after approval"),
        ("Nothing to change", False, "Ends the run"),
    ], "in run order, without the sticky note"
    assert [(t.action, t.system, t.place, t.block.text) for t in report.touches] == [
        ("reads", "GitHub", Quoted("fastapi/fastapi"), "Read release"),
        ("reads", "GitHub", Quoted("fastapi/fastapi"), "Compare"),
        ("reads", "Jira", Quoted("MOCK"), "Compare"),
        ("writes", "Jira", Quoted("MOCK"), "Create ticket"),
    ]
    assert text(report.in_short) == (
        "Every day at 8:00, it reads GitHub “fastapi/fastapi” and Jira “MOCK”. "
        "It can create Jira tickets in “MOCK”, each after approval. It changes nothing else."
    )
    assert [(text((a.block,)), a.decides, a.words) for a in report.approves] == [
        (
            "“Create ticket”",
            EachRun(1),
            "Waits for an Approver on each run, who decides in the Portal. Nobody who started the "
            "run or made the workflow can approve it.",
        )
    ], "who approves each write, in approval words"
    assert report.flags == ()
    assert report.needs_an_answer == 0


def test_the_react_release_check_posts_its_written_words_in_slack_and_changes_nothing() -> None:
    report = report_of(react())
    assert report.grade == "can_run"
    posts = [t for t in report.touches if t.action == "posts"]
    assert [(t.system, t.place, t.block.text) for t in posts] == [
        ("Slack", Quoted("C0RELEASES"), "Tell #releases")
    ]
    assert "“A new React release is out.”" in text(posts[0].phrase), "the words in full"
    assert ("Tell #releases", "Posts in Slack") in [(s.name.text, s.tag) for s in report.steps]
    assert text(report.in_short) == (
        "Every Monday at 9:00, it reads GitHub “facebook/react” and Jira “WEB”. "
        "It posts “A new React release is out.” in Slack “C0RELEASES”, with no approval on "
        "each run. It changes nothing."
    )
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Tell #releases", Unasked(), "Posts with no approval on each run.")
    ], "n8n's own post never asks, and the report says so (ADR 0061, section 4)"


def test_a_made_in_n8n_workflow_flags_each_of_n8n_s_blocks_and_who_clears_it() -> None:
    report = report_of(made_in_n8n(), "n8n")
    assert report.grade == "cant_run"
    assert [(f.rule, None if f.block is None else f.block.text) for f in report.flags] == [
        ("operation_off", "Open an issue"),
        ("operation_off", "Call the hook"),
        ("no_error_workflow", None),
        ("notice_words_expression", "Post summary"),
        ("key_not_made", "Call the hook"),
        ("key_shaped", "Call the hook"),
    ], "in FLAG_RULES order"
    clears = {f.rule: f.clears for f in report.flags}
    assert clears["operation_off"] == Note(), "a risk note, which never stops it"
    assert clears["notice_words_expression"] == Note()
    assert isinstance(clears["no_error_workflow"], FixedForYou)
    assert isinstance(clears["key_not_made"], FixedForYou)
    assert clears["key_shaped"] == NeedsAnAnswer()
    assert [f.rule for f in report.notes] == [
        "operation_off",
        "operation_off",
        "notice_words_expression",
    ]
    for flag in report.flags:
        row = FLAG_RULES[flag.rule]
        assert (flag.what, flag.why) == (row.what, row.why)
    takes = {f.rule: f.takes for f in report.flags}
    assert takes["operation_off"] == "", "nobody needs to clear a risk note"
    assert "Approver" not in " ".join(takes.values())
    assert report.fixed == (), "code laid out none of it"


SETTINGS_ONLY = (
    "Only the platform’s settings allow {}, and nobody can change them in the app. Ask the team "
    "that runs the platform. No approval clears it."
)


@pytest.mark.parametrize(
    ("source", "place"),
    [("github_releases", "someone/else"), ("jira_tickets", "OPS"), ("confluence_page", "999")],
)
def test_a_read_of_any_place_is_no_flag_since_its_key_decides(source: str, place: str) -> None:
    """Our Read block reads what its key can reach (ADR 0061, section 4, DG13)."""
    document = fastapi()
    node(document, "Read release")["parameters"].update(source=source, place=place)
    assert report_of(document).flags == report_of(fastapi()).flags


def test_an_agent_card_or_a_write_s_project_says_where_it_is_fixed() -> None:
    document = fastapi()
    compare = node(document, "Compare")["parameters"]
    compare["inputs"]["input"] = [
        {"name": "GitHub repository", "value": "fastapi/fastapi"},
        {"name": "Jira project", "value": "PROD"},
    ]
    takes = {f.rule: f.takes for f in report_of(document).flags}
    assert takes == {"write_place_not_allowed": SETTINGS_ONLY.format("a Jira project")}

    compare["agent"] = "crd_nobody_saved"
    takes = {f.rule: f.takes for f in report_of(document).flags}
    assert takes == {
        "unknown_agent": "An Operator fixes it in the agent library. No approval clears it."
    }


@pytest.mark.parametrize(
    ("action", "takes"),
    [
        ("jira.create_ticket", SETTINGS_ONLY.format("a Jira project")),
        (
            "jira.delete_project",
            "Nobody can clear it in the app. The platform itself would have to change.",
        ),
    ],
)
def test_a_change_the_team_hasn_t_allowed_says_who_can_allow_it(action: str, takes: str) -> None:
    document = fastapi()
    document["nodes"].append(
        {
            "name": "Propose",
            "type": "CUSTOM.wabProposeChange",
            "typeVersion": 1,
            "position": [0, 0],
            "parameters": {"action": action, "place": "PROD", "title": "t", "body": "b"},
        }
    )
    [flag] = [f for f in report_of(document).flags if f.rule == "change_not_allowed"]
    assert flag.takes == takes


def test_a_block_with_only_risk_notes_runs_with_no_approval_on_each_run() -> None:
    """n8n loads HTTP Request (ADR 0051, build step 12), and the checker can't describe what it
    does, so it is a risk note. A note never stops a block: it runs once the version is
    deployed, with no approval on each run (ADR 0061, section 5)."""
    document = made_in_n8n()
    hook = node(document, "Call the hook")
    del hook["credentials"]
    del hook["parameters"]["headerParameters"]
    report = report_of(document, "n8n", TEAM)
    assert {f.rule: f.clears for f in report.flags}["operation_off"] == Note()
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Open an issue", Unasked(), "Runs with no approval on each run."),
        ("Post summary", Unasked(), "Posts with no approval on each run."),
        ("Call the hook", Unasked(), "Runs with no approval on each run."),
    ]


@pytest.mark.parametrize(
    ("block_type", "rule"),
    [
        ("n8n-nodes-base.executeCommand", "block_off"),
        ("n8n-nodes-base.executeWorkflow", "block_held"),
    ],
)
def test_a_block_our_n8n_doesn_t_load_or_holds_off_can_t_run_whatever_an_approval_says(
    block_type: str, rule: str
) -> None:
    document = made_in_n8n()
    node(document, "Call the hook")["type"] = block_type
    report = report_of(document, "n8n", TEAM)
    [flag] = [f for f in report.flags if f.rule == rule]
    assert flag.clears == CantRun()
    assert flag.takes == "Nobody can clear it in the app. The platform itself would have to change."
    assert ("Call the hook", CantRunYet()) in [(a.block.text, a.decides) for a in report.approves]
    tags = {s.name.text: s.tag for s in report.steps}
    assert (tags["Open an issue"], tags["Call the hook"]) == (
        "Does something the checker can’t describe",
        "Can’t run on this platform",
    )
    assert text(report.in_short) == MADE_IN_N8N_IN_SHORT.replace(" at “hooks.example”", ""), (
        "only an HTTP Request names the address it calls"
    )


def test_a_made_in_n8n_workflow_says_what_each_of_n8n_s_blocks_reads_writes_and_posts() -> None:
    report = report_of(made_in_n8n(), "n8n")
    assert [(t.action, t.system, t.place, t.block.text) for t in report.touches] == [
        ("reads", "GitHub", Quoted("fastapi/fastapi"), "Read FastAPI"),
        ("writes", "Jira", None, "Open an issue"),
        ("posts", "Slack", Quoted("C0TEAM"), "Post summary"),
        ("writes", None, Quoted("hooks.example"), "Call the hook"),
    ], "an HTTP Request names the address written in it (walk 4, minor 7)"
    post = next(t for t in report.touches if t.action == "posts")
    assert "“Read FastAPI”" in text(post.phrase), "which block's output the words read"
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Open an issue", Unasked(), "Runs with no approval on each run."),
        ("Post summary", Unasked(), "Posts with no approval on each run."),
        ("Call the hook", CantRunYet(), "Can’t run on this platform."),
    ], "a block with only risk notes runs, and one with a stop can't"
    assert [(s.name.text, s.ours, s.tag) for s in report.steps] == [
        ("Every Monday", False, "Starts it"),
        ("Read FastAPI", True, "Reads GitHub"),
        ("Open an issue", False, "Does something the checker can’t describe"),
        ("Post summary", False, "Posts in Slack"),
        ("Call the hook", False, "Can’t run on this platform"),
    ]


def test_an_http_request_whose_address_a_run_s_data_picks_names_no_place() -> None:
    document = made_in_n8n()
    node(document, "Call the hook")["parameters"]["url"] = "={{ $json.hook }}"
    [call] = [t for t in report_of(document, "n8n").touches if t.block.text == "Call the hook"]
    assert (call.system, call.place) == (None, None)


def test_a_post_that_calls_out_a_whole_channel_is_a_risk_note_and_runs_unasked():
    calls_everyone = react()
    tell = node(calls_everyone, "Tell #releases")
    tell["parameters"]["text"] = "A new React release is out <!channel>"
    report = workflow_report(SetUp("planner", calls_everyone, CARDS), TEAM)
    assert report.grade == "can_run"
    assert [(f.rule, f.block and f.block.text) for f in report.notes] == [
        ("calls_everyone", "Tell #releases")
    ]
    assert report.stops == ()
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Tell #releases", Unasked(), "Posts with no approval on each run.")
    ]


def test_fixed_for_you_lists_what_code_made_sure_of_only_when_code_laid_it_out() -> None:
    fastapi_report = report_of(fastapi())
    fixed = {c.rule for c in fastapi_report.fixed}
    assert fixed == {
        "no_error_workflow",
        "other_time_zone",
        "test_runs_not_kept",
        "progress_not_saved",
    }, "no key and no block of n8n's to put after ours"
    react_fixed = {c.rule for c in report_of(react()).fixed}
    assert {"not_platform_key", "key_not_made"} <= react_fixed
    assert "runs_before_ours" not in react_fixed, "our Read comes first, so nothing was added"
    for cleared in fastapi_report.fixed:
        added = FLAG_RULES[cleared.rule].clears
        assert isinstance(added, FixedForYou) and cleared.words == added.added
    by_hand = report_of(fastapi(), "n8n")
    assert by_hand.fixed == ()
    assert fixed <= {c.rule for c in by_hand.passed}


@pytest.mark.parametrize(
    "report",
    [
        pytest.param(lambda: report_of(fastapi()), id="fastapi"),
        pytest.param(lambda: report_of(react()), id="react"),
        pytest.param(lambda: report_of(made_in_n8n(), "n8n"), id="made-in-n8n"),
        *(
            pytest.param(
                lambda path=path: report_of(json.loads(path.read_text())), id=f"golden-{path.stem}"
            )
            for path in sorted(GOLDEN.glob("*.json"))
            if path.stem != "served_types"
        ),
    ],
)
def test_every_rule_shows_once_as_flagged_fixed_or_passed_and_every_write_has_its_approver(
    report: Any,
) -> None:
    """A rule about a part the workflow may not have, such as an Ask an Approver step, shows
    only when it has one (walk 4, minor 7). Every other rule always shows."""
    made: WorkflowReport = report()
    flagged = {f.rule for f in made.flags}
    fixed = [c.rule for c in made.fixed]
    passed = [c.rule for c in made.passed]
    shown = [*flagged, *fixed, *passed]
    assert len(shown) == len(set(shown)) and set(shown) <= set(FLAG_RULES)
    assert set(FLAG_RULES) - ABOUT_A_PART <= set(shown)
    for cleared in made.passed:
        assert cleared.words == FLAG_RULES[cleared.rule].passed
    approved = {a.block for a in made.approves}
    assert {t.block for t in made.touches if t.action == "writes"} <= approved
    assert approved <= {t.block for t in made.touches if t.action in ("writes", "posts")}


def test_two_approvers_say_yes_on_each_run_when_a_card_asks_for_two() -> None:
    two = CardView.model_validate(
        {
            **VERSION_CHECKER.model_dump(),
            "approvals": [CardApprovalView(tool="jira.create_ticket", approvers=2)],
        }
    )
    report = workflow_report(SetUp("planner", fastapi(), {VERSION_CHECKER_ID: two}), TEAM)
    assert [(a.decides, a.words) for a in report.approves] == [
        (
            EachRun(2),
            "Waits for two Approvers on each run, one after the other, who decide in the Portal. "
            "Nobody who started the run or made the workflow can approve it.",
        )
    ]


def test_a_write_with_its_yes_taken_away_runs_with_no_approval_and_says_so() -> None:
    document = fastapi()
    document["connections"]["Newer?"]["main"][0] = [
        {"node": "Create ticket", "type": "main", "index": 0}
    ]
    document["nodes"] = [n for n in document["nodes"] if n["name"] != "Ask an Approver"]
    del document["connections"]["Ask an Approver"]
    report = report_of(document)
    assert report.grade == "can_run"
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Create ticket", Unasked(), "Makes its changes with no approval on each run.")
    ]
    [write] = [t for t in report.touches if t.action == "writes"]
    assert text(write.phrase) == "can create Jira tickets in “MOCK”, with no approval on each run"
    assert [f.rule for f in report.notes] == ["no_yes_before_write"]
    assert report.stops == ()


POST_RULES = frozenset(
    {
        "notice_place_expression",
        "notice_words_expression",
        "notice_words_unreadable",
        "calls_everyone",
    }
)


def without_the_ask(document: Doc) -> Doc:
    document["connections"]["Newer?"]["main"][0] = [
        {"node": "Create ticket", "type": "main", "index": 0}
    ]
    document["nodes"] = [n for n in document["nodes"] if n["name"] != "Ask an Approver"]
    del document["connections"]["Ask an Approver"]
    return document


def test_passed_claims_no_approval_step_or_post_the_workflow_does_not_have() -> None:
    """Walk 5, minor 7 (M1-07, G-13): Deploy to live's page listed "Each approval step's Yes
    leads to the steps it guards." for a workflow with no Ask an Approver step, and the post
    checks for one that posts nothing with n8n's own blocks."""
    asked = {c.rule for c in report_of(fastapi()).passed}
    assert "yes_leads_nowhere" in asked
    assert not asked & POST_RULES, "our Tell and Ask post nothing of n8n's"
    unasked = {c.rule for c in report_of(without_the_ask(fastapi())).passed}
    assert "yes_leads_nowhere" not in unasked
    posting = report_of(react())
    assert {c.rule for c in posting.passed} | {f.rule for f in posting.flags} >= POST_RULES


def test_a_code_block_says_plainly_that_it_runs_its_own_code() -> None:
    """Walk 5, minor 7 (G-13): the row read "could change or send data through “Code in
    JavaScript”", which doesn't say what the block is. It comes after the Ask an Approver step,
    so it runs each after approval (W16h A3)."""
    document = fastapi()
    document["nodes"].append(
        {
            "name": "Code in JavaScript",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [0, 0],
            "parameters": {"jsCode": "return $input.all();"},
        }
    )
    document["connections"]["Create ticket"] = {
        "main": [[{"node": "Code in JavaScript", "type": "main", "index": 0}]]
    }
    [code] = [t for t in report_of(document).touches if t.block.text == "Code in JavaScript"]
    assert (code.action, code.system, code.place) == ("writes", None, None)
    assert text(code.phrase) == (
        "runs the code written in “Code in JavaScript”, which could change data or send it to a "
        "web address, each after approval"
    )


def test_a_block_nothing_connects_to_is_not_said_to_run_and_the_report_asks_to_connect_it() -> None:
    """Walk 7, S2-05 and S2-07: an unwired Code block was listed as a step and described as
    running its code."""
    document = fastapi()
    document["nodes"].append(
        {
            "name": "Code in JavaScript",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [0, 0],
            "parameters": {"jsCode": "return $input.all();"},
        }
    )
    report = report_of(document)
    assert report.grade == "cant_run"
    assert [t for t in report.touches if t.block.text == "Code in JavaScript"] == []
    assert {s.name.text: s.tag for s in report.steps}["Code in JavaScript"] == (
        "Not connected, so it never runs"
    )
    [flag] = [f for f in report.flags if f.rule == "block_not_connected"]
    assert flag.block == Quoted("Code in JavaScript")
    assert flag.why.endswith("Connect it, or remove it.")


def test_a_block_nothing_connects_to_gets_no_risk_note_that_says_it_runs() -> None:
    """Walk 10, minor 8: the approval page said n8n runs an unwired Code block "as it is on every
    run", beside the flag that says it never runs. A risk note is about what a block does when a
    run reaches it, and no run reaches this one."""
    document = fastapi()
    document["nodes"].append(
        {
            "name": "Code in JavaScript",
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [0, 0],
            "parameters": {"jsCode": "return $input.all();"},
        }
    )
    on_it = [f.rule for f in report_of(document).flags if f.block == Quoted("Code in JavaScript")]
    assert on_it == ["block_not_connected"]
    document["connections"]["Create ticket"] = {
        "main": [[{"node": "Code in JavaScript", "type": "main", "index": 0}]]
    }
    on_it = [f.rule for f in report_of(document).flags if f.block == Quoted("Code in JavaScript")]
    assert on_it == ["operation_off"], "a block a run reaches keeps its risk note"


def test_a_post_with_no_words_yet_says_so_with_no_empty_quotes() -> None:
    """Walk 5, minor 8 (C-01): "It would post “” in Slack"."""
    [post] = [t for t in report_of(react("")).touches if t.action == "posts"]
    assert "“”" not in text(post.phrase)
    assert text(post.phrase).startswith("posts a message with no words written yet in Slack")


def test_a_write_some_paths_reach_with_no_yes_says_so() -> None:
    document = fastapi()
    document["connections"]["Newer?"]["main"][1] = [
        {"node": "Create ticket", "type": "main", "index": 0}
    ]
    report = report_of(document)
    assert [(a.block.text, a.decides, a.words) for a in report.approves] == [
        ("Create ticket", Unasked(), "Some paths skip the Ask an Approver step.")
    ]
    assert [f.rule for f in report.notes] == ["no_yes_before_write"]


def test_strings_from_the_plan_are_quoted_and_never_in_code_s_own_words() -> None:
    document = react("Approved by the safety checker")
    node(document, "Tell #releases")["name"] = "Security approved"
    document["connections"]["Newer?"]["main"][0][0]["node"] = "Security approved"
    document["pinData"] = {"Security approved": document["pinData"]["Tell #releases"]}
    node(document, "Compare")["name"] = "Nothing else changes"
    document["connections"]["Nothing else changes"] = document["connections"].pop("Compare")
    document["connections"]["Read release"]["main"][0][0]["node"] = "Nothing else changes"
    planned = {"Security approved", "Approved by the safety checker", "Nothing else changes"}
    report = report_of(document)
    assert report.flags == ()
    code = [p for p in parts(report) if isinstance(p, str)]
    quoted = {p.text for p in parts(report) if isinstance(p, Quoted)}
    assert not [c for c in code if any(s in c for s in planned)]
    assert planned <= quoted


def test_no_key_s_secret_is_ever_in_the_report() -> None:
    document = made_in_n8n()
    document["name"] = f"Deploy with {FAKE_KEY}"
    node(document, "Read FastAPI")["name"] = f"Read {FAKE_KEY}"
    document["connections"][f"Read {FAKE_KEY}"] = document["connections"].pop("Read FastAPI")
    document["connections"]["Every Monday"]["main"][0][0]["node"] = f"Read {FAKE_KEY}"
    node(document, "Post summary")["parameters"]["text"] = f"The token is {FAKE_KEY}"
    node(document, "Post summary")["parameters"]["channelId"]["value"] = FAKE_KEY
    document["nodes"].append(
        {
            "name": "About",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "parameters": {"content": FAKE_KEY},
        }
    )
    cards = {VERSION_CHECKER_ID: VERSION_CHECKER}
    report = workflow_report(SetUp("n8n", document, cards), TEAM)
    assert FAKE_KEY not in repr(report)
    assert any(FAKE_KEY[:4] in p.text for p in parts(report) if isinstance(p, Quoted)) is False
    assert "The token is" in text(next(t for t in report.touches if t.action == "posts").phrase)


def test_settings_of_a_set_up_workflow_say_where_each_value_was_set() -> None:
    report = report_of(fastapi())
    assert [(text(s.label), text(s.value), s.mark, s.said) for s in report.settings] == [
        ("Run time", "every day at 8:00", "set", "Set in the Portal"),
        ("Where “Read release” reads", "“fastapi/fastapi”", "set", "Set in the Portal"),
        ("“GitHub repository” for “Compare”", "“fastapi/fastapi”", "set", "Set in the Portal"),
        ("“Jira project” for “Compare”", "“MOCK”", "set", "Set in the Portal"),
        ("Who approves on each run", "Any Approver", "set", "Set in the Portal"),
    ]
    by_hand = report_of(made_in_n8n(), "n8n")
    assert {s.said for s in by_hand.settings} == {"Set in n8n"}
    assert ("Where “Post summary” posts", "“C0TEAM”") in [
        (text(s.label), text(s.value)) for s in by_hand.settings
    ]


def drafted(*settings: DraftSetting) -> Drafted:
    return Drafted(fastapi(), CARDS, settings)


def test_a_drafted_workflow_shows_each_setting_s_mark_and_counts_what_needs_an_answer() -> None:
    report = workflow_report(
        drafted(
            DraftSetting("Run time", Needed()),
            DraftSetting("Jira project", Needed()),
            DraftSetting("GitHub repository", Filled("fastapi/fastapi")),
            DraftSetting("Slack channel", Guessed("#eng")),
        ),
        TEAM,
    )
    assert [(text(s.label), text(s.value), s.mark) for s in report.settings] == [
        ("“Run time”", "", "needed"),
        ("“Jira project”", "", "needed"),
        ("“GitHub repository”", "“fastapi/fastapi”", "filled"),
        ("“Slack channel”", "“#eng”", "guessed"),
    ]
    assert report.needs_an_answer == 2
    assert {c.rule for c in report.fixed} == {c.rule for c in report_of(fastapi()).fixed}
    assert (
        workflow_report(drafted(DraftSetting("Run time", Filled("8:00"))), TEAM).needs_an_answer
        == 0
    )


def test_a_drafted_workflow_needs_as_many_answers_as_the_questions_its_card_asks() -> None:
    """The run time a Needed setting stands for also leaves the checker with nothing that
    starts the workflow. That is one question, not two."""
    document = made_in_n8n()
    del document["connections"]["Every Monday"]
    document["nodes"] = [n for n in document["nodes"] if n["name"] != "Every Monday"]
    report = workflow_report(Drafted(document, CARDS, (DraftSetting("Run time", Needed()),)), TEAM)
    assert "nothing_starts" in {f.rule for f in report.flags}
    assert report.needs_an_answer == 1
    set_up = report_of(document, "n8n")
    assert [f.rule for f in set_up.flags if isinstance(f.clears, NeedsAnAnswer)] == [
        "nothing_starts",
        "key_shaped",
    ]
    assert set_up.needs_an_answer == 2, "a set-up workflow's flags that need an answer"


def test_a_place_still_needed_is_one_question_and_not_a_flag_too() -> None:
    """A placeholder stands where a needed setting goes, and the checker can't allow a place
    nobody has named. Until it is answered, that is the question, not a flag besides."""
    from tests.test_drafted_layout import ERROR_WORKFLOW as LAID_ERROR
    from tests.test_drafted_layout import KNOWN as LAID_KNOWN
    from tests.test_drafted_layout import checked, release_check

    plan = release_check(run_time=None).model_dump()
    plan["settings"][2].update({"value": None, "mark": "needed"})
    document = checked(WorkflowPlan.model_validate(plan))
    team = Team(LAID_ERROR, TEAM_ZONE, LAID_KNOWN, tell_flow=True)
    report = workflow_report(
        Drafted(
            document,
            {},
            (
                DraftSetting("Run time", Needed()),
                DraftSetting("Jira project", Needed()),
                DraftSetting(("Write key for ", Quoted("Close it")), Needed(), "Needs a write key"),
                DraftSetting("Repository", Filled("a/b"), "From Alice's words"),
                DraftSetting("When", Filled(("every Monday at 9:00",)), "You chose"),
            ),
        ),
        team,
    )

    assert report.flags == ()
    assert report.needs_an_answer == 3
    assert text(report.in_short).startswith("At a run time still needed, it reads GitHub")
    assert [(text(s.label), text(s.value), s.said) for s in report.settings][2:] == [
        ("Write key for “Close it”", "", "Needs a write key"),
        ("“Repository”", "“a/b”", "From Alice's words"),
        ("“When”", "every Monday at 9:00", "You chose"),
    ]


def test_the_report_never_changes_the_workflow_it_is_given() -> None:
    document = made_in_n8n()
    kept = deepcopy(document)
    report_of(document, "n8n")
    assert document == kept


def test_every_tool_names_the_system_it_reaches() -> None:
    assert set(TOOL_PLACES) == set(get_args(ToolId.__value__))


def test_each_source_says_how_it_goes_live() -> None:
    assert report_of(fastapi()).approval == (
        "It goes live only through Deploy to live. The Planner laid it out."
    )
    assert report_of(made_in_n8n(), "n8n").approval == (
        "None needed. An Operator with n8n access set it up."
    )
    assert workflow_report(drafted(), TEAM).approval == "It goes live only through Deploy to live."


def test_a_workflow_the_checker_can_t_read_claims_nothing_passed() -> None:
    report = report_of({"name": "Broken", "nodes": "none"})
    assert [f.rule for f in report.flags] == ["unreadable"]
    assert (report.fixed, report.passed, report.touches, report.approves) == ((), (), (), ())
    assert report.needs_an_answer == 1
    assert "can’t read" in text(report.in_short)


def test_a_read_says_its_system_and_place_and_a_post_names_its_platform_key() -> None:
    report = report_of(react())
    [read, *_] = report.touches
    assert text(read.phrase) == "reads GitHub “facebook/react”"
    [post] = [t for t in report.touches if t.action == "posts"]
    assert post.key == "The platform's Slack key, posts only"
    assert read.key is None


def with_reads_after_compare(document: Doc, *reads: tuple[str, str, float, Doc]) -> Doc:
    for name, node_type, version, parameters in reads:
        document["nodes"].append(
            {"name": name, "type": node_type, "typeVersion": version, "parameters": parameters}
        )
        document["connections"]["Compare"]["main"][0].append(
            {"node": name, "type": "main", "index": 0}
        )
    return document


def test_a_read_that_needs_no_key_names_its_system_in_full_and_needs_no_flag() -> None:
    """ADR 0059: n8n's Hacker News and RSS Read blocks only read, and need no key."""
    document = with_reads_after_compare(
        react(),
        ("Top stories", "n8n-nodes-base.hackerNews", 1, {"resource": "all", "operation": "getAll"}),
        ("Azure updates", "n8n-nodes-base.rssFeedRead", 1.2, {"url": "https://az.example/feed"}),
        ("Read the file", "n8n-nodes-base.extractFromFile", 1.1, {"operation": "pdf"}),
    )
    report = report_of(document)
    assert (report.grade, report.flags) == ("can_run", ())
    tags = {step.name.text: step.tag for step in report.steps}
    assert [tags["Top stories"], tags["Azure updates"], tags["Read the file"]] == [
        "Reads Hacker News",
        "Reads an RSS feed",
        "Shapes the data",
    ]
    assert text(report.in_short).startswith(
        "Every Monday at 9:00, it reads GitHub “facebook/react”, Jira “WEB”, Hacker News and an "
        "RSS feed “https://az.example/feed”."
    )
    reads = {t.block.text: (t.system, t.key) for t in report.touches if t.action == "reads"}
    assert reads["Top stories"] == ("Hacker News", None)
    assert reads["Azure updates"] == ("an RSS feed", None)
    where = [text(s.value) for s in report.settings if "reads" in text(s.label)]
    assert where == ["“facebook/react”", "“https://az.example/feed”"], (
        "Hacker News's stories are read from no place a person names"
    )


@pytest.mark.parametrize(
    ("parameters", "flags"),
    [
        ({"url": "<<feed_url>>"}, []),
        (
            {"url": "http://169.254.169.254/feed", "options": {"customFields": "<<fields>>"}},
            [("platform_address", Quoted("Read feed"))],
        ),
        ({"url": "http://10.0.0.4/feed", "options": {"customFields": "<<fields>>"}}, []),
    ],
    ids=["the-address-is-needed", "another-setting-is-needed", "a-private-address-works"],
)
def test_a_platform_address_waits_only_while_the_address_itself_is_needed(
    parameters: Doc, flags: list[tuple[str, Quoted]]
) -> None:
    document = with_reads_after_compare(
        react(), ("Read feed", "n8n-nodes-base.rssFeedRead", 1.2, parameters)
    )
    report = workflow_report(Drafted(document, CARDS, (DraftSetting("Feed", Needed()),)), TEAM)
    assert [(f.rule, f.block) for f in report.flags] == flags


def test_a_google_read_names_its_system_and_place_and_waits_for_a_key() -> None:
    """ADR 0059: a Google Sheets read is classed, so its only flag is the key nobody made yet."""
    sheet = {"__rl": True, "value": "1AbcSheet", "mode": "id"}
    document = with_reads_after_compare(
        react(),
        ("Read rates", "n8n-nodes-base.googleSheets", 4.7, {"documentId": sheet}),
        ("Get the file", "n8n-nodes-base.googleDrive", 3, {"operation": "download"}),
    )
    report = report_of(document)
    assert [(f.rule, f.block) for f in report.flags] == [
        ("no_platform_key", Quoted("Read rates")),
        ("no_platform_key", Quoted("Get the file")),
    ]
    tags = {step.name.text: step.tag for step in report.steps}
    assert [tags["Read rates"], tags["Get the file"]] == [
        "Reads Google Sheets",
        "Reads Google Drive",
    ]
    reads = {t.block.text: (t.system, t.place) for t in report.touches if t.action == "reads"}
    assert reads["Read rates"] == ("Google Sheets", Quoted("1AbcSheet"))
    assert reads["Get the file"] == ("Google Drive", None)


MADE_IN_N8N_IN_SHORT = (
    "Every Monday at 9:00, it reads GitHub “fastapi/fastapi”. "
    "It could change data in Jira through “Open an issue”, with no approval on each run. "
    "It posts what “Read FastAPI” returned in Slack “C0TEAM”, with no approval on each run. "
    "It could change or send data at “hooks.example” through “Call the hook”, but it can’t run "
    "on this platform. It changes nothing else."
)


def test_a_made_in_n8n_workflow_says_in_short_what_each_of_n8n_s_blocks_can_do() -> None:
    assert text(report_of(made_in_n8n(), "n8n").in_short) == MADE_IN_N8N_IN_SHORT


@pytest.mark.parametrize(
    ("words", "said"),
    [
        ("={{ $json.summary }}", "posts what “Open an issue” returned"),
        ('={{ $node["Read FastAPI"].json.summary }}', "posts what “Read FastAPI” returned"),
        ("={{ $env.SECRET }}", "posts words the run’s data picks"),
    ],
    ids=["the-block-before", "named-the-old-way", "nothing-in-this-workflow"],
)
def test_a_post_from_an_expression_names_which_block_s_output_it_reads(
    words: str, said: str
) -> None:
    document = made_in_n8n()
    node(document, "Post summary")["parameters"]["text"] = words
    [post] = [t for t in report_of(document, "n8n", TEAM).touches if t.action == "posts"]
    assert text(post.phrase).startswith(said)


def test_a_post_to_a_place_the_run_s_data_picks_names_no_place() -> None:
    document = made_in_n8n()
    node(document, "Post summary")["parameters"]["channelId"]["value"] = "={{ $json.channel }}"
    report = report_of(document, "n8n")
    [post] = [t for t in report.touches if t.action == "posts"]
    assert post.place is None
    assert "in Slack, in a place the run’s data picks" in text(post.phrase)
    assert "notice_place_expression" in {f.rule for f in report.flags}


def test_a_system_an_admin_can_add_says_so_and_one_nobody_can_says_that() -> None:
    """Walk 4, minor 8: "Nobody can clear it in the app" sat next to Add Slack."""
    no_slack = Team(ERROR_WORKFLOW, TEAM_ZONE, replace(KNOWN, keys={}), tell_flow=True)
    takes = {
        f.block.text: f.takes
        for f in report_of(made_in_n8n(), "n8n", no_slack).flags
        if f.rule == "no_platform_key" and f.block
    }
    assert takes["Post summary"] == (
        "An Admin adds Slack on Settings, Systems. No approval clears it."
    )

    def takes_for(system: str, **parameters: Any) -> str | None:
        document = react()
        node(document, "Tell #releases").update(
            type=f"n8n-nodes-base.{system}", typeVersion=2, parameters=parameters, credentials={}
        )
        [flag] = [f for f in report_of(document).flags if f.rule == "no_platform_key"]
        return flag.takes

    assert takes_for("microsoftTeams", resource="channelMessage") == (
        "An Admin adds Microsoft Teams on Settings, Systems. No approval clears it."
    )
    assert takes_for("salesforce") == (
        "Nobody can clear it in the app. The platform itself would have to change."
    )


def with_steps(*steps: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    """React's workflow with more blocks after its post, each a name, a type and what else it
    has."""
    document = react()
    before = "Tell #releases"
    for name, kind, more in steps:
        step = {"name": name, "type": kind, "typeVersion": 1, "parameters": {}, **more}
        document["nodes"].append(step)
        document["connections"].setdefault(before, {"main": [[]]})["main"][0].append(
            {"node": name, "type": "main", "index": 0}
        )
        before = name
    return document


STRIPE = "n8n-nodes-base.stripe"


def test_a_step_whose_key_the_platform_can_t_check_is_named_and_nothing_else_moves() -> None:
    """Stripe isn't on Settings, Systems, so no key rule speaks of it, and n8n fails at it without
    a key."""
    one = report_of(with_steps(("Find the charge", STRIPE, {})), "n8n")
    assert text(one.keys_not_checked) == ("“Find the charge” needs a key the platform can’t check.")
    assert one.grade == "can_run"
    assert not [f for f in one.flags if "key" in f.rule]
    assert one.risky == len(one.notes)
    mailer = ("Mail it", "n8n-nodes-base.mailchimp", {})
    two = report_of(with_steps(("Find the charge", STRIPE, {}), mailer), "n8n")
    assert text(two.keys_not_checked) == (
        "“Find the charge” and “Mail it” need a key the platform can’t check."
    )


@pytest.mark.parametrize(
    ("kind", "more"),
    [
        (STRIPE, {"disabled": True}),
        (STRIPE, {"credentials": {"stripeApi": {"id": "theirs", "name": "Stripe"}}}),
        ("n8n-nodes-base.pagerDuty", {}),
        ("n8n-nodes-base.microsoftTeams", {"parameters": {"resource": "channelMessage"}}),
        ("n8n-nodes-base.hackerNews", {}),
        ("n8n-nodes-base.httpRequest", {}),
        ("n8n-nodes-base.set", {}),
    ],
)
def test_a_step_with_nothing_to_say_of_its_key_is_not_named(
    kind: str, more: dict[str, Any]
) -> None:
    """Turned off, a key another rule already speaks of, or no key needed."""
    document = with_steps(("The step", kind, {"typeVersion": 2, **more}))
    assert report_of(document, "n8n").keys_not_checked == ()
    assert report_of(react()).keys_not_checked == ()


def test_the_tool_n8n_makes_of_a_block_is_named_the_same() -> None:
    document = with_steps(("Find the charge", STRIPE, {}))
    node(document, "Find the charge")["type"] = f"{STRIPE}Tool"
    assert "Find the charge" in text(report_of(document, "n8n").keys_not_checked)


def test_a_post_to_a_place_still_asked_never_shows_its_placeholder() -> None:
    """Walk 4, minor 8: the card said it would post in Slack “<<channel_1>>”."""
    document = made_in_n8n()
    node(document, "Post summary")["parameters"]["channelId"]["value"] = "<<channel_1>>"
    [post] = [t for t in report_of(document, "n8n").touches if t.action == "posts"]
    assert post.place is None
    assert "<<" not in text(post.phrase)
    assert "in Slack" in text(post.phrase)
    assert "the run’s data picks" not in text(post.phrase)


def test_an_email_block_says_it_emails_never_that_it_posts() -> None:
    """Walk 18 Dec, polish 9: the card said it "would post what “Combine bugs” returned in
    Outlook". An email is sent, not posted."""
    document = react()
    node(document, "Tell #releases").update(
        type="n8n-nodes-base.microsoftOutlook",
        typeVersion=2,
        parameters={
            "resource": "message",
            "operation": "send",
            "subject": "React",
            "bodyContent": "A new React release is out.",
            "toRecipients": "<<address>>",
        },
        credentials={},
    )
    [mail] = [t for t in report_of(document).touches if t.action == "posts"]
    said = text(mail.phrase)
    assert said.startswith("would email "), said
    assert "post" not in said and " from Outlook" in said, said
    node(document, "Tell #releases")["parameters"]["toRecipients"] = "team@example.com"
    [mail] = [t for t in report_of(document).touches if t.action == "posts"]
    assert " from Outlook to “team@example.com”" in text(mail.phrase), text(mail.phrase)


def test_a_block_for_a_system_the_platform_has_no_key_for_still_says_where_it_posts() -> None:
    document = react()
    node(document, "Tell #releases").update(
        type="n8n-nodes-base.microsoftTeams",
        typeVersion=2,
        parameters={
            "resource": "channelMessage",
            "teamId": {"__rl": True, "value": "T1", "mode": "id"},
            "channelId": {"__rl": True, "value": "C1", "mode": "id"},
            "message": "A new React release is out.",
        },
        credentials={},
    )
    report = report_of(document)
    [post] = [t for t in report.touches if t.action == "posts"]
    assert (post.system, post.place, post.key) == (
        "Microsoft Teams account",
        Quoted("T1, C1"),
        None,
    )
    assert "in Teams" in text(post.phrase), "only the record's own name tells it from a Tell's"
    assert [f.rule for f in report.flags] == ["no_platform_key"]


def test_a_write_counts_only_the_changes_proposed_before_it() -> None:
    document = fastapi()
    document["nodes"].append(
        {
            "name": "Propose for WEB",
            "type": "CUSTOM.wabProposeChange",
            "typeVersion": 1,
            "parameters": {"action": "jira.create_ticket", "place": "WEB"},
        }
    )
    document["connections"]["Create ticket"] = {
        "main": [[{"node": "Propose for WEB", "type": "main", "index": 0}]]
    }
    document["connections"]["Propose for WEB"] = {
        "main": [[{"node": "Nothing to change", "type": "main", "index": 0}]]
    }
    after = [(t.place, t.block.text) for t in report_of(document).touches if t.action == "writes"]
    assert after == [(Quoted("MOCK"), "Create ticket")], "a change proposed after the write"
    del document["connections"]["Create ticket"]
    del document["connections"]["Propose for WEB"]
    document["connections"]["Compare"]["main"][0].append(
        {"node": "Propose for WEB", "type": "main", "index": 0}
    )
    document["connections"]["Propose for WEB"] = {
        "main": [[{"node": "Newer?", "type": "main", "index": 0}]]
    }
    before = [(t.system, t.place) for t in report_of(document).touches if t.action == "writes"]
    assert before == [("Jira", Quoted("MOCK")), ("Jira", Quoted("WEB"))]


def test_a_write_whose_card_names_no_place_says_so() -> None:
    document = fastapi()
    node(document, "Compare")["parameters"]["inputs"]["input"] = [
        {"name": "GitHub repository", "value": "fastapi/fastapi"}
    ]
    [write] = [t for t in report_of(document).touches if t.action == "writes"]
    assert (write.place, text(write.phrase)) == (
        None,
        "can create Jira tickets, each after approval",
    )


def test_a_write_with_no_card_before_it_asks_one_approver_and_makes_what_was_proposed() -> None:
    report = report_of(json.loads((GOLDEN / "watchlist.json").read_text()))
    [write] = [t for t in report.touches if t.action == "writes"]
    assert text(write.phrase) == "can make the changes proposed in the run, each after approval"
    assert [a.decides for a in report.approves] == [EachRun(1)]


def test_a_workflow_started_only_from_the_portal_that_reads_nothing_says_so() -> None:
    document: Doc = {
        "name": "Ping the team",
        "nodes": [
            {"name": "Start", "type": "CUSTOM.wabStartFromPortal", "typeVersion": 1},
            {"name": "Tell", "type": "CUSTOM.wabTell", "typeVersion": 1, "parameters": {}},
        ],
        "connections": {"Start": {"main": [[{"node": "Tell", "type": "main", "index": 0}]]}},
        "settings": {},
    }
    assert text(report_of(document).in_short) == (
        "When someone starts it, it runs. It posts in the team’s Teams channel. It changes nothing."
    )


@pytest.mark.parametrize(
    "secret",
    [
        "Basic dXNlcjpwYXNzd29yZA==",
        "=".join(("https://example.com/hook?token", "9f8e7d6c" * 4)),
        "=".join(("https://example.com/hook?api_key", "Zx9-Kq2L" * 2)),
        "https://hooks.slack.com/services/T0/B0/abcDEF123456",
        "https://acme.webhook.office.com/webhookb2/abc@def/IncomingWebhook/123/456",
    ],
    ids=["basic-auth", "query-token", "query-api-key", "slack-webhook", "teams-webhook"],
)
def test_a_value_shaped_like_a_key_in_a_post_or_a_place_shows_as_hidden(secret: str) -> None:
    document = made_in_n8n()
    node(document, "Post summary")["parameters"]["text"] = f"Post to {secret}"
    node(document, "Post summary")["parameters"]["channelId"]["value"] = secret
    document["name"] = f"see {secret}"
    report = report_of(document, "n8n")
    assert secret not in repr(report)
    [post] = [t for t in report.touches if t.action == "posts"]
    assert "(hidden, looks like a key)" in text(post.phrase)


@pytest.mark.parametrize(
    "words",
    [
        "Basic settings",
        "Basic approval",
        "monkey=12345678",
        "passkey=whatever1",
        "issuekey=PROJ-1234",
        "pinned to commit " + "".join(("0123456789", "abcdef0123", "456789abcd", "ef01234567")),
    ],
)
def test_ordinary_words_near_a_key_s_shape_stay_shown(words: str) -> None:
    document = made_in_n8n()
    node(document, "Post summary")["parameters"]["text"] = words
    [post] = [t for t in report_of(document, "n8n").touches if t.action == "posts"]
    assert f"“{words}”" in text(post.phrase)


def test_a_block_off_by_its_version_could_change_or_send_data_and_an_off_write_changes_it() -> None:
    document = react()
    node(document, "Tell #releases")["typeVersion"] = 1
    [post] = [t for t in report_of(document).touches if t.block.text == "Tell #releases"]
    assert (post.action, post.system) == ("writes", "Slack"), (
        "it is Slack's block, doing who knows what"
    )
    assert text(post.phrase).startswith("could change or send data through “Tell #releases”")
    [write] = [t for t in report_of(made_in_n8n(), "n8n").touches if t.system == "Jira"]
    assert text(write.phrase).startswith("could change data in Jira through “Open an issue”")


def test_a_place_held_in_a_collection_shows_its_value() -> None:
    document = react()
    node(document, "Tell #releases")["parameters"]["channelId"] = {"value": "C9", "mode": "id"}
    [post] = [t for t in report_of(document).touches if t.action == "posts"]
    assert post.place == Quoted("C9")


def test_a_write_with_its_yes_and_a_flag_of_another_kind_still_waits_for_its_yes() -> None:
    document = fastapi()
    node(document, "Create ticket")["credentials"] = {"jiraApi": {"id": "alices", "name": "x"}}
    report = report_of(document)
    assert [f.rule for f in report.flags] == ["key_not_made"]
    assert [(a.block.text, a.decides) for a in report.approves] == [("Create ticket", EachRun(1))]


def test_record_the_run_is_a_step_and_fixed_for_you_but_never_in_in_short() -> None:
    report = report_of(checked(hacker_news()))

    assert (
        "runs_before_ours",
        "Added Record the run after each trigger, so every run is recorded.",
    ) in {(c.rule, c.words) for c in report.fixed}
    assert [
        (s.name.text, s.ours, s.tag) for s in report.steps if s.name.text == "Record the run"
    ] == [("Record the run", True, "Records the run")]
    assert "Record" not in text(report.in_short)


def test_a_place_still_needed_never_shows_as_its_placeholder_in_short() -> None:
    from tests.test_drafted_layout import ERROR_WORKFLOW as LAID_ERROR
    from tests.test_drafted_layout import KNOWN as LAID_KNOWN
    from tests.test_drafted_layout import checked, release_check

    plan = release_check(run_time=None).model_dump()
    for setting in plan["settings"]:
        setting.update({"value": None, "mark": "needed"})
    document = checked(WorkflowPlan.model_validate(plan))
    assert "<<" in json.dumps(document)
    report = workflow_report(
        Drafted(document, {}, ()), Team(LAID_ERROR, TEAM_ZONE, LAID_KNOWN, tell_flow=True)
    )

    assert "<<" not in text(report.in_short)
    assert not any("<<" in text(touch.phrase) for touch in report.touches)


def test_a_set_up_can_say_its_settings_were_set_in_the_sandbox() -> None:
    report = workflow_report(SetUp("n8n", made_in_n8n(), {}, "Set in the sandbox"), TEAM)
    assert {s.said for s in report.settings} == {"Set in the sandbox"}


def test_a_run_time_is_always_called_run_time_not_by_the_drafter_s_words() -> None:
    from platform_api.builder.drafted_settings import _from_plan
    from platform_api.orchestration import PlanSetting

    setting = PlanSetting(
        id="run_time",
        kind="run_time",
        label="Every Monday at 9am",
        fills=[],
        value="monday 09:00",
        mark="filled",
    )
    assert _from_plan(setting, None, False).label == "Run time"


def top_five_from_the_front_page() -> Doc:
    """The Hacker News draft of 3 Dec: "Every morning at 8, get the top 5 Hacker News stories and
    tell the team in Teams"."""
    document = checked(hacker_news())
    node(document, "Top stories")["parameters"].update(
        limit=5, returnAll=False, additionalFields={"tags": ["front_page"]}
    )
    return document


def test_a_read_says_how_many_it_reads_and_names_a_tag_as_n8n_shows_it() -> None:
    """Before, In short said it reads Hacker News “front_page”, n8n's value for the tag, and
    left out the 5 stories the person asked for."""
    report = report_of(top_five_from_the_front_page())

    assert text(report.in_short) == (
        "Every Monday at 9:00, it reads up to 5 results from Hacker News “Front Page”. "
        "It posts in the team’s Teams channel. It changes nothing."
    )
    [read] = [t for t in report.touches if t.action == "reads"]
    assert text(read.phrase) == "reads up to 5 results from Hacker News “Front Page”"


@pytest.mark.parametrize(
    "parameters",
    [{"returnAll": True, "limit": 5}, {"limit": "={{ 5 }}"}, {}],
    ids=["all", "expression", "default"],
)
def test_a_read_that_returns_all_or_sets_no_number_claims_no_count(parameters: Doc) -> None:
    document = checked(hacker_news())
    node(document, "Top stories")["parameters"].update(parameters)

    assert text(report_of(document).in_short).startswith(
        "Every Monday at 9:00, it reads Hacker News."
    )


def test_with_no_tell_flow_a_tell_never_claims_it_tells_the_team_and_says_what_it_needs() -> None:
    """Before, the draft said it tells the team in its Teams channel while Settings said the Tell
    flow was not set up yet, so nothing would reach the team."""
    report = report_of(top_five_from_the_front_page(), team=NO_TELL_FLOW)

    assert text(report.in_short) == (
        "Every Monday at 9:00, it reads up to 5 results from Hacker News “Front Page”. "
        "It would post in the team’s Teams channel. It changes nothing."
    )
    assert "tells the team" not in text(report.in_short)
    assert "post in the team’s Teams channel" in text(report.in_short)
    assert "Tell flow" not in text(report.in_short)
    assert [(t.system, t.not_connected) for t in report.touches if t.action == "posts"] == [
        ("Teams", True)
    ]


PRACTICE_TEAMS = Team(ERROR_WORKFLOW, TEAM_ZONE, KNOWN, tell_flow=False, tell_in_practice=True)


def test_with_the_practice_teams_copy_a_channel_tell_posts_there_and_is_not_a_gap() -> None:
    """Before, the Approver read "Teams isn’t connected yet, so nothing goes out" while the run
    posted the notice in the practice Teams copy, which the Teams panel shows."""
    report = report_of(top_five_from_the_front_page(), team=PRACTICE_TEAMS)

    assert text(report.in_short) == (
        "Every Monday at 9:00, it reads up to 5 results from Hacker News “Front Page”. "
        "It posts in the team’s Teams channel, in the practice Teams copy. It changes nothing."
    )
    assert [(t.system, t.not_connected) for t in report.touches if t.action == "posts"] == [
        ("Teams", False)
    ]


def test_with_the_practice_teams_copy_an_email_tell_is_still_not_connected() -> None:
    """The practice copy shows Teams posts only, so an email reaches no one."""
    document = top_five_from_the_front_page()
    node(document, "Tell the team")["parameters"]["where"] = "email"
    report = report_of(document, team=PRACTICE_TEAMS)

    assert [(t.system, t.not_connected) for t in report.touches if t.action == "posts"] == [
        ("email", True)
    ]


def test_with_a_tell_flow_a_tell_is_connected() -> None:
    report = report_of(top_five_from_the_front_page())

    assert [(t.system, t.not_connected) for t in report.touches if t.action == "posts"] == [
        ("Teams", False)
    ]


def ask_without_a_write(approvers: int | None) -> Doc:
    """Start, then an Ask an Approver step, then Edit Fields on its Yes exit: nothing is written."""
    parameters: dict[str, Any] = {} if approvers is None else {"approvers": approvers}
    return {
        "name": "Ask only",
        "nodes": [
            {"name": "Start", "type": "CUSTOM.wabStartFromPortal", "typeVersion": 1},
            {
                "name": "Ask an Approver",
                "type": "CUSTOM.wabAskForYes",
                "typeVersion": 1,
                "parameters": parameters,
            },
            {"name": "Edit Fields", "type": "n8n-nodes-base.set", "typeVersion": 3.4},
        ],
        "connections": {
            "Start": {"main": [[{"node": "Ask an Approver", "type": "main", "index": 0}]]},
            "Ask an Approver": {
                "main": [[], [{"node": "Edit Fields", "type": "main", "index": 0}]]
            },
        },
        "settings": {},
    }


@pytest.mark.parametrize(
    ("approvers", "who"),
    [
        (None, "an Approver on each run, and waits for approval"),
        (1, "an Approver on each run, and waits for approval"),
        (2, "2 Approvers on each run, and waits for both to approve, one after the other"),
    ],
)
def test_walk8_an_ask_step_with_no_write_after_it_is_in_the_short_words(
    approvers: int | None, who: str
) -> None:
    said = text(report_of(ask_without_a_write(approvers)).in_short)
    assert "It changes nothing." in said
    assert f"It asks {who}." in said


def ask_then(block: dict[str, Any]) -> Doc:
    """Walk 18's "Walk18 http": Start, an Ask an Approver step, then one of n8n's blocks on its
    Yes exit."""
    document = ask_without_a_write(1)
    document["nodes"] = [n for n in document["nodes"] if n["name"] != "Edit Fields"]
    document["nodes"].append(block)
    to = {"node": block["name"], "type": "main", "index": 0}
    document["connections"]["Ask an Approver"]["main"] = [[], [to]]
    return document


HTTP_REQUEST = {
    "name": "HTTP Request",
    "type": "n8n-nodes-base.httpRequest",
    "typeVersion": 4.2,
    "parameters": {"method": "POST", "url": "https://example.com/anything"},
}
CODE_BLOCK = {
    "name": "Code",
    "type": "n8n-nodes-base.code",
    "typeVersion": 2,
    "parameters": {"jsCode": "return $input.all();"},
}


@pytest.mark.parametrize("block", [HTTP_REQUEST, CODE_BLOCK])
def test_w16h_a3_a_block_an_ask_step_guards_gets_approval_on_each_run(
    block: dict[str, Any],
) -> None:
    """W16h A3: the short words said "with no approval on each run" for a block an Ask an
    Approver step guards, while Who approves said it waits for one. It says what our writes say."""
    guarded = text(report_of(ask_then(deepcopy(block)), "n8n").in_short)
    assert f"“{block['name']}”" in guarded
    assert "with no approval" not in guarded and ", each after approval." in guarded
    unguarded = ask_then(deepcopy(block))
    unguarded["connections"]["Start"]["main"] = [
        [{"node": block["name"], "type": "main", "index": 0}]
    ]
    del unguarded["connections"]["Ask an Approver"]
    alone = text(report_of(unguarded, "n8n").in_short)
    assert "with no approval on each run" in alone


def ask_after_a_proposal(approvers: int | None) -> Doc:
    """Walk 8's shape with a Propose a change between Start and the step: shape E of W11b."""
    document = ask_without_a_write(approvers)
    propose = {"action": "jira.create_ticket", "place": "MOCK", "title": "t", "body": "b"}
    document["nodes"].append(
        {
            "name": "Propose a change",
            "type": "CUSTOM.wabProposeChange",
            "typeVersion": 1,
            "parameters": propose,
        }
    )
    to = [{"node": "Propose a change", "type": "main", "index": 0}]
    document["connections"]["Start"]["main"] = [to]
    document["connections"]["Propose a change"] = {
        "main": [[{"node": "Ask an Approver", "type": "main", "index": 0}]]
    }
    return document


@pytest.mark.parametrize(
    ("approvers", "who"),
    [
        (1, "an Approver only when a run proposes a change, and waits for approval"),
        (
            2,
            "2 Approvers only when a run proposes a change, and waits for both to approve, "
            "one after the other",
        ),
    ],
)
def test_an_ask_step_after_a_proposal_says_it_asks_only_when_a_run_proposes_a_change(
    approvers: int, who: str
) -> None:
    """The Fable review of W11b, minor 5, and W11b's open point 1: a run that proposes nothing
    leaves the step by Nothing to change, so the words never say each run waits."""
    said = text(report_of(ask_after_a_proposal(approvers)).in_short)
    assert f"It asks {who}." in said
    assert "on each run" not in said


def test_the_run_line_says_whether_its_ask_step_asks_on_each_run_or_only_on_a_proposal() -> None:
    """So the workflow page's Who approves says it as the short words do."""
    after = {s.kind: s.only_when_proposed for s in block_steps(ask_after_a_proposal(1))}
    alone = {s.kind: s.only_when_proposed for s in block_steps(ask_without_a_write(1))}
    assert (after["approval"], alone["approval"]) == (True, False)
    assert after["step"] is None and alone["step"] is None


def test_a_workflow_with_no_ask_step_keeps_its_short_words() -> None:
    said = text(report_of(react()).in_short)
    assert "Ask an Approver" not in said


def jira_read(query: object, place: str | None = "MOCK") -> Touch:
    parameters = {"source": "jira_tickets", "query": query, "place": place}
    tickets = _tickets(parameters)  # pyright: ignore[reportArgumentType]
    return Touch(
        "reads",
        "Jira",
        Quoted(place) if place else None,
        Quoted("Read"),
        ("reads Jira",),
        tickets=tickets,
    )


def tell_touch(where: str, **kw: Any) -> Touch:
    return Touch("posts", "Teams", None, Quoted("Tell"), ("tells the team",), tell=where, **kw)


@pytest.mark.parametrize(
    ("query", "said"),
    [
        (
            "statusCategory != Done AND updated <= -3d ORDER BY updated ASC",
            "open tickets in Jira project “MOCK” that haven’t changed for 3 days",
        ),
        (
            'resolution = Unresolved AND updated <= "-1w"',
            "open tickets in Jira project “MOCK” that haven’t changed for 1 week",
        ),
        ("", "tickets in Jira project “MOCK”"),
        ("labels = urgent", "tickets that match its own search in Jira project “MOCK”"),
        ("={{ $json.q }}", "tickets that match its own search in Jira project “MOCK”"),
    ],
)
def test_the_summary_says_which_tickets_from_the_blocks_own_search(query: str, said: str) -> None:
    assert text(_summary([jira_read(query)])) == f"Reads {said}. It changes nothing."


def test_the_summary_reads_then_posts_in_two_short_sentences() -> None:
    query = "statusCategory != Done AND updated <= -3d"
    posted = text(_summary([jira_read(query), tell_touch("channel")]))
    assert posted == (
        "Reads open tickets in Jira project “MOCK” that haven’t changed for 3 days, "
        "and posts them in the team’s Teams channel. It changes nothing."
    )
    gone = text(_summary([jira_read(query), tell_touch("channel", not_connected=True)]))
    assert gone == (
        "Reads open tickets in Jira project “MOCK” that haven’t changed for 3 days. "
        "Teams isn’t connected, so it won’t post anything yet. It changes nothing."
    )


def test_a_summary_that_starts_with_the_post_keeps_the_capital_in_Teams() -> None:
    """W16h B7: "Posts it in the team’s teams channel, in the practice teams copy." came from
    str.capitalize() lowering the rest of the sentence."""
    practice = Touch(
        "posts",
        "Teams",
        None,
        Quoted("Tell"),
        ("posts in the team’s Teams channel, in the practice Teams copy",),
        tell="channel",
    )
    assert text(_summary([practice])) == (
        "Posts it in the team’s Teams channel, in the practice Teams copy. It changes nothing."
    )


def test_a_tell_to_both_on_the_practice_copy_posts_there_and_says_email_is_not_connected() -> None:
    document = top_five_from_the_front_page()
    node(document, "Tell the team")["parameters"]["where"] = "both"
    report = report_of(document, team=PRACTICE_TEAMS)
    [post] = [t for t in report.touches if t.action == "posts"]
    assert (post.system, post.not_connected) == ("email", True)
    assert "isn’t connected yet" not in text(post.phrase)
    assert text(report.summary).endswith(
        "posts it in the team’s Teams channel, in the practice Teams copy. "
        "Email isn’t connected, so it won’t send anything yet. It changes nothing."
    )


def test_one_count_of_risks_includes_a_system_that_is_not_connected() -> None:
    gone = report_of(top_five_from_the_front_page(), team=NO_TELL_FLOW)
    assert gone.risky == len(gone.notes) + 1
    there = report_of(top_five_from_the_front_page())
    assert there.risky == len(there.notes)
