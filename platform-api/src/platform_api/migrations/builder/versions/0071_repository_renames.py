from alembic import op

revision = "0071"
down_revision = "0070"

MADE = (
    "made IN ('published_in_n8n', 'settings_changed_in_n8n', 'rolled_back', 'yes_put_back',"
    " 'moved_to_n8n', 'fixed', 'changed'{more})"
)


def upgrade() -> None:
    # ADR 0065, amended 18 Dec 2026: "Use react/react" opens a change that holds the version in use
    # with each moved repository's name changed to its new one, and nothing else. renames lists
    # them, as [{"repository": ..., "moved_to": ...}], until someone opens the change in n8n. The
    # version it makes says so.
    op.execute(f"""
        ALTER TABLE builder.changes ADD COLUMN renames jsonb;
        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_made_check,
            ADD CONSTRAINT use_case_versions_made_check
                CHECK ({MADE.format(more=", 'repository_renamed'")});
    """)


def downgrade() -> None:
    # A renamed version reads as a change, which it is.
    op.execute(f"""
        UPDATE builder.use_case_versions SET made = 'changed' WHERE made = 'repository_renamed';
        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_made_check,
            ADD CONSTRAINT use_case_versions_made_check CHECK ({MADE.format(more="")});
        ALTER TABLE builder.changes DROP COLUMN renames;
    """)
