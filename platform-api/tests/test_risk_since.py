"""What each risk was in the last approved version (ADR 0074, section 2)."""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from platform_api.builder.deploy_compared import ApprovedVersion, Since
from platform_api.builder.deploy_decision import RISK, TWO_DECIDE, deploy_card
from platform_api.builder.deploys import APPROVED_JIRA, Deploy, Described, SystemPlace
from platform_api.builder.drafted_views import DeployNeedsView
from platform_api.builder.drafted_workflows import RISK_WORDS
from platform_api.builder.explain import ExplainFlag, ExplainTouch
from platform_api.builder.models import RiskReasonView
from platform_api.builder.risk_since import (
    KeySaves,
    New,
    NotKnown,
    RiskSince,
    SystemsThen,
    Was,
    comparison,
    read_version,
    risk_since,
)
from platform_api.contracts.decision_card_stories import DEPLOYS, since_approved_page
from platform_api.orchestration import (
    ConnectionSaved,
    Reason,
    RenewalUnsure,
    Risk,
    Save,
    SaveNotRead,
)
from platform_api.shared import UserId
from tests.support import FIXTURES
from tests.test_decision_card import lines

PRESSED = datetime(2026, 11, 3, 2, tzinfo=UTC)
LATER = PRESSED + timedelta(days=3)
REMOVE = "Remove from GitLab"
HTTP = "n8n-nodes-base.httpRequest"
DELETES = Reason("delete", REMOVE)


def block(name: str, kind: str, **more: Any) -> dict[str, Any]:
    plain = {"typeVersion": 4.2, "position": [0, 0], "parameters": {}}
    return {"id": name, "name": name, "type": kind, **plain, **more}


def to(*names: str, kind: str = "main") -> dict[str, Any]:
    return {kind: [[{"node": name, "type": kind, "index": 0} for name in names]]}


def workflow() -> dict[str, Any]:
    """Reads the leavers from Jira, keeps some and removes them from GitLab."""
    key = {"gitlabApi": {"id": "wab-s-1", "name": "GitLab"}}
    url = {"method": "DELETE", "url": f"{GITLAB}/members"}
    return {
        "nodes": [
            block("Read the leavers", "n8n-nodes-base.jira"),
            block("Only leavers", "n8n-nodes-base.filter", parameters={"conditions": {"a": 1}}),
            block(REMOVE, HTTP, parameters=url, credentials=key),
            block("Say so", "n8n-nodes-base.noOp"),
        ],
        "connections": {
            "Read the leavers": to("Only leavers"),
            "Only leavers": to(REMOVE),
            REMOVE: to("Say so"),
        },
        "settings": {},
    }


GITLAB = "https://gitlab.codesparks.example"
THERE = Described(
    (
        SystemPlace("GitLab", GITLAB, "gitlab-admin"),
        SystemPlace("Jira", "https://acme.example", "ops"),
    ),
    (),
)


def touch(name: str, system: str) -> ExplainTouch:
    return ExplainTouch.model_validate(
        {
            "action": "reads",
            "system": system,
            "place": None,
            "block": name,
            "phrase": [],
            "key": None,
            "not_connected": False,
        }
    )


TOUCHES = [touch("Read the leavers", "Jira"), touch(REMOVE, "GitLab")]
QUIET = KeySaves((), ())


def deployed(described: Described | None = THERE, risk: Risk | None = None) -> Deploy:
    return Deploy(
        deploy_id="dep_4",
        use_case_id="uc_1",
        subject_id=None,
        revision=None,
        digest=None,
        state="on",
        pressed_by=UserId("alice"),
        pressed_at=PRESSED,
        approval="asked",
        approval_id=None,
        approved_by=UserId("bob"),
        approval_off_by=None,
        approval_off_at=None,
        version=4,
        n8n_workflow_id=None,
        n8n_version_id=None,
        settings=None,
        run_digest=None,
        described=described,
        test_run_id=None,
        words=None,
        gave_up=False,
        held_for_a_press=False,
        risk=risk or Risk("high", (DELETES,)),
    )


