"""APP_ENV fails closed: it must be exactly "production", "demo" or "development"; missing, blank or
unknown values refuse to start. Development-only tools (the seed script) refuse to run anywhere else.
No database needed."""
import pytest
from pydantic import ValidationError

from app import config
from app.config import NotDevelopment, Settings, require_development


def test_missing_app_env_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    with pytest.raises(ValidationError, match="app_env"):
        Settings(_env_file=None)


@pytest.mark.parametrize("value", ["", " ", " development", "development ", "Development", "DEVELOPMENT"])
def test_blank_or_misspelt_app_env_refuses_to_start(value: str) -> None:
    with pytest.raises(ValidationError, match="app_env"):
        Settings(_env_file=None, app_env=value)


@pytest.mark.parametrize("value", ["staging", "dev", "prod", "Demo", "demo ", "test", "Production"])
def test_unknown_app_env_refuses_to_start(value: str) -> None:
    with pytest.raises(ValidationError, match="app_env"):
        Settings(_env_file=None, app_env=value)


def test_missing_app_env_stops_get_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """The real entry point: the app, scripts and the seed all go through get_settings()."""
    empty_env = tmp_path / ".env"
    empty_env.write_text("")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", empty_env)
    try:
        config.get_settings.cache_clear()
        with pytest.raises(ValidationError, match="app_env"):
            config.get_settings()
    finally:
        config.get_settings.cache_clear()


@pytest.mark.parametrize("value", ["production", "demo", "development"])
def test_exact_values_are_accepted(value: str) -> None:
    assert Settings(_env_file=None, app_env=value).app_env == value


@pytest.mark.parametrize(("value", "demo"), [("production", False), ("demo", True), ("development", False)])
def test_only_demo_is_demo(value: str, demo: bool) -> None:
    assert Settings(_env_file=None, app_env=value).is_demo is demo


def test_development_only_tools_refuse_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        monkeypatch.setenv("APP_ENV", "production")
        config.get_settings.cache_clear()
        with pytest.raises(NotDevelopment):
            require_development()
        monkeypatch.setenv("APP_ENV", "demo")
        config.get_settings.cache_clear()
        with pytest.raises(NotDevelopment):
            require_development()
        monkeypatch.setenv("APP_ENV", "development")
        config.get_settings.cache_clear()
        require_development()  # allowed
    finally:
        config.get_settings.cache_clear()
