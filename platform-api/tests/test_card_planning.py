"""The Planner's plan, with a fake planner standing in for the model."""

from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

from platform_api.builder.cards import VERSION_CHECKER
from platform_api.builder.models import (
    CannotDo,
    ModelTrouble,
    NewAgent,
    StarterView,
    UseSaved,
)
from platform_api.builder.planning import (
    FALLBACK_WORDS,
    PROBLEM_WORDS,
    READ_FAILED,
    STARTERS,
    NoModelConnected,
    RuntimeNotAnswering,
    plan,
)
from platform_api.orchestration import (
    CardDraft,
    Choice,
    ChooseResult,
    Chosen,
    ChosenAgent,
    Drafted,
    DraftResult,
    LibraryCard,
    ModelProblem,
    NoModel,
    RuntimeDown,
)
from platform_api.orchestration.agents import DraftApproval, DraftBlock, DraftInput, MissingTool

pytestmark = pytest.mark.anyio

LIBRARY = [VERSION_CHECKER]
REPO = "GitHub repository"
PROJECT = "Jira project"


@dataclass
class FakePlanner:
    chose: ChooseResult | NoModel | RuntimeDown = field(
        default_factory=lambda: Chosen(choice=Choice(decision="cannot_do", reason="No."))
    )
    drafted: DraftResult | NoModel | RuntimeDown | None = field(
        default_factory=lambda: draft(can_do=False, why_not="No.")
    )
    asked: list[Sequence[LibraryCard]] = field(default_factory=lambda: [])
    drafts: int = 0

    async def has_model(self) -> bool:
        return True

    async def choose(self, task: str, library: Sequence[LibraryCard]):
        self.asked.append(library)
        return self.chose

    async def draft(self, task: str):
        self.drafts += 1
        assert self.drafted is not None
        return self.drafted


def chosen(decision: str, *agents: ChosenAgent, reason: str = "Because.", **more: object):
    return Chosen(
        choice=Choice.model_validate(
            {"decision": decision, "agents": list(agents), "reason": reason, **more}
        )
    )


def agent(card_id: str = "crd_version_checker", **values: str) -> ChosenAgent:
    return ChosenAgent(card_id=card_id, part="Check it.", values=values)


def draft(**changes: object) -> Drafted:
    base: dict[str, object] = {
        "can_do": True,
        "name": "Weekly summary",
        "purpose": "Summarises the week.",
        "good_for": ["Every Friday summarise"],
        "inputs": [DraftInput(name="Project", kind="jira_project", example="MOCK")],
        "blocks": [DraftBlock(say="Search.", tool="jira.search")],
        "approvals": [],
    }
    return Drafted(draft=CardDraft.model_validate({**base, **changes}))


async def test_the_library_is_sent_as_summaries():
    planner = FakePlanner()
    await plan(planner, LIBRARY, "check langgraph")
    [sent] = planner.asked
    assert [c.card_id for c in sent] == ["crd_version_checker"]
    assert sent[0].tools == ["github.read_releases", "jira.search", "jira.create_ticket"]


async def test_one_saved_agent_with_values_from_the_task():
    planner = FakePlanner(
        chose=chosen("use_one", agent(**{REPO: "langchain-ai/langgraph", PROJECT: "MOCK"}))
    )
    result = await plan(planner, LIBRARY, "check langgraph and raise a ticket in MOCK", ("MOCK",))
    assert isinstance(result, UseSaved)
    assert result.decision == "use_one"
    [planned] = result.agents
    assert planned.card.card_id == "crd_version_checker"
    assert planned.values == {REPO: "langchain-ai/langgraph", PROJECT: "MOCK"}
    assert planned.missing == []
    assert planner.drafts == 0


async def test_a_value_that_does_not_fit_its_kind_is_dropped_and_listed_as_missing():
    planner = FakePlanner(
        chose=chosen("use_one", agent(**{REPO: "langchain-ai/langgraph", PROJECT: "the mock one"}))
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, UseSaved)
    [planned] = result.agents
    assert planned.values == {REPO: "langchain-ai/langgraph"}
    assert planned.missing == [PROJECT]


async def test_values_for_inputs_the_card_does_not_have_are_ignored():
    planner = FakePlanner(chose=chosen("use_one", agent(**{"Target": "SECRET", PROJECT: "MOCK"})))
    result = await plan(planner, LIBRARY, "raise a ticket in MOCK", ("MOCK",))
    assert isinstance(result, UseSaved)
    assert result.agents[0].values == {PROJECT: "MOCK"}
    assert result.agents[0].missing == [REPO]


