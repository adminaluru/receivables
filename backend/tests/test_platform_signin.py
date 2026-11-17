"""The platform admin web sign-in and pages (P7-06a, D-26).

Sign-in needs the password AND an authenticator code (never the same code twice); wrong codes count
toward the lockout; each app's cookie or token is refused on the other's address and routes answer
on their own address only; the demo has none of it; sessions end when the admin is deactivated,
after 30 idle minutes (automatic refreshes don't count) or when the authenticator is set up again;
everything is audited in a trail the app's login can't change; platform requests never turn on the
every-company mode; and the responses carry only the agreed fields.
"""
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.conftest import ADMIN_EMAIL, capture_mail, login, make_user

P = "http://admin.localhost"     # the platform address
C = "http://testserver"          # the company app's address
ORIGIN = {"Origin": P}
EMAIL, PASSWORD = "me@platform.example", "platform-pass-1"


def _db():
    from app.db import session_factory
    return session_factory()()


class Platform:
    """The signed-in-able platform admin, with a clock for the authenticator's 30-second steps."""

    def __init__(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.platform import totp
        self.client = client
        self.step = totp.current_step()
        monkeypatch.setattr(totp, "current_step", lambda now=None: self.step)

    def secret(self, email: str = EMAIL) -> str:
        from app.models import PlatformAdmin
        from app.platform import totp
        with _db() as db:
            return totp.decrypt(db.scalar(select(PlatformAdmin).where(PlatformAdmin.email == email)).totp_secret_encrypted)

    def code(self, email: str = EMAIL, step: int | None = None) -> str:
        from app.platform import totp
        return totp.code_at(self.secret(email), self.step if step is None else step)

    def tick(self) -> None:
        """Move on 30 seconds, so a new code is due."""
        self.step += 1

    def sign_in(self, email: str = EMAIL, password: str = PASSWORD, code: str | None = None):  # noqa: ANN201
        return self.client.post(f"{P}/api/platform/sign-in", headers=ORIGIN,
                                json={"email": email, "password": password,
                                      "code": self.code(email) if code is None else code})

    def cookie(self) -> str:
        return self.client.cookies.get("hw_platform", domain="admin.localhost")


@pytest.fixture()
def platform(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Platform]:
    from app import config
    from scripts import platform_admin
    monkeypatch.setenv("PLATFORM_HOST", "admin.localhost")
    monkeypatch.setenv("PLATFORM_TOTP_KEY", Fernet.generate_key().decode())
    config.get_settings.cache_clear()
    assert platform_admin.create(EMAIL, "Plat Form", password=PASSWORD) == 0
    assert platform_admin.totp_setup(EMAIL, show=False) == 0
    yield Platform(client, monkeypatch)
    config.get_settings.cache_clear()


def _audit() -> list[tuple[str, str, dict]]:
    from app.models import PlatformAuditEntry
    with _db() as db:
        return [(e.action, e.admin_email, e.detail) for e in db.scalars(select(PlatformAuditEntry).order_by(PlatformAuditEntry.id))]


def _session_row():  # noqa: ANN202
    from app.models import PlatformSession
    with _db() as db:
        return db.scalar(select(PlatformSession).order_by(PlatformSession.id.desc()))


def _age_session(**fields: timedelta) -> None:
    from app.models import PlatformSession
    now = datetime.now(timezone.utc)
    with _db() as db:
        row = db.scalar(select(PlatformSession).order_by(PlatformSession.id.desc()))
        for name, ago in fields.items():
            setattr(row, name, now - ago)
        db.commit()


# ---------------------------------------------------------------- signing in
def test_sign_in_needs_the_password_and_the_code(platform: Platform) -> None:
    c = platform.client
    assert platform.sign_in(code="").status_code == 401                      # no second step: no session
    assert platform.sign_in(code="000000" if platform.code() != "000000" else "111111").status_code == 401
    assert platform.sign_in(password="wrong-password").status_code == 401   # right code, wrong password
    assert c.post(f"{P}/api/platform/sign-in", headers=ORIGIN, json={"email": EMAIL, "password": PASSWORD}
                  ).status_code == 422                                       # the code is required
    assert c.get(f"{P}/api/platform/me").status_code == 401
    platform.tick()
    r = platform.sign_in()
    assert r.status_code == 200, r.text
    assert r.json() == {"email": EMAIL, "full_name": "Plat Form", "idle_minutes": 30}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/platform" in cookie
    assert "domain=" not in cookie                                           # host-only: this address alone
    assert c.get(f"{P}/api/platform/me").json()["email"] == EMAIL
    assert [a for a, _, _ in _audit()][-1] == "signin"
    assert [d.get("reason") for a, _, d in _audit() if a == "signin_failed"] == ["code", "code", "password"]


def test_a_code_is_never_accepted_twice(platform: Platform) -> None:
    code = platform.code()
    assert platform.sign_in(code=code).status_code == 200
    assert platform.client.post(f"{P}/api/platform/sign-out", headers=ORIGIN).status_code == 204
    assert platform.client.get(f"{P}/api/platform/me").status_code == 401
    assert platform.sign_in(code=code).status_code == 401                    # same code, same 30 seconds
    assert platform.sign_in(code=platform.code(step=platform.step - 1)).status_code == 401  # an older one
    assert ("signin_failed", EMAIL, {"reason": "code"}) in _audit()
    platform.tick()
    assert platform.sign_in().status_code == 200                             # the next code works


def test_wrong_codes_count_toward_the_lockout_and_unlock_clears_it(platform: Platform) -> None:
    from scripts import platform_admin
    for _ in range(5):
        assert platform.sign_in(code="12345x").status_code == 401
    assert platform.sign_in().status_code == 429                             # even the right code now
    assert [a for a, _, _ in _audit()].count("signin_locked") == 1
    assert platform_admin.unlock(EMAIL) == 0
    assert platform.sign_in().status_code == 200
    actions = [a for a, _, _ in _audit()]
    assert "signin_blocked" in actions and "unlocked" in actions


def test_a_company_account_cannot_sign_in_on_the_platform(platform: Platform) -> None:
    from tests.conftest import ADMIN_PASSWORD
    r = platform.client.post(f"{P}/api/platform/sign-in", headers=ORIGIN,
                             json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD, "code": "123456"})
    assert r.status_code == 401
    assert ("signin_failed", "", {"reason": "unknown_email"}) in _audit()


