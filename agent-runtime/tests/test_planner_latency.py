"""scripts/planner_latency.py, run as the laptop runs it, against the fake gateway: the rows it
writes, what it counts, and the key it never shows."""

import csv
import io
import os
import subprocess
import sys
from pathlib import Path

from tests.fake_gateway import OK, FakeGateway, Fault, always, first_then
from tests.simulate_planner_timeouts import JIRA, MODEL_KEY

SCRIPT = Path(__file__).parents[1] / "scripts" / "planner_latency.py"


def run_script(base_url: str, *args: str, key: str = MODEL_KEY) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "AGENT_MODEL_BASE_URL": base_url,
        "AGENT_MODEL_API_KEY": key,
        "AGENT_MODEL_PRIVATE_HOSTS": "127.0.0.1",
    }
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--gap", "0", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def rows_of(done: subprocess.CompletedProcess[str]) -> list[dict[str, str]]:
    assert done.returncode == 0, done.stderr
    return list(csv.DictReader(io.StringIO(done.stdout)))


def test_each_request_is_a_row_with_its_times_outcome_and_tokens():
    with FakeGateway(JIRA.answers, first_then(Fault("drop"), OK)) as gateway:
        done = run_script(gateway.base_url, "--count", "2")
        sent = gateway.tools()
    rows = rows_of(done)
    assert sent == ["TaskRead", "TaskRead", "TaskRead"]
    assert [(r["sample"], r["task"], r["request"], r["outcome"], r["requests"]) for r in rows] == [
        ("1", "jira_list", "1", "connection_dropped", "2"),
        ("1", "jira_list", "2", "answered", "2"),
        ("2", "watch", "1", "answered", "1"),
    ]
    answered = [r for r in rows if r["outcome"] == "answered"]
    assert all(float(r["total_s"]) >= float(r["headers_s"]) >= 0 for r in answered)
    assert all(r["status"] == "200" and int(r["completion_tokens"]) > 0 for r in answered)
    assert all(int(r["request_bytes"]) > 18_000 for r in rows)
    assert "3 HTTP requests" in done.stderr
    assert MODEL_KEY not in done.stdout + done.stderr


def test_a_slow_gateway_is_cut_where_the_timeout_says_and_named():
    with FakeGateway(JIRA.answers, always(Fault("first_byte", 3))) as gateway:
        done = run_script(gateway.base_url, "--count", "1", "--timeout", "0.5")
    [row] = rows_of(done)
    assert row["outcome"] == "read_timeout"
    assert 0.4 < float(row["total_s"]) < 2.0
    assert row["status"] == ""


def test_a_status_is_named_by_its_kind():
    with FakeGateway(JIRA.answers, always(Fault("status", status=504))) as gateway:
        done = run_script(gateway.base_url, "--count", "1")
    rows = rows_of(done)
    assert [(r["status"], r["outcome"]) for r in rows] == [
        ("504", "gateway_timeout"),
        ("504", "gateway_timeout"),
    ]


def test_the_tiny_shape_sends_no_schema():
    with FakeGateway(JIRA.answers) as gateway:
        done = run_script(gateway.base_url, "--count", "1", "--shape", "tiny")
        sent = gateway.tools()
    [row] = rows_of(done)
    assert sent == ["text"]
    assert row["outcome"] == "answered" and int(row["request_bytes"]) < 1_000


def test_without_a_key_it_says_what_to_set():
    done = run_script("https://gateway.example/v1", "--count", "1", key="")
    assert done.returncode == 2
    assert "AGENT_MODEL_API_KEY" in done.stderr
