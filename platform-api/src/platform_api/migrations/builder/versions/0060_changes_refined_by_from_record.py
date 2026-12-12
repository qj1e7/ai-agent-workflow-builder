from alembic import op

revision = "0060"
down_revision = "0059"


def upgrade() -> None:
    # Opening a change again keeps Fix it for me's version in the copy (ADR 0055, amended 13 Dec
    # 2026, I15), so everyone who asked a fix the change kept stays a party to its Deploy to live,
    # read from builder.change_refinements, where each kept fix names who asked it. One column
    # held only the newest asker and was cleared on reopen, so it goes. Every value it held is in
    # that record: it was set in the transaction that marked the fix kept.
    op.execute("ALTER TABLE builder.changes DROP COLUMN refined_by;")


def downgrade() -> None:
    # Back to one asker: the one whose kept fix is the change's candidate now, as 0056 kept it.
    op.execute("ALTER TABLE builder.changes ADD COLUMN refined_by text;")
    op.execute(
        "UPDATE builder.changes c SET refined_by = r.asked_by"
        " FROM builder.change_refinements r"
        " WHERE r.change_id = c.change_id AND r.refined_digest = c.digest"
    )
