"""The public demo's rules (APP_ENV=demo, app/services/demo_rules.py): only owners and the one demo
employee sign in, the shared
accounts can't be locked out or changed, and the website's forms are off. Outside the demo, the
same requests work as before (tests/test_sign_in_security.py, test_profile*, test_leads, test_inquiries)."""
import pytest
from fastapi.testclient import TestClient

from app import config
from app.services.demo_rules import DEMO_EMPLOYEE_EMAIL
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, login, make_admin, make_user
from tests.test_inquiries import CONTACT
from tests.test_leads import DEMO as BOOK_A_DEMO, QUESTION, _leads


@pytest.fixture()
def demo(monkeypatch: pytest.MonkeyPatch):
    """Switch to APP_ENV=demo (after the accounts a test needs are made: making one changes its password)."""
    def switch(**env: str) -> None:
        monkeypatch.setenv("APP_ENV", "demo")
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        config.get_settings.cache_clear()
    yield switch
    config.get_settings.cache_clear()


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_only_the_owner_and_the_demo_employee_sign_in(client: TestClient, admin_headers: dict, demo) -> None:
    make_user(client, admin_headers, "u@x.com")
    make_user(client, admin_headers, DEMO_EMPLOYEE_EMAIL)
    make_admin(client, admin_headers, "a@x.com")
    demo()
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 200  # the owner
    assert _login(client, DEMO_EMPLOYEE_EMAIL, "real-pass-12").status_code == 200  # the demo employee
    for email, password in (("u@x.com", "real-pass-12"), ("a@x.com", "admin-pass-12")):
        r = _login(client, email, password)
        assert r.status_code == 403 and "demo employee" in r.json()["detail"]


def test_the_demo_employee_keeps_their_password_too(client: TestClient, admin_headers: dict, demo) -> None:
    _uid, priya = make_user(client, admin_headers, DEMO_EMPLOYEE_EMAIL)
    demo()
    r = client.post("/api/auth/change-password", headers=priya,
                    json={"current_password": "real-pass-12", "new_password": "taken-over-123"})
    assert r.status_code == 403 and "shared demo account" in r.json()["detail"]


def test_the_seed_makes_the_demo_employee_able_to_sign_in() -> None:
    """DEMO_EMPLOYEE_EMAIL must stay a real, active seed employee who needs no password change."""
    from scripts import seed
    northwind = next(c for c in seed.COMPANIES if c.slug == "northwind")
    first, last = northwind.employees[seed.STEADY]
    assert seed._email(first, last, northwind.domain) == DEMO_EMPLOYEE_EMAIL
    assert seed.STEADY not in (seed.DEACTIVATED, seed.NEW_HIRE)


def test_a_wrong_password_for_someone_else_still_says_incorrect(client: TestClient, admin_headers: dict, demo) -> None:
    """The owner-only rule is checked after the password, so it tells a guesser nothing."""
    make_user(client, admin_headers, "u@x.com")
    demo()
    assert _login(client, "u@x.com", "wrong-pass-1").status_code == 401


def test_typos_never_lock_the_shared_owner_out(client: TestClient, admin_headers: dict, demo) -> None:
    demo()
    for _ in range(config.get_settings().login_max_failures_per_account + 2):
        assert _login(client, ADMIN_EMAIL, "wrong-pass-1").status_code == 401
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 200


def test_the_per_ip_limit_still_applies(client: TestClient, admin_headers: dict, demo) -> None:
    demo(LOGIN_MAX_FAILURES_PER_IP="8")
    for _ in range(8):
        assert _login(client, ADMIN_EMAIL, "wrong-pass-1").status_code == 401
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 429


def test_the_shared_password_and_profile_cannot_be_changed(client: TestClient, admin_headers: dict, demo) -> None:
    _uid, employee = make_user(client, admin_headers, "u@x.com")  # signed in before the switch (employees
    demo()                                                        # sign in to the demo later, with prospects)
    r = client.post("/api/auth/change-password", headers=admin_headers,
                    json={"current_password": ADMIN_PASSWORD, "new_password": "taken-over-123"})
    assert r.status_code == 403 and "shared demo account" in r.json()["detail"]
    r = client.put("/api/profile/contact", headers=employee, json={"phone": "555-0199"})
    assert r.status_code == 403 and "shared demo account" in r.json()["detail"]
    assert _login(client, ADMIN_EMAIL, ADMIN_PASSWORD).status_code == 200  # unchanged


def test_the_website_forms_are_off(client: TestClient, demo) -> None:
    from sqlalchemy.orm import Session

    from app.db import admin_engine
    from app.models import Inquiry
    demo()
    for path, body in (("/api/leads", BOOK_A_DEMO), ("/api/leads", QUESTION), ("/api/inquiries", CONTACT)):
        assert client.post(path, json=body).status_code == 404
    with admin_engine() as engine, Session(engine) as db:  # every company's rows, not just a signed-in one's
        assert db.query(Inquiry).count() == 0
    assert _leads() == []


def test_outside_the_demo_everyone_signs_in_and_changes_their_password(client: TestClient,
                                                                       admin_headers: dict) -> None:
    _uid, headers = make_user(client, admin_headers, "u@x.com")  # signs in and changes the password
    assert login(client, "u@x.com", "real-pass-12") and headers
