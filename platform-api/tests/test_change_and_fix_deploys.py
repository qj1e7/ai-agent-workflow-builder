"""builder 0039 (DEPLOY-GATE-PLAN DG6, Appendix E): a change or a fix on its way when Deploy to
live came keeps going as a deploy record filed under its own id. A change waiting for approval
keeps its request, and one whose test run was under way carries on to its turn on. A fix waiting
keeps its request, a fix an Approver approved waits for a press with no new approval, and one
whose test run was under way carries on. Each record's log names who and the migration, and
running the rules again adds nothing."""

import importlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any, LiteralString, cast

import psycopg
import pytest

from platform_api.db import json
from platform_api.migrations import downgrade, upgrade
from tests.conftest import PostgresUrls, truncate_all
from tests.support import NOW

MIGRATION = importlib.import_module(
    "platform_api.migrations.builder.versions.0039_change_and_fix_deploys"
)
CHANGES = cast(LiteralString, MIGRATION.CHANGES)
FIXES = cast(LiteralString, MIGRATION.FIXES)
SENT = NOW - timedelta(hours=2)
DOCUMENT = {"name": "n", "nodes": [], "connections": {}, "settings": {"timezone": "UTC"}}
STOP = {
    "stage": "working",
    "reason": "WorkflowNodeError",
    "retryable": True,
    "message": "\"Propose\" failed in n8n: Referenced node doesn’t exist.",
}
"""A fix's stop as the platform keeps it, from a block that stopped on its own expression: every
block failure can be retried (walk 7)."""
PLAN = {"name": "n", "blocks": [], "wires": [], "settings": []}

type Conn = psycopg.Connection[Any]


def _workflow(conn: Conn, use_case_id: str) -> None:
    conn.execute(
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
        " left_out, draft, engine, n8n_workflow_id) VALUES (%s, 'alice', %s, 1, '{}', false,"
        " 'own', %s)",
        (use_case_id, NOW, f"wf_{use_case_id}"),
    )
    conn.execute(
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document, digest)"
        " VALUES (%s, 1, 'agent_cards', 'n', 'i', '{}', %s, 'v1', 'safe', %s, 'dg1')",
        (use_case_id, NOW, json(DOCUMENT)),
    )


def _request(conn: Conn, approval_id: str, subject_id: str, yes_by: str | None) -> None:
    conn.execute(
        "INSERT INTO orchestration.setup_requests (approval_id, drafted_id, revision, digest,"
        " name, in_short, policy, parties, sent_by, created_at, expires_at)"
        " VALUES (%s, %s, 2, 'dg2', 'n', 's', %s, %s, 'alice', %s, %s)",
        (
            approval_id,
            subject_id,
            json([{"label": "Any Approver"}]),
            json(["alice"]),
            SENT,
            SENT + timedelta(days=7),
        ),
    )
    if yes_by is not None:
        conn.execute(
            "INSERT INTO orchestration.setup_decisions (approval_id, step_index, by, verdict,"
            " seen_digest, at) VALUES (%s, 0, %s, 'approve', 'dg2', %s)",
            (approval_id, yes_by, SENT + timedelta(minutes=5)),
        )


def _change(conn: Conn, change_id: str, *, tried: bool) -> None:
    use_case_id = f"uc_{change_id}"
    _workflow(conn, use_case_id)
    _request(conn, f"ap_{change_id}", change_id, "bob" if tried else None)
    conn.execute(
        "INSERT INTO builder.changes (change_id, use_case_id, name, base_version, base_digest,"
        " opened_by, opened_at, copy_id, document, digest, grade, findings, read_back_at,"
        " sent_by, sent_at, approval_id, approved_at, tried_at, test_run_id, test_draft)"
        " VALUES (%s, %s, 'n', 1, 'dg1', 'alice', %s, 'copy', %s, 'dg2', 'safe', '[]', %s,"
        " 'alice', %s, %s, %s, %s, %s, %s)",
        (
            change_id,
            use_case_id,
            SENT,
            json(DOCUMENT),
            SENT,
            SENT,
            f"ap_{change_id}",
            SENT if tried else None,
            SENT if tried else None,
            f"run_{change_id}" if tried else None,
            f"draft_{change_id}" if tried else None,
        ),
    )


def _fix(conn: Conn, fix_id: str, *, yes: bool, testing: bool) -> None:
    use_case_id = f"uc_{fix_id}"
    _workflow(conn, use_case_id)
    conn.execute(
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES (%s, 'alice', %s, %s)",
        (f"dw_{fix_id}", NOW, use_case_id),
    )
    _request(conn, f"ap_{fix_id}", fix_id, "bob" if yes else None)
    conn.execute(
        "INSERT INTO builder.fixes (fix_id, run_id, use_case_id, drafted_id, name,"
        " stopped_version, stopped_at, stop, asked_by, asked_by_name, started_at, ends_by, plan,"
        " document, digest, version, made_by, stored_at, proposed_at, approval_id, approved_at,"
        " test_run_id, test_draft, testing_by, testing_at)"
        " VALUES (%s, 'run_stopped', %s, %s, 'n', 1, '{Propose}', %s, 'alice', 'Alice', %s, %s,"
        " %s, %s, 'dg2', 2, 'fix_drafter', %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            fix_id,
            use_case_id,
            f"dw_{fix_id}",
            json(STOP),
            SENT,
            SENT + timedelta(minutes=20),
            json(PLAN),
            json(DOCUMENT),
            SENT,
            SENT,
            f"ap_{fix_id}",
            SENT if yes else None,
            f"run_{fix_id}" if testing else None,
            f"draft_{fix_id}" if testing else None,
            "carol" if testing else None,
            SENT if testing else None,
        ),
    )


