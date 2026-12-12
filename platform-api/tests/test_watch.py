import json
from dataclasses import replace
from datetime import timedelta

import pytest

from platform_api.builder import TEMPLATES
from platform_api.orchestration.agents import (
    Finding,
    ProposedIntentIn,
    TaskError,
    TaskOutput,
    TaskRequest,
    Vulnerability,
    WatchlistInputs,
)
from platform_api.orchestration.spec import SoftwareSource, WatchedSoftware, WatchlistTask
from platform_api.orchestration.watch import (
    ATTENTION_ORDER,
    Checked,
    CouldNotCheck,
    CouldNotRead,
    FromFirstCheck,
    FromTicketDone,
    Given,
    OpenTicket,
    PendingTicket,
    ReadNewest,
    Reviewed,
    SoftwareFacts,
    Standing,
    Status,
    TicketToPropose,
    Unusable,
    all_could_not_read,
    is_urgent,
    newer,
    review,
    standing,
    status_of,
)
from platform_api.shared import ApprovalId, ProposalId, RunId, SoftwareId
from tests.support import (
    FASTAPI,
    FIXTURES,
    LANGGRAPH,
    NOW,
    POSTGRES,
    REDIS,
    WATCHLIST_TASK,
    watched,
)

RUN = RunId("run_1")
LATER = NOW + timedelta(minutes=5)
GIVEN = Given("1.2.14", NOW)
NEWEST = Checked(RUN, LATER, "1.2.16")
SAME = Checked(RUN, LATER, "1.2.14")
PENDING = PendingTicket(ProposalId("prp_1"), 0, "1.2.16", ApprovalId("apr_1"))
OPEN = OpenTicket("MOCK-7", "1.2.16")
NOTHING = SoftwareFacts(None, None, None, None)

TASK = WATCHLIST_TASK


@pytest.mark.parametrize(
    ("candidate", "than", "expected"),
    [
        ("1.2.16", "1.2.14", True),
        ("1.2.14", "1.2.16", False),
        ("1.2.14", "1.2.14", False),
        ("1.10.0", "1.9.9", True),
        ("2.0.0", "1.99.99", True),
        ("8.2.1", "8.2", True),
        ("v2", "v1", True),
        ("v1", "v1", False),
        ("v2.14.2", "2.0.0", True),
        ("v2.14.2", "v2.0.0", True),
        ("V2.14.2", "v2.14.1", True),
        ("v2.14.2", "2.14.2", False),
        ("2.14.2", "v2.14.2", False),
        ("v2.0.0", "v2.14.2", False),
    ],
)
def test_newer_compares_version_numbers_part_by_part(candidate: str, than: str, expected: bool):
    assert newer(candidate, than) is expected


