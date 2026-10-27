"""Admins' temporary passwords are emailed to them only, never shown to whoever issued them: a new
admin, an admin resetting another admin, the owner resetting an admin. Without email those actions
are refused. Regular users' passwords are still shown once. The outbox forgets the password once the
email is sent or given up."""
import pytest
from fastapi.testclient import TestClient

from app import mailer
from tests.conftest import ADMIN_EMAIL, capture_mail, emailed_password, login, make_admin, make_user

NEW_ADMIN = {"email": "new@x.com", "first_name": "New", "last_name": "Admin", "employee_code": ""}


def _outbox_rows() -> list:
    from app.db import session_factory
    from app.models import OutgoingEmail
    with session_factory()() as db:
        return list(db.query(OutgoingEmail).order_by(OutgoingEmail.id))


def test_new_admin_gets_the_password_by_email_only(client: TestClient, admin_headers: dict) -> None:
    with capture_mail() as sent:
        r = client.post("/api/admin/admins", headers=admin_headers, json=NEW_ADMIN)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["temporary_password"] is None and body["emailed_to"] == "new@x.com" and body["expires_at"]
    temp = emailed_password(sent, "new@x.com")
    assert temp not in r.text
    assert sent[0]["subject"] == "Your new Hourwisely admin account"
    assert "created an admin account for you" in sent[0]["body"]
    assert login(client, "new@x.com", temp)
    # the stored copy of the email no longer holds the password; nor does the audit trail
    row = next(e for e in _outbox_rows() if e.kind == "temporary_password")
    assert row.contains_secret and row.status == "sent" and temp not in row.body
    assert temp not in client.get("/api/admin/audit", headers=admin_headers).text


def test_resetting_an_admin_emails_them_and_shows_nothing(client: TestClient, admin_headers: dict) -> None:
    admin_id, _ = make_admin(client, admin_headers, "ops@x.com")
    other_id, _ = make_admin(client, admin_headers, "ops2@x.com")
    _, ops = make_admin(client, admin_headers, "ops3@x.com")
    for actor, target, email in ((admin_headers, admin_id, "ops@x.com"), (ops, other_id, "ops2@x.com")):
        with capture_mail() as sent:
            r = client.post(f"/api/admin/users/{target}/reset-password", headers=actor)
        assert r.status_code == 200 and r.json()["temporary_password"] is None and r.json()["emailed_to"] == email
        mail = next(m for m in sent if m["to"] == [email])
        assert mail["subject"] == "Your Hourwisely password was reset"
        assert login(client, email, emailed_password(sent, email))


def test_without_email_admin_passwords_are_refused_and_nothing_changes(client: TestClient, admin_headers: dict) -> None:
    admin_id, _ = make_admin(client, admin_headers, "ops@x.com")  # email is on while it is created
    assert not mailer.is_configured()
    r = client.post("/api/admin/admins", headers=admin_headers, json=NEW_ADMIN)
    assert r.status_code == 503 and "Email isn't set up" in r.json()["detail"]
    assert all(a["email"] != "new@x.com" for a in client.get("/api/admin/admins", headers=admin_headers).json())
    assert client.post(f"/api/admin/users/{admin_id}/reset-password", headers=admin_headers).status_code == 503
    assert login(client, "ops@x.com", "admin-pass-12")  # the old password still works


def test_regular_users_passwords_are_still_shown_once(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    with capture_mail() as sent:
        r = client.post(f"/api/admin/users/{uid}/reset-password", headers=admin_headers)
    assert r.status_code == 200 and r.json()["temporary_password"] and r.json()["emailed_to"] is None
    assert sent == []


def test_a_given_up_password_email_is_wiped_too(client: TestClient) -> None:
    from app.db import session_factory
    from app.models import OutgoingEmail
    from app.services import email_outbox

    def boom(*_a, **_k):
        raise OSError("SMTP down")

    with capture_mail(), pytest.MonkeyPatch.context() as mp:
        mp.setattr(mailer, "send", boom)
        email_id = email_outbox.queue([ADMIN_EMAIL], "s", "Temporary password: abcd", "temporary_password",
                                      company_id=None, contains_secret=True)
        with session_factory()() as db:
            db.get(OutgoingEmail, email_id).attempts = email_outbox.MAX_ATTEMPTS - 1
            db.commit()
        assert email_outbox.deliver(email_id) is False
    row = next(e for e in _outbox_rows() if e.id == email_id)
    assert row.status == "failed" and row.body == email_outbox.SECRET_REMOVED
