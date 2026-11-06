"""Invoice documents (Phase 3 Step 7b): bank details (owner only, password re-entered, encrypted at
rest, last 4 digits in the app, owner and admins emailed, audited without the numbers); the first
invoice to each client after a change needs "Confirm"; the PDF generated at Submit and kept exactly
as sent (one per submission, hash-checked); the optional email draft carrying that PDF."""
import io
from datetime import date

import pypdfium2 as pdfium
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, capture_mail, make_admin, make_worker, upload
from tests.test_invoices import INV, SEPT, _build, _client, _get, _ready_and_submit, _setup
from tests.test_purchase_orders import _assign, _work

BANK = "/api/company/billing/bank"
ACCOUNT = "000123456789"


def _bank(client: TestClient, owner: dict, password: str = ADMIN_PASSWORD, account: str = ACCOUNT):
    return client.put(BANK, headers=owner, json={
        "password": password, "account_name": "Hourwisely Demo LLC", "bank_name": "First Bank",
        "account_number": account, "routing_number": "021000021"})


def _pdf(client: TestClient, admin: dict, invoice: int, attempt: int = 1):
    return client.get(f"{INV}/{invoice}/submissions/{attempt}/pdf", headers=admin)


def _text(data: bytes) -> tuple[str, int]:
    """(text of page 1, number of pages)."""
    pdf = pdfium.PdfDocument(data)
    try:
        return pdf[0].get_textpage().get_text_range(), len(pdf)
    finally:
        pdf.close()


def _sql(sql: str, **params):
    from app import db
    with db.admin_engine() as engine, engine.begin() as conn:
        return conn.execute(text(sql), params).scalar()


# ---------------------------------------------------------------- bank details
def test_bank_details_are_owner_only_checked_encrypted_and_announced(client: TestClient, admin_headers: dict) -> None:
    _, other = make_admin(client, admin_headers, "second@x.com")
    assert _bank(client, other).status_code == 403
    r = _bank(client, admin_headers, password="wrong-password")
    assert r.status_code == 400 and "Password" in r.json()["detail"]

    with capture_mail() as sent:
        r = _bank(client, admin_headers)
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["has_bank_details"], got["bank_last4"], got["bank_changed_by_email"]) == (True, "6789", ADMIN_EMAIL)
    assert ACCOUNT not in r.text and ACCOUNT not in client.get("/api/company/billing", headers=admin_headers).text
    stored = _sql("SELECT bank_details_encrypted FROM companies WHERE bank_last4 = '6789'")
    assert stored and ACCOUNT not in stored and "First Bank" not in stored

    [mail] = [m for m in sent if m["subject"] == "Bank details for invoices changed"]
    assert sorted(mail["to"]) == sorted([ADMIN_EMAIL, "second@x.com"])
    assert ADMIN_EMAIL in mail["body"] and "ending 6789" in mail["body"] and ACCOUNT not in mail["body"]
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "bank_details_changed"]
    assert ACCOUNT not in str(entry) and "6789" in str(entry)

    assert client.post(f"{BANK}/remove", headers=admin_headers, json={"password": "nope"}).status_code == 400
    with capture_mail() as sent:
        r = client.post(f"{BANK}/remove", headers=admin_headers, json={"password": ADMIN_PASSWORD})
    assert r.status_code == 200 and (r.json()["has_bank_details"], r.json()["bank_last4"]) == (False, "")
    assert any("removed" in m["body"] for m in sent)


def test_without_the_key_bank_details_cant_be_saved(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    from app import config
    monkeypatch.setenv("INVOICE_BANK_KEY", "")
    config.get_settings.cache_clear()
    r = _bank(client, admin_headers)
    assert r.status_code == 409 and "INVOICE_BANK_KEY" in r.json()["detail"]


def test_the_first_invoice_to_each_client_after_a_change_needs_confirm(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, show_bank_details=True)
    uid, h = make_worker(client, admin_headers, "bob@x.com")
    fabrikam = _client(client, admin_headers, "Fabrikam", show_bank_details=True)
    _work(client, admin_headers, h, _assign(client, admin_headers, uid, fabrikam), SEPT[0], 8)
    assert _bank(client, admin_headers).status_code == 200
    [inv] = _build(client, admin_headers, s["party"]).json()
    [other] = _build(client, admin_headers, fabrikam).json()

    detail = _get(client, admin_headers, inv["id"])
    assert (detail["bank_confirmation_needed"], detail["bank_changed_on"]) == (True, date.today().isoformat())
    assert client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers).status_code == 200
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "email"})
    assert r.status_code == 409 and "Confirm" in r.json()["detail"]
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers,
                    json={"channel": "email", "confirm_bank_details": True})
    assert r.status_code == 200 and r.json()["submissions"][0]["bank_confirmed"] is True

    # Cleared for Contoso (its rejected invoice goes back without asking again); Fabrikam still asks.
    assert _get(client, admin_headers, other["id"])["bank_confirmation_needed"] is True
    client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong PO"})
    assert _get(client, admin_headers, inv["id"])["bank_confirmation_needed"] is False
    _ready_and_submit(client, admin_headers, inv["id"])

    # Another change asks again, Contoso included.
    assert _bank(client, admin_headers, account="999988887777").status_code == 200
    client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "PO again"})
    assert _get(client, admin_headers, inv["id"])["bank_confirmation_needed"] is True


