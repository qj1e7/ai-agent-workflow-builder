from alembic import op

revision = "0044"
down_revision = "0043"


def upgrade() -> None:
    # Before DG13 a record named one Jira for reads and approved changes alike: JIRA_BASE_URL as
    # JIRA_EMAIL, or no address on the practice Jira, where every run then stopped at its first
    # call. Since DG13 Jira has two identities (the lead's security review): Jira, where n8n's
    # Jira block and our reads go with Jira's System key, a read identity, and "Jira, for approved
    # changes", where the write connector writes as the JIRA_ writer account. No SQL can tell
    # which a record's one Jira meant, so each record that names Jira is described again from the
    # version it names, with the places the platform holds then, as builder 0041 did for GitHub,
    # Teams and email. Those places come from the platform's settings only: DG9 refused Jira on
    # Settings, Systems and handed back any Operator's key. Until the deploys' worker has, within
    # seconds, the version's runs stop at their first call. Only deploys on their way or that
    # count. Run twice, it clears the same deploys, and the worker describes them to the same
    # places.
    op.execute("""
        UPDATE builder.deploys SET systems = NULL
        WHERE state IN (
            'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried'
        ) AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(systems) AS s WHERE s ->> 'system' = 'Jira'
        )
    """)


def downgrade() -> None:
    # Nothing to put back: the worker wrote each deploy's systems again.
    pass
