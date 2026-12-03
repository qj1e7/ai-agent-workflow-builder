from alembic import op

revision = "0041"
down_revision = "0040"


def upgrade() -> None:
    # Before DG7 the platform held no address for GitHub with no key, nor for Teams or email, so
    # DG4 to DG6 recorded them with none. A system recorded with no address is never in place, and
    # DG7 asks that at a run's first call, so every run of such a version stopped there (DG7
    # safety review, M1). Clearing what the record says it uses makes the deploys' worker work it
    # out again from the version the record names, with the addresses the platform holds now, as
    # it does for a backfilled record. Until it has, the version's runs stop at their first call.
    # A deploy still on its way, pressed to tested, keeps what its press described when it turns
    # on, so it is cleared too and described again before or once it is on.
    # Only deploys on their way or that count, and only those naming a system with no address. Run
    # twice, the second run finds none, or only deploys the worker has not reached yet.
    op.execute("""
        UPDATE builder.deploys SET systems = NULL
        WHERE state IN (
            'pressed', 'waiting', 'approved', 'approval_off', 'moved', 'tested', 'on', 'carried'
        ) AND EXISTS (
            SELECT 1 FROM jsonb_array_elements(systems) AS s WHERE s ->> 'address' IS NULL
        )
    """)


def downgrade() -> None:
    # Nothing to put back: the worker wrote each deploy's systems again.
    pass