@pytest.mark.parametrize(
    ("task", "value"),
    [
        ("Check langchain-ai/langgraph, read tickets in MOCK and raise a ticket in OPS", "MOCK"),
        ("Check langchain-ai/langgraph, read tickets in MOCK and raise a ticket in OPS", "OPS"),
        ("Check langchain-ai/langgraph and raise a ticket in MOCK or OPS", "MOCK"),
        ("Check langchain-ai/langgraph and raise a ticket", "MOCK"),
        ("Check langchain-ai/langgraph and raise a ticket in SECRET", "SECRET"),
        ("Check langchain-ai/langgraph and raise a ticket not in MOCK", "MOCK"),
    ],
)
async def test_a_saved_agent_s_project_is_filled_only_with_the_one_listed_project_named(
    task: str, value: str
):
    """The project decides where the ticket is written. Before, the model's value was kept, so
    words that name two projects filled the first, and words that name none kept its guess."""
    values = {REPO: "langchain-ai/langgraph", PROJECT: value}
    planner = FakePlanner(chose=chosen("use_one", agent(**values)))
    result = await plan(planner, LIBRARY, task, ("MOCK", "OPS"))
    assert isinstance(result, UseSaved)
    [planned] = result.agents
    assert (planned.values, planned.missing) == ({REPO: "langchain-ai/langgraph"}, [PROJECT])


async def test_a_saved_agent_s_project_is_the_listed_one_the_words_name():
    values = {REPO: "langchain-ai/langgraph", PROJECT: "MOCK"}
    planner = FakePlanner(chose=chosen("use_one", agent(**values)))
    result = await plan(planner, LIBRARY, "check langgraph and raise a ticket in MOCK", ("MOCK",))
    assert isinstance(result, UseSaved) and result.agents[0].values == values


async def test_agents_not_in_the_library_are_dropped_and_a_repeat_is_kept_once():
    planner = FakePlanner(
        chose=chosen("use_several", agent("crd_made_up"), agent(), agent(), reason="Two parts.")
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, UseSaved)
    assert [a.card.card_id for a in result.agents] == ["crd_version_checker"]
    assert result.decision == "use_one"


async def test_no_real_agent_left_means_a_new_agent_is_drafted():
    planner = FakePlanner(chose=chosen("use_one", agent("crd_made_up")), drafted=draft())
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, NewAgent)
    assert planner.drafts == 1


async def test_at_most_three_agents():
    cards = [VERSION_CHECKER.model_copy(update={"card_id": f"crd_{n}"}) for n in range(5)]
    planner = FakePlanner(chose=chosen("use_several", *[agent(c.card_id) for c in cards]))
    result = await plan(planner, cards, "x")
    assert isinstance(result, UseSaved)
    assert len(result.agents) == 3 and result.decision == "use_several"


async def test_a_new_agent_comes_back_checked_and_never_saved():
    planner = FakePlanner(
        chose=chosen("new_agent", reason="Nothing fits.", questions=["Which project?"]),
        drafted=draft(
            blocks=[DraftBlock(say="Raise it.", tool="jira.create_ticket")],
            approvals=[DraftApproval(tool="jira.create_ticket", approvers=2, why="Be careful.")],
            questions=["Which project?", "Which day?"],
            missing_tools=[MissingTool(need="Teams", why="To post the summary.")],
        ),
    )
    result = await plan(planner, LIBRARY, "every Friday summarise")
    assert isinstance(result, NewAgent)
    assert result.problems == []
    assert [(a.tool, a.approvers) for a in result.approvals] == [("jira.create_ticket", 2)]
    assert result.draft.approvals == result.approvals
    assert result.reason == "Nothing fits."
    assert result.questions == ["Which project?", "Which day?"]
    assert [m.need for m in result.missing_tools] == ["Teams"]


async def test_a_draft_with_problems_its_words_cant_fix_comes_back_repaired():
    """Before, the old name and the missing tool were listed as problems, and the card said to
    change the words, which could fix neither. test_card_draft_repair.py has each case."""
    planner = FakePlanner(
        chose=chosen("new_agent"),
        drafted=draft(
            name="Forge",
            blocks=[
                DraftBlock(say="Remove.", tool="gitlab.remove_member"),
                DraftBlock(say="Search.", tool="jira.search"),
            ],
            inputs=[],
        ),
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, NewAgent)
    assert result.problems == []
    assert result.draft.name == "New agent"
    assert [m.need for m in result.missing_tools] == ["Remove"]


CAROL = (
    "Every Friday at 16:00, find Jira tickets in project MOCK that nobody updated for 14 days, "
    "and raise one Jira ticket in MOCK that lists them"
)