# ---------------------------------------------------------------- the PDF
def _real_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 500), (230, 220, 200)).save(buf, "JPEG")
    return buf.getvalue()


def test_the_pdf_is_made_at_submission_and_kept_exactly_as_sent(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, show_bank_details=True, expenses_billable="yes")
    rid = upload(client, s["h"], _real_jpeg())["receipt_id"]
    r = client.post(f"/api/receipts/{rid}/confirm", headers=s["h"], json={
        "merchant": "Grand Hotel", "receipt_date": "2026-09-15", "subtotal_cents": 10000, "tax_cents": 0, "tip_cents": 0,
        "total_cents": 10000, "bill_assignment_id": s["a"],
        "line_items": [{"description": "Room", "amount_cents": 10000, "category": "Lodging"}]})
    assert r.status_code == 200, r.text
    assert client.post("/api/receipts/submit", headers=s["h"], json={"week_start": "2026-09-13"}).status_code == 200
    assert _bank(client, admin_headers).status_code == 200
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert _pdf(client, admin_headers, inv["id"]).status_code == 404  # nothing before submission
    got = _ready_and_submit(client, admin_headers, inv["id"], confirm_bank_details=True)
    assert got["submissions"][0]["has_pdf"] is True

    r = _pdf(client, admin_headers, inv["id"])
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert f'filename="{got["number"]}.pdf"' in r.headers["content-disposition"]
    page, pages = _text(r.content)
    assert pages == 2  # the invoice, then the receipt
    assert any(line["kind"] == "expense" for line in _get(client, admin_headers, inv["id"])["lines"])
    for expected in (got["number"], "Hourwisely Demo LLC", "Contoso Ltd", f"{got['total_cents'] / 100:,.2f}", ACCOUNT):
        assert expected in page, expected
    first = r.content

    # Later changes never touch the stored document.
    client.put("/api/company/billing", headers=admin_headers, json={"legal_name": "Renamed LLC", "address": "Elsewhere"})
    assert _pdf(client, admin_headers, inv["id"]).content == first
    client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong address"})
    second = _ready_and_submit(client, admin_headers, inv["id"])
    assert second["number"] == got["number"]  # resubmission_numbering "same"
    assert "Renamed LLC" in _text(_pdf(client, admin_headers, inv["id"], 2).content)[0]
    assert _pdf(client, admin_headers, inv["id"], 1).content == first

    # A stored file that no longer matches its hash is refused.
    from app import storage
    storage._path_for(_sql("SELECT pdf_key FROM invoice_submissions WHERE attempt = 1")).write_bytes(b"%PDF-forged")
    assert _pdf(client, admin_headers, inv["id"], 1).status_code == 409


def test_bank_details_stay_off_the_pdf_unless_the_client_shows_them(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)  # show_bank_details defaults to false
    assert _bank(client, admin_headers).status_code == 200
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert _get(client, admin_headers, inv["id"])["bank_confirmation_needed"] is False
    _ready_and_submit(client, admin_headers, inv["id"])
    page, _ = _text(_pdf(client, admin_headers, inv["id"]).content)
    assert ACCOUNT not in page and "PAYMENT DETAILS" not in page


# ---------------------------------------------------------------- the email draft
def test_the_email_draft_carries_the_submitted_pdf(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers).status_code == 200
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers,
                    json={"channel": "portal", "reference": "P-1", "email_draft": True})
    assert r.status_code == 400  # a draft is for invoices sent by email

    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "email", "email_draft": True})
    assert r.status_code == 200, r.text
    first = r.json()["submissions"][0]["email_draft_id"]
    assert first is not None
    # Rejected before the draft went out: it can't be sent any more.
    client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong PO"})
    draft = {"to": ["ap@contoso.example"], "cc": [], "bcc": [], "subject": "Invoice", "body": "Attached."}
    assert client.put(f"/api/admin/client-emails/{first}", headers=admin_headers, json=draft).status_code == 200
    with capture_mail():
        r = client.post(f"/api/admin/client-emails/{first}/send", headers=admin_headers)
    assert r.status_code == 409 and "rejected" in r.json()["detail"]

    got = _ready_and_submit(client, admin_headers, inv["id"], email_draft=True)
    second = got["submissions"][1]["email_draft_id"]
    emails = client.get(f"/api/admin/parties/{s['party']}/emails", headers=admin_headers).json()
    [mail] = [e for e in emails if e["id"] == second]
    assert (mail["message_type"], mail["status"]) == ("invoice_submission", "draft")
    assert mail["attachment_name"] == f"{got['number']}.pdf" and got["number"] in mail["subject"]
    assert client.put(f"/api/admin/client-emails/{second}", headers=admin_headers, json=draft).status_code == 200
    with capture_mail() as sent:
        r = client.post(f"/api/admin/client-emails/{second}/send", headers=admin_headers)
    assert r.status_code == 200, r.text
    [(name, data, mime)] = sent[-1]["attachments"]
    assert (name, mime) == (f"{got['number']}.pdf", "application/pdf")
    assert data == _pdf(client, admin_headers, inv["id"], 2).content
