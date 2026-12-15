from alembic import op

revision = "0066"
down_revision = "0065"


def upgrade() -> None:
    # ADR 0070, sections 3, 4 and 6: what in the version deletes or changes access, how many
    # Approvers that makes it need, and each Approver who said yes, in order. NULL for a record
    # from before, whose approved_by is the one Approver it had.
    op.execute("""
        ALTER TABLE builder.deploys
            ADD COLUMN high_risk jsonb,
            ADD COLUMN needs smallint,
            ADD COLUMN approvers jsonb;
    """)


def downgrade() -> None:
    # Decline or withdraw any request one of two Approvers has approved first: the version of the
    # platform before this one never ends such a request by itself. It can't go live by it either.
    op.execute("""
        ALTER TABLE builder.deploys
            DROP COLUMN high_risk,
            DROP COLUMN needs,
            DROP COLUMN approvers;
    """)
