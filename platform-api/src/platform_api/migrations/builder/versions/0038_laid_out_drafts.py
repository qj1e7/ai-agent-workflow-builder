from alembic import op

revision = "0038"
down_revision = "0037"


def upgrade() -> None:
    # A Planner layout is kept as a draft that the platform's n8n doesn't hold until Deploy to
    # live moves it there (ADR 0061, DEPLOY-GATE-PLAN DG5). So a workflow carried in n8n names
    # its workflow there once it is moved, and a draft may name none yet. A version keeps its
    # document and grade together, and n8n's version id once n8n holds it. Nothing is rewritten:
    # every row the old rules allowed, these allow.
    op.execute("""
        ALTER TABLE builder.use_cases
            DROP CONSTRAINT use_cases_own_has_workflow,
            ADD CONSTRAINT use_cases_own_has_workflow
                CHECK (engine = 'shared_run' OR n8n_workflow_id IS NOT NULL OR draft);
        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_n8n_whole,
            ADD CONSTRAINT use_case_versions_n8n_whole
                CHECK ((document IS NULL) = (grade IS NULL)
                    AND (n8n_version_id IS NULL OR document IS NOT NULL));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.use_case_versions
            DROP CONSTRAINT use_case_versions_n8n_whole,
            ADD CONSTRAINT use_case_versions_n8n_whole
                CHECK ((n8n_version_id IS NULL) = (document IS NULL)
                    AND (n8n_version_id IS NULL) = (grade IS NULL));
        ALTER TABLE builder.use_cases
            DROP CONSTRAINT use_cases_own_has_workflow,
            ADD CONSTRAINT use_cases_own_has_workflow
                CHECK (engine = 'shared_run' OR n8n_workflow_id IS NOT NULL);
    """)