# ---------------------------------------------------------------- two addresses, two cookies
def test_each_apps_sign_in_is_refused_on_the_other(platform: Platform, admin_headers: dict) -> None:
    c = platform.client
    assert platform.sign_in().status_code == 200
    cookie = {"Cookie": f"hw_platform={platform.cookie()}"}
    c.cookies.clear()  # from here on, only what each request carries itself
    assert c.get(f"{P}/api/platform/me", headers=cookie).status_code == 200
    # the platform's cookie means nothing to the company app, on either address
    assert c.get(f"{C}/api/auth/me", headers=cookie).status_code == 401
    assert c.get(f"{C}/api/platform/me", headers=cookie).status_code == 404  # no platform here at all
    # the company's token means nothing on the platform
    assert c.get(f"{P}/api/platform/me", headers=admin_headers).status_code == 401
    # and each app's routes don't exist on the other's address
    assert c.get(f"{P}/api/auth/me", headers=admin_headers).status_code == 404
    assert c.post(f"{P}/api/auth/login", json={"email": ADMIN_EMAIL, "password": "x"}).status_code == 404
    assert c.get(f"{P}/api/admin/users", headers=admin_headers).status_code == 404
    assert c.get(f"{C}/api/platform/companies", headers=cookie).status_code == 404
    assert c.get(f"{P}/api/health").status_code == 200                       # only the health check is shared
    assert c.get(f"{C}/api/auth/me", headers=admin_headers).status_code == 200


def test_changes_must_come_from_the_platform_page(platform: Platform) -> None:
    body = {"email": EMAIL, "password": PASSWORD, "code": platform.code()}
    c = platform.client
    assert c.post(f"{P}/api/platform/sign-in", json=body).status_code == 403
    assert c.post(f"{P}/api/platform/sign-in", headers={"Origin": "https://evil.example"}, json=body).status_code == 403
    assert c.post(f"{P}/api/platform/sign-in", headers={"Origin": C}, json=body).status_code == 403
    assert c.post(f"{P}/api/platform/sign-in", headers=ORIGIN, json=body).status_code == 200
    r = c.put(f"{P}/api/platform/companies/1/ai-limit", json={"dollars": "5"})
    assert r.status_code == 403


@pytest.mark.parametrize("change", [{"APP_ENV": "demo"}, {"PLATFORM_HOST": ""}, {"PLATFORM_TOTP_KEY": ""},
                                    {"PLATFORM_TOTP_KEY": "not-a-key"}])
