from alembic import op

revision = "0043"
down_revision = "0042"


def upgrade() -> None:
    # Each execution of a test run that ended, which the platform deletes in its n8n once it has
    # read and kept n8n's record of it, so n8n has no Retry to press (ADR 0061, amended 6 Dec
    # 2026, B1). The row is the delete's log: what was kept and when, when n8n deleted it, and
    # each try that failed, with when the next one is due. A record is null only for an
    # execution n8n no longer held when the platform came to read it.
    op.execute("""
        CREATE TABLE orchestration.ended_test_executions (
            execution_id text PRIMARY KEY,
            run_id text NOT NULL REFERENCES orchestration.runs (run_id),
            record jsonb,
            kept_at timestamptz,
            deleted_at timestamptz,
            tries integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
            last_error text,
            next_try_at timestamptz,
            CONSTRAINT ended_test_executions_kept_with_its_time
                CHECK ((record IS NULL) = (kept_at IS NULL))
        );
        CREATE INDEX ended_test_executions_due
            ON orchestration.ended_test_executions (next_try_at) WHERE deleted_at IS NULL;
        GRANT SELECT, INSERT, UPDATE ON orchestration.ended_test_executions TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.ended_test_executions")