async def test_carols_draft_gets_the_jira_project_input_it_left_out_so_she_has_a_way_on():
    """The model's draft for Carol used two Jira tools and no Jira project input. Changing their
    words could not fix that, so the platform adds the input, empty, and they fill it in."""
    planner = FakePlanner(
        chose=chosen("new_agent"),
        drafted=draft(
            name="Stale ticket lister",
            inputs=[DraftInput(name="Days without update", kind="text", example="14")],
            blocks=[
                DraftBlock(
                    say="Find tickets nobody updated for that many days.", tool="jira.search"
                ),
                DraftBlock(say="Raise one ticket that lists them.", tool="jira.create_ticket"),
            ],
            approvals=[DraftApproval(tool="jira.create_ticket", approvers=1, why="")],
        ),
    )
    result = await plan(planner, LIBRARY, CAROL)
    assert isinstance(result, NewAgent)
    assert result.problems == []
    assert [i.name for i in result.draft.inputs if i.kind == "jira_project"] == [PROJECT]
    assert [(a.tool, a.approvers) for a in result.approvals] == [("jira.create_ticket", 1)]


CAROL_STEPS = [
    DraftBlock(say="Find tickets nobody updated for 14 days.", tool="jira.search"),
    DraftBlock(say="Raise one ticket that lists them.", tool="jira.create_ticket"),
]


async def drafted_inputs(*inputs: DraftInput) -> list[tuple[str, str]]:
    planner = FakePlanner(
        chose=chosen("new_agent"), drafted=draft(inputs=list(inputs), blocks=CAROL_STEPS)
    )
    result = await plan(planner, LIBRARY, CAROL)
    assert isinstance(result, NewAgent)
    assert result.problems == []
    return [(i.name, i.kind) for i in result.draft.inputs]


@pytest.mark.parametrize("name", ["Jira project", "jira project", "Project", "Project key"])
async def test_a_text_input_already_named_for_the_jira_project_is_that_input_not_a_second(
    name: str,
):
    """Before, the platform added its own Jira project input beside it, and the two names
    clashed, so Set up stopped at "Two inputs are called Jira project"."""
    given = DraftInput(name=name, kind="text", example="MOCK")
    assert await drafted_inputs(given) == [(name, "jira_project")]


async def test_a_text_input_named_for_the_project_beside_the_real_one_is_dropped():
    text = DraftInput(name="Jira project", kind="text")
    real = DraftInput(name="Project", kind="jira_project")
    assert await drafted_inputs(text, real) == [("Project", "jira_project")]


async def test_a_text_input_named_otherwise_stays_beside_the_added_project():
    days = DraftInput(name="Days without update", kind="text")
    assert await drafted_inputs(days) == [
        ("Days without update", "text"),
        (PROJECT, "jira_project"),
    ]


@pytest.mark.parametrize("tool", ["jira.search", "jira.read_ticket", "jira.create_ticket"])
async def test_a_draft_missing_the_input_its_tool_needs_is_given_it_once(tool: str):
    blocks = [DraftBlock(say="Do it.", tool=tool), DraftBlock(say="Again.", tool=tool)]
    planner = FakePlanner(chose=chosen("new_agent"), drafted=draft(blocks=blocks, inputs=[]))
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, NewAgent)
    assert result.problems == []
    assert [(i.name, i.kind, i.example) for i in result.draft.inputs] == [
        (PROJECT, "jira_project", "MOCK")
    ]


async def test_a_draft_that_reads_github_only_gets_no_input_it_does_not_need():
    blocks = [DraftBlock(say="Read the releases.", tool="github.read_releases")]
    planner = FakePlanner(chose=chosen("new_agent"), drafted=draft(blocks=blocks, inputs=[]))
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, NewAgent)
    assert result.draft.inputs == []


async def test_a_draft_that_cannot_be_done_is_a_refusal_with_the_missing_tools():
    planner = FakePlanner(
        chose=chosen("new_agent"),
        drafted=draft(
            can_do=False,
            why_not="It needs Confluence.",
            missing_tools=[MissingTool(need="Confluence", why="To edit the page.")],
        ),
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, CannotDo)
    assert result.reason == "It needs Confluence."
    assert [m.need for m in result.missing_tools] == ["Confluence"]


WEEKLY_BUGS = "Every Monday at 9am, list last week's new bugs in one new Jira ticket"
SAVED_AGENT_CANT = (
    "The saved Version checker agent only checks public GitHub repositories for new releases. "
    "It cannot search for bug tickets by date."
)


