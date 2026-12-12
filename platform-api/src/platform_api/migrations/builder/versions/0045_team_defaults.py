from alembic import op

revision = "0045"
down_revision = "0044"


def upgrade() -> None:
    # Team defaults (DG14). A null value is "Ask each time". The platform seeds the missing keys
    # at start from WATCHLIST_JIRA_PROJECT (TeamDefaults.seed), so this only makes the tables.
    # Every change is kept with who made it. Run twice, the second run changes nothing.
    op.execute("""
        CREATE TABLE IF NOT EXISTS builder.team_defaults (
            key text PRIMARY KEY CHECK (key IN ('jira_project', 'approvers')),
            value text,
            changed_by text,
            changed_at timestamptz
        );
        CREATE TABLE IF NOT EXISTS builder.team_default_changes (
            id bigserial PRIMARY KEY,
            key text NOT NULL CHECK (key IN ('jira_project', 'approvers')),
            value text,
            changed_by text NOT NULL,
            summary text NOT NULL,
            changed_at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT, UPDATE ON builder.team_defaults TO wab_builder;
        GRANT SELECT, INSERT ON builder.team_default_changes TO wab_builder;
        GRANT USAGE ON SEQUENCE builder.team_default_changes_id_seq TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE IF EXISTS builder.team_default_changes;
        DROP TABLE IF EXISTS builder.team_defaults;
    """)
