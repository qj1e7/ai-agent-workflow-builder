from alembic import op

revision = "0062"
down_revision = "0061"


def upgrade() -> None:
    # I28 (ADR 0061, amended 13 Dec 2026): the run digests a version's own stored document had
    # under earlier releases, oldest first, which digest_again keeps as it works the digest out
    # again. A yes asked with one of them is still a yes to that version.
    op.execute(
        "ALTER TABLE builder.use_case_versions"
        " ADD COLUMN digests_before text[] NOT NULL DEFAULT '{}';"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE builder.use_case_versions DROP COLUMN digests_before;")
