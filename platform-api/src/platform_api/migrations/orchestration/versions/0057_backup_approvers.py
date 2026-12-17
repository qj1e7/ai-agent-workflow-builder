from alembic import op

revision = "0057"
down_revision = "0056"


def upgrade() -> None:
    # When nobody answers (ADR 0076, sections 2 and 7). Backup is a mark on an Approver, never a
    # role, so the mark can't outlive the role. The team has one wait before the first reminder,
    # and each request keeps the one it was sent with. `admin_news` is which other Admins a line
    # of the settings history is told to, until each puts it away. A sent reminder keeps its log
    # sentence, which the deploy's page shows (section 8).
    op.execute("""
        ALTER TABLE orchestration.people
            ADD COLUMN is_backup boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT people_a_backup_is_an_approver CHECK (is_approver OR NOT is_backup);

        CREATE TABLE orchestration.nobody_answers (
            id boolean PRIMARY KEY DEFAULT true CHECK (id),
            remind_after text NOT NULL CONSTRAINT nobody_answers_remind_after
                CHECK (remind_after IN ('2_hours', '4_hours', '1_day'))
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.nobody_answers TO wab_orchestration;

        ALTER TABLE orchestration.approval_requests
            ADD COLUMN remind_after text NOT NULL DEFAULT '4_hours';
        ALTER TABLE orchestration.setup_requests
            ADD COLUMN remind_after text NOT NULL DEFAULT '4_hours';

        ALTER TABLE orchestration.reminders ADD COLUMN said text;

        CREATE TABLE orchestration.admin_news (
            change_id bigint NOT NULL REFERENCES orchestration.settings_changes (id),
            admin text NOT NULL,
            put_away_at timestamptz,
            put_away_by_real text,
            PRIMARY KEY (change_id, admin)
        );
        GRANT SELECT, INSERT, UPDATE ON orchestration.admin_news TO wab_orchestration;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE orchestration.admin_news;
        ALTER TABLE orchestration.reminders DROP COLUMN said;
        ALTER TABLE orchestration.setup_requests DROP COLUMN remind_after;
        ALTER TABLE orchestration.approval_requests DROP COLUMN remind_after;
        DROP TABLE orchestration.nobody_answers;
        ALTER TABLE orchestration.people DROP COLUMN is_backup;
    """)
