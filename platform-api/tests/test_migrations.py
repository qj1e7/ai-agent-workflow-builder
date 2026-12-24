import json
from datetime import timedelta

import psycopg
import pytest
from psycopg.types.json import Jsonb

from platform_api.bootstrap import OLD_RUN_WORKFLOW
from platform_api.db import Database
from platform_api.migrations import downgrade, upgrade
from platform_api.orchestration import WatchlistTask
from platform_api.orchestration.approvals import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
)
from platform_api.orchestration.dispatch import PRACTICE, MessageRef
from platform_api.orchestration.questions import insert_question, load_questions_for
from platform_api.orchestration.runs import Pending
from platform_api.orchestration.store import RunRecord, Store
from platform_api.orchestration.teams_flows import mark_of
from platform_api.orchestration.teams_posts import flow_identity
from platform_api.orchestration.write_actions import Proposal, WriteAction, digest
from platform_api.practice_jira import PracticeJira
from platform_api.shared import ApprovalId, ProposalId, RunId, UserId
from tests.conftest import PostgresUrls
from tests.support import NOW, SPEC

pytestmark = pytest.mark.anyio

OLD_STARTER_CARD = "crd_release_checker"


async def test_a_watchlist_run_survives_a_downgrade_to_0002_and_back(
    postgres: PostgresUrls, db: Database
):
    async with db.transaction("orchestration") as uow:
        pending = Pending(RunId("run_new"), 1, None, NOW)
        record = RunRecord(RunId("run_new"), SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await Store().insert_run(uow, record, "key-new")
    downgrade("orchestration", postgres.owner, "0002")
    upgrade("orchestration", postgres.owner)
    async with db.transaction("orchestration") as uow:
        loaded = await Store().load_run(uow, RunId("run_new"))
    assert loaded is not None and loaded.spec == SPEC


async def test_the_card_tables_come_and_go_with_migration_0003_and_belong_to_the_builder(
    postgres: PostgresUrls,
):
    tables = ("cards", "card_versions", "use_case_cards")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:

        def present() -> list[str]:
            rows = conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = 'builder' AND table_name = ANY(%s) ORDER BY 1",
                (list(tables),),
            ).fetchall()
            return [r[0] for r in rows]

        assert present() == sorted(tables)
        downgrade("builder", postgres.owner, "0002")
        assert present() == []
        upgrade("builder", postgres.owner)
        assert present() == sorted(tables)

    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute("SELECT count(*) FROM builder.use_case_cards")
        builder.rollback()
    with (
        psycopg.connect(postgres.contexts.orchestration) as other,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        other.execute("SELECT count(*) FROM builder.cards")


def insert_run(owner_url: str, run_id: str, spec: dict[str, object]) -> None:
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.runs (run_id, use_case_id, idempotency_key, spec, "
            "started_by, started_at, updated_at, version, state, state_data, deadline_at, "
            "retried_by, carry_forward) VALUES (%s, %s, %s, %s, 'alice', %s, %s, 1, "
            "'AwaitingApproval', %s, NULL, '[]', NULL)",
            (
                run_id,
                SPEC.use_case_id,
                f"key-{run_id}",
                json.dumps(spec),
                NOW,
                NOW,
                json.dumps({"run_id": run_id, "proposal_id": "prp_old", "approval_id": "apr_old"}),
            ),
        )


def workflow_names(owner_url: str) -> tuple[str, list[tuple[str, str]]]:
    with psycopg.connect(owner_url) as conn:
        spec = conn.execute(
            "SELECT spec ->> 'workflow' FROM orchestration.runs WHERE run_id = 'run_waiting'"
        ).fetchone()
        outbox = conn.execute(
            "SELECT status, payload ->> 'workflow' FROM orchestration.outbox "
            "WHERE run_id = 'run_waiting' ORDER BY id"
        ).fetchall()
    assert spec is not None
    return str(spec[0]), [(str(status), str(name)) for status, name in outbox]


async def test_migration_0005_moves_waiting_runs_and_their_pending_legs_to_the_run_workflow(
    postgres: PostgresUrls, db: Database
):
    downgrade("orchestration", postgres.owner, "0004")
    task = SPEC.task
    assert isinstance(task, WatchlistTask)
    # A spec stored then had no expiry wait (ADR 0024 came later).
    old_spec = {k: v for k, v in SPEC.__dict__.items() if k != "expires_after"}
    old_spec["workflow"] = OLD_RUN_WORKFLOW
    old_spec["task"] = {
        "kind": "watchlist",
        "tag_pattern": task.tag_pattern,
        "software": [
            {
                "id": s.id,
                "name": s.name,
                "source": {"kind": "github", "ref": s.source.ref},
                "our_version": s.our_version,
                "open_ticket": None,
                "awaiting_approval": False,
            }
            for s in task.software
        ],
    }
    old_spec["bindings"] = {
        k: {"connector": b.connector, "operation": b.operation, "target": dict(b.target)}
        for k, b in SPEC.bindings.items()
    }
    old_spec["approval_policy"] = {"steps": [{"label": "Team approver", "eligible": {}}]}
    insert_run(postgres.owner, "run_waiting", old_spec)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        for status in ("pending", "sent"):
            conn.execute(
                "INSERT INTO orchestration.outbox (run_id, kind, payload, attempt, next_at, "
                "status, created_at) VALUES ('run_waiting', 'start_leg', %s, 0, %s, %s, %s)",
                (
                    json.dumps({"workflow": OLD_RUN_WORKFLOW, "leg": "act", "attempt": 1}),
                    NOW,
                    status,
                    NOW,
                ),
            )

    upgrade("orchestration", postgres.owner)
    assert workflow_names(postgres.owner) == (
        "run",
        [("pending", "run"), ("sent", OLD_RUN_WORKFLOW)],
    )
    async with db.transaction("orchestration") as uow:
        loaded = await Store().load_run(uow, RunId("run_waiting"))
    assert loaded is not None and loaded.spec.workflow == "run"

    downgrade("orchestration", postgres.owner, "0004")
    assert workflow_names(postgres.owner) == (
        OLD_RUN_WORKFLOW,
        [("pending", OLD_RUN_WORKFLOW), ("sent", OLD_RUN_WORKFLOW)],
    )
    upgrade("orchestration", postgres.owner)


def test_migration_0004_renames_the_starter_card_on_saved_agent_use_cases(
    postgres: PostgresUrls,
):
    downgrade("builder", postgres.owner, "0003")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM builder.use_case_cards")
        conn.execute("DELETE FROM builder.use_case_versions")
        conn.execute("DELETE FROM builder.use_cases")
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version) "
            "VALUES ('uc_cards', 'alice', %s, 1)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name, "
            "instruction, params, created_at) VALUES ('uc_cards', 1, 'agent_cards', 'n', 'i', "
            "'{}', %s)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO builder.use_case_cards (use_case_id, version, position, card_id, "
            "card_version, \"values\") VALUES ('uc_cards', 1, 0, %s, 1, '{}'), "
            "('uc_cards', 1, 1, 'crd_mine', 1, '{}')",
            (OLD_STARTER_CARD,),
        )

        def card_ids() -> list[str]:
            rows = conn.execute(
                "SELECT card_id FROM builder.use_case_cards ORDER BY position"
            ).fetchall()
            return [str(r[0]) for r in rows]

        upgrade("builder", postgres.owner)
        assert card_ids() == ["crd_version_checker", "crd_mine"]
        downgrade("builder", postgres.owner, "0003")
        assert card_ids() == [OLD_STARTER_CARD, "crd_mine"]
        upgrade("builder", postgres.owner)
        conn.execute("DELETE FROM builder.use_case_cards")


LIFECYCLE_COLUMNS = ["deleted_at", "deleted_by", "paused_at", "paused_by"]


def test_migration_0005_adds_the_lifecycle_and_drafts_and_stops_hard_deletes(
    postgres: PostgresUrls,
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:

        def lifecycle_columns() -> list[str]:
            rows = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = "
                "'builder' AND table_name = 'use_cases' AND column_name = ANY(%s) ORDER BY 1",
                (LIFECYCLE_COLUMNS,),
            ).fetchall()
            return [str(r[0]) for r in rows]

        def has_drafts() -> bool:
            row = conn.execute("SELECT to_regclass('builder.drafts') IS NOT NULL").fetchone()
            return bool(row and row[0])

        assert (lifecycle_columns(), has_drafts()) == (LIFECYCLE_COLUMNS, True)
        downgrade("builder", postgres.owner, "0004")
        assert (lifecycle_columns(), has_drafts()) == ([], False)
        conn.execute("DELETE FROM builder.use_case_versions")
        conn.execute("DELETE FROM builder.use_cases")
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version) "
            "VALUES ('uc_before', 'alice', %s, 1)",
            (NOW,),
        )
        upgrade("builder", postgres.owner)
        assert (lifecycle_columns(), has_drafts()) == (LIFECYCLE_COLUMNS, True)
        assert conn.execute(
            "SELECT paused_at, paused_by, deleted_at, deleted_by FROM builder.use_cases"
        ).fetchall() == [(None, None, None, None)]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE builder.use_cases SET paused_at = %s", (NOW,))

    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute("SELECT count(*) FROM builder.drafts")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("DELETE FROM builder.use_cases")
        builder.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("DELETE FROM builder.use_case_versions")
    with (
        psycopg.connect(postgres.contexts.orchestration) as other,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        other.execute("SELECT count(*) FROM builder.drafts")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM builder.use_cases")


def test_migration_0006_lets_a_draft_have_no_step_and_a_downgrade_gives_it_step_1(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO builder.drafts (author, draft_id, step, content, created_at, saved_at) "
        "VALUES ('alice', %s, %s, '{}', %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM builder.drafts")
        downgrade("builder", postgres.owner, "0005")
        with pytest.raises(psycopg.errors.NotNullViolation):
            conn.execute(insert, ("d-none", None, NOW, NOW))
        conn.execute(insert, ("d-old", 3, NOW, NOW))
        upgrade("builder", postgres.owner)
        conn.execute(insert, ("d-new", None, NOW, NOW))
        steps = conn.execute("SELECT draft_id, step FROM builder.drafts ORDER BY 1").fetchall()
        assert steps == [("d-new", None), ("d-old", 3)]
        downgrade("builder", postgres.owner, "0005")
        steps = conn.execute("SELECT draft_id, step FROM builder.drafts ORDER BY 1").fetchall()
        assert steps == [("d-new", 1), ("d-old", 3)]
        upgrade("builder", postgres.owner)
        conn.execute("DELETE FROM builder.drafts")


def test_migration_0007_keeps_team_requests_and_a_downgrade_drops_them(postgres: PostgresUrls):
    tables = ["team_request_replies", "team_requests"]

    def present(conn: psycopg.Connection) -> list[str]:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = 'builder' AND table_name = ANY(%s) ORDER BY 1",
            (tables,),
        ).fetchall()
        return [str(r[0]) for r in rows]

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert present(conn) == tables
        conn.execute(
            "INSERT INTO builder.team_requests (request_id, kind, about, note, asked_by,"
            " asked_by_name, asked_at, idempotency_key, teams_post) VALUES ('trq_1',"
            " 'ask_the_team', '{}', 'n', 'alice', 'Alice', now(), 'k', 'posted')"
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO builder.team_requests (request_id, kind, about, note, asked_by,"
                " asked_by_name, asked_at, idempotency_key, teams_post) VALUES ('trq_2',"
                " 'support', '{}', 'n', 'alice', 'Alice', now(), 'k', 'posted')"
            )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE builder.team_requests SET status = 'done'")
        downgrade("builder", postgres.owner, "0006")
        assert present(conn) == []
        upgrade("builder", postgres.owner)
        assert present(conn) == tables
        assert conn.execute("SELECT count(*) FROM builder.team_requests").fetchone() == (0,)
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute("SELECT count(*) FROM builder.team_request_replies")
        builder.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("DELETE FROM builder.team_requests")
        builder.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("UPDATE builder.team_requests SET note = 'changed'")
        builder.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("UPDATE builder.team_requests SET asked_by = 'bob'")


def test_migration_0008_adds_the_asker_seen_mark_and_a_downgrade_removes_it(
    postgres: PostgresUrls,
):
    def column_present(conn: psycopg.Connection) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name = 'team_requests' AND column_name = 'asker_seen_at'"
            ).fetchone()
            is not None
        )

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert column_present(conn)
        conn.execute("DELETE FROM builder.team_request_replies")
        conn.execute("DELETE FROM builder.team_requests")
        downgrade("builder", postgres.owner, "0007")
        assert not column_present(conn)
        conn.execute(
            "INSERT INTO builder.team_requests (request_id, kind, about, note, asked_by,"
            " asked_by_name, asked_at, idempotency_key, teams_post) VALUES ('trq_old',"
            " 'ask_the_team', '{}', 'n', 'alice', 'Alice', now(), 'k', 'posted')"
        )
        conn.execute(
            "INSERT INTO builder.team_request_replies (reply_id, request_id, replied_by,"
            " replied_by_name, replied_at, text, status) VALUES ('trr_old', 'trq_old', 'bob',"
            " 'Bob', now(), 'Done.', 'answered')"
        )
        conn.execute(
            "INSERT INTO builder.team_request_replies (reply_id, request_id, replied_by,"
            " replied_by_name, replied_at, text, status) VALUES ('trr_mine', 'trq_old', 'alice',"
            " 'Alice', now(), 'Thanks.', 'answered')"
        )
        upgrade("builder", postgres.owner)
        assert column_present(conn)
        [seen] = conn.execute(
            "SELECT asker_seen_at IS NOT NULL FROM builder.team_requests"
        ).fetchone() or [None]
        assert seen is True
        stored = conn.execute(
            "SELECT reply_id, status FROM builder.team_request_replies ORDER BY reply_id"
        ).fetchall()
        assert stored == [("trr_mine", "added"), ("trr_old", "answered")]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE builder.team_request_replies SET status = 'bogus'")
        downgrade("builder", postgres.owner, "0007")
        back = conn.execute(
            "SELECT status FROM builder.team_request_replies ORDER BY reply_id"
        ).fetchall()
        assert back == [("answered",), ("answered",)]
        upgrade("builder", postgres.owner)
        conn.execute("DELETE FROM builder.team_request_replies")
        conn.execute("DELETE FROM builder.team_requests")
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute("UPDATE builder.team_requests SET asker_seen_at = now()")
        builder.rollback()


