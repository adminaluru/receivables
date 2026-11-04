"""The invoice PDF (Phase 3 Step 7b): generic and company-branded (logo, primary colour, Manrope).
It shows both addresses, the number and dates, the PO and terms, the billed lines (held lines are
never on it), the total, the bank details when the client's policy shows them, and each billable
expense's receipt on a page of its own at the end.

render() takes plain values, never database rows: services/invoices.py gathers them at Submit, and
the bytes it returns are stored as the exact document sent. Output is deterministic (ReportLab's
invariant mode), so the same values always give the same file."""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage, ImageOps
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.images import PDF, first_pdf_page

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"
DEFAULT_COLOR = "#334155"  # slate, when the company has no primary colour
INK, MUTED, RULE = colors.HexColor("#1f2937"), colors.HexColor("#6b7280"), colors.HexColor("#e5e7eb")
MARGIN = 18 * mm


@dataclass
class Line:
    description: str
    detail: str = ""      # e.g. "Cost 100.00 + 10% markup"
    quantity: str = ""    # hours, "40.00"
    rate: str = ""        # per hour, "50.00"
    amount_cents: int = 0


@dataclass
class Receipt:
    caption: str
    data: bytes | None   # None: the file is missing
    mime: str = "image/jpeg"


@dataclass
class InvoiceDocument:
    number: str
    invoice_date: date
    due_date: date | None
    terms_text: str
    period_start: date
    period_end: date
    currency: str
    seller_name: str
    seller_address: str
    buyer_name: str
    buyer_address: str
    total_cents: int
    po_number: str = ""
    supplements_number: str = ""   # a supplementary invoice: the original's number
    brand_name: str = ""
    logo_png: bytes | None = None
    color: str = ""
    lines: list[Line] = field(default_factory=list)
    bank: dict[str, str] | None = None
    receipts: list[Receipt] = field(default_factory=list)


_registered = False


