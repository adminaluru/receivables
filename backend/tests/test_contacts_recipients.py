"""Client contacts and recipients (Phase 3 Step 3, P3-16): contacts with "can approve" and
"escalation" flags, default To/CC per message type, the internal BCC list (staff only, never a
client contact), client email drafts edited before sending, the retirement of the
authorised_approvers policy field, and the one-time profile helper."""
import json
from datetime import date

from fastapi.testclient import TestClient

from tests.conftest import ADMIN_EMAIL, capture_mail, make_user
from tests.test_clients import _party

ADMIN = "/api/admin"


def _contact(client: TestClient, headers: dict, party_id: int, name: str, email: str = "", **flags) -> dict:
    r = client.post(f"{ADMIN}/parties/{party_id}/contacts", headers=headers,
                    json={"name": name, "email": email, "active": bool(email), **flags})
    assert r.status_code == 201, r.text
    return r.json()


def _client_with_contacts(client: TestClient, headers: dict) -> tuple[int, dict, dict]:
    party = _party(client, headers, "Contoso")["id"]
    manager = _contact(client, headers, party, "Pat Lee", "Pat@Contoso.example", can_approve=True)
    payable = _contact(client, headers, party, "Accounts Payable", "ap@contoso.example")
    return party, manager, payable


# ---------------------------------------------------------------- contacts
def test_contacts_have_flags_and_an_email_unique_within_the_client(client: TestClient, admin_headers: dict) -> None:
    party, manager, _ = _client_with_contacts(client, admin_headers)
    assert (manager["email"], manager["can_approve"], manager["is_escalation"]) == ("pat@contoso.example", True, False)
    r = client.post(f"{ADMIN}/parties/{party}/contacts", headers=admin_headers, json={"name": "Twin", "email": "PAT@contoso.example"})
    assert r.status_code == 409
    # no email: allowed only inactive ("needs an email")
    r = client.post(f"{ADMIN}/parties/{party}/contacts", headers=admin_headers, json={"name": "Alex Morgan", "active": True})
    assert r.status_code == 400
    named = _contact(client, admin_headers, party, "Alex Morgan", can_approve=True)
    assert (named["email"], named["active"]) == (None, False)
    # another company's (or a missing) client is not found; employees can't reach contacts
    assert client.get(f"{ADMIN}/parties/9999/contacts", headers=admin_headers).status_code == 404
    _, worker = make_user(client, admin_headers, "w@x.com")
    assert client.get(f"{ADMIN}/parties/{party}/contacts", headers=worker).status_code == 403


def test_a_deactivated_contact_drops_out_of_the_default_recipients(client: TestClient, admin_headers: dict) -> None:
    party, manager, payable = _client_with_contacts(client, admin_headers)
    r = client.put(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers, json={"defaults": {
        "invoice_submission": {"to": [payable["id"]], "cc": [manager["id"]]},
        "approval_request": {"to": [manager["id"]]}}})
    assert r.status_code == 200, r.text
    assert r.json()["defaults"]["invoice_submission"] == {"to": [payable["id"]], "cc": [manager["id"]]}
    # one contact on both lines, or a contact of nobody / an inactive one, is refused
    both = {"defaults": {"approval_request": {"to": [manager["id"]], "cc": [manager["id"]]}}}
    assert client.put(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers, json=both).status_code == 400
    stranger = {"defaults": {"approval_request": {"to": [9999]}}}
    assert client.put(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers, json=stranger).status_code == 400

    r = client.put(f"{ADMIN}/contacts/{manager['id']}", headers=admin_headers,
                   json={"name": "Pat Lee", "email": "pat@contoso.example", "can_approve": True, "active": False})
    assert r.status_code == 200, r.text
    defaults = client.get(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers).json()["defaults"]
    assert defaults == {"invoice_submission": {"to": [payable["id"]], "cc": []}}