def test_migration_0010_keeps_each_schedule_change_beside_its_version_and_a_downgrade_drops_it(
    postgres: PostgresUrls,
):
    def present(conn: psycopg.Connection) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = 'builder'"
                " AND table_name = 'use_case_version_changes'"
            ).fetchone()
            is not None
        )

    change = (
        "INSERT INTO builder.use_case_version_changes (use_case_id, version, changed_by, via,"
        " schedule_before, schedule_after, undid) VALUES ('uc_1', %s, 'alice', %s, NULL, '{}', %s)"
    )

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert present(conn)
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
            " VALUES ('uc_1', 'alice', now(), 2)"
        )
        for version in (1, 2):
            conn.execute(
                "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
                " instruction, params, created_at) VALUES ('uc_1', %s, 'agent_cards', 'n', 'i',"
                " '{}', now())",
                (version,),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(change, (3, "page", None))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(change, (2, "teams", None))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(change, (2, "page", 2))
        downgrade("builder", postgres.owner, "0009")
        assert not present(conn)
        upgrade("builder", postgres.owner)
        assert present(conn)
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute(change, (2, "chat", 1))
        assert builder.execute(
            "SELECT via, undid FROM builder.use_case_version_changes"
        ).fetchall() == [("chat", 1)]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("UPDATE builder.use_case_version_changes SET changed_by = 'bob'")
        builder.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("DELETE FROM builder.use_case_version_changes")
        builder.rollback()


def test_migration_0011_keeps_what_a_workflow_left_out_and_a_row_from_before_has_nothing(
    postgres: PostgresUrls,
):
    def column(conn: psycopg.Connection) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name = 'use_cases' AND column_name = 'left_out'"
            ).fetchone()
            is not None
        )

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0010")
        assert not column(conn)
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
            " VALUES ('uc_before', 'alice', now(), 1)"
        )
        upgrade("builder", postgres.owner)
        assert column(conn)
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out) VALUES ('uc_after', 'alice', now(), 1, %s)",
            (["colour them by team"],),
        )
        assert builder.execute(
            "SELECT use_case_id, left_out FROM builder.use_cases"
            " WHERE use_case_id IN ('uc_before', 'uc_after') ORDER BY use_case_id"
        ).fetchall() == [("uc_after", ["colour them by team"]), ("uc_before", [])]
        builder.commit()
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0010")
        assert not column(conn)
        assert conn.execute(
            "SELECT count(*) FROM builder.use_cases WHERE use_case_id IN ('uc_before', 'uc_after')"
        ).fetchone() == (2,)
        upgrade("builder", postgres.owner)


def test_migration_0006_adds_the_people_tables_and_folds_the_model_history_into_them(
    postgres: PostgresUrls,
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.settings_changes")
        conn.execute("DELETE FROM orchestration.confirmations")
        conn.execute("DELETE FROM orchestration.people")
        conn.execute(
            "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by, summary) "
            "VALUES (%s, 'model', 'alice', 'Alice turned on a model.'), "
            "(%s, 'people', 'deploy', 'The deploy put people on the list.')",
            (NOW, NOW),
        )

        def tables() -> list[str]:
            rows = conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = "
                "'orchestration' AND table_name IN ('people', 'confirmations', "
                "'settings_changes', 'model_setting_changes') ORDER BY 1"
            ).fetchall()
            return [r[0] for r in rows]

        assert tables() == ["confirmations", "people", "settings_changes"]
        downgrade("orchestration", postgres.owner, "0005")
        assert tables() == ["model_setting_changes"]
        old = conn.execute(
            "SELECT changed_by, summary FROM orchestration.model_setting_changes"
        ).fetchall()
        assert old == [("alice", "Alice turned on a model.")]
        upgrade("orchestration", postgres.owner)
        assert tables() == ["confirmations", "people", "settings_changes"]
        kept = conn.execute(
            "SELECT area, changed_by, summary FROM orchestration.settings_changes"
        ).fetchall()
        assert kept == [("model", "alice", "Alice turned on a model.")]
        assert conn.execute("SELECT count(*) FROM orchestration.people").fetchone() == (0,)

    with psycopg.connect(postgres.contexts.orchestration) as orchestration:
        orchestration.execute("SELECT count(*) FROM orchestration.people")
        orchestration.execute("LOCK TABLE orchestration.people IN SHARE ROW EXCLUSIVE MODE")
        orchestration.rollback()


def test_migration_0006_downgrade_keeps_a_waiting_address(postgres: PostgresUrls):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.model_setting")
        conn.execute(
            "INSERT INTO orchestration.model_setting (slot, provider, style, base_url, model, "
            "sealed_key, key_hint, test_seconds, saved_by, saved_by_name, saved_at) VALUES "
            "('pending', 'ai-gateway.ncs.example', 'openai', 'https://ai-gateway.ncs.example/v1', "
            "'ncs-llm-small', 'sealed', 'x7', 1.4, 'alice', 'Alice', %s)",
            (NOW,),
        )
        downgrade("orchestration", postgres.owner, "0005")
        try:
            kept = conn.execute("SELECT slot, model FROM orchestration.model_setting").fetchall()
            assert kept == [("pending", "ncs-llm-small")]
        finally:
            conn.execute("DELETE FROM orchestration.model_setting")
            upgrade("orchestration", postgres.owner)


async def test_migration_0007_keeps_the_newest_version_beside_a_problem_and_back(
    postgres: PostgresUrls, db: Database
):
    async with db.transaction("orchestration") as uow:
        pending = Pending(RunId("run_kept"), 1, None, NOW)
        record = RunRecord(RunId("run_kept"), SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await Store().insert_run(uow, record, "key-kept")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.software_checks (use_case_id, software_id, run_id, "
            "checked_at, newest_version, newest_at, problem) VALUES "
            "('uc_1', 'sw_kept', 'run_kept', %s, '1.2.0', %s, 'GitHub answered 503.')",
            (NOW, NOW),
        )
        downgrade("orchestration", postgres.owner, "0006")
        try:
            old = conn.execute(
                "SELECT newest_version, problem FROM orchestration.software_checks"
            ).fetchall()
            assert old == [(None, "GitHub answered 503.")]
            conn.execute(
                "INSERT INTO orchestration.software_checks (use_case_id, software_id, run_id, "
                "checked_at, newest_version, problem) VALUES "
                "('uc_1', 'sw_read', 'run_kept', %s, '2.0.0', NULL)",
                (NOW,),
            )
        finally:
            upgrade("orchestration", postgres.owner)
        read = conn.execute(
            "SELECT newest_version, newest_at FROM orchestration.software_checks "
            "WHERE software_id = 'sw_read'"
        ).fetchall()
        assert read == [("2.0.0", NOW)]


def test_migration_0008_lets_a_schedule_run_on_weekdays_and_a_downgrade_drops_those(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO orchestration.schedules (use_case_id, day, at, time_zone, owner_id, "
        "owner_name, saved_at) VALUES (%s, %s, '15:00', 'Asia/Singapore', 'alice', 'Alice', %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(insert, ("uc_weekdays", "weekdays", NOW))
        conn.execute(insert, ("uc_monday", "monday", NOW))
        downgrade("orchestration", postgres.owner, "0007")
        try:
            days = conn.execute("SELECT day FROM orchestration.schedules").fetchall()
            assert days == [("monday",)]
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(insert, ("uc_again", "weekdays", NOW))
        finally:
            upgrade("orchestration", postgres.owner)
        conn.execute(insert, ("uc_again", "weekdays", NOW))


async def test_migration_0010_records_each_old_practice_ticket_as_the_write_that_made_it(
    postgres: PostgresUrls, db: Database
):
    downgrade("orchestration", postgres.owner, "0009")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.mock_jira_tickets (key, number, project, title, body, "
            "created_at, run_id, proposal_id, idempotency_key) VALUES ('MOCK-7', 7, 'MOCK', 't', "
            "'b', now(), 'run_old', 'prp_old', 'run_old/prp_old/0')"
        )
    upgrade("orchestration", postgres.owner)
    with psycopg.connect(postgres.owner) as conn:
        row = conn.execute(
            "SELECT ticket_key FROM orchestration.jira_writes WHERE idempotency_key = %s",
            ("run_old/prp_old/0",),
        ).fetchone()
    assert row is not None and row[0] == "MOCK-7"


async def test_migration_0012_gives_each_practice_ticket_a_last_update_and_goes_back(
    postgres: PostgresUrls,
):
    downgrade("orchestration", postgres.owner, "0011")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.mock_jira_tickets (key, number, project, title, body, "
            "created_at, done_at, status) VALUES "
            "('OLD-901', 901, 'OLD', 'open', '', '2026-11-01T01:00Z', NULL, 'To Do'), "
            "('OLD-902', 902, 'OLD', 'done', '', '2026-11-01T01:00Z', '2026-11-03T05:00Z', 'Done')"
        )
        upgrade("orchestration", postgres.owner)
        rows = conn.execute(
            "SELECT key, updated_at, assignee FROM orchestration.mock_jira_tickets "
            "WHERE project = 'OLD' ORDER BY key"
        ).fetchall()
        assert [(r[0], r[1].isoformat(), r[2]) for r in rows] == [
            ("OLD-901", "2026-11-01T01:00:00+00:00", None),
            ("OLD-902", "2026-11-03T05:00:00+00:00", None),
        ]
        downgrade("orchestration", postgres.owner, "0011")
        try:
            columns = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = "
                "'orchestration' AND table_name = 'mock_jira_tickets'"
            ).fetchall()
            assert {"updated_at", "assignee"}.isdisjoint(c[0] for c in columns)
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.mock_jira_tickets WHERE project = 'OLD'")


async def test_code_from_before_0012_still_makes_a_practice_ticket_after_it(
    postgres: PostgresUrls, db: Database
):
    with psycopg.connect(postgres.contexts.orchestration, autocommit=True) as conn:
        written = conn.execute("SELECT now()").fetchone()
        assert written is not None
        conn.execute(
            "INSERT INTO orchestration.mock_jira_tickets "
            "(key, number, project, title, body, created_at, run_id, proposal_id, "
            "labels, issue_type, creator) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            ("MOCK-1", 1, "MOCK", "Made after a revert", "", NOW, None, None, [], "Task", None),
        )
    ticket = await PracticeJira(db, "token", "http://localhost:8080").get("MOCK-1")
    assert ticket is not None and ticket.assignee is None
    assert ticket.updated_at >= written[0]


def test_migration_0013_adds_the_connection_checks_and_a_downgrade_drops_them(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO orchestration.connection_checks (connection, identity, state, checked_at) "
        "VALUES (%s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.connection_checks")
        conn.execute(insert, ("jira", "practice", "working", NOW))
        conn.execute(insert, ("jira", "jira:0123456789abcdef", "needs_attention", NOW))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("email", "practice", "working", NOW))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("github", "github", "fine", NOW))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("teams", "practice", "not_checked", NOW))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(insert, ("jira", "practice", "working", NOW))
        downgrade("orchestration", postgres.owner, "0012")
        try:
            gone = conn.execute("SELECT to_regclass('orchestration.connection_checks')").fetchone()
            assert gone == (None,)
        finally:
            upgrade("orchestration", postgres.owner)
        kept = conn.execute("SELECT count(*) FROM orchestration.connection_checks").fetchone()
        assert kept == (0,)

    with psycopg.connect(postgres.contexts.orchestration) as orchestration:
        orchestration.execute(insert, ("model", "model", "not_set_up", NOW))
        orchestration.rollback()
    with (
        psycopg.connect(postgres.contexts.builder) as builder,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        builder.execute("SELECT * FROM orchestration.connection_checks")


def test_migration_0022_keeps_confluences_checks_and_a_downgrade_drops_only_those(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO orchestration.connection_checks (connection, identity, state, checked_at) "
        "VALUES (%s, %s, %s, %s)"
    )
    count = "SELECT connection, count(*) FROM orchestration.connection_checks GROUP BY 1"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.connection_checks")
        conn.execute(insert, ("jira", "practice", "working", NOW))
        conn.execute(insert, ("confluence", "confluence:0123456789abcdef", "working", NOW))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("sharepoint", "sharepoint", "working", NOW))
        downgrade("orchestration", postgres.owner, "0021")
        try:
            assert dict(conn.execute(count).fetchall()) == {"jira": 1}
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(insert, ("confluence", "confluence:0", "working", NOW))
        finally:
            upgrade("orchestration", postgres.owner)
        conn.execute("DELETE FROM orchestration.connection_checks")


