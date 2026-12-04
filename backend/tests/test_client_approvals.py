"""Client approvals (Phase 3 Step 5): a request to the default approval recipients with a one-click
link (5b: single use, expiring, that timesheet only); automatic reminders with escalation; manual
entry with evidence on every channel; confirmation only when the hours match, the approver can
approve and no blocked PO goes over its cap; confirmed hours are what POs count."""
import re
from datetime import datetime, time, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import ADMIN_EMAIL, capture_mail, make_worker
from tests.test_clients import _party
from tests.test_contacts_recipients import _contact
from tests.test_purchase_orders import H, WEEKS, _assign, _po, _work

CA = "/api/admin/client-approvals"
PUBLIC = "/api/public/approvals"
EML = b"From: pat@contoso.example\r\nTo: admin@example.com\r\nSubject: Re: hours\r\nDate: Mon, 5 Oct 2026\r\n\r\nApproved."


def _setup(client: TestClient, admin: dict, monkeypatch, party_policy: dict | None = None) -> dict:
    """A worker on Contoso with one approved week (Mon–Fri, 8 h a day), Contoso's approver and
    escalation contacts, approval requests To the approver, and the admin on the internal BCC."""
    monkeypatch.setenv("APP_BASE_URL", "https://app.example.com")
    uid, h = make_worker(client, admin, "u@x.com")
    party = _party(client, admin, "Contoso")["id"]
    if party_policy:
        assert client.post(f"/api/admin/policies/parties/{party}/versions", headers=admin, json={
            "effective_from": "2026-08-01", "reason": "MSA", "changes": party_policy}).status_code == 201
    a = _assign(client, admin, uid, party, rate=5000)
    pat = _contact(client, admin, party, "Pat Lee", "pat@contoso.example", can_approve=True)
    boss = _contact(client, admin, party, "Riley Chen", "riley@contoso.example", is_escalation=True)
    assert client.put(f"/api/admin/parties/{party}/recipients", headers=admin,
                      json={"defaults": {"approval_request": {"to": [pat["id"]]}}}).status_code == 200
    assert client.put("/api/admin/internal-bcc", headers=admin, json={"emails": [ADMIN_EMAIL]}).status_code == 200
    week = WEEKS[0]
    _work(client, admin, h, a, week, 8, 8, 8, 8, 8)
    return {"uid": uid, "h": h, "party": party, "a": a, "pat": pat, "boss": boss, "week": week,
            "range": {"assignment_id": a, "start_date": week.isoformat(), "end_date": (week + timedelta(days=6)).isoformat()}}


def _to_request(client: TestClient, admin: dict) -> list[dict]:
    """Weeks to request, as on Oct 14, 2026: the screen looks back 13 weeks from today, and the test
    weeks (Aug 23 - Sep 27) are fixed, so the real date would drop them out (it did on Nov 29)."""
    from app import clock
    with clock.using(clock.FakeClock(datetime(2026, 10, 14, 17, 0, tzinfo=timezone.utc))):
        return client.get(f"{CA}/to-request", headers=admin).json()


def _request(client: TestClient, admin: dict, s: dict, **extra) -> tuple[dict, list[dict]]:
    with capture_mail() as sent:
        r = client.post(CA, headers=admin, json={**s["range"], **extra})
    assert r.status_code == 201, r.text
    return r.json(), sent


def _token(mail: dict) -> str:
    return re.search(r"/approve/([A-Za-z0-9_-]+)", mail["body"]).group(1)


def _received(client: TestClient, admin: dict, approval: dict, contact: dict, regular: int, overtime: int = 0):
    return client.post(f"{CA}/{approval['id']}/received", headers=admin, json={
        "regular_minutes": regular, "overtime_minutes": overtime, "approver_contact_id": contact["id"]})


# ---------------------------------------------------------------- request and the one-click link
def test_a_request_goes_to_the_approvers_with_a_link_that_works_once(client: TestClient, admin_headers: dict,
                                                                      monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    assert [w["start_date"] for w in _to_request(client, admin_headers)] == [s["week"].isoformat()]
    approval, sent = _request(client, admin_headers, s)
    assert (approval["status"], approval["channel"], approval["internal_regular_minutes"]) == ("requested", "email", 40 * H)
    [mail] = sent
    assert (mail["to"], mail["cc"], mail["bcc"]) == (["pat@contoso.example"], [], [ADMIN_EMAIL])
    assert _to_request(client, admin_headers) == []
    token = _token(mail)

    page = client.get(f"{PUBLIC}/{token}").json()  # no sign-in
    assert (page["state"], page["person_name"], page["client_name"], page["regular_minutes"]) == ("open", "u Test", "Contoso", 40 * H)
    assert len(page["days"]) == 5
    r = client.post(f"{PUBLIC}/{token}/approve", json={"name": "Pat Lee", "email": "Pat@Contoso.example"})
    assert r.status_code == 200 and r.json()["state"] == "approved"
    got = client.get(f"{CA}/{approval['id']}", headers=admin_headers).json()
    assert (got["status"], got["approver_email"], got["problems"]) == ("confirmed", "pat@contoso.example", [])
    # single use
    assert client.post(f"{PUBLIC}/{token}/approve", json={"name": "Pat Lee", "email": "pat@contoso.example"}).status_code == 409
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "client_approval_confirmed"]
    assert "one-click link" in entry["actor_email"]
    # the email's actions are tracked: the link was clicked
    emails = client.get(f"/api/admin/parties/{s['party']}/emails", headers=admin_headers).json()
    assert [e["message_type"] for e in emails] == ["approval_request"]


