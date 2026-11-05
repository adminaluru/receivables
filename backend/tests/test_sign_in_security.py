"""Session revocation (password change/reset signs out other devices) and sign-in limits."""
import json

import pytest
from fastapi.testclient import TestClient

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, capture_mail, emailed_password, login, make_user

ME = "/api/auth/me"


def _login(client: TestClient, email: str, password: str, ip: str | None = None):
    headers = {"CF-Connecting-IP": ip} if ip else {}
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=headers)


# ------------------------------------------------------------------ session revocation
def test_own_password_change_keeps_this_device_and_signs_out_others(client: TestClient, admin_headers: dict) -> None:
    _, laptop = make_user(client, admin_headers, "u@x.com")
    phone = login(client, "u@x.com", "real-pass-12")
    r = client.post("/api/auth/change-password", headers=laptop,
                    json={"current_password": "real-pass-12", "new_password": "newer-pass-34"})
    assert r.status_code == 200
    laptop_new = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert client.get(ME, headers=laptop_new).status_code == 200   # this device carries on
    assert client.get(ME, headers=laptop).status_code == 401       # its old token is dead too
    assert client.get(ME, headers=phone).status_code == 401        # other device signed out
    assert _login(client, "u@x.com", "newer-pass-34").status_code == 200


def test_admin_reset_signs_the_user_out_everywhere(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    assert client.get(ME, headers=h).status_code == 200
    temp = client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers).json()["temporary_password"]
    assert client.get(ME, headers=h).status_code == 401
    assert client.get("/api/receipts", headers=h).status_code == 401
    assert _login(client, "u@x.com", temp).json()["must_change_password"] is True


