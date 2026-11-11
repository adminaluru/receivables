"""Companies (Phase 1, stage A): Kalven is the default company and owns all existing data; every
signed-in request sees only its own company (application layer — row-level security on PostgreSQL
is tested separately). Another company's record by id is "not found" (404), never "forbidden"."""
from datetime import date, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.conftest import ADMIN_EMAIL, capture_mail, emailed_password, login, make_admin, make_user, make_worker
from tests.test_advances import _request
from tests.test_approvals import _confirm
from tests.test_notifications import _set, outbox  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import _attach, _save, _submit
from tests.test_timesheets import SUNDAY

OTHER_PASSWORD = "other-owner-12"


def _db():
    from app.db import session_factory
    return session_factory()()


def make_company(slug: str, owner_email: str) -> int:
    """A second company with an active owner (the platform admin's job, done directly here)."""
    from app.models import Company, Role, User
    from app.security import hash_password
    with _db() as db:
        company = Company(name=slug.title(), slug=slug, status="active", display_name=slug.title(),
                          logo_path="", primary_color="", email_sender_name="")
        db.add(company)
        db.flush()
        db.add(User(company_id=company.id, email=owner_email, full_name=f"{slug} Owner", role=Role.OWNER,
                    password_hash=hash_password(OTHER_PASSWORD), must_change_password=False, token_version=0))
        db.commit()
        return company.id


@pytest.fixture()
def acme(client: TestClient) -> dict:
    """Company "acme" with its owner signed in."""
    company_id = make_company("acme", "boss@acme.example")
    return {"id": company_id, "owner": login(client, "boss@acme.example", OTHER_PASSWORD)}


# ------------------------------------------------------------------ the default company
def test_kalven_is_the_default_company_and_its_super_admin_is_now_owner(client: TestClient, admin_headers: dict) -> None:
    from app.models import Company, User
    with _db() as db:
        kalven = db.scalar(select(Company).where(Company.slug == "kalven"))
        assert (kalven.name, kalven.status, kalven.website_inquiries_enabled) == ("Kalven Technologies", "active", True)
        owner = db.scalar(select(User).where(User.email == ADMIN_EMAIL))
        assert (owner.role, owner.company_id) == ("owner", kalven.id)
    assert client.get("/api/auth/me", headers=admin_headers).json()["role"] == "owner"


