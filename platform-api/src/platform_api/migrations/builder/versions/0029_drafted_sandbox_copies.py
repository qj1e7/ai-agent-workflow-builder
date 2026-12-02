from alembic import op

revision = "0029"
down_revision = "0028"


def upgrade() -> None:
    # Each drafted revision's copy in the sandbox n8n (ADR 0058, decisions 1, 2 and 4). The
    # revision stays the record, and these say where its copy is:
    #
    # - sandbox: building once asked for, in the transaction that keeps the revision; built once
    #   the sandbox n8n took it and its read-back matched; refused when n8n refused it or kept
    #   something else; not_answered when the gateway or the sandbox n8n didn't answer, so it is
    #   asked again; removed once its drafted workflow was set up and the copy went. NULL when it
    #   was never asked for: before this migration, where there is no sandbox n8n, or for a
    #   revision with no document.
    # - sandbox_at: when the state was last set.
    # - sandbox_workflow_id: the copy's id in the sandbox n8n, kept after the copy is lost so the
    #   gateway can take it back after it restarts.
    # - sandbox_findings: n8n's words when refused.
    #
    # sandbox_sent_back is the revision whose refusal went back to the drafter as an Edit. Only
    # one goes back for each drafted workflow, so it is set once.
    op.execute("""
        ALTER TABLE builder.drafted_revisions
            ADD COLUMN sandbox text
                CHECK (sandbox IN ('building', 'built', 'refused', 'not_answered', 'removed')),
            ADD COLUMN sandbox_at timestamptz,
            ADD COLUMN sandbox_workflow_id text,
            ADD COLUMN sandbox_findings jsonb,
            ADD CONSTRAINT drafted_revisions_sandbox_whole CHECK (
                CASE sandbox
                    WHEN 'built' THEN sandbox_at IS NOT NULL
                        AND sandbox_workflow_id IS NOT NULL AND sandbox_findings IS NULL
                    WHEN 'refused' THEN sandbox_at IS NOT NULL
                        AND sandbox_workflow_id IS NULL AND sandbox_findings IS NOT NULL
                    ELSE (sandbox IS NULL) = (sandbox_at IS NULL) AND sandbox_findings IS NULL
                        AND (sandbox IS NOT NULL OR sandbox_workflow_id IS NULL)
                END
            );

        ALTER TABLE builder.drafted_workflows ADD COLUMN sandbox_sent_back integer;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.drafted_workflows DROP COLUMN sandbox_sent_back;

        ALTER TABLE builder.drafted_revisions
            DROP CONSTRAINT drafted_revisions_sandbox_whole,
            DROP COLUMN sandbox_findings,
            DROP COLUMN sandbox_workflow_id,
            DROP COLUMN sandbox_at,
            DROP COLUMN sandbox;
    """)
