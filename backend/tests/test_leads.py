"""Landing-page leads (Book a demo, Ask us anything): validation, spam brakes, the email to the
platform contact (reply goes to the visitor), and that leads belong to no company."""
import pytest
from fastapi.testclient import TestClient

from app import mailer

SUBMIT = "/api/leads"
DEMO = {"kind": "demo", "name": "Grace Hopper", "email": "Grace@Example.com", "company": "Cobol Staffing",
        "consultants_placed": 42}
QUESTION = {"kind": "question", "email": "ada@example.com", "question": "Do you support vendor chains?"}


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """SMTP and a platform contact configured; outgoing mail captured instead of sent."""
    from app import config
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "web@example.com")
    monkeypatch.setenv("PLATFORM_CONTACT_EMAIL", "hello@product.example")
    config.get_settings.cache_clear()
    outbox: list[dict] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body, reply_to=None, from_name=None: outbox.append(
        {"to": to, "subject": subject, "body": body, "reply_to": reply_to}))
    yield outbox
    config.get_settings.cache_clear()


def _leads() -> list:
    """Read as the ADMIN login: the app's own login may only insert leads."""
    from sqlalchemy.orm import Session

    from app.db import admin_engine
    from app.models import Lead
    with admin_engine() as engine, Session(engine) as db:
        return list(db.query(Lead).order_by(Lead.id))


def _rate_rows() -> list[tuple[str, object]]:
    from sqlalchemy import text

    from app.db import admin_engine
    with admin_engine() as engine, engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text("SELECT ip_hash, created_at FROM lead_rate_limits ORDER BY id"))]


def test_demo_request_is_saved_and_emailed_with_reply_to_the_visitor(client: TestClient, sent: list[dict]) -> None:
    r = client.post(SUBMIT, json=DEMO)
    assert r.status_code == 201 and r.json() == {"ok": True}
    [lead] = _leads()
    assert (lead.kind, lead.name, lead.email, lead.company, lead.consultants_placed) == (
        "demo", "Grace Hopper", "grace@example.com", "Cobol Staffing", 42)
    assert not hasattr(lead, "company_id")  # platform-level: belongs to no company
    [mail] = sent
    assert mail["to"] == ["hello@product.example"] and mail["reply_to"] == "grace@example.com"
    assert "Demo request: Grace Hopper, Cobol Staffing" in mail["subject"]
    assert "Consultants placed: 42" in mail["body"]


def test_question_is_saved_and_emailed(client: TestClient, sent: list[dict]) -> None:
    assert client.post(SUBMIT, json=QUESTION).status_code == 201
    [mail] = sent
    assert "Question: ada@example.com" in mail["subject"]
    assert "Do you support vendor chains?" in mail["body"] and mail["reply_to"] == "ada@example.com"


@pytest.mark.parametrize("body", [
    {**DEMO, "name": ""},                       # demo needs a name
    {**DEMO, "company": ""},                    # and a company
    {**DEMO, "email": "not-an-email"},
    {**DEMO, "consultants_placed": -1},
    {**QUESTION, "question": "  "},             # question needs a question
    {**QUESTION, "question": "x" * 4001},
    {**DEMO, "kind": "other"},
    {**DEMO, "company_id": 1},                  # nothing extra is accepted
])
def test_invalid_leads_are_rejected(client: TestClient, sent: list[dict], body: dict) -> None:
    assert client.post(SUBMIT, json=body).status_code == 422
    assert _leads() == [] and sent == []


def test_honeypot_is_thanked_but_dropped(client: TestClient, sent: list[dict]) -> None:
    assert client.post(SUBMIT, json={**DEMO, "website": "http://spam.example"}).status_code == 201
    assert _leads() == [] and sent == []


