"""Paste a link (DG14): a pasted link becomes the place it names, by the system's own name for
it, through the team's key, or it is refused in words."""

from typing import Any

import pytest

from platform_api.builder.place_links import (
    FromLink,
    Named,
    NotAdded,
    Unreached,
    named_by,
    read_link,
)
from tests.test_checks_before_deploy import REPO, FakePlaces, PlacesLab, places_lab, ready

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

SITE = "codesparks.atlassian.net"


@pytest.mark.parametrize(
    ("link", "project"),
    [
        (f"https://{SITE}/jira/software/projects/SUP/boards/1", "SUP"),
        (f"https://{SITE}/jira/software/c/projects/OPS/issues", "OPS"),
        (f"https://{SITE}/browse/OPS-123", "OPS"),
        (f"https://{SITE}/projects/MOCK", "MOCK"),
    ],
)
def test_a_jira_link_names_its_project(link: str, project: str):
    assert read_link("jira_project", link) == FromLink(project, SITE)


@pytest.mark.parametrize(
    "link",
    [
        f"https://{SITE}/wiki/spaces/SUP/pages/4821/Release+notes",
        f"https://{SITE}/wiki/pages/viewpage.action?pageId=4821",
    ],
)
def test_a_confluence_link_names_its_page_by_id(link: str):
    assert read_link("confluence_page", link) == FromLink("4821", SITE)


@pytest.mark.parametrize(
    "link",
    [
        f"https://github.com/{REPO}",
        f"https://github.com/{REPO}/releases/tag/1.0.0",
        f"https://github.com/{REPO}.git",
    ],
)
def test_a_github_link_names_its_repository(link: str):
    assert read_link("repository", link) == FromLink(REPO, "github.com")


@pytest.mark.parametrize(
    ("kind", "link"),
    [
        ("jira_project", f"https://{SITE}/jira/your-work"),
        ("confluence_page", f"https://{SITE}/wiki/spaces/SUP/overview"),
        ("repository", "https://github.com/langchain-ai"),
        ("repository", "langchain-ai/langgraph"),
        ("jira_project", "javascript:alert(1)"),
    ],
)
def test_a_link_that_names_no_place_of_its_kind_names_nothing(kind: Any, link: str):
    assert read_link(kind, link) is None


async def test_a_link_becomes_the_place_the_system_holds_or_is_refused_in_words():
    places = FakePlaces()
    places.places[("confluence_page", "4821")] = Named("4821", "Release notes")
    page = f"https://{SITE}/wiki/spaces/SUP/pages/4821/Release+notes"

    assert await named_by(places, "confluence_page", page) == Named("4821", "Release notes")
    assert await named_by(places, "confluence_page", page.replace("4821", "999")) == (
        "Confluence has no confluence page called 999."
    )
    assert await named_by(places, "confluence_page", f"https://{SITE}/wiki/home") == (
        "I couldn't find a confluence page in that link."
    )
    assert await named_by(places, "confluence_page", page.replace(SITE, "other.example")) == (
        f"That link is to other.example, not the team's Confluence at {SITE}."
    )
    places.places[("confluence_page", "4821")] = Unreached("Confluence didn't answer.")
    assert await named_by(places, "confluence_page", page) == "Confluence didn't answer."
    places.places[("confluence_page", "4821")] = NotAdded()
    assert await named_by(places, "confluence_page", page) == (
        "Confluence isn't added yet, so I can't look up that link."
    )


async def test_a_pasted_link_fills_the_question_marked_from_your_link(places_lab: PlacesLab):
    lab, places = places_lab.lab, places_lab.places
    other = "fastapi/fastapi"
    places.places[("repository", other)] = Named(other, other)
    view = await ready(lab)

    linked = await lab.answer(view, "repository", link=f"https://github.com/{other}/releases")

    [repository] = [s for s in linked["settings"] if s["id"] == "repository"]
    assert (repository["value"], repository["how"], repository["mark"]) == (other, "link", "filled")
    assert (repository["said"], repository["name"]) == ("From your link", other)
    assert repository["linkable"] is True


async def test_a_link_to_nothing_the_system_holds_is_refused_and_changes_nothing(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    view = await ready(lab)

    refused = await lab.answer(
        view, "repository", link="https://github.com/nobody/nothing", status=409
    )

    assert refused["detail"] == "GitHub has no github repository called nobody/nothing."
    assert (await lab.read(view["drafted_id"]))["revision"] == view["revision"]


async def test_a_project_a_change_lands_in_must_be_one_of_the_team_s_own(places_lab: PlacesLab):
    lab = places_lab.lab
    view = await ready(lab)

    refused = await lab.answer(
        view,
        "jira_project",
        link=f"https://{SITE}/jira/software/projects/OPS/boards/1",
        status=409,
    )

    assert refused["detail"] == (
        "Propose a change writes only to the team's own Jira projects. Pick one of them."
    )
