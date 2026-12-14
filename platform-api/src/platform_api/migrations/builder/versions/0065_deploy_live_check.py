from alembic import op

revision = "0065"
down_revision = "0064"


def upgrade() -> None:
    # ADR 0067, section 4: the daily live check's state on the record in use, as orchestration's
    # live_check_daily writes it through the builder's port: when the next reading is due, and a
    # Doesn't fit with its words, the fields Jira named and who can fix it, when it was first
    # seen and when a second reading confirmed it, which raises the workflow's Needs you row.
    # NULL for a record never checked, which is due at once.
    op.execute("ALTER TABLE builder.deploys ADD COLUMN live_check jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.deploys DROP COLUMN live_check;")
