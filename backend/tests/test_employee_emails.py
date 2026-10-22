"""Emails to employees: their timesheet was received, approved or sent back, and the Thursday /
Friday reminder to submit hours."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import mailer
from app.money import week_start_sunday
from app.services import email_outbox, reminders
from tests.conftest import make_admin, make_user, make_worker
from tests.test_notifications import outbox  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import PNG, _attach, _save, _submit
from tests.test_timesheets import SUNDAY, _week

THURSDAY = SUNDAY + timedelta(days=4)  # 2026-10-01, in the past week the other tests use


def _mine(outbox: list[dict], email: str = "jane@x.com") -> list[dict]:
    return [m for m in outbox if m["to"] == [email]]


# ------------------------------------------------------------------ timesheet status
def test_employee_is_emailed_when_timesheet_is_received_approved_or_sent_back(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, h = make_worker(client, admin_headers, "jane@x.com")
    _save(client, h, [0, 8, 8])
    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    [received] = _mine(outbox)
    assert received["subject"] == "Timesheet received: Mon Sep 28, 2026 – Tue Sep 29, 2026"
    assert "waiting for admin approval" in received["body"] and "16h (16h regular, 0h overtime)" in received["body"]
    assert f"https://app.example.com/timesheets?week={SUNDAY}" in received["body"]

    client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "Tuesday is 7h"})
    returned = _mine(outbox)[-1]
    assert returned["subject"].startswith("Timesheet sent back:")
    assert "What to fix: Tuesday is 7h" in returned["body"]

    _save(client, h, [0, 8, 7])
    _attach(client, h, PNG + b"2")
    again = _submit(client, h).json()["submissions"][-1]["id"]
    client.post(f"/api/admin/timesheets/{again}/approve", headers=admin_headers)
    approved = _mine(outbox)[-1]
    assert approved["subject"].startswith("Timesheet approved:") and "15h" in approved["body"]
    assert [m["subject"].split(":")[0] for m in _mine(outbox)] == [
        "Timesheet received", "Timesheet sent back", "Timesheet received", "Timesheet approved"]


def test_a_failed_decision_sends_nothing(client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, h = make_worker(client, admin_headers, "jane@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    client.post(f"/api/admin/timesheets/{sub_id}/approve", headers=admin_headers)
    count = len(outbox)
    assert client.post(f"/api/admin/timesheets/{sub_id}/approve", headers=admin_headers).status_code == 409
    assert len(outbox) == count


# ------------------------------------------------------------------ reminders
def test_every_employee_gets_a_reminder_listing_what_is_open(client: TestClient, admin_headers: dict, outbox: list) -> None:
    _, behind = make_worker(client, admin_headers, "jane@x.com")
    _, done = make_worker(client, admin_headers, "done@x.com")
    make_user(client, admin_headers, "idle@x.com")  # nothing logged at all
    make_admin(client, admin_headers, "ops@x.com")  # admins don't get reminders
    client.put("/api/timesheets/weekly", headers=behind, json=_week([0, 8, 8, 6]))
    _save(client, done, [0, 8])
    _attach(client, done)
    _submit(client, done)
    outbox.clear()

    assert reminders.send_timesheet_reminders(THURSDAY) == 3
    by_to = {m["to"][0]: m for m in outbox}
    assert set(by_to) == {"jane@x.com", "done@x.com", "idle@x.com"}
    assert all(m["subject"] == "Reminder: submit your timesheet" for m in outbox)
    assert all("must be submitted" in m["body"] for m in outbox)
    jane = by_to["jane@x.com"]["body"]
    assert "Mon Sep 28, 2026 – Wed Sep 30, 2026: 22h" in jane and "haven't logged" not in jane
    assert "You haven't logged any hours for this week yet." in by_to["idle@x.com"]["body"]
    assert "Everything you've logged so far is submitted" in by_to["done@x.com"]["body"]

    # one a day, however often the check runs
    assert reminders.send_timesheet_reminders(THURSDAY) == 0
    assert reminders.send_timesheet_reminders(THURSDAY + timedelta(days=1)) == 3


def test_reminders_skip_inactive_and_never_signed_in_users(client: TestClient, admin_headers: dict, outbox: list) -> None:
    uid, _ = make_user(client, admin_headers, "gone@x.com")
    client.patch(f"/api/admin/users/{uid}/active", headers=admin_headers, json={"is_active": False})
    client.post("/api/admin/users", headers=admin_headers,
                json={"email": "new@x.com", "first_name": "N", "last_name": "U", "employee_code": "E-N"})
    outbox.clear()
    assert reminders.send_timesheet_reminders(THURSDAY) == 0


# ------------------------------------------------------------------ delivery: queued and retried
def _fail_sends(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a, **_k):
        raise OSError("SMTP down")
    monkeypatch.setattr(mailer, "send", boom)


def _outbox_rows() -> list:
    from app.db import session_factory
    from app.models import OutgoingEmail
    with session_factory()() as db:
        return [(e.kind, e.status, e.attempts) for e in db.query(OutgoingEmail).order_by(OutgoingEmail.id)]


def test_a_status_email_the_server_rejects_is_retried_until_it_goes_out(
        client: TestClient, admin_headers: dict, outbox: list, monkeypatch: pytest.MonkeyPatch) -> None:
    _, h = make_worker(client, admin_headers, "jane@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    real = mailer.send
    _fail_sends(monkeypatch)
    assert client.post(f"/api/admin/timesheets/{sub_id}/approve", headers=admin_headers).status_code == 200
    assert _outbox_rows()[-1] == ("timesheet_status", "pending", 1)

    later = datetime.now(timezone.utc) + timedelta(minutes=2)
    assert email_outbox.deliver_due(later) == 0  # still down: next retry pushed out
    assert _outbox_rows()[-1] == ("timesheet_status", "pending", 2)
    monkeypatch.setattr(mailer, "send", real)
    assert email_outbox.deliver_due(datetime.now(timezone.utc)) == 0  # not due yet
    assert email_outbox.deliver_due(later + timedelta(minutes=10)) == 1
    assert _outbox_rows()[-1] == ("timesheet_status", "sent", 3)
    assert _mine(outbox)[-1]["subject"].startswith("Timesheet approved:")


def test_a_reminder_the_server_rejects_is_retried(client: TestClient, admin_headers: dict, outbox: list,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    make_user(client, admin_headers, "jane@x.com")
    real = mailer.send
    _fail_sends(monkeypatch)
    assert reminders.send_timesheet_reminders(THURSDAY) == 1  # queued
    monkeypatch.setattr(mailer, "send", real)
    assert email_outbox.deliver_due(datetime.now(timezone.utc) + timedelta(minutes=2)) == 1
    assert [m["subject"] for m in outbox] == ["Reminder: submit your timesheet"]


def test_delivery_gives_up_after_the_last_retry(client: TestClient, admin_headers: dict, outbox: list,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    make_user(client, admin_headers, "jane@x.com")
    _fail_sends(monkeypatch)
    reminders.send_timesheet_reminders(THURSDAY)
    when = datetime.now(timezone.utc)
    for gap in email_outbox.RETRY_GAPS:
        when += gap + timedelta(seconds=1)
        email_outbox.deliver_due(when)
    assert _outbox_rows() == [("timesheet_reminder", "failed", email_outbox.MAX_ATTEMPTS)]


def test_reminders_go_out_on_the_configured_days_and_hour(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("TIMESHEET_REMINDER_DAYS", "thu, Friday")
    monkeypatch.setenv("TIMESHEET_REMINDER_HOUR", "9")
    config.get_settings.cache_clear()
    thursday = datetime(2026, 10, 22, 9, 0)
    assert week_start_sunday(thursday.date()) == date(2026, 10, 18) and thursday.weekday() == 3
    assert reminders.is_due(thursday) and reminders.is_due(thursday + timedelta(days=1))
    assert not reminders.is_due(thursday - timedelta(minutes=1))       # before 9 AM
    assert not reminders.is_due(thursday - timedelta(days=1))          # Wednesday
    monkeypatch.setenv("TIMESHEET_REMINDER_DAYS", "")
    config.get_settings.cache_clear()
    assert not reminders.is_due(thursday)
    config.get_settings.cache_clear()
