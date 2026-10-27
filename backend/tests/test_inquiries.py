"""Website inquiries: the public Contact Us / Free Business Assessment forms, their email alert,
the spam brakes, and the admin inbox."""
import pytest
from fastapi.testclient import TestClient

from app import mailer
from tests.conftest import make_user

SUBMIT = "/api/inquiries"
ADMIN_LIST = "/api/admin/inquiries"

CONTACT = {"kind": "contact", "topic": "Sales", "name": "Ada Lovelace", "email": "ada@example.com",
           "phone": "555-0100", "subject": "Project help", "message": "We need a supply chain review."}
ASSESSMENT = {"kind": "assessment", "topic": "Re-Strategizing business (Strategy Planning)", "name": "Alan Turing",
              "email": "alan@example.com", "company": "Bletchley", "job_title": "CTO", "industry": "Research"}


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Configure SMTP and capture outgoing mail instead of sending it."""
    from app import config
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "web@example.com")
    monkeypatch.setenv("INQUIRY_NOTIFY_TO", "info@example.com, sales@example.com")
    config.get_settings.cache_clear()
    outbox: list[dict] = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body, reply_to=None, from_name=None: outbox.append(
        {"to": to, "subject": subject, "body": body, "reply_to": reply_to}))
    yield outbox
    config.get_settings.cache_clear()


def test_contact_is_saved_and_emailed(client: TestClient, admin_headers: dict, sent: list[dict]) -> None:
    assert client.post(SUBMIT, json=CONTACT).status_code == 201

    assert len(sent) == 1
    mail = sent[0]
    assert mail["to"] == ["info@example.com", "sales@example.com"]
    assert mail["reply_to"] == "ada@example.com"
    assert "Contact Us" in mail["subject"] and "Project help" in mail["subject"]
    assert "We need a supply chain review." in mail["body"] and "555-0100" in mail["body"]

    [row] = client.get(ADMIN_LIST, headers=admin_headers).json()
    assert row["name"] == "Ada Lovelace" and row["topic"] == "Sales" and row["email_status"] == "sent"
    assert row["handled_at"] is None


def test_saved_without_email_when_smtp_is_not_set(client: TestClient, admin_headers: dict) -> None:
    assert client.post(SUBMIT, json=ASSESSMENT).status_code == 201
    [row] = client.get(ADMIN_LIST, headers=admin_headers).json()
    assert row["kind"] == "assessment" and row["company"] == "Bletchley" and row["email_status"] == "not_configured"


def test_email_failure_keeps_the_inquiry(client: TestClient, admin_headers: dict, sent: list[dict],
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a, **_k):
        raise OSError("SMTP down")
    monkeypatch.setattr(mailer, "send", boom)
    assert client.post(SUBMIT, json=CONTACT).status_code == 201
    [row] = client.get(ADMIN_LIST, headers=admin_headers).json()
    assert row["email_status"] == "failed"


def test_honeypot_is_thanked_but_dropped(client: TestClient, admin_headers: dict, sent: list[dict]) -> None:
    assert client.post(SUBMIT, json={**CONTACT, "website": "http://spam.example"}).status_code == 201
    assert client.get(ADMIN_LIST, headers=admin_headers).json() == []
    assert sent == []


def test_per_ip_hourly_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("INQUIRY_MAX_PER_IP_PER_HOUR", "2")
    config.get_settings.cache_clear()
    assert client.post(SUBMIT, json=CONTACT).status_code == 201
    assert client.post(SUBMIT, json=CONTACT).status_code == 201
    assert client.post(SUBMIT, json=CONTACT).status_code == 429


@pytest.mark.parametrize("bad", [{"email": "not-an-email"}, {"name": ""}, {"kind": "other"}])
def test_invalid_submissions_are_rejected(client: TestClient, bad: dict) -> None:
    assert client.post(SUBMIT, json={**CONTACT, **bad}).status_code == 422


def test_only_admins_read_and_handle_inquiries(client: TestClient, admin_headers: dict) -> None:
    client.post(SUBMIT, json=CONTACT)
    _, user = make_user(client, admin_headers, "u@x.com")
    assert client.get(ADMIN_LIST).status_code == 401
    assert client.get(ADMIN_LIST, headers=user).status_code == 403

    [row] = client.get(ADMIN_LIST, headers=admin_headers).json()
    assert client.patch(f"{ADMIN_LIST}/{row['id']}", headers=user, json={"handled": True}).status_code == 403
    r = client.patch(f"{ADMIN_LIST}/{row['id']}", headers=admin_headers, json={"handled": True})
    assert r.status_code == 200 and r.json()["handled_at"] is not None
    r = client.patch(f"{ADMIN_LIST}/{row['id']}", headers=admin_headers, json={"handled": False})
    assert r.json()["handled_at"] is None
    assert client.patch(f"{ADMIN_LIST}/999", headers=admin_headers, json={"handled": True}).status_code == 404


# ------------------------------------------------------------------ field rules (also enforced in the browser)
@pytest.mark.parametrize("phone", ["aklsncxosac", "12345", "847-555-01x9", "+1 847 555 0199 ext 4", "1" * 16])
def test_bad_phone_numbers_are_rejected(client: TestClient, admin_headers: dict, phone: str) -> None:
    r = client.post(SUBMIT, json={**CONTACT, "phone": phone})
    assert r.status_code == 422 and "valid phone number" in r.text
    assert client.get(ADMIN_LIST, headers=admin_headers).json() == []


@pytest.mark.parametrize("phone", ["", "847-555-0199", "(847) 555-0199", "+1 847 555 0199", "+91 98765 43210", "847.555.0199"])
def test_real_phone_formats_are_accepted(client: TestClient, phone: str) -> None:
    assert client.post(SUBMIT, json={**CONTACT, "phone": phone}).status_code == 201


@pytest.mark.parametrize("name", ["   ", "1234", "Sh1va", "<script>"])
def test_bad_names_are_rejected(client: TestClient, name: str) -> None:
    assert client.post(SUBMIT, json={**CONTACT, "name": name}).status_code == 422


def test_names_with_accents_apostrophes_and_hyphens_are_accepted(client: TestClient) -> None:
    for name in ["José Núñez", "Mary-Jane O'Brien", "K. Rao"]:
        assert client.post(SUBMIT, json={**CONTACT, "name": name}).status_code == 201


@pytest.mark.parametrize("change, message", [
    ({"subject": "   "}, "Subject is required"),
    ({"topic": "Hacking"}, "Send to must be one of"),
])
def test_contact_form_required_fields(client: TestClient, change: dict, message: str) -> None:
    r = client.post(SUBMIT, json={**CONTACT, **change})
    assert r.status_code == 422 and message in r.text


@pytest.mark.parametrize("change, message", [
    ({"company": ""}, "Company Name is required"),
    ({"job_title": "", "industry": ""}, "Title, Industry are required"),
    ({"topic": "Something else"}, "Choose a category"),
])
def test_assessment_form_required_fields(client: TestClient, change: dict, message: str) -> None:
    r = client.post(SUBMIT, json={**ASSESSMENT, **change})
    assert r.status_code == 422 and message in r.text


def test_values_are_trimmed_before_saving(client: TestClient, admin_headers: dict) -> None:
    client.post(SUBMIT, json={**CONTACT, "name": "  Ada  ", "subject": "  Hi  ", "phone": " 847-555-0199 "})
    [row] = client.get(ADMIN_LIST, headers=admin_headers).json()
    assert (row["name"], row["subject"], row["phone"]) == ("Ada", "Hi", "847-555-0199")
