from alembic import op

revision = "0073"
down_revision = "0072"


def upgrade() -> None:
    # A change asked for in the chat may carry an Idempotency-Key. A retry with the same key, from
    # the same person on the same drafted workflow, answers the revision that key made and never
    # makes a second one. A revision made with no key, such as an answer's, has none.
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            ADD COLUMN idempotency_key text,
            ADD CONSTRAINT drafted_revisions_one_per_key
                UNIQUE (drafted_id, asked_by, idempotency_key);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            DROP CONSTRAINT drafted_revisions_one_per_key,
            DROP COLUMN idempotency_key;
    """)
