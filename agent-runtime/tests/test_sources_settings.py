import pytest

from agent_runtime.answers import ANSWER_TIMEOUT_SECONDS
from agent_runtime.api import Settings, SettingsError, build_runtime
from tests.test_api import BASE_ENV


def test_every_source_defaults_to_its_public_address_and_nvd_needs_no_key():
    sources = Settings.from_env(BASE_ENV).sources
    assert (sources.maven_base, sources.npm_base) == (
        "https://repo1.maven.org/maven2",
        "https://registry.npmjs.org",
    )
    assert (sources.osv_base, sources.nvd_base) == (
        "https://api.osv.dev",
        "https://services.nvd.nist.gov",
    )
    assert sources.nvd_api_key is None


def test_a_mirror_and_a_key_can_be_set_and_the_key_never_shows_in_a_repr():
    env = {
        **BASE_ENV,
        "MAVEN_REPO_BASE": "https://mirror.internal/maven2",
        "NVD_API_KEY": "nvd-key-1234\n",
    }
    sources = Settings.from_env(env).sources
    assert sources.maven_base == "https://mirror.internal/maven2"
    assert sources.nvd_api_key == "nvd-key-1234"
    assert "nvd-key-1234" not in repr(sources)


@pytest.mark.parametrize("key", ["two words", "line\nbreak", "tab\there"])
def test_a_key_pasted_with_a_space_or_break_inside_is_refused_by_name(key: str):
    with pytest.raises(SettingsError, match="NVD_API_KEY"):
        Settings.from_env({**BASE_ENV, "NVD_API_KEY": key})


def test_the_runtime_is_built_with_every_reader():
    runtime = build_runtime(Settings.from_env(BASE_ENV))
    assert runtime.checker is not None


def test_the_reading_waits_eight_seconds_when_the_settings_say_nothing():
    assert Settings.from_env(BASE_ENV).planner_read_timeout == ANSWER_TIMEOUT_SECONDS


def test_a_self_hosted_model_can_be_given_longer_to_answer():
    env = {**BASE_ENV, "PLANNER_READ_TIMEOUT_SECONDS": "20"}
    assert Settings.from_env(env).planner_read_timeout == 20.0


@pytest.mark.parametrize("seconds", ["eight", "0", "0.5", "26"])
def test_a_reading_timeout_outside_the_short_list_is_refused_by_name(seconds: str):
    with pytest.raises(SettingsError, match="PLANNER_READ_TIMEOUT_SECONDS"):
        Settings.from_env({**BASE_ENV, "PLANNER_READ_TIMEOUT_SECONDS": seconds})