def since(
    edit: Callable[[dict[str, Any]], None] = lambda _: None,
    *,
    old: Callable[[dict[str, Any]], None] = lambda _: None,
    now: Described | None = THERE,
    before: Deploy | None = None,
    keys: KeySaves | None = QUIET,
    reasons: tuple[Reason, ...] = (DELETES,),
    flags: tuple[list[ExplainFlag], list[ExplainFlag]] = ([], []),
    touches: list[ExplainTouch] = TOUCHES,
) -> RiskSince:
    was, changed = workflow(), workflow()
    old(was)
    edit(changed)
    before = before or deployed()
    compared = comparison(
        read_version(was, touches, before.described),
        read_version(changed, touches, now),
        SystemsThen(before.described, now, keys),
        before,
    )
    return risk_since(compared, was, flags[0], reasons, flags[1])


def said(risk: RiskSince, reasons: tuple[Reason, ...] = (DELETES,)) -> list[str]:
    facts, asked = DEPLOYS["change.waiting"]
    needs = DeployNeedsView(
        approvers=2,
        choice="always_ask",
        level="high",
        reasons=[
            RiskReasonView(about=r.about, because=r.because, words=RISK_WORDS[r.because])
            for r in reasons
        ],
    )
    page = facts.model_copy(
        update={"needs": needs, "report": facts.report.model_copy(update={"flags": []})}
    )
    starts = Since(ApprovedVersion(4, ("Bob",), PRESSED), (), 4, 0, (), risk=risk)
    return lines(deploy_card(page, replace(asked, since=starts)), "risk")


def moved(**place: Any) -> Described:
    first, *rest = THERE.systems
    return replace(THERE, systems=(replace(first, **place), *rest))


def node(document: dict[str, Any], name: str) -> dict[str, Any]:
    return next(n for n in document["nodes"] if n["name"] == name)


def filter_lets_all(document: dict[str, Any]) -> None:
    node(document, "Only leavers")["parameters"] = {"conditions": {}}


def filter_wired_past(document: dict[str, Any]) -> None:
    document["connections"]["Read the leavers"] = to("Only leavers", REMOVE)


def filter_gone(document: dict[str, Any]) -> None:
    document["nodes"] = [n for n in document["nodes"] if n["name"] != "Only leavers"]
    document["connections"] = {"Read the leavers": to(REMOVE), REMOVE: to("Say so")}


def another_key(document: dict[str, Any]) -> None:
    node(document, REMOVE)["credentials"]["gitlabApi"]["id"] = "wab-s-2"


def other_page(document: dict[str, Any]) -> None:
    node(document, REMOVE)["parameters"]["url"] = f"{GITLAB}/projects"


def renamed_after(document: dict[str, Any]) -> None:
    node(document, "Say so")["name"] = "Tell them"
    document["connections"][REMOVE] = to("Tell them")


def renewed(*parts: Any, system: str = "GitLab", **more: Any) -> Save:
    return ConnectionSaved(system, parts, "Alice", LATER, **more)


TOO = f"“{REMOVE}” deletes something. It was in version 4 too"


def test_a_risk_with_everything_around_it_the_same_was_there_too():
    assert said(since()) == ["High risk.", f"{TOO}."]
    assert said(since(renamed_after))[1] == f"{TOO}.", "a step after it leads nowhere near it"


@pytest.mark.parametrize(
    ("how", "words"),
    [
        (dict(now=moved(address="https://other.example")), "GitLab’s address"),
        (dict(now=moved(account="root")), "GitLab’s account"),
        (dict(keys=KeySaves([renewed("key")], ())), "GitLab’s key"),
        (dict(keys=KeySaves([renewed("key", in_settings=True)], ())), "GitLab’s key"),
        (dict(edit=another_key), "GitLab’s key"),
        (dict(edit=filter_lets_all), "a step before it"),
        (dict(edit=filter_wired_past), "a step before it"),
        (dict(edit=filter_gone), "a step before it"),
        (dict(edit=other_page), "the step itself"),
        (
            dict(edit=filter_lets_all, now=moved(address="https://other.example")),
            "GitLab’s address and a step before it",
        ),
        (
            dict(
                edit=filter_lets_all,
                now=moved(address="https://other.example", account="root"),
                keys=KeySaves([renewed("address", "account", "key")], ()),
            ),
            "GitLab’s address, GitLab’s account, GitLab’s key and a step before it",
        ),
    ],
)
def test_safety_an_old_risk_names_each_thing_that_changed_around_it(how: Any, words: str):
    assert said(since(**how)) == ["High risk.", f"{TOO}, but {words} changed."]


