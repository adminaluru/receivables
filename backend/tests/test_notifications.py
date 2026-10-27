"""Admin email alerts when employees submit timesheets or expenses, and the super admin's control
over who receives them."""
import pytest
from fastapi.testclient import TestClient

from app import mailer
from tests.conftest import ADMIN_EMAIL, make_admin, make_user, make_worker
from tests.test_approvals import _confirm
from tests.test_timesheet_approvals import _attach, _save, _submit
from tests.test_timesheets import SUNDAY

SETTINGS = "/api/admin/notifications"


@pytest.fixture()
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """SMTP configured; outgoing mail captured instead of sent."""
    from app import config
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "receivables@example.com")
    monkeypatch.setenv("APP_BASE_URL", "https://app.example.com/")
    config.get_settings.cache_clear()
    sent: list[dict] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body, reply_to=None, from_name=None: sent.append(
        {"to": to, "subject": subject, "body": body}))
    yield sent
    config.get_settings.cache_clear()


def _set(client: TestClient, headers: dict, admin_id: int, timesheets: bool, expenses: bool, advances: bool = False):
    return client.put(f"{SETTINGS}/{admin_id}", headers=headers,
                      json={"notify_timesheets": timesheets, "notify_expenses": expenses, "notify_advances": advances})


def _super_id(client: TestClient, headers: dict) -> int:
    return next(a["id"] for a in client.get(SETTINGS, headers=headers).json()["admins"] if a["email"] == ADMIN_EMAIL)


def _to_admins(outbox: list[dict], employee: str = "jane@x.com") -> list[dict]:
    """Mail other than the employee's own status emails."""
    return [m for m in outbox if m["to"] != [employee]]


def _submit_timesheet(client: TestClient, admin_headers: dict, email: str = "jane@x.com") -> None:
    _, h = make_worker(client, admin_headers, email)
    _save(client, h, [0, 8, 8, 9])
    _attach(client, h)
    assert _submit(client, h).status_code == 200


def test_nobody_is_emailed_until_switched_on(client: TestClient, admin_headers: dict, outbox: list) -> None:
    settings = client.get(SETTINGS, headers=admin_headers).json()
    assert settings["email_configured"] is True
    assert all(not a["notify_timesheets"] and not a["notify_expenses"] for a in settings["admins"])
    _submit_timesheet(client, admin_headers)
    assert _to_admins(outbox) == []


def test_timesheet_submission_emails_opted_in_admins(client: TestClient, admin_headers: dict, outbox: list) -> None:
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    make_admin(client, admin_headers, "quiet@x.com")  # not opted in
    assert _set(client, admin_headers, _super_id(client, admin_headers), True, False).status_code == 200
    assert _set(client, admin_headers, ops_id, True, False).status_code == 200

    _submit_timesheet(client, admin_headers)
    [mail] = _to_admins(outbox)
    assert sorted(mail["to"]) == sorted([ADMIN_EMAIL, "ops@x.com"])
    assert mail["subject"].startswith("Timesheet submitted: jane")
    body = mail["body"]
    assert "jane@x.com" in body and "3 days" in body and "25h (25h regular, 0h overtime)" in body
    assert "$500.00" in body and "Files attached: 1" in body
    assert "Review and approve: https://app.example.com/admin/timesheets/" in body


def test_expense_submission_emails_only_expense_subscribers(client: TestClient, admin_headers: dict, outbox: list) -> None:
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    _set(client, admin_headers, ops_id, False, True)
    _set(client, admin_headers, _super_id(client, admin_headers), True, False)  # timesheets only
    uid, h = make_user(client, admin_headers, "jane@x.com")
    _confirm(client, h)
    _confirm(client, h, b"\xff\xd8\xff\xe0" + b"\x01" * 64)
    assert client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()}).json()["submitted_count"] == 2

    [mail] = outbox
    assert mail["to"] == ["ops@x.com"]
    assert mail["subject"].startswith("Expenses submitted: jane")
    assert "submitted 2 receipts" in mail["body"] and "totalling $20.00" in mail["body"]
    assert f"https://app.example.com/admin/users/{uid}?tab=spend" in mail["body"]

    # submitting again with nothing new sends nothing
    client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()})
    assert len(outbox) == 1


def test_deactivated_admins_are_not_emailed(client: TestClient, admin_headers: dict, outbox: list) -> None:
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    _set(client, admin_headers, ops_id, True, True)
    client.patch(f"/api/admin/users/{ops_id}/active", headers=admin_headers, json={"is_active": False})
    _submit_timesheet(client, admin_headers)
    assert _to_admins(outbox) == []


