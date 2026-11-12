"""Each company's own reminder times (Phase 3 Step 11, P2-13): the timesheet reminder and the admin
summary go out on the company's days, from its hour, in its own time zone (Admin › Reminders). The
owner and admins set them; only the owner changes the time zone."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session_factory
from app.models import Company, ReminderLog
from app.services import admin_digest, reminders
from tests.conftest import ADMIN_EMAIL, make_admin, make_user
from tests.test_admin_digest import _waiting_setup
from tests.test_companies import acme  # noqa: F401  (fixture)
from tests.test_notifications import outbox  # noqa: F401  (fixture)

TIMES = "/api/admin/reminder-times"
SETTINGS = "/api/company/settings"
THURSDAY = date(2026, 10, 22)  # Central is UTC-5 that day (daylight time)
DEFAULT = {"timesheet_reminder_days": ["thu", "fri"], "timesheet_reminder_hour": 9,
           "admin_digest_days": ["fri", "sat", "sun"], "admin_digest_hour": 9}


def _utc(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)


def _set_times(client: TestClient, headers: dict, **changes) -> dict:
    r = client.put(TIMES, headers=headers, json={**DEFAULT, **changes})
    assert r.status_code == 200, r.text
    return r.json()


def _set_zone(client: TestClient, owner: dict, zone: str) -> None:
    r = client.put(SETTINGS, headers=owner, json={"display_name": "Acme", "time_zone": zone})
    assert r.status_code == 200, r.text


def _claimed_days() -> set[tuple[int, date]]:
    with session_factory()() as db:
        return {(r.company_id, r.sent_on) for r in db.scalars(select(ReminderLog).where(ReminderLog.kind == reminders.KIND))}


# ------------------------------------------------------------------ when they go out
def test_each_company_gets_its_reminder_at_its_own_local_hour(
        client: TestClient, admin_headers: dict, acme: dict, outbox: list) -> None:
    _set_times(client, admin_headers)                 # Kalven: America/Chicago, Thu/Fri from 9
    _set_times(client, acme["owner"])
    _set_zone(client, acme["owner"], "America/New_York")
    make_user(client, admin_headers, "jane@x.com")
    make_user(client, acme["owner"], "bob@acme.example")
    outbox.clear()

    assert reminders.send_if_due(_utc(THURSDAY, 12, 59)) == 0   # 7:59 Central, 8:59 Eastern
    assert reminders.send_if_due(_utc(THURSDAY, 13, 0)) == 1    # 9:00 Eastern: Acme only
    assert [m["to"] for m in outbox] == [["bob@acme.example"]]
    assert reminders.send_if_due(_utc(THURSDAY, 14, 0)) == 1    # 9:00 Central: Kalven
    assert outbox[-1]["to"] == ["jane@x.com"]
    assert reminders.send_if_due(_utc(THURSDAY, 15, 0)) == 0    # once a day each


def test_a_companys_own_days_and_hour_replace_the_defaults(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _set_times(client, admin_headers, timesheet_reminder_days=["mon"], timesheet_reminder_hour=7)
    make_user(client, admin_headers, "jane@x.com")
    outbox.clear()
    assert reminders.send_if_due(_utc(THURSDAY, 15, 0)) == 0           # Thursday is no longer a reminder day
    monday = date(2026, 10, 19)
    assert reminders.send_if_due(_utc(monday, 11, 59)) == 0            # 6:59 Central
    assert reminders.send_if_due(_utc(monday, 12, 0)) == 1             # 7:00 Central
    _set_times(client, admin_headers, timesheet_reminder_days=[])      # no days: no reminders at all
    assert reminders.send_if_due(_utc(date(2026, 10, 26), 20, 0)) == 0


def test_the_reminder_is_claimed_for_the_companys_own_date_around_midnight(
        client: TestClient, admin_headers: dict, acme: dict, outbox: list) -> None:
    _set_times(client, admin_headers)
    _set_times(client, acme["owner"], timesheet_reminder_days=["fri"], timesheet_reminder_hour=0)
    _set_zone(client, acme["owner"], "Asia/Tokyo")
    make_user(client, admin_headers, "jane@x.com")
    make_user(client, acme["owner"], "bob@acme.example")
    outbox.clear()
    # Thursday 15:30 UTC: 10:30 Thursday in Chicago, 00:30 Friday in Tokyo. Both are due, each on its own date.
    assert reminders.send_if_due(_utc(THURSDAY, 15, 30)) == 2
    kalven_id = next(c for c, _ in _claimed_days() if c != acme["id"])
    assert _claimed_days() == {(kalven_id, THURSDAY), (acme["id"], date(2026, 10, 23))}
    assert reminders.send_if_due(_utc(date(2026, 10, 23), 3, 0)) == 0  # still Friday in Tokyo: already sent


def test_the_admin_summary_follows_the_company_time_too(
        client: TestClient, admin_headers: dict, outbox: list) -> None:
    _set_times(client, admin_headers, admin_digest_days=["thu"], admin_digest_hour=17)
    _waiting_setup(client, admin_headers)
    outbox.clear()
    assert admin_digest.send_if_due(_utc(THURSDAY, 21, 59)) == 0   # 16:59 Central
    assert admin_digest.send_if_due(_utc(THURSDAY, 22, 0)) == 1    # 17:00 Central
    assert outbox[-1]["to"] == [ADMIN_EMAIL] and outbox[-1]["subject"].startswith("Waiting for approval")
    assert admin_digest.send_if_due(_utc(THURSDAY, 23, 0)) == 0


def test_a_new_company_starts_from_the_platform_defaults(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("TIMESHEET_REMINDER_DAYS", "Friday, mon")
    monkeypatch.setenv("TIMESHEET_REMINDER_HOUR", "7")
    monkeypatch.setenv("ADMIN_DIGEST_DAYS", "")
    monkeypatch.setenv("ADMIN_DIGEST_HOUR", "18")
    config.get_settings.cache_clear()
    with session_factory()() as db:
        company = Company(name="Newco", slug="newco", status="active", display_name="Newco")
        db.add(company)
        db.commit()
        assert (company.timesheet_reminder_days, company.timesheet_reminder_hour,
                company.admin_digest_days, company.admin_digest_hour) == ("mon,fri", 7, "", 18)
    config.get_settings.cache_clear()


# ------------------------------------------------------------------ who sets them
def test_owner_and_admins_set_reminder_times_but_only_the_owner_the_time_zone(
        client: TestClient, admin_headers: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    _, jane = make_user(client, admin_headers, "jane@x.com")
    assert client.get(TIMES, headers=jane).status_code == 403
    assert client.put(TIMES, headers=jane, json=DEFAULT).status_code == 403

    got = _set_times(client, ops, timesheet_reminder_days=["fri", "mon", "fri"], timesheet_reminder_hour=8)
    assert got == {**DEFAULT, "timesheet_reminder_days": ["mon", "fri"], "timesheet_reminder_hour": 8,
                   "time_zone": "America/Chicago", "client_send_hour": 9, "client_weekdays_only": False}
    assert client.get(TIMES, headers=admin_headers).json() == got

    # The time zone drives invoice dates, due dates and deadlines: an admin can't change it.
    assert client.put(SETTINGS, headers=ops, json={"display_name": "Kalven", "time_zone": "Asia/Tokyo"}).status_code == 403
    assert client.get(TIMES, headers=ops).json()["time_zone"] == "America/Chicago"
    mine = {k: got[k] for k in DEFAULT}  # an extra time_zone in the body is ignored
    assert client.put(TIMES, headers=ops, json={**mine, "time_zone": "Asia/Tokyo"}).json()["time_zone"] == "America/Chicago"
    assert client.put(SETTINGS, headers=admin_headers,
                      json={"display_name": "Kalven", "time_zone": "Asia/Tokyo"}).status_code == 200
    assert client.get(TIMES, headers=ops).json()["time_zone"] == "Asia/Tokyo"

    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "reminder_times_set"]
    assert (entry["actor_email"], entry["target_role"], entry["target_email"]) == ("ops@x.com", "policy",
                                                                                   "Company: reminder times")
    assert entry["changes"]["timesheet_reminder_hour"]["to"] == 8
    assert entry["changes"]["timesheet_reminder_days"]["to"] == "mon,fri"
    _set_times(client, ops, timesheet_reminder_days=["mon", "fri"], timesheet_reminder_hour=8)  # no change: no entry
    assert len([e for e in client.get("/api/admin/audit", headers=admin_headers).json()
                if e["action"] == "reminder_times_set"]) == 1


@pytest.mark.parametrize("bad", [{"timesheet_reminder_hour": 24}, {"admin_digest_hour": -1},
                                 {"timesheet_reminder_days": ["thursday"]}, {"admin_digest_days": ["xyz"]}])
def test_reminder_times_are_checked(client: TestClient, admin_headers: dict, bad: dict) -> None:
    assert client.put(TIMES, headers=admin_headers, json={**DEFAULT, **bad}).status_code == 422


def test_a_company_only_ever_changes_its_own_reminder_times(
        client: TestClient, admin_headers: dict, acme: dict) -> None:
    _set_times(client, admin_headers)
    _set_times(client, acme["owner"], timesheet_reminder_days=["sat"], timesheet_reminder_hour=6)
    assert client.get(TIMES, headers=admin_headers).json()["timesheet_reminder_days"] == ["thu", "fri"]
    assert client.get(TIMES, headers=acme["owner"]).json()["timesheet_reminder_days"] == ["sat"]
