"""Database settings: the URL is built from parts so any password character is safe."""
import pytest

from app.config import Settings

TRICKY = "p@ss:w/rd#%?&123@"


def _settings(**kw) -> Settings:
    # _env_file=None: ignore the developer's real backend/.env during tests
    return Settings(_env_file=None, app_env="production", **kw)


def test_parts_build_url_with_special_characters() -> None:
    url = _settings(postgres_db="ReportingDB", postgres_user="postgres", postgres_password=TRICKY).sqlalchemy_url()
    assert url.host == "localhost" and url.port == 5432
    assert url.database == "ReportingDB" and url.username == "postgres"
    assert url.password == TRICKY  # survives intact — no manual encoding needed
    assert url.drivername == "postgresql+pg8000"


def test_database_url_takes_precedence() -> None:
    url = _settings(database_url="sqlite:///x.db", postgres_db="ReportingDB", postgres_user="postgres").sqlalchemy_url()
    assert url.get_backend_name() == "sqlite"


def test_password_never_rendered_in_logs() -> None:
    url = _settings(postgres_db="d", postgres_user="u", postgres_password=TRICKY).sqlalchemy_url()
    assert TRICKY not in url.render_as_string(hide_password=True)


def test_missing_config_gives_clear_error() -> None:
    with pytest.raises(RuntimeError, match="POSTGRES_DB"):
        _settings().sqlalchemy_url()
