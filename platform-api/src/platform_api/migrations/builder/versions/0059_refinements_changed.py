from alembic import op

revision = "0059"
down_revision = "0058"


def upgrade() -> None:
    # What Fix it for me set on a change, kept with the refinement in the transaction that makes
    # the fix the change's candidate (ADR 0055, amended 13 Dec 2026, I27): each block, its type,
    # the parameter path and the new value, and whether the version in use holds that value.
    # platform-api finds them by comparing the plans, never from the runtime's word. A fix kept
    # before this has none, so its change reads as it did.
    op.execute(
        "ALTER TABLE builder.change_refinements ADD COLUMN changed jsonb NOT NULL DEFAULT '[]';"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE builder.change_refinements DROP COLUMN changed;")
