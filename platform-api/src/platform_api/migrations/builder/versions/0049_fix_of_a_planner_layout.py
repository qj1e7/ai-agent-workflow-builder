from alembic import op

revision = "0049"
down_revision = "0048"


def upgrade() -> None:
    # Walk 8, major 2: a fix starts from the plan of the version its run ran, whichever way that
    # version reached live (ADR 0055, as amended 5 Dec 2026). A Planner layout's version has no
    # drafted workflow, so its fix names none.
    op.execute("ALTER TABLE builder.fixes ALTER COLUMN drafted_id DROP NOT NULL")


def downgrade() -> None:
    # Code from before reads a fix's drafted workflow as always there. A fix of a Planner layout
    # stops the downgrade here rather than be deleted with it.
    op.execute("ALTER TABLE builder.fixes ALTER COLUMN drafted_id SET NOT NULL")
