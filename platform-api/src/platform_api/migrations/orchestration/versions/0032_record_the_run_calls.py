from alembic import op

revision = "0032"
down_revision = "0031"


def upgrade() -> None:
    # Record the run, the ninth block of our node pack, makes a call of its own kind (ADR 0051,
    # section 3).
    op.execute("""
        ALTER TABLE orchestration.node_calls DROP CONSTRAINT node_calls_kind_check;
        ALTER TABLE orchestration.node_calls ADD CONSTRAINT node_calls_kind_check
            CHECK (kind IN ('record', 'read', 'agent', 'propose', 'ask', 'write', 'tell'));
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.node_calls WHERE kind = 'record';
        ALTER TABLE orchestration.node_calls DROP CONSTRAINT node_calls_kind_check;
        ALTER TABLE orchestration.node_calls ADD CONSTRAINT node_calls_kind_check
            CHECK (kind IN ('read', 'agent', 'propose', 'ask', 'write', 'tell'));
    """)
