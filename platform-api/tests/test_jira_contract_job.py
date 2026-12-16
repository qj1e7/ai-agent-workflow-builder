"""The jira-contract job prints to a public log, so it may say only which tests ran and how each
one ended. The job's own shell steps run here against a suite whose failures all hold a made-up
Jira account. The job runs this file too, before it reads Jira."""

import base64
import os
import subprocess
import sys
import textwrap
from itertools import takewhile
from pathlib import Path

import pytest

from tests.support import REPO

WORKFLOW = REPO / ".github" / "workflows" / "jira-contract.yml"
EMAIL = "dana.lim@example.com"
ACCOUNT = "qm:5f3c0a1e:dana-lim"
SITE = "example.atlassian.net"
TOKEN = "made-up"
SIGN_IN = base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode()
LEAKY_SUITE = f'''
import logging, os, sys, warnings
import pytest

TICKET = {{
    "creator": "{ACCOUNT}",
    "emailAddress": "{EMAIL}",
    "site": "{SITE}",
    "Authorization": "Basic {SIGN_IN}",
}}

@pytest.fixture(params=["sandbox"])
def target():
    return TICKET

@pytest.fixture
def broken(target):
    raise RuntimeError(target)

@pytest.fixture
def breaks_after(target):
    yield
    raise RuntimeError(target)

def test_passes(target):
    warnings.warn(str(target))

def test_fails(target):
    print(target)
    print(target, file=sys.stderr)
    os.write(1, str(target).encode())
    logging.error("%s", target)
    assert target == {{}}

def test_breaks_before(broken):
    pass

def test_breaks_after(breaks_after):
    pass
'''

pytestmark = pytest.mark.skipif(
    not WORKFLOW.exists(), reason="the test image holds no .github/ folder"
)


def script_of(step: str) -> str:
    _, found, rest = WORKFLOW.read_text().partition(f"- name: {step}\n")
    _, runs, block = rest.partition("run: |\n")
    assert found and runs, f"the job has no shell step named {step}"
    indent = " " * (len(block) - len(block.lstrip(" ")))
    lines = takewhile(lambda line: not line or line.startswith(indent), block.splitlines())
    return textwrap.dedent("\n".join(lines))


def test_the_public_log_and_summary_hold_test_names_and_outcomes_and_nothing_from_jira(
    tmp_path: Path,
):
    suite = tmp_path / "tests" / "test_jira_contract.py"
    suite.parent.mkdir()
    suite.write_text(LEAKY_SUITE)
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text(f'#!/bin/sh\nshift\nexec "{sys.executable}" -m "$@"\n')
    uv.chmod(0o755)
    summary = tmp_path / "summary.md"
    env = {
        **os.environ,
        "PATH": f"{uv.parent}:{os.environ['PATH']}",
        # GitHub sets CI, and pytest then prints each failure's message whole in its short summary.
        "CI": "true",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
        "JIRA_CONTRACT_URL": f"https://{SITE}",
        "JIRA_CONTRACT_EMAIL": EMAIL,
        "JIRA_CONTRACT_TOKEN": TOKEN,
    }

    def run(step: str) -> subprocess.CompletedProcess[str]:
        command = ["bash", "-e", "-c", script_of(step)]
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True)

    ran = run("Run the suite against the sandbox")
    said = run("Say which tests ran")

    log = ran.stdout + ran.stderr + said.stdout + said.stderr
    assert ran.returncode != 0
    for shown in (log, summary.read_text()):
        assert EMAIL not in shown
        assert ACCOUNT not in shown
        assert SITE not in shown
        assert SIGN_IN not in shown
    assert "test_fails[sandbox] FAILED" in log
    for line in ("PASSED  test_passes[sandbox]", "FAILED  test_fails[sandbox]"):
        assert line in summary.read_text()
    for line in ("ERROR  test_breaks_before[sandbox]", "ERROR  test_breaks_after[sandbox]"):
        assert line in summary.read_text()
