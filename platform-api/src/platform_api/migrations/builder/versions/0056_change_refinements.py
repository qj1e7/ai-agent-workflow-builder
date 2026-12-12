from alembic import op

revision = "0056"
down_revision = "0055"


def upgrade() -> None:
    # Fix it for me when a change's practice cases fail (ADR 0055, amended 9 Dec 2026, I4): one
    # row for each refinement of one change's candidate (digest), kept as a drafted workflow's
    # refinement is (0028), before its token is minted, with the same ends_by. Its id has a
    # fix's shape, since the coordinator runs it as a fix, but it is never in builder.fixes.
    #
    # refined_digest is the candidate it kept from the refined plan, with the plan's key, so
    # asking again with the same plan answers the same. unchanged says every case passed on the
    # candidate as checked, so nothing new was kept. The rest is as a drafted refinement's.
    #
    # One refinement for each candidate, while it holds that candidate: once a fix is kept, the
    # candidate it started from may come back when the copy opens again (I15) and be fixed again,
    # a start the agent runtime never took ('not_taken') tried nothing, and a fix that ran out
    # of time ('time_limit') kept nothing, so each may be tried again.
    #
    # builder.changes.refined_by names who asked for the refinement that made its candidate,
    # who is then a party to its Deploy to live, as its opener and its presser are.
    op.execute("""
        CREATE TABLE builder.change_refinements (
            fix_id text PRIMARY KEY,
            change_id text NOT NULL REFERENCES builder.changes (change_id),
            digest text NOT NULL,
            asked_by text NOT NULL,
            started_at timestamptz NOT NULL,
            ends_by timestamptz NOT NULL,
            refined_digest text,
            refined_key text,
            unchanged boolean NOT NULL DEFAULT false,
            proposed_at timestamptz,
            handed_back_at timestamptz,
            handed_back_why text,
            writer_calls integer NOT NULL DEFAULT 0,
            explainer_calls integer NOT NULL DEFAULT 0,
            simulated jsonb NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE UNIQUE INDEX change_refinements_one_for_each_candidate
            ON builder.change_refinements (change_id, digest)
            WHERE refined_digest IS NULL
              AND (handed_back_why IS NULL OR handed_back_why NOT IN ('not_taken', 'time_limit'));
        CREATE INDEX change_refinements_by_change
            ON builder.change_refinements (change_id, started_at DESC);
        CREATE TABLE builder.change_refinement_events (
            fix_id text NOT NULL REFERENCES builder.change_refinements (fix_id),
            kind text NOT NULL
                CHECK (kind IN ('fix_handoff', 'fix_round', 'fix_proposed', 'fix_handed_back')),
            number integer NOT NULL,
            data jsonb NOT NULL,
            at timestamptz NOT NULL,
            PRIMARY KEY (fix_id, kind, number)
        );
        GRANT SELECT, INSERT, UPDATE ON builder.change_refinements TO wab_builder;
        GRANT SELECT, INSERT ON builder.change_refinement_events TO wab_builder;
        ALTER TABLE builder.changes ADD COLUMN refined_by text;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE builder.changes DROP COLUMN refined_by;
        DROP TABLE builder.change_refinement_events;
        DROP TABLE builder.change_refinements;
    """)
