"""Invoices lost to missed deadlines (Phase 3 Step 9): an invoice still not submitted when its
client's submission window closes gets expired_at (the start of the day after the deadline, in the
company's time zone) the first time the expiry is seen, with one timeline event and one audit
entry; it is kept once the invoice is voided. Invoices voided by a correction never get it. The
mail worker records expiries nobody has looked at. Who is on a period to build and on an invoice
comes from each piece's assignment."""
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import make_worker
from tests.test_invoices import INV, SEPT, _build, _setup
from tests.test_purchase_orders import _assign, _audit, _work


def _company_zone(invoice_id: int) -> ZoneInfo:
    from app import db
    with db.admin_engine() as engine, engine.connect() as conn:
        return ZoneInfo(conn.execute(text(
            "SELECT c.time_zone FROM companies c JOIN invoices i ON i.company_id = c.id WHERE i.id = :id"),
            {"id": invoice_id}).scalar_one())


def _listed(client: TestClient, admin: dict, invoice_id: int) -> dict:
    return {i["id"]: i for i in client.get(INV, headers=admin).json()}[invoice_id]


def _events(client: TestClient, admin: dict, invoice_id: int) -> list[str]:
    return [e["text"] for e in client.get(f"{INV}/{invoice_id}", headers=admin).json()["events"]]


def test_an_expired_invoice_is_recorded_once_and_stays_counted_after_a_void(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, submission_window_days=5, missed_window_effect="void")
    [inv] = _build(client, admin_headers, s["party"]).json()   # window closed on 2026-10-05

    got = _listed(client, admin_headers, inv["id"])
    assert got["display_status"] == "expired" and got["expired_at"]
    at = datetime.fromisoformat(got["expired_at"]).astimezone(_company_zone(inv["id"]))
    assert (at.date().isoformat(), at.hour, at.minute) == ("2026-10-06", 0, 0)
    assert got["expired_on"] == "2026-10-06"                   # the company's day, for "this year"
    _listed(client, admin_headers, inv["id"])                  # seen again: nothing new
    assert _events(client, admin_headers, inv["id"]).count(
        "Expired: the client's submission window closed on 2026-10-05") == 1
    assert len(_audit(client, admin_headers, "invoice_expired")) == 1

    r = client.post(f"{INV}/{inv['id']}/void", headers=admin_headers, json={"reason": "Window missed"})
    assert r.status_code == 200, r.text
    got = _listed(client, admin_headers, inv["id"])
    assert got["display_status"] == "void" and datetime.fromisoformat(got["expired_at"]) == at


def test_an_expired_invoice_voided_before_anyone_looked_is_still_counted(client: TestClient, admin_headers: dict) -> None:
    from app import db
    s = _setup(client, admin_headers, submission_window_days=5, missed_window_effect="void")
    [inv] = _build(client, admin_headers, s["party"]).json()
    with db.admin_engine() as engine, engine.begin() as conn:  # as if nobody had opened it since
        conn.execute(text("UPDATE invoices SET expired_at = NULL WHERE id = :id"), {"id": inv["id"]})
    assert client.post(f"{INV}/{inv['id']}/void", headers=admin_headers, json={"reason": "Late"}).status_code == 200
    assert _listed(client, admin_headers, inv["id"])["expired_at"] is not None


def test_invoices_voided_by_a_correction_are_not_lost_to_deadlines(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)                          # no submission window
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert client.post(f"{INV}/{inv['id']}/void", headers=admin_headers, json={"reason": "Wrong rate"}).status_code == 200
    assert _listed(client, admin_headers, inv["id"])["expired_at"] is None
    assert _audit(client, admin_headers, "invoice_expired") == []


def test_an_invoice_whose_window_is_still_open_has_not_expired(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, submission_window_days=366, missed_window_effect="void")
    [inv] = _build(client, admin_headers, s["party"]).json()
    got = _listed(client, admin_headers, inv["id"])
    assert got["display_status"] != "expired" and got["expired_at"] is None


def test_the_worker_records_expiries_nobody_has_looked_at(client: TestClient, admin_headers: dict) -> None:
    from app import db
    from app.services import invoices
    s = _setup(client, admin_headers, submission_window_days=5, missed_window_effect="void")
    [inv] = _build(client, admin_headers, s["party"]).json()
    with db.admin_engine() as engine, engine.begin() as conn:
        conn.execute(text("UPDATE invoices SET expired_at = NULL WHERE id = :id"), {"id": inv["id"]})
    assert invoices.record_expiries() == 1
    assert invoices.record_expiries() == 0
    with db.admin_engine() as engine, engine.connect() as conn:
        assert conn.execute(text("SELECT expired_at FROM invoices WHERE id = :id"), {"id": inv["id"]}).scalar() is not None


def test_people_on_a_period_to_build_and_on_its_invoice(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    uid2, h2 = make_worker(client, admin_headers, "sam@x.com")
    b = _assign(client, admin_headers, uid2, s["party"], rate=6000)
    _work(client, admin_headers, h2, b, SEPT[0], 4)
    names = sorted({a["user_name"] for a in client.get("/api/admin/assignments", headers=admin_headers).json()})
    assert len(names) == 2

    [period] = client.get(f"{INV}/to-build", headers=admin_headers).json()
    assert period["people"] == names
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert _listed(client, admin_headers, inv["id"])["people"] == names
