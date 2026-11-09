"""GET /api/meta: no sign-in, says only whether this is the public demo and when it resets."""
import pytest
from fastapi.testclient import TestClient

from app import config


def _as(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_outside_demo_it_says_not_the_demo_and_nothing_more(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                                           app_env: str) -> None:
    _as(monkeypatch, APP_ENV=app_env)
    try:
        response = client.get("/api/meta")
    finally:
        config.get_settings.cache_clear()
    assert response.status_code == 200
    assert response.json() == {"demo": False, "demo_reset_time": None, "demo_time_zone": None}


def test_the_demo_says_when_it_resets_without_a_sign_in(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _as(monkeypatch, APP_ENV="demo", DEMO_RESET_TIME="04:30", DEMO_PASSWORD="never-shown-1234")
    try:
        response = client.get("/api/meta")
    finally:
        config.get_settings.cache_clear()
    assert response.json() == {"demo": True, "demo_reset_time": "04:30", "demo_time_zone": "America/Chicago"}
    assert "never-shown-1234" not in response.text
