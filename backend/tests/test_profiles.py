"""Employee profiles: admins set role, responsibilities and client; the employee sees it all and
keeps their own contact details up to date."""
import pytest
from fastapi.testclient import TestClient

from tests.conftest import capture_mail, make_admin, make_user

MINE = "/api/profile"

ASSIGNMENT = {
    "employee_code": "KT-104", "job_title": "Senior Java Developer", "department": "Engineering",
    "employment_type": "Full-time", "start_date": "2025-02-03", "work_location": "Schaumburg, IL",
    "reports_to": "Delivery Manager", "responsibilities": "Build APIs\nReview code",
    "client_name": "Acme Corp", "client_project": "Claims Portal", "client_address": "1 Main St, Chicago, IL",
    "client_manager_name": "Pat Lee", "client_manager_email": "pat@acme.example", "client_manager_phone": "555-0101",
    "assignment_start": "2025-03-01", "assignment_end": None,
}
CONTACT = {"phone": "555-0199", "address": "22 Oak Ave", "emergency_contact_name": "Sam", "emergency_contact_phone": "555-0111"}


def test_new_employee_sees_only_their_employee_id(client: TestClient, admin_headers: dict) -> None:
    uid, user = make_user(client, admin_headers, "u@x.com")
    r = client.get(MINE, headers=user)
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == uid and body["email"] == "u@x.com" and body["role"] == "user"
    assert body["employee_code"] == "E-u@x.com"  # set when the account was created
    assert body["client_name"] == "" and body["start_date"] is None


def test_admin_sets_assignment_and_employee_sees_it(client: TestClient, admin_headers: dict) -> None:
    uid, user = make_user(client, admin_headers, "u@x.com")
    r = client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json=ASSIGNMENT)
    assert r.status_code == 200, r.text

    mine = client.get(MINE, headers=user).json()
    assert mine["job_title"] == "Senior Java Developer" and mine["client_name"] == "Acme Corp"
    assert mine["responsibilities"] == "Build APIs\nReview code" and mine["assignment_start"] == "2025-03-01"

    # recorded in the audit trail, field by field
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["target_email"] == "u@x.com" and e["action"] == "edited"]
    assert entry["changes"]["profile.client_name"] == {"from": "", "to": "Acme Corp"}


def test_saving_unchanged_assignment_writes_no_audit_entry(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json=ASSIGNMENT)
    client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json=ASSIGNMENT)
    edits = [e for e in client.get("/api/admin/audit", headers=admin_headers).json() if e["action"] == "edited"]
    assert len(edits) == 1


def test_employee_updates_own_contact_but_not_assignment(client: TestClient, admin_headers: dict) -> None:
    uid, user = make_user(client, admin_headers, "u@x.com")
    client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json=ASSIGNMENT)

    r = client.put(f"{MINE}/contact", headers=user, json=CONTACT)
    assert r.status_code == 200 and r.json()["phone"] == "555-0199"
    assert r.json()["client_name"] == "Acme Corp"  # admin's fields untouched

    # assignment fields are refused on the employee's route, and the admin routes are closed to them
    assert client.put(f"{MINE}/contact", headers=user, json={**CONTACT, "client_name": "Me"}).status_code == 422
    assert client.put(f"/api/admin/users/{uid}/profile", headers=user, json=ASSIGNMENT).status_code == 403

    # the admin sees the employee's contact details; a later admin save leaves them alone
    client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json={**ASSIGNMENT, "job_title": "Lead"})
    seen = client.get(f"/api/admin/users/{uid}/profile", headers=admin_headers).json()
    assert seen["phone"] == "555-0199" and seen["job_title"] == "Lead"


def test_profile_rules(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    bad_email = client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers,
                           json={**ASSIGNMENT, "client_manager_email": "nope"})
    assert bad_email.status_code == 422
    assert client.get("/api/admin/users/999/profile", headers=admin_headers).status_code == 404
    assert client.get(MINE).status_code == 401
    # admins have no employee landing page
    assert client.get(MINE, headers=admin_headers).status_code == 403