def test_unknown_and_expired_links_are_refused(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    from app.db import admin_engine
    s = _setup(client, admin_headers, monkeypatch)
    _, [mail] = _request(client, admin_headers, s)
    token = _token(mail)
    assert client.get(f"{PUBLIC}/not-a-real-token").status_code == 404
    with admin_engine() as engine, engine.begin() as conn:
        conn.execute(text("UPDATE approval_links SET expires_at = :past"), {"past": datetime.now(timezone.utc) - timedelta(days=1)})
    assert client.get(f"{PUBLIC}/{token}").json()["state"] == "expired"
    assert client.post(f"{PUBLIC}/{token}/approve", json={"name": "Pat Lee", "email": "pat@contoso.example"}).status_code == 409


def test_an_approver_who_cant_approve_leaves_it_received(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    approval, [mail] = _request(client, admin_headers, s)
    client.post(f"{PUBLIC}/{_token(mail)}/approve", json={"name": "Someone Else", "email": "else@contoso.example"})
    got = client.get(f"{CA}/{approval['id']}", headers=admin_headers).json()
    assert got["status"] == "received" and "isn't a contact marked" in got["problems"][0]
    assert client.post(f"{CA}/{approval['id']}/confirm", headers=admin_headers).status_code == 400


def test_requesting_changes_through_the_link_disputes_it(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    approval, [mail] = _request(client, admin_headers, s)
    r = client.post(f"{PUBLIC}/{_token(mail)}/request-changes",
                    json={"name": "Pat Lee", "email": "pat@contoso.example", "note": "Friday was a holiday"})
    assert r.status_code == 200 and r.json()["state"] == "changes_requested"
    got = client.get(f"{CA}/{approval['id']}", headers=admin_headers).json()
    assert (got["status"], got["note"]) == ("disputed", "Friday was a holiday")


# ---------------------------------------------------------------- differences and overlaps
def test_hours_that_differ_cant_be_confirmed_until_fixed(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    approval, _ = _request(client, admin_headers, s)
    r = _received(client, admin_headers, approval, s["pat"], 38 * H)
    assert r.status_code == 200 and r.json()["status"] == "received"
    assert "The client approved 38h regular; 40h regular are approved internally" in r.json()["problems"][0]
    assert client.post(f"{CA}/{approval['id']}/confirm", headers=admin_headers).status_code == 400
    # a contact who can't approve is refused outright on manual entry
    assert _received(client, admin_headers, approval, s["boss"], 40 * H).status_code == 400

    # another request over the same days is refused until this one is withdrawn
    with capture_mail():
        assert client.post(CA, headers=admin_headers, json=s["range"]).status_code == 409
    assert client.post(f"{CA}/{approval['id']}/withdraw", headers=admin_headers,
                       json={"note": "Timesheet being fixed"}).status_code == 200
    again, _ = _request(client, admin_headers, s)
    assert _received(client, admin_headers, again, s["pat"], 40 * H).json()["problems"] == []
    r = client.post(f"{CA}/{again['id']}/confirm", headers=admin_headers)
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    actions = {e["action"] for e in client.get("/api/admin/audit", headers=admin_headers).json()}
    assert {"client_approval_withdrawn", "client_approval_confirmed"} <= actions


def test_hours_approved_after_the_request_make_it_outdated(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    approval, _ = _request(client, admin_headers, s)
    _work(client, admin_headers, s["h"], s["a"], s["week"], 0, 0, 0, 0, 0, 4)  # Saturday, approved later
    got = _received(client, admin_headers, approval, s["pat"], 40 * H).json()
    assert any("changed since the request" in p for p in got["problems"])


# ---------------------------------------------------------------- POs count confirmed hours; block
def test_po_usage_counts_confirmed_hours_and_block_refuses_confirmation(client: TestClient, admin_headers: dict,
                                                                         monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch, {"overrun_behavior": "block"})
    po = _po(client, admin_headers, s["party"], [s["a"]], cap_minutes=30 * H).json()
    assert po["used_minutes"] == 0  # approved for pay, not yet confirmed by the client
    approval, _ = _request(client, admin_headers, s)
    _received(client, admin_headers, approval, s["pat"], 40 * H)
    r = client.post(f"{CA}/{approval['id']}/confirm", headers=admin_headers)
    assert r.status_code == 400 and "amend the PO first" in r.json()["detail"]
    assert client.post(f"/api/admin/purchase-orders/{po['id']}/amendments", headers=admin_headers, json={
        "cap_minutes": 40 * H, "end_date": "2026-12-31", "reason": "Amendment 1"}).status_code == 201
    assert client.post(f"{CA}/{approval['id']}/confirm", headers=admin_headers).status_code == 200
    got = client.get(f"/api/admin/purchase-orders/{po['id']}", headers=admin_headers).json()
    assert (got["used_minutes"], got["over_minutes"]) == (40 * H, 0)


# ---------------------------------------------------------------- reminders
def test_reminder_1_goes_to_only_and_reminder_2_adds_the_escalation_contact(client: TestClient, admin_headers: dict,
                                                                              monkeypatch) -> None:
    """Since P6-18 a due reminder waits for the client's daily send (9:00, company zone here) and
    every contact gets their own email: the escalation contact is no longer a CC but gets the same
    reminder, with the same one link, and each email says who else it went to."""
    from app.services import approval_reminders, daily_messages
    s = _setup(client, admin_headers, monkeypatch)
    approval, [request_mail] = _request(client, admin_headers, s)
    zone = _zone()
    today = datetime.now(zone).date()

    def run(days: int) -> list[dict]:
        day = today + timedelta(days=days)
        with capture_mail() as sent:
            approval_reminders.send_due(datetime.combine(day, time(8), zone))   # comes due: waits
            assert daily_messages.send_due(datetime.combine(day, time(8, 30), zone)) == 0  # not 9:00 yet
            daily_messages.send_due(datetime.combine(day, time(9), zone))
        return sent

    assert run(1) == []                                   # not due yet (every 2 days)
    [first] = run(2)
    assert (first["to"], first["cc"], first["bcc"]) == (["pat@contoso.example"], [], [ADMIN_EMAIL])
    assert first["subject"].startswith("Reminder") and "Also sent to" not in first["body"]
    assert client.get(f"{PUBLIC}/{_token(request_mail)}").json()["state"] == "expired"  # the new link replaces it
    assert client.get(f"{PUBLIC}/{_token(first)}").json()["state"] == "open"
    assert run(3) == []                                   # one day since the last
    second = sorted(run(4), key=lambda m: m["to"])
    assert [(m["to"], m["cc"]) for m in second] == [(["pat@contoso.example"], []), (["riley@contoso.example"], [])]
    assert "Also sent to: Riley Chen (escalation)" in second[0]["body"] and "Also sent to: Pat Lee" in second[1]["body"]
    assert second[0]["bcc"] == [ADMIN_EMAIL] and second[1]["bcc"] == []  # the company's copy once
    assert _token(second[0]) == _token(second[1])         # ONE link, shared by both contacts
    assert client.get(f"{PUBLIC}/{_token(second[1])}").json()["state"] == "open"
    assert len(run(6)) == 2                               # the third and last
    assert run(8) == []
    got = client.get(f"{CA}/{approval['id']}", headers=admin_headers).json()
    assert (got["status"], got["reminders_sent"]) == ("reminded", 3)


def _zone():
    from zoneinfo import ZoneInfo
    from app.db import session_factory
    from app.models import Company
    with session_factory()() as db:
        return ZoneInfo(db.query(Company).first().time_zone)


# ---------------------------------------------------------------- portal, evidence, policy off
def test_portal_requests_send_no_email_and_evidence_is_a_document_or_a_saved_email(client: TestClient,
                                                                                    admin_headers: dict,
                                                                                    monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch, {"approval_channel": "portal"})
    approval, sent = _request(client, admin_headers, s)
    assert approval["channel"] == "portal" and sent == []
    url = f"{CA}/{approval['id']}/evidence"
    assert client.post(url, headers=admin_headers, files={"file": ("x.bin", b"MZ\x90\x00", "application/octet-stream")}).status_code == 415
    r = client.post(url, headers=admin_headers, files={"file": ("reply.eml", EML, "message/rfc822")})
    assert r.status_code == 201, r.text
    [evidence] = r.json()["evidence"]
    got = client.get(f"{url}/{evidence['id']}", headers=admin_headers)
    assert got.content == EML and got.headers["content-disposition"].startswith("attachment")


def test_without_client_approval_nothing_is_requested_and_internal_hours_bill(client: TestClient, admin_headers: dict,
                                                                              monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch, {"require_client_approval": False})
    assert _to_request(client, admin_headers) == []
    with capture_mail():
        assert client.post(CA, headers=admin_headers, json=s["range"]).status_code == 400
    po = _po(client, admin_headers, s["party"], [s["a"]]).json()
    assert po["used_minutes"] == 40 * H


def test_employees_cant_reach_client_approvals(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch)
    assert client.get(CA, headers=s["h"]).status_code == 403
    assert client.post(CA, headers=s["h"], json=s["range"]).status_code == 403
