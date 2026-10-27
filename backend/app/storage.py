"""Uploaded file storage (local disk in Phase 1). Swap this module for S3/Blob storage later
without touching services — they only call save_* / read_image / image_exists / delete_image.

Everything lives under the company it belongs to:

    companies/<company_id>/logo-<hash>.png
    companies/<company_id>/users/<user_id>/receipts/<sha256><ext>
    companies/<company_id>/users/<user_id>/timesheets/<week>/<sha256><ext>

The database stores the KEY — that path relative to UPLOAD_DIR, with forward slashes — so moving the
uploads folder (or the server) breaks nothing, and a key maps one-to-one to an object name later.
Paths stored before migration 0015 were absolute; they are still read (a receipt paused mid-review
may hold one), but nothing new is written that way.
"""
from pathlib import Path, PurePosixPath

from app.config import get_settings

RECEIPTS = "receipts"


def user_file_key(company_id: int, user_id: int, kind: str, name: str) -> str:
    """`kind`: "receipts", or "timesheets/<week>" — kinds stay apart, so deleting one never removes
    a file another record still points at."""
    return f"companies/{company_id}/users/{user_id}/{kind}/{name}"


def save_image(company_id: int, user_id: int, sha256: str, ext: str, data: bytes, kind: str = RECEIPTS) -> str:
    """Write atomically (temp file + rename) so a crash never leaves a half-written file. Idempotent:
    the name is the content hash, so re-saving the same bytes is harmless. Returns the key."""
    key = user_file_key(company_id, user_id, kind, f"{sha256}{ext}")
    _write(path_for(key), data)
    return key


def save_company_file(company_id: int, name: str, data: bytes) -> str:
    """A file that belongs to a company rather than a user (its logo). Returns the key."""
    key = f"companies/{company_id}/{name}"
    _write(path_for(key), data)
    return key


def path_for(key: str | Path) -> Path:
    """The file on disk for a key. A key that would point outside UPLOAD_DIR ("../..") is refused."""
    if Path(key).is_absolute():  # stored before migration 0015
        return Path(key)
    root = get_settings().upload_dir.resolve()
    path = (root / PurePosixPath(str(key).replace("\\", "/"))).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"File key outside the uploads folder: {key!r}")
    return path


def _write(final_path: Path, data: bytes) -> None:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = final_path.with_name(final_path.name + ".part")
    tmp_path.write_bytes(data)
    tmp_path.replace(final_path)


def read_image(key: str | Path) -> bytes:
    return path_for(key).read_bytes()


def image_exists(key: str | Path) -> bool:
    return path_for(key).is_file()


def delete_image(key: str | Path) -> None:
    path_for(key).unlink(missing_ok=True)