async def test_migration_0014_keeps_each_posts_channel_and_a_webhook_post_from_before_matches_none(
    postgres: PostgresUrls, db: Database
):
    store = Store()
    sent = {ApprovalId("apr_practice"): "practice", ApprovalId("apr_webhook"): "teams_workflows"}
    async with db.transaction("orchestration") as uow:
        pending = Pending(RunId("run_old"), 1, None, NOW)
        record = RunRecord(RunId("run_old"), SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await store.insert_run(uow, record, "key-old")
        for approval_id in sent:
            action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "t"})
            proposal = Proposal(
                ProposalId(f"prp_{approval_id}"), RunId("run_old"), (action,), digest((action,))
            )
            await store.insert_proposal(uow, proposal)
            await store.insert_approval(
                uow,
                ApprovalRequest(
                    approval_id,
                    RunId("run_old"),
                    proposal.id,
                    proposal.digest,
                    ApprovalPolicy((ApprovalStep("Team approver", AnyApprover()),)),
                    frozenset({SPEC.owner}),
                ),
            )
    downgrade("orchestration", postgres.owner, "0013")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        for approval_id, adapter in sent.items():
            conn.execute(
                "INSERT INTO orchestration.approval_messages "
                "(approval_id, channel, message_id, adapter, posted_at) "
                "VALUES (%s, 'CODESparks Ops', %s, %s, %s)",
                (approval_id, f"m-{approval_id}", adapter, NOW),
            )
    upgrade("orchestration", postgres.owner)
    identity = flow_identity(mark_of("https://teams.example/hook?sig=s"))
    async with db.transaction("orchestration") as uow:
        practice = await store.message_ref(uow, ApprovalId("apr_practice"))
        posted = await store.message_ref(uow, ApprovalId("apr_webhook"))
        await store.save_message_ref(
            uow, ApprovalId("apr_webhook"), MessageRef("CODESparks Ops", "m-new", identity)
        )
    assert practice is not None and practice.identity == PRACTICE
    assert posted is not None and posted.identity not in (PRACTICE, identity)

    downgrade("orchestration", postgres.owner, "0013")
    try:
        with psycopg.connect(postgres.owner) as conn:
            rows = conn.execute(
                "SELECT approval_id, adapter FROM orchestration.approval_messages ORDER BY 1"
            ).fetchall()
        assert rows == [("apr_practice", "practice"), ("apr_webhook", "teams_workflows")]
    finally:
        upgrade("orchestration", postgres.owner)


async def test_migration_0015_keeps_what_github_said_about_the_address_and_back(
    postgres: PostgresUrls, db: Database
):
    async with db.transaction("orchestration") as uow:
        pending = Pending(RunId("run_addr"), 1, None, NOW)
        record = RunRecord(RunId("run_addr"), SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await Store().insert_run(uow, record, "key-addr")
    insert = (
        "INSERT INTO orchestration.software_checks (use_case_id, software_id, run_id, "
        "checked_at, newest_version, newest_at, problem, full_name, not_found) "
        "VALUES ('uc_1', %s, 'run_addr', %s, %s, %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("orchestration", postgres.owner, "0014")
        conn.execute(
            "INSERT INTO orchestration.software_checks (use_case_id, software_id, run_id, "
            "checked_at, newest_version, newest_at) VALUES ('uc_1', 'sw_old', 'run_addr', %s, "
            "'1.0.0', %s)",
            (NOW, NOW),
        )
        upgrade("orchestration", postgres.owner)
        before = conn.execute(
            "SELECT full_name, not_found FROM orchestration.software_checks "
            "WHERE software_id = 'sw_old'"
        ).fetchone()
        assert before == (None, False), "a row from before says nothing about the address"
        conn.execute(insert, ("sw_moved", NOW, "2.0.0", NOW, None, "fastapi/fastapi", False))
        conn.execute(insert, ("sw_lost", NOW, None, None, "GitHub answered 404.", None, True))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("sw_bad", NOW, "2.0.0", NOW, None, None, True))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, ("sw_bad2", NOW, None, None, "404", "a/b", True))
        downgrade("orchestration", postgres.owner, "0014")
        try:
            columns = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE "
                "table_schema = 'orchestration' AND table_name = 'software_checks'"
            ).fetchall()
            assert ("full_name",) not in columns and ("not_found",) not in columns
        finally:
            upgrade("orchestration", postgres.owner)


async def test_migration_0016_keeps_each_tickets_jira_site_and_a_row_from_before_has_none(
    postgres: PostgresUrls, db: Database
):
    run_id, proposal_id = RunId("run_site"), ProposalId("prp_site")
    action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "t"})
    async with db.transaction("orchestration") as uow:
        pending = Pending(run_id, 1, None, NOW)
        record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await Store().insert_run(uow, record, "key-site")
        await Store().insert_proposal(
            uow, Proposal(proposal_id, run_id, (action, action), digest((action, action)))
        )
    insert = (
        "INSERT INTO orchestration.proposed_tickets (proposal_id, action_index, run_id, "
        "use_case_id, software_id, version, status, ticket_key) "
        "VALUES (%s, %s, %s, 'uc_1', 'sw_1', '1.0.0', 'written', 'MOCK-1')"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("orchestration", postgres.owner, "0015")
        conn.execute(insert, (proposal_id, 0, run_id))
        conn.execute(
            "INSERT INTO orchestration.our_versions (use_case_id, software_id, version, source, "
            "learned_at, ticket_key) VALUES ('uc_1', 'sw_1', '1.0.0', 'ticket_done', %s, 'MOCK-1')",
            (NOW,),
        )
        upgrade("orchestration", postgres.owner)
        assert conn.execute(
            "SELECT ticket_key, site FROM orchestration.our_versions"
        ).fetchall() == [("MOCK-1", None)]
        conn.execute(
            "INSERT INTO orchestration.proposed_tickets (proposal_id, action_index, run_id, "
            "use_case_id, software_id, version, status, ticket_key, site) "
            "VALUES (%s, 1, %s, 'uc_1', 'sw_1', '1.0.0', 'written', 'MOCK-2', 'practice')",
            (proposal_id, run_id),
        )
        sites = conn.execute(
            "SELECT ticket_key, site FROM orchestration.proposed_tickets ORDER BY action_index"
        ).fetchall()
        assert sites == [("MOCK-1", None), ("MOCK-2", "practice")], "no row is filled in"
        downgrade("orchestration", postgres.owner, "0015")
        try:
            for table in ("proposed_tickets", "our_versions"):
                columns = conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE "
                    "table_schema = 'orchestration' AND table_name = %s",
                    (table,),
                ).fetchall()
                assert ("site",) not in columns, table
            assert conn.execute(
                "SELECT count(*) FROM orchestration.proposed_tickets"
            ).fetchone() == (2,)
        finally:
            upgrade("orchestration", postgres.owner)