def test_no_smtp_means_no_email_and_submission_still_works(client: TestClient, admin_headers: dict,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    monkeypatch.setattr(mailer, "send", lambda *a, **k: calls.append(a))
    _set(client, admin_headers, _super_id(client, admin_headers), True, True)
    assert client.get(SETTINGS, headers=admin_headers).json()["email_configured"] is False
    _submit_timesheet(client, admin_headers)
    assert calls == []


def test_mail_failure_does_not_break_the_submission(client: TestClient, admin_headers: dict, outbox: list,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a, **_k):
        raise OSError("SMTP down")
    monkeypatch.setattr(mailer, "send", boom)
    _set(client, admin_headers, _super_id(client, admin_headers), True, True)
    _submit_timesheet(client, admin_headers)  # asserts the submit returned 200


def test_only_the_super_admin_manages_notifications(client: TestClient, admin_headers: dict) -> None:
    ops_id, ops = make_admin(client, admin_headers, "ops@x.com")
    uid, user = make_user(client, admin_headers, "jane@x.com")
    assert client.get(SETTINGS, headers=ops).status_code == 403
    assert _set(client, ops, ops_id, True, True).status_code == 403
    assert client.get(SETTINGS, headers=user).status_code == 403
    assert _set(client, admin_headers, uid, True, True).status_code == 404  # employees aren't admins
    assert _set(client, admin_headers, 999, True, True).status_code == 404

    r = _set(client, admin_headers, ops_id, True, False)
    assert r.status_code == 200 and r.json()["notify_timesheets"] is True and r.json()["notify_expenses"] is False
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["target_email"] == "ops@x.com" and e["action"] == "edited"]
    assert entry["changes"] == {"notify_timesheets": {"from": False, "to": True}}


def test_advance_request_emails_advance_subscribers(client: TestClient, admin_headers: dict, outbox: list) -> None:
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    _set(client, admin_headers, ops_id, False, False, True)
    _set(client, admin_headers, _super_id(client, admin_headers), True, True, False)  # not advances
    _, h = make_user(client, admin_headers, "jane@x.com")
    r = client.post("/api/advances", headers=h, json={
        "category": "Accommodation", "amount_cents": 125050, "reason": "Hotel for the Dallas project", "needed_by": None})
    assert r.status_code == 201
    [mail] = outbox
    assert mail["to"] == ["ops@x.com"]
    assert mail["subject"] == "Advance requested: jane Test, $1,250.50 (Accommodation)"
    assert "Hotel for the Dallas project" in mail["body"] and "https://app.example.com/admin/advances" in mail["body"]


def test_saving_switches_requires_all_three(client: TestClient, admin_headers: dict) -> None:
    """An older page sending only two switches must not silently turn the third off."""
    r = client.put(f"{SETTINGS}/{_super_id(client, admin_headers)}", headers=admin_headers,
                   json={"notify_timesheets": True, "notify_expenses": True})
    assert r.status_code == 422


# ------------------------------------------------------------------ super admin: admins acting on admins
def test_super_admin_is_emailed_when_an_admin_resets_or_deactivates_another_admin(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    other, _ = make_admin(client, admin_headers, "ops2@x.com")
    outbox.clear()

    client.post(f"/api/admin/users/{other}/reset-password", headers=ops)
    client.patch(f"/api/admin/users/{other}/active", headers=ops, json={"is_active": False})
    client.patch(f"/api/admin/users/{other}/active", headers=ops, json={"is_active": False})  # no change: no email
    client.patch(f"/api/admin/users/{other}/active", headers=ops, json={"is_active": True})
    assert [m["to"] for m in outbox] == [["ops2@x.com"]] + [[ADMIN_EMAIL]] * 3  # the reset password went to ops2
    outbox.pop(0)
    assert [m["subject"] for m in outbox] == [
        "Admin password reset: ops2 Test (by ops Test)",
        "Admin deactivated: ops2 Test (by ops Test)",
        "Admin reactivated: ops2 Test (by ops Test)",
    ]
    reset = outbox[0]["body"]
    assert "ops Test (ops@x.com) reset the password of the admin account of ops2 Test (ops2@x.com)" in reset
    assert "https://app.example.com/admin/audit" in reset


def test_owner_is_emailed_when_an_admin_creates_or_renames_another_admin(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    outbox.clear()
    r = client.post("/api/admin/admins", headers=ops, json={"email": "lead@x.com", "first_name": "Lead", "last_name": "Admin"})
    assert r.status_code == 201
    lead = r.json()["user"]["id"]
    client.patch(f"/api/admin/users/{lead}", headers=ops, json={"full_name": "Lead Person"})
    client.patch(f"/api/admin/users/{lead}", headers=ops, json={"full_name": "Lead Person"})  # no change: no email
    to_owner = [m for m in outbox if m["to"] == [ADMIN_EMAIL]]
    assert [m["subject"] for m in to_owner] == ["New admin: Lead Admin (by ops Test)",
                                               "Admin details edited: Lead Person (by ops Test)"]
    assert "full name: Lead Admin → Lead Person" in to_owner[1]["body"]
    # the owner's own changes alert nobody
    outbox.clear()
    client.patch(f"/api/admin/users/{lead}", headers=admin_headers, json={"full_name": "Lead P"})
    assert outbox == []


def test_no_alert_for_the_super_admins_own_actions_or_for_employees(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    other, _ = make_admin(client, admin_headers, "ops2@x.com")
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    outbox.clear()
    client.post(f"/api/admin/users/{other}/reset-password", headers=admin_headers)  # the super admin did it
    client.post(f"/api/admin/users/{uid}/reset-password", headers=ops)  # an employee, not an admin
    client.patch(f"/api/admin/users/{uid}/active", headers=ops, json={"is_active": False})
    assert [(m["to"], m["subject"]) for m in outbox] == [(["ops2@x.com"], "Your Hourwisely password was reset")]
