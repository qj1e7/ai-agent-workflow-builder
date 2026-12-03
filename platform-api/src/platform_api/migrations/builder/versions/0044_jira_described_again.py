from alembic import op

revision = "0044"
down_revision = "0043"


def upgrade() -> None:
    # Before DG13 a record named one Jira for reads and approved changes alike: JIRA_BASE_URL as
    # JIRA_EMAIL, or no address on the practice Jira, where every run then stopped at its first
    # call. Since DG13 Jira has two identities (the lead's security review): Jira, where n8n's
    # Jira block and our reads go with Jira's System key, a read identity, and "Jira, for approved
    # changes", where the write connector writes as the JIRA_ writer account. No SQL can tell
    # which a record's one Jira meant, so the deploys' worker describes Jira again from the
    # version the record names, with the places the platform holds then, and keeps every other
    # system at the place the record named (systems_before). Until it has, within seconds, the
    # version's runs stop at their first call. A press nobody has approved yet, or approved but
    # not yet moved, never counts with places its Approver didn't see: it stays cleared and goes
    # no further, and a new press asks again (press_again). A workflow that is off for a change,
    # as a system that moved, keeps its record, so Put back still finds what moved (the Fable
    # review of DG13, M1). Only deploys on their way or that count.
    op.execute("""
        ALTER TABLE builder.deploys
            ADD COLUMN systems_before jsonb,
            ADD COLUMN press_again boolean NOT NULL DEFAULT false
    """)
    op.execute("""
        UPDATE builder.deploys d SET
            systems = NULL,
            systems_before = CASE WHEN d.state IN ('waiting', 'approved') THEN NULL
                ELSE d.systems END,
            press_again = d.state IN ('waiting', 'approved')
        WHERE d.state IN (
            'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried'
        ) AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(d.systems) AS s WHERE s ->> 'system' = 'Jira'
        ) AND NOT EXISTS (
            SELECT 1 FROM builder.use_cases u
            WHERE u.use_case_id = d.use_case_id AND u.changed_outside_at IS NOT NULL
        )
    """)


def downgrade() -> None:
    # A record the worker has not described again gets back what it named.
    op.execute("""
        UPDATE builder.deploys SET systems = systems_before
        WHERE systems IS NULL AND systems_before IS NOT NULL
    """)
    op.execute("ALTER TABLE builder.deploys DROP COLUMN systems_before, DROP COLUMN press_again")