def test_new_accounts_join_the_creators_company(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from app.models import User
    make_user(client, admin_headers, "kalven.person@x.com")
    make_user(client, acme["owner"], "acme.person@x.com")
    with _db() as db:
        company = {u.email: u.company_id for u in db.scalars(select(User))}
    assert company["acme.person@x.com"] == acme["id"] != company["kalven.person@x.com"]


# ------------------------------------------------------------------ isolation: reads
def test_another_company_sees_none_of_kalvens_data(client: TestClient, admin_headers: dict, acme: dict) -> None:
    uid, jane = make_worker(client, admin_headers, "jane@x.com")
    _save(client, jane, [0, 8, 8])
    _attach(client, jane)
    sub_id = _submit(client, jane).json()["submissions"][0]["id"]
    rid = _confirm(client, jane)
    client.post("/api/receipts/submit", headers=jane, json={"week_start": SUNDAY.isoformat()})
    advance_id = _request(client, jane)["id"]
    client.post("/api/inquiries", json={"kind": "contact", "topic": "Sales", "name": "Ada", "email": "ada@example.com",
                                        "subject": "Hello", "message": "Hi"})
    a = acme["owner"]

    # lists: nothing of Kalven's
    assert client.get("/api/admin/users", headers=a).json() == []
    assert [x["email"] for x in client.get("/api/admin/admins", headers=a).json()] == ["boss@acme.example"]
    assert client.get("/api/admin/timesheets", headers=a).json() == []
    assert client.get("/api/admin/advances", headers=a).json() == []
    assert client.get("/api/admin/inquiries", headers=a).status_code == 404  # no inbox without the flag
    assert client.get("/api/admin/pending", headers=a).json() == {
        "timesheets": 0, "rate_requests": 0, "advances_to_approve": 0, "advances_to_pay": 0}
    assert all(e["target_email"] == "boss@acme.example" for e in client.get("/api/admin/audit", headers=a).json())
    assert all(e["user_email"] in (None, "boss@acme.example") for e in client.get("/api/admin/activity", headers=a).json()["recent"])

    # Kalven's records by id: not found (404), never forbidden (403)
    for url in (f"/api/admin/users/{uid}/profile", f"/api/admin/users/{uid}/reports/weekly",
                f"/api/admin/users/{uid}/overview/monthly", f"/api/admin/users/{uid}/receipts/{rid}",
                f"/api/admin/timesheets/{sub_id}", f"/api/admin/users/{uid}/advances"):
        assert client.get(url, headers=a).status_code == 404, url

    # ...and Kalven's own owner still sees all of it
    assert len(client.get("/api/admin/users", headers=admin_headers).json()) == 1
    assert client.get(f"/api/admin/timesheets/{sub_id}", headers=admin_headers).status_code == 200
    assert len(client.get("/api/admin/inquiries", headers=admin_headers).json()) == 1
    assert client.get(f"/api/admin/advances", headers=admin_headers).json()[0]["id"] == advance_id


def test_an_employee_never_sees_another_companys_records(client: TestClient, admin_headers: dict, acme: dict) -> None:
    _, jane = make_worker(client, admin_headers, "jane@x.com")
    rid = _confirm(client, jane)
    _, bob = make_user(client, acme["owner"], "bob@acme.example")
    assert client.get(f"/api/receipts/{rid}", headers=bob).status_code == 404
    assert client.get(f"/api/receipts/{rid}/image", headers=bob).status_code == 404
    assert client.get("/api/receipts", headers=bob).json() == []
    assert client.delete(f"/api/receipts/{rid}", headers=bob).status_code == 404
    assert client.get(f"/api/receipts/{rid}", headers=jane).status_code == 200  # still there


# ------------------------------------------------------------------ isolation: writes
def test_another_companys_accounts_cant_be_changed(client: TestClient, admin_headers: dict, acme: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    a = acme["owner"]
    assert client.patch(f"/api/admin/users/{uid}", headers=a, json={"full_name": "Hacked"}).status_code == 404
    assert client.patch(f"/api/admin/users/{uid}/active", headers=a, json={"is_active": False}).status_code == 404
    assert client.post(f"/api/admin/users/{uid}/reset-password", headers=a).status_code == 404
    assert client.put(f"/api/admin/users/{uid}/profile", headers=a, json={"employee_code": "X-1"}).status_code in (404, 422)
    assert client.request("DELETE", f"/api/admin/users/{uid}", headers=a, json={"confirm_email": "jane@x.com"}).status_code == 404
    assert client.post(f"/api/admin/users/{uid}/rates/approve", headers=a,
                       json={"hourly_rate_cents": 1, "overtime_rate_cents": 1}).status_code == 404
    jane = client.get("/api/admin/users", headers=admin_headers).json()[0]
    assert (jane["full_name"], jane["is_active"]) == ("jane Test", True)


def test_emails_are_unique_across_companies(client: TestClient, admin_headers: dict, acme: dict) -> None:
    make_user(client, admin_headers, "jane@x.com")
    r = client.post("/api/admin/users", headers=acme["owner"],
                    json={"email": "JANE@x.com", "first_name": "J", "last_name": "D", "employee_code": "A-1"})
    assert r.status_code == 409


def test_employee_ids_are_unique_within_a_company_not_across(client: TestClient, admin_headers: dict, acme: dict) -> None:
    body = {"first_name": "A", "last_name": "B", "employee_code": "E-7"}
    assert client.post("/api/admin/users", headers=admin_headers, json={"email": "k1@x.com", **body}).status_code == 201
    assert client.post("/api/admin/users", headers=acme["owner"], json={"email": "a1@x.com", **body}).status_code == 201
    dup = client.post("/api/admin/users", headers=admin_headers, json={"email": "k2@x.com", **body, "employee_code": "e-7"})
    assert dup.status_code == 409


# ------------------------------------------------------------------ owners
def test_one_owner_per_company_is_enforced_by_the_database(client: TestClient, acme: dict) -> None:
    from app.models import Role, User
    with _db() as db:
        db.add(User(company_id=acme["id"], email="second@acme.example", role=Role.OWNER, password_hash="!", token_version=0))
        with pytest.raises(IntegrityError):
            db.commit()


def test_owner_protections_hold_in_every_company(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from app.models import User
    with _db() as db:
        boss = db.scalar(select(User).where(User.email == "boss@acme.example")).id
    _, ops = make_admin(client, acme["owner"], "ops@acme.example")
    for call in (lambda: client.patch(f"/api/admin/users/{boss}", headers=ops, json={"email": "me@acme.example"}),
                 lambda: client.patch(f"/api/admin/users/{boss}/active", headers=ops, json={"is_active": False}),
                 lambda: client.post(f"/api/admin/users/{boss}/reset-password", headers=ops)):
        assert call().status_code == 403
    # Kalven's owner can't touch acme's owner either: to Kalven it doesn't exist
    assert client.post(f"/api/admin/users/{boss}/reset-password", headers=admin_headers).status_code == 404


# ------------------------------------------------------------------ sign-in
def test_a_suspended_company_cant_sign_in(client: TestClient, acme: dict) -> None:
    from app.models import Company
    with _db() as db:
        db.get(Company, acme["id"]).status = "suspended"
        db.commit()
    assert client.get("/api/auth/me", headers=acme["owner"]).status_code == 401  # existing session ends
    r = client.post("/api/auth/login", json={"email": "boss@acme.example", "password": OTHER_PASSWORD})
    assert r.status_code == 401


def test_the_company_comes_from_the_users_record_not_the_token(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from app.config import get_settings
    token = admin_headers["Authorization"].split()[1]
    s = get_settings()
    claims = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    forged = jwt.encode({**claims, "cid": acme["id"]}, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert client.get("/api/admin/users", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    no_company = jwt.encode({k: v for k, v in claims.items() if k != "cid"}, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {no_company}"}).status_code == 401


# ------------------------------------------------------------------ emails stay inside the company
def test_notifications_and_summaries_never_cross_companies(client: TestClient, admin_headers: dict, acme: dict,
                                                          outbox: list) -> None:
    from app.services import admin_digest
    ops_id, _ = make_admin(client, acme["owner"], "ops@acme.example")
    _set(client, acme["owner"], ops_id, True, True, True)  # acme's admin wants every email
    _, jane = make_worker(client, admin_headers, "jane@x.com")
    _save(client, jane, [0, 8])
    _attach(client, jane)
    _submit(client, jane)
    _request(client, jane)
    admin_digest.send_admin_digests(date(2026, 10, 23))
    assert not any("@acme.example" in addr for m in outbox for addr in m["to"])
    # Kalven's owner (nobody at Kalven is switched on) got the Kalven summary
    assert any(m["to"] == [ADMIN_EMAIL] and m["subject"].startswith("Waiting for approval") for m in outbox)


def test_only_a_company_with_the_flag_has_an_inquiries_inbox(client: TestClient, admin_headers: dict, acme: dict) -> None:
    client.post("/api/inquiries", json={"kind": "contact", "topic": "Sales", "name": "Ada", "email": "ada@example.com",
                                        "subject": "Hello", "message": "Hi"})
    kalven = client.get("/api/auth/me", headers=admin_headers).json()["company"]
    assert kalven["website_inquiries_enabled"] is True and kalven["name"]
    rows = client.get("/api/admin/inquiries", headers=admin_headers).json()
    assert len(rows) == 1
    assert client.patch(f"/api/admin/inquiries/{rows[0]['id']}", headers=admin_headers,
                        json={"handled": True}).status_code == 200

    me = client.get("/api/auth/me", headers=acme["owner"]).json()
    assert (me["company"]["name"], me["company"]["display_name"], me["company"]["website_inquiries_enabled"]) == \
        ("Acme", "Acme", False)
    assert client.get("/api/admin/inquiries", headers=acme["owner"]).status_code == 404
    assert client.patch(f"/api/admin/inquiries/{rows[0]['id']}", headers=acme["owner"],
                        json={"handled": False}).status_code == 404


def test_website_inquiries_belong_to_kalven(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from app.models import Company, Inquiry
    client.post("/api/inquiries", json={"kind": "contact", "topic": "Sales", "name": "Ada", "email": "ada@example.com",
                                        "subject": "Hello", "message": "Hi", "company_id": acme["id"]})
    with _db() as db:
        kalven = db.scalar(select(Company).where(Company.slug == "kalven")).id
        assert [i.company_id for i in db.scalars(select(Inquiry))] == [kalven]


# ------------------------------------------------------------------ scripts
def test_recovery_script_transfers_a_companys_ownership(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from scripts import recover_owner
    make_admin(client, admin_headers, "nominee@x.com")
    assert recover_owner.reassign("kalven", "Nominee@x.com") == 0
    assert client.get("/api/auth/me", headers=login(client, "nominee@x.com", "admin-pass-12")).json()["role"] == "owner"
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 401  # the old owner was signed out
    old = login(client, ADMIN_EMAIL, "admin-pass-123")
    assert client.get("/api/auth/me", headers=old).json()["role"] == "admin"
    # an email from another company can't take Kalven's ownership
    assert recover_owner.reassign("kalven", "boss@acme.example") == 1
    assert recover_owner.reassign("no-such-company", "x@x.com") == 1
    # a brand-new person gets an emailed temporary password; never without email
    assert recover_owner.reassign("acme", "new.boss@acme.example", "New Boss") == 1
    with capture_mail() as sent:
        assert recover_owner.reassign("acme", "new.boss@acme.example", "New Boss") == 0
    temp = emailed_password(sent, "new.boss@acme.example")
    assert sent[0]["subject"] == "You are now the owner of Acme on Hourwisely"
    assert client.get("/api/auth/me", headers=login(client, "new.boss@acme.example", temp)).json()["role"] == "owner"


def test_companies_script_creates_a_company_and_emails_its_owner(client: TestClient, admin_headers: dict,
                                                                 capsys: pytest.CaptureFixture) -> None:
    from app.models import Company, User
    from scripts import companies, platform_admin
    assert platform_admin.create("me@platform.example", "Plat Form", password="platform-pass-1") == 0
    args = dict(name="Globex Corp", slug="globex", owner_email="Jo@Globex.example", owner_name="Jo Smith",
                by="me@platform.example")

    assert companies.create(**args) == 1  # no email: nothing is created
    with capture_mail() as sent:
        for bad in (dict(slug="Globex Corp"), dict(slug="kalven"), dict(owner_email=ADMIN_EMAIL),
                    dict(by="nobody@platform.example"), dict(name=" ")):
            assert companies.create(**{**args, **bad}) == 1, bad
        assert sent == []
        with _db() as db:
            assert db.scalar(select(Company).where(Company.slug == "globex")) is None
            assert db.scalar(select(User).where(User.email == "jo@globex.example")) is None

        assert companies.create(**args) == 0
    temp = emailed_password(sent, "jo@globex.example")
    assert sent[0]["subject"] == "Globex Corp is ready on Hourwisely"
    assert "you are its owner" in sent[0]["body"]
    out = capsys.readouterr().out
    assert temp not in out and "emailed to jo@globex.example" in out

    first = login(client, "jo@globex.example", temp)
    me = client.get("/api/auth/me", headers=first).json()
    assert me["role"] == "owner" and me["must_change_password"] is True
    assert client.post("/api/auth/change-password", headers=first,
                       json={"current_password": temp, "new_password": "globex-owner-1"}).status_code == 200
    owner = login(client, "jo@globex.example", "globex-owner-1")
    # its audit trail records who created it; Kalven's trail doesn't see it
    entries = client.get("/api/admin/audit", headers=owner).json()
    assert [(e["action"], e["actor_email"]) for e in entries] == [("created", "platform admin me@platform.example")]
    assert temp not in str(entries)
    assert "jo@globex.example" not in client.get("/api/admin/audit", headers=admin_headers).text
    with _db() as db:
        globex = db.scalar(select(Company).where(Company.slug == "globex"))
        assert (globex.name, globex.email_sender_name, globex.website_inquiries_enabled) == ("Globex Corp", "Globex Corp", False)

    assert companies.list_companies() == 0
    assert "jo@globex.example" in capsys.readouterr().out


def test_platform_admin_script(client: TestClient, capsys: pytest.CaptureFixture) -> None:
    from app.models import PlatformAdmin, User
    from scripts import platform_admin
    assert platform_admin.create("Me@Platform.example", "Plat Form", password="platform-pass-1") == 0
    assert platform_admin.create("me@platform.example", "Again", password="platform-pass-1") == 1  # no duplicates
    assert platform_admin.reset_password("me@platform.example", password="platform-pass-2") == 0
    assert platform_admin.list_admins() == 0
    assert "me@platform.example" in capsys.readouterr().out
    with _db() as db:
        admin = db.scalar(select(PlatformAdmin))
        assert (admin.email, admin.is_active, admin.token_version) == ("me@platform.example", True, 1)
        assert db.scalar(select(User).where(User.email == "me@platform.example")) is None  # not in any company
    # platform admins never sign in to the company app (theirs is on the platform address)
    r = client.post("/api/auth/login", json={"email": "me@platform.example", "password": "platform-pass-2"})
    assert r.status_code == 401


# ------------------------------------------------------------------ the isolation layer itself
def test_scoped_sessions_read_update_and_delete_only_their_company(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from sqlalchemy import delete, func, update

    from app.models import Company, TimeEntry, User
    from app.tenancy import scope_to_company
    kalven_uid, kalven = make_user(client, admin_headers, "k@x.com")
    acme_uid, acme_user = make_user(client, acme["owner"], "a@acme.example")
    week = {"week_start": SUNDAY.isoformat(),
            "entries": [{"work_date": (SUNDAY + timedelta(days=1)).isoformat(), "minutes": 480, "note": ""}]}
    client.put("/api/timesheets/weekly", headers=kalven, json=week)
    client.put("/api/timesheets/weekly", headers=acme_user, json=week)
    with _db() as db:
        kalven_id = db.scalar(select(Company.id).where(Company.slug == "kalven"))
    with _db() as db:
        scope_to_company(db, acme["id"])
        assert {u.email for u in db.scalars(select(User))} == {"boss@acme.example", "a@acme.example"}
        assert db.get(User, kalven_uid) is None
        db.execute(update(TimeEntry).values(note="touched"))
        db.execute(delete(TimeEntry).where(TimeEntry.user_id == kalven_uid))  # not visible: deletes nothing
        db.commit()
    with _db() as db:  # unscoped system session: sees both companies
        notes = dict(db.execute(select(TimeEntry.user_id, TimeEntry.note)).all())
        assert notes == {kalven_uid: "", acme_uid: "touched"}
        assert db.scalar(select(func.count()).select_from(User).where(User.company_id == kalven_id)) == 2


def test_a_request_without_a_company_cant_touch_company_data(client: TestClient) -> None:
    from app.models import User
    from app.tenancy import NoCompanyScope, mark_request
    with _db() as db:
        mark_request(db)
        with pytest.raises(NoCompanyScope):
            db.scalars(select(User)).all()


def test_writing_into_another_company_is_refused(client: TestClient, admin_headers: dict, acme: dict) -> None:
    from app.models import Role, User
    from app.tenancy import CrossCompanyWrite, scope_to_company
    with _db() as db:
        scope_to_company(db, acme["id"])
        db.add(User(company_id=1, email="sneaky@x.com", role=Role.USER, password_hash="!", token_version=0))
        with pytest.raises(CrossCompanyWrite):
            db.flush()
