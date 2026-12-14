"""What platform-api does as it starts, before any run can start (ENGINE-PLAN E11): it ends each
run left on the shared run workflow, moves the workflows still on it, and sweeps every workflow
n8n carries, which grades each again under this release's rules."""

from typing import Any

import psycopg
import pytest

from platform_api import wiring
from platform_api.app import create_app
from platform_api.auth import ConfigError
from platform_api.builder.moves import Moves
from platform_api.builder.sweep import VersionsSweep
from platform_api.orchestration.service import Orchestrator
from tests.conftest import PostgresUrls, truncate_all
from tests.support import TestClient
from tests.test_ready import env_for


def test_the_platform_ends_old_runs_moves_and_sweeps_before_any_run_starts(
    postgres: PostgresUrls, monkeypatch: pytest.MonkeyPatch
):
    truncate_all(postgres.owner)
    said: list[str] = []

    async def ended(self: Orchestrator) -> list[Any]:
        said.append("old runs ended")
        return []

    async def moved(self: Moves) -> dict[str, Any]:
        said.append("moved")
        return {}

    async def swept(self: VersionsSweep, use_case_id: str | None = None) -> list[Any]:
        said.append("swept")
        return []

    starts = wiring.Runner.start

    def runs_may_start(self: wiring.Runner) -> None:
        said.append("runs may start")
        starts(self)

    monkeypatch.setattr(Orchestrator, "stop_old_engine_runs", ended)
    monkeypatch.setattr(Moves, "move_all", moved)
    monkeypatch.setattr(VersionsSweep, "sweep", swept)
    monkeypatch.setattr(wiring.Runner, "start", runs_may_start)
    env = {
        **env_for(postgres),
        "N8N_OWNER_EMAIL": "owner@example.com",
        "N8N_OWNER_PASSWORD": "Aa1secret",
    }
    with TestClient(create_app(env)):
        pass

    assert said[:4] == ["old runs ended", "moved", "swept", "runs may start"]


NO_ADMIN = "Nobody holds the Admin role. Set FIRST_ADMINS to two work emails"
OIDC = {"AUTH_MODE": "oidc", "OIDC_ISSUER": "https://idp.test", "OIDC_AUDIENCE": "platform-api"}
FIRST_PEOPLE = {
    "FIRST_OPERATOR": "jo@ncs.example",
    "FIRST_APPROVERS": "jo@ncs.example,mei@ncs.example",
}


def roles_on_the_list(postgres: PostgresUrls) -> dict[str, tuple[bool, bool, bool]]:
    with psycopg.connect(postgres.owner) as conn:
        rows = conn.execute(
            "SELECT email, is_operator, is_approver, is_admin FROM orchestration.people "
            "WHERE removed_at IS NULL"
        ).fetchall()
    return {email: (operator, approver, admin) for email, operator, approver, admin in rows}


def test_with_real_sign_in_the_platform_refuses_to_start_until_first_admins_is_set(
    postgres: PostgresUrls,
):
    truncate_all(postgres.owner)
    env = {**env_for(postgres), **OIDC, **FIRST_PEOPLE}
    with pytest.raises(ConfigError, match=NO_ADMIN), TestClient(create_app(env)):
        pass
    assert roles_on_the_list(postgres) == {
        "jo@ncs.example": (True, True, False),
        "mei@ncs.example": (False, True, False),
    }
    with TestClient(create_app({**env, "FIRST_ADMINS": "mei@ncs.example,sam@ncs.example"})):
        pass
    assert roles_on_the_list(postgres) == {
        "jo@ncs.example": (True, True, False),
        "mei@ncs.example": (False, True, True),
        "sam@ncs.example": (False, False, True),
    }
    with TestClient(create_app({**env, "FIRST_ADMINS": "jo@ncs.example,new@ncs.example"})):
        pass
    assert len(roles_on_the_list(postgres)) == 3


def test_a_new_platform_with_only_first_admins_refuses_to_start_and_adds_nobody(
    postgres: PostgresUrls,
):
    truncate_all(postgres.owner)
    env = {**env_for(postgres), **OIDC, "FIRST_ADMINS": "mei@ncs.example,sam@ncs.example"}
    with (
        pytest.raises(ConfigError, match="The People list is empty. Set FIRST_OPERATOR"),
        TestClient(create_app(env)),
    ):
        pass
    assert roles_on_the_list(postgres) == {}


def test_a_dev_stack_from_before_the_admin_role_starts_with_alice_and_bob_as_admins(
    postgres: PostgresUrls,
):
    truncate_all(postgres.owner)
    plant(postgres, "alice", True, True)
    plant(postgres, "bob", False, True)
    plant(postgres, "carol", True, False)
    with TestClient(create_app(env_for(postgres))):
        pass
    assert {e: admin for e, (_, _, admin) in roles_on_the_list(postgres).items()} == {
        "alice@example.test": True,
        "bob@example.test": True,
        "carol@example.test": False,
    }


def test_a_dev_stack_with_no_seed_admin_on_its_list_refuses_to_start(postgres: PostgresUrls):
    truncate_all(postgres.owner)
    plant(postgres, "carol", True, False)
    with pytest.raises(ConfigError, match=NO_ADMIN), TestClient(create_app(env_for(postgres))):
        pass


def plant(postgres: PostgresUrls, person: str, operator: bool, approver: bool) -> None:
    """A person on a list from before the Admin role, as an existing stack has them."""
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO orchestration.people (id, email, display, is_operator, is_approver, "
            "added_by, added_at) VALUES (%s, %s, %s, %s, %s, 'deploy', now())",
            (person, f"{person}@example.test", person.capitalize(), operator, approver),
        )
