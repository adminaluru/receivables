"""The policy store (Phase 2, P2-01 … P2-03): versioned, sparse, immutable rules per company, client
and assignment; resolution as of a date with sources; who may change what; audit; isolation.

"Today" is pinned to 2026-10-28 (the company's time zone) so the date rules are tested exactly."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from tests.conftest import make_admin, make_user
from tests.test_clients import _party
from tests.test_companies import acme  # noqa: F401  (fixture)

TODAY = date(2026, 10, 28)
BASE = "/api/admin/policies"


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import policies
    monkeypatch.setattr(policies, "company_today", lambda db, company_id: TODAY)


def _save(client: TestClient, headers: dict, path: str, effective_from: str, changes: dict | None = None,
          reset: list[str] | None = None, reason: str = "Contract terms"):
    return client.post(f"{BASE}/{path}/versions", headers=headers, json={
        "effective_from": effective_from, "reason": reason, "changes": changes or {}, "reset": reset or []})


def _ok(response) -> dict:
    assert response.status_code == 201, response.text
    return response.json()


def _values(detail: dict) -> dict:
    return {v["name"]: (v["value"], v["source"]) for v in detail["values"]}


def _get(client: TestClient, headers: dict, path: str, as_of: str | None = None) -> dict:
    r = client.get(f"{BASE}/{path}", headers=headers, params={"as_of": as_of} if as_of else {})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- dates and versions
def test_only_a_scopes_first_version_may_start_in_the_past(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    path = f"parties/{party['id']}"
    _ok(_save(client, admin_headers, path, "2025-03-01", {"payment_terms_days": 45}))  # onboarding history
    r = _save(client, admin_headers, path, "2026-10-27", {"payment_terms_days": 60})
    assert r.status_code == 400 and "today or later" in r.text
    _ok(_save(client, admin_headers, path, "2026-10-28", {"payment_terms_days": 60}))  # today is fine


def test_net_terms_change_keeps_earlier_invoices_on_the_old_terms(client: TestClient, admin_headers: dict) -> None:
    """Net 30 changed to Net 45 effective 2026-12-01: an invoice dated 2026-11-20 keeps Net 30."""
    _ok(_save(client, admin_headers, "company", "2026-01-01", {"payment_terms_days": 30}))
    v2 = _ok(_save(client, admin_headers, "company", "2026-12-01", {"payment_terms_days": 45}))
    assert _values(_get(client, admin_headers, "company", "2026-11-20"))["payment_terms_days"] == (30, "company")
    assert _values(_get(client, admin_headers, "company", "2026-12-01"))["payment_terms_days"] == (45, "company")
    assert [(v["version"], v["status"]) for v in v2["versions"]] == [(2, "scheduled"), (1, "in_force")]


def test_a_future_version_can_be_replaced_before_it_starts(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    path = f"parties/{party['id']}"
    _ok(_save(client, admin_headers, path, "2026-01-01", {"payment_terms_days": 30}))
    _ok(_save(client, admin_headers, path, "2027-01-01", {"payment_terms_days": 60}))
    # An earlier start replaces the scheduled v2: its Net 60 never takes effect.
    detail = _ok(_save(client, admin_headers, path, "2026-12-01", {"overtime_billable": False}))
    assert [(v["version"], v["status"], v["replaced_by_version"]) for v in detail["versions"]] == [
        (3, "scheduled", None), (2, "replaced", 3), (1, "in_force", None)]
    later = _values(_get(client, admin_headers, path, "2027-02-01"))
    assert (later["payment_terms_days"], later["overtime_billable"]) == ((30, "party"), (False, "party"))


def test_editing_a_scheduled_version_builds_on_it(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    path = f"parties/{party['id']}"
    _ok(_save(client, admin_headers, path, "2026-01-01", {"payment_terms_days": 30}))
    _ok(_save(client, admin_headers, path, "2027-01-01", {"payment_terms_days": 60}))
    detail = _ok(_save(client, admin_headers, path, "2027-01-01", {"invoice_frequency": "weekly"}))  # same day
    assert detail["versions"][0]["values"] == {"payment_terms_days": 60, "invoice_frequency": "weekly"}
    assert detail["versions"][1]["status"] == "replaced"


def test_changing_one_field_never_drops_the_others(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    path = f"parties/{party['id']}"
    _ok(_save(client, admin_headers, path, "2026-01-01",
              {"payment_terms_days": 45, "invoice_frequency": "weekly", "submission_window_days": 30}))
    detail = _ok(_save(client, admin_headers, path, "2026-11-01", {"overtime_billable": False}))
    assert detail["versions"][0]["values"] == {"payment_terms_days": 45, "invoice_frequency": "weekly",
                                               "submission_window_days": 30, "overtime_billable": False}


def test_reset_to_inherited_is_explicit(client: TestClient, admin_headers: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    path = f"parties/{party['id']}"
    _ok(_save(client, admin_headers, "company", "2026-01-01", {"payment_terms_days": 30}))
    _ok(_save(client, admin_headers, path, "2026-01-01", {"payment_terms_days": 45, "overtime_billable": False}))
    detail = _ok(_save(client, admin_headers, path, "2026-11-01", reset=["payment_terms_days"]))
    assert detail["versions"][0]["values"] == {"overtime_billable": False}
    assert _values(_get(client, admin_headers, path, "2026-11-01"))["payment_terms_days"] == (30, "company")

    assert _save(client, admin_headers, path, "2026-11-02", reset=["payment_terms_days"]).status_code == 400  # not set
    r = _save(client, admin_headers, path, "2026-11-02", {"overtime_billable": True}, reset=["overtime_billable"])
    assert r.status_code == 400
    assert _save(client, admin_headers, path, "2026-11-02", {"overtime_billable": False}).status_code == 400  # no change


# ---------------------------------------------------------------- precedence
def test_the_most_specific_level_wins(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    a = client.post("/api/admin/assignments", headers=admin_headers,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party["id"], "start_date": "2026-01-01"}).json()
    company = _ok(_save(client, admin_headers, "company", "2026-01-01", {"overtime_weekly_threshold_hours": "37.5"}))
    p = _ok(_save(client, admin_headers, f"parties/{party['id']}", "2026-01-01",
                  {"overtime_multiplier": "1.75", "overtime_weekly_threshold_hours": "45"}))
    asg = _ok(_save(client, admin_headers, f"assignments/{a['id']}", "2026-01-01", {"overtime_multiplier": "2"}))

    values = _values(asg)
    assert values["overtime_multiplier"] == ("2", "assignment")
    assert values["overtime_weekly_threshold_hours"] == ("45", "party")
    assert values["payment_terms_days"] == (30, "default")
    assert asg["version_ids"] == {"company": company["versions"][0]["id"], "party": p["versions"][0]["id"],
                                  "assignment": asg["versions"][0]["id"]}
    party_values = _values(_get(client, admin_headers, f"parties/{party['id']}"))
    assert party_values["overtime_multiplier"] == ("1.75", "party")
    company_values = _values(_get(client, admin_headers, "company"))
    assert company_values["overtime_weekly_threshold_hours"] == ("37.5", "company")
    assert company_values["overtime_multiplier"] == ("1.5", "default")


def test_the_engine_reads_exact_types(client: TestClient, admin_headers: dict) -> None:
    from decimal import Decimal
    from app.db import session_factory
    from app.policy.resolve import resolve_policy
    from app.tenancy import mark_request, scope_to_company
    party = _party(client, admin_headers, "Contoso")
    _ok(_save(client, admin_headers, f"parties/{party['id']}", "2026-01-01",
              {"overtime_multiplier": "1.5", "invoice_frequency": "biweekly", "period_anchor_date": "2026-01-04"}))
    with session_factory()() as db:
        company_id = db.execute(text("SELECT company_id FROM parties WHERE id = :id"), {"id": party["id"]}).scalar_one()
    with session_factory()() as db:
        mark_request(db)
        scope_to_company(db, company_id)
        resolved = resolve_policy(db, party_id=party["id"], as_of=TODAY)
    assert resolved.get("overtime_multiplier") == Decimal("1.5")
    assert resolved.get("period_anchor_date") == date(2026, 1, 4)
    assert resolved.get("payment_terms_days") == 30


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("changes", [
    {"no_such_field": 1},
    {"payment_terms_days": "30"},             # wrong type
    {"payment_terms_days": -1},               # out of range
    {"overtime_multiplier": 1.5},             # a float: decimals travel as text
    {"invoice_frequency": "fortnightly"},
    {"invoice_frequency": "biweekly"},        # needs period_anchor_date
    {"submission_channel": "portal"},         # needs portal_name
    {"missed_window_effect": "void"},         # needs submission_window_days
    {"billable_expense_categories": ["Pizza"]},
    {"overtime_weekly_threshold_hours": "40.33"},  # not a whole number of minutes
])
def test_bad_party_values_are_refused(client: TestClient, admin_headers: dict, changes: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    assert _save(client, admin_headers, f"parties/{party['id']}", "2026-01-01", changes).status_code == 400


@pytest.mark.parametrize("fmt, ok", [
    ("INV-{YYYY}-{seq}", True), ("KT/{YYYY}/{seq:4}", True), ("INV-{seq}", False), ("{YYYY}", False),
    ("INV-{YYYY}-{seq}-{seq}", False), ("INV {YYYY} {seq}", False), ("INV-{YY}-{seq}", False),
])
def test_invoice_number_format(client: TestClient, admin_headers: dict, fmt: str, ok: bool) -> None:
    r = _save(client, admin_headers, "company", "2026-01-01", {"invoice_number_format": fmt})
    assert (r.status_code == 201) is ok, r.text


def test_fields_are_set_only_at_their_levels(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    a = client.post("/api/admin/assignments", headers=admin_headers,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party["id"], "start_date": "2026-01-01"}).json()
    assert _save(client, admin_headers, f"assignments/{a['id']}", "2026-01-01", {"payment_terms_days": 45}).status_code == 400
    assert _save(client, admin_headers, "company", "2026-01-01", {"overtime_multiplier": "2"}).status_code == 400
    assert _save(client, admin_headers, f"parties/{party['id']}", "2026-01-01",
                 {"invoice_number_format": "X-{YYYY}-{seq}"}).status_code == 400
    assert _save(client, admin_headers, "company", "2026-01-01", {"payment_terms_days": 45}, reason="  ").status_code == 400


def test_the_registry_describes_every_field(client: TestClient, admin_headers: dict) -> None:
    fields = {f["name"]: f for f in client.get(f"{BASE}/fields", headers=admin_headers).json()}
    assert len(fields) == 38
    assert fields["escalation_after_days"]["default"] == 2 and fields["escalation_after_days"]["levels"] == ["company", "party"]
    assert fields["authorised_approvers"]["retired"] and not fields["payment_terms_days"]["retired"]
    assert fields["overtime_multiplier"]["levels"] == ["party", "assignment"]
    assert fields["unbilled_aging_alert_days"]["default"] == [30, 60, 90]
    assert fields["submission_window_days"]["nullable"] is True
    assert fields["deadline_warning_days"]["default"] == 7 and fields["po_end_warning_days"]["default"] == 14
    for name in ("deadline_warning_days", "po_end_warning_days"):
        assert fields[name]["levels"] == ["company", "party"] and fields[name]["group"] == "alerts_agents"


# ---------------------------------------------------------------- Deadline guard lead times (Step 7)
@pytest.mark.parametrize(("changes", "ok"), [
    ({"deadline_warning_days": 2}, True),
    ({"deadline_warning_days": 1}, False),   # would merge with the 1-day step
    ({"deadline_warning_days": 0}, False),
    ({"po_end_warning_days": 1}, True),
    ({"po_end_warning_days": 0}, False),
])
def test_deadline_warning_days_is_at_least_2(client: TestClient, admin_headers: dict, changes: dict, ok: bool) -> None:
    party = _party(client, admin_headers, "Contoso")
    for path in ("company", f"parties/{party['id']}"):
        r = _save(client, admin_headers, path, "2026-01-01", changes)
        assert (r.status_code == 201) is ok, r.text


def test_a_clients_lead_times_override_the_companys(client: TestClient, admin_headers: dict) -> None:
    contoso, fabrikam = _party(client, admin_headers, "Contoso"), _party(client, admin_headers, "Fabrikam")
    _ok(_save(client, admin_headers, "company", "2026-01-01", {"deadline_warning_days": 10}))
    _ok(_save(client, admin_headers, f"parties/{contoso['id']}", "2026-01-01",
              {"deadline_warning_days": 3, "po_end_warning_days": 30}))
    mine = _values(_get(client, admin_headers, f"parties/{contoso['id']}"))
    assert mine["deadline_warning_days"] == (3, "party") and mine["po_end_warning_days"] == (30, "party")
    other = _values(_get(client, admin_headers, f"parties/{fabrikam['id']}"))
    assert other["deadline_warning_days"] == (10, "company") and other["po_end_warning_days"] == (14, "default")


# ---------------------------------------------------------------- immutability
def test_the_database_refuses_to_change_or_delete_a_version(client: TestClient, admin_headers: dict) -> None:
    from app.db import admin_engine
    _ok(_save(client, admin_headers, "company", "2026-01-01", {"payment_terms_days": 30}))
    for sql in ("UPDATE policy_versions SET reason = 'edited'", "DELETE FROM policy_versions"):
        with pytest.raises(DatabaseError, match="append-only"), admin_engine() as engine, engine.begin() as conn:
            conn.execute(text(sql))
    assert _get(client, admin_headers, "company")["versions"][0]["reason"] == "Contract terms"


# ---------------------------------------------------------------- permissions and audit
def test_only_the_owner_changes_company_policy(client: TestClient, admin_headers: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    party = _party(client, admin_headers, "Contoso")
    assert _save(client, ops, "company", "2026-01-01", {"payment_terms_days": 45}).status_code == 403
    assert _get(client, ops, "company")["can_edit"] is False
    assert _get(client, admin_headers, "company")["can_edit"] is True
    _ok(_save(client, ops, f"parties/{party['id']}", "2026-01-01", {"payment_terms_days": 45}))


def test_regular_users_cant_see_policies(client: TestClient, admin_headers: dict) -> None:
    _, jane = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    for path in ("fields", "scopes", "company", f"parties/{party['id']}"):
        assert client.get(f"{BASE}/{path}", headers=jane).status_code == 403, path
    assert _save(client, jane, f"parties/{party['id']}", "2026-01-01", {"payment_terms_days": 45}).status_code == 403


def test_every_change_is_audited_for_the_owner_and_admins(client: TestClient, admin_headers: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    party = _party(client, admin_headers, "Contoso")
    _ok(_save(client, ops, f"parties/{party['id']}", "2026-01-01", {"payment_terms_days": 45}, reason="MSA signed"))
    _ok(_save(client, ops, f"parties/{party['id']}", "2026-11-01", {"payment_terms_days": 60}))
    for headers in (admin_headers, ops):
        entries = [e for e in client.get("/api/admin/audit", headers=headers).json() if e["target_role"] == "policy"]
        assert [(e["action"], e["target_email"], e["actor_email"]) for e in entries] == \
            [("policy_version_created", "Client: Contoso", "ops@x.com")] * 2
        assert entries[0]["changes"]["set"] == {"payment_terms_days": [45, 60]}
        assert entries[1]["changes"]["reason"] == "MSA signed"


# ---------------------------------------------------------------- policy history is never deleted
def test_an_employee_with_policy_history_cant_be_deleted(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    a = client.post("/api/admin/assignments", headers=admin_headers,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party["id"], "start_date": "2026-01-01"}).json()
    _ok(_save(client, admin_headers, f"assignments/{a['id']}", "2026-01-01", {"overtime_billable": False}))
    assert client.patch(f"/api/admin/users/{uid}/active", headers=admin_headers,
                        json={"is_active": False}).status_code == 200
    r = client.request("DELETE", f"/api/admin/users/{uid}", headers=admin_headers, json={"confirm_email": "jane@x.com"})
    assert r.status_code == 409 and "deactivated" in r.text
    # nor can the assignment move to another person or client
    other = _party(client, admin_headers, "Fabrikam")
    r = client.put(f"/api/admin/assignments/{a['id']}", headers=admin_headers,
                   json={"engagement_type": "w2", "user_id": uid, "party_id": other["id"], "start_date": "2026-01-01"})
    assert r.status_code == 409
    r = client.put(f"/api/admin/assignments/{a['id']}", headers=admin_headers,  # ending it is fine
                   json={"engagement_type": "w2", "user_id": uid, "party_id": party["id"], "start_date": "2026-01-01", "end_date": "2026-10-31"})
    assert r.status_code == 200


# ---------------------------------------------------------------- scopes and isolation
def test_scopes_list_every_level_with_a_summary(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    a = client.post("/api/admin/assignments", headers=admin_headers,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party["id"], "start_date": "2026-01-01"}).json()
    _ok(_save(client, admin_headers, f"parties/{party['id']}", "2026-01-01",
              {"payment_terms_days": 45, "terms_counted_from": "receipt_date", "submission_window_days": 30,
               "missed_window_effect": "void"}))
    _ok(_save(client, admin_headers, f"assignments/{a['id']}", "2026-01-01", {"overtime_multiplier": "2"}))
    _ok(_save(client, admin_headers, "company", "2027-01-01", {"payment_terms_days": 30}))  # first: any date
    scopes = client.get(f"{BASE}/scopes", headers=admin_headers).json()
    assert scopes["company"]["summary"] == "Net 30 · OT after 40 h · PO required"
    assert (scopes["company"]["version"], scopes["company"]["scheduled_from"]) == (None, "2027-01-01")
    [p] = scopes["parties"]
    assert p["summary"] == "Net 45 from receipt · invoiced monthly · 30-day window, voids · OT billable"
    assert [(x["label"], x["summary"]) for x in p["assignments"]] == [("jane Test", "OT ×2")]


def test_another_companys_policies_are_invisible(client: TestClient, admin_headers: dict, acme: dict) -> None:
    party = _party(client, admin_headers, "Contoso")
    _ok(_save(client, admin_headers, f"parties/{party['id']}", "2026-01-01", {"payment_terms_days": 45}))
    assert client.get(f"{BASE}/parties/{party['id']}", headers=acme["owner"]).status_code == 404
    assert _save(client, acme["owner"], f"parties/{party['id']}", "2026-11-01",
                 {"payment_terms_days": 60}).status_code == 404
    assert client.get(f"{BASE}/scopes", headers=acme["owner"]).json()["parties"] == []
    assert _values(_get(client, acme["owner"], "company"))["payment_terms_days"] == (30, "default")
