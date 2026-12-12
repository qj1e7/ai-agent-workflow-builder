from alembic import op

revision = "0043"
down_revision = "0042"


def upgrade() -> None:
    # Each execution of a test run that ended, which the platform deletes in its n8n once it has
    # read and kept n8n's record of it, so n8n has no Retry to press (ADR 0061, amended 6 Dec
    # 2026, B1). The row is the delete's log: when the record was kept, when n8n deleted it, and
    # each try that failed, with when the next one is due. A test run's row is made when n8n
    # names its execution, before any block calls, so a test that ends before one of our blocks
    # called is deleted too (the Fable review of D5, B1). One whose record in n8n names another
    # workflow or another start than the run's is left alone for good (m1).
    #
    # The kept record sits in its own table, as `orchestration.n8n.kept_form` cuts it down: no
    # item a block put out, no pin and no static data, only what the run page, the failure
    # reader and the troubleshooter read. Its row goes once it is as old as n8n keeps an
    # execution (EXECUTIONS_DATA_MAX_AGE), counted as n8n counts it, from when the execution
    # stopped, and the log stays (the security review of B1, the Fable review of D5, m4).
    op.execute("""
        CREATE TABLE orchestration.ended_test_executions (
            execution_id text PRIMARY KEY,
            run_id text NOT NULL REFERENCES orchestration.runs (run_id),
            named_at timestamptz,
            kept_at timestamptz,
            deleted_at timestamptz,
            tries integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
            last_error text,
            next_try_at timestamptz,
            left_at timestamptz
        );
        CREATE INDEX ended_test_executions_due
            ON orchestration.ended_test_executions (next_try_at)
            WHERE deleted_at IS NULL AND left_at IS NULL;
        GRANT SELECT, INSERT, UPDATE ON orchestration.ended_test_executions TO wab_orchestration;

        CREATE TABLE orchestration.kept_executions (
            execution_id text PRIMARY KEY
                REFERENCES orchestration.ended_test_executions (execution_id),
            record jsonb NOT NULL,
            kept_at timestamptz NOT NULL,
            stopped_at timestamptz NOT NULL
        );
        CREATE INDEX kept_executions_by_age ON orchestration.kept_executions (stopped_at);
        GRANT SELECT, INSERT, UPDATE, DELETE ON orchestration.kept_executions
            TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.kept_executions")
    op.execute("DROP TABLE orchestration.ended_test_executions")
