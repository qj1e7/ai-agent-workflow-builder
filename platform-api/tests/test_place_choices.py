"""Pick lists from the key's reach (DG15): a GitHub repository or a Confluence page, the team's
own first, then each one the system's key can see, by the system's own names. A system nobody
added gives only the team's own, and one that didn't answer says so in its own words, never an
error."""

from typing import Any

import pytest

from platform_api.builder.place_links import Named, NotAdded, Unreached, ours_first
from tests.test_checks_before_deploy import REPO, PlacesLab, places_lab
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import drafted
from tests.test_team_defaults import needing

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

OURS = Named("fastapi/fastapi", "fastapi/fastapi")


def test_the_team_s_own_come_first_named_as_the_system_names_them():
    listed = [Named(REPO, REPO), Named("fastapi/fastapi", "FastAPI")]

    assert ours_first([OURS], listed) == (
        (Named("fastapi/fastapi", "FastAPI"), Named(REPO, REPO)),
        None,
    )
    assert ours_first([OURS], NotAdded()) == ((OURS,), None)
    assert ours_first([OURS], Unreached("GitHub returned 503 Service Unavailable.")) == (
        (OURS,),
        "GitHub returned 503 Service Unavailable.",
    )


async def choices(lab: PlacesLab, kind: str, user: str = "alice", status: int = 200) -> Any:
    answer = await lab.lab.call(user, "GET", f"/api/v1/place-choices/{kind}")
    assert answer.status_code == status, answer.text
    return answer.json()


async def test_a_set_up_card_s_repository_offers_the_team_s_own_then_what_github_s_key_sees(
    places_lab: PlacesLab,
):
    places_lab.places.lists["repository"] = [Named(REPO, REPO), OURS]

    listed = await choices(places_lab, "github_repo")

    assert listed == {
        "kind": "github_repo",
        "choices": [
            {"value": "fastapi/fastapi", "label": "fastapi/fastapi"},
            {"value": REPO, "label": REPO},
        ],
        "why_short": None,
    }


async def test_a_set_up_card_s_confluence_page_is_offered_by_its_title(places_lab: PlacesLab):
    places_lab.places.lists["confluence_page"] = [
        Named("123456", "Software inventory"),
        Named("4821", "Release notes"),
    ]

    listed = await choices(places_lab, "confluence_page")

    assert listed["choices"] == [
        {"value": "123456", "label": "Software inventory"},
        {"value": "4821", "label": "Release notes"},
    ]


async def test_a_system_not_added_or_not_answering_gives_only_the_team_s_own(
    places_lab: PlacesLab,
):
    not_added = await choices(places_lab, "github_repo")
    assert (not_added["choices"], not_added["why_short"]) == (
        [{"value": "fastapi/fastapi", "label": "fastapi/fastapi"}],
        None,
    )

    places_lab.places.lists["confluence_page"] = Unreached(
        "Confluence could not list the pages (503)."
    )
    down = await choices(places_lab, "confluence_page")
    assert (down["choices"], down["why_short"]) == (
        [{"value": "123456", "label": "123456"}],
        "Confluence could not list the pages (503).",
    )


async def test_only_an_operator_reads_the_pick_lists(places_lab: PlacesLab):
    refused = await choices(places_lab, "confluence_page", user="bob", status=403)
    assert refused["detail"].startswith("Only an Operator")
    await choices(places_lab, "jira_project", status=422)


async def test_a_draft_s_github_question_offers_what_github_s_key_sees_after_the_team_s_own(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    places_lab.places.lists["repository"] = [Named(REPO, REPO), Named("codesparks/ops", "x")]
    lab.drafter.answers = [drafted(needing(release_check(), "repository"))]

    view = await lab.start()

    [repository] = [s for s in view["settings"] if s["id"] == "repository"]
    assert [c["value"] for c in repository["choices"]] == [
        "fastapi/fastapi",
        REPO,
        "codesparks/ops",
    ]
