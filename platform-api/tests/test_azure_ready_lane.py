"""scripts/checks/p14.sh lane 3 asks a deployed platform-api whether it is ready. Here a stand-in
curl answers for Azure, and the script itself decides."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from platform_api.db import UnitOfWork
from platform_api.monitoring import old_traces_line

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/checks/p14.sh"
_, NOT_SET = asyncio.run(old_traces_line(cast(UnitOfWork, None), environment=None))
"""What platform-api itself says, so the script can't go on looking for old words."""
pytestmark = pytest.mark.skipif(
    not SCRIPT.exists(), reason="the test image holds no scripts/ folder, so CI runs this beside it"
)
FAKE_CURL = """#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = -o ] && cp "$ANSWER" "$2"; shift; done
printf 200
"""


def check(name: str, ok: bool = True, **rest: object) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": "run_failure_reporter active", **rest}


@pytest.mark.parametrize(
    ("also", "passes"),
    [
        pytest.param(check("old_traces", counts_for_ready=True), True, id="all well"),
        pytest.param(check("old_traces", False, counts_for_ready=False), True, id="only warns"),
        pytest.param(
            {**check("old_traces", False, counts_for_ready=False), "detail": NOT_SET},
            False,
            id="environment not set",
        ),
        pytest.param(check("other", False, counts_for_ready=True), False, id="counts"),
        pytest.param(check("other", False), False, id="does not say"),
    ],
)
def test_lane_3_fails_only_for_a_check_that_counts_for_ready(
    tmp_path: Path, also: dict[str, Any], passes: bool
):
    curl = tmp_path / "bin/curl"
    curl.parent.mkdir()
    curl.write_text(FAKE_CURL)
    curl.chmod(0o755)
    checks = [check("activity_copy"), check("workflows"), also]
    (tmp_path / "answer.json").write_text(json.dumps({"ready": True, "checks": checks}))
    ran = subprocess.run(
        ["bash", SCRIPT, "lane", "3"],
        env={
            "PATH": f"{curl.parent}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "EVID": str(tmp_path / "evidence"),
            "ANSWER": str(tmp_path / "answer.json"),
            "AZURE_PORTAL_URL": "https://portal.example.test",
        },
        capture_output=True,
        text=True,
    )
    assert (ran.returncode == 0) is passes, ran.stdout + ran.stderr
    assert ("PASS lane 3" in ran.stdout) is passes
