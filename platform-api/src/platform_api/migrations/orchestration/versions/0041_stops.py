from alembic import op

revision = "0041"
down_revision = "0040"


def upgrade() -> None:
    # Each execution n8n started from one of our starts that the sweep refused as it linked it.
    # With no block of ours, no refused call ends it, so n8n is asked to stop it at each sweep
    # until n8n says it stopped it or it had ended (the Fable review of W9b, finding 1).
    op.execute("""
        CREATE TABLE orchestration.stops (
            execution_id text PRIMARY KEY,
            n8n_workflow_id text NOT NULL,
            why text NOT NULL,
            refused_at timestamptz NOT NULL,
            stopped_at timestamptz
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.stops TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.stops")