def test_too_many_from_one_network_are_refused(client: TestClient, sent: list[dict], monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("LEAD_MAX_PER_IP_PER_HOUR", "2")
    config.get_settings.cache_clear()
    assert [client.post(SUBMIT, json=QUESTION).status_code for _ in range(3)] == [201, 201, 429]
    assert len(_leads()) == 2


def test_without_a_platform_contact_leads_are_saved_but_not_emailed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    monkeypatch.setattr(mailer, "send", lambda *a, **k: calls.append(a))
    assert client.post(SUBMIT, json=DEMO).status_code == 201
    assert len(_leads()) == 1 and calls == []


def test_leads_never_reach_the_kalven_inquiry_inbox(client: TestClient, admin_headers: dict, sent: list[dict]) -> None:
    client.post(SUBMIT, json=DEMO)
    assert client.get("/api/admin/inquiries", headers=admin_headers).json() == []


# ------------------------------------------------------------------ privacy: hashed IPs, insert-only leads
def test_the_rate_limit_keeps_a_keyed_hash_never_the_ip(client: TestClient, sent: list[dict]) -> None:
    from sqlalchemy import inspect

    from app.db import admin_engine
    from app.services.leads import ip_hash
    assert client.post(SUBMIT, json=QUESTION).status_code == 201
    [(stored, _when)] = _rate_rows()
    assert stored == ip_hash("testclient") and "testclient" not in stored and len(stored) == 64
    with admin_engine() as engine:
        assert "ip" not in {c["name"] for c in inspect(engine).get_columns("leads")}  # no raw IP on the lead


def test_ip_hashes_older_than_a_day_are_deleted(client: TestClient, sent: list[dict]) -> None:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import text

    from app.db import admin_engine
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    with admin_engine() as engine, engine.begin() as conn:
        conn.execute(text("INSERT INTO lead_rate_limits (ip_hash, created_at) VALUES ('old', :t)"), {"t": old})
    assert client.post(SUBMIT, json=QUESTION).status_code == 201
    assert [h for h, _ in _rate_rows()] != [] and "old" not in [h for h, _ in _rate_rows()]


def test_the_app_login_can_insert_leads_but_never_read_change_or_delete_them(client: TestClient,
                                                                            sent: list[dict]) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import DatabaseError

    from app.db import session_factory
    assert client.post(SUBMIT, json=DEMO).status_code == 201  # insert works, as the app's login
    with session_factory()() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("SQLite has no logins or grants; run the suite on PostgreSQL for this check")
    for sql in ("SELECT * FROM leads", "UPDATE leads SET name = 'x'", "DELETE FROM leads"):
        with session_factory()() as db, pytest.raises(DatabaseError, match="permission denied"):
            db.execute(text(sql))
    assert len(_leads()) == 1


# ------------------------------------------------------------------ retention (UI-07)
def test_leads_older_than_12_months_are_deleted_and_newer_ones_kept(client: TestClient, sent: list[dict]) -> None:
    """The privacy notice keeps submissions up to 12 months: scripts/leads_cleanup.py, on the admin login."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import text

    from app.db import admin_engine
    from scripts import leads_cleanup
    now = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)
    with admin_engine() as engine, engine.begin() as conn:
        for email, at in (("old@example.com", now - timedelta(days=366)),
                          ("edge@example.com", datetime(2025, 11, 4, 12, 0, tzinfo=timezone.utc)),
                          ("recent@example.com", now - timedelta(days=200))):
            conn.execute(text("INSERT INTO leads (kind, name, email, company, question, created_at) "
                              "VALUES ('question', '', :e, '', 'Hi', :t)"), {"e": email, "t": at})

    assert [o.created_at.date().isoformat() for o in leads_cleanup.delete_old(now, dry_run=True)] == ["2025-11-03"]
    assert len(_leads()) == 3  # a dry run changes nothing
    assert len(leads_cleanup.delete_old(now)) == 1
    assert sorted(lead.email for lead in _leads()) == ["edge@example.com", "recent@example.com"]  # exactly 12 months: kept
    assert leads_cleanup.delete_old(now) == []


def test_the_retention_cutoff_is_the_same_day_a_year_earlier() -> None:
    from datetime import datetime, timezone

    from scripts.leads_cleanup import cutoff
    assert cutoff(datetime(2026, 11, 4, 9, tzinfo=timezone.utc)) == datetime(2025, 11, 4, 9, tzinfo=timezone.utc)
    assert cutoff(datetime(2028, 2, 29, tzinfo=timezone.utc)) == datetime(2027, 2, 28, tzinfo=timezone.utc)
    assert cutoff(datetime(2026, 1, 31, tzinfo=timezone.utc)) == datetime(2025, 1, 31, tzinfo=timezone.utc)