async def test_a_choice_that_no_saved_agent_can_do_it_drafts_a_new_agent():
    """Walk 3 of 3 Dec 2026, C2-01: with only the Version checker saved, the choice for the
    platform's own offer came back cannot_do about that agent, and the card said "I can't set
    this up". The tools do it, so only a drafted agent may say it can't."""
    weekly = draft(
        name="Weekly new bugs list",
        blocks=[
            DraftBlock(say="Find the bug tickets created in the last 7 days.", tool="jira.search"),
            DraftBlock(say="Create one ticket that lists them.", tool="jira.create_ticket"),
        ],
        approvals=[DraftApproval(tool="jira.create_ticket", approvers=1, why="It writes.")],
    )
    planner = FakePlanner(chose=chosen("cannot_do", reason=SAVED_AGENT_CANT), drafted=weekly)

    result = await plan(planner, LIBRARY, WEEKLY_BUGS, ("MOCK",))

    assert isinstance(result, NewAgent), result
    assert planner.drafts == 1
    assert [b.tool for b in result.draft.blocks] == ["jira.search", "jira.create_ticket"]


async def test_a_choice_that_it_can_t_be_done_is_said_by_the_draft_with_what_it_lacks():
    planner = FakePlanner(
        chose=chosen("cannot_do", reason="Too risky to automate."),
        drafted=draft(
            can_do=False,
            why_not="Removing access is too risky to automate.",
            missing_tools=[MissingTool(need="GitLab", why="To change a group.")],
        ),
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, CannotDo)
    assert result.reason == "Removing access is too risky to automate."
    assert [m.need for m in result.missing_tools] == ["GitLab"]
    assert planner.drafts == 1


@pytest.mark.parametrize("reason", sorted(PROBLEM_WORDS))
async def test_a_model_problem_is_told_in_the_platforms_own_words(reason: str):
    problem = ModelProblem.model_validate(
        {"reason": reason, "message": "The provider said: sk-secret-key rejected"}
    )
    result = await plan(FakePlanner(chose=problem), LIBRARY, "x")
    assert isinstance(result, ModelTrouble)
    assert result.message == PROBLEM_WORDS[reason]
    assert "sk-" not in result.message


async def test_a_model_problem_while_drafting_is_told_too():
    problem = ModelProblem(reason="too_slow", message="slow")
    planner = FakePlanner(chose=chosen("new_agent"), drafted=problem)
    result = await plan(planner, LIBRARY, "x")
    assert result == ModelTrouble(message=PROBLEM_WORDS["too_slow"])


async def test_no_model_and_a_runtime_that_is_down_are_not_plans():
    assert isinstance(await plan(FakePlanner(chose=NoModel()), LIBRARY, "x"), NoModelConnected)
    assert isinstance(
        await plan(FakePlanner(chose=RuntimeDown("refused")), LIBRARY, "x"), RuntimeNotAnswering
    )
    down = FakePlanner(chose=chosen("new_agent"), drafted=RuntimeDown("refused"))
    assert isinstance(await plan(down, LIBRARY, "x"), RuntimeNotAnswering)
    gone = FakePlanner(chose=chosen("new_agent"), drafted=NoModel())
    assert isinstance(await plan(gone, LIBRARY, "x"), NoModelConnected)


async def test_the_models_long_text_is_cut_and_its_questions_trimmed():
    long = "word " * 400
    planner = FakePlanner(
        chose=chosen("cannot_do", reason=long, questions=["Q"] * 8 + [long]),
        drafted=draft(can_do=False, why_not=None),
    )
    result = await plan(planner, LIBRARY, "x")
    assert isinstance(result, CannotDo) and len(result.reason) <= 500


def test_the_fallback_offers_only_starters_that_open_a_page():
    """Walk, 12 Dec 2026: two of the fallback's starters stood for tasks with nothing to press,
    since a task needs the Planner, which just failed to read one, and New workflow is gone. A
    starter now always opens a page, so none is shown dead (principle 9)."""
    assert [(s.name, s.opens) for s in STARTERS] == [
        ("Keep our software up to date", "software_watchlist"),
    ]
    assert "task" not in StarterView.model_fields
    for why, words in FALLBACK_WORDS.items():
        assert "one of these" not in words
        if why in READ_FAILED:
            assert "Software watchlist" not in words
        else:
            assert words.endswith("start from the Software watchlist.")


def test_a_slow_or_failed_read_says_nothing_was_done_and_offers_the_same_words_again():
    """Scenario C16: a read that was too slow or failed says so, says nothing was saved, started
    or sent, and points at Try again, never at a starter the task never asked for."""
    assert {"too_slow", "trouble"} == READ_FAILED
    assert FALLBACK_WORDS["too_slow"] == (
        "The Planner took too long to read your task. Nothing was saved, started or sent. "
        "Try again sends the same words."
    )
    assert FALLBACK_WORDS["trouble"] == (
        "The Planner couldn’t read your task just now. Nothing was saved, started or sent. "
        "Try again sends the same words."
    )