async def test_migration_0017_keeps_a_reason_only_on_a_decline_and_a_decision_from_before_has_none(
    postgres: PostgresUrls, db: Database
):
    store = Store()
    approval_id, run_id = ApprovalId("apr_reason"), RunId("run_reason")
    two = ApprovalPolicy(
        (ApprovalStep("First", AnyApprover()), ApprovalStep("Second", AnyApprover()))
    )
    async with db.transaction("orchestration") as uow:
        pending = Pending(run_id, 1, None, NOW)
        record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await store.insert_run(uow, record, "key-reason")
        action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "t"})
        proposal = Proposal(ProposalId("prp_reason"), run_id, (action,), digest((action,)))
        await store.insert_proposal(uow, proposal)
        await store.insert_approval(
            uow,
            ApprovalRequest(
                approval_id, run_id, proposal.id, proposal.digest, two, frozenset({SPEC.owner})
            ),
        )
    insert = (
        "INSERT INTO orchestration.approval_decisions (approval_id, step_index, decided_by, "
        "verdict, seen_digest, decided_at{}) VALUES (%s, %s, 'bob', %s, 'd', %s{})"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("orchestration", postgres.owner, "0016")
        conn.execute(insert.format("", ""), (approval_id, 0, "approve", NOW))
        upgrade("orchestration", postgres.owner)
        with_reason = insert.format(", reason", ", %s")
        for verdict, reason in (
            ("approve", "Wrong version"),
            ("decline", ""),
            ("decline", "x" * 201),
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(with_reason, (approval_id, 1, verdict, NOW, reason))
        conn.execute(with_reason, (approval_id, 1, "decline", NOW, "Wrong version"))
        rows = conn.execute(
            "SELECT step_index, verdict, reason FROM orchestration.approval_decisions "
            "WHERE approval_id = %s ORDER BY step_index",
            (approval_id,),
        ).fetchall()
        assert rows == [(0, "approve", None), (1, "decline", "Wrong version")]
        downgrade("orchestration", postgres.owner, "0016")
        try:
            columns = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE "
                "table_schema = 'orchestration' AND table_name = 'approval_decisions'"
            ).fetchall()
            assert ("reason",) not in columns
            assert conn.execute(
                "SELECT count(*) FROM orchestration.approval_decisions WHERE approval_id = %s",
                (approval_id,),
            ).fetchone() == (2,), "a downgrade keeps the decisions"
        finally:
            upgrade("orchestration", postgres.owner)
    async with db.transaction("orchestration") as uow:
        loaded = await store.load_decisions(uow, approval_id)
    assert [(d.step_index, d.reason) for d in loaded] == [(0, None), (1, None)]


async def test_migration_0018_keeps_questions_with_whole_answers_and_a_downgrade_drops_them(
    postgres: PostgresUrls, db: Database
):
    store = Store()
    approval_id, run_id = ApprovalId("apr_question"), RunId("run_question")
    async with db.transaction("orchestration") as uow:
        pending = Pending(run_id, 1, None, NOW)
        record = RunRecord(run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None)
        await store.insert_run(uow, record, "key-question")
        action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "t"})
        proposal = Proposal(ProposalId("prp_question"), run_id, (action,), digest((action,)))
        await store.insert_proposal(uow, proposal)
        await store.insert_approval(
            uow,
            ApprovalRequest(
                approval_id,
                run_id,
                proposal.id,
                proposal.digest,
                SPEC.approval_policy,
                frozenset({SPEC.owner}),
            ),
        )
        asked = await insert_question(uow, approval_id, UserId("bob"), "Is it urgent?", "k1")
    insert = (
        "INSERT INTO orchestration.approval_questions (question_id, approval_id, asked_by, "
        "asked_at, text, idempotency_key, answer, answered_by, answered_at) "
        "VALUES (%s, %s, 'bob', %s, %s, %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        for question_id, text, answer, by, at in (
            ("q_empty", "", None, None, None),
            ("q_long", "x" * 1001, None, None, None),
            ("q_no_one_answered", "Is it?", "Yes", None, None),
            ("q_no_time", "Is it?", "Yes", "alice", None),
            ("q_no_words", "Is it?", None, "alice", NOW),
            ("q_empty_answer", "Is it?", "", "alice", NOW),
            ("q_long_answer", "Is it?", "x" * 1001, "alice", NOW),
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    insert, (question_id, approval_id, NOW, text, question_id, answer, by, at)
                )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(insert, ("q_again", approval_id, NOW, "Again?", "k1", None, None, None))
        downgrade("orchestration", postgres.owner, "0017")
        try:
            assert conn.execute(
                "SELECT to_regclass('orchestration.approval_questions')"
            ).fetchone() == (None,)
            assert conn.execute(
                "SELECT count(*) FROM orchestration.approval_requests WHERE approval_id = %s",
                (approval_id,),
            ).fetchone() == (1,), "a downgrade keeps the request"
        finally:
            upgrade("orchestration", postgres.owner)
    async with db.transaction("orchestration") as uow:
        assert await load_questions_for(uow, [approval_id]) == {}, "the table starts empty again"
    assert asked.answer is None


def test_migration_0012_leaves_every_workflow_from_before_on_and_a_downgrade_pauses_a_draft(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
        " VALUES (%s, 'alice', %s, 1)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0011")
        conn.execute(insert, ("uc_before", NOW))
        upgrade("builder", postgres.owner)
        conn.execute(insert, ("uc_draft", NOW))
        conn.execute("UPDATE builder.use_cases SET draft = true WHERE use_case_id = 'uc_draft'")
        assert conn.execute(
            "SELECT use_case_id, draft FROM builder.use_cases"
            " WHERE use_case_id IN ('uc_before', 'uc_draft') ORDER BY use_case_id"
        ).fetchall() == [("uc_before", False), ("uc_draft", True)]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "UPDATE builder.use_cases SET paused_at = now(), paused_by = 'alice'"
                " WHERE use_case_id = 'uc_draft'"
            )
        downgrade("builder", postgres.owner, "0011")
        try:
            assert conn.execute(
                "SELECT use_case_id, paused_at, paused_by FROM builder.use_cases"
                " WHERE use_case_id IN ('uc_before', 'uc_draft') ORDER BY use_case_id"
            ).fetchall() == [("uc_before", None, None), ("uc_draft", NOW, "alice")]
        finally:
            upgrade("builder", postgres.owner)


