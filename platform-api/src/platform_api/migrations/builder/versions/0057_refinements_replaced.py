from alembic import op
from sqlalchemy import text

revision = "0057"
down_revision = "0056"


def upgrade() -> None:
    # A refinement that ended with nothing kept holds its version only while the practice result
    # it worked from is the one shown (browser check of 025bc0203). Once the version was tried
    # on practice systems again, as a result an older grade graded is, Fix it for me or Refine it
    # may start again. replaced_at marks such a refinement when the next one starts, so one
    # refinement for each version still holds among those not replaced.
    op.execute("""
        ALTER TABLE builder.change_refinements ADD COLUMN replaced_at timestamptz;
        DROP INDEX builder.change_refinements_one_for_each_candidate;
        CREATE UNIQUE INDEX change_refinements_one_for_each_candidate
            ON builder.change_refinements (change_id, digest)
            WHERE refined_digest IS NULL
              AND replaced_at IS NULL
              AND (handed_back_why IS NULL OR handed_back_why NOT IN ('not_taken', 'time_limit'));
        ALTER TABLE builder.drafted_refinements ADD COLUMN replaced_at timestamptz;
        ALTER TABLE builder.drafted_refinements
            DROP CONSTRAINT drafted_refinements_drafted_id_revision_key;
        CREATE UNIQUE INDEX drafted_refinements_one_for_each_revision
            ON builder.drafted_refinements (drafted_id, revision)
            WHERE replaced_at IS NULL;
    """)


def downgrade() -> None:
    # Going back puts one refinement for each version back, which a released attempt breaks.
    # Released rows are the audit log of paid attempts, so nothing deletes them to make room
    # (safety review of 111d7a669).
    released = (
        op.get_bind()
        .execute(
            text(
                "SELECT 'builder.change_refinements ' || fix_id FROM builder.change_refinements"
                " WHERE replaced_at IS NOT NULL"
                " UNION ALL SELECT 'builder.drafted_refinements ' || fix_id"
                " FROM builder.drafted_refinements WHERE replaced_at IS NOT NULL ORDER BY 1"
            )
        )
        .scalars()
        .all()
    )
    if released:
        raise RuntimeError(
            "downgrade past 0057 is one-way once an attempt was released; replaced rows are the"
            f" audit log. {len(released)} released: {', '.join(released)}"
        )
    op.execute("""
        DROP INDEX builder.drafted_refinements_one_for_each_revision;
        ALTER TABLE builder.drafted_refinements
            ADD CONSTRAINT drafted_refinements_drafted_id_revision_key
            UNIQUE (drafted_id, revision);
        ALTER TABLE builder.drafted_refinements DROP COLUMN replaced_at;
        DROP INDEX builder.change_refinements_one_for_each_candidate;
        CREATE UNIQUE INDEX change_refinements_one_for_each_candidate
            ON builder.change_refinements (change_id, digest)
            WHERE refined_digest IS NULL
              AND (handed_back_why IS NULL OR handed_back_why NOT IN ('not_taken', 'time_limit'));
        ALTER TABLE builder.change_refinements DROP COLUMN replaced_at;
    """)
