"""Roles: super admin / admin / user. Every blocked action is attempted as a regular admin and must be
rejected; every allowed action has a happy path. The seeded ADMIN_EMAIL account is the super admin."""
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError, IntegrityError

from tests.conftest import (ADMIN_EMAIL, ADMIN_PASSWORD, FAKE_JPEG, capture_mail, emailed_password, login, make_admin,
                            make_user, upload)

SUPER_ID = 1
ME = "/api/auth/me"


@pytest.fixture()
def regular_admin(client: TestClient, admin_headers: dict) -> tuple[int, dict]:
    return make_admin(client, admin_headers, "ops@x.com")


def _audit(client: TestClient, headers: dict) -> list[dict]:
    r = client.get("/api/admin/audit", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _super_unchanged(client: TestClient) -> None:
    """The super admin can still sign in with the original password and is still super admin."""
    r = client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200 and r.json()["role"] == "owner" and r.json()["must_change_password"] is False


# ================================================================== blocked for a regular admin
def test_admin_cannot_touch_the_super_admin(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    base = f"/api/admin/users/{SUPER_ID}"
    assert client.post(f"{base}/reset-password", headers=h).status_code == 403
    assert client.patch(base, headers=h, json={"full_name": "Hacked"}).status_code == 403
    assert client.patch(base, headers=h, json={"email": "mine@x.com"}).status_code == 403
    assert client.patch(f"{base}/active", headers=h, json={"is_active": False}).status_code == 403
    assert client.request("DELETE", base, headers=h, json={"confirm_email": ADMIN_EMAIL}).status_code == 403
    # "demote": no route takes a role, and a role field is refused outright
    assert client.patch(base, headers=h, json={"role": "admin"}).status_code == 422
    _super_unchanged(client)


def test_nobody_can_grant_super_admin(client: TestClient, admin_headers: dict, regular_admin) -> None:
    uid, h = regular_admin
    target, _ = make_user(client, admin_headers, "u@x.com")
    for headers in (h, admin_headers):  # not even the super admin
        assert client.post("/api/admin/users", headers=headers,
                           json={"email": "a1@x.com", "role": "owner"}).status_code == 422
        assert client.post("/api/admin/admins", headers=headers,
                           json={"email": "a2@x.com", "role": "owner"}).status_code == 422
        assert client.patch(f"/api/admin/users/{target}", headers=headers, json={"role": "owner"}).status_code == 422
        assert client.patch(f"/api/admin/users/{uid}", headers=headers, json={"role": "owner"}).status_code == 422
    roles = [a["role"] for a in client.get("/api/admin/admins", headers=admin_headers).json()]
    assert roles.count("owner") == 1


@pytest.mark.parametrize("variant", [ADMIN_EMAIL, ADMIN_EMAIL.upper(), f"  {ADMIN_EMAIL.title()} "])
def test_no_one_can_take_the_super_admin_email(client: TestClient, admin_headers: dict, regular_admin, variant: str) -> None:
    other_admin, h = regular_admin
    user_id, _ = make_user(client, admin_headers, "u@x.com")
    for headers in (h, admin_headers):
        assert client.patch(f"/api/admin/users/{user_id}", headers=headers, json={"email": variant}).status_code == 403
        assert client.post("/api/admin/users", headers=headers, json={"email": variant, "first_name": "Pat", "last_name": "Lee", "employee_code": "E-4"}).status_code == 403
        assert client.post("/api/admin/admins", headers=headers, json={"email": variant, "first_name": "Pat", "last_name": "Lee", "employee_code": "E-4"}).status_code == 403
    assert client.patch(f"/api/admin/users/{other_admin}", headers=admin_headers, json={"email": variant}).status_code == 403
    _super_unchanged(client)


def test_admin_cannot_delete_users_or_manage_admins_beyond_their_rights(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    user_id, _ = make_user(client, admin_headers, "u@x.com")
    other_admin, other_h = make_admin(client, admin_headers, "ops2@x.com")
    client.patch(f"/api/admin/users/{user_id}/active", headers=h, json={"is_active": False})
    # delete a user — super admin only, even when deactivated and confirmed
    assert client.request("DELETE", f"/api/admin/users/{user_id}", headers=h, json={"confirm_email": "u@x.com"}).status_code == 403
    # another admin's email, and removing them — owner only (with a new email, not even the name changes)
    assert client.patch(f"/api/admin/users/{other_admin}", headers=h, json={"email": "mine@x.com"}).status_code == 403
    assert client.patch(f"/api/admin/users/{other_admin}", headers=h,
                        json={"email": "mine@x.com", "full_name": "Renamed"}).status_code == 403
    assert login(client, "ops2@x.com", "admin-pass-12")
    assert next(a for a in client.get("/api/admin/admins", headers=admin_headers).json()
                if a["id"] == other_admin)["full_name"] == "ops2 Test"
    client.patch(f"/api/admin/users/{other_admin}/active", headers=h, json={"is_active": False})
    assert client.request("DELETE", f"/api/admin/users/{other_admin}", headers=h,
                          json={"confirm_email": "ops2@x.com"}).status_code == 403


def test_admin_deactivates_and_resets_another_admin(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    other_admin, other_h = make_admin(client, admin_headers, "ops2@x.com")
    assert client.patch(f"/api/admin/users/{other_admin}/active", headers=h, json={"is_active": False}).status_code == 200
    assert client.get(ME, headers=other_h).status_code == 401  # signed out at once
    assert client.patch(f"/api/admin/users/{other_admin}/active", headers=h, json={"is_active": True}).status_code == 200
    with capture_mail() as sent:
        assert client.post(f"/api/admin/users/{other_admin}/reset-password", headers=h).status_code == 200
    temp = emailed_password(sent, "ops2@x.com")
    assert client.post("/api/auth/login", json={"email": "ops2@x.com", "password": temp}).json()["must_change_password"] is True
    # both are in the super admin's audit trail, not in the acting admin's
    actions = {(e["action"], e["actor_email"]) for e in _audit(client, admin_headers) if e["target_email"] == "ops2@x.com"}
    assert {("deactivated", "ops@x.com"), ("reactivated", "ops@x.com"), ("temporary_password_issued", "ops@x.com")} <= actions
    assert not any(e["target_email"] == "ops2@x.com" for e in _audit(client, h))


def test_nobody_manages_their_own_account_through_admin_routes(client: TestClient, admin_headers: dict, regular_admin) -> None:
    uid, h = regular_admin
    assert client.patch(f"/api/admin/users/{uid}/active", headers=h, json={"is_active": False}).status_code == 403
    assert client.patch(f"/api/admin/users/{uid}", headers=h, json={"full_name": "Me"}).status_code == 403
    assert client.post(f"/api/admin/users/{uid}/reset-password", headers=h).status_code == 403
    # the super admin can't change itself from the UI either (recovery script only)
    assert client.patch(f"/api/admin/users/{SUPER_ID}", headers=admin_headers, json={"full_name": "Me"}).status_code == 403
    assert client.patch(f"/api/admin/users/{SUPER_ID}/active", headers=admin_headers, json={"is_active": False}).status_code == 403
    assert client.post(f"/api/admin/users/{SUPER_ID}/reset-password", headers=admin_headers).status_code == 403
    assert client.request("DELETE", f"/api/admin/users/{SUPER_ID}", headers=admin_headers,
                          json={"confirm_email": ADMIN_EMAIL}).status_code == 403
    _super_unchanged(client)


def test_admin_cannot_read_or_alter_protected_audit_entries(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    make_admin(client, admin_headers, "ops2@x.com")  # an action on an admin: super admin only
    make_user(client, h, "u@x.com")                    # an action on a user: admins may see it
    seen = _audit(client, h)
    assert {e["target_role"] for e in seen} == {"user"}
    assert not any(e["target_email"] in ("ops2@x.com", ADMIN_EMAIL) for e in seen)
    assert client.get("/api/admin/audit/new-admins", headers=h).status_code == 403
    for method in ("PUT", "PATCH", "DELETE", "POST"):
        assert client.request(method, "/api/admin/audit", headers=h, json={}).status_code == 405
        assert client.request(method, f"/api/admin/audit/{seen[0]['id']}", headers=h, json={}).status_code in (404, 405)


def test_users_cannot_reach_any_admin_route(client: TestClient, admin_headers: dict) -> None:
    _, uh = make_user(client, admin_headers, "u@x.com")
    for method, url in (("GET", "/api/admin/admins"), ("POST", "/api/admin/admins"), ("GET", "/api/admin/audit"),
                        ("POST", f"/api/admin/users/{SUPER_ID}/reset-password")):
        assert client.request(method, url, headers=uh, json={"email": "z@x.com"}).status_code == 403


# ================================================================== the database itself
def test_database_allows_only_one_owner_per_company(client: TestClient) -> None:
    from app.db import session_factory
    from app.models import User

    with session_factory()() as db:
        # Kalven (company 1) already has its owner from startup.
        db.add(User(company_id=1, email="second@x.com", full_name="", password_hash="!", role="owner"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_database_refuses_to_edit_or_delete_audit_entries(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory

    make_user(client, admin_headers, "u@x.com")
    for sql in ("UPDATE audit_log SET actor_email = 'x'", "DELETE FROM audit_log"):
        # A system session sees every row (row-level security), so only the trigger can refuse.
        with pytest.raises(DatabaseError), session_factory()() as db:
            db.execute(text(sql))
            db.commit()
    assert len(_audit(client, admin_headers)) >= 1


# ================================================================== happy paths
def test_create_user_with_one_time_temporary_password(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    r = client.post("/api/admin/users", headers=h, json={"email": "  New@X.com ", "first_name": "New", "last_name": "Hire", "employee_code": "E-NEW"})
    assert r.status_code == 201
    body = r.json()
    temp, user = body["temporary_password"], body["user"]
    assert user["email"] == "new@x.com" and user["role"] == "user" and user["must_change_password"] is True
    assert len(temp) >= 12 and body["expires_at"]
    # the password is never shown again or written to the audit trail
    assert temp not in client.get("/api/admin/users", headers=h).text
    assert temp not in client.get("/api/admin/audit", headers=admin_headers).text
    # first sign-in must change it
    first = login(client, "NEW@x.com", temp)
    assert client.get("/api/receipts", headers=first).status_code == 403
    r = client.post("/api/auth/change-password", headers=first, json={"current_password": temp, "new_password": "mine-pass-12"})
    assert r.status_code == 200 and r.json()["must_change_password"] is False
    assert client.get(ME, headers=login(client, "new@x.com", "mine-pass-12")).json()["temp_password_expires_at"] is None


def test_admin_creates_admin_and_super_admin_is_alerted(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    with capture_mail():
        r = client.post("/api/admin/admins", headers=h, json={"email": "Lead@X.com", "first_name": "Lead", "last_name": "Admin"})
    assert r.status_code == 201 and r.json()["user"]["role"] == "admin"
    alerts = client.get("/api/admin/audit/new-admins", headers=admin_headers).json()
    assert [(a["admin_email"], a["created_by_email"]) for a in alerts] == [("lead@x.com", "ops@x.com"), ("ops@x.com", ADMIN_EMAIL)]
    admins = client.get("/api/admin/admins", headers=h).json()
    assert admins[0]["role"] == "owner" and {a["email"] for a in admins} == {ADMIN_EMAIL, "ops@x.com", "lead@x.com"}


def test_admin_edits_users_and_other_admins(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    user_id, _ = make_user(client, admin_headers, "u@x.com")
    other_admin, _ = make_admin(client, admin_headers, "ops2@x.com")
    r = client.patch(f"/api/admin/users/{user_id}", headers=h, json={"email": " Renamed@X.COM ", "full_name": "Renamed"})
    assert r.status_code == 200 and r.json()["email"] == "renamed@x.com"
    assert client.post("/api/auth/login", json={"email": "RENAMED@x.com", "password": "real-pass-12"}).status_code == 200
    # another admin: an admin may change the name (the owner is emailed); the email is the owner's to change
    r = client.patch(f"/api/admin/users/{other_admin}", headers=h, json={"full_name": "Ops Two"})
    assert r.status_code == 200 and r.json()["full_name"] == "Ops Two"
    r = client.patch(f"/api/admin/users/{other_admin}", headers=h, json={"full_name": "Ops Two", "email": "ops2@x.com"})
    assert r.status_code == 200  # the same email is not a change
    r = client.patch(f"/api/admin/users/{other_admin}", headers=admin_headers, json={"email": "Ops.Two@x.com"})
    assert r.status_code == 200 and r.json()["email"] == "ops.two@x.com"
    # an email already in use is refused
    assert client.patch(f"/api/admin/users/{user_id}", headers=h, json={"email": "ops.two@x.com"}).status_code == 409
    edited = next(e for e in _audit(client, h) if e["action"] == "edited")
    assert edited["changes"] == {"email": {"from": "u@x.com", "to": "renamed@x.com"},
                                 "full_name": {"from": "u Test", "to": "Renamed"}}
    assert edited["actor_email"] == "ops@x.com"
    assert any(e["action"] == "edited" and e["target_role"] == "admin" for e in _audit(client, admin_headers))


def test_deactivate_and_reactivate_user_keeps_history(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    user_id, uh = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, uh)["receipt_id"]
    client.post(f"/api/receipts/{rid}/confirm", headers=uh, json={
        "merchant": "Shop", "receipt_date": "2026-10-05", "subtotal_cents": 700, "tax_cents": 0, "tip_cents": 0,
        "total_cents": 700, "line_items": [{"description": "x", "amount_cents": 700, "category": "Groceries"}]})

    assert client.patch(f"/api/admin/users/{user_id}/active", headers=h, json={"is_active": False}).json()["is_active"] is False
    assert client.get(ME, headers=uh).status_code == 401  # signed out at once
    assert client.post("/api/auth/login", json={"email": "u@x.com", "password": "real-pass-12"}).status_code == 401
    report = client.get(f"/api/admin/users/{user_id}/reports/weekly", headers=h, params={"day": "2026-10-05"}).json()
    assert report["total_cents"] == 700  # history stays in reports

    assert client.patch(f"/api/admin/users/{user_id}/active", headers=h, json={"is_active": True}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "u@x.com", "password": "real-pass-12"}).status_code == 200
    actions = [e["action"] for e in _audit(client, h)]
    assert "deactivated" in actions and "reactivated" in actions


def test_admin_resets_a_user_and_super_admin_resets_an_admin(client: TestClient, admin_headers: dict, regular_admin) -> None:
    admin_id, h = regular_admin
    user_id, _ = make_user(client, admin_headers, "u@x.com")
    temp = client.post(f"/api/admin/users/{user_id}/reset-password", headers=h).json()["temporary_password"]
    assert client.post("/api/auth/login", json={"email": "u@x.com", "password": "real-pass-12"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "u@x.com", "password": temp}).json()["must_change_password"] is True

    with capture_mail() as sent:
        assert client.post(f"/api/admin/users/{admin_id}/reset-password", headers=admin_headers).status_code == 200
    admin_temp = emailed_password(sent, "ops@x.com")
    assert client.get(ME, headers=h).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ops@x.com", "password": admin_temp}).status_code == 200
    issued = [e for e in _audit(client, admin_headers) if e["action"] == "temporary_password_issued"]
    assert {e["target_role"] for e in issued} == {"user", "admin"}
    assert temp not in str(issued) and admin_temp not in str(issued)


def test_temporary_passwords_expire(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.models import User

    r = client.post("/api/admin/users", headers=admin_headers, json={"email": "late@x.com", "first_name": "Pat", "last_name": "Lee", "employee_code": "E-5"}).json()
    with session_factory()() as db:
        user = db.get(User, r["user"]["id"])
        user.temp_password_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    refused = client.post("/api/auth/login", json={"email": "late@x.com", "password": r["temporary_password"]})
    assert refused.status_code == 401 and "expired" in refused.json()["detail"]
    # a wrong password still gets the generic message (expiry is only revealed with the right password)
    assert "expired" not in client.post("/api/auth/login", json={"email": "late@x.com", "password": "nope"}).json()["detail"]
    fresh = client.post(f"/api/admin/users/{r['user']['id']}/reset-password", headers=admin_headers).json()
    assert client.post("/api/auth/login", json={"email": "late@x.com", "password": fresh["temporary_password"]}).status_code == 200


def test_super_admin_deletes_deactivated_user_with_typed_confirmation(client: TestClient, admin_headers: dict, tmp_path: Path) -> None:
    from app.config import get_settings

    user_id, uh = make_user(client, admin_headers, "Gone@x.com")
    upload(client, uh, FAKE_JPEG + b"gone")
    files = list(get_settings().upload_dir.rglob("*.jpg"))
    assert files
    url = f"/api/admin/users/{user_id}"
    assert client.request("DELETE", url, headers=admin_headers, json={"confirm_email": "gone@x.com"}).status_code == 409  # still active
    client.patch(f"{url}/active", headers=admin_headers, json={"is_active": False})
    assert client.request("DELETE", url, headers=admin_headers, json={"confirm_email": "other@x.com"}).status_code == 400
    assert client.request("DELETE", url, headers=admin_headers, json={"confirm_email": " GONE@x.com "}).status_code == 204

    assert all(u["id"] != user_id for u in client.get("/api/admin/users", headers=admin_headers).json())
    assert not any(f.exists() for f in files)  # uploaded photos removed too
    deleted = next(e for e in _audit(client, admin_headers) if e["action"] == "deleted")
    assert deleted["target_email"] == "gone@x.com" and deleted["target_id"] == user_id
    # earlier entries about the account survive its deletion
    assert any(e["action"] == "created" and e["target_email"] == "gone@x.com" for e in _audit(client, admin_headers))


def test_super_admin_deactivates_and_removes_an_admin(client: TestClient, admin_headers: dict, regular_admin) -> None:
    admin_id, h = regular_admin
    assert client.patch(f"/api/admin/users/{admin_id}/active", headers=admin_headers, json={"is_active": False}).status_code == 200
    assert client.get(ME, headers=h).status_code == 401
    assert client.request("DELETE", f"/api/admin/users/{admin_id}", headers=admin_headers,
                          json={"confirm_email": "ops@x.com"}).status_code == 204
    assert [a["email"] for a in client.get("/api/admin/admins", headers=admin_headers).json()] == [ADMIN_EMAIL]
    removed = next(e for e in _audit(client, admin_headers) if e["action"] == "deleted")
    assert removed["target_role"] == "admin" and removed["target_email"] == "ops@x.com"


def test_admin_approves_timesheets_like_before(client: TestClient, admin_headers: dict, regular_admin) -> None:
    """Regular admins keep all existing admin work (users list, approvals, reports)."""
    _, h = regular_admin
    for url in ("/api/admin/users", "/api/admin/timesheets", "/api/admin/rate-requests", "/api/admin/activity"):
        assert client.get(url, headers=h).status_code == 200, url


def test_everyone_changes_their_own_password(client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    _, uh = make_user(client, admin_headers, "u@x.com")
    for headers, current in ((admin_headers, ADMIN_PASSWORD), (h, "admin-pass-12"), (uh, "real-pass-12")):
        assert client.post("/api/auth/change-password", headers=headers,
                           json={"current_password": "wrong-pass", "new_password": "next-pass-123"}).status_code == 400
        assert client.post("/api/auth/change-password", headers=headers,
                           json={"current_password": current, "new_password": "next-pass-123"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "next-pass-123"}).json()["role"] == "owner"


# ================================================================== startup, recovery script, migration
def test_startup_promotes_configured_account_once(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.services.users import ensure_default_owner

    with session_factory()() as db:
        ensure_default_owner(db, ADMIN_EMAIL, ADMIN_PASSWORD)  # already exists: no-op
        ensure_default_owner(db, "someone.else@x.com", "whatever-123")
    supers = [a for a in client.get("/api/admin/admins", headers=admin_headers).json() if a["role"] == "owner"]
    assert [s["email"] for s in supers] == [ADMIN_EMAIL]


def test_recovery_script_resets_and_reassigns(client: TestClient, admin_headers: dict, regular_admin) -> None:
    from scripts import recover_owner as script

    admin_id, h = regular_admin
    assert script.main(["reset-password", "--company", "kalven"]) == 1  # no email: nothing changes
    assert client.get(ME, headers=admin_headers).status_code == 200
    with capture_mail() as sent:
        assert script.main(["reset-password", "--company", "kalven"]) == 0
    assert client.get(ME, headers=admin_headers).status_code == 401  # old super admin sessions ended
    temp = emailed_password(sent, ADMIN_EMAIL)
    recovered = "recovered-pass-1"
    assert client.post("/api/auth/change-password", headers=login(client, ADMIN_EMAIL, temp),
                       json={"current_password": temp, "new_password": recovered}).status_code == 200

    assert script.main(["reassign", "--company", "kalven", "--email", "OPS@x.com"]) == 0
    new_owner = login(client, "ops@x.com", "admin-pass-12")
    assert client.get(ME, headers=new_owner).json()["role"] == "owner"
    old = login(client, ADMIN_EMAIL, recovered)
    assert client.get(ME, headers=old).json()["role"] == "admin"
    entries = _audit(client, new_owner)
    script_entries = [e for e in entries if e["actor_email"] == "system (recover_owner.py)"]
    assert {e["action"] for e in script_entries} == {"recovery_password_reset", "recovery_reassigned"}
    assert all(e["actor_id"] is None for e in script_entries)
    # regular admins never see recovery entries
    assert not any(e["action"].startswith("recovery") for e in _audit(client, old))


def test_recovery_script_updates_the_owners_own_name_and_email(client: TestClient, admin_headers: dict,
                                                              regular_admin) -> None:
    from scripts import recover_owner as script
    assert script.main(["update", "--company", "kalven"]) == 1  # nothing given
    assert script.main(["update", "--company", "kalven", "--name", "  Pat Owner "]) == 0
    me = client.get(ME, headers=admin_headers)
    assert me.status_code == 200 and me.json()["full_name"] == "Pat Owner"  # a new name doesn't sign anyone out

    assert script.main(["update", "--company", "kalven", "--email", "OPS@x.com"]) == 1  # taken by the admin
    assert script.main(["update", "--company", "kalven", "--email", "Pat@X.com"]) == 0
    assert client.get(ME, headers=admin_headers).status_code == 401  # a new email signs the owner out
    owner = login(client, "pat@x.com", ADMIN_PASSWORD)  # same account, same password
    assert client.get(ME, headers=owner).json()["role"] == "owner"
    edits = [e for e in _audit(client, owner) if e["actor_email"] == "system (recover_owner.py)"]
    assert [e["changes"] for e in edits] == [{"email": {"from": ADMIN_EMAIL, "to": "pat@x.com"}},
                                            {"full_name": {"from": "Administrator", "to": "Pat Owner"}}]


def test_migration_moves_account_events_from_activity_log(tmp_path: Path) -> None:
    from alembic import command
    from app.migrations import _config

    engine = create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    try:
        with engine.begin() as conn:
            command.upgrade(_config(conn), "0003")
            conn.execute(text("INSERT INTO users (id, email, full_name, password_hash, role, is_active, must_change_password, "
                              "token_version, rate_admin_comment, created_at) VALUES "
                              "(1, 'boss@x.com', '', 'x', 'admin', 1, 0, 0, '', '2026-01-01'), "
                              "(2, 'u@x.com', '', 'x', 'user', 1, 0, 0, '', '2026-01-01')"))
            conn.execute(text("INSERT INTO activity_events (user_id, event, detail, created_at) VALUES "
                              "(1, 'user_created', '{\"target_user_id\": 2}', '2026-01-02'), "
                              "(1, 'password_reset', '{\"target_user_id\": 2}', '2026-01-03'), "
                              "(2, 'login_success', '{}', '2026-01-04')"))
        with engine.begin() as conn:
            command.upgrade(_config(conn), "head")
        with engine.connect() as conn:
            moved = conn.execute(text("SELECT actor_email, action, target_email, target_role FROM audit_log ORDER BY id")).all()
            left = conn.execute(text("SELECT event FROM activity_events")).scalars().all()
        assert [tuple(r) for r in moved] == [("boss@x.com", "created", "u@x.com", "user"),
                                             ("boss@x.com", "temporary_password_issued", "u@x.com", "user")]
        assert left == ["login_success"]
        with engine.begin() as conn:  # and back down cleanly
            command.downgrade(_config(conn), "0003")
    finally:
        engine.dispose()


def test_screenshots_unaffected_by_account_changes(client: TestClient, admin_headers: dict) -> None:
    """Editing an account's email doesn't break its existing uploads."""
    user_id, uh = make_user(client, admin_headers, "u@x.com")
    shot = client.post("/api/timesheets/2026-09-27/attachments", headers=uh,
                       files={"file": ("s.png", io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64), "image/png")})
    aid = shot.json()["pending_attachments"][0]["id"]
    client.patch(f"/api/admin/users/{user_id}", headers=admin_headers, json={"email": "moved@x.com"})
    assert client.get(f"/api/timesheets/2026-09-27/attachments/{aid}", headers=uh).status_code == 200


# ================================================================== what regular admins see of the super admin
def test_regular_admins_see_who_the_super_admin_is_but_not_their_account_status(
        client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    status_fields = ("is_active", "must_change_password", "temp_password_expires_at", "created_at")

    seen_by_admin = client.get("/api/admin/admins", headers=h).json()
    sup = seen_by_admin[0]
    assert (sup["email"], sup["role"]) == (ADMIN_EMAIL, "owner") and sup["full_name"]
    assert all(sup[f] is None for f in status_fields)
    ops = next(a for a in seen_by_admin if a["email"] == "ops@x.com")
    assert ops["is_active"] is True and ops["created_at"]  # other admins are shown in full

    seen_by_super = client.get("/api/admin/admins", headers=admin_headers).json()[0]
    assert seen_by_super["is_active"] is True and seen_by_super["created_at"]


def test_only_the_super_admin_can_open_the_super_admins_profile(
        client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    assert client.get(f"/api/admin/users/{SUPER_ID}/profile", headers=h).status_code == 404
    assert client.get(f"/api/admin/users/{SUPER_ID}/profile", headers=admin_headers).status_code == 200


def test_the_super_admins_sign_ins_are_hidden_from_regular_admins(
        client: TestClient, admin_headers: dict, regular_admin) -> None:
    _, h = regular_admin
    client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong-password"})
    login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    as_admin = client.get("/api/admin/activity", headers=h).json()["recent"]
    as_super = client.get("/api/admin/activity", headers=admin_headers).json()["recent"]
    assert all(e["user_id"] != SUPER_ID for e in as_admin)
    assert any(e["user_id"] == SUPER_ID for e in as_super)
    assert any(e["user_email"] == "ops@x.com" for e in as_admin)  # everyone else's events still show
