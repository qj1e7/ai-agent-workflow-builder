from alembic import op

revision = "0064"
down_revision = "0063"


def upgrade() -> None:
    # ADR 0067: a deploy record keeps its version's write lines as the live check made them at
    # the press, as a JSON list of lines, each naming its system: [{"kind": "jira_new_ticket",
    # "system": "Jira", "project": "SUP", ...}]. Later checks read this one set, as the
    # repository pins are read. NULL for a record from before, and for a carried one, until a
    # check first needs it, which fills it from the version the record names.
    op.execute("ALTER TABLE builder.deploys ADD COLUMN live_lines jsonb;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.deploys DROP COLUMN live_lines;")