def test_no_platform_sign_in_in_the_demo_or_without_its_settings(platform: Platform, monkeypatch: pytest.MonkeyPatch,
                                                                 change: dict) -> None:
    from app import config
    code = platform.code()
    for name, value in change.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    assert config.get_settings().platform_signin_problem
    r = platform.sign_in(code=code)
    assert r.status_code == 404
    assert platform.client.get(f"{P}/api/platform/me").status_code == 404


# ---------------------------------------------------------------- sessions ending
def test_a_deactivated_admin_is_signed_out_and_the_last_admin_stays(platform: Platform) -> None:
    from scripts import platform_admin
    assert platform.sign_in().status_code == 200
    assert platform_admin.set_active(EMAIL, False) == 1                      # the last active admin: refused
    assert platform_admin.create("two@platform.example", "Two", password=PASSWORD) == 0
    assert platform_admin.set_active(EMAIL, False) == 0
    assert platform.client.get(f"{P}/api/platform/me").status_code == 401
    platform.tick()
    assert platform.sign_in().status_code == 401                             # and can't sign in again
    assert platform_admin.set_active(EMAIL, True) == 0
    platform.tick()
    assert platform.sign_in().status_code == 200
    actions = [a for a, _, _ in _audit()]
    assert "deactivated" in actions and "activated" in actions


def test_sign_out_all_and_a_password_reset_end_every_session(platform: Platform) -> None:
    from scripts import platform_admin
    assert platform.sign_in().status_code == 200
    assert platform_admin.sign_out_all(EMAIL) == 0
    assert platform.client.get(f"{P}/api/platform/me").status_code == 401
    platform.tick()
    assert platform.sign_in().status_code == 200
    assert platform_admin.reset_password(EMAIL, password="platform-pass-2") == 0
    assert platform.client.get(f"{P}/api/platform/me").status_code == 401
    platform.tick()
    assert platform.sign_in(password="platform-pass-2").status_code == 200


def test_thirty_idle_minutes_end_a_session_and_automatic_refreshes_dont_count(platform: Platform) -> None:
    c = platform.client
    assert platform.sign_in().status_code == 200
    background = {"X-Hw-Background": "1"}
    _age_session(last_active_at=timedelta(minutes=29))
    before = _session_row().last_active_at
    assert c.get(f"{P}/api/platform/health", headers=background).status_code == 200
    assert _session_row().last_active_at == before                           # the refresh did not count
    assert c.get(f"{P}/api/platform/me").status_code == 200                  # a user action does
    assert _session_row().last_active_at > before
    _age_session(last_active_at=timedelta(minutes=31))
    assert c.get(f"{P}/api/platform/health", headers=background).status_code == 401
    assert _session_row() is None                                            # ended and deleted
    platform.tick()
    assert platform.sign_in().status_code == 200
    _age_session(created_at=timedelta(hours=12, minutes=1))                  # 12 hours in all, however busy
    assert c.get(f"{P}/api/platform/me").status_code == 401
    assert [d["reason"] for a, _, d in _audit() if a == "session_ended"] == ["idle", "too_long"]


def test_setting_up_the_authenticator_again_shuts_out_the_old_one(platform: Platform) -> None:
    from app.models import PlatformAdmin
    from scripts import platform_admin
    old_secret = platform.secret()
    assert platform.sign_in().status_code == 200
    assert platform_admin.totp_setup(EMAIL, show=False) == 0
    assert platform.client.get(f"{P}/api/platform/me").status_code == 401   # the session ended
    new_secret = platform.secret()
    assert new_secret != old_secret
    from app.platform import totp
    platform.tick()
    assert platform.sign_in(code=totp.code_at(old_secret, platform.step)).status_code == 401
    assert platform.sign_in().status_code == 200
    with _db() as db:
        stored = db.scalar(select(PlatformAdmin)).totp_secret_encrypted
    assert new_secret not in stored                                          # stored encrypted
    with pytest.raises(Exception):
        Fernet(Fernet.generate_key()).decrypt(stored.encode())               # and useless without the key
    assert ("authenticator_replaced", EMAIL) in [(a, e) for a, e, _ in _audit()]


