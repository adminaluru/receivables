"""Bill rates and engagement type (Phase 3 Step 2): dated rates never edited in place, same-date
corrections, the spread shown to admins only (never stored, unavailable for C2C), engagement type
required on new and edited assignments (older ones read "not set"), and pay unchanged (D-18)."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.tenancy import scope_to_company
from tests.conftest import approve_rates, make_user, make_worker
from tests.test_clients import _party
from tests.test_timesheet_export import _export, _open, _rows

ASSIGNMENTS = "/api/admin/assignments"
KALVEN = 1  # the default company: the test admin's


def _assignment(client: TestClient, admin: dict, uid: int, party_id: int, engagement: str = "w2",
                pay_to: int | None = None, start: str = "2026-09-01") -> dict:
    r = client.post(ASSIGNMENTS, headers=admin, json={"user_id": uid, "party_id": party_id, "start_date": start,
                                                      "engagement_type": engagement, "pay_to_party_id": pay_to})
    assert r.status_code == 201, r.text
    return r.json()


def _rate(client: TestClient, admin: dict, assignment_id: int, cents: int, on: str, reason: str = "Contract"):
    return client.post(f"{ASSIGNMENTS}/{assignment_id}/bill-rates", headers=admin,
                       json={"rate_cents": cents, "effective_from": on, "reason": reason})


def _listed(client: TestClient, admin: dict, assignment_id: int) -> dict:
    return next(a for a in client.get(ASSIGNMENTS, headers=admin).json() if a["id"] == assignment_id)


@pytest.fixture()
def jane(client: TestClient, admin_headers: dict) -> dict:
    """Jane (pay $20/h, OT $30/h) on Contoso as W2 since Sep 1."""
    uid, h = make_worker(client, admin_headers, "jane@x.com", hourly=2000, overtime=3000)
    party = _party(client, admin_headers, "Contoso")
    return {"uid": uid, "h": h, "party": party, "a": _assignment(client, admin_headers, uid, party["id"])}


# ---------------------------------------------------------------- the rate history
def test_the_rate_on_a_day_is_the_latest_dated_on_or_before_it(client: TestClient, admin_headers: dict,
                                                               jane: dict) -> None:
    from app.db import session_factory
    from app.repositories.parties import AssignmentRepository
    from app.services.billing_rates import rate_on
    a = jane["a"]["id"]
    assert _rate(client, admin_headers, a, 6000, "2026-09-01").status_code == 201
    assert _rate(client, admin_headers, a, 7000, "2026-10-01", "Annual review").status_code == 201
    future = _rate(client, admin_headers, a, 9000, "2099-01-01", "Next contract").json()
    assert [(r["rate_cents"], r["in_force"]) for r in future] == [(9000, False), (7000, True), (6000, False)]
    assert _listed(client, admin_headers, a)["bill_rate_cents"] == 7000

    with session_factory()() as db:
        scope_to_company(db, KALVEN)
        rows = AssignmentRepository(db).bill_rates([a])[a]
        found = [rate_on(rows, date(2026, m, d)) for m, d in ((8, 31), (9, 1), (9, 30), (10, 1))]
        assert [r.rate_cents if r else None for r in found] == [None, 6000, 6000, 7000]


def test_a_same_date_correction_replaces_it_and_both_stay_in_history(client: TestClient, admin_headers: dict,
                                                                     jane: dict) -> None:
    a = jane["a"]["id"]
    first = _rate(client, admin_headers, a, 7505, "2026-09-01").json()[0]
    history = _rate(client, admin_headers, a, 7550, "2026-09-01", "Typo fix").json()
    assert [(r["rate_cents"], r["replaces"], r["in_force"]) for r in history] == [
        (7550, first["id"], True), (7505, None, False)]
    assert client.get(f"{ASSIGNMENTS}/{a}/bill-rates", headers=admin_headers).json() == history
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "bill_rate_added" and e["changes"]["rate_cents"] == 7550]
    assert (entry["target_role"], entry["changes"]["replaces_rate_cents"], entry["changes"]["reason"]) == (
        "policy", 7505, "Typo fix")
    assert entry["target_email"].startswith("Bill rate: ") and entry["target_email"].endswith(" at Contoso")


def test_rates_are_never_edited_or_deleted(client: TestClient, admin_headers: dict, jane: dict) -> None:
    from app.db import admin_engine
    a = jane["a"]["id"]
    _rate(client, admin_headers, a, 6000, "2026-09-01")
    for sql in ("UPDATE assignment_bill_rates SET rate_cents = 1", "DELETE FROM assignment_bill_rates"):
        with admin_engine() as engine, pytest.raises(Exception, match="append-only"):
            with engine.begin() as conn:
                if conn.dialect.name == "postgresql":
                    conn.execute(text("SELECT set_config('app.system', 'on', true)"))
                conn.execute(text(sql))
    assert [r["rate_cents"] for r in client.get(f"{ASSIGNMENTS}/{a}/bill-rates", headers=admin_headers).json()] == [6000]


def test_bad_rates_and_other_people_are_refused(client: TestClient, admin_headers: dict, jane: dict) -> None:
    a = jane["a"]["id"]
    assert _rate(client, admin_headers, a, 0, "2026-09-01").status_code == 422
    assert _rate(client, admin_headers, a, 5000, "2026-09-01", reason="").status_code == 422
    assert _rate(client, admin_headers, a, 5000, "2026-09-01", reason="   ").status_code == 400
    assert _rate(client, admin_headers, 999999, 5000, "2026-09-01").status_code == 404
    assert _rate(client, jane["h"], a, 5000, "2026-09-01").status_code == 403
    assert client.get(f"{ASSIGNMENTS}/{a}/bill-rates", headers=jane["h"]).status_code == 403


def test_an_assignment_with_rates_keeps_its_person_and_client(client: TestClient, admin_headers: dict,
                                                              jane: dict) -> None:
    a = jane["a"]
    _rate(client, admin_headers, a["id"], 6000, "2026-09-01")
    other = _party(client, admin_headers, "Fabrikam")
    moved = client.put(f"{ASSIGNMENTS}/{a['id']}", headers=admin_headers, json={
        "user_id": jane["uid"], "party_id": other["id"], "start_date": "2026-09-01", "engagement_type": "w2"})
    assert moved.status_code == 409
    ended = client.put(f"{ASSIGNMENTS}/{a['id']}", headers=admin_headers, json={
        "user_id": jane["uid"], "party_id": jane["party"]["id"], "start_date": "2026-09-01", "end_date": "2026-12-31",
        "engagement_type": "1099"})
    assert ended.status_code == 200 and ended.json()["engagement_type"] == "1099"


# ---------------------------------------------------------------- the spread
def test_the_spread_is_bill_minus_pay_and_never_stored(client: TestClient, admin_headers: dict, jane: dict) -> None:
    a = jane["a"]["id"]
    assert (_listed(client, admin_headers, a)["spread_cents"], _listed(client, admin_headers, a)["spread_status"]) == \
        (None, "no_bill_rate")
    _rate(client, admin_headers, a, 7500, "2026-09-01")
    assert (_listed(client, admin_headers, a)["spread_cents"], _listed(client, admin_headers, a)["spread_status"]) == \
        (5500, "ok")  # $75 − $20, before employer costs
    approve_rates(client, admin_headers, jane["uid"], jane["h"], hourly=2500, overtime=3750)
    assert _listed(client, admin_headers, a)["spread_cents"] == 5000  # follows the approved pay rate: not stored

    newbie, _ = make_user(client, admin_headers, "new@x.com")  # no approved pay rate yet
    b = _assignment(client, admin_headers, newbie, jane["party"]["id"])["id"]
    _rate(client, admin_headers, b, 7500, "2026-09-01")
    assert (_listed(client, admin_headers, b)["spread_cents"], _listed(client, admin_headers, b)["spread_status"]) == \
        (None, "no_pay_rate")


def test_c2c_shows_no_spread_because_the_sub_vendor_rate_isnt_recorded(client: TestClient, admin_headers: dict,
                                                                       jane: dict) -> None:
    ridge = _party(client, admin_headers, "Ridge Staffing", "sub_vendor")
    c2c = _assignment(client, admin_headers, jane["uid"], jane["party"]["id"], "c2c", pay_to=ridge["id"])
    _rate(client, admin_headers, c2c["id"], 9000, "2026-09-01")
    listed = _listed(client, admin_headers, c2c["id"])
    assert (listed["bill_rate_cents"], listed["spread_cents"], listed["spread_status"]) == (9000, None, "c2c")
    assert (listed["pay_to_party_id"], listed["pay_to_party_name"]) == (ridge["id"], "Ridge Staffing")


# ---------------------------------------------------------------- engagement type
def test_engagement_type_is_required_and_c2c_needs_a_sub_vendor(client: TestClient, admin_headers: dict,
                                                                jane: dict) -> None:
    party, uid = jane["party"]["id"], jane["uid"]
    body = {"user_id": uid, "party_id": party, "start_date": "2026-09-01"}
    assert client.post(ASSIGNMENTS, headers=admin_headers, json=body).status_code == 422  # required
    assert client.post(ASSIGNMENTS, headers=admin_headers, json={**body, "engagement_type": "w4"}).status_code == 422
    r = client.post(ASSIGNMENTS, headers=admin_headers, json={**body, "engagement_type": "c2c"})
    assert r.status_code == 400 and "sub-vendor" in r.json()["detail"]
    client_party = _party(client, admin_headers, "Fabrikam")
    r = client.post(ASSIGNMENTS, headers=admin_headers, json={**body, "engagement_type": "c2c",
                                                              "pay_to_party_id": client_party["id"]})
    assert r.status_code == 400 and "isn't a sub-vendor" in r.json()["detail"]
    ridge = _party(client, admin_headers, "Ridge Staffing", "sub_vendor")
    r = client.post(ASSIGNMENTS, headers=admin_headers, json={**body, "engagement_type": "w2", "pay_to_party_id": ridge["id"]})
    assert r.status_code == 400 and "Only a C2C" in r.json()["detail"]
    assert _assignment(client, admin_headers, uid, party, "1099")["engagement_type"] == "1099"


def test_older_assignments_read_not_set_until_edited(client: TestClient, admin_headers: dict, jane: dict) -> None:
    from app.db import session_factory
    from app.models import Assignment
    a = jane["a"]["id"]
    with session_factory()() as db:  # as left by migration 0022 for assignments made before it
        scope_to_company(db, KALVEN)
        row = db.get(Assignment, a)
        row.engagement_type = None
        db.commit()
    assert _listed(client, admin_headers, a)["engagement_type"] is None
    edit = {"user_id": jane["uid"], "party_id": jane["party"]["id"], "start_date": "2026-09-01"}
    assert client.put(f"{ASSIGNMENTS}/{a}", headers=admin_headers, json=edit).status_code == 422  # must pick one now
    assert client.put(f"{ASSIGNMENTS}/{a}", headers=admin_headers,
                      json={**edit, "engagement_type": "w2"}).json()["engagement_type"] == "w2"


def test_the_timesheet_zip_lists_engagement_but_never_rates(client: TestClient, admin_headers: dict, jane: dict) -> None:
    ridge = _party(client, admin_headers, "Ridge Staffing", "sub_vendor")
    c2c = _assignment(client, admin_headers, jane["uid"], _party(client, admin_headers, "Fabrikam")["id"], "c2c",
                      pay_to=ridge["id"])
    _rate(client, admin_headers, jane["a"]["id"], 987_653, "2026-09-01")
    _rate(client, admin_headers, c2c["id"], 876_541, "2026-09-01")
    zf = _open(_export(client, admin_headers, jane["uid"], "2026-09-27", "2026-10-03"))
    assert [(r["Client"], r["Engagement type"], r["Pay-to party"], r["End"]) for r in _rows(zf, "assignments.csv")] == [
        ("Contoso", "W2", "", "Ongoing"), ("Fabrikam", "C2C", "Ridge Staffing", "Ongoing")]
    everything = b"".join(zf.read(n) for n in zf.namelist())
    assert not any(v in everything for v in (b"9876.53", b"987653", b"8765.41", b"876541"))


# ---------------------------------------------------------------- consultants never see rates
def test_employees_never_see_bill_rates_or_the_spread(client: TestClient, admin_headers: dict, jane: dict) -> None:
    from tests.test_time_entries import _line, _put
    a = jane["a"]["id"]
    _rate(client, admin_headers, a, 987_653, "2026-09-01")
    _put(client, jane["h"], _line(1, 8, a))
    h = jane["h"]
    for path in ("/api/me/assignments", "/api/timesheets/weekly?day=2026-09-28", "/api/timesheets/history",
                 "/api/feed", "/api/overview/monthly", "/api/auth/me", "/api/profile", "/api/timesheets/rates"):
        r = client.get(path, headers=h)
        assert r.status_code == 200, path
        body = r.text
        assert "987653" not in body and "9876.53" not in body and "bill_rate" not in body and "spread" not in body, path
    assert client.get(ASSIGNMENTS, headers=h).status_code == 403


# ---------------------------------------------------------------- the worked example (D-18: pay unchanged)
def test_a_50_hour_week_at_40_dollars_bills_2200_and_1600_without_billable_overtime(client: TestClient,
                                                                                    admin_headers: dict) -> None:
    from app.db import session_factory
    from app.policy.engine import Entry, billable_lines, split_hours, totals
    from app.policy.resolve import resolve_policy
    from app.repositories.parties import AssignmentRepository
    from app.services.billing_rates import rate_on
    uid, _ = make_worker(client, admin_headers, "sam@x.com")
    party = _party(client, admin_headers, "Contoso")
    a = _assignment(client, admin_headers, uid, party["id"])["id"]
    _rate(client, admin_headers, a, 4000, "2026-09-01")
    week = [Entry(date(2026, 9, 14 + d), 600) for d in range(5)]  # Mon–Fri, 10 h a day

    with session_factory()() as db:
        scope_to_company(db, KALVEN)
        rate = rate_on(AssignmentRepository(db).bill_rates([a])[a], date(2026, 9, 14)).rate_cents
        policy = resolve_policy(db, assignment_id=a, as_of=date(2026, 9, 14))
        lines = billable_lines(totals(split_hours(week, policy)), rate, policy)
        assert [(line.kind, line.minutes, line.rate_cents_per_hour, line.amount_cents) for line in lines] == [
            ("regular", 2400, Decimal(4000), 160_000), ("overtime", 600, Decimal("6000.0"), 60_000)]
        assert sum(line.amount_cents for line in lines) == 220_000

    r = client.post(f"/api/admin/policies/parties/{party['id']}/versions", headers=admin_headers, json={
        "effective_from": "2026-09-01", "reason": "MSA", "changes": {"overtime_billable": False}, "reset": []})
    assert r.status_code == 201, r.text
    with session_factory()() as db:
        scope_to_company(db, KALVEN)
        policy = resolve_policy(db, assignment_id=a, as_of=date(2026, 9, 14))
        assert sum(line.amount_cents for line in billable_lines(totals(split_hours(week, policy)), rate, policy)) == 160_000
