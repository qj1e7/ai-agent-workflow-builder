from alembic import op

revision = "0034"
down_revision = "0033"


def upgrade() -> None:
    # The approval switch (ADR 0061, section 2): whether Deploy to live waits for an Approver. One
    # row, on. A missing row reads as on too, the safe side. changed_by and changed_at name the
    # last Approver who flipped it, and an off switch always names one. Each flip is also a row
    # of the settings history, area 'approval'.
    op.execute("""
        CREATE TABLE orchestration.approval_switch (
            id boolean PRIMARY KEY DEFAULT true CHECK (id),
            is_on boolean NOT NULL,
            changed_by text,
            changed_at timestamptz,
            CONSTRAINT approval_switch_change_has_its_time
                CHECK ((changed_by IS NULL) = (changed_at IS NULL)),
            CONSTRAINT approval_switch_off_names_who
                CHECK (is_on OR changed_by IS NOT NULL)
        );
        INSERT INTO orchestration.approval_switch (is_on) VALUES (true);

        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model', 'approval'));

        GRANT SELECT, INSERT, UPDATE ON orchestration.approval_switch TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.settings_changes WHERE area = 'approval';
        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model'));
        DROP TABLE orchestration.approval_switch;
    """)
