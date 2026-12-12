"""Our blocks read as n8n runs them, whatever n8n's editor left out as it saved: the table of the
pack's parameters is the pack as n8n serves it, and filling a block from it gives what n8n's own
code runs it with."""

import json
from pathlib import Path
from typing import Any

import pytest

from platform_api.orchestration.pack_defaults import PACK, Declared, parameters_as_n8n_runs
from tests.support import FIXTURES

CATALOGUE = FIXTURES.parent / "n8n" / "catalogue.json"
PACK_SAVES = Path(__file__).parent / "golden" / "pack_saves.json"
"""Our blocks as n8n 2.42.6's own code runs and saves them: docs/evidence/n8n-editor-save."""
CASES = json.loads(PACK_SAVES.read_text())["cases"]


def declared(parameters: list[dict[str, Any]]) -> tuple[Declared, ...]:
    return tuple(
        Declared(
            p["name"],
            p["default"],
            shown_when={
                k: tuple(v) for k, v in p.get("displayOptions", {}).get("show", {}).items()
            },
            groups={
                o["name"]: declared(o["values"])
                for o in (p["options"] if p["type"] == "fixedCollection" else [])
            },
        )
        for p in parameters
    )


def test_the_table_is_every_block_of_the_pack_as_n8n_serves_it():
    blocks = json.loads(CATALOGUE.read_text())["blocks"]
    ours = {name: block for name, block in blocks.items() if name.startswith("CUSTOM.")}
    assert ours.keys() == PACK.keys()
    for name, block in ours.items():
        [group] = block["versions"]
        assert group["versions"] == [1], f"{name} has a second version the table doesn't hold"
        shows = [set(p.get("displayOptions", {})) for p in group["parameters"]]
        assert all(keys <= {"show"} for keys in shows), f"{name} hides a parameter by a rule"
        assert declared(group["parameters"]) == PACK[name], name


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['type']} {json.dumps(c['parameters'])}")
def test_a_block_n8ns_editor_saved_reads_as_n8n_runs_it(case: dict[str, Any]):
    assert parameters_as_n8n_runs(case["type"], case["saved"]) == case["ran"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['type']} {json.dumps(c['parameters'])}")
def test_safety_a_block_as_written_reads_as_n8n_runs_it_keeping_what_n8n_ignores(
    case: dict[str, Any],
):
    """n8n ignores a parameter it doesn't show, as the Read's query beside GitHub releases. It is
    kept as written, so a change to it is still a change."""
    filled = parameters_as_n8n_runs(case["type"], case["parameters"])
    assert {k: v for k, v in filled.items() if k in case["ran"]} == case["ran"]
    assert filled.keys() - case["ran"].keys() <= case["parameters"].keys()


def test_any_other_block_reads_as_written():
    slack = {"select": "channel", "channelId": {"__rl": True, "value": "C1", "mode": "id"}}
    assert parameters_as_n8n_runs("n8n-nodes-base.slack", slack) == slack
    assert parameters_as_n8n_runs("n8n-nodes-base.slack", {}) == {}