def test_safety_a_system_a_step_before_it_reads_counts_too():
    _, jira = THERE.systems
    elsewhere = replace(THERE, systems=(THERE.systems[0], replace(jira, address="https://b.test")))
    assert said(since(now=elsewhere))[1] == f"{TOO}, but Jira’s address changed."


def no_system_s_key(document: dict[str, Any]) -> None:
    node(document, REMOVE)["credentials"] = {"httpHeaderAuth": {"id": "wab-s-1", "name": "GitLab"}}


@pytest.mark.parametrize(
    ("how", "words"),
    [
        (dict(now=moved(account=None)), "GitLab’s account is"),
        (dict(before=deployed(moved(address=None))), "GitLab’s address is"),
        (dict(keys=KeySaves((), {"GitLab"})), "GitLab’s key is"),
        (dict(keys=KeySaves([RenewalUnsure("GitLab", None, LATER)], ())), "GitLab’s key is"),
        (
            dict(keys=KeySaves([SaveNotRead(None, None, LATER)], ())),
            "GitLab’s key and Jira’s key are",
        ),
        (dict(keys=None), "GitLab’s key and Jira’s key are"),
        (dict(touches=TOUCHES[:1], old=no_system_s_key, edit=no_system_s_key), "its key is"),
        (
            dict(touches=TOUCHES[:1], before=deployed(replace(THERE, systems=THERE.systems[1:]))),
            "GitLab’s address and GitLab’s account are",
        ),
    ],
)
def test_safety_what_the_records_miss_never_reads_as_unchanged(how: Any, words: str):
    assert said(since(**how))[1] == f"{TOO}. We can’t tell if {words} the same."


def test_safety_a_step_the_report_names_no_system_for_is_compared_by_its_key_s_system():
    only_jira = TOUCHES[:1]
    assert said(since(touches=only_jira))[1] == f"{TOO}."
    now = moved(account="somebody-else")
    assert said(since(touches=only_jira, now=now))[1] == f"{TOO}, but GitLab’s account changed."


def test_safety_an_old_record_that_names_no_place_says_so_of_each_system():
    said_of = said(since(before=deployed(None)))[1]
    for part in ("GitLab’s address", "GitLab’s account", "Jira’s address", "Jira’s account"):
        assert part in said_of
    assert "We can’t tell if " in said_of


def test_a_risk_the_old_version_did_not_have_is_new_and_comes_first():
    other = Reason("delete", "Remove from Jira")

    def add(document: dict[str, Any]) -> None:
        document["nodes"].append(
            block("Remove from Jira", HTTP, parameters={"method": "DELETE", "url": GITLAB})
        )

    reasons = (DELETES, other)
    risk = since(add, reasons=reasons)
    assert risk.reasons[1] == New()
    assert said(risk, reasons) == [
        "High risk.",
        "New: “Remove from Jira” deletes something.",
        f"{TOO}.",
    ]


def test_safety_a_step_that_did_not_delete_before_is_a_new_risk():
    def reads(document: dict[str, Any]) -> None:
        node(document, REMOVE)["parameters"]["method"] = "GET"

    assert since(old=reads).reasons == (New(),)