# ---------------------------------------------------------------- BCC: staff only
def test_a_client_contact_in_bcc_by_default_is_refused(client: TestClient, admin_headers: dict) -> None:
    party, manager, _ = _client_with_contacts(client, admin_headers)
    r = client.put(f"{ADMIN}/internal-bcc", headers=admin_headers, json={"emails": [manager["email"]]})
    assert r.status_code == 400 and "client contact" in r.json()["detail"]
    r = client.put(f"{ADMIN}/internal-bcc", headers=admin_headers, json={"emails": ["outsider@elsewhere.example"]})
    assert r.status_code == 400 and "staff" in r.json()["detail"]
    assert client.get(f"{ADMIN}/internal-bcc", headers=admin_headers).json() == {"emails": []}

    r = client.put(f"{ADMIN}/internal-bcc", headers=admin_headers, json={"emails": [ADMIN_EMAIL.upper()]})
    assert r.status_code == 200 and r.json() == {"emails": [ADMIN_EMAIL]}
    assert client.get(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers).json()["internal_bcc"] == [ADMIN_EMAIL]
    # the other way round: a staff address on the list can't become a client contact
    r = client.post(f"{ADMIN}/parties/{party}/contacts", headers=admin_headers, json={"name": "Me", "email": ADMIN_EMAIL})
    assert r.status_code == 400


# ---------------------------------------------------------------- drafts
def test_a_drafts_to_cc_bcc_can_be_edited_before_sending(client: TestClient, admin_headers: dict) -> None:
    party, manager, payable = _client_with_contacts(client, admin_headers)
    client.put(f"{ADMIN}/parties/{party}/recipients", headers=admin_headers, json={"defaults": {
        "invoice_submission": {"to": [payable["id"]], "cc": [manager["id"]]}}})
    client.put(f"{ADMIN}/internal-bcc", headers=admin_headers, json={"emails": [ADMIN_EMAIL]})

    r = client.post(f"{ADMIN}/parties/{party}/emails", headers=admin_headers,
                    json={"message_type": "invoice_submission", "subject": "Invoice INV-2026-0001"})
    assert r.status_code == 201, r.text
    draft = r.json()
    assert (draft["to"], draft["cc"], draft["bcc"], draft["status"]) == (
        ["ap@contoso.example"], ["pat@contoso.example"], [ADMIN_EMAIL], "draft")

    edit = {"to": ["AP@contoso.example", "billing@contoso.example"], "cc": [], "bcc": [ADMIN_EMAIL],
            "subject": "Invoice INV-2026-0001", "body": "Please find the invoice attached."}
    # a client contact is refused in a draft's BCC too
    bad = {**edit, "bcc": [ADMIN_EMAIL, "pat@contoso.example"]}
    assert client.put(f"{ADMIN}/client-emails/{draft['id']}", headers=admin_headers, json=bad).status_code == 400
    r = client.put(f"{ADMIN}/client-emails/{draft['id']}", headers=admin_headers, json=edit)
    assert r.status_code == 200, r.text
    assert (r.json()["to"], r.json()["cc"]) == (["ap@contoso.example", "billing@contoso.example"], [])

    with capture_mail() as sent:
        r = client.post(f"{ADMIN}/client-emails/{draft['id']}/send", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sent" and r.json()["sent_by_email"] == ADMIN_EMAIL
    assert [(m["to"], m["cc"], m["bcc"], m["subject"]) for m in sent] == [
        (["ap@contoso.example", "billing@contoso.example"], [], [ADMIN_EMAIL], "Invoice INV-2026-0001")]
    # sent: read-only
    assert client.put(f"{ADMIN}/client-emails/{draft['id']}", headers=admin_headers, json=edit).status_code == 409
    assert client.post(f"{ADMIN}/client-emails/{draft['id']}/send", headers=admin_headers).status_code == 409
    assert [e["status"] for e in client.get(f"{ADMIN}/parties/{party}/emails", headers=admin_headers).json()] == ["sent"]


def test_a_draft_needs_a_recipient_and_a_message_to_send(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")["id"]
    draft = client.post(f"{ADMIN}/parties/{party}/emails", headers=admin_headers,
                        json={"message_type": "po_request"}).json()
    assert draft["to"] == [] and draft["bcc"] == []
    with capture_mail() as sent:
        assert client.post(f"{ADMIN}/client-emails/{draft['id']}/send", headers=admin_headers).status_code == 400
    assert sent == []


def test_bcc_never_appears_in_the_message_headers(client: TestClient, monkeypatch) -> None:
    from app import config, mailer
    captured: dict = {}

    class FakeSMTP:
        def __init__(self, *args, **kwargs) -> None: ...
        def __enter__(self): return self
        def __exit__(self, *exc) -> None: ...
        def starttls(self, **kwargs) -> None: ...
        def login(self, *args) -> None: ...
        def send_message(self, msg, to_addrs=None) -> None:
            captured.update(msg=msg, to_addrs=to_addrs)

    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "hourwise@example.com")
    monkeypatch.setenv("SMTP_USERNAME", "")
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)  # whichever backend/.env asks for
    config.get_settings.cache_clear()
    try:
        mailer.send(["ap@client.example"], "Invoice", "Body", cc=["pat@client.example"], bcc=["staff@us.example"])
    finally:
        config.get_settings.cache_clear()
    msg = captured["msg"]
    assert (msg["To"], msg["Cc"], msg["Bcc"]) == ("ap@client.example", "pat@client.example", None)
    assert "staff@us.example" not in msg.as_string()
    assert captured["to_addrs"] == ["ap@client.example", "pat@client.example", "staff@us.example"]


