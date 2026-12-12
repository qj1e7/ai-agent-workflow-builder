from alembic import op

revision = "0040"
down_revision = "0039"


def upgrade() -> None:
    # What an Ask an Approver step showed its Approvers beside the proposal (DG-ASK): the steps it
    # guards, by name and in plain words, and the items the run brought to it, which Yes passes
    # on. A request made before has neither, so it shows its proposal only and Yes passes on the
    # decision, as before. The items are json, not jsonb, so they keep each field in the order n8n
    # gave it, and the Approver reads them as the run holds them.
    op.execute(
        "ALTER TABLE orchestration.approval_requests ADD COLUMN guards jsonb, ADD COLUMN items json"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.approval_requests DROP COLUMN guards, DROP COLUMN items")
