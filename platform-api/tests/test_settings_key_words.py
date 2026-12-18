"""What a person reads when the platform has no settings key: what is off, and who sets the key.
An Admin can't act on a variable's name, so SETTINGS_ENCRYPTION_KEY stays in logs, the startup
refusal and the docs, which whoever runs the platform reads."""

import pytest

from platform_api.orchestration import system_keys, teams_setup
from platform_api.orchestration.connections import model_probe
from platform_api.orchestration.model_settings import SettingsOff, SettingsState
from platform_api.orchestration.n8n_credentials import CANT_KEEP_SIGN_IN

WHO_SETS_IT = "Ask whoever runs the platform to set its settings key."


class _NoSettingsKey:
    async def view(self) -> SettingsState:
        return SettingsState(False, None, None, [])


async def _model_connection_words() -> str:
    reading = await model_probe(_NoSettingsKey())()
    assert reading.state == "not_set_up" and reading.problem is not None
    return reading.problem


@pytest.mark.parametrize(
    ("what", "words"),
    [
        ("AI model settings", SettingsOff().message),
        ("Sign-ins", CANT_KEEP_SIGN_IN.words),
        ("Systems", system_keys.CantKeep().words),
        ("Teams posts", teams_setup.CANT_KEEP),
    ],
)
def test_a_refusal_for_want_of_the_settings_key_says_what_is_off_and_who_sets_it(
    what: str, words: str
):
    assert "SETTINGS_ENCRYPTION_KEY" not in words
    assert words.startswith(what)
    assert words.endswith(WHO_SETS_IT)


@pytest.mark.anyio
async def test_the_ai_model_connection_says_it_in_the_same_words():
    words = await _model_connection_words()
    assert words == SettingsOff().message
    assert "SETTINGS_ENCRYPTION_KEY" not in words
