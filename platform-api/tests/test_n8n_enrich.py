"""The examples file (ADR 0057): n8n-mcp's template configurations, held to the pin."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from platform_api.n8n_enrich import (
    CONFIG_LIMIT,
    dump,
    examples,
    is_key_shaped,
    is_secret_name,
    main,
)

type Json = dict[str, Any]

PIN = "n8nio/n8n:2.42.6@sha256:" + "0" * 64
SLACK = "n8n-nodes-base.slack"
SLACK_TOOL = "n8n-nodes-base.slackTool"
HELD = "n8n-nodes-base.executeWorkflow"
HELD_TOOL = "n8n-nodes-base.executeWorkflowTool"
HIDDEN = "n8n-nodes-base.gmail"
OUTSIDE = "n8n-nodes-base.notion"

CATALOGUE: Json = {
    "image": PIN,
    "blocks": {
        SLACK: {
            "name": "Slack",
            "description": "Consume Slack API",
            "default_version": 2.1,
            "versions": [
                {
                    "versions": [2.1],
                    "parameters": [
                        {"name": "channel"},
                        {"name": "text"},
                        {"name": "password"},
                    ],
                }
            ],
        },
        SLACK_TOOL: {
            "name": "Slack",
            "default_version": 2.1,
            "tool_of": SLACK,
            "versions": [{"versions": [2.1], "tool_parameters": [{"name": "text"}]}],
        },
        HELD: {
            "name": "Execute Workflow",
            "default_version": 1,
            "held": [{"because": "waits"}],
            "versions": [{"versions": [1], "parameters": [{"name": "workflowId"}]}],
        },
        HELD_TOOL: {
            "name": "Execute Workflow",
            "default_version": 1,
            "tool_of": HELD,
            "versions": [{"versions": [1], "tool_parameters": [{"name": "workflowId"}]}],
        },
        HIDDEN: {
            "name": "Gmail",
            "hidden": True,
            "default_version": 1,
            "versions": [{"versions": [1], "parameters": [{"name": "to"}]}],
        },
    },
}


def make_db(path: Path, configs: list[tuple[str, str, str, int]], docs: list[tuple[str, int, str]]):
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE nodes (node_type TEXT PRIMARY KEY, is_community INTEGER DEFAULT 0,"
        " documentation TEXT)"
    )
    db.execute(
        "CREATE TABLE template_node_configs (id INTEGER PRIMARY KEY, node_type TEXT,"
        " template_name TEXT, parameters_json TEXT, rank INTEGER)"
    )
    db.executemany(
        "INSERT INTO template_node_configs (node_type, template_name, parameters_json, rank)"
        " VALUES (?, ?, ?, ?)",
        configs,
    )
    db.executemany(
        "INSERT INTO nodes (node_type, is_community, documentation) VALUES (?, ?, ?)", docs
    )
    db.commit()
    db.close()


def made(tmp_path: Path, configs, docs=()) -> Json:
    db_path = tmp_path / "nodes.db"
    make_db(db_path, list(configs), list(docs))
    db = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    return examples(CATALOGUE, db, "n8n-mcp@2.104.2")


def test_only_types_the_pinned_catalogue_holds_survive(tmp_path: Path):
    kept = made(
        tmp_path,
        [
            (SLACK, "Post daily", '{"text": "hi"}', 1),
            (OUTSIDE, "Notion sync", '{"database": "x"}', 1),
            (HELD, "Run child", '{"workflowId": "7"}', 1),
            (HELD_TOOL, "Run child as a tool", '{"workflowId": "7"}', 1),
            (HIDDEN, "Mail merge", '{"to": "a@b.c"}', 1),
        ],
    )
    assert sorted(kept["blocks"]) == [SLACK]


def test_a_configuration_keeps_only_the_parameters_the_pin_names_and_never_a_key(tmp_path: Path):
    kept = made(
        tmp_path,
        [
            (
                SLACK,
                "Post daily",
                json.dumps(
                    {
                        "channel": "C1",
                        "text": {"keep": "ok", "api_token": "tok-123"},
                        "password": "hunter2",
                        "unknownThing": "x",
                    }
                ),
                1,
            )
        ],
    )
    parameters = kept["blocks"][SLACK]["configs"][0]["parameters"]
    assert parameters == {"channel": "C1", "text": {"keep": "ok"}}


def test_the_tool_n8n_makes_of_a_block_is_held_to_its_bases_names(tmp_path: Path):
    kept = made(
        tmp_path,
        [(SLACK_TOOL, "Agent step", '{"text": "hi", "channel": "C1", "extra": 1}', 1)],
    )
    assert kept["blocks"][SLACK_TOOL]["configs"][0]["parameters"] == {
        "text": "hi",
        "channel": "C1",
    }


def test_big_broken_repeated_and_extra_configurations_are_dropped(tmp_path: Path):
    big = json.dumps({"text": "x" * CONFIG_LIMIT})
    same = json.dumps({"channel": "C1"})
    kept = made(
        tmp_path,
        [
            (SLACK, "Too big", big, 1),
            (SLACK, "Broken json", "{not json", 2),
            (SLACK, "First good", same, 3),
            (SLACK, "Repeated", same, 4),
            (SLACK, "Second good", '{"text": "two"}', 5),
            (SLACK, "Third good", '{"text": "three"}', 6),
            (SLACK, "Past the most", '{"text": "four"}', 7),
        ],
    )
    configs = kept["blocks"][SLACK]["configs"]
    assert [c["template"] for c in configs] == ["First good", "Second good", "Third good"]


def test_docs_come_from_the_start_cut_at_a_line_under_the_limit(tmp_path: Path):
    lines = [f"line {n}" for n in range(500)]
    docs = "\n".join(lines)
    kept = made(
        tmp_path,
        [(SLACK, "Post daily", '{"text": "hi"}', 1)],
        [(SLACK, 0, docs), (OUTSIDE, 0, "never read")],
    )
    entry = kept["blocks"][SLACK]["docs"]
    assert len(entry) <= 700
    assert docs.startswith(entry)
    assert not entry.endswith("\n")


def test_a_community_docs_row_is_not_used(tmp_path: Path):
    kept = made(
        tmp_path,
        [(SLACK, "Post daily", '{"text": "hi"}', 1)],
        [(SLACK, 1, "community words")],
    )
    assert "docs" not in kept["blocks"][SLACK]


def test_the_file_lays_one_type_on_a_line_and_reads_back(tmp_path: Path):
    made_here = made(tmp_path, [(SLACK, "Post daily", '{"text": "hi"}', 1)])
    written = dump(made_here)
    lines = written.splitlines()
    assert lines[0] == '{"blocks": {'
    assert len(lines) == 2 + len(made_here["blocks"])
    assert json.loads(written) == made_here


@pytest.mark.parametrize("source", ["n8n-mcp@2.104.2"])
def test_main_writes_the_file(tmp_path: Path, capsys, source: str):
    catalogue_path = tmp_path / "catalogue.json"
    catalogue_path.write_text(json.dumps(CATALOGUE))
    db_path = tmp_path / "nodes.db"
    make_db(db_path, [(SLACK, "Post daily", '{"text": "hi"}', 1)], [])
    assert main([str(catalogue_path), str(db_path), source]) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["source"] == source
    assert written["license"] == "MIT"
    assert sorted(written["blocks"]) == [SLACK]


def test_main_refuses_a_source_that_is_not_a_pin(tmp_path: Path, capsys):
    assert main([str(tmp_path), str(tmp_path / "nodes.db"), "evil@9"]) == 2


def test_main_fails_when_the_database_cannot_be_read(tmp_path: Path, capsys):
    catalogue_path = tmp_path / "catalogue.json"
    catalogue_path.write_text(json.dumps(CATALOGUE))
    assert main([str(catalogue_path), str(tmp_path / "missing.db"), "n8n-mcp@2.104.2"]) == 1


def test_docs_are_found_by_the_short_name_n8n_mcp_gives_a_type(tmp_path: Path):
    kept = made(
        tmp_path,
        [(SLACK, "Post daily", '{"text": "hi"}', 1)],
        [("nodes-base.slack", 0, "Slack's own docs.")],
    )
    assert kept["blocks"][SLACK]["docs"] == "Slack's own docs."


def test_a_key_in_a_name_and_value_pair_or_shaped_like_a_key_is_never_written(tmp_path: Path):
    text = {
        "headers": [
            {"name": "X-API-Key", "value": "abc123real"},
            {"name": "Accept", "value": "application/json"},
        ],
        "rightValue": "super-secret-key",
        "auth": "Bearer eyJhbGciOiJIUzI1NiJ9",
        "openai": "sk-" + "a1b2c3d4e5f6g7h8",
        "id": "0a236099-525e-4748-a57d-8b8e2c63c48b",
        "sheet": "1pcoY9N_vQp44NtSRR5eskkL5Qd0N0BGq7Jh_4m",
        "doc": "https://docs.google.com/document/d/1gvgp71e9edob8WLqFIYCdzC7kUq3pLO37/edit",
        "feed": "https://n8n.io/blog/rss",
        "keep": "={{ $json.text }}",
    }
    kept = made(tmp_path, [(SLACK, "Post daily", json.dumps({"text": text}), 1)])
    assert kept["blocks"][SLACK]["configs"][0]["parameters"]["text"] == {
        "headers": [{"name": "Accept", "value": "application/json"}],
        "id": "0a236099-525e-4748-a57d-8b8e2c63c48b",
        "feed": "https://n8n.io/blog/rss",
        "keep": "={{ $json.text }}",
    }


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        ("apiKey", True),
        ("X-API-Key", True),
        ("access_token", True),
        ("Authorization", True),
        ("secretKey", True),
        ("maxTokens", False),
        ("sessionKey", False),
        ("memoryKey", False),
        ("authentication", False),
    ],
)
def test_a_secret_name_is_a_whole_word_of_the_name(name: str, secret: bool):
    assert is_secret_name(name) is secret


@pytest.mark.parametrize(
    ("value", "key"),
    [
        ("Bearer eyJhbGciOiJIUzI1NiJ9xyz", True),
        ("sk-" + "proj1234abcd5678efgh", True),
        ("Use basic English and keep it short.", False),
        ("Assign the task-force-alpha-team label.", False),
        ("={{ $json.message.text }}", False),
    ],
)
def test_a_key_shaped_value_is_a_key_and_plain_words_are_not(value: str, key: bool):
    assert is_key_shaped(value) is key