def _fonts() -> None:
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("Manrope", str(FONTS / "Manrope-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("Manrope-Bold", str(FONTS / "Manrope-Bold.ttf")))
        pdfmetrics.registerFontFamily("Manrope", normal="Manrope", bold="Manrope-Bold")
        _registered = True


def file_name(number: str) -> str:
    """The PDF's file name: the invoice number, safe on every system (INV-2026-0012.pdf)."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", number).strip("._") + ".pdf"


def money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def rate(rate_cents: Decimal | None) -> str:
    return "" if rate_cents is None else f"{rate_cents / 100:,.2f}"


def _day(d: date) -> str:
    return d.strftime("%b %d, %Y").replace(" 0", " ")


def _text(value: str) -> str:
    """Escaped for a Paragraph, line breaks kept (addresses)."""
    return "<br/>".join(escape(part) for part in value.strip().splitlines())


class _Styles:
    def __init__(self, accent: colors.Color) -> None:
        base = ParagraphStyle("base", fontName="Manrope", fontSize=9.5, leading=13, textColor=INK)
        self.body = base
        self.small = ParagraphStyle("small", parent=base, fontSize=8, leading=11, textColor=MUTED)
        self.label = ParagraphStyle("label", parent=base, fontName="Manrope-Bold", fontSize=7.5, leading=10,
                                    textColor=MUTED)
        self.label_right = ParagraphStyle("label_right", parent=self.label, alignment=TA_RIGHT)
        self.title = ParagraphStyle("title", parent=base, fontName="Manrope-Bold", fontSize=22, leading=26,
                                    textColor=accent, alignment=TA_RIGHT)
        self.right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
        self.bold_right = ParagraphStyle("bold_right", parent=self.right, fontName="Manrope-Bold")
        self.brand = ParagraphStyle("brand", parent=base, fontName="Manrope-Bold", fontSize=14, leading=18)
        self.heading = ParagraphStyle("heading", parent=base, fontName="Manrope-Bold", fontSize=11, leading=15,
                                      spaceAfter=4)


def _logo(png: bytes | None, fallback: str, st: _Styles):
    if png:
        try:
            reader = ImageReader(BytesIO(png))
            w, h = reader.getSize()
            scale = min(45 * mm / w, 18 * mm / h)
            return Image(BytesIO(png), width=w * scale, height=h * scale, hAlign="LEFT")
        except Exception:  # an unreadable logo never stops an invoice: the name is shown instead
            pass
    return Paragraph(escape(fallback), st.brand)


def _facts(doc: InvoiceDocument, st: _Styles) -> Table:
    rows = [("Invoice number", doc.number), ("Invoice date", _day(doc.invoice_date)),
            ("Due date", _day(doc.due_date) if doc.due_date else doc.terms_text), ("Terms", doc.terms_text),
            ("Period", f"{_day(doc.period_start)} – {_day(doc.period_end)}")]
    if doc.po_number:
        rows.append(("PO number", doc.po_number))
    if doc.supplements_number:
        rows.append(("Supplementary to", doc.supplements_number))
    table = Table([[Paragraph(k.upper(), st.label), Paragraph(escape(v), st.right)] for k, v in rows],
                  colWidths=[32 * mm, 53 * mm], hAlign="RIGHT")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                               ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def _parties(doc: InvoiceDocument, st: _Styles, width: float) -> Table:
    def block(label: str, name: str, address: str) -> list:
        return [Paragraph(label, st.label), Paragraph(f"<b>{escape(name)}</b>", st.body), Paragraph(_text(address), st.body)]
    table = Table([[block("FROM", doc.seller_name, doc.seller_address), block("BILL TO", doc.buyer_name, doc.buyer_address)]],
                  colWidths=[width / 2] * 2)
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def _lines(doc: InvoiceDocument, st: _Styles, accent: colors.Color, width: float) -> Table:
    head = [Paragraph("DESCRIPTION", st.label), Paragraph("HOURS", st.label_right), Paragraph("RATE", st.label_right),
            Paragraph(f"AMOUNT ({escape(doc.currency)})", st.label_right)]
    rows: list[list] = [head]
    for line in doc.lines:
        text = escape(line.description) + (f"<br/><font size=8 color='#6b7280'>{escape(line.detail)}</font>"
                                           if line.detail else "")
        rows.append([Paragraph(text, st.body), Paragraph(line.quantity, st.right), Paragraph(line.rate, st.right),
                     Paragraph(money(line.amount_cents), st.right)])
    rows.append(["", "", Paragraph("<b>Total</b>", st.right),
                 Paragraph(f"{escape(doc.currency)} {money(doc.total_cents)}", st.bold_right)])
    table = Table(rows, colWidths=[width - 82 * mm, 22 * mm, 26 * mm, 34 * mm], repeatRows=1)
    last = len(rows) - 1
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, -1), 0), ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
        ("LINEBELOW", (0, 0), (-1, 0), 1, accent), ("LINEBELOW", (0, 1), (-1, last - 1), 0.5, RULE),
        ("LINEABOVE", (2, last), (-1, last), 1, accent), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return table


def _bank(bank: dict[str, str], st: _Styles) -> KeepTogether:
    labels = (("account_name", "Account name"), ("bank_name", "Bank"), ("account_number", "Account number"),
              ("routing_number", "Routing / sort code"), ("swift", "SWIFT / BIC"), ("bank_address", "Bank address"))
    rows = [[Paragraph(label, st.small), Paragraph(_text(bank[key]), st.body)] for key, label in labels if bank.get(key)]
    table = Table(rows, colWidths=[38 * mm, 90 * mm], hAlign="LEFT")
    table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    return KeepTogether([Paragraph("PAYMENT DETAILS", st.label), Spacer(1, 2 * mm), table])


def _receipt_image(receipt: Receipt, max_w: float, max_h: float):
    """The receipt scaled to fit; PDFs show their first page. None when it can't be read."""
    if receipt.data is None:
        return None
    try:
        img = first_pdf_page(receipt.data, 1600) if receipt.mime == PDF else PILImage.open(BytesIO(receipt.data))
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((1600, 1600))
        out = BytesIO()
        img.save(out, "JPEG", quality=85)
    except Exception:  # not an image we can draw: the page says so
        return None
    w, h = img.size
    scale = min(max_w / w, max_h / h)
    return Image(BytesIO(out.getvalue()), width=w * scale, height=h * scale)


def render(doc: InvoiceDocument) -> bytes:
    _fonts()
    accent = colors.HexColor(doc.color or DEFAULT_COLOR)
    st = _Styles(accent)
    buf = BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=MARGIN + 4 * mm, title=f"Invoice {doc.number}", author=doc.seller_name,
                            creator=doc.seller_name, invariant=1)
    width = pdf.width - 12  # inside the frame's 6pt padding on each side

    def footer(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setFont("Manrope", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN + 6, MARGIN - 2 * mm, f"{doc.seller_name} · Invoice {doc.number}")
        canvas.drawRightString(A4[0] - MARGIN - 6, MARGIN - 2 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    header = Table([[_logo(doc.logo_png, doc.brand_name or doc.seller_name, st),
                     [Paragraph("INVOICE", st.title), Spacer(1, 3 * mm), _facts(doc, st)]]],
                   colWidths=[width - 85 * mm, 85 * mm])
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story: list = [header, Spacer(1, 10 * mm), _parties(doc, st, width), Spacer(1, 8 * mm),
                   _lines(doc, st, accent, width), Spacer(1, 10 * mm)]
    if doc.bank:
        story += [_bank(doc.bank, st), Spacer(1, 6 * mm)]
    if doc.receipts:
        story.append(Paragraph(f"Receipts for the {len(doc.receipts)} expense line"
                               f"{'s' if len(doc.receipts) != 1 else ''} follow on the next pages.", st.small))
    for receipt in doc.receipts:
        story += [PageBreak(), Paragraph(f"Receipt: {escape(receipt.caption)}", st.heading), Spacer(1, 3 * mm)]
        image = _receipt_image(receipt, width, A4[1] - 2 * MARGIN - 30 * mm)
        story.append(image or Paragraph("This receipt can't be shown here. It is available on request.", st.body))
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
