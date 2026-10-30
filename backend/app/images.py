"""Upload checks shared by receipts and timesheet attachments.

Receipts take an image or a PDF; timesheet attachments also take Word documents. Type is
detected from the file's bytes, never from its name or the browser's claim.
"""
import io
import logging
import zipfile
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings
from app.errors import PayloadTooLarge, UnsupportedMedia

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOC = "application/msword"
EML = "message/rfc822"

_SIGNATURES: list[tuple[bytes, int, str, str]] = [
    (b"\xff\xd8\xff", 0, "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", 0, "image/png", ".png"),
    (b"WEBP", 8, "image/webp", ".webp"),
    (b"%PDF-", 0, PDF, ".pdf"),
]
_MIME_BY_EXT = {ext: mime for _, _, mime, ext in _SIGNATURES} | {".docx": DOCX, ".doc": DOC, ".eml": EML}
_EML_HEADERS = ("from:", "to:", "subject:", "date:", "received:", "message-id:", "mime-version:", "return-path:")
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy Office container (.doc, .xls, .ppt …)
_WORD_STREAM = "WordDocument".encode("utf-16-le")  # the stream only a .doc file has
logger = logging.getLogger(__name__)


def sniff_image(data: bytes) -> tuple[str, str] | None:
    """(mime, extension) for an image or PDF, else None."""
    for sig, offset, mime, ext in _SIGNATURES:
        if data[offset:offset + len(sig)] == sig:
            return mime, ext
    return None


def _sniff_word(data: bytes) -> tuple[str, str] | None:
    if data.startswith(_ZIP_MAGIC):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:  # only the file list is read, nothing unpacked
                names = set(z.namelist())
        except (zipfile.BadZipFile, ValueError):
            return None
        # A Word document, and not a macro-enabled one (.docm keeps its macros in vbaProject.bin).
        if "word/document.xml" in names and "word/vbaProject.bin" not in names:
            return DOCX, ".docx"
        return None
    if data.startswith(_OLE_MAGIC) and _WORD_STREAM in data:
        return DOC, ".doc"
    return None


def mime_for(path: str | Path) -> str:
    return _MIME_BY_EXT.get(Path(path).suffix, "image/jpeg")


def _check_size(data: bytes) -> None:
    max_mb = get_settings().max_upload_mb
    if len(data) > max_mb * 1024 * 1024:
        raise PayloadTooLarge(f"Max {max_mb} MB")


def check_receipt_upload(data: bytes) -> tuple[str, str]:
    """Validate size and type of a receipt (image or PDF). Returns (mime_type, file_extension)."""
    _check_size(data)
    kind = sniff_image(data)
    if kind is None:
        raise UnsupportedMedia("Upload a JPEG, PNG or WEBP image, or a PDF")
    return kind


def _sniff_eml(data: bytes) -> tuple[str, str] | None:
    """A saved email (.eml): plain text that opens with mail headers, From: among them."""
    head = data[:4096]
    if b"\x00" in head:
        return None
    text = head.decode("utf-8", errors="replace").replace("\r\n", "\n")
    lines = text.split("\n\n", 1)[0].split("\n")
    names = {line.split(":", 1)[0].lower() + ":" for line in lines if ":" in line and not line[:1].isspace()}
    if "from:" in names and len(names & set(_EML_HEADERS)) >= 2:
        return EML, ".eml"
    return None


def check_evidence_upload(data: bytes) -> tuple[str, str]:
    """Validate size and type of approval evidence: an image, a PDF, a Word document or a saved email."""
    _check_size(data)
    kind = sniff_image(data) or _sniff_word(data) or _sniff_eml(data)
    if kind is None:
        raise UnsupportedMedia("Upload an image, a PDF, a Word document or a saved email (.eml)")
    return kind


def check_pdf_upload(data: bytes) -> None:
    """Validate size and type of a document that must be a PDF (a purchase order)."""
    _check_size(data)
    kind = sniff_image(data)
    if kind is None or kind[0] != PDF:
        raise UnsupportedMedia("Upload the document as a PDF")


def check_attachment_upload(data: bytes) -> tuple[str, str]:
    """Validate size and type of a timesheet attachment (image, PDF or Word document)."""
    _check_size(data)
    kind = sniff_image(data) or _sniff_word(data)
    if kind is None:
        raise UnsupportedMedia("Upload an image (JPEG, PNG, WEBP), a PDF or a Word document (.docx, .doc)")
    return kind


LOGO_MAX_PX = 512


def prepare_logo(data: bytes) -> bytes:
    """Check a company logo (JPEG, PNG or WEBP — never SVG, which can carry scripts) and re-save it
    as a PNG at most LOGO_MAX_PX on its longest side. Only the pixels survive re-encoding: metadata
    and anything else hidden in the file are dropped."""
    _check_size(data)
    kind = sniff_image(data)
    if kind is None or kind[0] == PDF:
        raise UnsupportedMedia("Upload a PNG, JPEG or WEBP image")
    try:
        with Image.open(io.BytesIO(data)) as img:
            logo = ImageOps.exif_transpose(img).convert("RGBA")
        logo.thumbnail((LOGO_MAX_PX, LOGO_MAX_PX))
        out = io.BytesIO()
        logo.save(out, format="PNG", optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise UnsupportedMedia("That image couldn't be read") from exc
    return out.getvalue()


def _first_pdf_page(data: bytes, max_px: int) -> Image.Image:
    """Render page 1 of a PDF so its longest side is about `max_px`."""
    import pypdfium2 as pdfium  # imported here: only PDF receipts need it

    pdf = pdfium.PdfDocument(data)
    try:
        page = pdf[0]
        width, height = page.get_size()  # in points (1/72 inch)
        scale = min(max_px / max(width, height, 1), 4.0)  # never more than ~288 dpi
        return page.render(scale=scale).to_pil()
    finally:
        pdf.close()


def prepare_for_model(data: bytes, mime_type: str) -> tuple[bytes, str]:
    """Copy of an image sized for the AI model: upright (phone EXIF rotation applied), longest
    side at most `MODEL_IMAGE_MAX_PX`, re-encoded as JPEG. The stored original is never changed.
    A PDF is sent as an image of its first page.

    Phone photos are ~12 MP; vision models gain nothing from that but get much slower. If the
    file can't be decoded, the original bytes are returned unchanged (the model may still cope).
    """
    max_px = get_settings().model_image_max_px
    try:
        if mime_type == PDF:
            img = _first_pdf_page(data, max_px)
        else:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        with img:
            img.thumbnail((max_px, max_px))  # keeps aspect ratio; never enlarges
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85, optimize=True)
    except Exception as exc:  # boundary: an unreadable file goes to the model as-is
        logger.warning("Could not prepare %s for the model (%s); sending the original", mime_type, type(exc).__name__)
        return data, mime_type
    return out.getvalue(), "image/jpeg"

