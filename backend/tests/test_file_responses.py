"""Files reach the browser only through app/file_responses.py, with bytes from app/storage.py: never a
disk path, never cached, and any download name (accents, other scripts, quotes) arrives intact."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.file_responses import content_disposition, file_response
from app.storage import StoredFile

BACKEND = Path(__file__).resolve().parent.parent


def test_a_non_ascii_name_is_sent_both_ways() -> None:
    header = content_disposition("attachment", "Relevé mars 見積書.pdf")
    assert header == ("attachment; filename=\"Releve mars .pdf\"; "
                      "filename*=UTF-8''Relev%C3%A9%20mars%20%E8%A6%8B%E7%A9%8D%E6%9B%B8.pdf")
    header.encode("latin-1")  # every byte fits an HTTP header


def test_a_name_can_never_break_the_header() -> None:
    header = content_disposition("attachment", 'a"b\r\nSet-Cookie: x=1;.pdf')
    assert "\r" not in header and "\n" not in header
    plain = re.search(r'filename="([^"]*)"', header).group(1)
    assert '"' not in plain and ";" not in plain


def test_downloads_are_never_cached_and_say_how_to_open() -> None:
    saved = file_response(StoredFile(b"%PDF", "application/pdf", "PO.pdf"), download=True)
    assert saved.headers["cache-control"] == "no-store"
    assert saved.headers["content-disposition"].startswith("attachment; filename=\"PO.pdf\"")
    shown = file_response(StoredFile(b"\xff\xd8", "image/jpeg"))
    assert shown.headers["cache-control"] == "no-store" and "content-disposition" not in shown.headers
    assert shown.body == b"\xff\xd8" and shown.media_type == "image/jpeg"


def test_nothing_outside_storage_sees_a_disk_path() -> None:
    """Only storage.py (and config.py, which defines the setting) may touch UPLOAD_DIR or the key->path
    helper, so a cloud bucket can replace the disk without changing any other module. (frontend.py's
    FileResponse serves the built UI from the image, not uploads.)"""
    offenders = []
    for path in sorted((BACKEND / "app").rglob("*.py")) + sorted((BACKEND / "scripts").rglob("*.py")):
        if path.name in ("storage.py", "config.py"):
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bupload_dir\b|\bpath_for\b", text):
            offenders.append(str(path.relative_to(BACKEND)))
    assert offenders == []


def test_only_local_file_storage_exists_today() -> None:
    assert Settings(_env_file=None, app_env="production").file_storage == "local"
    with pytest.raises(ValidationError, match="file_storage"):
        Settings(_env_file=None, app_env="production", file_storage="s3")


def test_deleting_a_prefix_never_means_everything() -> None:
    from app import storage
    for prefix in ("", "/", " "):
        with pytest.raises(ValueError):
            storage.delete_prefix(prefix)


def test_evidence_with_a_non_ascii_name_downloads_under_that_name(client: TestClient, admin_headers: dict,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_client_approvals import CA, EML, _request, _setup
    s = _setup(client, admin_headers, monkeypatch, {"approval_channel": "portal"})
    approval, _ = _request(client, admin_headers, s)
    url = f"{CA}/{approval['id']}/evidence"
    r = client.post(url, headers=admin_headers, files={"file": ("Réponse du client — März.eml", EML, "message/rfc822")})
    assert r.status_code == 201, r.text
    [evidence] = r.json()["evidence"]
    got = client.get(f"{url}/{evidence['id']}", headers=admin_headers)
    assert got.content == EML and got.headers["cache-control"] == "no-store"
    assert got.headers["content-disposition"] == (
        "attachment; filename=\"Reponse du client  Marz.eml\"; "
        "filename*=UTF-8''R%C3%A9ponse%20du%20client%20%E2%80%94%20M%C3%A4rz.eml")