async def test_migration_0019_keeps_starts_links_and_node_calls_whole_and_a_downgrade_drops_them(
    postgres: PostgresUrls, db: Database
):
    store = Store()
    run_id = RunId("run_n8n")
    async with db.transaction("orchestration") as uow:
        pending = Pending(run_id, 1, None, NOW)
        record = RunRecord(
            run_id, SPEC, SPEC.owner, NOW, NOW, 1, pending, (), None, (UserId("dave"),)
        )
        await store.insert_run(uow, record, "key-n8n")
    start = (
        "INSERT INTO orchestration.starts (nonce, run_id, kind, n8n_workflow_id, issued_at, "
        "expires_at, used_at, used_by) VALUES (%s, %s, %s, 'wf1', %s, %s, %s, %s)"
    )
    call = (
        "INSERT INTO orchestration.node_calls (execution_id, node_name, run_id, kind, "
        "content_hash, attempts, outcome, call_id, claimed_at, status, answer, answered_at) "
        "VALUES ('41', %s, %s, %s, 'h', 1, %s, %s, %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(start, ("n_ok", run_id, "run_now", NOW, NOW, None, None))
        for nonce, kind, at, by in (
            ("n_kind", "later", None, None),
            ("n_no_execution", "run_now", NOW, None),
            ("n_no_time", "run_now", None, "41"),
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(start, (nonce, run_id, kind, NOW, NOW, at, by))
        refusal = '{"detail": "This start was already used."}'
        conn.execute(call, ("Read", run_id, "read", "working", "c1", NOW, None, None, None))
        conn.execute(call, ("Agent", None, "agent", "refused", "c2", NOW, 403, refusal, NOW))
        for node, run, kind, outcome, status, answer, at in (
            ("Odd", run_id, "loop", "working", None, None, None),
            ("No run", None, "read", "answered", None, '{"items": []}', NOW),
            ("No time", run_id, "agent", "answered", None, '{"items": []}', None),
            ("No answer", run_id, "agent", "answered", None, None, NOW),
            ("Status", run_id, "agent", "answered", 403, '{"items": []}', NOW),
            ("No status", run_id, "agent", "refused", None, refusal, NOW),
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(call, (node, run, kind, outcome, node, NOW, status, answer, at))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(call, ("Read", run_id, "read", "working", "c3", NOW, None, None, None))
        downgrade("orchestration", postgres.owner, "0018")
        try:
            for table in ("starts", "executions", "node_calls"):
                assert conn.execute(
                    "SELECT to_regclass(%s)", (f"orchestration.{table}",)
                ).fetchone() == (None,)
            assert conn.execute(
                "SELECT count(*) FROM orchestration.runs WHERE run_id = %s", (run_id,)
            ).fetchone() == (1,), "a downgrade keeps the run"
        finally:
            upgrade("orchestration", postgres.owner)
    async with db.transaction("orchestration") as uow:
        kept = await store.load_run(uow, run_id)
    assert kept is not None and kept.joined_by == (), "the joined people go with the downgrade"


def test_builder_migration_0014_puts_every_use_case_on_the_shared_run_and_back(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
        " VALUES (%s, 'alice', %s, 1)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0013")
        conn.execute(insert, ("uc_engine_before", NOW))
        upgrade("builder", postgres.owner)
        conn.execute(insert, ("uc_engine_own", NOW))
        conn.execute(
            "UPDATE builder.use_cases SET engine = 'own', n8n_workflow_id = 'wf_own'"
            " WHERE use_case_id = 'uc_engine_own'"
        )
        assert conn.execute(
            "SELECT use_case_id, engine FROM builder.use_cases"
            " WHERE use_case_id LIKE 'uc_engine_%' ORDER BY use_case_id"
        ).fetchall() == [("uc_engine_before", "shared_run"), ("uc_engine_own", "own")]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "UPDATE builder.use_cases SET engine = 'n8n' WHERE use_case_id = 'uc_engine_own'"
            )
        downgrade("builder", postgres.owner, "0013")
        try:
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name = 'use_cases' AND column_name = 'engine'"
            ).fetchone() == (0,)
        finally:
            upgrade("builder", postgres.owner)


def test_migration_0013_keeps_who_paused_or_resumed_a_workflow_and_from_where(
    postgres: PostgresUrls,
):
    def present(conn: psycopg.Connection) -> bool:
        return (
            conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema = 'builder'"
                " AND table_name = 'use_case_moves'"
            ).fetchone()
            is not None
        )

    moved = (
        "INSERT INTO builder.use_case_moves (use_case_id, move, moved_by, via, moved_at)"
        " VALUES ('uc_moved', %s, 'alice', %s, now())"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        assert present(conn)
        conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
            " VALUES ('uc_moved', 'alice', now(), 1)"
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(moved, ("delete", "chat"))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(moved, ("pause", "teams"))
        downgrade("builder", postgres.owner, "0012")
        assert not present(conn)
        upgrade("builder", postgres.owner)
        assert present(conn)
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute(moved, ("pause", "chat"))
        assert builder.execute(
            "SELECT move, moved_by, via FROM builder.use_case_moves"
        ).fetchall() == [("pause", "alice", "chat")]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            builder.execute("DELETE FROM builder.use_case_moves")
        builder.rollback()


async def test_migration_0020_keeps_a_request_from_before_without_expiry_and_a_wake_once(
    postgres: PostgresUrls, db: Database
):
    store = Store()
    run_id = RunId("run_wait")
    async with db.transaction("orchestration") as uow:
        record = RunRecord(
            run_id, SPEC, SPEC.owner, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
        )
        await store.insert_run(uow, record, "key-wait")
        action = WriteAction("jira", "create_ticket", {"project": "MOCK"}, {"title": "t"})
        proposal = Proposal(ProposalId("prp_wait"), run_id, (action,), digest((action,)))
        await store.insert_proposal(uow, proposal)
    policy = '{"steps": [{"label": "Team approver", "eligible": {}}]}'
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("orchestration", postgres.owner, "0019")
        conn.execute(
            "INSERT INTO orchestration.approval_requests (approval_id, run_id, proposal_id, "
            "digest, policy, parties, created_at) VALUES ('apr_before', %s, 'prp_wait', 'd', "
            "%s, '[]', %s)",
            (run_id, policy, NOW),
        )
        upgrade("orchestration", postgres.owner)
        update = "UPDATE orchestration.approval_requests SET {} WHERE approval_id = 'apr_before'"
        for change in (
            "ended = 'expired'",
            "ended = 'gone', ended_at = now()",
            "execution_id = '41'",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(update.format(change))
        wake = (
            "INSERT INTO orchestration.outbox (run_id, kind, payload, next_at, status, created_at, "
            "idempotency_key) VALUES (%s, 'wake', '{}', now(), 'pending', now(), 'wake:apr_before')"
        )
        conn.execute(wake, (run_id,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(wake, (run_id,))
        downgrade("orchestration", postgres.owner, "0019")
        try:
            columns = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = "
                "'orchestration' AND table_name IN ('approval_requests', 'outbox')"
            ).fetchall()
            assert not {("expires_at",), ("resume_url",), ("idempotency_key",)} & set(columns)
        finally:
            upgrade("orchestration", postgres.owner)
    async with db.transaction("orchestration") as uow:
        before = await store.load_approval(uow, ApprovalId("apr_before"))
        assert await store.held_wait(uow, ApprovalId("apr_before")) is None
    assert before is not None and (before.expires_at, before.ended) == (None, None)


def test_builder_migration_0015_keeps_each_own_workflow_and_each_version_s_n8n_record(
    postgres: PostgresUrls,
):
    insert = (
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
        " VALUES (%s, 'alice', %s, 1)"
    )
    version = (
        "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
        " instruction, params, created_at, n8n_version_id, grade, document)"
        " VALUES (%s, 1, 'agent_cards', 'n', 'i', '{}', %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        downgrade("builder", postgres.owner, "0014")
        conn.execute(insert, ("uc_n8n_before", NOW))
        upgrade("builder", postgres.owner)
        try:
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE builder.use_cases SET engine = 'own'"
                    " WHERE use_case_id = 'uc_n8n_before'"
                )
            conn.execute(insert, ("uc_n8n_own", NOW))
            conn.execute(
                "UPDATE builder.use_cases SET engine = 'own', n8n_workflow_id = 'wf1'"
                " WHERE use_case_id = 'uc_n8n_own'"
            )
            conn.execute(version, ("uc_n8n_own", NOW, "v1", "can_run", '{"nodes": []}'))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(version, ("uc_n8n_before", NOW, "v1", None, None))
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(
                    "UPDATE builder.use_cases SET n8n_workflow_id = 'wf1'"
                    " WHERE use_case_id = 'uc_n8n_before'"
                )
            downgrade("builder", postgres.owner, "0014")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND column_name IN ('n8n_workflow_id', 'n8n_version_id', 'document')"
            ).fetchone() == (0,)
        finally:
            conn.execute("DELETE FROM builder.use_case_versions WHERE use_case_id LIKE 'uc_n8n_%'")
            conn.execute("DELETE FROM builder.use_cases WHERE use_case_id LIKE 'uc_n8n_%'")
            upgrade("builder", postgres.owner)


async def test_migration_0021_keeps_one_practice_notice_per_block_of_a_run_and_goes_back(
    postgres: PostgresUrls, db: Database
):
    run_id = RunId("run_tell")
    async with db.transaction("orchestration") as uow:
        record = RunRecord(
            run_id, SPEC, SPEC.owner, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
        )
        await Store().insert_run(uow, record, "key-tell")
    notice = (
        "INSERT INTO orchestration.tell_practice_messages (id, ts, run_id, block, body) "
        "VALUES (%s, %s, %s, 'Tell you', '{}')"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(notice, ("tell_1", NOW, run_id))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(notice, ("tell_2", NOW, run_id))
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(notice, ("tell_3", NOW, "run_nobody"))
        downgrade("orchestration", postgres.owner, "0020")
        try:
            assert conn.execute(
                "SELECT to_regclass('orchestration.tell_practice_messages')"
            ).fetchone() == (None,)
        finally:
            upgrade("orchestration", postgres.owner)


def test_builder_migration_0022_keeps_each_revision_whole_and_goes_back(postgres: PostgresUrls):
    drafted = (
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES ('dw_m', 'alice', %s, 'uc_m')"
    )
    revision = (
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, finished_at, document, digest, said)"
        " VALUES ('dw_m', %s, 'alice', 'w', %s, %s, %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(drafted, (NOW,))
            conn.execute(revision, (1, NOW, "drafting", None, None, None, None))
            conn.execute(revision, (2, NOW, "drafted", NOW, '{"nodes": []}', "d", None))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(revision, (3, NOW, "drafted", NOW, None, None, None))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(revision, (3, NOW, "not_drafted", NOW, None, None, None))
            downgrade("builder", postgres.owner, "0021")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'builder'"
                " AND table_name LIKE 'drafted_%'"
            ).fetchone() == (0,)
        finally:
            upgrade("builder", postgres.owner)


def test_builder_migration_0023_says_how_each_revision_was_made_and_who_has_it_in_n8n(
    postgres: PostgresUrls,
):
    drafted = (
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES ('dw_n', 'alice', %s, 'uc_n')"
    )
    revision = (
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, made_by) VALUES ('dw_n', %s, 'alice', 'w', %s, 'drafting', %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(drafted, (NOW,))
            conn.execute(revision, (1, NOW, "drafter"))
            conn.execute(revision, (2, NOW, "answer"))
            conn.execute(revision, (3, NOW, "n8n"))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(revision, (4, NOW, "model"))
            assert conn.execute(
                "SELECT sources, notes FROM builder.drafted_revisions WHERE revision = 1"
            ).fetchone() == ({}, [])
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE builder.drafted_workflows SET in_n8n_id = 'wf1'"
                    " WHERE drafted_id = 'dw_n'"
                )
            conn.execute(
                "UPDATE builder.drafted_workflows SET in_n8n_id = 'wf1', in_n8n_by = 'alice',"
                " in_n8n_since = %s, in_n8n_revision = 3 WHERE drafted_id = 'dw_n'",
                (NOW,),
            )
            conn.execute("DELETE FROM builder.drafted_revisions WHERE drafted_id = 'dw_n'")
            downgrade("builder", postgres.owner, "0022")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name LIKE 'drafted_%'"
                " AND column_name IN ('made_by', 'sources', 'notes', 'in_n8n_id')"
            ).fetchone() == (0,)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_n'")


def test_migration_0029_keeps_set_up_approvals_apart_and_a_decline_says_why(
    postgres: PostgresUrls,
):
    request = (
        "INSERT INTO orchestration.setup_requests (approval_id, drafted_id, revision, digest,"
        " name, in_short, policy, parties, sent_by, created_at, expires_at)"
        " VALUES ('apr_m', 'dw_m', 1, 'd', 'n', 's', '[]', '[]', 'alice', %s, %s)"
    )
    decision = (
        "INSERT INTO orchestration.setup_decisions (approval_id, step_index, by, verdict,"
        " seen_digest, at, reason) VALUES ('apr_m', 0, 'bob', %s, 'd', %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(request, (NOW, NOW))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(decision, ("decline", NOW, None))
            conn.execute(decision, ("approve", NOW, None))
            conn.execute(
                "INSERT INTO orchestration.teams_stub_messages"
                " (id, ts, channel, text, link, run_id, approval_id)"
                " VALUES ('tm_m', %s, 'c', 't', '/setup-approvals/apr_m', NULL, 'apr_m')",
                (NOW,),
            )
            downgrade("orchestration", postgres.owner, "0028")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema ="
                " 'orchestration' AND table_name LIKE 'setup_%'"
            ).fetchone() == (0,)
        finally:
            upgrade("orchestration", postgres.owner)


def test_builder_migration_0029_keeps_where_each_revision_s_sandbox_copy_is_and_goes_back(
    postgres: PostgresUrls,
):
    drafted = (
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES ('dw_s', 'alice', %s, 'uc_s')"
    )
    revision = (
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, sandbox, sandbox_at, sandbox_workflow_id, sandbox_findings)"
        " VALUES ('dw_s', %s, 'alice', 'w', %s, 'drafting', %s, %s, %s, %s)"
    )
    said = Jsonb(["n8n says no"])
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(drafted, (NOW,))
            for number, kept in enumerate(
                [
                    (None, None, None, None),
                    ("building", NOW, None, None),
                    ("built", NOW, "wf1", None),
                    ("refused", NOW, None, said),
                    ("not_answered", NOW, "wf1", None),
                    ("removed", NOW, "wf1", None),
                ],
                start=1,
            ):
                conn.execute(revision, (number, NOW, *kept))
            for wrong in (
                ("built", NOW, None, None),
                ("refused", NOW, "wf1", said),
                ("refused", NOW, None, None),
                ("built", None, "wf1", None),
                ("building", NOW, None, said),
                (None, None, "wf1", None),
                (None, NOW, None, None),
                ("lost", NOW, None, None),
            ):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(revision, (9, NOW, *wrong))
            conn.execute(
                "UPDATE builder.drafted_workflows SET sandbox_sent_back = 4"
                " WHERE drafted_id = 'dw_s'"
            )
            downgrade("builder", postgres.owner, "0028")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name LIKE 'drafted_%' AND column_name LIKE 'sandbox%'"
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM builder.drafted_revisions WHERE drafted_id = 'dw_s'"
            ).fetchone() == (6,)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.drafted_revisions WHERE drafted_id = 'dw_s'")
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_s'")


def test_builder_migration_0031_marks_only_a_built_copy_to_move_back_and_goes_back(
    postgres: PostgresUrls,
):
    revision = (
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
        " started_at, state, sandbox, sandbox_at, sandbox_workflow_id, sandbox_move_back)"
        " VALUES ('dw_m', %s, 'alice', 'w', %s, 'drafting', %s, %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(
                "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
                " VALUES ('dw_m', 'alice', %s, 'uc_m')",
                (NOW,),
            )
            conn.execute(revision, (1, NOW, "built", NOW, "wf1", True))
            conn.execute(
                "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
                " started_at, state) VALUES ('dw_m', 2, 'alice', 'w', %s, 'drafting')",
                (NOW,),
            )
            for wrong in (("not_answered", NOW, "wf1", True), ("removed", NOW, "wf1", True)):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(revision, (9, NOW, *wrong))
            assert conn.execute(
                "SELECT revision, sandbox_move_back FROM builder.drafted_revisions"
                " WHERE drafted_id = 'dw_m' ORDER BY revision"
            ).fetchall() == [(1, True), (2, False)]
            downgrade("builder", postgres.owner, "0030")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND column_name = 'sandbox_move_back'"
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT sandbox, sandbox_workflow_id FROM builder.drafted_revisions"
                " WHERE drafted_id = 'dw_m' AND revision = 1"
            ).fetchone() == ("built", "wf1")
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.drafted_revisions WHERE drafted_id = 'dw_m'")
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_m'")


def test_builder_migration_0025_copies_one_try_for_each_digest_and_keeps_the_drafted_table(
    postgres: PostgresUrls,
):
    """The newest try of each digest is copied. builder.drafted_simulations stays in place,
    unused, because deleting it waits for the team lead's OK."""
    drafted = (
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES (%s, 'alice', %s, %s)"
    )
    tried = (
        "INSERT INTO builder.drafted_simulations (drafted_id, digest, revision, state,"
        " started_at, finished_at, said, again) VALUES (%s, %s, 1, 'not_run', %s, %s, %s, true)"
    )
    later = NOW + timedelta(minutes=1)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0024")
            conn.execute(drafted, ("dw_copy_a", NOW, "uc_copy_a"))
            conn.execute(drafted, ("dw_copy_b", NOW, "uc_copy_b"))
            conn.execute(tried, ("dw_copy_a", "d_shared", NOW, NOW, "older"))
            conn.execute(tried, ("dw_copy_b", "d_shared", later, later, "newer"))
            conn.execute(tried, ("dw_copy_a", "d_alone", NOW, NOW, "only"))
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT digest, said FROM builder.simulations WHERE digest LIKE 'd\\_%'"
                " ORDER BY digest"
            ).fetchall() == [("d_alone", "only"), ("d_shared", "newer")]
            assert conn.execute(
                "SELECT count(*) FROM builder.drafted_simulations WHERE drafted_id LIKE 'dw_copy_%'"
            ).fetchone() == (3,), "kept until the team lead says to drop it"
            downgrade("builder", postgres.owner, "0024")
            assert conn.execute("SELECT to_regclass('builder.simulations')").fetchone() == (None,)
            assert conn.execute(
                "SELECT count(*) FROM builder.drafted_simulations WHERE drafted_id LIKE 'dw_copy_%'"
            ).fetchone() == (3,)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.simulations WHERE digest LIKE 'd\\_%'")
            conn.execute(
                "DELETE FROM builder.drafted_simulations WHERE drafted_id LIKE 'dw_copy_%'"
            )
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id LIKE 'dw_copy_%'")


