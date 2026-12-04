from alembic import op

revision = "0047"
down_revision = "0046"

ONE_RECORD = """
    CREATE UNIQUE INDEX deploys_one_record_per_version ON builder.deploys (use_case_id, version)
        WHERE state IN ('on', 'carried')
"""
DOWNGRADED = "Code from before keeps one record for each version, so this one stopped counting."


def upgrade() -> None:
    # Deploy to live again records the same version once more, with the places held today, after
    # a system it uses moved (DG15). Its records stand beside the one each version has.
    op.execute("DROP INDEX builder.deploys_one_record_per_version")
    op.execute(ONE_RECORD + " AND (subject_id IS NULL OR subject_id NOT LIKE 'again\\_%')")


def downgrade() -> None:
    # Code from before knows one record per version, so each of Deploy to live again's stops
    # counting, kept with why. The record before it names the places that moved, so the sweep of
    # that code turns the workflow off again and its runs stop at their first call.
    op.execute(f"""
        WITH ended AS (
            UPDATE builder.deploys SET state = 'failed', words = '{DOWNGRADED}'
            WHERE state IN ('on', 'carried') AND subject_id LIKE 'again\\_%'
            RETURNING deploy_id
        )
        INSERT INTO builder.deploy_steps (deploy_id, state, by, at, migration)
            SELECT deploy_id, 'failed', NULL, now(), 'builder 0047' FROM ended
    """)
    op.execute("DROP INDEX builder.deploys_one_record_per_version")
    op.execute(ONE_RECORD)