def _records(conn: Conn) -> dict[str, tuple[Any, ...]]:
    rows = conn.execute(
        "SELECT subject_id, deploy_id, use_case_id, revision, digest, state, pressed_by,"
        " pressed_at, approval, approval_id, approved_by, version, n8n_workflow_id,"
        " n8n_version_id, settings, test_run_id, next_at IS NOT NULL FROM builder.deploys"
    ).fetchall()
    return {row[0]: row[1:] for row in rows}


def _steps(conn: Conn, deploy_id: str) -> list[tuple[Any, ...]]:
    return conn.execute(
        "SELECT state, by, migration FROM builder.deploy_steps WHERE deploy_id = %s"
        " ORDER BY at, array_position(ARRAY['pressed', 'waiting', 'approved', 'moved'], state)",
        (deploy_id,),
    ).fetchall()


def waiting(subject_id: str, pressed_by: str) -> tuple[Any, ...]:
    """A record whose deploy approval the worker follows to its answer."""
    return (
        f"dep_{subject_id}",
        f"uc_{subject_id}",
        2,
        "dg2",
        "waiting",
        pressed_by,
        SENT,
        "asked",
        f"ap_{subject_id}",
        None,
        None,
        None,
        None,
        None,
        None,
        False,
    )


def moved(subject_id: str, pressed_by: str) -> tuple[Any, ...]:
    """A record whose test run the worker follows to its turn on, due now."""
    return (
        f"dep_{subject_id}",
        f"uc_{subject_id}",
        2,
        "dg2",
        "moved",
        pressed_by,
        SENT,
        "asked",
        f"ap_{subject_id}",
        "bob",
        2,
        f"wf_uc_{subject_id}",
        f"draft_{subject_id}",
        {"timezone": "UTC"},
        f"run_{subject_id}",
        True,
    )


@pytest.fixture
def before_dg6(postgres: PostgresUrls) -> Iterator[Conn]:
    """The builder schema as it stood before 0039, with nothing else in it."""
    truncate_all(postgres.owner)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0038")
        try:
            yield conn
        finally:
            upgrade("builder", postgres.owner)
            truncate_all(postgres.owner)


def test_each_change_and_fix_on_its_way_becomes_the_record_appendix_e_names(
    postgres: PostgresUrls, before_dg6: Conn
):
    conn = before_dg6
    _change(conn, "chg_waiting", tried=False)
    _change(conn, "chg_tried", tried=True)
    _fix(conn, "fix_waiting", yes=False, testing=False)
    _fix(conn, "fix_approved", yes=True, testing=False)
    _fix(conn, "fix_testing", yes=True, testing=True)

    upgrade("builder", postgres.owner)

    records = _records(conn)
    assert records["chg_waiting"] == waiting("chg_waiting", "alice")
    assert records["chg_tried"] == moved("chg_tried", "alice")
    assert records["fix_waiting"] == waiting("fix_waiting", "alice")
    assert records["fix_approved"] == (
        "dep_fix_approved",
        "uc_fix_approved",
        2,
        "dg2",
        "approved",
        "alice",
        SENT,
        "asked",
        "ap_fix_approved",
        "bob",
        None,
        None,
        None,
        None,
        None,
        False,
    ), "held for a press: no next step until someone presses Deploy to live"
    assert records["fix_testing"] == moved("fix_testing", "carol"), "the person who pressed"
    assert len(records) == 5

    pressed, waited = ("pressed", "alice", "builder 0039"), ("waiting", None, None)
    approved = ("approved", "bob", "builder 0039")
    assert _steps(conn, "dep_chg_waiting") == [pressed, waited]
    assert _steps(conn, "dep_chg_tried") == [pressed, waited, approved, ("moved", None, None)]
    assert _steps(conn, "dep_fix_waiting") == [pressed, waited]
    assert _steps(conn, "dep_fix_approved") == [pressed, waited, approved]
    assert _steps(conn, "dep_fix_testing") == [
        ("pressed", "carol", "builder 0039"),
        waited,
        approved,
        ("moved", None, None),
    ]

    steps = conn.execute("SELECT count(*) FROM builder.deploy_steps").fetchone()
    conn.execute(CHANGES)
    conn.execute(FIXES)

    assert _records(conn) == records, "running the rules again adds nothing"
    assert conn.execute("SELECT count(*) FROM builder.deploy_steps").fetchone() == steps


def test_a_change_or_fix_that_is_over_or_never_sent_gets_no_record(
    postgres: PostgresUrls, before_dg6: Conn
):
    conn = before_dg6
    _change(conn, "chg_live", tried=True)
    conn.execute(
        "UPDATE builder.changes SET live_at = %s, live_version = 2 WHERE change_id = 'chg_live'",
        (NOW,),
    )
    _fix(conn, "fix_dropped", yes=False, testing=False)
    conn.execute(
        "UPDATE builder.fixes SET dropped_at = %s, dropped_why = 'declined'"
        " WHERE fix_id = 'fix_dropped'",
        (NOW,),
    )
    _fix(conn, "fix_drafting", yes=False, testing=False)
    conn.execute(
        "UPDATE builder.fixes SET proposed_at = NULL, approval_id = NULL"
        " WHERE fix_id = 'fix_drafting'"
    )

    upgrade("builder", postgres.owner)

    assert _records(conn) == {}
