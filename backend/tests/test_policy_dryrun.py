"""The dry run (Phase 2, P2-05): what a policy change would do to open items, before it is saved.

"Today" is pinned to 2026-10-28. Open items are billing periods that ended in the last 120 days
with approved hours, so September 2026 is open and October is not (it hasn't ended)."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_admin, make_user, make_worker
from tests.test_clients import _party
from tests.test_policies import BASE, TODAY, _ok, _save, pinned_today  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import _attach
from tests.test_timesheets import _week

SEP_13, SEP_27 = date(2026, 9, 13), date(2026, 9, 27)


def _approved_week(client: TestClient, admin: dict, h: dict, week_start: date, hours: list[float],
                   approve: bool = True) -> None:
    assert client.put("/api/timesheets/weekly", headers=h, json=_week(hours, week_start)).status_code == 200
    _attach(client, h, week=week_start)
    r = client.post(f"/api/timesheets/{week_start}/submit", headers=h)
    assert r.status_code == 200, r.text
    if approve:
        sid = r.json()["submissions"][-1]["id"]
        assert client.post(f"/api/admin/timesheets/{sid}/approve", headers=admin).status_code == 200


def _assign(client: TestClient, admin: dict, uid: int, party_id: int, start: str = "2026-09-01") -> int:
    r = client.post("/api/admin/assignments", headers=admin, json={"engagement_type": "w2", "user_id": uid, "party_id": party_id, "start_date": start})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture()
def jane(client: TestClient, admin_headers: dict) -> dict:
    """Jane on Contoso since Sep 1. Approved: Sep 13–19, 10 h a day Mon–Fri (40 h + 10 h overtime),
    and Sep 27 – Oct 3, 10 h a day Mon–Fri (September gets Mon–Wed: 30 h regular)."""
    uid, h = make_worker(client, admin_headers, "jane@x.com")
    party = _party(client, admin_headers, "Contoso")
    assignment = _assign(client, admin_headers, uid, party["id"])
    _approved_week(client, admin_headers, h, SEP_13, [0, 10, 10, 10, 10, 10])
    _approved_week(client, admin_headers, h, SEP_27, [0, 10, 10, 10, 10, 10])
    return {"uid": uid, "h": h, "party": party, "assignment": assignment, "path": f"parties/{party['id']}"}


def _preview(client: TestClient, headers: dict, path: str, effective_from: str = "2026-10-28",
             changes: dict | None = None, reset: list[str] | None = None):
    return client.post(f"{BASE}/{path}/preview", headers=headers,
                       json={"effective_from": effective_from, "changes": changes or {}, "reset": reset or []})


def _run(client: TestClient, headers: dict, path: str, **kw) -> dict:
    r = _preview(client, headers, path, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def _facts(item: dict) -> dict:
    return {c["field"]: (c["before"], c["after"]) for c in item["changes"]}


def test_net_30_to_45_shows_the_due_date_moving_and_saves_the_same(client: TestClient, admin_headers: dict,
                                                                     jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})
    assert (preview["evaluated_on"], preview["due_date_label"]) == ("2026-10-28", "Due date if invoiced on Oct 28, 2026")
    assert [(c["name"], c["before"], c["after"], c["before_source"], c["after_source"]) for c in preview["changes"]] == \
        [("payment_terms_days", 30, 45, "default", "party")]
    assert (preview["open_items"], preview["affected_items"], preview["approximate_items"]) == (1, 1, 0)
    [item] = preview["items"]
    assert (item["period_start"], item["period_end"], item["person"], item["client"]) == \
        ("2026-09-01", "2026-09-30", "jane Test", "Contoso")
    assert _facts(item) == {"due": ("2026-11-27", "2026-12-12")}
    assert preview["hours_before"] == preview["hours_after"] == {
        "regular_minutes": 70 * 60, "overtime_minutes": 10 * 60, "holiday_minutes": 0, "time_off_minutes": 0}

    saved = client.post(f"{BASE}/{jane['path']}/versions", headers=admin_headers, json={
        "effective_from": "2026-10-28", "reason": "MSA", "changes": {"payment_terms_days": 45},
        "preview_token": preview["preview_token"]})
    assert saved.status_code == 201, saved.text
    assert saved.json()["versions"][0]["values"] == {"payment_terms_days": 45}


def test_a_stale_preview_is_refused(client: TestClient, admin_headers: dict, jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})
    _ok(_save(client, admin_headers, jane["path"], "2026-11-15", {"overtime_billable": False}))  # someone else
    r = client.post(f"{BASE}/{jane['path']}/versions", headers=admin_headers, json={
        "effective_from": "2026-10-28", "reason": "MSA", "changes": {"payment_terms_days": 45},
        "preview_token": preview["preview_token"]})
    assert r.status_code == 409
    assert r.json()["detail"] == "These rules changed since your preview. Preview again before confirming."


def test_a_new_version_at_any_level_feeding_the_preview_makes_it_stale(client: TestClient, admin_headers: dict,
                                                                       jane: dict) -> None:
    def confirm(token: int):
        return client.post(f"{BASE}/{jane['path']}/versions", headers=admin_headers, json={
            "effective_from": "2026-10-28", "reason": "MSA", "changes": {"payment_terms_days": 45},
            "preview_token": token})

    unrelated = _party(client, admin_headers, "Fabrikam")
    token = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})["preview_token"]
    _ok(_save(client, admin_headers, f"parties/{unrelated['id']}", "2026-01-01", {"payment_terms_days": 15}))
    assert _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})["preview_token"] == token

    _ok(_save(client, admin_headers, "company", "2026-01-01", {"payment_terms_days": 30}))  # the company level
    assert confirm(token).status_code == 409
    token = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})["preview_token"]
    _ok(_save(client, admin_headers, f"assignments/{jane['assignment']}", "2026-01-01", {"overtime_multiplier": "2"}))
    r = confirm(token)  # an assignment the change reaches
    assert r.status_code == 409
    assert r.json()["detail"] == "These rules changed since your preview. Preview again before confirming."
    token = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})["preview_token"]
    assert confirm(token).status_code == 201


def test_dropping_a_window_removes_the_deadline(client: TestClient, admin_headers: dict, jane: dict) -> None:
    _ok(_save(client, admin_headers, jane["path"], "2026-01-01",
              {"submission_window_days": 30, "missed_window_effect": "void"}))
    preview = _run(client, admin_headers, jane["path"], changes={"missed_window_effect": "none"},
                   reset=["submission_window_days"])
    assert _facts(preview["items"][0]) == {"deadline": ("2026-10-30", None), "voids": (True, False)}


def test_overtime_made_not_billable(client: TestClient, admin_headers: dict, jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], changes={"overtime_billable": False})
    assert _facts(preview["items"][0]) == {"overtime": (600, 0)}
    assert (preview["hours_before"]["overtime_minutes"], preview["hours_after"]["overtime_minutes"]) == (600, 0)


def test_a_change_starting_later_is_shown_as_invoiced_that_day(client: TestClient, admin_headers: dict, jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], effective_from="2026-12-01", changes={"payment_terms_days": 45})
    assert (preview["evaluated_on"], preview["due_date_label"]) == ("2026-12-01", "Due date if invoiced on Dec 1, 2026")
    assert _facts(preview["items"][0]) == {"due": ("2026-12-31", "2027-01-15")}
    assert any("starts on Dec 1, 2026" in n for n in preview["notes"])


def test_receipt_based_terms_show_as_text(client: TestClient, admin_headers: dict, jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], changes={"terms_counted_from": "receipt_date"})
    assert _facts(preview["items"][0]) == {"due": ("2026-11-27", "Net 30 from receipt")}


def test_overlapping_assignments_are_approximate_and_left_out_of_totals(client: TestClient, admin_headers: dict,
                                                                        jane: dict) -> None:
    other = _party(client, admin_headers, "Fabrikam")
    _assign(client, admin_headers, jane["uid"], other["id"], start="2026-09-20")
    preview = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})
    assert preview["approximate_items"] == 1 and preview["items"][0]["approximate"] is True
    assert preview["hours_before"] == preview["hours_after"] == {
        "regular_minutes": 0, "overtime_minutes": 0, "holiday_minutes": 0, "time_off_minutes": 0}
    assert any(n.startswith("Approximate: some hours have no client yet") for n in preview["notes"])


def test_only_ended_recent_periods_with_approved_hours_are_open(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "sam@x.com")
    party = _party(client, admin_headers, "Contoso")
    _assign(client, admin_headers, uid, party["id"], start="2026-05-01")
    _approved_week(client, admin_headers, h, date(2026, 5, 24), [0, 8, 8])            # May: ended > 120 days ago
    _approved_week(client, admin_headers, h, SEP_13, [0, 8, 8], approve=False)         # September: submitted only
    _approved_week(client, admin_headers, h, date(2026, 10, 18), [0, 8, 8])            # October: not ended
    preview = _run(client, admin_headers, f"parties/{party['id']}", changes={"payment_terms_days": 45})
    assert (preview["open_items"], preview["items"]) == (0, [])


def test_a_frequency_change_shows_old_and_new_periods(client: TestClient, admin_headers: dict, jane: dict) -> None:
    preview = _run(client, admin_headers, jane["path"], changes={"invoice_frequency": "weekly"})
    [change] = preview["period_changes"]
    assert change["before"] == ["2026-09-01..2026-09-30"]
    assert change["after"] == ["2026-09-13..2026-09-19", "2026-09-27..2026-10-03"]
    assert preview["hours_after"] == {  # weekly: Thu and Fri Oct 1–2 are in an ended week now
        "regular_minutes": 80 * 60, "overtime_minutes": 20 * 60, "holiday_minutes": 0, "time_off_minutes": 0}


def test_items_are_sorted_by_impact(client: TestClient, admin_headers: dict, jane: dict) -> None:
    uid, h = make_worker(client, admin_headers, "bob@x.com")
    _assign(client, admin_headers, uid, jane["party"]["id"])
    _approved_week(client, admin_headers, h, SEP_27, [0, 8, 8, 8])   # no overtime
    preview = _run(client, admin_headers, jane["path"], changes={"submission_window_days": 30, "overtime_billable": False})
    # Both get a deadline; only Jane loses billable overtime, so hers is listed first.
    assert [i["person"] for i in preview["items"]] == ["jane Test", "bob Test"]
    assert all(_facts(i)["deadline"] == (None, "2026-10-30") for i in preview["items"])


def test_the_list_is_capped_with_exact_counts(client: TestClient, admin_headers: dict, jane: dict,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    from app.policy import dryrun
    uid, h = make_worker(client, admin_headers, "bob@x.com")
    _assign(client, admin_headers, uid, jane["party"]["id"])
    _approved_week(client, admin_headers, h, SEP_27, [0, 8])
    monkeypatch.setattr(dryrun, "MAX_LISTED", 1)
    preview = _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})
    assert (preview["affected_items"], len(preview["items"])) == (2, 1)


def test_a_preview_saves_nothing(client: TestClient, admin_headers: dict, jane: dict) -> None:
    audit_before = len(client.get("/api/admin/audit", headers=admin_headers).json())
    _run(client, admin_headers, jane["path"], changes={"payment_terms_days": 45})
    detail = client.get(f"{BASE}/{jane['path']}", headers=admin_headers).json()
    assert detail["versions"] == []
    assert len(client.get("/api/admin/audit", headers=admin_headers).json()) == audit_before


def test_preview_checks_and_permissions_match_the_save(client: TestClient, admin_headers: dict, jane: dict) -> None:
    _, ops = make_admin(client, admin_headers, "ops@x.com")
    _, someone = make_user(client, admin_headers, "someone@x.com")
    assert _preview(client, ops, "company", changes={"payment_terms_days": 45}).status_code == 403
    assert _preview(client, someone, jane["path"], changes={"payment_terms_days": 45}).status_code == 403
    assert _preview(client, ops, jane["path"], changes={"payment_terms_days": 45}).status_code == 200
    assert _preview(client, admin_headers, jane["path"], changes={"no_such": 1}).status_code == 400
    assert _preview(client, admin_headers, jane["path"], changes={}).status_code == 400  # nothing changed
    _ok(_save(client, admin_headers, jane["path"], "2026-01-01", {"payment_terms_days": 45}))
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    assert _preview(client, admin_headers, jane["path"], effective_from=yesterday,
                    changes={"payment_terms_days": 60}).status_code == 400


def test_a_company_change_reaches_every_assignment(client: TestClient, admin_headers: dict, jane: dict) -> None:
    uid, h = make_worker(client, admin_headers, "bob@x.com")
    other = _party(client, admin_headers, "Fabrikam")
    _assign(client, admin_headers, uid, other["id"])
    _approved_week(client, admin_headers, h, SEP_27, [0, 8])
    preview = _run(client, admin_headers, "company", changes={"payment_terms_days": 60})
    assert sorted(i["client"] for i in preview["items"]) == ["Contoso", "Fabrikam"]
    # a client that sets its own terms is not affected
    _ok(_save(client, admin_headers, f"parties/{other['id']}", "2026-01-01", {"payment_terms_days": 15}))
    preview = _run(client, admin_headers, "company", changes={"payment_terms_days": 60})
    assert [i["client"] for i in preview["items"]] == ["Contoso"]