def test_a_tool_of_an_agent_before_it_is_a_step_before_it():
    def agent(words: str) -> Callable[[dict[str, Any]], None]:
        def how(document: dict[str, Any]) -> None:
            node(document, "Only leavers")["type"] = "@n8n/n8n-nodes-langchain.agent"
            tool = "@n8n/n8n-nodes-langchain.toolCode"
            document["nodes"].append(block("Look up", tool, parameters={"description": words}))
            document["connections"]["Look up"] = to("Only leavers", kind="ai_tool")

        return how

    assert said(since(agent("a"), old=agent("a")))[1] == f"{TOO}."
    assert said(since(agent("b"), old=agent("a")))[1] == f"{TOO}, but a step before it changed."


def test_the_old_versions_level_by_todays_rules():
    assert not since().counts_higher
    once = said(since(before=deployed(risk=Risk("normal"))))
    assert once[1] == (
        "The risk rules changed since version 4 was approved. It counts as high risk now."
    )
    unkept = since(before=replace(deployed(), risk=None))
    assert said(unkept)[1] == (
        "Version 4’s risk level wasn’t recorded. By today’s rules it is high risk."
    )


def test_a_reason_about_no_step_is_read_from_the_old_record():
    party = Reason("connected_by_a_party", "GitLab")
    had = deployed(risk=Risk("normal", (party,)))
    had_not = deployed(risk=Risk("normal"))
    assert since(before=had_not, reasons=(party,)).reasons == (New(),)
    assert since(before=deployed(), reasons=(party,)).reasons == (NotKnown(),)
    elsewhere = moved(address="https://other.example")
    assert said(since(before=had, reasons=(party,), now=elsewhere), (party,))[-1].endswith(
        "It was in version 4 too, but GitLab’s address changed."
    )


GITHUB = Described((*THERE.systems, SystemPlace("GitHub", "https://api.github.com", None)), ())
READS_GITHUB = [*TOUCHES, touch("Only leavers", "GitHub")]


def after_github(keys: KeySaves) -> str:
    read = since(before=deployed(GITHUB), now=GITHUB, touches=READS_GITHUB, keys=keys)
    return said(read)[1]


def test_a_system_read_with_no_key_has_no_account_to_doubt():
    no_key = KeySaves((), (), {"GitHub"})
    assert after_github(no_key) == f"{TOO}."
    assert SystemsThen(GITHUB, GITHUB, no_key).of("GitHub") == ([], [])


@pytest.mark.parametrize(
    "keys",
    [
        KeySaves((), ()),
        KeySaves([renewed("removed", system="GitHub")], (), {"GitHub"}),
        KeySaves([renewed("removed", system="GitHub")], (), {"GitHub"}).until(PRESSED),
    ],
    ids=["its key names no account", "its key went since", "its key went after the answer"],
)
def test_safety_a_missing_account_stays_a_doubt_once_there_was_a_key(keys: KeySaves):
    assert "We can’t tell if GitHub’s account is the same." in after_github(keys)


def test_safety_gitlab_with_no_account_in_both_records_stays_a_doubt():
    nobody = moved(account=None)
    risk = since(before=deployed(nobody), now=nobody, keys=KeySaves((), (), {"GitHub"}))
    assert said(risk)[1] == f"{TOO}. We can’t tell if GitLab’s account is the same."


@pytest.mark.parametrize(
    ("settings", "words"),
    [
        ({"executionOrder": "v1"}, "the order its blocks run in"),
        ({"errorWorkflow": "other"}, "the error workflow"),
        (
            {"errorWorkflow": "other", "executionOrder": "v1"},
            "the error workflow and the order its blocks run in",
        ),
    ],
)
def test_safety_a_setting_of_the_workflow_that_changed_is_named_at_an_old_risk(
    settings: dict[str, str], words: str
):
    def change(document: dict[str, Any]) -> None:
        document["settings"] = settings

    assert said(since(change))[1] == f"{TOO}, but {words} changed."
    whole = note("goes_on_past_a_failure", None)
    kept = since(change, flags=([whole], [whole])).notes[0]
    assert isinstance(kept, Was) and kept.settings