def test_regular_admin_can_set_a_users_profile(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    _, admin2 = make_admin(client, admin_headers, "ops@x.com")
    assert client.put(f"/api/admin/users/{uid}/profile", headers=admin2, json=ASSIGNMENT).status_code == 200


def test_deleting_an_employee_removes_their_profile(client: TestClient, admin_headers: dict) -> None:
    uid, user = make_user(client, admin_headers, "gone@x.com")
    client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json=ASSIGNMENT)
    client.put(f"{MINE}/contact", headers=user, json=CONTACT)
    url = f"/api/admin/users/{uid}"
    client.patch(f"{url}/active", headers=admin_headers, json={"is_active": False})
    assert client.request("DELETE", url, headers=admin_headers, json={"confirm_email": "gone@x.com"}).status_code == 204
    assert client.get(f"{url}/profile", headers=admin_headers).status_code == 404


# ------------------------------------------------------------------ field rules


@pytest.mark.parametrize("field", ["phone", "emergency_contact_phone"])
def test_employee_contact_phone_must_be_a_phone_number(client: TestClient, admin_headers: dict, field: str) -> None:
    _, user = make_user(client, admin_headers, "u@x.com")
    r = client.put(f"{MINE}/contact", headers=user, json={**CONTACT, field: "aklsncxosac"})
    assert r.status_code == 422 and "valid phone number" in r.text
    assert client.get(MINE, headers=user).json()[field] == ""  # nothing saved


def test_emergency_contact_name_must_be_a_name(client: TestClient, admin_headers: dict) -> None:
    _, user = make_user(client, admin_headers, "u@x.com")
    assert client.put(f"{MINE}/contact", headers=user, json={**CONTACT, "emergency_contact_name": "12345"}).status_code == 422


@pytest.mark.parametrize("change, message", [
    ({"client_manager_phone": "call me"}, "valid phone number"),
    ({"client_manager_name": "P4t"}, "valid name"),
    ({"assignment_start": "2025-05-01", "assignment_end": "2025-04-01"}, "can't be before its start date"),
    ({"assignment_start": None, "assignment_end": "2025-04-01"}, "start date before its end date"),
    ({"employment_type": "Freelance"}, "employment_type"),
])
def test_admin_profile_rules(client: TestClient, admin_headers: dict, change: dict, message: str) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    r = client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers, json={**ASSIGNMENT, **change})
    assert r.status_code == 422 and message in r.text


# ------------------------------------------------------------------ employee ID
def test_employee_id_is_required_for_users_and_unique(client: TestClient, admin_headers: dict) -> None:
    names = {"first_name": "Pat", "last_name": "Lee"}
    missing = client.post("/api/admin/users", headers=admin_headers, json={"email": "a@x.com", **names})
    assert missing.status_code == 400
    blank_name = client.post("/api/admin/users", headers=admin_headers,
                             json={"email": "a@x.com", "first_name": " ", "last_name": "Lee", "employee_code": "E-9"})
    assert blank_name.status_code == 422

    r = client.post("/api/admin/users", headers=admin_headers, json={"email": "a@x.com", **names, "employee_code": " E-9 "})
    assert r.status_code == 201 and r.json()["user"]["full_name"] == "Pat Lee"
    uid = r.json()["user"]["id"]
    assert client.get(f"/api/admin/users/{uid}/profile", headers=admin_headers).json()["employee_code"] == "E-9"
    dup = client.post("/api/admin/users", headers=admin_headers, json={"email": "b@x.com", **names, "employee_code": "e-9"})
    assert dup.status_code == 409
    # admins don't need one
    with capture_mail():  # an admin's temporary password is emailed
        assert client.post("/api/admin/admins", headers=admin_headers, json={"email": "c@x.com", **names}).status_code == 201

    # the profile form keeps the same rules
    other, _ = make_user(client, admin_headers, "d@x.com")
    url = f"/api/admin/users/{other}/profile"
    assert client.put(url, headers=admin_headers, json={**ASSIGNMENT, "employee_code": ""}).status_code == 400
    assert client.put(url, headers=admin_headers, json={**ASSIGNMENT, "employee_code": "E-9"}).status_code == 409
    assert client.put(f"/api/admin/users/{uid}/profile", headers=admin_headers,
                      json={**ASSIGNMENT, "employee_code": "E-9"}).status_code == 200
