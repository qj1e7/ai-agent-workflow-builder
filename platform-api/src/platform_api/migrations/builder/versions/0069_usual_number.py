from alembic import op

revision = "0069"
down_revision = "0068"

TABLES = ("team_defaults", "team_default_changes")


def _keys(keys: str) -> None:
    for table in TABLES:
        op.execute(f"""
            ALTER TABLE builder.{table}
                DROP CONSTRAINT IF EXISTS {table}_key_check,
                ADD CONSTRAINT {table}_key_check CHECK (key IN ({keys}));
        """)


def upgrade() -> None:
    # The usual number of records above which an Ask an Approver step asks is a team default (ADR
    # 0070, section 5), which the platform seeds at its start. Each change keeps the value before,
    # who made it as the list names them, and the person really signed in while someone acted (ADR
    # 0069, section 5). A change from before names its person in its own words, "Alice set ...",
    # and its value before was never kept.
    _keys("'jira_project', 'approvers', 'ask_above'")
    op.execute("""
        ALTER TABLE builder.team_default_changes
            ADD COLUMN IF NOT EXISTS was text,
            ADD COLUMN IF NOT EXISTS changed_by_real text,
            ADD COLUMN IF NOT EXISTS changed_by_name text;
        UPDATE builder.team_default_changes
            SET changed_by_name = split_part(summary, ' set ', 1) WHERE changed_by_name IS NULL;
        ALTER TABLE builder.team_default_changes ALTER COLUMN changed_by_name SET NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM builder.team_default_changes WHERE key = 'ask_above';
        DELETE FROM builder.team_defaults WHERE key = 'ask_above';
        ALTER TABLE builder.team_default_changes
            DROP COLUMN IF EXISTS was,
            DROP COLUMN IF EXISTS changed_by_real,
            DROP COLUMN IF EXISTS changed_by_name;
    """)
    _keys("'jira_project', 'approvers'")
