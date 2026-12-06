from alembic import op

revision = "0053"
down_revision = "0052"


def upgrade() -> None:
    # A change's or a fix's version doesn't stay in n8n's draft (ADR 0061, amended 6 Dec 2026,
    # m6). When its deploy ends without going live, the platform writes the version in use back
    # over n8n's draft. n8n gives every save that changes a block a new version id, so the draft
    # is the version in use under an id of its own. Each such id is kept here with the version
    # in use it copies and the run digest of what n8n holds under it, as read back after the save
    # (the Fable review of D5, m8), so the version check finds the record that
    # counts for the version in use, as it does for a version the platform stored again (Roll
    # back, Undo, Put back). n8n runs a draft only by hand, so this counts for a Test run of the
    # live workflow and never puts anything live.
    op.execute("""
        CREATE TABLE builder.drafts_put_back (
            n8n_version_id text PRIMARY KEY,
            use_case_id text NOT NULL REFERENCES builder.use_cases (use_case_id),
            version integer NOT NULL,
            digest text NOT NULL,
            deploy_id text NOT NULL REFERENCES builder.deploys (deploy_id),
            put_at timestamptz NOT NULL
        );
        CREATE INDEX drafts_put_back_by_use_case ON builder.drafts_put_back (use_case_id, digest);
        GRANT SELECT, INSERT, UPDATE ON builder.drafts_put_back TO wab_builder;

        -- A put back that can't happen, as the workflow is no longer on or paused or n8n's draft
        -- changed since, is tried a few rounds, then left for good (the Fable review of D5, m7).
        CREATE TABLE builder.put_back_tries (
            deploy_id text PRIMARY KEY REFERENCES builder.deploys (deploy_id),
            tries integer NOT NULL CHECK (tries > 0),
            last_why text NOT NULL,
            left_at timestamptz
        );
        GRANT SELECT, INSERT, UPDATE ON builder.put_back_tries TO wab_builder;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE builder.put_back_tries")
    op.execute("DROP TABLE builder.drafts_put_back")
