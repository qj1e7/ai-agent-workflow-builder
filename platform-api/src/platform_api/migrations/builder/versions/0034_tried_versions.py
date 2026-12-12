from alembic import op

revision = "0034"
down_revision = "0033"


def upgrade() -> None:
    # A version an Approver said yes to, a fix's (ADR 0055, section 7) or a change's (ADR 0058,
    # decision 5), as the builder wrote it into n8n beside the version in use for its one test
    # run. n8n_version_id is the draft n8n holds for it, document the version as approved and
    # digest the digest its approval names. It is written before the test run starts, so the
    # version check knows the draft that run runs. A version nobody approved is never here.
    op.execute("""
        CREATE TABLE builder.tried_versions (
            n8n_version_id text PRIMARY KEY,
            use_case_id text NOT NULL REFERENCES builder.use_cases (use_case_id),
            document jsonb NOT NULL,
            digest text NOT NULL,
            tried_by text NOT NULL,
            tried_at timestamptz NOT NULL
        );
        GRANT SELECT, INSERT ON builder.tried_versions TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE builder.tried_versions;")
