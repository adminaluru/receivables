"""company file storage

* Uploaded files move under their company (app/storage.py):
      companies/<company_id>/users/<user_id>/receipts/<file>
      companies/<company_id>/users/<user_id>/timesheets/<week>/<file>
      companies/<company_id>/logo-<hash>.png
* receipts.image_path, timesheet_attachments.image_path and companies.logo_path hold that KEY
  (relative to UPLOAD_DIR) instead of an absolute disk path.
* Each file is COPIED to its new place, never moved: a failed migration loses nothing. The old
  per-user folders (UPLOAD_DIR/<user_id>/) stay behind; the log lists them — delete them by hand
  once you're happy. Files already missing on disk are logged, and their rows are rewritten anyway.
* Rows that already hold a key are left alone, so running this twice is harmless.

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-27 15:00:00.000000
"""
import logging
import shutil
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

from app.config import get_settings


revision: str = '0015'
down_revision: str | None = '0014'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.0015")


def _copy(old: str, key: str, root: Path) -> None:
    source, target = Path(old), root / key
    if target.is_file():
        return
    if not source.is_file():
        logger.warning("File missing on disk, row rewritten anyway: %s", old)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def upgrade() -> None:
    conn = op.get_bind()
    root = get_settings().upload_dir
    old_folders: set[Path] = set()

    def rewrite(table: str, column: str, row_id: int, old: str, key: str) -> None:
        _copy(old, key, root)
        conn.execute(sa.text(f"UPDATE {table} SET {column} = :key WHERE id = :id"), {"key": key, "id": row_id})
        # The old per-user folder (UPLOAD_DIR/<user_id>), or the file's folder if it lived elsewhere.
        old_path = Path(old)
        old_folders.add(root / old_path.relative_to(root).parts[0] if old_path.is_relative_to(root) else old_path.parent)

    receipts = conn.execute(sa.text("SELECT id, company_id, user_id, image_path FROM receipts")).all()
    for row_id, company_id, user_id, old in receipts:
        if old and Path(old).is_absolute():
            rewrite("receipts", "image_path", row_id, old,
                    f"companies/{company_id}/users/{user_id}/receipts/{Path(old).name}")

    attachments = conn.execute(sa.text(
        "SELECT a.id, a.company_id, s.user_id, s.week_start, a.image_path FROM timesheet_attachments a "
        "JOIN timesheet_submissions s ON s.id = a.submission_id")).all()
    for row_id, company_id, user_id, week_start, old in attachments:
        if old and Path(old).is_absolute():
            week = str(week_start)[:10]
            rewrite("timesheet_attachments", "image_path", row_id, old,
                    f"companies/{company_id}/users/{user_id}/timesheets/{week}/{Path(old).name}")

    logos = conn.execute(sa.text("SELECT id, logo_path FROM companies WHERE logo_path <> ''")).all()
    for row_id, old in logos:
        if Path(old).is_absolute():
            key = f"companies/{row_id}/{Path(old).name}"
            _copy(old, key, root)  # already under companies/<id>/: usually the very same file
            conn.execute(sa.text("UPDATE companies SET logo_path = :key WHERE id = :id"), {"key": key, "id": row_id})

    for folder in sorted(old_folders):
        logger.warning("Old upload folder kept (files were copied, not moved); delete it when you're happy: %s", folder)


def downgrade() -> None:
    """Keys back to absolute paths. The files stay where they are (in the new layout)."""
    conn = op.get_bind()
    root = get_settings().upload_dir
    for table, column in (("receipts", "image_path"), ("timesheet_attachments", "image_path"),
                          ("companies", "logo_path")):
        for row_id, key in conn.execute(sa.text(f"SELECT id, {column} FROM {table}")).all():
            if key and not Path(key).is_absolute():
                conn.execute(sa.text(f"UPDATE {table} SET {column} = :path WHERE id = :id"),
                             {"path": str(root / key), "id": row_id})