@pytest.mark.parametrize(
    ("facts", "status"),
    [
        (NOTHING, "not_checked"),
        (replace(NOTHING, our_version=GIVEN), "not_checked"),
        (SoftwareFacts(GIVEN, NEWEST, None, None), "behind"),
        (SoftwareFacts(GIVEN, SAME, None, None), "up_to_date"),
        (SoftwareFacts(GIVEN, Checked(RUN, LATER, "v1.2.14"), None, None), "up_to_date"),
        (SoftwareFacts(FromFirstCheck("1.2.16", LATER), NEWEST, None, None), "up_to_date"),
        (
            SoftwareFacts(FromTicketDone("1.2.16", LATER, "MOCK-7"), NEWEST, None, None),
            "up_to_date",
        ),
        (SoftwareFacts(None, NEWEST, None, None), "up_to_date"),
        (SoftwareFacts(GIVEN, NEWEST, PENDING, None), "awaiting_approval"),
        (
            SoftwareFacts(GIVEN, NEWEST, replace(PENDING, approval_id=None), None),
            "awaiting_approval",
        ),
        (SoftwareFacts(GIVEN, NEWEST, None, OPEN), "ticket_open"),
        (SoftwareFacts(GIVEN, NEWEST, PENDING, OPEN), "awaiting_approval"),
        (
            SoftwareFacts(
                GIVEN,
                CouldNotCheck(
                    RUN, LATER, "GitHub couldn’t find that repository, or its key can’t see it"
                ),
                None,
                None,
            ),
            "cant_check",
        ),
        (SoftwareFacts(GIVEN, CouldNotCheck(RUN, LATER, "no answer"), PENDING, OPEN), "cant_check"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_the_status_rules_apply_in_order(facts: SoftwareFacts, status: Status):
    assert status_of(facts) == status


def test_every_status_has_a_place_in_the_attention_order():
    assert set(ATTENTION_ORDER) == set(Status.__value__.__args__)
    assert ATTENTION_ORDER[0] == "cant_check" and ATTENTION_ORDER[-1] == "up_to_date"


def test_a_learned_version_outranks_the_one_the_operator_typed():
    learned = FromTicketDone("1.2.16", LATER, "MOCK-7")
    assert standing(GIVEN, learned, NEWEST, None, None) == Standing(
        SoftwareFacts(learned, NEWEST, None, None), "up_to_date"
    )
    assert standing(GIVEN, None, NEWEST, None, None).facts.our_version == GIVEN
    assert standing(None, None, None, None, None) == Standing(NOTHING, "not_checked")


def finding(
    software_id: SoftwareId,
    state: str,
    newest: str | None,
    detail: str = "",
    bad: str | None = None,
) -> Finding:
    new_versions = [newest] if state == "behind" and newest else []
    return Finding.model_validate(
        {
            "software_id": software_id,
            "state": state,
            "newest": newest,
            "new_versions": new_versions + ([bad] if bad else []),
            "detail": detail,
        }
    )


def ticket(
    subject: str | None,
    name: str = "LangGraph",
    ours: str = "1.2.14",
    newest: str = "1.2.16",
    title: str | None = None,
) -> ProposedIntentIn:
    return ProposedIntentIn(
        kind="create_ticket",
        fields={"title": title or f"Upgrade {name} from {ours} to {newest}", "body": "..."},
        reason=f"{name} {newest} is out, and we run {ours}",
        subject=subject,
    )


FINDINGS = [
    finding(LANGGRAPH, "behind", "1.2.16"),
    finding(REDIS, "starting_point", "8.2.1"),
    finding(
        FASTAPI,
        "cant_check",
        None,
        "GitHub couldn’t find that repository, or its key can’t see it.",
    ),
    finding(POSTGRES, "up_to_date", "17.2.0"),
]


def test_a_sound_answer_is_kept_as_what_was_learned_and_which_tickets_to_make():
    assert review(TASK, FINDINGS, [ticket(LANGGRAPH)]) == Reviewed(
        (
            ReadNewest(LANGGRAPH, "1.2.16", False),
            ReadNewest(REDIS, "8.2.1", True),
            CouldNotRead(FASTAPI, "GitHub couldn’t find that repository, or its key can’t see it."),
            ReadNewest(POSTGRES, "17.2.0", False),
        ),
        (TicketToPropose(0, LANGGRAPH, "1.2.16"),),
    )


def test_tickets_may_be_absent_but_every_software_needs_its_finding():
    assert review(TASK, FINDINGS, []) == Reviewed(
        (
            ReadNewest(LANGGRAPH, "1.2.16", False),
            ReadNewest(REDIS, "8.2.1", True),
            CouldNotRead(FASTAPI, "GitHub couldn’t find that repository, or its key can’t see it."),
            ReadNewest(POSTGRES, "17.2.0", False),
        ),
        (),
    )
    missing = review(TASK, FINDINGS[:3], [])
    assert missing == Unusable("The agents did not report on PostgreSQL")
    assert review(TASK, [], []) == Unusable("The agents did not report on LangGraph")


def addressed(base: Finding, full_name: str | None = None, not_found: bool = False) -> Finding:
    return base.model_copy(update={"full_name": full_name, "not_found": not_found})


def test_the_name_github_answered_and_a_not_found_are_kept_with_what_was_learned():
    findings = [
        addressed(FINDINGS[0], "langchain-ai/langgraph"),
        addressed(FINDINGS[1], "Redis/redis"),
        addressed(FINDINGS[2], None, not_found=True),
        FINDINGS[3],
    ]
    reviewed = review(TASK, findings, [ticket(LANGGRAPH)])
    assert isinstance(reviewed, Reviewed)
    assert reviewed.learned == (
        ReadNewest(LANGGRAPH, "1.2.16", False, "langchain-ai/langgraph"),
        ReadNewest(REDIS, "8.2.1", True, "Redis/redis"),
        CouldNotRead(
            FASTAPI, "GitHub couldn’t find that repository, or its key can’t see it.", None, True
        ),
        ReadNewest(POSTGRES, "17.2.0", False, None),
    )


def test_a_finding_that_says_github_found_the_repository_and_did_not_is_unusable():
    findings = [FINDINGS[0], FINDINGS[1], addressed(FINDINGS[2], "a/b", True), FINDINGS[3]]
    result = review(TASK, findings, [ticket(LANGGRAPH)])
    assert isinstance(result, Unusable)
    assert "FastAPI" in result.detail


def test_a_name_that_is_not_an_owner_and_a_repository_is_refused_when_the_answer_is_read():
    with pytest.raises(ValueError, match="full_name"):
        Finding.model_validate({**FINDINGS[0].model_dump(), "full_name": "../../etc"})


def test_a_failed_check_keeps_each_findings_address_beside_its_reason():
    error = TaskError(type="UpstreamRejected", message="None could be checked", retryable=False)
    findings = [
        addressed(
            finding(
                LANGGRAPH,
                "cant_check",
                None,
                "GitHub couldn’t find that repository, or its key can’t see it.",
            ),
            None,
            True,
        ),
        addressed(finding(REDIS, "cant_check", None, "No plain version."), "redis/redis"),
    ]
    reviewed = all_could_not_read(TASK, error, findings)
    assert reviewed is not None
    by_id = {entry.software_id: entry for entry in reviewed.learned}
    assert by_id[LANGGRAPH] == CouldNotRead(
        LANGGRAPH, "GitHub couldn’t find that repository, or its key can’t see it.", None, True
    )
    assert by_id[REDIS] == CouldNotRead(REDIS, "No plain version.", "redis/redis", False)
    assert by_id[FASTAPI] == CouldNotRead(FASTAPI, "None could be checked.", None, False)


PYDANTIC = SoftwareId("sw_01JC2A3B4C5D6E7F8G9H0J1K2Q")
V_TAGS = replace(
    TASK,
    tag_pattern=TEMPLATES["software_watchlist"].tag_pattern,
    software=(watched(PYDANTIC, "Pydantic", "pydantic/pydantic", "2.0.0"),),
)


def test_the_watchlist_keeps_release_tags_that_start_with_v_as_the_source_wrote_them():
    behind = Finding.model_validate(
        {
            "software_id": PYDANTIC,
            "state": "behind",
            "newest": "v2.14.2",
            "new_versions": ["v2.14.2", "v2.14.1"],
            "detail": "2 releases newer than 2.0.0.",
        }
    )
    upgrade = ticket(PYDANTIC, "Pydantic", "2.0.0", "v2.14.2")
    assert review(V_TAGS, [behind], [upgrade]) == Reviewed(
        (ReadNewest(PYDANTIC, "v2.14.2", False),), (TicketToPropose(0, PYDANTIC, "v2.14.2"),)
    )
    for bad in ("vv2.14.2", "v2.14.0b2", "v2.14"):
        wrong = behind.model_copy(update={"newest": bad, "new_versions": [bad]})
        result = review(V_TAGS, [wrong], [])
        assert isinstance(result, Unusable) and "not a tag" in result.detail, bad


HELD = replace(
    TASK,
    software=(
        watched(LANGGRAPH, "LangGraph", "langchain-ai/langgraph", "1.2.14", open_ticket="MOCK-3"),
        watched(REDIS, "Redis", "redis/redis", "8.2.0", awaiting_approval=True),
    ),
)

HELD_FINDINGS = [finding(LANGGRAPH, "behind", "1.2.16"), finding(REDIS, "behind", "8.2.1")]
OLDER = [finding(LANGGRAPH, "behind", "1.2.13"), *FINDINGS[1:]]


FIRST_CHECK = replace(
    TASK,
    software=(
        watched(LANGGRAPH, "LangGraph", "langchain-ai/langgraph", "1.2.14"),
        *TASK.software[1:],
    ),
)
FIRST_CHECK = replace(
    FIRST_CHECK,
    software=(replace(FIRST_CHECK.software[0], from_first_check=True), *FIRST_CHECK.software[1:]),
)


def test_a_baseline_from_the_first_check_is_titled_without_calling_it_our_version():
    right = ticket(LANGGRAPH, title="Upgrade LangGraph to 1.2.16")
    assert isinstance(review(FIRST_CHECK, FINDINGS, [right]), Reviewed)
    old_words = review(FIRST_CHECK, FINDINGS, [ticket(LANGGRAPH)])
    assert isinstance(old_words, Unusable)
    assert "differently from “Upgrade LangGraph to 1.2.16”" in old_words.detail


def urgent_pair() -> tuple[WatchlistTask, TaskOutput]:
    """The Version checker's own answer for Log4j 2.14.1 with Log4Shell, from contracts/.
    agent-runtime's test_watchlist_sources.py checks it is what the check really answers."""
    agent = FIXTURES / "agent"
    request = TaskRequest.model_validate(
        json.loads((agent / "watchlist-urgent-request.json").read_text(encoding="utf-8"))
    )
    output = TaskOutput.model_validate(
        json.loads((agent / "watchlist-urgent-output.json").read_text(encoding="utf-8"))
    )
    assert isinstance(request.inputs, WatchlistInputs)
    task = WatchlistTask(
        tag_pattern=request.inputs.tag_pattern,
        software=tuple(
            WatchedSoftware(
                id=SoftwareId(s.id),
                name=s.name,
                source=SoftwareSource(s.source.ref, s.source.kind),
                our_version=s.our_version,
                open_ticket=s.open_ticket,
                awaiting_approval=s.awaiting_approval,
                from_first_check=s.from_first_check,
            )
            for s in request.inputs.software
        ),
    )
    return task, output


def test_the_runtime_s_urgent_ticket_for_a_critical_flaw_is_kept():
    task, output = urgent_pair()
    assert output.proposed[0].fields["title"].startswith("Urgent: ")
    reviewed = review(task, output.findings, output.proposed)
    assert isinstance(reviewed, Reviewed)
    assert reviewed.tickets == (TicketToPropose(0, task.software[0].id, "2.24.3"),)


def test_an_urgent_title_without_a_critical_flaw_is_refused():
    task, output = urgent_pair()
    calm = output.findings[0].model_copy(
        update={"vulnerabilities": [], "vulnerability_check": "checked"}
    )
    refused = review(task, [calm], output.proposed)
    assert isinstance(refused, Unusable)
    assert "differently from “Upgrade Log4j from 2.14.1 to 2.24.3”" in refused.detail


def test_a_critical_flaw_needs_the_urgent_title():
    task, output = urgent_pair()
    plain = output.proposed[0].fields["title"].removeprefix("Urgent: ")
    calm = output.proposed[0].model_copy(
        update={"fields": {**output.proposed[0].fields, "title": plain}}
    )
    refused = review(task, output.findings, [calm])
    assert isinstance(refused, Unusable)
    assert "differently from “Urgent: Upgrade Log4j from 2.14.1 to 2.24.3”" in refused.detail


@pytest.mark.parametrize(
    ("our", "newest"), [("33.2.0-jre", "33.3.1-jre"), ("4.1.114.Final", "4.1.115.Final")]
)
def test_a_package_s_final_qualifier_is_kept_where_a_github_tag_would_be_refused(
    our: str, newest: str
):
    task, output = urgent_pair()
    package = replace(task.software[0], name="Guava", our_version=our)
    task = replace(task, software=(package,))
    found = output.findings[0].model_copy(
        update={"newest": newest, "new_versions": [newest], "vulnerabilities": []}
    )
    title = f"Upgrade Guava from {our} to {newest}"
    proposed = output.proposed[0].model_copy(update={"fields": {"title": title, "body": "..."}})
    reviewed = review(task, [found], [proposed])
    assert isinstance(reviewed, Reviewed), reviewed
    assert reviewed.tickets == (TicketToPropose(0, package.id, newest),)
    on_github = replace(package, source=SoftwareSource(package.source.ref, "github"))
    refused = review(replace(task, software=(on_github,)), [found], [proposed])
    assert isinstance(refused, Unusable) and "not a tag" in refused.detail


@pytest.mark.parametrize(
    ("severity", "score", "check", "urgent"),
    [
        ("critical", None, "checked", True),
        ("high", 9.0, "checked", True),
        ("high", 8.9, "checked", False),
        ("unknown", None, "checked", False),
        ("critical", 10.0, "could_not_check", False),
    ],
)
def test_urgent_follows_the_version_checker_s_rule(
    severity: str, score: float | None, check: str, urgent: bool
):
    flaw = Vulnerability.model_validate(
        {"id": "CVE-1", "severity": severity, "score": score, "reported_by": ["OSV"], "url": "u"}
    )
    found = finding(LANGGRAPH, "behind", "1.2.16").model_copy(
        update={"vulnerability_check": check, "vulnerabilities": [flaw]}
    )
    assert is_urgent(found) is urgent


@pytest.mark.parametrize(
    ("task", "findings", "proposed", "words"),
    [
        (TASK, [finding(SoftwareId("sw_ghost"), "behind", "1.0.0")], [], "not on the list"),
        (TASK, [FINDINGS[0], FINDINGS[0]], [], "twice on LangGraph"),
        (TASK, [finding(LANGGRAPH, "behind", None)], [], "no newest version for LangGraph"),
        (TASK, FINDINGS, [ticket(None)], "without naming its software"),
        (TASK, FINDINGS, [ticket("sw_ghost", "Ghost")], "sw_ghost, which is not on the list"),
        (TASK, FINDINGS, [ticket(LANGGRAPH), ticket(LANGGRAPH)], "two tickets for LangGraph"),
        (TASK, FINDINGS, [ticket(FASTAPI, "FastAPI")], "FastAPI without reading its newest"),
        (TASK, FINDINGS, [ticket(POSTGRES, "PostgreSQL", "17.2.0", "17.2.0")], "found it up_to"),
        (TASK, FINDINGS, [ticket(REDIS, "Redis", "8.2.0", "8.2.1")], "found it starting_point"),
        (TASK, OLDER, [ticket(LANGGRAPH, newest="1.2.13")], "1.2.13 is not newer than our"),
        (TASK, FINDINGS, [ticket(LANGGRAPH, newest="1.2.17")], "differently from “Upgrade"),
        (TASK, FINDINGS, [ticket(LANGGRAPH, ours="1.2.15")], "titled the ticket for LangGraph"),
        (TASK, FINDINGS, [ticket(LANGGRAPH, title="Upgrade LangGraph")], "titled the ticket"),
        (TASK, [finding(LANGGRAPH, "behind", "1.2.16\n"), *FINDINGS[1:]], [], "not a tag"),
        (TASK, [finding(LANGGRAPH, "behind", "١.2.16"), *FINDINGS[1:]], [], "not a tag"),
        (TASK, FINDINGS[1:], [ticket(LANGGRAPH)], "did not report on LangGraph"),
        (TASK, [finding(LANGGRAPH, "starting_point", "1.2.16"), *FINDINGS[1:]], [], "as our"),
        (TASK, [FINDINGS[0], finding(REDIS, "behind", "8.2.1"), *FINDINGS[2:]], [], "starting"),
        (TASK, [finding(LANGGRAPH, "behind", "v1.2.16"), *FINDINGS[1:]], [], "not a tag"),
        (TASK, [finding(LANGGRAPH, "behind", "1.2.16; rm -rf"), *FINDINGS[1:]], [], "not a tag"),
        (TASK, [*FINDINGS[:3], finding(POSTGRES, "up_to_date", "17")], [], "not a tag"),
        (TASK, [*FINDINGS[:3], finding(POSTGRES, "up_to_date", "17.2.0", bad="x")], [], "not a"),
        (TASK, [*FINDINGS[:2], finding(FASTAPI, "cant_check", None, bad="1.0")], [], "not a tag"),
        (HELD, HELD_FINDINGS, [ticket(LANGGRAPH)], "LangGraph, which has one already"),
        (HELD, HELD_FINDINGS, [ticket(REDIS, "Redis")], "Redis, which has one already"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_an_answer_that_does_not_fit_the_list_is_unusable(
    task: WatchlistTask, findings: list[Finding], proposed: list[ProposedIntentIn], words: str
):
    result = review(task, findings, proposed)
    assert isinstance(result, Unusable)
    assert words in result.detail


@pytest.mark.parametrize("kind", ["UpstreamUnavailable", "UpstreamRejected"])
def test_a_check_that_read_no_source_could_not_check_any_listed_software(kind: str):
    error = TaskError(type=kind, message="None of the 4 could be checked", retryable=True)
    assert all_could_not_read(TASK, error, []) == Reviewed(
        tuple(
            CouldNotRead(software_id, "None of the 4 could be checked.")
            for software_id in (LANGGRAPH, REDIS, FASTAPI, POSTGRES)
        ),
        (),
    )
    ended = error.model_copy(
        update={"message": "GitHub couldn’t find that repository, or its key can’t see it."}
    )
    unread = all_could_not_read(TASK, ended, [])
    assert unread is not None
    assert {entry.problem for entry in unread.learned if isinstance(entry, CouldNotRead)} == {
        "GitHub couldn’t find that repository, or its key can’t see it."
    }


def test_each_software_the_runtime_gave_a_reason_for_keeps_its_own_and_the_rest_share_one():
    error = TaskError(
        type="UpstreamRejected",
        message=(
            "None of the 4 watched software could be checked. "
            "GitHub couldn’t find that repository, or its key can’t see it"
        ),
        retryable=False,
    )
    findings = [
        finding(
            LANGGRAPH,
            "cant_check",
            None,
            "GitHub couldn’t find that repository, or its key can’t see it.",
        ),
        finding(
            REDIS,
            "cant_check",
            None,
            "GitHub refused the read. Check GitHub’s key on Settings, Systems.",
        ),
        finding(FASTAPI, "cant_check", None, "   "),
        finding(SoftwareId("sw_not_listed"), "cant_check", None, "Not on the list."),
    ]
    shared = (
        "None of the 4 watched software could be checked. "
        "GitHub couldn’t find that repository, or its key can’t see it."
    )
    assert all_could_not_read(TASK, error, findings) == Reviewed(
        (
            CouldNotRead(
                LANGGRAPH, "GitHub couldn’t find that repository, or its key can’t see it."
            ),
            CouldNotRead(
                REDIS, "GitHub refused the read. Check GitHub’s key on Settings, Systems."
            ),
            CouldNotRead(FASTAPI, shared),
            CouldNotRead(POSTGRES, shared),
        ),
        (),
    )


def test_a_check_that_failed_for_another_reason_says_nothing_about_the_software():
    error = TaskError(type="AgentError", message="The agent stopped", retryable=False)
    assert all_could_not_read(TASK, error, []) is None


def test_the_check_reads_each_software_from_its_own_source():
    """ADR 0025: a Maven Central or npm package reaches the agents as that source, never as a
    GitHub repository."""
    from platform_api.orchestration.agents import GithubSource, MavenSource, NpmSource
    from platform_api.orchestration.spec import SoftwareSource, WatchedSoftware
    from platform_api.orchestration.watch import watchlist_inputs

    def watched(id: str, ref: str, kind: str) -> WatchedSoftware:
        return WatchedSoftware(
            id=SoftwareId(id),
            name=id,
            source=SoftwareSource(ref, kind),  # type: ignore[arg-type]
            our_version="1.0.0",
            open_ticket=None,
            awaiting_approval=False,
        )

    task = WatchlistTask(
        tag_pattern=r"^v?(\d+\.\d+\.\d+)$",
        software=(
            watched("sw_a", "grafana/grafana", "github"),
            watched("sw_b", "org.apache.logging.log4j:log4j-core", "maven"),
            watched("sw_c", "express", "npm"),
        ),
    )
    sources = [s.source for s in watchlist_inputs(task).software]
    assert sources == [
        GithubSource(ref="grafana/grafana"),
        MavenSource(ref="org.apache.logging.log4j:log4j-core"),
        NpmSource(ref="express"),
    ]
