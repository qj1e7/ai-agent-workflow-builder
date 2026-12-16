from alembic import op

revision = "0051"
down_revision = "0050"


def upgrade() -> None:
    # How many records a run held at each call of its Ask an Approver steps, as our API counted
    # them (ADR 0070, section 5). One row for each call, asked or not, since the steps of a run
    # add up. A step has one call in an n8n execution, so the same call again finds its own row,
    # and a run tried again counts its records again. `here` is what the call brought, `records`
    # the run's so far with it, and `above` the step's number, NULL for a step that asks every
    # time. A row nobody was asked at is what the write gateway takes in place of an approved
    # request, so it always holds a number and never more records than that.
    op.execute("""
        CREATE TABLE orchestration.step_counts (
            count_id text PRIMARY KEY,
            run_id text NOT NULL REFERENCES orchestration.runs (run_id),
            execution_id text NOT NULL,
            step text NOT NULL,
            here integer NOT NULL CHECK (here >= 0),
            records integer NOT NULL CHECK (records >= here),
            above integer CHECK (above BETWEEN 1 AND 100),
            asked boolean NOT NULL,
            digest text NOT NULL,
            counted_at timestamptz NOT NULL,
            UNIQUE (run_id, execution_id, step),
            CONSTRAINT step_counts_not_asked_is_at_or_under
                CHECK (asked OR (above IS NOT NULL AND records <= above))
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.step_counts TO wab_orchestration;
        ALTER TABLE orchestration.approval_requests ADD COLUMN counted jsonb;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE orchestration.approval_requests DROP COLUMN counted;
        DROP TABLE orchestration.step_counts;
    """)