# ---------------------------------------------------------------- escalation
def test_the_first_reminder_goes_to_only_and_escalation_comes_after_the_days() -> None:
    from app.services.contacts import reminder_recipients
    to, boss = ["pat@contoso.example"], ["riley@contoso.example", "PAT@contoso.example"]
    assert reminder_recipients(to, boss, None, date(2026, 11, 2), 2) == (to, [])
    assert reminder_recipients(to, boss, date(2026, 11, 2), date(2026, 11, 3), 2) == (to, [])
    assert reminder_recipients(to, boss, date(2026, 11, 2), date(2026, 11, 4), 2) == (to, ["riley@contoso.example"])


def test_escalation_after_days_is_a_company_and_client_policy(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")["id"]
    r = client.post(f"{ADMIN}/policies/parties/{party}/versions", headers=admin_headers,
                    json={"effective_from": "2026-01-01", "reason": "MSA", "changes": {"escalation_after_days": 3}})
    assert r.status_code == 201, r.text
    values = {v["name"]: v for v in r.json()["values"]}
    assert (values["escalation_after_days"]["value"], values["escalation_after_days"]["source"]) == (3, "party")


# ---------------------------------------------------------------- retiring authorised_approvers
def test_the_retirement_migration_turns_approvers_into_contacts(client: TestClient, admin_headers: dict) -> None:
    from alembic import command
    from sqlalchemy import text

    from app.db import admin_engine
    from app.migrations import _config

    party = _party(client, admin_headers, "Litware")["id"]
    other = _party(client, admin_headers, "Fabrikam")["id"]
    with admin_engine() as engine:
        with engine.begin() as conn:
            command.downgrade(_config(conn), "0022")
        with engine.begin() as conn:
            company = conn.execute(text("SELECT company_id FROM parties WHERE id = :p"), {"p": party}).scalar()
            for n, (party_id, approvers) in enumerate(((party, ["Alex Morgan", "Finance@Litware.example"]),
                                                       (party, ["alex morgan", "Dana Fox"]),  # a later version
                                                       (other, []))):
                conn.execute(text(
                    "INSERT INTO policy_versions (company_id, scope, scope_key, party_id, version, \"values\", "
                    "effective_from, reason, created_by_email, created_at) VALUES (:c, 'party', :k, :p, :v, :vals, "
                    "'2026-01-01', 'old', 'x@x.com', '2026-01-01')"),
                    {"c": company, "k": f"party:{party_id}", "p": party_id, "v": n + 1,
                     "vals": json.dumps({"authorised_approvers": approvers, "payment_terms_days": 30})})
        with engine.begin() as conn:
            command.upgrade(_config(conn), "head")

    contacts = client.get(f"{ADMIN}/parties/{party}/contacts", headers=admin_headers).json()
    got = sorted((c["name"], c["email"], c["can_approve"], c["active"]) for c in contacts)
    assert got == [("Alex Morgan", None, True, False),            # no email: "needs an email"
                   ("Dana Fox", None, True, False),
                   ("Finance@Litware.example", "finance@litware.example", True, True)]
    assert client.get(f"{ADMIN}/parties/{other}/contacts", headers=admin_headers).json() == []

    # the field can't be set any more, but the old versions keep their values
    r = client.post(f"{ADMIN}/policies/parties/{party}/versions", headers=admin_headers, json={
        "effective_from": date.today().isoformat(), "reason": "x", "changes": {"authorised_approvers": ["Someone"]}})
    assert r.status_code == 400 and "can't be set any more" in r.json()["detail"]
    r = client.post(f"{ADMIN}/policies/parties/{party}/versions", headers=admin_headers, json={
        "effective_from": date.today().isoformat(), "reason": "Renewal", "changes": {"payment_terms_days": 45}})
    assert r.status_code == 201, r.text
    versions = r.json()["versions"]
    assert "authorised_approvers" not in versions[0]["values"]          # the new one doesn't carry it
    assert versions[-1]["values"]["authorised_approvers"] == ["Alex Morgan", "Finance@Litware.example"]


# ---------------------------------------------------------------- the profile helper
def _profile(client: TestClient, admin_headers: dict, uid: int, email: str, **client_fields) -> object:
    return client.put(f"{ADMIN}/users/{uid}/profile", headers=admin_headers,
                      json={"employee_code": f"E-{email}", **client_fields})


def _counts(client: TestClient, admin_headers: dict) -> tuple[int, int, int]:
    parties = client.get(f"{ADMIN}/parties", headers=admin_headers).json()
    contacts = sum(len(client.get(f"{ADMIN}/parties/{p['id']}/contacts", headers=admin_headers).json()) for p in parties)
    return len(parties), contacts, len(client.get(f"{ADMIN}/assignments", headers=admin_headers).json())


def test_the_helpers_preview_saves_nothing_and_confirming_it_is_audited(client: TestClient, admin_headers: dict) -> None:
    jane, _ = make_user(client, admin_headers, "jane@x.com")
    sam, _ = make_user(client, admin_headers, "sam@x.com")
    lee, _ = make_user(client, admin_headers, "lee@x.com")
    fields = {"client_name": "Contoso", "client_project": "Portal", "client_address": "1 Main St",
              "client_manager_name": "Pat Lee", "client_manager_email": "Pat@Contoso.example",
              "assignment_start": "2026-09-01"}
    assert _profile(client, admin_headers, jane, "jane@x.com", **fields).status_code == 200
    assert _profile(client, admin_headers, sam, "sam@x.com", **{**fields, "client_name": "contoso"}).status_code == 200
    assert _profile(client, admin_headers, lee, "lee@x.com", client_name="Fabrikam",
                    client_manager_name="Robin Diaz").status_code == 200  # no dates, no manager email
    audit_before = len(client.get(f"{ADMIN}/audit", headers=admin_headers).json())

    r = client.post(f"{ADMIN}/profile-clients/preview", headers=admin_headers)
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["converted_at"] is None
    assert [(p["name"], p["new"]) for p in preview["parties"]] == [("Contoso", True), ("Fabrikam", True)]
    assert [(c["name"], c["email"], c["needs_email"]) for c in preview["contacts"]] == [
        ("Pat Lee", "pat@contoso.example", False), ("Robin Diaz", None, True)]
    assert [(a["user_id"], a["party_name"], a["project_name"]) for a in preview["assignments"]] == [
        (jane, "Contoso", "Portal"), (sam, "Contoso", "Portal")]
    assert [s["user_name"] for s in preview["skipped"]] == ["lee Test"]
    # nothing saved by the preview
    assert _counts(client, admin_headers) == (0, 0, 0)
    assert len(client.get(f"{ADMIN}/audit", headers=admin_headers).json()) == audit_before

    _, worker = make_user(client, admin_headers, "w@x.com")
    assert client.post(f"{ADMIN}/profile-clients/preview", headers=worker).status_code == 403
    r = client.post(f"{ADMIN}/profile-clients/confirm", headers=admin_headers, json={"preview_token": "stale"})
    assert r.status_code == 409 and _counts(client, admin_headers) == (0, 0, 0)

    r = client.post(f"{ADMIN}/profile-clients/confirm", headers=admin_headers,
                    json={"preview_token": preview["preview_token"]})
    assert r.status_code == 200, r.text
    assert {k: v for k, v in r.json().items() if k != "converted_at"} == {
        "parties_created": 2, "contacts_created": 2, "contacts_marked_can_approve": 0, "assignments_created": 2}
    assert _counts(client, admin_headers) == (2, 2, 2)
    contoso = next(p for p in client.get(f"{ADMIN}/parties", headers=admin_headers).json() if p["name"] == "Contoso")
    [pat] = client.get(f"{ADMIN}/parties/{contoso['id']}/contacts", headers=admin_headers).json()
    assert (pat["can_approve"], pat["active"], pat["role"]) == (True, True, "Client manager")
    assert {a["engagement_type"] for a in client.get(f"{ADMIN}/assignments", headers=admin_headers).json()} == {None}

    [entry] = [e for e in client.get(f"{ADMIN}/audit", headers=admin_headers).json()
               if e["action"] == "profile_clients_converted"]
    assert entry["actor_email"] == ADMIN_EMAIL and entry["changes"]["assignments_created"] == 2
    assert entry["changes"]["skipped"] == ["lee Test: No assignment start date on the profile: add the assignment "
                                           "at Fabrikam on the Clients page"]

    # once only
    again = client.post(f"{ADMIN}/profile-clients/preview", headers=admin_headers).json()
    assert again["converted_at"] is not None
    assert client.post(f"{ADMIN}/profile-clients/confirm", headers=admin_headers,
                       json={"preview_token": again["preview_token"]}).status_code == 409


def test_after_converting_the_profile_client_fields_come_from_the_assignment(client: TestClient, admin_headers: dict) -> None:
    jane, jane_headers = make_user(client, admin_headers, "jane@x.com")
    assert _profile(client, admin_headers, jane, "jane@x.com", client_name="Contoso", client_project="Portal",
                    client_manager_name="Pat Lee", client_manager_email="pat@contoso.example",
                    assignment_start="2026-01-05").status_code == 200
    token = client.post(f"{ADMIN}/profile-clients/preview", headers=admin_headers).json()["preview_token"]
    assert client.post(f"{ADMIN}/profile-clients/confirm", headers=admin_headers,
                       json={"preview_token": token}).status_code == 200

    party = client.get(f"{ADMIN}/parties", headers=admin_headers).json()[0]["id"]
    [assignment] = client.get(f"{ADMIN}/assignments", headers=admin_headers).json()
    r = client.put(f"{ADMIN}/assignments/{assignment['id']}", headers=admin_headers, json={
        "user_id": jane, "party_id": party, "start_date": "2026-01-05", "engagement_type": "w2",
        "project_name": "Patient portal"})
    assert r.status_code == 200, r.text
    mine = client.get("/api/profile", headers=jane_headers).json()
    assert (mine["client_from_assignment"], mine["client_name"], mine["client_project"], mine["client_manager_email"],
            mine["assignment_start"]) == (True, "Contoso", "Patient portal", "pat@contoso.example", "2026-01-05")

    # read-only: a change is refused; blank (as the form sends them) or unchanged is fine
    assert _profile(client, admin_headers, jane, "jane@x.com", client_name="Elsewhere").status_code == 400
    r = _profile(client, admin_headers, jane, "jane@x.com", job_title="Analyst")
    assert r.status_code == 200 and (r.json()["job_title"], r.json()["client_name"]) == ("Analyst", "Contoso")
    assert _profile(client, admin_headers, jane, "jane@x.com", client_name="Contoso",
                    job_title="Analyst").status_code == 200
