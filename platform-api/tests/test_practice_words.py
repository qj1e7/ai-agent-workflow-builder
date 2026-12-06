"""W16h A4: what practice says on a page is in plain words. Walk 18 read "It calls an address that
isn't written out to one of the simulation's mocks, so its output is pinned." No reason a practice
result gives for a step it didn't run or a case it couldn't play says "simulation", "mock" or
"pinned"."""

import json
import re
from pathlib import Path

import pytest

from platform_api.builder import fix_parts, fixes, simulations
from platform_api.orchestration import (
    mock_setup,
    scenario_grades,
    scenarios,
    simulated_calls,
    simulation_gateway,
)
from platform_api.orchestration.mock_setup import MockSetup, plan_copy

INTERNAL = re.compile(r"simulat|\bmock|\bpinned", re.IGNORECASE)
CLASS_FILE = Path(mock_setup.__file__).with_name("node_classes.json")

SHOWN = {
    "mock_setup.NO_MOCK": mock_setup.NO_MOCK,
    "mock_setup.NOT_ANSWERED": mock_setup.NOT_ANSWERED,
    "mock_setup.CALLS_OUT": mock_setup.CALLS_OUT,
    "scenarios.NO_START": scenarios.NO_START,
    "scenarios.PINNED_PLAY": scenarios.PINNED_PLAY,
    "scenarios.ONE_WAY_MOCK": scenarios.ONE_WAY_MOCK,
    "scenarios.NO_ALLOW_LIST": scenarios.NO_ALLOW_LIST,
    "scenario_grades.AFTER_WRITE": scenario_grades.AFTER_WRITE,
    "simulated_calls.SENDS_NOTHING": simulated_calls.SENDS_NOTHING,
    "simulated_calls.FAILS_NO_RUN": simulated_calls.FAILS_NO_RUN,
    "simulated_calls.NEVER_WRITES": simulated_calls.NEVER_WRITES.detail,
    "simulated_calls.FORGOTTEN": simulated_calls.FORGOTTEN.detail,
    "simulated_calls.N8N_SILENT": simulated_calls.N8N_SILENT.detail,
    "scenario_grades.FORGOTTEN_RUN": scenario_grades.FORGOTTEN_RUN,
    "simulation_gateway.CANT_COPY": simulation_gateway.CANT_COPY,
    "simulations.NO_SIMULATION": simulations.NO_SIMULATION,
    "fix_parts.NOT_HERE": fix_parts.NOT_HERE,
    "fixes.UNPROVEN": fixes.UNPROVEN,
}


@pytest.mark.parametrize("name", sorted(SHOWN))
def test_a_practice_sentence_says_no_simulation_mock_or_pinned(name: str) -> None:
    assert INTERNAL.search(SHOWN[name]) is None, SHOWN[name]


def test_the_class_file_s_reasons_a_step_wasn_t_run_are_plain() -> None:
    said = re.findall(r'"pinned":\s*"([^"]*)"', CLASS_FILE.read_text())
    assert said, "the class file names why some steps get a stand-in"
    assert [why for why in said if INTERNAL.search(why)] == []


def test_a_step_whose_practice_system_isn_t_running_says_so_plainly() -> None:
    slack = {
        "name": "Post in Slack",
        "type": "n8n-nodes-base.slack",
        "typeVersion": 2.3,
        "parameters": {"select": "channel", "channelId": "C0", "text": "Hi."},
    }
    setup = plan_copy({"name": "x", "nodes": [slack], "connections": {}}, {}, {})
    assert isinstance(setup, MockSetup)
    [block] = setup.blocks
    assert block.why == "The practice Slack isn’t running here, so practice used a stand-in answer."
    assert "simulation" not in json.dumps(setup.document["pinData"])


def test_an_http_request_to_a_real_address_says_practice_used_a_stand_in() -> None:
    assert mock_setup.CALLS_OUT == "It calls a real address, so practice used a stand-in answer."
