"""Several time entries per day (Phase 3 Step 1; P2-14, P3-04): one per assignment and type, pay
identical to the same hours on one line (D-18), billing overtime per assignment, hours without a
client listed and assigned by an admin (audited), and the migration that links existing days."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from tests.conftest import make_user, make_worker
from tests.test_clients import _party
from tests.test_policies import pinned_today  # noqa: F401  (fixture)
from tests.test_policy_dryrun import _run
from tests.test_timesheet_approvals import _attach
from tests.test_timesheets import SUNDAY

H = 60
WEEKLY = "/api/timesheets/weekly"
UNASSIGNED = "/api/admin/time-entries/unassigned"


def _line(day: int, hours: float, assignment: int | None = None, type_: str = "work", note: str = "",
          week: date = SUNDAY, internal: bool = False) -> dict:
    """No assignment and not internal = not assigned yet."""
    return {"work_date": (week + timedelta(days=day)).isoformat(), "assignment_id": assignment, "internal": internal,
            "minutes": int(hours * H), "entry_type": type_, "note": note}


def _put(client: TestClient, h: dict, *lines: dict, week: date = SUNDAY):
    return client.put(WEEKLY, headers=h, json={"week_start": week.isoformat(), "entries": list(lines)})


def _assignment(client: TestClient, admin: dict, uid: int, party: str, start: str = "2026-09-01",
                end: str | None = None) -> int:
    party_id = _party(client, admin, party)["id"]
    r = client.post("/api/admin/assignments", headers=admin,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party_id, "start_date": start, "end_date": end})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _submit_and_approve(client: TestClient, admin: dict, h: dict, week: date = SUNDAY) -> dict:
    _attach(client, h, week=week)
    r = client.post(f"/api/timesheets/{week}/submit", headers=h)
    assert r.status_code == 200, r.text
    sub = r.json()["submissions"][-1]
    assert client.post(f"/api/admin/timesheets/{sub['id']}/approve", headers=admin).status_code == 200
    return sub


# ---------------------------------------------------------------- several entries per day
def test_a_day_holds_several_entries_and_the_same_client_with_two_types(client: TestClient,
                                                                         admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    b = _assignment(client, admin_headers, uid, "Fabrikam")
    r = _put(client, h, _line(1, 4, a), _line(1, 4, b, note="Migration"), _line(2, 4, a), _line(2, 4, a, "time_off"),
             _line(3, 2, internal=True))
    assert r.status_code == 200, r.text
    monday, tuesday, wednesday = r.json()["days"][1:4]
    assert monday["minutes"] == 8 * H and monday["logged"] is True
    assert [(e["client_name"], e["entry_type"], e["minutes"], e["note"]) for e in monday["entries"]] == [
        ("Contoso", "work", 4 * H, ""), ("Fabrikam", "work", 4 * H, "Migration")]
    assert [(e["assignment_id"], e["entry_type"]) for e in tuesday["entries"]] == [(a, "work"), (a, "time_off")]
    assert tuesday["minutes"] == 8 * H and tuesday["entry_type"] == "work"  # main type: work wins a tie
    assert [(e["assignment_id"], e["internal"], e["client_name"]) for e in wednesday["entries"]] == [(None, True, "")]
    assert r.json()["total_minutes"] == 18 * H

    again = _put(client, h, _line(1, 4, a), _line(1, 4, b, note="Migration"), _line(2, 4, a),
                 _line(2, 4, a, "time_off"), _line(3, 2, internal=True))
    assert again.json()["days"] == r.json()["days"]  # idempotent: the same rows, ids included, never appended


def test_a_duplicate_entry_is_refused(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    r = _put(client, h, _line(1, 4, a), _line(1, 3, a))
    assert r.status_code == 400 and "two work lines for Contoso" in r.json()["detail"]
    r = _put(client, h, _line(1, 4, internal=True), _line(1, 3, internal=True))  # two internal lines of one type
    assert r.status_code == 400 and "no client" in r.json()["detail"]
    assert _put(client, h, _line(1, 4, a, internal=True)).status_code == 422  # a client and internal at once
    assert _put(client, h, _line(1, 4), _line(1, 3, type_="holiday")).status_code == 200


def test_another_persons_or_an_inactive_assignment_is_refused(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    other, _ = make_worker(client, admin_headers, "other@x.com")
    theirs = _assignment(client, admin_headers, other, "Contoso")
    r = _put(client, h, _line(1, 8, theirs))
    assert r.status_code == 400 and "your own assignments" in r.json()["detail"]

    ended = _assignment(client, admin_headers, uid, "Fabrikam", start="2026-09-01", end="2026-09-28")  # ends Monday
    assert _put(client, h, _line(1, 8, ended)).status_code == 200
    r = _put(client, h, _line(2, 8, ended))
    assert r.status_code == 400 and "isn't active on 2026-09-29" in r.json()["detail"]
    later = _assignment(client, admin_headers, uid, "Litware", start="2026-10-01")
    assert _put(client, h, _line(3, 8, later)).status_code == 400  # not started yet


def test_pay_is_identical_to_the_same_hours_on_one_line(client: TestClient, admin_headers: dict) -> None:
    """D-18: 10 h a day as 6 h + 4 h on two clients pays exactly what 10 h on one line pays."""
    split_uid, split = make_worker(client, admin_headers, "split@x.com", hourly=2500, overtime=3750)
    a = _assignment(client, admin_headers, split_uid, "Contoso")
    b = _assignment(client, admin_headers, split_uid, "Fabrikam")
    one_uid, one = make_worker(client, admin_headers, "one@x.com", hourly=2500, overtime=3750)

    split_week = _put(client, split, *[x for d in range(1, 6) for x in (_line(d, 6, a), _line(d, 4, b))]).json()
    one_week = _put(client, one, *[_line(d, 10) for d in range(1, 6)]).json()
    fields = ("total_minutes", "regular_minutes", "overtime_minutes", "regular_pay_cents", "overtime_pay_cents",
              "total_pay_cents")
    assert [split_week[f] for f in fields] == [one_week[f] for f in fields] == [
        50 * H, 40 * H, 10 * H, 100_000, 37_500, 137_500]
    assert [(d["regular_minutes"], d["overtime_minutes"]) for d in split_week["days"]] == \
        [(d["regular_minutes"], d["overtime_minutes"]) for d in one_week["days"]]

    split_sub = _submit_and_approve(client, admin_headers, split)
    one_sub = _submit_and_approve(client, admin_headers, one)
    assert [split_sub[f] for f in fields] == [one_sub[f] for f in fields]
    assert split_sub["days_worked"] == one_sub["days_worked"] == 5

    month = client.get("/api/overview/monthly", headers=split, params={"day": "2026-09-30"}).json()
    other = client.get("/api/overview/monthly", headers=one, params={"day": "2026-09-30"}).json()
    assert (month["regular_minutes"], month["overtime_minutes"], month["total_pay_cents"]) == \
        (other["regular_minutes"], other["overtime_minutes"], other["total_pay_cents"])
    history = client.get("/api/timesheets/history", headers=split).json()
    assert [(r["total_minutes"], r["total_pay_cents"]) for r in history] == \
        [(r["total_minutes"], r["total_pay_cents"]) for r in client.get("/api/timesheets/history", headers=one).json()]


def test_submitted_entries_are_locked(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    b = _assignment(client, admin_headers, uid, "Fabrikam")
    lines = [_line(1, 4, a), _line(1, 4, b)]
    assert _put(client, h, *lines).status_code == 200
    _attach(client, h)
    week = client.post(f"/api/timesheets/{SUNDAY}/submit", headers=h).json()
    assert week["days"][1]["locked"] is True

    assert _put(client, h, *reversed(lines)).status_code == 200  # sent unchanged (any order): fine
    assert _put(client, h).status_code == 200                     # or left out: kept
    assert len(client.get(WEEKLY, headers=h, params={"day": str(SUNDAY)}).json()["days"][1]["entries"]) == 2
    assert _put(client, h, _line(1, 5, a), _line(1, 4, b)).status_code == 409  # hours changed
    assert _put(client, h, *lines, _line(1, 1, type_="time_off")).status_code == 409  # a line added to a locked day
    assert _put(client, h, _line(1, 4, a)).status_code == 409  # a line removed


# ---------------------------------------------------------------- billing overtime per assignment
def test_30_hours_for_a_and_20_for_b_bill_no_overtime_but_pay_overtime_on_50(client: TestClient,
                                                                            admin_headers: dict) -> None:
    sep_13 = date(2026, 9, 13)
    uid, h = make_worker(client, admin_headers, "jane@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    b = _assignment(client, admin_headers, uid, "Fabrikam")
    r = _put(client, h, *[x for d in range(1, 6) for x in (_line(d, 6, a, week=sep_13), _line(d, 4, b, week=sep_13))],
             week=sep_13)
    assert r.status_code == 200, r.text
    sub = _submit_and_approve(client, admin_headers, h, week=sep_13)
    assert (sub["regular_minutes"], sub["overtime_minutes"]) == (40 * H, 10 * H)  # pay: the full week

    parties = {p["name"]: p["id"] for p in client.get("/api/admin/parties", headers=admin_headers).json()}
    for name, hours in (("Contoso", 30), ("Fabrikam", 20)):
        preview = _run(client, admin_headers, f"parties/{parties[name]}", changes={"payment_terms_days": 45})
        assert preview["approximate_items"] == 0  # overlapping assignments, but every hour is linked: exact
        assert preview["hours_before"] == {"regular_minutes": hours * H, "overtime_minutes": 0,
                                           "holiday_minutes": 0, "time_off_minutes": 0}, name
        assert not any(n.startswith("Approximate") for n in preview["notes"])


def test_a_billable_override_wins_over_policy(client: TestClient, admin_headers: dict) -> None:
    sep_13 = date(2026, 9, 13)
    uid, h = make_worker(client, admin_headers, "jane@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    week = _put(client, h, _line(1, 8, a, week=sep_13), _line(2, 8, a, "holiday", week=sep_13),
                _line(3, 8, a, week=sep_13), week=sep_13).json()
    _submit_and_approve(client, admin_headers, h, week=sep_13)
    holiday, wednesday = week["days"][2]["entries"][0], week["days"][3]["entries"][0]
    path = f"parties/{_party_id(client, admin_headers, 'Contoso')}"
    assert _run(client, admin_headers, path, changes={"payment_terms_days": 45})["hours_before"] == {
        "regular_minutes": 16 * H, "overtime_minutes": 0, "holiday_minutes": 0, "time_off_minutes": 0}  # policy: holidays not billed

    for entry_id, value in ((holiday["id"], True), (wednesday["id"], False)):
        r = client.patch(f"/api/admin/time-entries/{entry_id}", headers=admin_headers, json={"billable_override": value})
        assert r.status_code == 200 and r.json()["billable_override"] is value
    assert _run(client, admin_headers, path, changes={"payment_terms_days": 45})["hours_before"] == {
        "regular_minutes": 8 * H, "overtime_minutes": 0, "holiday_minutes": 8 * H, "time_off_minutes": 0}

    audit = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
             if e["action"] == "time_entry_billable_set"]
    assert {(e["target_email"], e["changes"]["work_date"], e["changes"]["billable_override"]["to"]) for e in audit} == {
        ("jane@x.com", "2026-09-15", True), ("jane@x.com", "2026-09-16", False)}
    # Pay never changes: the approved submission keeps its hours and pay.
    after = client.get(WEEKLY, headers=h, params={"day": str(sep_13)}).json()
    assert (after["total_minutes"], after["total_pay_cents"]) == (week["total_minutes"], week["total_pay_cents"])


def _party_id(client: TestClient, admin: dict, name: str) -> int:
    return next(p["id"] for p in client.get("/api/admin/parties", headers=admin).json() if p["name"] == name)


# ---------------------------------------------------------------- hours without a client
def test_unassigned_hours_are_listed_from_the_cutoff_and_assigning_them_is_audited(client: TestClient,
                                                                                   admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    b = _assignment(client, admin_headers, uid, "Fabrikam")
    loner, lh = make_worker(client, admin_headers, "internal@x.com")  # no assignment: internal work is fine
    assert client.put("/api/company/settings", headers=admin_headers, json={
        "display_name": "Kalven", "assignment_cutoff_date": "2026-09-29"}).status_code == 200

    assert _put(client, h, _line(1, 8), _line(2, 8), _line(3, 6), _line(3, 2, a), _line(4, 8, type_="holiday"),
                _line(5, 0)).status_code == 200
    assert _put(client, lh, _line(2, 8)).status_code == 200
    _attach(client, h)
    client.post(f"/api/timesheets/{SUNDAY}/submit", headers=h)  # submitted hours may be assigned too

    rows = client.get(UNASSIGNED, headers=admin_headers).json()
    # Monday is before the cutoff; holidays and 0-hour lines aren't client work; the loner had no assignment.
    assert [(r["work_date"], r["minutes"], r["user_email"], r["submitted"]) for r in rows] == [
        ("2026-09-29", 8 * H, "u@x.com", True), ("2026-09-30", 6 * H, "u@x.com", True)]
    assert [c["client_name"] for c in rows[0]["choices"]] == ["Contoso", "Fabrikam"]

    r = client.patch(f"/api/admin/time-entries/{rows[0]['id']}", headers=admin_headers, json={"assignment_id": b})
    assert r.status_code == 200 and (r.json()["client_name"], r.json()["submission_id"] is not None) == ("Fabrikam", True)
    clash = client.patch(f"/api/admin/time-entries/{rows[1]['id']}", headers=admin_headers, json={"assignment_id": a})
    assert clash.status_code == 409  # Wednesday already has a Contoso work line
    assert [x["work_date"] for x in client.get(UNASSIGNED, headers=admin_headers).json()] == ["2026-09-30"]

    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "time_entry_assigned"]
    assert (entry["target_email"], entry["changes"]["assignment"]) == ("u@x.com", {"from": "Not assigned", "to": "Fabrikam"})
    # Pay is unchanged by the assignment.
    week = client.get(WEEKLY, headers=h, params={"day": str(SUNDAY)}).json()
    assert week["days"][2]["entries"][0]["client_name"] == "Fabrikam" and week["total_minutes"] == 32 * H

    # Only the person's own assignment, active that day.
    other, _ = make_user(client, admin_headers, "x@x.com")
    theirs = _assignment(client, admin_headers, other, "Litware")
    assert client.patch(f"/api/admin/time-entries/{rows[1]['id']}", headers=admin_headers,
                        json={"assignment_id": theirs}).status_code == 400
    assert client.patch(f"/api/admin/time-entries/{rows[1]['id']}", headers=admin_headers, json={}).status_code == 422


def test_internal_hours_never_appear_without_a_client(client: TestClient, admin_headers: dict) -> None:
    """Internal is stored explicitly: an employee's Internal line stays off the card, a line with no
    choice is listed, and an admin can mark a listed line internal (audited)."""
    uid, h = make_worker(client, admin_headers, "u@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso")
    assert client.put("/api/company/settings", headers=admin_headers, json={
        "display_name": "Kalven", "assignment_cutoff_date": "2026-09-27"}).status_code == 200
    week = _put(client, h, _line(1, 6, a), _line(1, 2, internal=True, note="Team training"), _line(2, 8)).json()
    assert week["days"][1]["entries"][1]["internal"] is True
    rows = client.get(UNASSIGNED, headers=admin_headers).json()
    assert [(r["work_date"], r["minutes"]) for r in rows] == [("2026-09-29", 8 * H)]  # only the not-assigned line

    r = client.patch(f"/api/admin/time-entries/{rows[0]['id']}", headers=admin_headers, json={"assignment_id": None})
    assert r.status_code == 200 and (r.json()["assignment_id"], r.json()["internal"]) == (None, True)
    assert client.get(UNASSIGNED, headers=admin_headers).json() == []
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "time_entry_assigned"]
    assert entry["changes"]["assignment"] == {"from": "Not assigned", "to": "Internal"}

    # Re-saving the week as the editor sends it keeps the line internal, and a client clears the flag.
    again = _put(client, h, _line(1, 6, a), _line(1, 2, internal=True, note="Team training"),
                 _line(2, 8, internal=True)).json()
    assert again["days"][2]["entries"][0]["id"] == rows[0]["id"] and again["days"][2]["entries"][0]["internal"] is True
    r = client.patch(f"/api/admin/time-entries/{rows[0]['id']}", headers=admin_headers, json={"assignment_id": a})
    assert (r.json()["assignment_id"], r.json()["internal"]) == (a, False)


def test_internal_hours_never_bill_to_a_client(client: TestClient, admin_headers: dict) -> None:
    sep_13 = date(2026, 9, 13)
    uid, h = make_worker(client, admin_headers, "jane@x.com")
    _assignment(client, admin_headers, uid, "Contoso")
    assert _put(client, h, _line(1, 8, internal=True, week=sep_13), _line(2, 8, week=sep_13), week=sep_13).status_code == 200
    _submit_and_approve(client, admin_headers, h, week=sep_13)
    preview = _run(client, admin_headers, f"parties/{_party_id(client, admin_headers, 'Contoso')}",
                   changes={"payment_terms_days": 45})
    # The not-assigned Tuesday counts for the only assignment (as before); the internal Monday never does.
    assert preview["hours_before"]["regular_minutes"] == 8 * H


def test_regular_users_cant_list_or_edit_entries(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    week = _put(client, h, _line(1, 8)).json()
    entry_id = week["days"][1]["entries"][0]["id"]
    assert client.get(UNASSIGNED, headers=h).status_code == 403
    assert client.patch(f"/api/admin/time-entries/{entry_id}", headers=h, json={"billable_override": True}).status_code == 403
    assert client.patch("/api/admin/time-entries/999999", headers=admin_headers,
                        json={"billable_override": True}).status_code == 404


def test_employees_see_their_own_assignments_without_rates(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    other, _ = make_user(client, admin_headers, "x@x.com")
    a = _assignment(client, admin_headers, uid, "Contoso", end="2026-12-31")
    _assignment(client, admin_headers, other, "Fabrikam")
    assert client.get("/api/me/assignments", headers=h).json() == [
        {"id": a, "client_name": "Contoso", "start_date": "2026-09-01", "end_date": "2026-12-31"}]
    assert client.get("/api/me/assignments", headers=admin_headers).status_code == 403


# ---------------------------------------------------------------- the migration (0020)
def test_the_migration_links_days_with_exactly_one_active_assignment(client: TestClient, admin_headers: dict) -> None:
    from alembic import command
    from sqlalchemy import text

    from app.db import admin_engine
    from app.migrations import _config

    cutoff = date.today().replace(day=1)  # what the migration sets
    before, after = cutoff - timedelta(days=1), cutoff
    start = (cutoff - timedelta(days=40)).isoformat()
    one, h1 = make_worker(client, admin_headers, "one@x.com")
    two, h2 = make_worker(client, admin_headers, "two@x.com")
    none, h3 = make_worker(client, admin_headers, "none@x.com")
    linked = _assignment(client, admin_headers, one, "Contoso", start=start)
    _assignment(client, admin_headers, two, "Fabrikam", start=start)
    _assignment(client, admin_headers, two, "Litware", start=start)
    weeks: dict[date, list[date]] = {}
    for day in (before, after):
        weeks.setdefault(day - timedelta(days=(day.weekday() + 1) % 7), []).append(day)
    for h in (h1, h2, h3):
        for week, days in weeks.items():  # both days may fall in one week: saved together
            lines = [_line((d - week).days, 8, week=week) for d in days]
            assert _put(client, h, *lines, week=week).status_code == 200

    with admin_engine() as engine:
        with engine.begin() as conn:
            command.downgrade(_config(conn), "0019")
        with engine.begin() as conn:
            command.upgrade(_config(conn), "head")
        with engine.connect() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(text("SELECT set_config('app.system', 'on', false)"))
            rows = conn.execute(text("SELECT u.email, e.work_date, e.assignment_id, e.billable_override "
                                     "FROM time_entries e JOIN users u ON u.id = e.user_id")).all()
            cutoffs = set(conn.execute(text("SELECT assignment_cutoff_date FROM companies")).scalars())
    got = {(email, str(d)[:10]): (aid, override) for email, d, aid, override in rows}
    assert got == {
        ("one@x.com", before.isoformat()): (None, None),     # before the cutoff: left alone
        ("one@x.com", after.isoformat()): (linked, None),    # exactly one active assignment: linked
        ("two@x.com", before.isoformat()): (None, None),
        ("two@x.com", after.isoformat()): (None, None),      # overlapping: left for an admin
        ("none@x.com", before.isoformat()): (None, None),
        ("none@x.com", after.isoformat()): (None, None),     # no assignment: internal
    }
    assert {str(c)[:10] for c in cutoffs} == {cutoff.isoformat()}
    assert [r["user_email"] for r in client.get(UNASSIGNED, headers=admin_headers).json()] == ["two@x.com"]
