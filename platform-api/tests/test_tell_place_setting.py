"""Where a draft's Tell posts, as a setting: a guess unless the words named the place, only the
places the Tell flow posts to, and a place changed in n8n kept as the person's own. No database."""

import pytest

from platform_api.builder.drafted_settings import (
    NO_EMAILS,
    NO_FLOW,
    Source,
    asking,
    read_answer,
)
from platform_api.builder.tell_places import (
    tell_settings,
    tells_in_words,
    tells_read_back,
    with_tell,
)
from platform_api.builder.workflow_report import TellReach
from platform_api.orchestration import DrafterFacts, WorkflowPlan
from platform_api.shared import UserId
from tests.test_drafted_layout import block, wire

ALICE = UserId("alice")
NO_LIST = TellReach(flow=True)
WITH_LIST = TellReach(flow=True, email=True)
FACTS = DrafterFacts()


def told(where: str = "channel") -> WorkflowPlan:
    return WorkflowPlan.model_validate(
        {
            "name": "Told",
            "blocks": [
                block("Start", "n8n-nodes-base.manualTrigger", 1),
                block("Tell me", "CUSTOM.wabTell", 1, where=where, what="result"),
            ],
            "wires": [wire("Start", "Tell me")],
            "settings": [],
        }
    )


@pytest.mark.parametrize(
    ("words", "named"),
    [
        ("tell me about new releases", None),
        ("post it in Teams", "channel"),
        ("post it in MS Teams", "channel"),
        ("send the list to the team's Teams channel", "channel"),
        ("every Friday, tell the team on Teams what closed", "channel"),
        ("email me the open bugs", "email"),
        ("e-mail the team a summary", "email"),
        ("send me the results by email", "email"),
        ("post it in Teams and email me", "both"),
        ("steam releases", None),
        # Review of #625: a word in the request that isn't where the notice goes.
        ("Check the microsoft/teams-js repo for new releases and tell me", None),
        ("Ask an Approver in Teams first, then tell me what changed", None),
        ("Don't post in Teams, just tell me", None),
        ("Tell me when someone emails the support inbox about an outage", None),
        ("do not email me, post it in Teams", "channel"),
        ("never send it by email", None),
        ("Tell me in MS Teams when a release lands", "channel"),
        ("send a summary to our Teams channel", "channel"),
        ("notify us via Microsoft Teams", "channel"),
        ("send it by email", "email"),
        ("post in Teams and email the team", "both"),
        # Second review of #625: only an object may stand between the verb and the place.
        ("Tell me after an Approver says yes in Teams", None),
        ("Tell me when someone posts in Teams", None),
        ("Report what was posted in the Teams channel", None),
        ("Send me the list of people added to Teams this week", None),
        ("tell me without posting in Teams", None),
        ("tell me instead of posting to Teams", None),
        ("post it anywhere except in Teams", None),
        ("Tell me which tickets were sent by email", None),
        ("Tell me if a ticket mentions email me", None),
    ],
)
def test_only_teams_email_or_both_in_the_words_name_a_place(words: str, named: str | None):
    for where in ("channel", "email", "both"):
        [setting] = tell_settings(
            told(where), tells_in_words(told(where), {}, words, ALICE), NO_LIST
        )
        expected = "filled" if where == named else "guessed"
        assert setting.mark == expected, (words, where)


def test_with_no_email_list_teams_is_the_only_place_and_nothing_else_is_taken():
    [setting] = tell_settings(told(), {}, NO_LIST)

    assert asking(setting, FACTS).waits == NO_EMAILS
    unread = read_answer(setting, FACTS, choice="email", typed=None)
    assert getattr(unread, "words", None) == NO_EMAILS


def test_with_no_flow_the_card_says_the_flow_is_missing_too():
    [setting] = tell_settings(told(), {}, TellReach())

    assert asking(setting, FACTS).waits == NO_FLOW


def test_a_place_no_longer_offered_can_still_be_moved_back_to_teams():
    [setting] = tell_settings(told("email"), {}, NO_LIST)

    assert [c.value for c in asking(setting, FACTS).choices] == ["channel"]


def test_a_chosen_place_is_written_into_the_tell_and_kept_as_chosen():
    plan = with_tell(told(), "Tell me", "both")
    sources = {"tell:Tell me": Source("both", "chose", ALICE)}

    [setting] = tell_settings(plan, sources, WITH_LIST)

    assert plan.blocks[1].parameters["where"] == "both"
    assert (setting.mark, setting.value, setting.places) == (
        "filled",
        "both",
        ("channel", "email", "both"),
    )


def test_a_place_changed_in_n8n_is_the_person_s_own_and_one_left_alone_keeps_its_source():
    guessed = tell_settings(told(), tells_read_back(told(), told(), {}, ALICE), WITH_LIST)
    assert [s.mark for s in guessed] == ["guessed"]

    sources = tells_read_back(told(), told("email"), {}, ALICE)

    assert sources["tell:Tell me"] == Source("email", "n8n", ALICE)
    [setting] = tell_settings(told("email"), sources, WITH_LIST)
    assert setting.mark == "filled"
