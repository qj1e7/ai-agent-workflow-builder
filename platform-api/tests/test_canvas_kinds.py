"""The canvas and the run line draw a block as off only when it can't run on this platform (ADR
0061, section 5, DG10). One of n8n's own blocks the checker can't describe, such as HTTP Request
or Code, runs once deployed, so it is other, tagged with what the checker says of it."""

import json
from pathlib import Path

import pytest

from platform_api.builder.n8n_draft import blocks_of
from platform_api.orchestration import CANT_DESCRIBE

GOLDEN = Path(__file__).parent / "golden" / "n8n"


def with_block(block_type: str, version: float = 1) -> dict[str, object]:
    document = json.loads((GOLDEN / "release_check.json").read_text())
    document["nodes"].append(
        {"id": "x", "name": "Extra", "type": block_type, "typeVersion": version, "parameters": {}}
    )
    document["connections"]["Compare"]["main"][0].append(
        {"node": "Extra", "type": "main", "index": 0}
    )
    return document


def drawn(block_type: str, version: float = 1) -> tuple[str, str | None]:
    [view] = [v for v in blocks_of(with_block(block_type, version)) if v.name == "Extra"]
    return view.kind, view.tag


@pytest.mark.parametrize(
    ("block_type", "version"),
    [
        ("n8n-nodes-base.httpRequest", 4.2),
        ("n8n-nodes-base.code", 2),
        ("n8n-nodes-base.webhook", 2),
    ],
)
def test_a_block_n8n_runs_that_the_checker_can_t_describe_is_drawn_as_working(
    block_type: str, version: float
) -> None:
    assert drawn(block_type, version) == ("other", CANT_DESCRIBE)


@pytest.mark.parametrize(
    "block_type", ["n8n-nodes-base.executeCommand", "n8n-nodes-base.executeWorkflow"]
)
def test_a_block_that_can_t_run_on_this_platform_is_drawn_as_off(block_type: str) -> None:
    assert drawn(block_type)[0] == "off"