def test_the_story_after_an_approval_names_one_version_in_use():
    page = since_approved_page()
    assert page.compared is not None and page.change is not None
    in_use = page.compared.in_use
    differs = f"{len(page.compared.changes)} differences from version {in_use} are on the page."
    assert page.change.base_version == in_use
    assert any(said.endswith(differs) for said in lines(page.card, "changed"))


def note(rule: str, name: str | None) -> ExplainFlag:
    return ExplainFlag.model_validate(
        {
            "rule": rule,
            "block": name,
            "what": "It goes on.",
            "why": "So.",
            "clears": "note",
            "takes": "",
        }
    )


def test_a_note_is_new_or_was_there_like_a_reason():
    facts, _ = DEPLOYS["draft.waiting"]
    rules = [f.rule for f in facts.report.flags] or ["goes_on_past_a_failure"]
    flag, whole = note(rules[0], REMOVE), note(rules[0], None)
    new, there = since(flags=([], [flag])), since(filter_lets_all, flags=([flag], [flag, whole]))
    assert new.notes == (New(),)
    assert there.notes[1] == New()
    assert getattr(there.notes[0], "step_before", None) is True
    kept = since(filter_lets_all, flags=([whole], [whole])).notes[0]
    assert getattr(kept, "workflow", None) is True


def test_a_key_saved_after_the_answer_is_no_part_of_what_was_read():
    keys = KeySaves([renewed("key")], ())
    assert keys.until(LATER - timedelta(days=1)).of("GitLab") == "same"
    assert keys.until(LATER).of("GitLab") == "changed"
    assert keys.until(None).of("GitLab") == "changed"


@pytest.mark.parametrize("story", [s for s in DEPLOYS if not s.startswith("run.")])
def test_safety_the_level_and_who_decides_stay_as_they_were_in_every_story(story: str):
    facts, asked = DEPLOYS[story]
    plain = deploy_card(facts, replace(asked, since=None))
    reasons = () if facts.needs is None else facts.needs.reasons
    notes = [flag for flag in facts.report.flags if flag.clears == "note"]
    risk = RiskSince("normal", "high", (New(),) * len(reasons), (New(),) * len(notes))
    starts = Since(ApprovedVersion(4, ("Bob",), PRESSED), (), 4, 0, (), risk=risk)
    for card in (
        deploy_card(facts, asked),
        deploy_card(facts, replace(asked, since=starts)),
        deploy_card(facts, replace(asked, since=replace(starts, risk=None))),
    ):
        assert lines(card, "risk")[0] == lines(plain, "risk")[0]
        for about in ("who_decides", "asked_by", "happens", "records", "until"):
            assert lines(card, about) == lines(plain, about)
        for was in lines(plain, "risk"):
            assert any(was in now for now in lines(card, "risk")), f"{was} is still said"


@pytest.mark.parametrize(
    "path", sorted((FIXTURES / "builder").glob("deploy-approval.*.json")), ids=lambda p: p.stem
)
def test_safety_every_fixture_says_the_level_and_the_approvers_of_its_request(path: Any):
    page = json.loads(path.read_text())
    if page["needs"] is None:
        pytest.skip("a request with no deploy record")
    card = {row["about"]: row["lines"] for row in page["card"]["rows"]}
    first = {about: "".join(piece["text"] for piece in said[0]) for about, said in card.items()}
    level = page["needs"]["level"]
    assert level is None or first["risk"] == RISK[level]
    assert (first["who_decides"] == TWO_DECIDE) == (page["approval"]["approvers"] == 2)


def test_comparing_changes_neither_version():
    one = workflow()
    kept = deepcopy(one)
    read_version(one, TOUCHES, THERE)
    assert one == kept


def test_jiras_two_accounts_read_as_one_system():
    both = Was(
        (("Jira", "key"), (APPROVED_JIRA, "address")), ((APPROVED_JIRA, "key"), ("Jira", "account"))
    )
    assert said(replace(since(), reasons=(both,)))[1] == (
        f"{TOO}, but Jira’s key and Jira’s address changed. We can’t tell if Jira’s account is"
        " the same."
    )
