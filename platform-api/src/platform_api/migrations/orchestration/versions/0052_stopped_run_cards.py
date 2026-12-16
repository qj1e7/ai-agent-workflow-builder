from alembic import op

revision = "0052"
down_revision = "0051"


def upgrade() -> None:
    # The practice Teams copy also keeps the card that says a live run stopped, which asks for no
    # approval (issue #516).
    op.execute("""
        ALTER TABLE orchestration.teams_stub_messages ALTER COLUMN approval_id DROP NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.teams_stub_messages WHERE approval_id IS NULL;
        ALTER TABLE orchestration.teams_stub_messages ALTER COLUMN approval_id SET NOT NULL;
    """)
