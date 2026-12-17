from alembic import op

revision = "0053"
down_revision = "0052"


def upgrade() -> None:
    # Who took the file of who approved what has an area of its own in the settings history, so
    # many downloads push no change out of sight (ADR 0070, building order 5).
    op.execute("""
        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model', 'approval', 'systems', 'downloads'));
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE orchestration.settings_changes SET area = 'approval' WHERE area = 'downloads';
        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model', 'approval', 'systems'));
    """)
