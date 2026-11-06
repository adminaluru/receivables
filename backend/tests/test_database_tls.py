"""POSTGRES_SSLMODE: the app's and the admin login's connections, and scripts/backup.py's pg_dump, are
encrypted the same way. No database needed: these check what each connection would be opened with.
(Against a real TLS server this is exercised on Azure in 4B; the laptop's PostgreSQL has no TLS.)"""
import ssl

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app import config
from app.config import Settings

CA_FILE = pytest.importorskip("certifi").where()  # any real CA bundle will do for the settings checks
PG = make_url("postgresql+pg8000://hw_admin:x@db.example.com/hourwisely")


@pytest.fixture()
def sslmode(monkeypatch: pytest.MonkeyPatch):
    def use(mode: str, rootcert: str = "") -> None:
        monkeypatch.setenv("POSTGRES_SSLMODE", mode)
        monkeypatch.setenv("POSTGRES_SSLROOTCERT", rootcert)
        config.get_settings.cache_clear()
    yield use
    config.get_settings.cache_clear()


def test_disable_opens_plain_connections(sslmode) -> None:  # noqa: ANN001
    from app.db import connect_args
    sslmode("disable")
    assert "ssl_context" not in connect_args(PG) and "ssl_context" not in connect_args(PG, admin=True)


def test_require_encrypts_without_checking_the_server(sslmode) -> None:  # noqa: ANN001
    from app.db import connect_args
    sslmode("require")
    context = connect_args(PG)["ssl_context"]
    assert context.verify_mode == ssl.CERT_NONE and not context.check_hostname


def test_verify_full_checks_the_certificate_and_the_name(sslmode) -> None:  # noqa: ANN001
    from app.db import connect_args
    sslmode("verify-full", CA_FILE)
    for admin in (False, True):
        context = connect_args(PG, admin=admin)["ssl_context"]
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert connect_args(PG, admin=True)["startup_params"] == {"options": "-c app.system=on"}  # both, together
    assert "startup_params" not in connect_args(PG)


def test_verify_full_without_a_certificate_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="POSTGRES_SSLROOTCERT"):
        Settings(_env_file=None, app_env="production", postgres_sslmode="verify-full")
    with pytest.raises(ValidationError, match="file not found"):
        Settings(_env_file=None, app_env="production", postgres_sslmode="verify-full",
                 postgres_sslrootcert="C:/nowhere/ca.pem")


@pytest.mark.parametrize("mode", ["prefer", "allow", "verify-ca", "REQUIRE", ""])
def test_unknown_sslmodes_refuse_to_start(mode: str) -> None:
    with pytest.raises(ValidationError, match="postgres_sslmode"):
        Settings(_env_file=None, app_env="production", postgres_sslmode=mode)


def test_backups_are_encrypted_like_the_app(sslmode) -> None:  # noqa: ANN001
    from scripts import backup
    sslmode("verify-full", CA_FILE)
    env = backup._env(PG)
    assert (env["PGSSLMODE"], env["PGSSLROOTCERT"], env["PGOPTIONS"]) == ("verify-full", CA_FILE, "-c app.system=on")
    sslmode("disable")
    assert backup._env(PG)["PGSSLMODE"] == "disable" and "PGSSLROOTCERT" not in backup._env(PG)
