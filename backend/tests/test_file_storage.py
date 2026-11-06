"""Uploaded files live under their company (app/storage.py), and the database stores keys relative to
UPLOAD_DIR, never absolute paths. Migration 0015 moves older rows over by copying their files."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_user, upload
from tests.test_companies import acme  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import _attach
from tests.test_timesheets import SUNDAY


def _receipt_key(receipt_id: int) -> str:
    from app.db import session_factory
    from app.models import Receipt
    with session_factory()() as db:
        return db.get(Receipt, receipt_id).image_path


def _root() -> Path:
    from app.config import get_settings
    return get_settings().upload_dir


def test_uploads_are_stored_under_the_company_as_relative_keys(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.models import TimesheetAttachment
    uid, h = make_user(client, admin_headers, "jane@x.com")
    key = _receipt_key(upload(client, h)["receipt_id"])
    assert key.startswith(f"companies/1/users/{uid}/receipts/") and not Path(key).is_absolute()
    assert (_root() / key).is_file()

    assert _attach(client, h).status_code == 200
    with session_factory()() as db:
        shot = db.scalar(select(TimesheetAttachment.image_path))
    assert shot.startswith(f"companies/1/users/{uid}/timesheets/{SUNDAY.isoformat()}/")
    assert (_root() / shot).is_file()


def test_two_companies_uploading_the_same_photo_get_separate_files(client: TestClient, admin_headers: dict,
                                                                  acme: dict) -> None:  # noqa: F811
    _, kalven = make_user(client, admin_headers, "jane@x.com")
    _, acme_user = make_user(client, acme["owner"], "joe@acme.example")
    kalven_key = _receipt_key(upload(client, kalven)["receipt_id"])
    acme_key = _receipt_key(upload(client, acme_user)["receipt_id"])
    assert kalven_key.startswith("companies/1/") and acme_key.startswith(f"companies/{acme['id']}/")
    assert (_root() / kalven_key).is_file() and (_root() / acme_key).is_file()


def test_deleting_a_receipt_removes_its_file(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "jane@x.com")
    receipt_id = upload(client, h)["receipt_id"]
    path = _root() / _receipt_key(receipt_id)
    assert client.delete(f"/api/receipts/{receipt_id}", headers=h).status_code == 204
    assert not path.exists()


@pytest.mark.parametrize("key", ["../outside.jpg", "companies/1/../../../outside.jpg", "..\\..\\outside.jpg"])
def test_keys_outside_the_uploads_folder_are_refused(client: TestClient, key: str) -> None:
    from app import storage
    with pytest.raises(ValueError):
        storage._path_for(key)


def test_migration_copies_old_files_under_their_company(client: TestClient, admin_headers: dict) -> None:
    from alembic import command

    from app import db
    from sqlalchemy import text

    from app.migrations import _config

    uid, h = make_user(client, admin_headers, "jane@x.com")
    receipt_id = upload(client, h)["receipt_id"]
    key = _receipt_key(receipt_id)
    new_file = _root() / key
    # Put the database and the disk back the way they were before 0015: an absolute path, per-user folder.
    old_file = _root() / str(uid) / new_file.name
    old_file.parent.mkdir(parents=True)
    old_file.write_bytes(new_file.read_bytes())
    new_file.unlink()
    with db.admin_engine() as engine:
        with engine.begin() as conn:
            command.downgrade(_config(conn), "0014")
        # Raw SQL: at 0014 the table lacks columns today's Receipt model has.
        with engine.begin() as conn:
            path = conn.execute(text("SELECT image_path FROM receipts WHERE id = :id"), {"id": receipt_id}).scalar()
            assert Path(path).is_absolute()  # downgrade gave back a path
            conn.execute(text("UPDATE receipts SET image_path = :p WHERE id = :id"),
                         {"p": str(old_file), "id": receipt_id})
        with engine.begin() as conn:
            command.upgrade(_config(conn), "head")

    assert _receipt_key(receipt_id) == key
    assert new_file.is_file() and old_file.is_file()  # copied, never moved
    assert client.get(f"/api/receipts/{receipt_id}/image", headers=h).status_code == 200
