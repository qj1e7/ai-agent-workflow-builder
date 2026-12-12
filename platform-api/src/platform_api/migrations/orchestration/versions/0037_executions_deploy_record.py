from alembic import op

revision = "0037"
down_revision = "0036"


def upgrade() -> None:
    # The deploy record an execution's first call found (the lead's security review of the DG7
    # fixes). Two records can make one n8n version deployed, as n8n keeps a version's id when
    # only its settings change, and the first call takes the one whose settings the run runs
    # with. The ask, write and retry checks reload exactly this record, so the run is judged by
    # its writes and systems from the first call to the write. Null when the first call found
    # none, as for a test run, and for an execution linked before: its run stops at its next ask
    # or write, which then finds no record, and runs again from its trigger.
    op.execute("ALTER TABLE orchestration.executions ADD COLUMN deploy_record text")


def downgrade() -> None:
    op.execute("ALTER TABLE orchestration.executions DROP COLUMN deploy_record")