def test_disabled_user_is_signed_out_immediately(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    client.patch(f"/api/admin/users/{uid}/active", headers=admin_headers, json={"is_active": False})
    assert client.get(ME, headers=h).status_code == 401


def test_revocations_are_logged(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers)
    events = client.get("/api/admin/activity", headers=admin_headers).json()["events_by_type"]
    assert events["sessions_revoked"] == 1  # the user's own password change (in make_user)
    # the admin's reset is a privileged action: it is in the audit trail, not the usage log
    actions = [e["action"] for e in client.get("/api/admin/audit", headers=admin_headers).json()]
    assert actions.count("temporary_password_issued") == 1


# ------------------------------------------------------------------ sign-in limits
def test_account_locks_after_five_wrong_passwords(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "u@x.com")
    for _ in range(5):
        assert _login(client, "u@x.com", "wrong-guess").status_code == 401
    locked = _login(client, "u@x.com", "real-pass-12")  # even the right password is refused while locked
    assert locked.status_code == 429 and "Try again in 15 minutes" in locked.json()["detail"]
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 200  # other accounts unaffected
    events = client.get("/api/admin/activity", headers=admin_headers).json()["events_by_type"]
    assert events["login_locked"] == 1 and events["login_failed"] == 5


def test_success_resets_the_count(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "u@x.com")
    for _ in range(4):
        _login(client, "u@x.com", "wrong-guess")
    assert _login(client, "u@x.com", "real-pass-12").status_code == 200
    for _ in range(4):
        assert _login(client, "u@x.com", "wrong-guess").status_code == 401
    assert _login(client, "u@x.com", "real-pass-12").status_code == 200


def test_unknown_emails_lock_the_same_way(client: TestClient) -> None:
    """Locking only real accounts would reveal which emails exist."""
    for _ in range(5):
        assert _login(client, "nobody@x.com", "guess").status_code == 401
    assert _login(client, "nobody@x.com", "guess").status_code == 429


def test_lock_expires_after_the_window(client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.services import login_limits

    make_user(client, admin_headers, "u@x.com")
    for _ in range(5):
        _login(client, "u@x.com", "wrong-guess")
    assert _login(client, "u@x.com", "real-pass-12").status_code == 429

    real_datetime = datetime

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime.now(tz) + timedelta(minutes=16)

    monkeypatch.setattr(login_limits, "datetime", Later)
    assert _login(client, "u@x.com", "real-pass-12").status_code == 200
    assert datetime.now(timezone.utc) < Later.now(timezone.utc)


CLOUDFLARED = ("172.30.0.5", 40000)  # inside TRUSTED_PROXY_NETWORKS below


def _behind_the_tunnel(client: TestClient, monkeypatch: pytest.MonkeyPatch, trust: str = "true") -> TestClient:
    """The same app, reached from cloudflared's network (the fixture already ran its startup)."""
    from app import config

    monkeypatch.setenv("TRUST_CF_CONNECTING_IP", trust)
    monkeypatch.setenv("TRUSTED_PROXY_NETWORKS", "172.30.0.0/24")
    monkeypatch.setenv("LOGIN_MAX_FAILURES_PER_IP", "6")
    config.get_settings.cache_clear()
    return TestClient(client.app, client=CLOUDFLARED)


def test_ip_limit_across_accounts(client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    make_user(client, admin_headers, "u@x.com")
    tunnel = _behind_the_tunnel(client, monkeypatch)
    for i in range(6):  # spread over accounts so no single account locks
        assert _login(tunnel, f"guess{i % 3}@x.com", "nope", ip="203.0.113.7").status_code == 401
    assert _login(tunnel, "u@x.com", "real-pass-12", ip="203.0.113.7").status_code == 429
    assert _login(tunnel, "u@x.com", "real-pass-12", ip="198.51.100.2").status_code == 200  # other visitors fine


def test_two_visitors_behind_the_tunnel_are_counted_separately(client: TestClient, admin_headers: dict,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import session_factory
    from app.models import LoginFailure

    tunnel = _behind_the_tunnel(client, monkeypatch)
    _login(tunnel, "a@x.com", "nope", ip="203.0.113.7")
    _login(tunnel, "b@x.com", "nope", ip="198.51.100.2")
    with session_factory()() as db:
        assert sorted(f.ip for f in db.query(LoginFailure)) == ["198.51.100.2", "203.0.113.7"]


def test_a_spoofed_cf_header_from_outside_the_trusted_network_is_ignored(client: TestClient, admin_headers: dict,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    _behind_the_tunnel(client, monkeypatch)
    outsider = TestClient(client.app, client=("203.0.113.66", 50000))  # straight to the app, not via cloudflared
    for i in range(6):
        _login(outsider, f"guess{i % 3}@x.com", "nope", ip=f"10.0.0.{i}")  # a new fake IP every time
    assert _login(outsider, ADMIN_EMAIL, ADMIN_PASSWORD, ip="10.0.0.99").status_code == 429  # still one IP


def test_with_the_setting_off_the_header_is_ignored_even_from_cloudflared(client: TestClient, admin_headers: dict,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import session_factory
    from app.models import LoginFailure

    tunnel = _behind_the_tunnel(client, monkeypatch, trust="false")
    _login(tunnel, "a@x.com", "nope", ip="203.0.113.7")
    with session_factory()() as db:
        assert [f.ip for f in db.query(LoginFailure)] == [CLOUDFLARED[0]]


def test_cf_header_ignored_unless_trusted(client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without TRUST_CF_CONNECTING_IP an attacker can't dodge the IP limit by faking the header."""
    from app import config

    monkeypatch.setenv("LOGIN_MAX_FAILURES_PER_IP", "6")
    config.get_settings.cache_clear()
    for i in range(6):
        _login(client, f"guess{i % 3}@x.com", "nope", ip=f"10.0.0.{i}")  # different fake IPs
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD, ip="10.0.0.99").status_code == 429


def test_failed_logins_store_no_email(client: TestClient) -> None:
    from app.db import session_factory
    from app.models import LoginFailure

    _login(client, "secret-typed-here@x.com", "nope")
    with session_factory()() as db:
        rows = db.query(LoginFailure).all()
    assert len(rows) == 1 and "secret" not in rows[0].email_hash and len(rows[0].email_hash) == 64


# ------------------------------------------------------------------ unlocking (Fix A)
def _lock(client: TestClient, email: str) -> None:
    for _ in range(5):
        _login(client, email, "wrong-guess")
    assert _login(client, email, "wrong-guess").status_code == 429


def _changes(entry: dict) -> dict:
    changes = entry["changes"]
    return json.loads(changes) if isinstance(changes, str) else changes


def test_an_admin_reset_lifts_the_sign_in_block(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    _lock(client, "u@x.com")
    temp = client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers).json()["temporary_password"]
    assert _login(client, "u@x.com", temp).status_code == 200  # no 15-minute wait
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "temporary_password_issued"]
    assert _changes(entry)["failed_sign_ins_cleared"] == 5
    assert temp not in json.dumps(entry)  # never the password


def test_the_recovery_script_lifts_the_owners_sign_in_block(client: TestClient, admin_headers: dict) -> None:
    from scripts import recover_owner
    _lock(client, ADMIN_EMAIL)
    with capture_mail() as sent:
        assert recover_owner.reset_password("kalven") == 0
    temp = emailed_password(sent, ADMIN_EMAIL)
    first = login(client, ADMIN_EMAIL, temp)  # no 15-minute wait
    assert client.post("/api/auth/change-password", headers=first,
                       json={"current_password": temp, "new_password": "owner-pass-456"}).status_code == 200
    owner = login(client, ADMIN_EMAIL, "owner-pass-456")
    [entry] = [e for e in client.get("/api/admin/audit", headers=owner).json()
               if e["action"] == "recovery_password_reset"]
    assert _changes(entry)["failed_sign_ins_cleared"] == 5
    assert temp not in json.dumps(entry)


def test_a_reset_leaves_other_accounts_blocked(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    make_user(client, admin_headers, "v@x.com")
    _lock(client, "u@x.com")
    _lock(client, "v@x.com")
    client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers)
    assert _login(client, "v@x.com", "real-pass-12").status_code == 429
