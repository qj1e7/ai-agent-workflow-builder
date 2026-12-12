from alembic import op

revision = "0036"
down_revision = "0035"


def upgrade() -> None:
    # The block n8n's own record of the execution said it ran when a block that proposes changes
    # called (DG7, the lead's security review). A write with no Ask an Approver step makes only
    # what the blocks feeding it proposed, so it reads this name, never the one the call's body
    # gave. Null for a row from before, and for a call of any other kind, which no such write
    # ever makes.
    op.execute("ALTER TABLE orchestration.node_calls ADD COLUMN ran_as text")


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.node_calls DROP COLUMN ran_as")
