"""Admin timesheet download: a ZIP with daily hours and notes, submission totals and pay, and the
attached screenshots, for a chosen period (a month or a week)."""
import csv
import io
import zipfile
from datetime import timedelta

from fastapi.testclient import TestClient

from tests.conftest import make_admin, make_worker
from tests.test_timesheet_approvals import PNG, _attach, _submit
from tests.test_timesheets import SUNDAY, _week

# SUNDAY is 2026-09-27, so its week (Sep 27 – Oct 3) crosses a month boundary.
WEEK_END = SUNDAY + timedelta(days=6)


def _export(client: TestClient, headers: dict, uid: int, start, end):
    return client.get(f"/api/admin/users/{uid}/timesheets/export", headers=headers,
                      params={"start": str(start), "end": str(end)})


def _open(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(response.content))


def _rows(zf: zipfile.ZipFile, name: str) -> list[dict]:
    text = zf.read(name).decode("utf-8")
    assert text.startswith("﻿")  # byte-order mark, so Excel reads UTF-8 correctly
    return list(csv.DictReader(io.StringIO(text[1:])))


def _submitted_week(client: TestClient, admin_headers: dict, notes: dict[int, str] | None = None):
    """Mon–Wed submitted with one screenshot; Thu logged but not submitted."""
    uid, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8], notes=notes))
    _attach(client, h)
    assert _submit(client, h).status_code == 200
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8, 6], notes=notes))
    return uid, h


def test_week_export_has_daily_notes_totals_and_screenshots(client: TestClient, admin_headers: dict) -> None:
    uid, _ = _submitted_week(client, admin_headers, notes={1: "Client onsite", 4: "Half day"})
    r = _export(client, admin_headers, uid, SUNDAY, WEEK_END)
    assert 'filename="timesheets_u-test_2026-09-27_to_2026-10-03.zip"' in r.headers["content-disposition"]
    zf = _open(r)

    daily = _rows(zf, "daily-hours.csv")
    days = [d for d in daily if d["Date"] != "Total"]
    assert [d["Date"] for d in days] == ["2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01"]
    assert days[0]["Note"] == "Client onsite" and days[0]["Hours"] == "8.00" and days[0]["Day"] == "Monday"
    assert days[0]["Status"] == "Waiting for approval" and days[0]["Submission ID"]
    assert days[3]["Status"] == "Not submitted" and days[3]["Note"] == "Half day"
    assert daily[-1]["Date"] == "Total" and daily[-1]["Hours"] == "30.00"

    [sub] = _rows(zf, "submissions.csv")
    assert sub["Days worked"] == "3" and sub["Total hours"] == "24.00" and sub["Regular hours"] == "24.00"
    assert sub["Hourly rate"] == "20.00" and sub["Total pay"] == "480.00" and sub["Attachments"] == "1"

    shots = [n for n in zf.namelist() if n.startswith("attachments/")]
    assert shots == [f"attachments/2026-09-27_submission-{sub['Submission ID']}/01_approved.png"]
    assert zf.read(shots[0]) == PNG
    assert "Period: 2026-09-27 to 2026-10-03" in zf.read("README.txt").decode()


def test_month_export_includes_only_that_months_days(client: TestClient, admin_headers: dict) -> None:
    uid, _ = _submitted_week(client, admin_headers)
    september = _open(_export(client, admin_headers, uid, "2026-09-01", "2026-09-30"))
    days = [d["Date"] for d in _rows(september, "daily-hours.csv") if d["Date"] != "Total"]
    assert days == ["2026-09-28", "2026-09-29", "2026-09-30"]
    # the submission (Sep 28 – Sep 30) is listed with its screenshot
    assert len(_rows(september, "submissions.csv")) == 1
    assert any(n.startswith("attachments/") for n in september.namelist())

    october = _open(_export(client, admin_headers, uid, "2026-10-01", "2026-10-31"))
    assert [d["Date"] for d in _rows(october, "daily-hours.csv") if d["Date"] != "Total"] == ["2026-10-01"]
    assert _rows(october, "submissions.csv") == []  # Thu is not submitted yet
    assert not any(n.startswith("attachments/") for n in october.namelist())


def test_notes_cannot_run_as_spreadsheet_formulas(client: TestClient, admin_headers: dict) -> None:
    uid, _ = _submitted_week(client, admin_headers, notes={1: '=HYPERLINK("http://evil.example","x")'})
    days = _rows(_open(_export(client, admin_headers, uid, SUNDAY, WEEK_END)), "daily-hours.csv")
    assert days[0]["Note"] == '\'=HYPERLINK("http://evil.example","x")'


def test_empty_period_still_downloads(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_worker(client, admin_headers, "u@x.com")
    zf = _open(_export(client, admin_headers, uid, "2026-01-01", "2026-01-31"))
    assert _rows(zf, "submissions.csv") == [] and _rows(zf, "daily-hours.csv")[-1]["Hours"] == "0.00"


def test_export_rules_and_activity_log(client: TestClient, admin_headers: dict) -> None:
    uid, h = _submitted_week(client, admin_headers)
    admin_id, admin2 = make_admin(client, admin_headers, "ops@x.com")
    assert _export(client, h, uid, SUNDAY, WEEK_END).status_code == 403          # employees can't
    assert _export(client, admin2, uid, SUNDAY, WEEK_END).status_code == 200     # any admin can
    assert _export(client, admin_headers, admin_id, SUNDAY, WEEK_END).status_code == 404  # not an employee
    assert _export(client, admin_headers, uid, WEEK_END, SUNDAY).status_code == 400       # backwards
    assert _export(client, admin_headers, uid, "2025-01-01", "2026-06-01").status_code == 400  # too long
    assert _export(client, admin_headers, uid, "nope", WEEK_END).status_code == 422

    events = client.get("/api/admin/activity", headers=admin_headers).json()["recent"]
    assert any(e["event"] == "timesheets_exported" and e["detail"]["target_user_id"] == uid for e in events)


def test_returned_submission_days_show_as_not_submitted(client: TestClient, admin_headers: dict) -> None:
    uid, _ = _submitted_week(client, admin_headers)
    sub_id = client.get(f"/api/admin/users/{uid}/timesheets", headers=admin_headers).json()[0]["id"]
    client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "Fix Tuesday"})
    zf = _open(_export(client, admin_headers, uid, SUNDAY, WEEK_END))
    assert {d["Status"] for d in _rows(zf, "daily-hours.csv") if d["Date"] != "Total"} == {"Not submitted"}
    [sub] = _rows(zf, "submissions.csv")
    assert sub["Status"] == "Sent back" and sub["Admin comment"] == "Fix Tuesday"