# ---------------------------------------------------------------- the pages
def test_add_a_company_emails_the_owner_and_shows_no_password(platform: Platform) -> None:
    from app.models import Company, OutgoingEmail, User
    from app.services import email_outbox
    c = platform.client
    assert platform.sign_in().status_code == 200
    body = {"name": "Globex Corp", "slug": "globex", "owner_email": "Jo@Globex.example", "owner_name": "Jo Smith"}
    r = c.post(f"{P}/api/platform/companies", headers=ORIGIN, json=body)
    assert r.status_code == 400 and "Email isn't set up" in r.json()["detail"]  # no email: nothing created
    with _db() as db:
        assert db.scalar(select(Company).where(Company.slug == "globex")) is None
    with capture_mail() as sent:
        for bad in ({"slug": "Globex Corp"}, {"slug": "kalven"}, {"owner_email": ADMIN_EMAIL}, {"name": " "}):
            assert c.post(f"{P}/api/platform/companies", headers=ORIGIN, json={**body, **bad}).status_code == 400, bad
        r = c.post(f"{P}/api/platform/companies", headers=ORIGIN, json=body)
        assert r.status_code == 201, r.text
        assert set(r.json()) == {"id", "slug", "owner_email", "email_queued", "temporary_password_expires_at"}
        assert r.json()["email_queued"] is True
        assert sent == []                                                    # queued; the mail worker sends it
        with _db() as db:
            queued = db.scalar(select(OutgoingEmail).where(OutgoingEmail.to_addresses == "jo@globex.example"))
            assert queued.contains_secret and queued.kind == "temporary_password"
        assert email_outbox.deliver_due() >= 1
    temp = [m for m in sent if m["to"] == ["jo@globex.example"]][0]["body"].split("Temporary password: ")[1].split()[0]
    assert temp not in r.text
    assert c.post(f"{C}/api/auth/login", json={"email": "jo@globex.example", "password": temp}).status_code == 200
    with _db() as db:
        owner = db.scalar(select(User).where(User.email == "jo@globex.example"))
        assert owner.role == "owner" and owner.must_change_password
    assert ("company_created", EMAIL) in [(a, e) for a, e, _ in _audit()]
    rows = {row["slug"]: row for row in c.get(f"{P}/api/platform/companies").json()}
    assert rows["globex"]["owner_email"] == "jo@globex.example" and rows["globex"]["owners"] == 1


def test_the_monthly_ai_limit_is_set_on_the_page(platform: Platform) -> None:
    c = platform.client
    assert platform.sign_in().status_code == 200
    kalven = next(r for r in c.get(f"{P}/api/platform/companies").json() if r["slug"] == "kalven")
    url = f"{P}/api/platform/companies/{kalven['id']}/ai-limit"
    r = c.put(url, headers=ORIGIN, json={"dollars": "40"})
    assert r.status_code == 200 and (r.json()["ai_limit_cents"], r.json()["ai_limit_is_default"]) == (4000, False)
    for bad in ("-1", "lots", "999999999"):
        assert c.put(url, headers=ORIGIN, json={"dollars": bad}).status_code == 400, bad
    r = c.put(url, headers=ORIGIN, json={"dollars": ""})
    assert r.json()["ai_limit_is_default"] is True and r.json()["ai_limit_cents"] is None  # laptop default: none
    assert c.put(f"{P}/api/platform/companies/99999/ai-limit", headers=ORIGIN, json={"dollars": "1"}).status_code == 404
    limits = [d for a, _, d in _audit() if a == "ai_limit_set"]
    assert [d.get("after_cents") for d in limits] == [4000, None]


COMPANY_FIELDS = {"id", "name", "slug", "status", "created_at", "owner_name", "owner_email", "owners", "admins",
                  "employees", "ai_limit_cents", "ai_limit_is_default", "ai_spent_cents", "agents_stopped",
                  "agents_stopped_count"}
HEALTH_FIELDS = {"companies_active", "companies_suspended", "runs_24h", "runs_failed_24h", "jobs_waiting",
                 "emails_waiting", "emails_given_up_7d", "agents_off", "runner_paused"}


def test_platform_responses_carry_only_the_agreed_fields(platform: Platform, admin_headers: dict) -> None:
    c = platform.client
    make_user(c, admin_headers, "secret.employee@kalven.example")            # a person the platform never sees
    assert platform.sign_in().status_code == 200
    me = c.get(f"{P}/api/platform/me")
    companies = c.get(f"{P}/api/platform/companies")
    health = c.get(f"{P}/api/platform/health")
    assert set(me.json()) == {"email", "full_name", "idle_minutes"}
    assert companies.json() and all(set(row) == COMPANY_FIELDS for row in companies.json())
    assert set(health.json()) == HEALTH_FIELDS
    kalven = next(r for r in companies.json() if r["slug"] == "kalven")
    assert kalven["owner_email"] == ADMIN_EMAIL and kalven["employees"] >= 1
    for r in (me, companies, health):
        assert "secret.employee" not in r.text


