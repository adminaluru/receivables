"""PDF and Word uploads: receipts take an image or a PDF (the AI reads the PDF's first page);
timesheet attachments also take Word documents. Types are checked from the bytes, not the name."""
import io
import zipfile
from datetime import timedelta

import pypdfium2 as pdfium
from fastapi.testclient import TestClient
from PIL import Image

from app.images import DOC, DOCX, PDF, check_attachment_upload, prepare_for_model
from app.llm import receipt_ai
from tests.conftest import make_user, make_worker
from tests.test_receipt_pipeline import _CountingAI
from tests.test_timesheet_approvals import _submit
from tests.test_timesheets import SUNDAY, _week


def _pdf(width: float = 612, height: float = 792) -> bytes:
    """A one-page PDF (US Letter by default)."""
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(width, height)
    out = io.BytesIO()
    pdf.save(out)
    pdf.close()
    return out.getvalue()


def _zip(names: list[str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in names:
            z.writestr(n, "<x/>")
    return out.getvalue()


DOCX_BYTES = _zip(["[Content_Types].xml", "word/document.xml"])
DOCM_BYTES = _zip(["[Content_Types].xml", "word/document.xml", "word/vbaProject.bin"])
XLSX_BYTES = _zip(["[Content_Types].xml", "xl/workbook.xml"])
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
DOC_BYTES = OLE + b"\x00" * 64 + "WordDocument".encode("utf-16-le") + b"\x00" * 64
XLS_BYTES = OLE + b"\x00" * 64 + "Workbook".encode("utf-16-le") + b"\x00" * 64


def _attach(client: TestClient, h: dict, content: bytes, name: str):
    return client.post(f"/api/timesheets/{SUNDAY}/attachments", headers=h,
                       files={"file": (name, io.BytesIO(content), "application/octet-stream")})


def _upload_receipt(client: TestClient, h: dict, content: bytes, name: str):
    return client.post("/api/receipts", headers=h, files={"file": (name, io.BytesIO(content), "application/pdf")})


# ------------------------------------------------------------------ type detection
def test_word_and_pdf_are_recognised_from_their_bytes() -> None:
    assert check_attachment_upload(_pdf()) == (PDF, ".pdf")
    assert check_attachment_upload(DOCX_BYTES) == (DOCX, ".docx")
    assert check_attachment_upload(DOC_BYTES) == (DOC, ".doc")


def test_pdf_receipt_is_sent_to_the_model_as_an_image_of_page_one() -> None:
    image, mime = prepare_for_model(_pdf(612, 792), PDF)
    assert mime == "image/jpeg"
    width, height = Image.open(io.BytesIO(image)).size
    assert max(width, height) == 1600 and height > width  # portrait page, sized like a photo would be
    assert prepare_for_model(b"%PDF-broken", PDF) == (b"%PDF-broken", PDF)  # unreadable: sent as-is


# ------------------------------------------------------------------ timesheets
def test_timesheet_takes_pdf_and_word_and_serves_them_back(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    for content, name, mime in [(_pdf(), "approved.pdf", PDF), (DOCX_BYTES, "approved.docx", DOCX),
                                (DOC_BYTES, "old.doc", DOC)]:
        r = _attach(client, h, content, name)
        assert r.status_code == 200, r.text
        a = r.json()["pending_attachments"][-1]
        assert a["original_filename"] == name
        got = client.get(f"/api/timesheets/{SUNDAY}/attachments/{a['id']}", headers=h)
        assert got.status_code == 200 and got.headers["content-type"].startswith(mime) and got.content == content


def test_timesheet_refuses_other_files_even_when_named_like_documents(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    for content, name in [(DOCM_BYTES, "macros.docx"), (XLSX_BYTES, "sheet.docx"), (XLS_BYTES, "sheet.doc"),
                          (b"MZ\x90\x00 not a document", "virus.pdf"), (b"PK\x03\x04 broken zip", "x.docx")]:
        r = _attach(client, h, content, name)
        assert r.status_code == 415 and "Word document" in r.json()["detail"], (name, r.text)
    assert client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()["pending_attachments"] == []


def test_word_attachment_counts_for_submit_and_reaches_the_admin_and_the_download(
        client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8]))
    assert _attach(client, h, DOCX_BYTES, "signed timesheet.docx").status_code == 200
    sub = _submit(client, h).json()["submissions"][0]
    aid = sub["attachments"][0]["id"]

    got = client.get(f"/api/admin/timesheets/{sub['id']}/attachments/{aid}", headers=admin_headers)
    assert got.status_code == 200 and got.headers["content-type"].startswith(DOCX) and got.content == DOCX_BYTES

    r = client.get(f"/api/admin/users/{uid}/timesheets/export", headers=admin_headers,
                   params={"start": SUNDAY.isoformat(), "end": (SUNDAY + timedelta(days=6)).isoformat()})
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    [name] = [n for n in zf.namelist() if n.startswith("attachments/")]
    assert name.endswith("/01_signed timesheet.docx") and zf.read(name) == DOCX_BYTES


# ------------------------------------------------------------------ receipts
def test_pdf_receipt_is_read_by_the_ai_and_served_as_pdf(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    ai = _CountingAI(["Groceries", "Groceries", "Groceries"])
    receipt_ai.set_receipt_ai(ai)
    pdf = _pdf()
    r = _upload_receipt(client, h, pdf, "invoice.pdf")
    assert r.status_code == 202, r.text
    rid = r.json()["receipt_id"]
    assert client.get(f"/api/receipts/{rid}", headers=h).json()["status"] == "needs_review"
    [(width, height)] = ai.image_sizes
    assert height == 1600 and 1230 < width < 1240  # the model saw page one (8.5 x 11 in) as an image
    got = client.get(f"/api/receipts/{rid}/image", headers=h)
    assert got.status_code == 200 and got.headers["content-type"].startswith(PDF) and got.content == pdf
    assert _upload_receipt(client, h, pdf, "again.pdf").json()["duplicate"] is True


def test_receipts_refuse_word_documents(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    r = _upload_receipt(client, h, DOCX_BYTES, "receipt.docx")
    assert r.status_code == 415 and r.json()["detail"] == "Upload a JPEG, PNG or WEBP image, or a PDF"
