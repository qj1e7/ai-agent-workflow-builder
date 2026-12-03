from alembic import op

revision = "0042"
down_revision = "0041"

GRADED = ("use_case_versions", "drafted_revisions", "changes")
DROP_CHECK = (
    "ALTER TABLE builder.use_case_versions DROP CONSTRAINT IF EXISTS use_case_versions_grade_check"
)


def upgrade() -> None:
    # The safety checker grades a version can_run or cant_run (ADR 0061, section 5): a stop
    # makes it cant_run, and a risk note never does. A version's grade under the old names is
    # trusted by none (the Fable review of DG10, minor 4): it becomes ungraded, cant_run with no
    # grading mark, so the first call refuses it until the versions sweep grades it under the
    # new rules, which it does first, at start. A drafted revision or a change that was safe
    # reads can_run, since Deploy to live and a change's deploy grade it again before n8n holds
    # it. Neither grade makes a version deployed: only a deploy record does. Run twice, the
    # second run changes nothing.
    op.execute(DROP_CHECK)
    op.execute("""
        UPDATE builder.use_case_versions SET grade = 'cant_run', graded_by = NULL
        WHERE grade IN ('safe', 'writes_refused', 'needs_a_fix')
    """)
    for table in GRADED[1:]:
        op.execute(f"""
            UPDATE builder.{table}
            SET grade = CASE WHEN grade = 'safe' THEN 'can_run' ELSE 'cant_run' END
            WHERE grade IN ('safe', 'writes_refused', 'needs_a_fix')
        """)
    op.execute("""
        ALTER TABLE builder.use_case_versions
            ADD CONSTRAINT use_case_versions_grade_check CHECK (grade IN ('can_run', 'cant_run'))
    """)


def downgrade() -> None:
    op.execute(DROP_CHECK)
    for table in GRADED:
        op.execute(f"""
            UPDATE builder.{table}
            SET grade = CASE WHEN grade = 'can_run' THEN 'safe' ELSE 'needs_a_fix' END
            WHERE grade IN ('can_run', 'cant_run')
        """)
    op.execute("""
        ALTER TABLE builder.use_case_versions
            ADD CONSTRAINT use_case_versions_grade_check
            CHECK (grade IN ('safe', 'writes_refused', 'needs_a_fix'))
    """)
