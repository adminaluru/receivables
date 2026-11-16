"""The combined daily message per client contact (Phase 6 Step 5b, P6-18; the owner's decisions of
2026-11-12). Every test runs on Contoso from the client approval tests: Pat Lee (approver, To),
Riley Chen (escalation contact) and the admin on the internal BCC, with one approved week whose
approval request goes out today. The company's send time is 9:00; times are simulated by passing
`now` to the services.

Covered: two items for one contact go as one email at the send time; the client's own time zone
(and the company's when it has none), with day and week counted in it; one shared link per item
(also tests/test_client_approvals.py); no duplicate waiting items for one approval; the day and
week holds for every automatic sender, a person never held; the re-check before sending; Cancel,
then the next reminder still comes; weekdays only; admins told once about an item at risk; old
agent items dropped; two workers never send twice; the settings, the client page and another
company.
"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.conftest import ADMIN_EMAIL, capture_mail
from tests.test_client_approvals import CA, PUBLIC, _request, _setup, _token

ADMIN = "/api/admin"
PAT, RILEY = "pat@contoso.example", "riley@contoso.example"


# ------------------------------------------------------------------ helpers
def _db():
    from app.db import session_factory
    from app.models import Company
    from app.tenancy import scope_to_company
    db = session_factory()()
    scope_to_company(db, db.scalar(select(Company.id).order_by(Company.id)))
    return db


def _zone() -> ZoneInfo:
    from app.models import Company
    with _db() as db:
        return ZoneInfo(db.scalar(select(Company.time_zone).order_by(Company.id)))


def _at(day: date, hour: int, minute: int = 0, zone: ZoneInfo | None = None) -> datetime:
    return datetime.combine(day, time(hour, minute), zone or _zone())


def _today() -> date:
    return datetime.now(_zone()).date()


def _send(now: datetime) -> list[dict]:
    from app.services import daily_messages
    with capture_mail() as sent:
        daily_messages.send_due(now)
    return sent


def _queue_reminders(now: datetime) -> None:
    from app.services import approval_reminders
    with capture_mail():
        approval_reminders.send_due(now)


def _agent_item(party: int, contact_ids: list[int], created: datetime, subject: str = "Invoice INV-104 is overdue",
                body: str = "Hello Pat, invoice INV-104 is now overdue. Could you check on it? Thank you.") -> int:
    """An accepted agent email waiting for the daily send (what proposals.accept leaves behind)."""
    from app.models import WaitingMessage
    with _db() as db:
        item = WaitingMessage(party_id=party, source="agent", message_type="payment_reminder", to_contact_ids=contact_ids,
                              subject=subject, body=body, client_email_ids=[], created_at=created)
        db.add(item)
        db.commit()
        return item.id


def _item(item_id: int):
    from app.models import WaitingMessage
    with _db() as db:
        item = db.get(WaitingMessage, item_id)
        db.expunge(item)
        return item


def _waiting() -> list:
    from app.models import WaitingMessage
    with _db() as db:
        rows = db.scalars(select(WaitingMessage).where(WaitingMessage.status == "waiting").order_by(WaitingMessage.id)).all()
        for r in rows:
            db.expunge(r)
        return rows


def _chased(contact_id: int, party: int, at: datetime, n: int = 1) -> None:
    """n chasing emails a person sent the contact at `at` (counted, as the limits count them)."""
    from app.models import ContactMessage
    with _db() as db:
        for _ in range(n):
            db.add(ContactMessage(contact_id=contact_id, party_id=party, category="chasing", source="person", sent_at=at))
        db.commit()


def _counted(contact_id: int) -> list:
    from app.models import ContactMessage
    with _db() as db:
        return [(m.category, m.source) for m in db.scalars(select(ContactMessage).where(
            ContactMessage.contact_id == contact_id).order_by(ContactMessage.id))]


@pytest.fixture
def s(client: TestClient, admin_headers: dict, monkeypatch) -> dict:
    """Contoso with its approval request sent today (Pat's one chasing email today)."""
    s = _setup(client, admin_headers, monkeypatch)
    s["approval"], [s["request_mail"]] = _request(client, admin_headers, s)
    return s


# ------------------------------------------------------------------ one email per contact, at the send time
def _sender() -> str:
    from app.models import Company
    from app.services.company_settings import sender_for
    from app.db import session_factory
    with session_factory()() as db:
        return sender_for(db.scalars(select(Company)).first())


def test_two_items_for_one_contact_go_as_one_email_at_the_send_time(client: TestClient, admin_headers: dict, s) -> None:
    day = _today() + timedelta(days=2)
    _queue_reminders(_at(day, 8))                                  # the approval reminder comes due: waits
    _agent_item(s["party"], [s["pat"]["id"]], _at(day, 8, 10))    # an accepted agent email: waits too
    assert len(_waiting()) == 2
    assert _send(_at(day, 8, 59)) == []                            # not 9:00 yet
    [mail] = _send(_at(day, 9))
    assert mail["to"] == [PAT] and mail["cc"] == [] and mail["bcc"] == [ADMIN_EMAIL]
    assert mail["subject"].startswith("2 messages from ")
    body = mail["body"]
    assert "1. Reminder: please approve" in body and "2. Invoice INV-104 is overdue" in body
    assert body.endswith(f"\n\n{_sender()}")                         # the app signs it, not the drafts
    assert client.get(f"{PUBLIC}/{_token(mail)}").json()["state"] == "open"  # the link inside still works
    assert _waiting() == [] and _send(_at(day, 9, 1)) == []        # sent once
    # ONE chasing email counted for Pat that day, whatever was in it
    assert _counted(s["pat"]["id"]) == [("chasing", "person"), ("chasing", "agent")]
    got = client.get(f"{CA}/{s['approval']['id']}", headers=admin_headers).json()
    assert got["reminders_sent"] == 1
    # the approval's latest email is the combined one: a reply recorded on it lands there
    emails = client.get(f"{ADMIN}/parties/{s['party']}/emails", headers=admin_headers).json()
    assert emails[0]["message_type"] == "combined" and emails[0]["to"] == [PAT]


def test_one_item_reads_as_before_and_an_item_after_the_send_time_waits_for_tomorrow(s) -> None:
    day = _today() + timedelta(days=2)
    _agent_item(s["party"], [s["pat"]["id"]], _at(day, 10))        # after today's 9:00
    assert _send(_at(day, 11)) == []
    [mail] = _send(_at(day + timedelta(days=1), 9))
    assert (mail["subject"], mail["to"]) == ("Invoice INV-104 is overdue", [PAT])
    assert mail["body"].startswith("Hello Pat, invoice INV-104") and "Also sent to" not in mail["body"]
    assert mail["body"].endswith(f"\n\n{_sender()}")                 # signed with one item too


def test_a_client_in_another_time_zone_gets_it_at_its_own_9_and_its_own_day(client: TestClient, admin_headers: dict,
                                                                             s) -> None:
    party = client.get(f"{ADMIN}/parties", headers=admin_headers).json()
    contoso = next(p for p in party if p["id"] == s["party"])
    assert contoso["time_zone"] is None
    tokyo = ZoneInfo("Asia/Tokyo")
    r = client.put(f"{ADMIN}/parties/{s['party']}", headers=admin_headers, json={
        "name": "Contoso", "type": "client", "time_zone": "Asia/Tokyo"})
    assert r.status_code == 200 and r.json()["time_zone"] == "Asia/Tokyo"
    day = _today() + timedelta(days=3)
    # Made at 20:00 Tokyo time the day before: after Tokyo's 9:00 that day, so it waits for Tokyo's
    # next 9:00 (the company's own 9:00 comes in between and doesn't count).
    item_id = _agent_item(s["party"], [s["pat"]["id"]], _at(day - timedelta(days=1), 20, zone=tokyo))
    assert _send(_at(day, 8, 59, zone=tokyo)) == []
    # A person chased Pat at 23:00 Tokyo time the day before: the same day as the send in the
    # company's zone, but yesterday for Pat, so the item is not held.
    _chased(s["pat"]["id"], s["party"], _at(day - timedelta(days=1), 23, zone=tokyo))
    [mail] = _send(_at(day, 9, zone=tokyo))
    assert mail["to"] == [PAT] and _item(item_id).status == "sent"
    # The next chasing email to Pat that same Tokyo day waits for the next Tokyo morning.
    second = _agent_item(s["party"], [s["pat"]["id"]], _at(day, 8, zone=tokyo), subject="Second")
    assert _send(_at(day, 9, 5, zone=tokyo)) == []
    held = _item(second)
    assert "already sent a chasing email today" in held.reason and held.held_until == day + timedelta(days=1)
    [mail] = _send(_at(day + timedelta(days=1), 9, zone=tokyo))
    assert mail["subject"] == "Second"


def test_bad_time_zone_and_the_send_settings(client: TestClient, admin_headers: dict, s) -> None:
    r = client.put(f"{ADMIN}/parties/{s['party']}", headers=admin_headers, json={
        "name": "Contoso", "type": "client", "time_zone": "Mars/Olympus"})
    assert r.status_code == 400 and "not a time zone" in r.text
    got = client.get(f"{ADMIN}/reminder-times", headers=admin_headers).json()
    assert (got["client_send_hour"], got["client_weekdays_only"]) == (9, False)  # weekends allowed by default
    body = {k: got[k] for k in ("timesheet_reminder_days", "timesheet_reminder_hour", "admin_digest_days",
                                "admin_digest_hour")}
    r = client.put(f"{ADMIN}/reminder-times", headers=admin_headers,
                   json={**body, "client_send_hour": 10, "client_weekdays_only": True})
    assert r.status_code == 200 and (r.json()["client_send_hour"], r.json()["client_weekdays_only"]) == (10, True)
    audit = client.get(f"{ADMIN}/audit", headers=admin_headers).json()
    assert any(e["action"] == "reminder_times_set" and "client_send_hour" in str(e["changes"]) for e in audit)


# ------------------------------------------------------------------ the shared link, no duplicates
def test_no_duplicate_waiting_items_for_one_approval(s) -> None:
    from app.models import WaitingMessage
    from app.services import daily_messages
    day = _today() + timedelta(days=2)
    _queue_reminders(_at(day, 7))
    _queue_reminders(_at(day, 8))                                  # due again a minute later: the same item
    [item] = _waiting()
    assert item.dedupe_key == f"approval:{s['approval']['id']}"
    with _db() as db:
        assert daily_messages.queue_approval_reminder(db, s["party"], s["approval"]["id"]) is False
        db.add(WaitingMessage(party_id=s["party"], source="automatic", message_type="approval_request",
                              related_kind="client_approval", related_id=s["approval"]["id"],
                              dedupe_key=item.dedupe_key, to_contact_ids=[], client_email_ids=[]))
        with pytest.raises(IntegrityError):                       # the database refuses a second
            db.commit()


def test_the_shared_link_works_from_the_escalation_contacts_email(client: TestClient, admin_headers: dict, s) -> None:
    """Reminder 2 goes to Pat and to Riley (escalation): one link in both; Riley's approves."""
    today = _today()
    for days in (2, 4):
        _queue_reminders(_at(today + timedelta(days=days), 8))
        sent = _send(_at(today + timedelta(days=days), 9))
    pat, riley = sorted(sent, key=lambda m: m["to"])
    assert riley["to"] == [RILEY] and _token(pat) == _token(riley)
    r = client.post(f"{PUBLIC}/{_token(riley)}/approve", json={"name": "Pat Lee", "email": PAT})
    assert r.status_code == 200 and r.json()["state"] == "approved"
    assert client.get(f"{PUBLIC}/{_token(pat)}").json()["state"] != "open"  # used: the same link


# ------------------------------------------------------------------ the limits, for every automatic sender
def test_a_contact_chased_today_waits_until_tomorrow_and_a_full_week_until_monday(s) -> None:
    today = _today()
    day = today + timedelta(days=2)
    _chased(s["pat"]["id"], s["party"], _at(day, 8))               # a person chased Pat that morning
    _queue_reminders(_at(day, 8, 30))
    assert _send(_at(day, 9)) == []
    [item] = _waiting()
    assert "was already sent a chasing email today" in item.reason and item.held_until == day + timedelta(days=1)
    [mail] = _send(_at(day + timedelta(days=1), 9))
    assert mail["subject"].startswith("Reminder")

    # A week with 4 chasing emails already: the next one waits for Monday (limit weeks run Mon-Sun).
    week_day = day + timedelta(days=7)
    monday = week_day - timedelta(days=week_day.weekday())
    _chased(s["pat"]["id"], s["party"], _at(monday, 7), n=4)
    item_id = _agent_item(s["party"], [s["pat"]["id"]], _at(week_day, 6))
    assert _send(_at(week_day, 9)) == []
    held = _item(item_id)
    assert "already had 4 chasing emails this week" in held.reason and held.held_until == monday + timedelta(days=7)
    if week_day + timedelta(days=1) < monday + timedelta(days=7):
        assert _send(_at(week_day + timedelta(days=1), 9)) == []   # still held the next day
    [mail] = _send(_at(monday + timedelta(days=7), 9))
    assert mail["to"] == [PAT]


def test_a_person_is_never_held_and_a_held_cc_is_left_off_that_day(client: TestClient, admin_headers: dict, s) -> None:
    from tests.test_agent_proposals import _send_by_hand
    with capture_mail() as sent:  # Pat already had the request today: a person still sends at once
        _send_by_hand(client, admin_headers, s["party"], "po_request", [PAT])
    assert len(sent) == 1
    today = _today()
    _queue_reminders(_at(today + timedelta(days=2), 8))
    _send(_at(today + timedelta(days=2), 9))                       # reminder 1
    day = today + timedelta(days=4)
    _chased(s["boss"]["id"], s["party"], _at(day, 7))              # Riley (escalation) was chased today
    _queue_reminders(_at(day, 8))
    [mail] = _send(_at(day, 9))                                    # reminder 2: Pat only, Riley left off
    assert mail["to"] == [PAT] and "Also sent to" not in mail["body"]


# ------------------------------------------------------------------ re-checked before sending
def test_items_that_no_longer_apply_are_dropped_before_sending(client: TestClient, admin_headers: dict, s) -> None:
    day = _today() + timedelta(days=2)
    _queue_reminders(_at(day, 8))
    [reminder] = _waiting()
    r = client.post(f"{PUBLIC}/{_token(s['request_mail'])}/approve", json={"name": "Pat Lee", "email": PAT})
    assert r.status_code == 200                                    # Pat approved before 9:00
    gone = _agent_item(s["party"], [s["boss"]["id"]], _at(day, 8))
    assert client.put(f"{ADMIN}/contacts/{s['boss']['id']}", headers=admin_headers, json={
        "name": "Riley Chen", "email": RILEY, "active": False, "is_escalation": True}).status_code == 200
    assert _send(_at(day, 9)) == []
    assert (_item(reminder.id).status, _item(reminder.id).reason) == ("dropped", "The approval is confirmed now")
    assert (_item(gone).status, _item(gone).reason) == ("dropped", "None of its contacts is active any more")


def test_an_agent_item_older_than_7_days_is_dropped_and_its_proposal_says_why(s) -> None:
    day = _today() + timedelta(days=1)
    item_id = _agent_item(s["party"], [s["pat"]["id"]], _at(day, 8) - timedelta(days=8))
    with capture_mail():
        from app.services import daily_messages
        daily_messages.send_due(_at(day, 8))
    item = _item(item_id)
    assert item.status == "dropped" and "waited more than 7 days" in item.reason


# ------------------------------------------------------------------ the client page: list and Cancel
def test_the_waiting_list_and_cancel_then_the_next_reminder_still_comes(client: TestClient, admin_headers: dict, s,
                                                                         monkeypatch) -> None:
    from app.services import daily_messages
    today = _today()
    day = today + timedelta(days=2)
    _queue_reminders(_at(day, 8))
    [listed] = client.get(f"{ADMIN}/parties/{s['party']}/waiting-emails", headers=admin_headers).json()
    assert listed["description"].startswith("Approval reminder: ") and listed["recipients"] == ["Pat Lee"]
    assert listed["status"] == "waiting" and listed["sends_at"] is not None
    monkeypatch.setattr(daily_messages, "_now", lambda: _at(day, 8, 30))  # the admin cancels that morning
    r = client.post(f"{ADMIN}/waiting-emails/{listed['id']}/cancel", headers=admin_headers)
    assert r.status_code == 200 and (r.json()["status"], r.json()["closed_by_email"]) == ("cancelled", ADMIN_EMAIL)
    assert client.post(f"{ADMIN}/waiting-emails/{listed['id']}/cancel", headers=admin_headers).status_code == 409
    assert client.get(f"{ADMIN}/parties/{s['party']}/waiting-emails", headers=admin_headers).json() == []
    audit = client.get(f"{ADMIN}/audit", headers=admin_headers).json()
    assert any(e["action"] == "waiting_message_cancelled" for e in audit)
    assert _send(_at(day, 9)) == []
    _queue_reminders(_at(day + timedelta(days=1), 8))              # skipped: not due again for 2 days
    assert _waiting() == []
    _queue_reminders(_at(day + timedelta(days=2), 8))              # the next one comes due on schedule
    [mail] = _send(_at(day + timedelta(days=2), 9))
    assert mail["subject"].startswith("Reminder")
    got = client.get(f"{CA}/{s['approval']['id']}", headers=admin_headers).json()
    assert got["reminders_sent"] == 1                              # the cancelled one never counted


def test_another_company_never_sees_or_cancels_a_waiting_email(client: TestClient, admin_headers: dict, s) -> None:
    from tests.test_companies import OTHER_PASSWORD, make_company
    day = _today() + timedelta(days=2)
    _queue_reminders(_at(day, 8))
    [item] = _waiting()
    from tests.conftest import login
    make_company("fabrikam", "owner@fabrikam.example")
    other = login(client, "owner@fabrikam.example", OTHER_PASSWORD)
    assert client.get(f"{ADMIN}/parties/{s['party']}/waiting-emails", headers=other).status_code == 404
    assert client.post(f"{ADMIN}/waiting-emails/{item.id}/cancel", headers=other).status_code == 404
    assert _item(item.id).status == "waiting"


# ------------------------------------------------------------------ weekdays only
def test_weekends_are_allowed_by_default_and_weekdays_only_waits_for_monday(client: TestClient, admin_headers: dict,
                                                                            s) -> None:
    today = _today()
    saturday = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    first = _agent_item(s["party"], [s["pat"]["id"]], _at(saturday, 7))
    [mail] = _send(_at(saturday, 9))                               # default: Saturday is a send day
    assert mail["to"] == [PAT] and _item(first).status == "sent"
    got = client.get(f"{ADMIN}/reminder-times", headers=admin_headers).json()
    body = {k: got[k] for k in ("timesheet_reminder_days", "timesheet_reminder_hour", "admin_digest_days",
                                "admin_digest_hour")}
    assert client.put(f"{ADMIN}/reminder-times", headers=admin_headers,
                      json={**body, "client_weekdays_only": True}).status_code == 200
    next_saturday = saturday + timedelta(days=7)
    second = _agent_item(s["party"], [s["pat"]["id"]], _at(next_saturday, 7))
    assert _send(_at(next_saturday, 9)) == [] and _send(_at(next_saturday + timedelta(days=1), 9)) == []
    [mail] = _send(_at(next_saturday + timedelta(days=2), 9))      # Monday
    assert mail["to"] == [PAT] and _item(second).status == "sent"


# ------------------------------------------------------------------ admins told about revenue risk
def test_admins_are_told_once_about_an_item_waiting_more_than_3_days(s) -> None:
    day = _today() + timedelta(days=2)
    item_id = _agent_item(s["party"], [s["pat"]["id"]], _at(day, 9, 30) - timedelta(days=5))
    _chased(s["pat"]["id"], s["party"], _at(day, 8))               # held today, so it keeps waiting
    sent = _send(_at(day, 9))
    alerts = [m for m in sent if m["subject"].startswith("Client email waiting")]
    assert len(alerts) == 1 and alerts[0]["to"] == [ADMIN_EMAIL] and "It has waited 4 days" in alerts[0]["body"]
    assert not [m for m in _send(_at(day, 9, 5)) if m["subject"].startswith("Client email waiting")]  # once
    assert _item(item_id).alerted_at is not None


def test_admins_are_told_when_a_reminder_would_go_out_after_its_deadline(client: TestClient, admin_headers: dict,
                                                                        monkeypatch) -> None:
    s = _setup(client, admin_headers, monkeypatch, {"submission_window_days": 1})  # the week's window is long gone
    _request(client, admin_headers, s)
    day = _today() + timedelta(days=2)
    _queue_reminders(_at(day, 8))
    sent = _send(_at(day, 8, 1))                                   # before 9:00: only the alert goes
    [alert] = sent
    assert alert["subject"].startswith("Client email waiting: Approval reminder") and "after its deadline" in alert["body"]


# ------------------------------------------------------------------ two workers, restarts
def test_two_workers_never_send_an_item_twice(s) -> None:
    from app.services import daily_messages
    day = _today() + timedelta(days=2)
    item_id = _agent_item(s["party"], [s["pat"]["id"]], _at(day, 7))
    with _db() as db:  # worker 1 claims the item for the day; worker 2's claim gets nothing
        assert [i.id for i in daily_messages._claim(db, [item_id], day)] == [item_id]
        assert daily_messages._claim(db, [item_id], day) == []
    with _db() as db:  # put it back as unclaimed, then two runs at the same moment
        from app.models import WaitingMessage
        db.get(WaitingMessage, item_id).tried_on = None
        db.commit()
    assert len(_send(_at(day, 9))) == 1
    assert _send(_at(day, 9)) == [] and _send(_at(day, 9, 1)) == []  # after a restart too
    assert _item(item_id).status == "sent"


def test_accepting_a_proposal_for_a_contact_at_the_limit_is_queued_not_refused(client: TestClient,
                                                                              admin_headers: dict) -> None:
    from tests.test_agent_proposals import PROPOSALS, _propose_email, _send_by_hand
    from tests.test_agent_proposals import _setup as proposal_setup
    ps = proposal_setup(client, admin_headers)
    p = _propose_email(ps)                                         # Pat had nothing yet: proposed
    with capture_mail():
        _send_by_hand(client, admin_headers, ps["party"], "po_request", [PAT])  # then a person chased Pat
        r = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
    assert r.status_code == 200 and r.json()["status"] == "accepted" and r.json()["applied_at"] is None
    sends_at = datetime.fromisoformat(r.json()["sends_at"])
    assert sends_at > datetime.now(timezone.utc)                   # tomorrow's send at the earliest, or later today