def test_orchestration_migration_0034_adds_the_approval_switch_on_and_its_history_area(
    postgres: PostgresUrls,
):
    change = (
        "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by, summary)"
        " VALUES (%s, 'approval', 'bob', 'Bob turned approval off.')"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("orchestration", postgres.owner, "0033")
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(change, (NOW,))
            upgrade("orchestration", postgres.owner)
            downgrade("orchestration", postgres.owner, "0049")
            assert conn.execute(
                "SELECT is_on, changed_by FROM orchestration.approval_switch"
            ).fetchall() == [(True, None)]
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute("UPDATE orchestration.approval_switch SET is_on = false")
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute("INSERT INTO orchestration.approval_switch (is_on) VALUES (true)")
            conn.execute(change, (NOW,))
            downgrade("orchestration", postgres.owner, "0033")
            assert conn.execute(
                "SELECT to_regclass('orchestration.approval_switch')"
            ).fetchone() == (None,)
            assert conn.execute(
                "SELECT count(*) FROM orchestration.settings_changes WHERE area = 'approval'"
            ).fetchone() == (0,)
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.settings_changes WHERE area = 'approval'")


def test_builder_migration_0057_goes_back_only_while_no_attempt_was_released(
    postgres: PostgresUrls,
):
    """Safety review of 111d7a669: going back past 0057 puts back one refinement for each
    version, which a released attempt breaks. The downgrade stops first, names the released
    rows and deletes nothing, since they are the audit log. With none released it goes back."""
    use_case = (
        "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
        " VALUES ('uc_rel', 'alice', %s, 1)"
    )
    change = (
        "INSERT INTO builder.changes (change_id, use_case_id, name, base_version, base_digest,"
        " opened_by, opened_at, copy_id) VALUES ('chg_rel', 'uc_rel', 'n', 1, 'd', 'alice', %s,"
        " 'copy_rel')"
    )
    drafted = (
        "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
        " VALUES ('dw_rel', 'alice', %s, 'uc_dw_rel')"
    )
    fix = (
        "INSERT INTO builder.change_refinements (fix_id, change_id, digest, asked_by, started_at,"
        " ends_by, handed_back_at, handed_back_why, replaced_at)"
        " VALUES (%s, 'chg_rel', 'd_rel', 'alice', %s, %s, %s, 'gave_up', %s)"
    )
    refinement = (
        "INSERT INTO builder.drafted_refinements (fix_id, drafted_id, revision, digest, asked_by,"
        " started_at, ends_by, handed_back_at, handed_back_why, replaced_at)"
        " VALUES (%s, 'dw_rel', 1, 'd_rel', 'alice', %s, %s, %s, 'gave_up', %s)"
    )
    later = NOW + timedelta(minutes=1)
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(use_case, (NOW,))
            conn.execute(change, (NOW,))
            conn.execute(drafted, (NOW,))
            conn.execute(fix, ("fix_rel_c1", NOW, NOW, NOW, later))
            conn.execute(fix, ("fix_rel_c2", later, later, later, None))
            conn.execute(refinement, ("fix_rel_d1", NOW, NOW, NOW, later))
            conn.execute(refinement, ("fix_rel_d2", later, later, later, None))

            with pytest.raises(Exception, match="one-way once an attempt was released") as gone:
                downgrade("builder", postgres.owner, "0056")

            said = str(gone.value)
            assert "replaced rows are the audit log" in said
            assert "fix_rel_c1" in said and "fix_rel_d1" in said
            assert "fix_rel_c2" not in said and "fix_rel_d2" not in said
            assert conn.execute("SELECT version_num FROM builder.alembic_version").fetchone() == (
                "0078",
            )
            assert conn.execute(
                "SELECT count(*) FROM builder.change_refinements WHERE fix_id LIKE 'fix_rel_%'"
            ).fetchone() == (2,)
            assert conn.execute(
                "SELECT count(*) FROM builder.drafted_refinements WHERE fix_id LIKE 'fix_rel_%'"
            ).fetchone() == (2,)

            conn.execute("DELETE FROM builder.change_refinements WHERE replaced_at IS NOT NULL")
            conn.execute("DELETE FROM builder.drafted_refinements WHERE replaced_at IS NOT NULL")
            downgrade("builder", postgres.owner, "0056")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND column_name = 'replaced_at'"
            ).fetchone() == (0,)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.change_refinements WHERE fix_id LIKE 'fix_rel_%'")
            conn.execute("DELETE FROM builder.drafted_refinements WHERE fix_id LIKE 'fix_rel_%'")
            conn.execute("DELETE FROM builder.changes WHERE change_id = 'chg_rel'")
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_rel'")
            conn.execute("DELETE FROM builder.use_cases WHERE use_case_id = 'uc_rel'")


