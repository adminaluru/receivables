"""The one way a route sends a file to the browser: receipts, screenshots, PO documents, evidence,
invoice PDFs, exports. The bytes come from app/storage.py (or are made on the spot), never from a disk
path, so the storage can move to a cloud bucket without touching the routes.

Every file is a company's private data: Cache-Control no-store, so neither the browser nor anything
in between keeps a copy. The download name is sent twice, as RFC 6266 / RFC 5987 ask: a plain ASCII
`filename` for old clients and `filename*` (UTF-8, percent-encoded) with the real name, so
"Relevé-mars.pdf" or "見積書.pdf" arrive intact and a name can never break the header.
"""
import re
import unicodedata
from urllib.parse import quote

from fastapi.responses import Response

from app.storage import StoredFile

_UNSAFE_ASCII = re.compile(r'[^A-Za-z0-9 ._()\[\]-]')


def _ascii_fallback(filename: str) -> str:
    """"Relevé mars.pdf" -> "Releve mars.pdf"; anything else unsafe becomes "_"."""
    plain = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    plain = _UNSAFE_ASCII.sub("_", plain).strip(" .")
    return plain or "download"


def content_disposition(kind: str, filename: str) -> str:
    """`kind`: "attachment" (save it) or "inline" (show it)."""
    if not filename:
        return kind
    return f"{kind}; filename=\"{_ascii_fallback(filename)}\"; filename*=UTF-8''{quote(filename, safe='')}"


def file_response(file: StoredFile, *, download: bool = False) -> Response:
    """`download`: always save, never show it in the app's own tab (a saved email or document
    must not be rendered in the app's origin). Otherwise shown inline, under its name if it has one."""
    headers = {"Cache-Control": "no-store"}
    if download or file.filename:
        headers["Content-Disposition"] = content_disposition("attachment" if download else "inline", file.filename)
    return Response(file.data, media_type=file.mime, headers=headers)
