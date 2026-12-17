from alembic import op

revision = "0059"
down_revision = "0058"


def upgrade() -> None:
    # What an Admin said about the end of a token nobody can ask for it (ADR 0071, build step 6).
    # Both are empty for a system whose form doesn't ask, and for a key saved before it did.
    op.execute("""
        ALTER TABLE orchestration.system_keys
            ADD COLUMN token_ends text CHECK (token_ends IN ('day', 'never', 'unknown')),
            ADD COLUMN token_ends_on date,
            ADD CONSTRAINT a_day_for_day_alone
                CHECK ((token_ends_on IS NOT NULL) = (token_ends IS NOT DISTINCT FROM 'day'));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE orchestration.system_keys
            DROP CONSTRAINT a_day_for_day_alone,
            DROP COLUMN token_ends_on,
            DROP COLUMN token_ends;
    """)