def test_builder_migration_0060_reads_who_asked_a_fix_from_the_record_and_goes_back(
    postgres: PostgresUrls,
):
    """I15: each kept fix names who asked it, so the change's one asker column goes. Going back
    puts back the asker whose kept fix is the change's candidate, as 0056 kept it."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(
                "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version)"
                " VALUES ('uc_asked', 'alice', %s, 1)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
                " base_digest, opened_by, opened_at, copy_id, document, digest, grade, findings,"
                " read_back_at) VALUES ('chg_asked', 'uc_asked', 'n', 1, 'd', 'carol', %s,"
                " 'copy_asked', '{}', 'fixed', 'can_run', '[]', %s)",
                (NOW, NOW),
            )
            conn.execute(
                "INSERT INTO builder.change_refinements (fix_id, change_id, digest, asked_by,"
                " started_at, ends_by, refined_digest) VALUES ('fix_asked', 'chg_asked', 'd',"
                " 'alice', %s, %s, 'fixed')",
                (NOW, NOW),
            )

            downgrade("builder", postgres.owner, "0059")

            assert conn.execute(
                "SELECT refined_by FROM builder.changes WHERE change_id = 'chg_asked'"
            ).fetchone() == ("alice",)
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name = 'changes' AND column_name = 'refined_by'"
            ).fetchone() == (0,)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.change_refinements WHERE fix_id = 'fix_asked'")
            conn.execute("DELETE FROM builder.changes WHERE change_id = 'chg_asked'")
            conn.execute("DELETE FROM builder.use_cases WHERE use_case_id = 'uc_asked'")


def test_orchestration_migration_0047_adds_the_admin_role_off_and_a_downgrade_drops_it(
    postgres: PostgresUrls,
):
    def columns(conn: psycopg.Connection[tuple[object, ...]]) -> list[object]:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = "
            "'orchestration' AND table_name = 'people' AND column_name = 'is_admin'"
        ).fetchall()
        return [r[0] for r in rows]

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.people")
        try:
            downgrade("orchestration", postgres.owner, "0046")
            assert columns(conn) == []
            conn.execute(
                "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
                "added_by, added_at) VALUES ('carol', 'carol@example.test', 'Carol', true, "
                "false, 'deploy', %s)",
                (NOW,),
            )
            upgrade("orchestration", postgres.owner)
            assert columns(conn) == ["is_admin"]
            assert conn.execute("SELECT id, is_admin FROM orchestration.people").fetchall() == [
                ("carol", False)
            ]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.people")


def test_orchestration_migration_0048_adds_the_real_people_empty_and_a_downgrade_drops_them(
    postgres: PostgresUrls,
):
    def columns(conn: psycopg.Connection[tuple[object, ...]]) -> list[object]:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = "
            "'orchestration' AND table_name = 'settings_changes' AND column_name LIKE '%_real'"
            " ORDER BY column_name"
        ).fetchall()
        return [r[0] for r in rows]

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.settings_changes")
        try:
            downgrade("orchestration", postgres.owner, "0047")
            assert columns(conn) == []
            conn.execute(
                "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by,"
                " summary) VALUES (%s, 'people', 'alice', 'Alice added Dave.')",
                (NOW,),
            )
            upgrade("orchestration", postgres.owner)
            assert columns(conn) == ["changed_by_real", "confirmed_by_real"]
            assert conn.execute(
                "SELECT changed_by, changed_by_real, confirmed_by_real"
                " FROM orchestration.settings_changes"
            ).fetchall() == [("alice", None, None)]
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by,"
                    " summary, confirmed_by_real) VALUES (%s, 'people', 'alice', 'x', 'bob')",
                    (NOW,),
                )
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.settings_changes")


def test_orchestration_migration_0049_closes_every_waiting_confirmation_once(
    postgres: PostgresUrls,
):
    """The switch-over (ADR 0069, section 6): Admins confirm from now on, so each confirmation
    still waiting, asked by an Operator and meant for an Approver, is closed by the deploy."""
    tables = ("settings_changes", "confirmations", "model_setting", "approval_control", "people")

    def clear(conn: psycopg.Connection[tuple[object, ...]]) -> None:
        for table in tables:
            conn.execute(f"DELETE FROM orchestration.{table}")

    def history(conn: psycopg.Connection[tuple[object, ...]]) -> list[tuple[object, ...]]:
        return conn.execute(
            "SELECT area, changed_by, confirmation_id, summary FROM orchestration.settings_changes"
            " ORDER BY id"
        ).fetchall()

    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        clear(conn)
        try:
            downgrade("orchestration", postgres.owner, "0048")
            people = [
                ("alice", True, True),
                ("bob", False, True),
                ("carol", True, False),
                ("dave", False, False),
            ]
            for person, operator, approver in people:
                conn.execute(
                    "INSERT INTO orchestration.people (id, email, display, is_operator, "
                    "is_approver, added_by, added_at) VALUES (%s, %s, %s, %s, %s, 'deploy', %s)",
                    (person, f"{person}@example.test", person.title(), operator, approver, NOW),
                )
            asked = [
                ("cfm_dave", "approver", "dave", {"person_id": "dave", "role": "approver"}),
                ("cfm_model", "model_address", None, {"model": "m-small", "host": "gw.example"}),
                ("cfm_done", "approver", "carol", {"person_id": "carol", "role": "approver"}),
            ]
            for confirmation, kind, about, change in asked:
                conn.execute(
                    "INSERT INTO orchestration.confirmations (id, kind, about, change, digest, "
                    "asked_by, asked_at) VALUES (%s, %s, %s, %s, 'sha256:x', 'carol', %s)",
                    (confirmation, kind, about, Jsonb(change), NOW),
                )
            conn.execute(
                "UPDATE orchestration.confirmations SET decided_by = 'bob', decision = 'not_now',"
                " decided_at = %s WHERE id = 'cfm_done'",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO orchestration.model_setting (slot, provider, style, base_url, model,"
                " sealed_key, key_hint, test_seconds, saved_by, saved_by_name, saved_at) VALUES "
                "('pending', 'openai', 'openai', 'https://gw.example/v1', 'm-small', 'sealed', "
                "'…x', 1.0, 'carol', 'Carol', %s)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO orchestration.approval_switch (id, is_on, changed_by, changed_at) "
                "VALUES (true, false, 'bob', %s)",
                (NOW,),
            )
            upgrade("orchestration", postgres.owner)
            assert conn.execute(
                "SELECT id, decided_by, decision FROM orchestration.confirmations ORDER BY id"
            ).fetchall() == [
                ("cfm_dave", "deploy", "closed"),
                ("cfm_done", "bob", "not_now"),
                ("cfm_model", "deploy", "closed"),
            ]
            closed = [
                (
                    "people",
                    "deploy",
                    "cfm_dave",
                    "The deploy closed Carol’s request to make Dave an Approver, because Admins "
                    "now confirm setup changes. An Admin can ask again.",
                ),
                (
                    "model",
                    "deploy",
                    "cfm_model",
                    "The deploy closed Carol’s request to use m-small at gw.example, because "
                    "Admins now confirm setup changes. Its key was deleted.",
                ),
                (
                    "people",
                    "deploy",
                    None,
                    "Dave was removed from the list, because Dave has no other role.",
                ),
                (
                    "approval",
                    "deploy",
                    None,
                    "The deploy turned approval back on, because one Approver turned it off "
                    "under the old rules. Turning it off now takes two Admins.",
                ),
            ]
            assert history(conn) == closed
            assert conn.execute("SELECT slot FROM orchestration.model_setting").fetchall() == []
            assert conn.execute(
                "SELECT id FROM orchestration.people WHERE removed_at IS NOT NULL"
            ).fetchall() == [("dave",)]
            assert conn.execute(
                "SELECT choice, changed_by, confirmed_by FROM orchestration.approval_control"
            ).fetchall() == [("always_ask", None, None)], "one an Approver turned off alone is on"
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE orchestration.approval_control SET changed_by = NULL, "
                    "confirmed_by = 'alice', choice = 'always_ask'"
                )

            downgrade("orchestration", postgres.owner, "0048")
            upgrade("orchestration", postgres.owner)
            assert history(conn) == closed, "running the switch-over again changes nothing"
            assert conn.execute(
                "SELECT count(*) FROM orchestration.confirmations WHERE decided_at IS NULL"
            ).fetchall() == [(0,)]
        finally:
            upgrade("orchestration", postgres.owner)
            clear(conn)


def test_orchestration_migration_0050_keeps_on_and_off_and_a_waiting_request(
    postgres: PostgresUrls,
):
    """ADR 0070, section 1: On becomes Always ask, and Off stays Off with the two Admins it took.
    A request to turn approval off keeps waiting, under the digest its second Admin was shown."""
    read = "SELECT {} FROM orchestration.{}"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute("DELETE FROM orchestration.approval_control")
            conn.execute("DELETE FROM orchestration.confirmations")
            downgrade("orchestration", postgres.owner, "0049")
            for is_on, names, choice in (
                (True, (None, None, None), "always_ask"),
                (False, ("bob", NOW, "alice"), "off"),
            ):
                conn.execute("DELETE FROM orchestration.approval_switch")
                conn.execute(
                    "INSERT INTO orchestration.approval_switch (is_on, changed_by, changed_at,"
                    " confirmed_by) VALUES (%s, %s, %s, %s)",
                    (is_on, *names),
                )
                conn.execute("DELETE FROM orchestration.confirmations")
                conn.execute(
                    "INSERT INTO orchestration.confirmations (id, kind, change, digest, asked_by,"
                    " asked_at) VALUES ('cfm_off', 'approval_off', '{\"on\": false}',"
                    " 'sha256:seen', 'bob', %s)",
                    (NOW,),
                )
                upgrade("orchestration", postgres.owner)
                assert conn.execute(
                    read.format("choice, changed_by, confirmed_by", "approval_control")
                ).fetchall() == [(choice, names[0], names[2])]
                assert conn.execute(
                    read.format("kind, change, digest, decided_at", "confirmations")
                ).fetchall() == [("approval", {"choice": "off"}, "sha256:seen", None)]
                downgrade("orchestration", postgres.owner, "0049")
                assert conn.execute(read.format("is_on", "approval_switch")).fetchall() == [
                    (is_on,)
                ]
                assert conn.execute(read.format("kind, change", "confirmations")).fetchall() == [
                    ("approval_off", {"on": False})
                ]
            upgrade("orchestration", postgres.owner)
            conn.execute("UPDATE orchestration.approval_control SET choice = 'ask_by_risk'")
            conn.execute("DELETE FROM orchestration.confirmations")
            conn.execute(
                "INSERT INTO orchestration.confirmations (id, kind, change, digest, asked_by,"
                " asked_at) VALUES ('cfm_risk', 'approval', '{\"choice\": \"ask_by_risk\"}',"
                " 'sha256:seen', 'bob', %s)",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by,"
                " confirmation_id, summary) VALUES (%s, 'approval', 'bob', 'cfm_risk', 'Both.')",
                (NOW,),
            )
            downgrade("orchestration", postgres.owner, "0049")
            kept = "SELECT confirmation_id FROM orchestration.settings_changes WHERE summary = %s"
            assert conn.execute(kept, ("Both.",)).fetchall() == [(None,)], (
                "the history still says who chose it"
            )
            assert conn.execute(read.format("id", "confirmations")).fetchall() == []
            assert conn.execute(read.format("is_on", "approval_switch")).fetchall() == [(True,)], (
                "Ask by risk goes back to on, the safe side"
            )
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.settings_changes WHERE summary = 'Both.'")
            conn.execute("DELETE FROM orchestration.approval_control")
            conn.execute("DELETE FROM orchestration.confirmations")


def test_safety_a_downgrade_below_orchestration_migration_0053_keeps_who_downloaded(
    postgres: PostgresUrls,
):
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(
                "INSERT INTO orchestration.settings_changes (changed_at, area, changed_by,"
                " summary) VALUES (%s, 'downloads', 'alice', 'Alice downloaded it.')",
                (NOW,),
            )
            downgrade("orchestration", postgres.owner, "0052")
            assert conn.execute(
                "SELECT area, changed_by FROM orchestration.settings_changes"
                " WHERE summary = 'Alice downloaded it.'"
            ).fetchall() == [("approval", "alice")]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute(
                "DELETE FROM orchestration.settings_changes WHERE summary = 'Alice downloaded it.'"
            )


def test_orchestration_migration_0063_keeps_a_sign_in_s_secret_only_where_its_state_needs_it(
    postgres: PostgresUrls,
):
    made = (
        "INSERT INTO orchestration.sign_in_attempts (state_hash, provider, system, address,"
        " started_by, state, sealed, ends_at) VALUES ('h', 'atlassian', 'confluence',"
        " 'https://codesparks.atlassian.net', 'alice', %s, %s, now())"
    )
    there = (
        "SELECT to_regclass('orchestration.sign_in_attempts') IS NOT NULL,"
        " to_regclass('orchestration.sign_in_apps') IS NOT NULL"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            for state, sealed in (("open", None), ("asking", None), ("finishing", "x")):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(made, (state, sealed))
            conn.execute(made, ("open", "x"))
            downgrade("orchestration", postgres.owner, "0062")
            assert conn.execute(there).fetchone() == (False, False)
            upgrade("orchestration", postgres.owner)
            assert conn.execute(there).fetchone() == (True, True)
            rows = conn.execute("SELECT count(*) FROM orchestration.sign_in_attempts").fetchone()
            assert rows == (0,)
        finally:
            upgrade("orchestration", postgres.owner)


def test_orchestration_migration_0064_keeps_a_sign_in_and_tells_it_from_the_next(
    postgres: PostgresUrls,
):
    read = "SELECT sealed, sign_in_id, renewing_at FROM orchestration.system_sign_ins"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("orchestration", postgres.owner, "0063")
            conn.execute(
                "INSERT INTO orchestration.system_keys (id, system, kind, checked_at, source,"
                " added_at) VALUES ('wab-s-x', 'confluence', 'confluenceCloudOAuth2Api', now(),"
                " 'sign_in', now())"
            )
            conn.execute(
                "INSERT INTO orchestration.system_sign_ins (key_id, sealed, scopes, token_sealed,"
                " token_got_at, token_ends_at) VALUES ('wab-s-x', 's', '{}', 't', now(), now())"
            )
            upgrade("orchestration", postgres.owner)
            row = conn.execute(read).fetchone()
            assert row is not None and (row[0], row[2]) == ("s", None) and row[1]
            downgrade("orchestration", postgres.owner, "0063")
            kept = conn.execute("SELECT sealed FROM orchestration.system_sign_ins").fetchall()
            assert kept == [("s",)]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.system_sign_ins")
            conn.execute("DELETE FROM orchestration.system_keys")


def test_builder_migration_0068_gives_a_level_to_what_was_high_and_lets_only_reads_go_unasked(
    postgres: PostgresUrls,
):
    deletes = [{"because": "delete", "about": "Remove the old page"}]
    press = (
        "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
        " approval, {}) VALUES (%s, %s, %s, 'carol', now(), %s, {})"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0067")
            for deploy_id, risky in (("dep_high", deletes), ("dep_normal", []), ("dep_old", None)):
                conn.execute(
                    press.format("high_risk", "%s"),
                    (
                        deploy_id,
                        f"uc_{deploy_id}",
                        "withdrawn",
                        "asked",
                        None if risky is None else json.dumps(risky),
                    ),
                )
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT deploy_id, level, reasons, choice FROM builder.deploys ORDER BY deploy_id"
            ).fetchall() == [
                ("dep_high", "high", deletes, None),
                ("dep_normal", None, [], None),
                ("dep_old", None, None, None),
            ]
            columns, values = "choice, level, reasons", "%s, %s, '[]'"
            unasked = ("approval_not_needed", "not_needed")
            for choice, level in (
                ("ask_by_risk", "normal"),
                ("ask_by_risk", "high"),
                ("always_ask", "reads_and_reports"),
                (None, None),
            ):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(
                        press.format(columns, values), ("dep_x", "uc_x", *unasked, choice, level)
                    )
            conn.execute(
                press.format(columns, values),
                ("dep_reads", "uc_reads", *unasked, "ask_by_risk", "reads_and_reports"),
            )
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(
                    press.format(columns, values),
                    ("dep_two", "uc_reads", *unasked, "ask_by_risk", "reads_and_reports"),
                )
            downgrade("builder", postgres.owner, "0067")
            assert conn.execute(
                "SELECT state, approval, high_risk FROM builder.deploys"
                " WHERE deploy_id = 'dep_reads'"
            ).fetchall() == [("withdrawn", "before_adr_0061", [])]
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.deploys WHERE deploy_id LIKE 'dep_%'")


def test_builder_migration_0069_names_who_made_each_change_from_before(postgres: PostgresUrls):
    """ADR 0070, section 5. A change from before keeps its words, and names its person from them.
    Going back drops the usual number, which the code before can't read."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0068")
            conn.execute(
                "INSERT INTO builder.team_default_changes (key, value, changed_by, summary,"
                " changed_at) VALUES ('jira_project', 'OPS', 'alice',"
                " 'Alice Tan set the Jira project to OPS.', now())"
            )
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT changed_by_name, was, changed_by_real FROM builder.team_default_changes"
            ).fetchall() == [("Alice Tan", None, None)]
            conn.execute(
                "INSERT INTO builder.team_defaults (key, value) VALUES ('ask_above', '20')"
            )
            downgrade("builder", postgres.owner, "0068")
            assert conn.execute("SELECT key FROM builder.team_defaults").fetchall() == []
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "INSERT INTO builder.team_defaults (key, value) VALUES ('ask_above', '20')"
                )
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.team_default_changes")


def test_orchestration_migration_0058_counts_a_running_platform_from_its_last_load(
    postgres: PostgresUrls,
):
    """A platform that was up before this column has its daily checks late by the load it knew."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.engine_status")
        try:
            downgrade("orchestration", postgres.owner, "0057")
            conn.execute(
                "INSERT INTO orchestration.engine_status (id, loaded_at, ready, detail, workflows)"
                " VALUES (1, %s, true, '', '[]')",
                (NOW,),
            )
            upgrade("orchestration", postgres.owner)
            kept = "SELECT loaded_at, first_loaded_at FROM orchestration.engine_status"
            assert conn.execute(kept).fetchall() == [(NOW, NOW)]
            downgrade("orchestration", postgres.owner, "0057")
            assert conn.execute("SELECT loaded_at FROM orchestration.engine_status").fetchall() == [
                (NOW,)
            ]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.engine_status")


def test_orchestration_migration_0062_keeps_a_day_for_an_end_on_a_day_alone(
    postgres: PostgresUrls,
):
    """ADR 0071, build step 6. A key saved before the form asked says nothing about its end, and
    going back keeps the key."""
    said = "SELECT token_ends, token_ends_on FROM orchestration.system_keys WHERE id = 'key-0062'"
    tell = "UPDATE orchestration.system_keys SET token_ends = %s, token_ends_on = %s"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("orchestration", postgres.owner, "0061")
            conn.execute(
                "INSERT INTO orchestration.system_keys (id, system, kind, checked_at, source,"
                " sealed, added_at, state, bound) VALUES ('key-0062', 'confluence',"
                " 'confluenceServerToken', now(), 'operator', 'sealed', now(), 'working', false)"
            )
            upgrade("orchestration", postgres.owner)
            assert conn.execute(said).fetchall() == [(None, None)]
            for ends, on in (("day", None), ("never", "2027-01-31"), (None, "2027-01-31")):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(tell, (ends, on))
            conn.execute(tell, ("day", "2027-01-31"))
            downgrade("orchestration", postgres.owner, "0061")
            found = conn.execute("SELECT id FROM orchestration.system_keys").fetchall()
            assert found == [("key-0062",)]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.system_keys WHERE id = 'key-0062'")


def test_orchestration_migration_0067_goes_down_and_up_again(postgres: PostgresUrls):
    """ADR 0080. Going back forgets which keys were removed, and leaves each key as it is."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:

        def there() -> bool:
            [row] = conn.execute(
                "SELECT to_regclass('orchestration.system_keys_removed') IS NOT NULL"
            ).fetchall()
            return bool(row[0])

        insert = "INSERT INTO orchestration.system_keys_removed VALUES ('jira', 'wab-s-1', %s)"
        try:
            assert there()
            conn.execute(insert, (1,))
            downgrade("orchestration", postgres.owner, "0066")
            assert not there()
            upgrade("orchestration", postgres.owner)
            assert conn.execute("SELECT * FROM orchestration.system_keys_removed").fetchall() == []
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(insert, (0,))
            with psycopg.connect(postgres.contexts.orchestration, autocommit=True) as ours:
                ours.execute(insert, (1,))
                ours.execute("UPDATE orchestration.system_keys_removed SET removals = 2")
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.system_keys_removed")


