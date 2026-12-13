"""The AI model's state from its real calls: Settings and the capability registry say when the
connected model refuses every call, and say it works again once a call is answered."""

from dataclasses import dataclass, replace
from datetime import timedelta

import pytest

from platform_api.db import Database
from platform_api.orchestration.agents import CallsFailed, ModelAccess
from platform_api.orchestration.connections import Connections, ModelUse, model_entry
from platform_api.orchestration.model_settings import SettingsState, StoredModel
from tests.test_settings_http import ACTIVE, KEY

pytestmark = pytest.mark.anyio

ANTHROPIC = replace(ACTIVE, provider="Anthropic", base_url="https://api.anthropic.com")
ACCESS = ModelAccess(
    style=ANTHROPIC.style, base_url=ANTHROPIC.base_url, model=ANTHROPIC.model, api_key=KEY
)
USED_UP = "Anthropic refused the last call: your credit or quota is used up."


@dataclass
class FakeModels:
    """The saved model, and the key it opens to."""

    active: StoredModel | None = ANTHROPIC
    key: str = KEY

    async def view(self) -> SettingsState:
        return SettingsState(True, self.active, None, [])

    async def in_use(self, access: ModelAccess) -> StoredModel | None:
        a = self.active
        if a is None or (a.style, a.base_url, a.model, self.key) != (
            access.style,
            access.base_url,
            access.model,
            access.api_key,
        ):
            return None
        return a


@dataclass
class Model:
    models: FakeModels
    connections: Connections
    use: ModelUse

    async def now(self):
        (model,) = await self.connections.view()
        return model


@pytest.fixture
def model(db: Database) -> Model:
    models = FakeModels()
    connections = Connections(db, [model_entry(models)])
    return Model(models, connections, ModelUse(connections, models))


async def test_a_model_with_no_call_yet_reads_as_its_saved_test_said(model: Model):
    now = await model.now()
    assert (now.state, now.key_ends_in, now.checked_at, now.problem) == (
        "working",
        "x7",
        None,
        None,
    )


async def test_a_call_the_provider_refused_for_credit_shows_at_once_with_what_to_do(model: Model):
    await model.use.seen_calls(ACCESS, "out_of_credit")
    now = await model.now()
    assert (now.state, now.problem, now.fix) == (
        "needs_attention",
        USED_UP,
        "Add credit with the provider, then try again.",
    )
    assert now.key_ends_in == "x7"
    assert [c.id for c in await model.connections.needing_attention()] == ["model"]


async def test_a_key_the_provider_refused_asks_for_a_new_one(model: Model):
    await model.use.seen_calls(ACCESS, "key_refused")
    now = await model.now()
    assert (now.state, now.problem, now.fix) == (
        "needs_attention",
        "Anthropic does not accept the key.",
        "Paste a new key under Settings, AI model.",
    )


async def test_an_answered_call_puts_it_back_at_once(model: Model):
    await model.use.seen_calls(ACCESS, "out_of_credit")
    await model.use.seen_calls(ACCESS, "answered")
    now = await model.now()
    assert (now.state, now.problem, now.fix) == ("working", None, None)
    assert now.last_ok_at is not None
    assert await model.connections.needing_attention() == []


async def test_nobody_answering_shows_only_once_two_calls_in_a_row_agree(model: Model):
    await model.use.seen_calls(ACCESS, "answered")
    await model.use.seen_calls(ACCESS, "unreachable")
    assert (await model.now()).state == "working"
    await model.use.seen_calls(ACCESS, "unreachable")
    now = await model.now()
    assert (now.state, now.problem) == ("not_answering", "Anthropic is not answering.")


async def test_calls_the_provider_fails_say_its_answer_once_two_agree_and_end_on_an_answer(
    model: Model,
):
    """#476: every call answered 400, and Settings still said the model worked."""
    failed = CallsFailed(400, ACCESS.model)
    await model.use.seen_calls(ACCESS, "answered")
    await model.use.seen_calls(ACCESS, failed)
    assert (await model.now()).state == "working"
    await model.use.seen_calls(ACCESS, failed)
    now = await model.now()
    assert (now.state, now.problem, now.fix) == (
        "needs_attention",
        "Anthropic answered 400 to the last call.",
        "Connect again under Settings, AI model, and save to test it.",
    )
    assert now.last_ok_at is not None
    assert [c.id for c in await model.connections.needing_attention()] == ["model"]
    await model.use.seen_calls(ACCESS, "answered")
    assert ((await model.now()).state, (await model.now()).problem) == ("working", None)


@pytest.mark.parametrize("status", [429, 503])
async def test_a_busy_or_broken_provider_is_not_working_right_now(model: Model, status: int):
    for _ in range(2):
        await model.use.seen_calls(ACCESS, CallsFailed(status, ACCESS.model))
    now = await model.now()
    assert (now.state, now.problem, now.fix) == (
        "not_answering",
        f"Anthropic answered {status} to the last call.",
        "Nothing to change yet. Try again in a few minutes.",
    )


async def test_a_failed_call_with_another_model_changes_nothing(model: Model):
    # The drafter calls its own model with the saved key, which says nothing of the saved model.
    for _ in range(2):
        await model.use.seen_calls(ACCESS, CallsFailed(400, "claude-sonnet-5-5"))
    assert (await model.now()).state == "working"


async def test_a_call_with_another_model_or_key_changes_nothing(model: Model):
    other_key = ACCESS.model_copy(update={"api_key": "sk" + "-another-key-not-real-q2"})
    other_model = ACCESS.model_copy(update={"model": "claude-sonnet-5-5"})
    for access in (other_key, other_model):
        await model.use.seen_calls(access, "out_of_credit")
    assert (await model.now()).state == "working"


async def test_a_model_saved_again_starts_with_no_history(model: Model):
    await model.use.seen_calls(ACCESS, "out_of_credit")
    model.models.active = replace(ANTHROPIC, at=ANTHROPIC.at + timedelta(minutes=5))
    assert (await model.now()).state == "working"


async def test_no_model_is_not_set_up_whatever_a_call_found_before(model: Model):
    await model.use.seen_calls(ACCESS, "out_of_credit")
    model.models.active = None
    now = await model.now()
    assert (now.state, now.fix) == ("not_set_up", "Add an AI model under Settings, AI model.")


async def test_what_is_kept_holds_no_key_and_no_hint(model: Model, db: Database):
    await model.use.seen_calls(ACCESS, "out_of_credit")
    async with db.transaction("orchestration") as uow:
        rows = await (
            await uow.conn.execute("SELECT * FROM orchestration.connection_checks")
        ).fetchall()
    assert len(rows) == 1
    assert KEY not in repr(rows) and "x7" not in repr(rows)
