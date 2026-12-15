from alembic import op

revision = "0050"
down_revision = "0049"


def upgrade() -> None:
    # The approval control takes the switch's place (ADR 0070, section 1): On becomes Always ask,
    # and Off stays Off. A lower choice always names the two Admins it took. A request to turn
    # approval off that waits now keeps waiting, as the request for Off that it is.
    op.execute("""
        ALTER TABLE orchestration.approval_switch RENAME TO approval_control;
        ALTER TABLE orchestration.approval_control ADD COLUMN choice text;
        UPDATE orchestration.approval_control
            SET choice = CASE WHEN is_on THEN 'always_ask' ELSE 'off' END;
        ALTER TABLE orchestration.approval_control
            DROP COLUMN is_on,
            ALTER COLUMN choice SET NOT NULL,
            ADD CONSTRAINT approval_control_choice
                CHECK (choice IN ('always_ask', 'ask_by_risk', 'off')),
            ADD CONSTRAINT approval_control_lower_names_two
                CHECK (choice = 'always_ask' OR (changed_by IS NOT NULL
                    AND confirmed_by IS NOT NULL AND confirmed_by <> changed_by));

        ALTER TABLE orchestration.confirmations DROP CONSTRAINT confirmations_kind_check;
        UPDATE orchestration.confirmations
            SET kind = 'approval', change = '{"choice": "off"}'::jsonb
            WHERE kind = 'approval_off';
        ALTER TABLE orchestration.confirmations ADD CONSTRAINT confirmations_kind_check
            CHECK (kind IN ('approver', 'model_address', 'admin', 'operator', 'approval'));
    """)
    # Who connected each system: everyone who saved its key since its address or account last
    # changed. Until here a key kept only who saved it last, so a renewal by someone else hid who
    # had chosen the place it points at (ADR 0070, section 2). NULL for a key not saved since: who
    # added it and who saved it last both count then.
    op.execute("ALTER TABLE orchestration.system_keys ADD COLUMN connected_by text[]")
    # The same for Teams posts: everyone who saved one since its flow changed and nobody on the
    # email list before was left. NULL for one not saved since: who connected, renewed and changed
    # it last count then.
    op.execute("ALTER TABLE orchestration.teams_posts ADD COLUMN chosen_by text[]")


def downgrade() -> None:
    # Ask by risk goes back to on, the safe side, and a request for it goes. Its lines of the
    # settings history stay, as they say who chose it while workflows went live with nobody asked.
    op.execute("""
        ALTER TABLE orchestration.teams_posts DROP COLUMN chosen_by;
        ALTER TABLE orchestration.system_keys DROP COLUMN connected_by;

        UPDATE orchestration.settings_changes SET confirmation_id = NULL WHERE confirmation_id IN (
            SELECT id FROM orchestration.confirmations
            WHERE kind = 'approval' AND change ->> 'choice' = 'ask_by_risk'
        );
        DELETE FROM orchestration.confirmations
            WHERE kind = 'approval' AND change ->> 'choice' = 'ask_by_risk';
        ALTER TABLE orchestration.confirmations DROP CONSTRAINT confirmations_kind_check;
        UPDATE orchestration.confirmations
            SET kind = 'approval_off', change = '{"on": false}'::jsonb WHERE kind = 'approval';
        ALTER TABLE orchestration.confirmations ADD CONSTRAINT confirmations_kind_check
            CHECK (kind IN ('approver', 'model_address', 'admin', 'operator', 'approval_off'));

        ALTER TABLE orchestration.approval_control ADD COLUMN is_on boolean;
        UPDATE orchestration.approval_control SET is_on = choice <> 'off';
        ALTER TABLE orchestration.approval_control
            DROP COLUMN choice,
            ALTER COLUMN is_on SET NOT NULL,
            ADD CONSTRAINT approval_switch_off_names_who CHECK (is_on OR changed_by IS NOT NULL);
        ALTER TABLE orchestration.approval_control RENAME TO approval_switch;
    """)
