from alembic import op

revision = "0055"
down_revision = "0054"


def upgrade() -> None:
    # The parts the Planner crossed on the words it sent to the drafter (ADR 0057), in the person's
    # own words. The workflow the draft sets up keeps them as its Left out, as use_cases.left_out
    # keeps them for a card from our blocks (plan 4.6). Nothing runs from them.
    op.execute("""
        ALTER TABLE builder.drafted_workflows
            ADD COLUMN left_out text[] NOT NULL DEFAULT '{}';
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE builder.drafted_workflows DROP COLUMN left_out")
