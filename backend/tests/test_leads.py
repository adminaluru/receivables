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
    from app.db import session_factory
    from app.models import Lead
    with session_factory()() as db:
        return list(db.query(Lead).order_by(Lead.id))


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
