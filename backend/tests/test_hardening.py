"""Hardening for a public URL (P4-06): startup guards, API docs and security headers outside
development. The startup checks only read settings; no database needed for them."""
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from tests.conftest import capture_mail
from app.config import Settings
from app.frontend import mount_frontend
from app.main import _startup_checks, api_docs
from app.startup_checks import app_base_url_problem, database_login_problems
from app.security_headers import add_security_headers

ADMIN_PASSWORD = "Adm1n-Str0ng-Pass"
APP_PASSWORD = "App-Str0ng-Pass-9"
DEMO_ALLOWLIST = "owner@hourwisely.com"


def _settings(**kw) -> Settings:
    base = {"app_env": "production", "postgres_db": "hourwisely", "postgres_user": "hw_admin",
            "postgres_password": ADMIN_PASSWORD, "app_db_user": "hw_app", "app_db_password": APP_PASSWORD}
    return Settings(_env_file=None, **(base | kw))


@pytest.fixture()
def production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A complete, valid production configuration; tests break one setting at a time."""
    env = {"APP_ENV": "production", "MIGRATE_ON_STARTUP": "true", "JWT_SECRET": "x" * 40, "DATABASE_URL": "",
           "POSTGRES_DB": "hourwisely", "POSTGRES_USER": "hw_admin", "POSTGRES_PASSWORD": ADMIN_PASSWORD,
           "APP_DB_USER": "hw_app", "APP_DB_PASSWORD": APP_PASSWORD, "APP_BASE_URL": "https://demo.example.com",
           "UPLOAD_DIR": str(tmp_path / "uploads"), "CHECKPOINT_DB_PATH": str(tmp_path / "ckpt.db")}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    yield monkeypatch
    config.get_settings.cache_clear()


def _start(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    _startup_checks()


# ------------------------------------------------------------- database logins
def test_separate_strong_logins_start(production: pytest.MonkeyPatch) -> None:
    _start(production)


@pytest.mark.parametrize("app_user", ["hw_admin", "HW_ADMIN", "Hw_Admin"])
def test_app_login_with_the_admin_user_name_refuses_to_start(production: pytest.MonkeyPatch, app_user: str) -> None:
    with pytest.raises(RuntimeError, match="APP_DB_USER is the admin login"):
        _start(production, APP_DB_USER=app_user)


def test_blank_app_login_refuses_to_start(production: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="APP_DB_USER is not set"):
        _start(production, APP_DB_USER="")


def test_app_login_with_the_admin_password_refuses_to_start(production: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="same as the admin login's password") as err:
        _start(production, APP_DB_PASSWORD=ADMIN_PASSWORD)
    assert ADMIN_PASSWORD not in str(err.value)  # never print a password


def test_database_url_admin_login_is_compared_decoded(production: pytest.MonkeyPatch) -> None:
    """DATABASE_URL percent-encodes the password; the comparison uses the raw value."""
    password = "p@ss:w/rd#1-Strong"
    url = "postgresql+pg8000://hw_admin:p%40ss%3Aw%2Frd%231-Strong@db:5432/hourwisely"
    with pytest.raises(RuntimeError, match="same as the admin login's password"):
        _start(production, DATABASE_URL=url, APP_DB_PASSWORD=password)


@pytest.mark.parametrize("weak", ["admin", "changeme", "change-me", "password", "postgres", "Password", " admin ", ""])
@pytest.mark.parametrize("field", ["postgres_password", "app_db_password"])
def test_blank_or_default_passwords_are_refused(field: str, weak: str) -> None:
    problems = database_login_problems(_settings(**{field: weak}))
    assert any("blank or a well-known default" in p for p in problems)


def test_weak_password_refuses_to_start(production: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="APP_DB_PASSWORD is blank or a well-known default"):
        _start(production, APP_DB_PASSWORD="changeme")


def test_demo_keeps_every_production_login_guard(production: pytest.MonkeyPatch) -> None:
    """Demo is production with fictional data: nothing about the logins is relaxed."""
    _start(production, APP_ENV="demo", EMAIL_ALLOWLIST=DEMO_ALLOWLIST)
    with pytest.raises(RuntimeError, match="APP_DB_PASSWORD is blank or a well-known default"):
        _start(production, APP_ENV="demo", EMAIL_ALLOWLIST=DEMO_ALLOWLIST, APP_DB_PASSWORD="changeme")
    with pytest.raises(RuntimeError, match="APP_DB_USER is the admin login"):
        _start(production, APP_ENV="demo", EMAIL_ALLOWLIST=DEMO_ALLOWLIST, APP_DB_USER="hw_admin")


@pytest.mark.parametrize("allowlist", ["", "   "])
def test_demo_without_an_email_allowlist_refuses_to_start(production: pytest.MonkeyPatch, allowlist: str) -> None:
    """P4-20: in demo, email may only reach listed people; a blank list would let it reach anyone."""
    with pytest.raises(RuntimeError, match="EMAIL_ALLOWLIST is blank"):
        _start(production, APP_ENV="demo", EMAIL_ALLOWLIST=allowlist)


def test_only_demo_requires_the_email_allowlist(production: pytest.MonkeyPatch) -> None:
    _start(production, EMAIL_ALLOWLIST="")  # production: real email to real people
    _start(production, APP_ENV="development", EMAIL_ALLOWLIST="")


def test_development_only_warns_about_a_shared_login(production: pytest.MonkeyPatch) -> None:
    _start(production, APP_ENV="development", APP_DB_USER="", POSTGRES_PASSWORD="postgres")


# ------------------------------------------------------------- API docs
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_off_outside_development(path: str) -> None:
    assert TestClient(FastAPI(**api_docs("production"))).get(path).status_code == 404
    assert TestClient(FastAPI(**api_docs("demo"))).get(path).status_code == 404
    assert TestClient(FastAPI(**api_docs("development"))).get(path).status_code == 200


# ------------------------------------------------------------- security headers
def test_every_response_carries_the_security_headers(client: TestClient) -> None:
    for response in (client.get("/api/health"), client.get("/api/receipts")):  # 200 and 401
        h = response.headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"
        assert "camera=(self)" in h["permissions-policy"]
        csp = h["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
        assert "img-src 'self' data: blob:" in csp  # previews and the Step 6 camera photo
        assert "font-src 'self' data:;" in csp  # fonts Vite embeds in the CSS
        assert "googleapis" not in csp and "gstatic" not in csp  # every font is self-hosted
        assert "strict-transport-security" not in h  # development: no HSTS


@pytest.mark.parametrize("app_env", ["production", "demo"])
def test_hsts_outside_development_is_max_age_only(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                                  app_env: str) -> None:
    monkeypatch.setenv("APP_ENV", app_env)
    config.get_settings.cache_clear()
    assert client.get("/api/health").headers["strict-transport-security"] == "max-age=31536000"


def test_the_built_ui_carries_the_headers_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<div id=root></div>")
    monkeypatch.setenv("APP_ENV", "production")
    config.get_settings.cache_clear()
    app = FastAPI()
    add_security_headers(app)
    mount_frontend(app, dist)
    page = TestClient(app).get("/approve/some-token")
    assert page.status_code == 200 and page.headers["referrer-policy"] == "no-referrer"
    assert "content-security-policy" in page.headers and "strict-transport-security" in page.headers
    config.get_settings.cache_clear()


# ------------------------------------------------------------- email links
@pytest.mark.parametrize("base_url", ["", "  ", "http://demo.example.com", "demo.example.com", "https://",
                                      "https://localhost:5173", "https://127.0.0.1", "https://127.0.1.1:8000",
                                      "https://[::1]", "https://0.0.0.0", "https://app.localhost", "https://LOCALHOST"])
def test_a_missing_or_local_app_base_url_refuses_to_start(production: pytest.MonkeyPatch, base_url: str) -> None:
    assert app_base_url_problem(base_url)
    with pytest.raises(RuntimeError, match="APP_BASE_URL"):
        _start(production, APP_BASE_URL=base_url)
    with pytest.raises(RuntimeError, match="APP_BASE_URL"):
        _start(production, APP_ENV="demo", EMAIL_ALLOWLIST=DEMO_ALLOWLIST, APP_BASE_URL=base_url)


@pytest.mark.parametrize("base_url", ["https://demo.hourwisely.com", "https://demo.hourwisely.com/"])
def test_a_public_https_app_base_url_starts(production: pytest.MonkeyPatch, base_url: str) -> None:
    _start(production, APP_BASE_URL=base_url)


def test_development_allows_a_local_app_base_url(production: pytest.MonkeyPatch) -> None:
    _start(production, APP_ENV="development", APP_BASE_URL="http://localhost:5173")


def test_email_links_use_app_base_url_and_never_localhost(client: TestClient, admin_headers: dict,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """A client approval request (the email whose link a stranger clicks): every link in it is
    APP_BASE_URL + a path."""
    from tests.test_client_approvals import CA, _setup
    s = _setup(client, admin_headers, monkeypatch)
    monkeypatch.setenv("APP_BASE_URL", "https://demo.example.com/")
    config.get_settings.cache_clear()
    with capture_mail() as sent:
        assert client.post(CA, headers=admin_headers, json=s["range"]).status_code == 201
    links = [link for mail in sent for link in re.findall(r"https?://\S+", mail["body"])]
    assert links and all(link.startswith("https://demo.example.com/approve/") for link in links)
    assert not any(local in mail["body"] for mail in sent for local in ("localhost", "127.0.0.1"))


# ------------------------------------------------------------- visitor IP behind the tunnel
def test_trusting_cf_connecting_ip_needs_the_trusted_networks(production: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_NETWORKS"):
        _start(production, TRUST_CF_CONNECTING_IP="true", TRUSTED_PROXY_NETWORKS="")
    _start(production, TRUST_CF_CONNECTING_IP="true", TRUSTED_PROXY_NETWORKS="172.30.0.0/24")


@pytest.mark.parametrize("networks", ["172.30.0.0/33", "not-a-network", "172.30.0.0/24, 300.1.1.1"])
def test_a_misspelt_trusted_network_refuses_to_start(networks: str) -> None:
    with pytest.raises(ValueError):
        _settings(trusted_proxy_networks=networks)


def test_the_visitor_ip_source_is_logged(production: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO", logger="receipt_app"):
        _start(production, TRUST_CF_CONNECTING_IP="true", TRUSTED_PROXY_NETWORKS="172.30.0.0/24")
    assert "CF-Connecting-IP on requests from 172.30.0.0/24" in caplog.text
    caplog.clear()
    with caplog.at_level("INFO", logger="receipt_app"):
        _start(production, TRUST_CF_CONNECTING_IP="false")
    assert "the connection address; CF-Connecting-IP ignored" in caplog.text


# ------------------------------------------------------------- migrations as a separate step
@pytest.mark.parametrize(("app_env", "setting", "expected"), [
    ("development", "", True), ("production", "", False), ("demo", "", False), ("production", "true", True),
    ("development", "false", False)])
def test_migrations_at_startup_default_on_in_development_only(app_env: str, setting: str, expected: bool) -> None:
    s = Settings(_env_file=None, app_env=app_env, migrate_on_startup=setting)
    assert s.migrate_at_startup is expected


def test_the_web_app_without_migrations_starts_without_the_admin_password(production: pytest.MonkeyPatch) -> None:
    _start(production, MIGRATE_ON_STARTUP="false", POSTGRES_PASSWORD="")


@pytest.mark.parametrize("env", [
    {"POSTGRES_PASSWORD": ADMIN_PASSWORD},
    {"POSTGRES_PASSWORD": "", "DATABASE_URL": f"postgresql+pg8000://hw_admin:{ADMIN_PASSWORD}@db:5432/hourwisely"}])
def test_the_web_app_without_migrations_refuses_the_admin_password(production: pytest.MonkeyPatch, env: dict) -> None:
    with pytest.raises(RuntimeError, match="MIGRATE_ON_STARTUP is off") as err:
        _start(production, MIGRATE_ON_STARTUP="false", **env)
    assert ADMIN_PASSWORD not in str(err.value)


def test_the_web_app_without_migrations_still_checks_its_own_login(production: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="APP_DB_PASSWORD is blank or a well-known default"):
        _start(production, MIGRATE_ON_STARTUP="false", POSTGRES_PASSWORD="", APP_DB_PASSWORD="changeme")
    with pytest.raises(RuntimeError, match="APP_DB_USER is the admin login"):
        _start(production, MIGRATE_ON_STARTUP="false", POSTGRES_PASSWORD="", APP_DB_USER="HW_ADMIN")
