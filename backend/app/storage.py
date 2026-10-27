"""Receipt image storage (local disk in Phase 1). Swap this module for S3/Blob storage later
without touching services — they only call save_image / read_image / delete_image."""
from pathlib import Path

from app.config import get_settings


def save_image(user_id: int, sha256: str, ext: str, data: bytes, subdir: Path | None = None) -> Path:
    """Write atomically (temp file + rename) so a crash never leaves a half-written image.
    Idempotent: the name is the content hash, so re-saving the same bytes is harmless.
    `subdir` keeps other kinds of upload (e.g. timesheet screenshots) apart from receipts, so
    deleting one never removes a file another record still points at."""
    folder = get_settings().upload_dir / str(user_id)
    if subdir is not None:
        folder = folder / subdir
    return _write(folder / f"{sha256}{ext}", data)


def save_company_file(company_id: int, name: str, data: bytes) -> Path:
    """A file that belongs to a company rather than a user (its logo): uploads/companies/<id>/<name>."""
    return _write(get_settings().upload_dir / "companies" / str(company_id) / name, data)


def _write(final_path: Path, data: bytes) -> Path:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = final_path.with_name(final_path.name + ".part")
    tmp_path.write_bytes(data)
    tmp_path.replace(final_path)
    return final_path


def read_image(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def image_exists(path: str | Path) -> bool:
    return Path(path).is_file()


def delete_image(path: str | Path) -> None:
    Path(path).unlink(missing_ok=True)
