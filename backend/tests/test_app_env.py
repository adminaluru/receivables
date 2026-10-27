"""APP_ENV: production unless set otherwise; development-only tools (the seed script) refuse to run
anywhere else. No database needed."""
import pytest
from pydantic import ValidationError

from app import config
from app.config import NotDevelopment, Settings, require_development


def test_production_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    assert Settings(_env_file=None).app_env == "production"


@pytest.mark.parametrize("value", ["staging", "Production", "dev", ""])
def test_only_production_or_development_is_accepted(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env=value)


def test_development_only_tools_refuse_outside_development(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        monkeypatch.setenv("APP_ENV", "production")
        config.get_settings.cache_clear()
        with pytest.raises(NotDevelopment):
            require_development()
        monkeypatch.setenv("APP_ENV", "development")
        config.get_settings.cache_clear()
        require_development()  # allowed
    finally:
        config.get_settings.cache_clear()
