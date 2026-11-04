"""Bulk import (Phase 3 Step 10, P3-15): one workbook of clients, contacts, assignments and POs,
read in that order; create only; all or nothing across the whole workbook; preview first (nothing
saved), then confirm with the same file and the preview's token. Every row goes through the same
rules as the screens; errors say sheet, row and column, and where to edit what already exists."""
import io
from datetime import date

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from tests.conftest import login, make_admin, make_user, make_worker
from tests.test_clients import _party
from tests.test_companies import OTHER_PASSWORD, make_company
from tests.test_contacts_recipients import _contact, _profile
from tests.test_purchase_orders import WEEKS, _assign, _client, _work

IMPORT = "/api/admin/import"
ADMIN = "/api/admin"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _template(client: TestClient, headers: dict) -> bytes:
    r = client.get(f"{IMPORT}/template", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == XLSX
    return r.content


def _book(client: TestClient, headers: dict, **sheets: list[dict]) -> bytes:
    """The template with these rows from row 3 (row 2 keeps its example, which must be skipped)."""
    wb = load_workbook(io.BytesIO(_template(client, headers)))
    for sheet, rows in sheets.items():
        ws = wb[sheet]
        columns = {str(c.value).removesuffix(" *"): c.column for c in ws[1]}
        for i, row in enumerate(rows):
            for name, value in row.items():
                ws.cell(row=3 + i, column=columns[name], value=value)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _preview(client: TestClient, headers: dict, data: bytes) -> dict:
    r = client.post(f"{IMPORT}/preview", headers=headers, files={"file": ("import.xlsx", data, XLSX)})
    assert r.status_code == 200, r.text
    return r.json()


def _confirm(client: TestClient, headers: dict, data: bytes, token: str):
    return client.post(f"{IMPORT}/confirm", headers=headers, files={"file": ("import.xlsx", data, XLSX)},
                       data={"preview_token": token})


def _errors(preview: dict) -> list[tuple[str, int | None, str, str]]:
    return [(e["sheet"], e["row"], e["column"], e["message"]) for e in preview["errors"]]


def _parties(client: TestClient, headers: dict) -> dict[str, dict]:
    return {p["name"]: p for p in client.get(f"{ADMIN}/parties", headers=headers).json()}


def _audit(client: TestClient, headers: dict, action: str) -> list[dict]:
    return [e for e in client.get(f"{ADMIN}/audit", headers=headers).json() if e["action"] == action]


# ---------------------------------------------------------------- the template
def test_the_template_has_instructions_four_sheets_examples_and_dropdowns(client: TestClient,
                                                                            admin_headers: dict) -> None:
    wb = load_workbook(io.BytesIO(_template(client, admin_headers)))
    assert wb.sheetnames == ["Instructions", "Clients", "Contacts", "Assignments", "POs"]
    assert [c.value for c in wb["Clients"][1]] == ["Name *", "Type *", "Legal name", "Address", "Works through"]
    assert [c.value for c in wb["POs"][1]][:3] == ["Client *", "PO number *", "Cap type *"]
    for sheet in ("Clients", "Contacts", "Assignments", "POs"):
        assert str(wb[sheet]["A2"].value).startswith("Example:"), sheet  # one example row per sheet
    lists = {sheet: {str(dv.sqref)[0]: (dv.formula1, dv.showErrorMessage)
                     for dv in wb[sheet].data_validations.dataValidation}
             for sheet in ("Clients", "Contacts", "Assignments", "POs")}
    assert lists["Clients"]["B"] == ('"Client,Prime vendor,Sub-vendor,End client (reference)"', True)
    assert lists["Assignments"]["E"] == ('"W2,C2C,1099"', True)
    assert lists["POs"]["C"] == ('"Hours,Amount,Hours and amount"', True)
    # contact roles: a dropdown that also takes typed values (a label only)
    assert lists["Contacts"]["D"] == ('"Client manager,Timesheet approver,Accounts payable,Procurement,Other"', False)
    assert lists["Contacts"]["F"] == ('"Yes,No"', True)
    assert lists["Contacts"]["H"] == ('"To,CC"', True)
    text = " ".join(str(r[0].value or "") for r in wb["Instructions"].iter_rows())
    assert "never creates sign-in accounts" in text and "nothing at all is saved" in text

    # the template as downloaded: only examples, so nothing to import
    preview = _preview(client, admin_headers, _template(client, admin_headers))
    assert _errors(preview) == [("", None, "", "The workbook has no rows to import")]
    assert preview["preview_token"] == ""


def test_only_admins_can_import_and_only_xlsx_is_read(client: TestClient, admin_headers: dict) -> None:
    _, worker = make_user(client, admin_headers, "w@x.com")
    assert client.get(f"{IMPORT}/template", headers=worker).status_code == 403
    assert client.post(f"{IMPORT}/preview", headers=worker,
                       files={"file": ("a.xlsx", b"PK", XLSX)}).status_code == 403
    r = client.post(f"{IMPORT}/preview", headers=admin_headers, files={"file": ("a.csv", b"name,type\n", "text/csv")})
    assert (r.status_code, r.json()["detail"]) == (
        400, "This isn't an Excel workbook (.xlsx). Download the template and fill that in")
    r = client.post(f"{IMPORT}/preview", headers=admin_headers, files={"file": ("a.xlsx", b"PK\x03\x04junk", XLSX)})
    assert r.status_code == 400 and "can't be read" in r.json()["detail"]
    wb = load_workbook(io.BytesIO(_template(client, admin_headers)))
    del wb["Contacts"]
    wb["POs"].delete_cols(2)
    out = io.BytesIO()
    wb.save(out)
    assert _errors(_preview(client, admin_headers, out.getvalue())) == [
        ("Contacts", None, "", "The workbook has no Contacts sheet. Start from the template"),
        ("POs", 1, "", "Missing column: PO number. Start from the template")]


# ---------------------------------------------------------------- the whole workbook
def test_a_full_workbook_previews_without_saving_then_creates_everything_once_confirmed(
        client: TestClient, admin_headers: dict) -> None:
    jane, _ = make_user(client, admin_headers, "jane@x.com")
    sam, _ = make_user(client, admin_headers, "sam@x.com")
    existing = _party(client, admin_headers, "Fabrikam")["id"]
    kept = _contact(client, admin_headers, existing, "Old AP", "ap@fabrikam.example")
    r = client.put(f"{ADMIN}/parties/{existing}/recipients", headers=admin_headers,
                   json={"defaults": {"invoice_submission": {"to": [kept["id"]], "cc": []}}})
    assert r.status_code == 200, r.text
    data = _book(
        client, admin_headers,
        # the end client comes first, before the prime vendor it works through
        Clients=[{"Name": "Northwind", "Type": "End client (reference)", "Works through": "Contoso Staffing"},
                 {"Name": "Contoso Staffing", "Type": "Prime vendor", "Legal name": "Contoso Staffing LLC",
                  "Address": "1 Main St"},
                 {"Name": "Sub Co", "Type": "Sub-vendor"}],
        Contacts=[{"Client": "Contoso Staffing", "Name": "Dana Reyes", "Email": "Dana@Contoso.example",
                   "Role": "Timesheet approver", "Can approve": "Yes", "Approval requests": "To", "Invoices": "CC"},
                  {"Client": "Fabrikam", "Name": "Pat Lee", "Email": "pat@fabrikam.example",
                   "Role": "Head of delivery", "Escalation contact": "Yes", "Invoices": "To"},
                  {"Client": "Fabrikam", "Name": "Robin Diaz"}],
        Assignments=[{"Employee email": "Jane@x.com", "Client": "Contoso Staffing", "Start date": date(2026, 8, 3),
                      "Engagement type": "W2", "Project name": "Portal", "Bill rate": 95},
                     {"Employee email": "sam@x.com", "Client": "Fabrikam", "Start date": "2026-09-01",
                      "End date": "2026-12-31", "Engagement type": "C2C", "Pay-to sub-vendor": "Sub Co",
                      "Bill rate": "$110.50", "Rate from": "2026-10-01"}],
        POs=[{"Client": "Contoso Staffing", "PO number": "4500-1", "Cap type": "Hours", "Cap hours": 480,
              "Start date": "2026-08-03", "End date": "2026-12-31", "Net terms (days)": 30, "Employees": "jane@x.com"},
             {"Client": "Fabrikam", "PO number": "F-9", "Cap type": "Hours and amount", "Cap hours": 100,
              "Cap amount": "12,000", "Start date": "2026-09-01", "End date": "2026-12-31",
              "Employees": "sam@x.com"}],
    )
    audits_before = len(client.get(f"{ADMIN}/audit", headers=admin_headers).json())

    preview = _preview(client, admin_headers, data)
    assert preview["errors"] == [] and preview["preview_token"]
    assert preview["counts"] == {"clients": 3, "contacts": 3, "recipient_defaults": 3, "assignments": 2,
                                 "bill_rates": 2, "pos": 2}
    assert [(c["sheet"], c["row"]) for c in preview["created"]][:3] == [("Clients", 4), ("Clients", 5), ("Clients", 3)]
    assert preview["created"][2]["label"] == ("Northwind (end client (reference)), works through Contoso Staffing")
    # nothing saved by the preview
    assert set(_parties(client, admin_headers)) == {"Fabrikam"}
    assert client.get(f"{ADMIN}/assignments", headers=admin_headers).json() == []
    assert len(client.get(f"{ADMIN}/audit", headers=admin_headers).json()) == audits_before

    r = _confirm(client, admin_headers, data, preview["preview_token"])
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == preview["counts"]

    parties = _parties(client, admin_headers)
    contoso, fabrikam = parties["Contoso Staffing"], parties["Fabrikam"]
    assert parties["Northwind"]["parent_party_id"] == contoso["id"]
    assert (contoso["type"], contoso["legal_name"], parties["Sub Co"]["type"]) == (
        "prime_vendor", "Contoso Staffing LLC", "sub_vendor")
    dana = client.get(f"{ADMIN}/parties/{contoso['id']}/contacts", headers=admin_headers).json()[0]
    assert (dana["email"], dana["role"], dana["can_approve"], dana["is_escalation"], dana["active"]) == (
        "dana@contoso.example", "Timesheet approver", True, False, True)
    by_name = {c["name"]: c for c in client.get(f"{ADMIN}/parties/{existing}/contacts", headers=admin_headers).json()}
    assert (by_name["Pat Lee"]["role"], by_name["Pat Lee"]["can_approve"], by_name["Pat Lee"]["is_escalation"]) == (
        "Head of delivery", False, True)  # a typed role is only a label: the flags come from the Yes/No columns
    assert (by_name["Robin Diaz"]["email"], by_name["Robin Diaz"]["active"]) == (None, False)
    # recipient defaults are added next to the existing ones, never replacing them
    lines = client.get(f"{ADMIN}/parties/{existing}/recipients", headers=admin_headers).json()["defaults"]
    assert lines["invoice_submission"] == {"to": [kept["id"], by_name["Pat Lee"]["id"]], "cc": []}
    lines = client.get(f"{ADMIN}/parties/{contoso['id']}/recipients", headers=admin_headers).json()["defaults"]
    assert lines == {"approval_request": {"to": [dana["id"]], "cc": []},
                     "invoice_submission": {"to": [], "cc": [dana["id"]]}}

    assignments = {a["user_id"]: a for a in client.get(f"{ADMIN}/assignments", headers=admin_headers).json()}
    a_jane, a_sam = assignments[jane], assignments[sam]
    assert (a_jane["party_id"], a_jane["start_date"], a_jane["engagement_type"], a_jane["project_name"]) == (
        contoso["id"], "2026-08-03", "w2", "Portal")
    assert (a_sam["engagement_type"], a_sam["pay_to_party_id"], a_sam["end_date"]) == (
        "c2c", parties["Sub Co"]["id"], "2026-12-31")
    rates = client.get(f"{ADMIN}/assignments/{a_jane['id']}/bill-rates", headers=admin_headers).json()
    assert [(r["rate_cents"], r["effective_from"], r["reason"]) for r in rates] == [(9500, "2026-08-03", "Imported")]
    rates = client.get(f"{ADMIN}/assignments/{a_sam['id']}/bill-rates", headers=admin_headers).json()
    assert [(r["rate_cents"], r["effective_from"], r["reason"]) for r in rates] == [(11050, "2026-10-01", "Imported")]

    pos = {p["number"]: p for p in client.get(f"{ADMIN}/purchase-orders", headers=admin_headers).json()}
    po = client.get(f"{ADMIN}/purchase-orders/{pos['4500-1']['id']}", headers=admin_headers).json()
    assert (po["cap_type"], po["cap_minutes"], po["net_terms_days"]) == ("hours", 480 * 60, 30)
    assert [a["assignment_id"] for a in po["assignments"]] == [a_jane["id"]]
    po = client.get(f"{ADMIN}/purchase-orders/{pos['F-9']['id']}", headers=admin_headers).json()
    assert (po["cap_type"], po["cap_minutes"], po["cap_cents"]) == ("both", 100 * 60, 1_200_000)

    entry = _audit(client, admin_headers, "bulk_import")[0]
    assert entry["changes"]["clients"] == 3 and entry["changes"]["file"] == "import.xlsx"
    assert "POs row 3: PO 4500-1 at Contoso Staffing, 2026-08-03 to 2026-12-31: 1 person" in entry["changes"]["created"]
    # the usual entries too: each PO and each bill rate
    assert len(_audit(client, admin_headers, "po_created")) == 2
    assert len(_audit(client, admin_headers, "bill_rate_added")) == 2


def test_one_bad_row_anywhere_saves_nothing_and_that_row_is_reported(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "jane@x.com")
    data = _book(client, admin_headers,
                 Clients=[{"Name": "Contoso", "Type": "Client"}],
                 Contacts=[{"Client": "Contoso", "Name": "Dana", "Email": "dana@contoso.example"}],
                 Assignments=[{"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "Engagement type": "W2"},
                              {"Employee email": "nobody@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "Engagement type": "W2"}])
    preview = _preview(client, admin_headers, data)
    assert _errors(preview) == [("Assignments", 4, "Employee email", "No account with the email nobody@x.com. Add the "
                                 "person on Admin › Users first: the import never creates accounts")]
    assert preview["preview_token"] == ""
    assert preview["counts"]["clients"] == 1  # what the good rows would create is still shown
    r = _confirm(client, admin_headers, data, "anything")
    assert (r.status_code, r.json()["detail"]) == (409, "The workbook has errors. Fix them and preview it again")
    assert _parties(client, admin_headers) == {}
    assert client.get(f"{ADMIN}/assignments", headers=admin_headers).json() == []
    assert _audit(client, admin_headers, "bulk_import") == []


def test_cell_errors_name_the_column(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "jane@x.com")
    data = _book(client, admin_headers,
                 Clients=[{"Name": "Contoso", "Type": "Customer"}, {"Type": "Client"}],
                 Contacts=[{"Client": "Fabrikam", "Name": "Dana", "Email": "not-an-email"},
                           {"Name": "Lee", "Can approve": "Maybe"}],
                 Assignments=[{"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "3rd of August",
                               "Engagement type": "W2", "Bill rate": "lots"}],
                 POs=[{"Client": "Contoso", "PO number": "1", "Cap type": "Hours", "Start date": "2026-08-03",
                       "End date": "2026-12-31", "Net terms (days)": 30.5}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Clients", 3, "Type", "Pick one of: Client, Prime vendor, Sub-vendor, End client (reference)"),
        ("Clients", 4, "Name", "Enter the name"),
        ("Contacts", 3, "Client", "No client called Fabrikam on the Clients sheet or in the app."),
        ("Contacts", 4, "Client", "Enter the client"),
        ("Contacts", 4, "Can approve", "Yes, No or blank"),
        ("Assignments", 3, "Start date", "3rd of August isn't a date: use YYYY-MM-DD"),
        ("Assignments", 3, "Bill rate", "lots isn't a number"),
        ("POs", 3, "Net terms (days)", "A whole number of days"),
    ]


def test_what_already_exists_is_an_error_that_says_where_to_edit_it(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")["id"]
    _contact(client, admin_headers, party, "Dana Reyes", "dana@contoso.example")
    a = client.post(f"{ADMIN}/assignments", headers=admin_headers, json={
        "engagement_type": "w2", "user_id": uid, "party_id": party, "start_date": "2026-08-03"}).json()["id"]
    assert client.post(f"{ADMIN}/purchase-orders", headers=admin_headers, json={
        "party_id": party, "number": "4500-1", "cap_type": "hours", "cap_minutes": 6000, "start_date": "2026-08-03",
        "end_date": "2026-09-30", "assignment_ids": [a]}).status_code == 201
    data = _book(client, admin_headers,
                 Clients=[{"Name": "contoso", "Type": "Client"}, {"Name": "Fabrikam", "Type": "Client"},
                          {"Name": "FABRIKAM", "Type": "Client"}],
                 Contacts=[{"Client": "Contoso", "Name": "Dana R", "Email": "DANA@contoso.example"},
                           {"Client": "Fabrikam", "Name": "Lee", "Email": "lee@fabrikam.example"},
                           {"Client": "Fabrikam", "Name": "Lee 2", "Email": "lee@fabrikam.example"}],
                 Assignments=[{"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "Engagement type": "W2"}],
                 POs=[{"Client": "Contoso", "PO number": "4500-1", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-10-01", "End date": "2026-12-31", "Employees": "jane@x.com"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Clients", 3, "Name", "There is already a client called Contoso. Edit it on its client page "
                               "(Billing › Assignments and POs › Clients) instead: the import only adds"),
        ("Clients", 5, "Name", "FABRIKAM is also on row 4 of this sheet"),
        ("Contacts", 3, "Email", "dana@contoso.example already belongs to Dana Reyes at Contoso. Edit that contact on "
                                 "Contoso's client page instead: the import only adds"),
        ("Contacts", 5, "Email", "lee@fabrikam.example is also on row 4 of this sheet"),
        ("Assignments", 3, "Start date", "jane Test already has an assignment at Contoso from 2026-08-03. Edit it on "
                                         "Billing › Assignments and POs instead: the import only adds"),
        ("POs", 3, "PO number", "Contoso already has PO 4500-1. Amend it on its PO card (Billing › Assignments and "
                                "POs) instead: the import only adds"),
    ]


def test_people_must_already_have_employee_accounts(client: TestClient, admin_headers: dict) -> None:
    make_admin(client, admin_headers, "boss@x.com")
    data = _book(client, admin_headers,
                 Clients=[{"Name": "Contoso", "Type": "Client"}],
                 Assignments=[{"Employee email": "boss@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "Engagement type": "W2"}],
                 POs=[{"Client": "Contoso", "PO number": "1", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-08-03", "End date": "2026-12-31", "Employees": "ghost@x.com, boss@x.com"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Assignments", 3, "Employee email", "boss@x.com is an admin account, not an employee"),
        ("POs", 3, "Employees", "No account with the email ghost@x.com. Add the person on Admin › Users first: the "
                                "import never creates accounts"),
        ("POs", 3, "Employees", "boss@x.com is an admin account, not an employee"),
    ]


# ---------------------------------------------------------------- clients: chains and likely duplicates
def test_works_through_takes_any_row_order_and_loops_are_refused(client: TestClient, admin_headers: dict) -> None:
    _party(client, admin_headers, "Prime Co", "prime_vendor")
    data = _book(client, admin_headers, Clients=[
        {"Name": "A", "Type": "Client", "Works through": "B"},
        {"Name": "B", "Type": "Prime vendor", "Works through": "C"},
        {"Name": "C", "Type": "Prime vendor", "Works through": "A"},
        {"Name": "D", "Type": "Client", "Works through": "A"},
        {"Name": "E", "Type": "Client", "Works through": "E"},
        {"Name": "F", "Type": "Client", "Works through": "Prime Co"},
        {"Name": "G", "Type": "Client", "Works through": "Nowhere"},
    ])
    preview = _preview(client, admin_headers, data)
    assert _errors(preview) == [
        ("Clients", 7, "Works through", "A client can't work through itself"),
        ("Clients", 3, "Works through", "Works through makes a loop: A → B → C → A"),
        ("Clients", 4, "Works through", "Works through makes a loop: B → C → A → B"),
        ("Clients", 5, "Works through", "Works through makes a loop: C → A → B → C"),
        ("Clients", 6, "Works through", "It works through a client that is in a loop on this sheet"),
        ("Clients", 9, "Works through", "No client called Nowhere on the Clients sheet or in the app."),
    ]
    assert [c["label"] for c in preview["created"]] == ["F (client), works through Prime Co"]


def test_likely_duplicate_clients_are_a_warning_only(client: TestClient, admin_headers: dict) -> None:
    _party(client, admin_headers, "Contoso Inc.")
    data = _book(client, admin_headers, Clients=[{"Name": "Contoso, LLC", "Type": "Client"},
                                                 {"Name": "Fabrikam Ltd", "Type": "Client"},
                                                 {"Name": "Fabrikum", "Type": "Client"},
                                                 {"Name": "Northwind", "Type": "Client"}])
    preview = _preview(client, admin_headers, data)
    assert preview["errors"] == []
    assert [(w["row"], w["message"]) for w in preview["warnings"]] == [
        (3, "Looks like Contoso Inc.: check it isn't the same client under another name"),
        (5, "Looks like Fabrikam Ltd: check it isn't the same client under another name")]
    assert _confirm(client, admin_headers, data, preview["preview_token"]).status_code == 200
    assert len(_parties(client, admin_headers)) == 5


def test_an_unknown_client_suggests_a_similar_name(client: TestClient, admin_headers: dict) -> None:
    _party(client, admin_headers, "Contoso Ltd")
    data = _book(client, admin_headers, Contacts=[{"Client": "Contoso LLC", "Name": "Dana"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Contacts", 3, "Client", "No client called Contoso LLC on the Clients sheet or in the app. "
                                  "Did you mean Contoso Ltd?")]


def test_the_profile_helper_flags_similar_names_but_merges_only_exact_ones(client: TestClient,
                                                                            admin_headers: dict) -> None:
    _party(client, admin_headers, "Contoso Inc")
    jane, _ = make_user(client, admin_headers, "jane@x.com")
    sam, _ = make_user(client, admin_headers, "sam@x.com")
    assert _profile(client, admin_headers, jane, "jane@x.com", client_name="Contoso LLC",
                    assignment_start="2026-09-01").status_code == 200
    assert _profile(client, admin_headers, sam, "sam@x.com", client_name="contoso inc",
                    assignment_start="2026-09-01").status_code == 200
    preview = client.post(f"{ADMIN}/profile-clients/preview", headers=admin_headers).json()
    assert [(p["name"], p["new"], p["looks_like"]) for p in preview["parties"]] == [
        ("Contoso LLC", True, ["Contoso Inc"]), ("Contoso Inc", False, [])]


# ---------------------------------------------------------------- contacts: recipients
def test_a_default_recipient_needs_an_email(client: TestClient, admin_headers: dict) -> None:
    _party(client, admin_headers, "Contoso")
    data = _book(client, admin_headers, Contacts=[{"Client": "Contoso", "Name": "Dana", "PO requests": "To",
                                                   "Payment reminders": "CC"},
                                                  {"Client": "Contoso", "Name": "Lee", "Invoices": "BCC"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Contacts", 3, "PO requests", "A default recipient needs an email"),
        ("Contacts", 3, "Payment reminders", "A default recipient needs an email"),
        ("Contacts", 4, "Invoices", "Pick one of: To, CC"),
    ]


def test_a_staff_email_on_the_internal_bcc_list_is_refused_as_a_contact(client: TestClient,
                                                                         admin_headers: dict) -> None:
    make_user(client, admin_headers, "ops@x.com")
    assert client.put(f"{ADMIN}/internal-bcc", headers=admin_headers, json={"emails": ["ops@x.com"]}).status_code == 200
    _party(client, admin_headers, "Contoso")
    data = _book(client, admin_headers, Contacts=[{"Client": "Contoso", "Name": "Ops", "Email": "ops@x.com"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Contacts", 3, "", "ops@x.com is on your internal BCC list, so it can't be a client contact")]


# ---------------------------------------------------------------- assignments
def test_assignment_rules_are_the_screens_rules(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "jane@x.com")
    _party(client, admin_headers, "Contoso")
    _party(client, admin_headers, "Prime Co", "prime_vendor")
    data = _book(client, admin_headers, Assignments=[
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-03", "Engagement type": "C2C"},
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-04", "Engagement type": "W2",
         "Pay-to sub-vendor": "Prime Co"},
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-05", "Engagement type": "C2C",
         "Pay-to sub-vendor": "Prime Co"},
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-06", "End date": "2026-08-01",
         "Engagement type": "W2"},
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-07", "Engagement type": "W2",
         "Rate from": "2026-09-01"},
        {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-08"},
    ])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Assignments", 3, "", "A C2C assignment needs the sub-vendor that is paid for the work"),
        ("Assignments", 4, "", "Only a C2C assignment has a pay-to sub-vendor"),
        ("Assignments", 5, "", "Prime Co isn't a sub-vendor. Pick the sub-vendor that is paid for the work"),
        ("Assignments", 6, "End date", "The end date can't be before the start date"),
        ("Assignments", 7, "Rate from", "Enter the bill rate too, or leave Rate from blank"),
        ("Assignments", 8, "Engagement type", "Enter the engagement type"),
    ]


# ---------------------------------------------------------------- POs
def test_po_people_by_email_and_assignment_start_only_when_ambiguous(client: TestClient, admin_headers: dict) -> None:
    jane, _ = make_user(client, admin_headers, "jane@x.com")
    sam, _ = make_user(client, admin_headers, "sam@x.com")
    data = _book(client, admin_headers,
                 Clients=[{"Name": "Contoso", "Type": "Client"}],
                 Assignments=[{"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "Engagement type": "W2"},
                              {"Employee email": "jane@x.com", "Client": "Contoso", "Start date": "2026-10-01",
                               "Engagement type": "1099"},
                              {"Employee email": "sam@x.com", "Client": "Contoso", "Start date": "2026-08-03",
                               "End date": "2026-08-31", "Engagement type": "W2"}],
                 POs=[{"Client": "Contoso", "PO number": "A", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-08-03", "End date": "2026-12-31", "Employees": "jane@x.com"},
                      {"Client": "Contoso", "PO number": "B", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-09-01", "End date": "2026-12-31", "Employees": "jane@x.com; sam@x.com"},
                      {"Client": "Contoso", "PO number": "C", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-08-03", "End date": "2026-12-31", "Employees": "jane@x.com",
                       "Assignment start": "2026-09-15"},
                      {"Client": "Contoso", "PO number": "D", "Cap type": "Hours", "Cap hours": 10,
                       "Start date": "2026-08-03", "End date": "2026-12-31", "Employees": "Jane@x.com, sam@x.com",
                       "Assignment start": "2026-10-01"}])
    preview = _preview(client, admin_headers, data)
    assert _errors(preview) == [
        ("POs", 3, "Assignment start", "jane Test has 2 assignments at Contoso during this PO (starting 2026-08-03, "
                                       "2026-10-01): enter the start date of the one to use"),
        ("POs", 4, "Assignment start", "jane Test has 2 assignments at Contoso during this PO (starting 2026-08-03, "
                                       "2026-10-01): enter the start date of the one to use"),
        ("POs", 4, "Employees", "sam Test has no assignment at Contoso during this PO's dates: add it on the "
                                "Assignments sheet"),
        ("POs", 5, "Assignment start", "jane Test has no assignment at Contoso starting 2026-09-15"),
    ]
    # D: Assignment start picks Jane's second assignment; Sam has only one, so it is used as is
    assert preview["created"][-1]["label"] == "PO D at Contoso, 2026-08-03 to 2026-12-31: 2 people"


def test_pos_of_one_assignment_never_overlap_in_the_app_or_the_workbook(client: TestClient,
                                                                        admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")["id"]
    a = client.post(f"{ADMIN}/assignments", headers=admin_headers, json={
        "engagement_type": "w2", "user_id": uid, "party_id": party, "start_date": "2026-08-03"}).json()["id"]
    assert client.post(f"{ADMIN}/purchase-orders", headers=admin_headers, json={
        "party_id": party, "number": "OLD", "cap_type": "hours", "cap_minutes": 600, "start_date": "2026-08-03",
        "end_date": "2026-08-31", "assignment_ids": [a]}).status_code == 201
    po = {"Client": "Contoso", "Cap type": "Hours", "Cap hours": 10, "End date": "2026-12-31", "Employees": "jane@x.com"}
    data = _book(client, admin_headers, POs=[
        {**po, "PO number": "N1", "Start date": "2026-08-15"},
        {**po, "PO number": "N2", "Start date": "2026-09-01", "End date": "2026-10-31"},
        {**po, "PO number": "N3", "Start date": "2026-10-01"},
        {**po, "PO number": "N4", "Cap type": "Amount", "Cap hours": None, "Start date": "2026-11-01"},
        {**po, "PO number": "N5", "Start date": "2026-12-31", "End date": "2026-12-01"},
    ])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("POs", 3, "", "This assignment is already on PO OLD from 2026-08-03 to 2026-08-31. POs of one assignment "
                       "can't overlap"),
        ("POs", 5, "", "This assignment is already on PO N2 from 2026-09-01 to 2026-10-31. POs of one assignment "
                       "can't overlap"),
        ("POs", 6, "", "Enter the PO's cap amount"),
        ("POs", 7, "", "The PO can't end before it starts"),
    ]


def _cap_warning(client: TestClient, admin_headers: dict, **policy) -> list[str]:
    """A new PO capped at 10 h on an assignment that already has 16 approved hours."""
    uid, h = make_worker(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso", **policy)
    a = _assign(client, admin_headers, uid, party, rate=5000, start="2026-08-01")
    _work(client, admin_headers, h, a, WEEKS[0], 8, 8)
    start = WEEKS[0].isoformat()
    data = _book(client, admin_headers, POs=[{"Client": "Contoso", "PO number": "P1", "Cap type": "Hours",
                                              "Cap hours": 10, "Start date": start, "End date": "2026-12-31",
                                              "Employees": "u@x.com", "Rate": 50}])
    preview = _preview(client, admin_headers, data)
    assert preview["errors"] == [] and preview["preview_token"]  # a warning never blocks
    return [w["message"] for w in preview["warnings"]]


def test_a_cap_below_used_hours_warns_that_they_are_held(client: TestClient, admin_headers: dict) -> None:
    assert _cap_warning(client, admin_headers) == [
        "16 h already used exceed this cap; 6 h will be held until the PO is amended"]


def test_a_cap_below_used_hours_under_block_warns_they_cant_be_confirmed_or_invoiced(client: TestClient,
                                                                                     admin_headers: dict) -> None:
    assert _cap_warning(client, admin_headers, overrun_behavior="block") == [
        "16 h already used exceed this cap; 6 h can't be client-confirmed or invoiced until the PO is amended"]


def test_po_terms_and_rate_differences_are_warnings(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")["id"]
    _assign(client, admin_headers, uid, party, rate=5000, start="2026-08-01")
    data = _book(client, admin_headers, POs=[{"Client": "Contoso", "PO number": "P1", "Cap type": "Hours",
                                              "Cap hours": 100, "Start date": "2026-08-01", "End date": "2026-12-31",
                                              "Employees": "jane@x.com", "Rate": 55, "Net terms (days)": 45}])
    warnings = [w["message"] for w in _preview(client, admin_headers, data)["warnings"]]
    assert warnings == [
        "The PO says Net 45; the client's policy is Net 30. Resolve it on the PO card before invoicing",
        "The PO says $55.00/h; jane Test bill rate is $50.00/h. Resolve it on the PO card before invoicing"]


# ---------------------------------------------------------------- confirm
def test_confirm_is_refused_when_the_file_or_the_app_changed_since_the_preview(client: TestClient,
                                                                              admin_headers: dict) -> None:
    data = _book(client, admin_headers, Clients=[{"Name": "Contoso", "Type": "Client"}])
    other = _book(client, admin_headers, Clients=[{"Name": "Fabrikam", "Type": "Client"}])
    token = _preview(client, admin_headers, data)["preview_token"]
    stale = "The workbook or the app changed since the preview. Preview it again before confirming"
    r = _confirm(client, admin_headers, other, token)
    assert (r.status_code, r.json()["detail"]) == (409, stale)
    _party(client, admin_headers, "Contoso Ltd")  # now the same file would also warn: a different result
    r = _confirm(client, admin_headers, data, token)
    assert (r.status_code, r.json()["detail"]) == (409, stale)
    assert set(_parties(client, admin_headers)) == {"Contoso Ltd"}
    token = _preview(client, admin_headers, data)["preview_token"]
    assert _confirm(client, admin_headers, data, token).status_code == 200


def test_another_companys_clients_and_people_are_never_found(client: TestClient, admin_headers: dict) -> None:
    make_company("acme", "boss@acme.example")
    acme = login(client, "boss@acme.example", OTHER_PASSWORD)
    make_user(client, acme, "worker@acme.example")
    _party(client, acme, "Acme Client")
    data = _book(client, admin_headers,
                 Contacts=[{"Client": "Acme Client", "Name": "Dana"}],
                 Assignments=[{"Employee email": "worker@acme.example", "Client": "Acme Client",
                               "Start date": "2026-08-03", "Engagement type": "W2"}])
    assert _errors(_preview(client, admin_headers, data)) == [
        ("Contacts", 3, "Client", "No client called Acme Client on the Clients sheet or in the app."),
        ("Assignments", 3, "Employee email", "No account with the email worker@acme.example. Add the person on "
                                             "Admin › Users first: the import never creates accounts"),
    ]
    # and the same name may be created in this company: names are unique per company only
    data = _book(client, admin_headers, Clients=[{"Name": "Acme Client", "Type": "Client"}])
    preview = _preview(client, admin_headers, data)
    assert preview["errors"] == [] and preview["warnings"] == []
    assert _confirm(client, admin_headers, data, preview["preview_token"]).status_code == 200
    assert set(_parties(client, acme)) == {"Acme Client"} and set(_parties(client, admin_headers)) == {"Acme Client"}
