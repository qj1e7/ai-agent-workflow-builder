from alembic import op

revision = "0048"
down_revision = "0047"


def upgrade() -> None:
    # Act as (ADR 0069, section 5): the person really signed in beside each "who" of the settings
    # history, while they acted as that person on a test environment. NULL when nobody acted, so
    # every row from before reads as it did. A confirmation's line copies its asker's real person
    # from the line that asked.
    op.execute("""
        ALTER TABLE orchestration.settings_changes
            ADD COLUMN changed_by_real text,
            ADD COLUMN confirmed_by_real text,
            ADD CONSTRAINT settings_changes_confirmed_by_real_needs_a_confirmer
                CHECK (confirmed_by_real IS NULL OR confirmed_by IS NOT NULL);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE orchestration.settings_changes
            DROP COLUMN confirmed_by_real,
            DROP COLUMN changed_by_real;
    """)
