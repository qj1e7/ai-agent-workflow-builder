from alembic import op

revision = "0054"
down_revision = "0053"


def upgrade() -> None:
    # A request nobody answered stays in its asker's Needs you until they ask again or put it
    # away (ADR 0076). Kept apart from the requests, so the gate's own tables hold only what the
    # gate reads. `by_real` is the person really signed in while they acted as `by` (ADR 0069).
    op.execute("""
        CREATE TABLE orchestration.put_away (
            approval_id text PRIMARY KEY,
            by text NOT NULL,
            by_real text,
            at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT ON orchestration.put_away TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE orchestration.put_away;")
