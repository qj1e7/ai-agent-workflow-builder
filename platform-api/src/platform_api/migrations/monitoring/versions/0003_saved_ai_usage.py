from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    # ADR 0050, amended 17 Dec 2026: each day's AI usage is saved before its traces are deleted.
    # Monitoring may add a day and never change one. Each day starts where the last one ends, so
    # the end of the last is the border between what is saved here and what Langfuse still has.
    op.execute("""
        CREATE TABLE monitoring.ai_usage_days (
            starts_at timestamptz PRIMARY KEY,
            ends_at timestamptz NOT NULL UNIQUE,
            day date NOT NULL,
            saved_at timestamptz NOT NULL,
            CHECK (ends_at > starts_at)
        );
        CREATE TABLE monitoring.ai_usage_lines (
            starts_at timestamptz NOT NULL REFERENCES monitoring.ai_usage_days,
            kind text NOT NULL CHECK (kind IN ('workflow', 'planner_chat', 'judge', 'untied')),
            use_case_id text,
            model text,
            failed boolean NOT NULL,
            without_price boolean NOT NULL,
            calls bigint NOT NULL CHECK (calls >= 1),
            tokens_in bigint NOT NULL,
            tokens_out bigint NOT NULL,
            cost_usd numeric NOT NULL,
            calls_without_cost bigint NOT NULL,
            CHECK ((kind = 'workflow') = (use_case_id IS NOT NULL)),
            UNIQUE NULLS NOT DISTINCT
                (starts_at, kind, use_case_id, model, failed, without_price)
        );
        CREATE TABLE monitoring.old_traces (
            id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            tried_at timestamptz,
            asked_until timestamptz,
            done_at timestamptz,
            others_stay integer NOT NULL DEFAULT 0
        );
        GRANT SELECT, INSERT ON monitoring.ai_usage_days TO wab_monitoring;
        GRANT SELECT, INSERT ON monitoring.ai_usage_lines TO wab_monitoring;
        GRANT SELECT, INSERT, UPDATE ON monitoring.old_traces TO wab_monitoring;
        GRANT SELECT ON monitoring.old_traces TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE monitoring.old_traces;
        DROP TABLE monitoring.ai_usage_lines;
        DROP TABLE monitoring.ai_usage_days;
    """)