def test_platform_requests_never_turn_on_the_every_company_mode(platform: Platform,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Checked on the connection itself, for every platform route."""
    from app import tenancy
    seen: list[tuple[str, str]] = []
    original = tenancy._push

    def watch(info: dict, connection) -> None:  # noqa: ANN001
        original(info, connection)
        if info.get("platform"):
            value = (connection.execute(text("SELECT current_setting('app.system', true)")).scalar()
                     if connection.dialect.name == "postgresql" else tenancy._database_scope(info)[1])
            seen.append((info.get("company_id"), value or "off"))
    monkeypatch.setattr(tenancy, "_push", watch)

    c = platform.client
    assert platform.sign_in().status_code == 200
    assert c.get(f"{P}/api/platform/me").status_code == 200
    assert c.get(f"{P}/api/platform/companies").status_code == 200
    assert c.get(f"{P}/api/platform/health").status_code == 200
    with capture_mail():
        assert c.post(f"{P}/api/platform/companies", headers=ORIGIN,
                      json={"name": "Initech", "slug": "initech", "owner_email": "bill@initech.example"}).status_code == 201
    company_id = next(r["id"] for r in c.get(f"{P}/api/platform/companies").json() if r["slug"] == "initech")
    assert c.put(f"{P}/api/platform/companies/{company_id}/ai-limit", headers=ORIGIN, json={"dollars": "3"}).status_code == 200
    assert c.post(f"{P}/api/platform/sign-out", headers=ORIGIN).status_code == 204
    assert seen and {value for _, value in seen} == {"off"}
    assert company_id in {cid for cid, _ in seen}                            # scoped to the one new company


def test_a_platform_session_cannot_look_across_companies(platform: Platform) -> None:
    # The fixture points the app at this run's test database (without it, the app's own settings were used).
    from app.db import session_factory
    from app.tenancy import PlatformSystemMode, mark_platform, unscoped
    with session_factory()() as db:
        mark_platform(db)
        with pytest.raises(PlatformSystemMode):
            with unscoped(db):
                pass


def test_the_platform_trail_can_only_be_added_to(platform: Platform) -> None:
    from sqlalchemy.exc import DBAPIError

    from app.config import get_settings
    assert platform.sign_in().status_code == 200
    with _db() as db:
        if db.get_bind().dialect.name != "postgresql" or not get_settings().app_db_user:
            pytest.skip("needs PostgreSQL with the restricted app login (APP_DB_USER)")
        assert db.scalar(text("SELECT count(*) FROM platform_audit")) >= 1   # it can read
        for sql in ("UPDATE platform_audit SET action = 'changed'", "DELETE FROM platform_audit"):
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text(sql))
            db.rollback()
    assert [a for a, _, _ in _audit()][-1] == "signin"


def test_every_platform_route_uses_the_platform_session() -> None:
    """No platform route can reach the ordinary request session (get_db), which isn't marked."""
    from fastapi.routing import APIRoute

    from app.db import get_db
    from app.main import app
    from app.platform.auth import platform_db
    from app.routers.platform import router

    def calls(dependant) -> set:  # noqa: ANN001
        found = {dependant.call}
        for sub in dependant.dependencies:
            found |= calls(sub)
        return found
    routes = [r for r in router.routes if isinstance(r, APIRoute)]
    assert len(routes) == 7
    in_app = {(m, p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api/platform") for m in ops}
    assert len(in_app) == 7 and all(r.path.startswith("/api/platform/") for r in routes)
    for route in routes:
        used = calls(route.dependant)
        assert get_db not in used, route.path
        assert platform_db in used, route.path


def test_sign_in_upgrades_a_weaker_password_hash(platform: Platform) -> None:
    """The script hashed the password at full strength (12); when the setting is higher, a sign-in
    upgrades it, and the password keeps working."""
    from app import security
    from app.models import PlatformAdmin

    def stored_rounds() -> int:
        with _db() as db:
            return security.rounds_of(db.scalar(select(PlatformAdmin.password_hash).where(PlatformAdmin.email == EMAIL)))

    assert stored_rounds() == 12
    security.use_test_rounds(13)
    try:
        assert platform.sign_in().status_code == 200
        assert stored_rounds() == 13
        platform.tick()
        assert platform.sign_in().status_code == 200
    finally:
        security.use_test_rounds(4)
