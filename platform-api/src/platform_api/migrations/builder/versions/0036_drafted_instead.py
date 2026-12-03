from alembic import op

revision = "0036"
down_revision = "0035"


def upgrade() -> None:
    # A revision the drafter couldn't draft may name a task it could draft in its place, which
    # the card offers as a chip that sends it to the Planner (walkthrough 2, B4-02).
    op.execute("ALTER TABLE builder.drafted_revisions ADD COLUMN instead text;")


def downgrade() -> None:
    op.execute("ALTER TABLE builder.drafted_revisions DROP COLUMN instead;")
