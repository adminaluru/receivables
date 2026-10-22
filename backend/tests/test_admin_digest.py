"""What waits for the admins: the counts on the admin tabs, and the Friday-Sunday summary email."""
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.services import admin_digest
from tests.conftest import ADMIN_EMAIL, make_admin, make_user, make_worker
from tests.test_advances import ADMIN, _request
from tests.test_notifications import _set, _super_id, outbox  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import _attach, _save, _submit

FRIDAY = date(2026, 10, 23)
PENDING = "/api/admin/pending"


def _waiting_setup(client: TestClient, admin_headers: dict) -> dict:
    """One timesheet waiting, one pay-rate request, one advance to approve and one to pay out."""
    _, jane = make_worker(client, admin_headers, "jane@x.com")
    _save(client, jane, [0, 8, 8])
    _attach(client, jane)
    _submit(client, jane)
    _, sam = make_user(client, admin_headers, "sam@x.com")
    client.put("/api/timesheets/rates", headers=sam, json={"hourly_rate_cents": 2500, "overtime_rate_cents": 3750})
    _request(client, jane)
    to_pay = _request(client, jane, amount_cents=20000, category="Salary")
    client.post(f"{ADMIN}/{to_pay['id']}/approve", headers=admin_headers)
    return {"jane": jane}


def test_admin_tabs_count_what_is_waiting(client: TestClient, admin_headers: dict) -> None:
    assert client.get(PENDING, headers=admin_headers).json() == {
        "timesheets": 0, "rate_requests": 0, "advances_to_approve": 0, "advances_to_pay": 0}
    who = _waiting_setup(client, admin_headers)
    assert client.get(PENDING, headers=admin_headers).json() == {
        "timesheets": 1, "rate_requests": 1, "advances_to_approve": 1, "advances_to_pay": 1}
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    assert client.get(PENDING, headers=ops).status_code == 200
    assert client.get(PENDING, headers=who["jane"]).status_code == 403


def test_nobody_switched_on_means_the_super_admin_gets_everything(client: TestClient, admin_headers: dict, outbox: list) -> None:
    _waiting_setup(client, admin_headers)
    make_admin(client, admin_headers, "ops@x.com")  # not switched on: gets nothing
    outbox.clear()

    assert admin_digest.send_admin_digests(FRIDAY) == 1
    [mail] = outbox
    assert mail["to"] == [ADMIN_EMAIL] and mail["subject"] == "Waiting for approval: 4 items"
    body = mail["body"]
    assert "Timesheets waiting for approval (1)" in body and "jane Test: Mon Sep 28, 2026 – Tue Sep 29, 2026, 16h" in body
    assert "Pay-rate requests (1)" in body and "sam Test: $25.00/h, $37.50/h overtime" in body
    assert "Advance requests to approve or reject (1)" in body and "$500.00 Travel" in body
    assert "Approved advances not paid out yet (1)" in body and "$200.00 Salary" in body
    assert "https://app.example.com/admin/approvals" in body and "https://app.example.com/admin/advances" in body

    # once a day, however often the check runs; again the next day
    assert admin_digest.send_admin_digests(FRIDAY) == 0
    assert admin_digest.send_admin_digests(FRIDAY + timedelta(days=1)) == 1


def test_each_admin_gets_the_parts_they_are_switched_on_for(client: TestClient, admin_headers: dict, outbox: list) -> None:
    _waiting_setup(client, admin_headers)
    ops_id, _ = make_admin(client, admin_headers, "ops@x.com")
    money_id, _ = make_admin(client, admin_headers, "money@x.com")
    _set(client, admin_headers, ops_id, True, False, False)      # timesheets
    _set(client, admin_headers, money_id, False, False, True)    # advances
    outbox.clear()

    assert admin_digest.send_admin_digests(FRIDAY) == 2  # both parts covered: the super admin gets nothing
    by_to = {m["to"][0]: m for m in outbox}
    assert set(by_to) == {"ops@x.com", "money@x.com"}
    assert by_to["ops@x.com"]["subject"] == "Waiting for approval: 2 items"
    assert "Timesheets" in by_to["ops@x.com"]["body"] and "Advance" not in by_to["ops@x.com"]["body"]
    assert by_to["money@x.com"]["subject"] == "Waiting for approval: 2 items"
    assert "Advance requests" in by_to["money@x.com"]["body"] and "Timesheets" not in by_to["money@x.com"]["body"]


def test_nothing_waiting_sends_nothing(client: TestClient, admin_headers: dict, outbox: list) -> None:
    _set(client, admin_headers, _super_id(client, admin_headers), True, True, True)
    make_user(client, admin_headers, "jane@x.com")
    outbox.clear()
    assert admin_digest.send_admin_digests(FRIDAY) == 0 and outbox == []


def test_summaries_go_out_friday_to_sunday_from_9(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("ADMIN_DIGEST_DAYS", "fri,sat,sun")
    monkeypatch.setenv("ADMIN_DIGEST_HOUR", "9")
    config.get_settings.cache_clear()
    friday_9 = datetime(2026, 10, 23, 9, 0)
    assert all(admin_digest.is_due(friday_9 + timedelta(days=d)) for d in range(3))   # Fri, Sat, Sun
    assert not admin_digest.is_due(friday_9 + timedelta(days=3))                       # Monday
    assert not admin_digest.is_due(friday_9 - timedelta(days=1))                       # Thursday
    assert not admin_digest.is_due(friday_9 - timedelta(minutes=1))                    # before 9 AM
    config.get_settings.cache_clear()
