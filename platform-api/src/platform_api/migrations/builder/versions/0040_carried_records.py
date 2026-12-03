from alembic import op

revision = "0040"
down_revision = "0039"

PATHS = "'save_schedule', 'add_the_yes_back', 'engine_move'"


def upgrade() -> None:
    # A carry path makes a new n8n version from a deployed one, such as Save schedule (ADR 0061,
    # section 4; DEPLOY-GATE-PLAN DG7). It writes a record in state carried, which counts as
    # deployed as one that is on does. The record names its path and the record it came from,
    # which the code checks the new version against, so it is only the change that path may
    # make. Moving a workflow off the shared run workflow has no record to come from: code lays
    # it out from the version in use, as the backfill in 0037 records a version from before
    # Deploy to live. A carried record keeps its source's approval.
    #
    # A use case's version still has one record that counts. A run's first call finds the record
    # by the run digest the platform stored for the n8n version it runs, so a lookup by use case
    # and run digest gets its own index. Nothing is rewritten: every row the old rules allowed,
    # these allow.
    op.execute(f"""
        ALTER TABLE builder.deploys
            ADD COLUMN carried_path text CHECK (carried_path IN ({PATHS})),
            ADD COLUMN carried_from text REFERENCES builder.deploys (deploy_id),
            DROP CONSTRAINT deploys_state_check,
            ADD CONSTRAINT deploys_state_check CHECK (state IN (
                'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on',
                'carried', 'test_failed', 'failed', 'declined', 'withdrawn', 'expired'
            )),
            ADD CONSTRAINT deploys_carried_names_its_path
                CHECK ((state = 'carried') = (carried_path IS NOT NULL)
                    AND (carried_path IS NULL OR carried_path = 'engine_move'
                        OR carried_from IS NOT NULL)),
            DROP CONSTRAINT deploys_approved_names_who,
            ADD CONSTRAINT deploys_approved_names_who
                CHECK (approval <> 'asked'
                    OR state NOT IN ('approved', 'moved', 'tested', 'on', 'carried')
                    OR approved_by IS NOT NULL),
            DROP CONSTRAINT deploys_moved_names_its_version,
            ADD CONSTRAINT deploys_moved_names_its_version
                CHECK (state NOT IN ('moved', 'tested', 'on', 'carried')
                    OR (version IS NOT NULL AND n8n_version_id IS NOT NULL));
        DROP INDEX builder.deploys_one_record_per_version;
        CREATE UNIQUE INDEX deploys_one_record_per_version ON builder.deploys (use_case_id, version)
            WHERE state IN ('on', 'carried');
        CREATE INDEX deploys_counted_by_digest ON builder.deploys (use_case_id, run_digest)
            WHERE state IN ('on', 'carried');
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM builder.deploy_steps WHERE deploy_id IN (
            SELECT deploy_id FROM builder.deploys WHERE state = 'carried'
        );
        DELETE FROM builder.deploys WHERE state = 'carried';
        DROP INDEX builder.deploys_counted_by_digest;
        DROP INDEX builder.deploys_one_record_per_version;
        CREATE UNIQUE INDEX deploys_one_record_per_version ON builder.deploys (use_case_id, version)
            WHERE state = 'on';
        ALTER TABLE builder.deploys
            DROP CONSTRAINT deploys_moved_names_its_version,
            ADD CONSTRAINT deploys_moved_names_its_version
                CHECK (state NOT IN ('moved', 'tested', 'on')
                    OR (version IS NOT NULL AND n8n_version_id IS NOT NULL)),
            DROP CONSTRAINT deploys_approved_names_who,
            ADD CONSTRAINT deploys_approved_names_who
                CHECK (approval <> 'asked' OR state NOT IN ('approved', 'moved', 'tested', 'on')
                    OR approved_by IS NOT NULL),
            DROP CONSTRAINT deploys_carried_names_its_path,
            DROP CONSTRAINT deploys_state_check,
            ADD CONSTRAINT deploys_state_check CHECK (state IN (
                'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on',
                'test_failed', 'failed', 'declined', 'withdrawn', 'expired'
            )),
            DROP COLUMN carried_from,
            DROP COLUMN carried_path;
    """)
