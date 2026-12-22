"""A chat keeps its current plan across read-only questions (ADR 0083)."""

from alembic import op

revision = "0076"
down_revision = "0075"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE builder.planner_task_states ADD COLUMN current_plan jsonb"
        " CHECK (jsonb_typeof(current_plan) = 'object')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE builder.planner_task_states DROP COLUMN current_plan")