def test_orchestration_migration_0068_says_an_operator_on_the_list_is_one_since_they_were_added(
    postgres: PostgresUrls,
):
    """Nothing earlier says when a hold ended, so an Operator on the list goes by when they were
    added, and nobody else has a time."""
    insert = (
        "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
        "added_by, added_at, removed_at) VALUES (%s, %s, %s, %s, true, 'deploy', %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("DELETE FROM orchestration.people")
        try:
            downgrade("orchestration", postgres.owner, "0067")
            conn.execute(insert, ("carol", "carol@example.test", "Carol", True, NOW, None))
            conn.execute(insert, ("bob", "bob@example.test", "Bob", False, NOW, None))
            gone = NOW + timedelta(days=1)
            conn.execute(insert, ("dan", "dan@example.test", "Dan", True, NOW, gone))
            upgrade("orchestration", postgres.owner)
            rows = conn.execute(
                "SELECT id, operator_since FROM orchestration.people ORDER BY id"
            ).fetchall()
            assert rows == [("bob", None), ("carol", NOW), ("dan", None)]
        finally:
            upgrade("orchestration", postgres.owner)
            conn.execute("DELETE FROM orchestration.people")


def test_builder_migration_0073_keeps_one_revision_for_each_change_key(postgres: PostgresUrls):
    """A change's key belongs to the person and the drafted workflow. Going back drops the keys,
    and the revisions they made stay."""
    revision = (
        "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words, started_at,"
        " state, idempotency_key) VALUES ('dw_key', %s, %s, 'post at 10', %s, 'drafting', 'k1')"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(
                "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
                " VALUES ('dw_key', 'alice', %s, 'uc_dw_key')",
                (NOW,),
            )
            conn.execute(revision, (1, "alice", NOW))
            conn.execute(revision, (2, "carol", NOW))
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(revision, (3, "alice", NOW))
            downgrade("builder", postgres.owner, "0072")
            assert conn.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'builder'"
                " AND table_name = 'drafted_revisions' AND column_name = 'idempotency_key'"
            ).fetchone() == (0,)
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT revision, idempotency_key FROM builder.drafted_revisions"
                " WHERE drafted_id = 'dw_key' ORDER BY revision"
            ).fetchall() == [(1, None), (2, None)]
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.drafted_revisions WHERE drafted_id = 'dw_key'")
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_key'")


def test_builder_migration_0074_keeps_a_card_that_may_have_gone_apart_from_a_refusal(
    postgres: PostgresUrls,
):
    """A request whose card may have reached Teams is kept as not_confirmed. Going back reads it
    as failed, as before, and keeps the request."""
    request = (
        "INSERT INTO builder.team_requests (request_id, kind, about, note, asked_by,"
        " asked_by_name, asked_at, idempotency_key, teams_post)"
        " VALUES (%s, 'ask_the_team', '{}', 'A note', 'alice', 'Alice', %s, %s, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(request, ("trq_nc1", NOW, "k-nc1", "not_confirmed"))
            downgrade("builder", postgres.owner, "0073")
            assert conn.execute(
                "SELECT teams_post FROM builder.team_requests WHERE request_id = 'trq_nc1'"
            ).fetchone() == ("failed",)
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(request, ("trq_nc2", NOW, "k-nc2", "not_confirmed"))
            upgrade("builder", postgres.owner)
            conn.execute(request, ("trq_nc2", NOW, "k-nc2", "not_confirmed"))
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.team_requests WHERE request_id LIKE 'trq_nc%'")


def test_builder_migration_0075_keeps_one_task_state_for_each_person_acted_as_and_chat(
    postgres: PostgresUrls,
):
    """A chat's task state is one row for each person, the person they act as and the chat, and
    only the builder's role reads it. Going back drops the table, and coming forward makes it
    again, empty."""
    chat = "5f0c2a7e-3b1d-4e8f-9a6c-2d4b7e1f0a93"
    state = (
        "INSERT INTO builder.planner_task_states (person, acting_as, chat, request, kind,"
        " offered, version, last_message_at) VALUES (%s, %s, %s, 'Every Friday at 9am',"
        " 'setup_card', %s, 1, %s)"
    )
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(state, ("carol", "carol", chat, [], NOW))
            conn.execute(state, ("alice", "carol", chat, ["uc_1"], NOW))
            with pytest.raises(psycopg.errors.UniqueViolation):
                conn.execute(state, ("carol", "carol", chat, [], NOW))
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(state, ("bob", "bob", chat, ["a", "b", "c", "d", "e"], NOW))

            downgrade("builder", postgres.owner, "0074")
            assert conn.execute("SELECT to_regclass('builder.planner_task_states')").fetchone() == (
                None,
            )
            upgrade("builder", postgres.owner)
            assert conn.execute("SELECT count(*) FROM builder.planner_task_states").fetchone() == (
                0,
            )
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.planner_task_states WHERE chat = %s", (chat,))
    with psycopg.connect(postgres.contexts.builder) as builder:
        builder.execute("SELECT count(*) FROM builder.planner_task_states")
        builder.rollback()
    with (
        psycopg.connect(postgres.contexts.orchestration) as other,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        other.execute("SELECT count(*) FROM builder.planner_task_states")


def test_builder_migration_0076_preserves_existing_turns_and_only_accepts_plan_objects(
    postgres: PostgresUrls,
):
    chat = "1c11b777-ca25-4565-91c2-503413740f31"
    table = "builder.planner_task_states"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0075")
            conn.execute(
                "INSERT INTO builder.planner_task_states"
                " (person, acting_as, chat, request, kind, offered, version, last_message_at)"
                " VALUES ('carol', 'carol', %s, 'TEST - please ignore', 'setup_card', %s, 2, %s)",
                (chat, [], NOW),
            )
            upgrade("builder", postgres.owner)
            read = f"SELECT version, current_plan FROM {table} WHERE chat = %s"
            write = f"UPDATE {table} SET current_plan = %s WHERE chat = %s"
            assert conn.execute(read, (chat,)).fetchone() == (2, None)
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(write, (Jsonb(["raw messages"]), chat))
            target = {"drafted_id": "dw_test", "revision": 3}
            conn.execute(write, (Jsonb(target), chat))
            assert conn.execute(read, (chat,)).fetchone() == (2, target)
            downgrade("builder", postgres.owner, "0075")
            columns = conn.execute(f"SELECT * FROM {table} WHERE chat = %s", (chat,))
            assert "current_plan" not in [column.name for column in columns.description or ()]
            assert conn.execute(
                f"SELECT request, version FROM {table} WHERE chat = %s", (chat,)
            ).fetchone() == ("TEST - please ignore", 2)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE FROM builder.planner_task_states WHERE chat = %s", (chat,))


def test_planner_discovery_is_separate_from_old_chats_and_belongs_to_builder(
    postgres: PostgresUrls,
):
    tables = ("planner_discovery", "planner_turns", "planner_receipts")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            conn.execute(
                "INSERT INTO builder.planner_task_states (person, acting_as, chat, request, kind,"
                " version, last_message_at) VALUES ('alice', 'alice', 'legacy', 'Ask', 'question',"
                " 1, %s)",
                (NOW,),
            )
            downgrade("builder", postgres.owner, "0077")
            for table in tables:
                assert conn.execute("SELECT to_regclass(%s)", (f"builder.{table}",)).fetchone() == (
                    None,
                )
        finally:
            upgrade("builder", postgres.owner)
        assert conn.execute(
            "SELECT request FROM builder.planner_task_states WHERE chat = 'legacy'"
        ).fetchone() == ("Ask",)
        conn.execute("DELETE FROM builder.planner_task_states WHERE chat = 'legacy'")

    for table in tables:
        with psycopg.connect(postgres.contexts.builder) as builder:
            assert builder.execute(f"SELECT count(*) FROM builder.{table}").fetchone() == (0,)
        with (
            psycopg.connect(postgres.contexts.orchestration) as other,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            other.execute(f"SELECT count(*) FROM builder.{table}")


def test_builder_migration_0077_never_opens_a_question_from_an_old_turn(postgres: PostgresUrls):
    chat = "b9303b97-bb92-49d5-995c-5c14fb2376e6"
    target = {"drafted_id": "dw_question", "revision": 1}
    turn = " FROM builder.planner_task_states WHERE chat = %s"
    draft = " FROM builder.drafted_revisions WHERE drafted_id = 'dw_question'"
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        try:
            downgrade("builder", postgres.owner, "0076")
            conn.execute(
                "INSERT INTO builder.drafted_workflows (drafted_id, owner, created_at, use_case_id)"
                " VALUES ('dw_question', 'alice', %s, 'uc_question')",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO builder.drafted_revisions (drafted_id, revision, asked_by, words,"
                " started_at, state) VALUES ('dw_question', 1, 'alice', 'TEST', %s, 'drafting')",
                (NOW,),
            )
            conn.execute(
                "INSERT INTO builder.planner_task_states (person, acting_as, chat, request, kind,"
                " offered, version, last_message_at, current_plan)"
                " VALUES ('alice', 'alice', %s, 'TEST', 'draft_started', %s, 4, %s, %s)",
                (chat, [], NOW, Jsonb(target)),
            )
            upgrade("builder", postgres.owner)
            assert conn.execute(
                "SELECT current_plan, draft_origin_version" + turn, (chat,)
            ).fetchone() == (target, None)
            assert conn.execute("SELECT missing, stage, stage_sequence" + draft).fetchone() == (
                None,
                None,
                0,
            )
            for values in (
                ("booking_system", None, 0),
                (None, "invented", 1),
                (None, "preparing", 0),
            ):
                with pytest.raises(psycopg.errors.CheckViolation):
                    conn.execute(
                        "UPDATE builder.drafted_revisions"
                        " SET missing = %s, stage = %s, stage_sequence = %s"
                        " WHERE drafted_id = 'dw_question'",
                        values,
                    )
            downgrade("builder", postgres.owner, "0076")
            assert conn.execute("SELECT version, current_plan" + turn, (chat,)).fetchone() == (
                4,
                target,
            )
            assert conn.execute("SELECT words, revision" + draft).fetchone() == ("TEST", 1)
        finally:
            upgrade("builder", postgres.owner)
            conn.execute("DELETE" + turn, (chat,))
            conn.execute("DELETE" + draft)
            conn.execute("DELETE FROM builder.drafted_workflows WHERE drafted_id = 'dw_question'")
