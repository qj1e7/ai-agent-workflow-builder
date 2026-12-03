from alembic import op

revision = "0043"
down_revision = "0042"


def upgrade() -> None:
    # Before DG13 the platform held no address for the practice Jira, so every record that names
    # Jira on a stack with no JIRA_BASE_URL named it with none, and a system with no address is
    # never in place: each run of such a version stopped at its first call. Since DG13 Jira's
    # place is its System key's, which always has an address, so these records are described
    # again from the version they name, as builder 0041 did for GitHub, Teams and email. Until
    # the deploys' worker has, within seconds, the version's runs stop at their first call, as
    # they did before. Only deploys on their way or that count, and only those naming Jira with
    # no address. Run twice, the second run finds none, or only deploys the worker has not
    # reached yet.
    op.execute("""
        UPDATE builder.deploys SET systems = NULL
        WHERE state IN (
            'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried'
        ) AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(systems) AS s
            WHERE s ->> 'system' = 'Jira' AND s ->> 'address' IS NULL
        )
    """)


def downgrade() -> None:
    # Nothing to put back: the worker wrote each deploy's systems again.
    pass
