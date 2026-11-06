"""Company branding (the owner's Company page): display name, logo, primary colour and email sender
name. Only the owner changes them; everyone in the company sees them; no other company does."""
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import capture_mail, make_admin, make_user
from tests.test_companies import acme  # noqa: F401  (fixture)

SETTINGS = "/api/company/settings"
LOGO = "/api/company/logo"
VALID = {"display_name": "Kalven Tech", "primary_color": "#1F7A5C", "email_sender_name": "Kalven HR"}


def _png(width: int = 1000, height: int = 500) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (31, 122, 92)).save(out, format="PNG")
    return out.getvalue()


def _upload(client: TestClient, headers: dict, data: bytes, name: str = "logo.png"):
    return client.post(LOGO, headers=headers, files={"file": (name, data, "image/png")})


def test_only_the_owner_changes_settings_and_everyone_sees_them(client: TestClient, admin_headers: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    _, jane = make_user(client, admin_headers, "jane@x.com")
    for headers in (ops, jane):
        assert client.get(SETTINGS, headers=headers).status_code == 403
        assert client.put(SETTINGS, headers=headers, json=VALID).status_code == 403
        assert _upload(client, headers, _png()).status_code == 403

    r = client.put(SETTINGS, headers=admin_headers, json=VALID)
    assert r.status_code == 200, r.text
    assert (r.json()["display_name"], r.json()["primary_color"], r.json()["email_sender_name"]) == \
        ("Kalven Tech", "#1f7a5c", "Kalven HR")
    company = client.get("/api/auth/me", headers=jane).json()["company"]
    assert (company["display_name"], company["primary_color"], company["has_logo"]) == ("Kalven Tech", "#1f7a5c", False)


@pytest.mark.parametrize("color, ok", [("#1f7a5c", True), ("", True), ("#000000", True),
                                       ("#fff", False), ("1f7a5c", False), ("#ffff00", False), ("#9fd8c4", False)])
def test_colours_must_be_hex_and_dark_enough_for_white_text(client: TestClient, admin_headers: dict,
                                                           color: str, ok: bool) -> None:
    r = client.put(SETTINGS, headers=admin_headers, json={**VALID, "primary_color": color})
    assert (r.status_code == 200) is ok, r.text


def test_logo_is_re_encoded_and_shown_only_to_its_company(client: TestClient, admin_headers: dict, acme: dict) -> None:  # noqa: F811
    _, jane = make_user(client, admin_headers, "jane@x.com")
    r = _upload(client, admin_headers, _png(1000, 500))
    assert r.status_code == 200 and r.json()["has_logo"] is True

    shown = client.get(LOGO, headers=jane)
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(shown.content)) as img:
        assert img.format == "PNG" and max(img.size) == 512
    assert client.get(LOGO, headers=acme["owner"]).status_code == 404  # Acme has no logo; never Kalven's

    from app import storage
    from app.db import session_factory
    from app.models import Company
    with session_factory()() as db:
        key = db.query(Company).filter(Company.slug == "kalven").one().logo_path
    assert key.startswith("companies/") and not Path(key).is_absolute()
    old_path = storage._path_for(key)
    assert old_path.is_file()
    assert _upload(client, admin_headers, _png(300, 300)).status_code == 200
    assert not old_path.exists()  # replaced: the old file is gone

    r = client.delete(LOGO, headers=admin_headers)
    assert r.status_code == 200 and r.json()["has_logo"] is False
    assert client.get(LOGO, headers=jane).status_code == 404


@pytest.mark.parametrize("data, status", [
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 415),
    (b"%PDF-1.4 not a logo", 415),
    (b"\xff\xd8\xff" + b"not really a jpeg" * 10, 415),
])
def test_svg_pdf_and_broken_images_are_refused(client: TestClient, admin_headers: dict, data: bytes, status: int) -> None:
    assert _upload(client, admin_headers, data, "logo.svg").status_code == status
    assert client.get("/api/auth/me", headers=admin_headers).json()["company"]["has_logo"] is False


def test_oversized_logo_is_refused(client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    config.get_settings.cache_clear()
    assert _upload(client, admin_headers, b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024 + 10)).status_code == 413
    config.get_settings.cache_clear()


def test_emails_go_out_as_the_companys_sender_name(client: TestClient, admin_headers: dict) -> None:
    assert client.put(SETTINGS, headers=admin_headers, json=VALID).status_code == 200
    with capture_mail() as sent:
        make_user(client, admin_headers, "jane@x.com")
        r = client.post("/api/admin/admins", headers=admin_headers,
                        json={"email": "lead@x.com", "first_name": "Lead", "last_name": "Admin"})
    assert r.status_code == 201
    assert [m["from_name"] for m in sent] == ["Kalven HR via Hourwisely"]

    # no sender name: the display name is used
    assert client.put(SETTINGS, headers=admin_headers, json={**VALID, "email_sender_name": ""}).status_code == 200
    with capture_mail() as sent:
        client.post("/api/admin/admins", headers=admin_headers,
                    json={"email": "lead2@x.com", "first_name": "Lead", "last_name": "Two"})
    assert [m["from_name"] for m in sent] == ["Kalven Tech via Hourwisely"]


def test_time_zone_defaults_to_central_and_the_owner_changes_it(client: TestClient, admin_headers: dict,
                                                                  acme: dict) -> None:
    assert client.get(SETTINGS, headers=admin_headers).json()["time_zone"] == "America/Chicago"
    r = client.put(SETTINGS, headers=admin_headers, json={**VALID, "time_zone": "America/New_York"})
    assert r.status_code == 200 and r.json()["time_zone"] == "America/New_York"
    # leaving it out keeps it (older clients don't send it)
    assert client.put(SETTINGS, headers=admin_headers, json=VALID).json()["time_zone"] == "America/New_York"
    for bad in ("Mars/Olympus", "", "../etc/passwd", "EST5EDT; DROP"):
        assert client.put(SETTINGS, headers=admin_headers, json={**VALID, "time_zone": bad}).status_code == 400, bad
    assert client.get("/api/auth/me", headers=admin_headers).json()["company"]["time_zone"] == "America/New_York"
    assert client.get(SETTINGS, headers=acme["owner"]).json()["time_zone"] == "America/Chicago"  # its own, untouched
