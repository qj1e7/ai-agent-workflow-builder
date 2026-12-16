"""What a fix's practice runs serve (ADR 0072). The replay serves what the stopped run read. Every
other case serves made-up data in that shape. Private details never leave the platform's n8n.

Every person here is made up at run time, and none is a real person."""

import json
from typing import Any

import httpx
import pytest

from platform_api.builder.stopped_reads import MOST_READS, REPLAY_THE_STOP, serving
from platform_api.orchestration.n8n import N8nExecutions
from platform_api.orchestration.recorded_samples import MADE_UP, RecordedSamples, Sample
from platform_api.orchestration.scenarios import Play, ScenarioSpec, check, stage
from platform_api.orchestration.simulation_driver import SimulationClient
from platform_api.orchestration.simulation_gateway import SampleIn, SimulationIn, scrubbed_samples
from platform_api.shared import N8nExecutionId
from tests.fake_n8n import FakeN8n
from tests.test_n8n_api import api_for
from tests.test_recorded_samples import github_release, holds_any, person
from tests.test_scenarios import github_read, our_read, planned, release_check

READ = "GitHub releases"
VERSION = release_check([github_read(READ)])
PLAN = planned(VERSION)
BLOCKS = {str(node["name"]) for node in VERSION["nodes"]}
REPLAY = ScenarioSpec(kind="happy_path", name=REPLAY_THE_STOP)
KINDS = [
    ScenarioSpec(kind=kind)
    for kind in ("happy_path", "source_not_found", "timeout", "approver_says_no", "odd_data")
]


def read(block: str = READ, **changes: Any) -> Sample:
    release = {**github_release("9.8.7"), **changes}
    return RecordedSamples().record("github.release", [release], "real_run", block=block)


def served(scenario: ScenarioSpec, samples: list[Sample]) -> list[dict[str, Any]]:
    """What mock GitHub answers in the case, through the request the gateway takes."""
    asked = SimulationIn.model_validate(
        {"version": VERSION, "samples": [{**vars(s), "items": list(s.items)} for s in samples]}
    )
    kept = scrubbed_samples(asked.samples)
    assert check(scenario, PLAN, kept) == ()
    github = stage(scenario, PLAN, kept).github
    assert github is not None
    return [dict(release) for release in github.releases or []]


def test_the_replay_serves_the_stopped_runs_read_and_the_other_cases_made_up_data_in_its_shape():
    """An early release whose yes or no field came as text. The replay shows the stop, and a fix
    that compares text passes the rest."""
    scenarios, samples = serving([REPLAY, *KINDS], [read(prerelease="true")], BLOCKS)
    replay, happy, *_, odd = scenarios
    [real] = served(replay, samples)
    assert (real["tag_name"], real["prerelease"]) == ("9.8.7", "true")
    made_up = served(happy, samples)
    assert [r["tag_name"] for r in made_up] == ["1.2.16", "1.2.15"]
    assert [r["prerelease"] for r in made_up] == ["false", "false"]
    assert served(odd, samples)[0]["prerelease"] == "false"


def test_a_field_the_stopped_run_did_not_get_is_in_no_case():
    release = github_release("9.8.7")
    del release["published_at"]
    stopped = RecordedSamples().record("github.release", [release], "real_run", block=READ)
    scenarios, samples = serving([REPLAY, *KINDS], [stopped], BLOCKS)
    for scenario in (scenarios[0], scenarios[1], scenarios[-1]):
        assert all("published_at" not in release for release in served(scenario, samples))


def test_a_place_the_replay_says_is_gone_stays_gone():
    gone = REPLAY.model_copy(
        update={"reads": {READ: Play(serve="recorded", gone=["langchain-ai/langgraph"])}}
    )
    [replay], _ = serving([gone], [read()], BLOCKS)
    assert replay.reads[READ].gone == ["langchain-ai/langgraph"]
    assert replay.reads[READ].sample is not None


def test_a_made_up_sample_the_scenario_writer_named_comes_in_the_new_shape():
    named = ScenarioSpec(
        kind="happy_path",
        name="written",
        reads={READ: Play(serve="recorded", sample=MADE_UP["github.release"].id)},
    )
    [written], samples = serving([named], [read(prerelease="true")], BLOCKS)
    assert [r["prerelease"] for r in served(written, samples)] == ["false", "false"]


def test_with_nothing_read_every_case_is_as_it_was_given():
    assert serving([REPLAY, *KINDS], [], BLOCKS) == ([REPLAY, *KINDS], [])


def test_a_read_the_version_has_no_block_for_is_left_out_and_the_gateway_never_gets_too_many():
    assert serving([REPLAY], [read("A block since removed")], BLOCKS) == ([REPLAY], [])
    many = [read(f"Read {n}") for n in range(MOST_READS + 3)]
    _, samples = serving([REPLAY], many, {f"Read {n}" for n in range(MOST_READS + 3)})
    assert len(samples) == 2 * MOST_READS


def test_every_case_can_tell_a_field_the_system_no_longer_sends():
    whole = RecordedSamples().record(
        "github.release", [github_release()], "real_run", block=READ, whole=True
    )
    scenarios, samples = serving([REPLAY, *KINDS], [whole], BLOCKS)
    kept = scrubbed_samples(
        [SampleIn.model_validate({**vars(s), "items": list(s.items)}) for s in samples]
    )
    assert all(READ in stage(scenario, PLAN, kept).true_to_life for scenario in scenarios)
    made_up = scrubbed_samples([])
    assert not any(stage(scenario, PLAN, made_up).true_to_life for scenario in KINDS)


@pytest.mark.anyio
async def test_no_private_detail_of_a_live_run_reaches_the_practice_gateway():
    """The raw execution goes in at n8n's API, and the request the gateway gets comes out."""
    someone = person()
    ours = our_read("Read releases")
    version = release_check([github_read(READ), ours])
    release = {**github_release(someone=someone), "name": f"Thanks {someone['name']}"}
    item = {"kind": "release", "id": someone["email"], "name": someone["name"]}
    n8n = FakeN8n()
    n8n.executions["71"] = {
        "id": "71",
        "status": "error",
        "workflowData": version,
        "data": {
            "resultData": {
                "runData": {
                    READ: [{"data": {"main": [[{"json": release}]]}}],
                    ours["name"]: [{"data": {"main": [[{"json": item}]]}}],
                }
            }
        },
    }
    reads = await N8nExecutions(api_for(n8n)).reads(N8nExecutionId("71"))
    assert [(r.block, r.answer) for r in reads] == [
        (READ, "github.release"),
        (ours["name"], "read.release"),
    ]
    sent: list[bytes] = []

    def gateway(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(503)

    client = httpx.AsyncClient(transport=httpx.MockTransport(gateway))
    scenarios, samples = serving([REPLAY, *KINDS], reads, {READ, ours["name"]})
    simulation = SimulationClient("http://gateway.test", "start", "sandbox", client=client)
    await simulation.simulate(version, scenarios, samples=samples)
    await simulation.close()
    body = json.loads(sent[0])
    assert [s["origin"] for s in body["samples"]] == ["real_run", "real_run", "made_up", "made_up"]
    assert holds_any(body, someone) == []


@pytest.mark.anyio
async def test_an_execution_n8n_no_longer_holds_gives_nothing():
    assert await N8nExecutions(api_for(FakeN8n())).reads(N8nExecutionId("1")) == ()
