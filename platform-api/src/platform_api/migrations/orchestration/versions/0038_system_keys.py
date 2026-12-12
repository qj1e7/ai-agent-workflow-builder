from alembic import op

revision = "0038"
down_revision = "0037"


def upgrade() -> None:
    # System keys (ADR 0061, section 4, DG9). The platform's keys in n8n become the keys on
    # Settings, Systems: one a system, which any Operator adds or renews. The table keeps n8n's
    # record of each key, so today's three keys keep their ids and their n8n stamps, and the
    # sweep goes on trusting them (Appendix E). `system` is the Systems catalogue's id, which
    # was jira, github or slack before.
    #
    # source 'settings' is a key Key Vault gives through the platform's settings, whose secret is
    # read from there at each start. source 'operator' is one an Operator added on Settings,
    # Systems, whose fields are sealed under SETTINGS_ENCRYPTION_KEY, as a model key is (ADR
    # 0022). address and account are what the deploy record keeps for the system. The startup
    # seed fills them for today's three keys with the values deploy records hold now, so nothing
    # live pauses at the upgrade.
    #
    # Each add and renewal is a row of the settings history too, area 'systems'.
    op.execute("""
        ALTER TABLE orchestration.n8n_keys RENAME TO system_keys;
        ALTER TABLE orchestration.system_keys
            ADD COLUMN address text,
            ADD COLUMN account text,
            ADD COLUMN source text NOT NULL DEFAULT 'settings',
            ADD COLUMN sealed text,
            ADD COLUMN added_by text,
            ADD COLUMN added_at timestamptz,
            ADD COLUMN updated_by text,
            ADD COLUMN updated_at timestamptz,
            ADD COLUMN state text NOT NULL DEFAULT 'not_tested',
            ADD COLUMN state_words text,
            ADD COLUMN tested_at timestamptz,
            ADD CONSTRAINT system_keys_id_fits_n8n CHECK (char_length(id) <= 16),
            ADD CONSTRAINT system_keys_source CHECK (source IN ('settings', 'operator')),
            ADD CONSTRAINT system_keys_operator_sealed
                CHECK ((source = 'operator') = (sealed IS NOT NULL)),
            ADD CONSTRAINT system_keys_state
                CHECK (state IN ('working', 'not_working', 'not_tested'));
        UPDATE orchestration.system_keys SET added_at = checked_at WHERE added_at IS NULL;
        ALTER TABLE orchestration.system_keys ALTER COLUMN added_at SET NOT NULL;

        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model', 'approval', 'systems'));
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM orchestration.settings_changes WHERE area = 'systems';
        ALTER TABLE orchestration.settings_changes DROP CONSTRAINT settings_changes_area_check;
        ALTER TABLE orchestration.settings_changes ADD CONSTRAINT settings_changes_area_check
            CHECK (area IN ('people', 'model', 'approval'));
        DELETE FROM orchestration.system_keys WHERE source = 'operator';
        ALTER TABLE orchestration.system_keys
            DROP CONSTRAINT system_keys_id_fits_n8n,
            DROP CONSTRAINT system_keys_source,
            DROP CONSTRAINT system_keys_operator_sealed,
            DROP CONSTRAINT system_keys_state,
            DROP COLUMN address,
            DROP COLUMN account,
            DROP COLUMN source,
            DROP COLUMN sealed,
            DROP COLUMN added_by,
            DROP COLUMN added_at,
            DROP COLUMN updated_by,
            DROP COLUMN updated_at,
            DROP COLUMN state,
            DROP COLUMN state_words,
            DROP COLUMN tested_at;
        ALTER TABLE orchestration.system_keys RENAME TO n8n_keys;
    """)
