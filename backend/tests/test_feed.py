"""The employee's notifications feed: every timesheet batch, week of expenses, advance and
pay-rate request, with its status and whose move it is."""
from fastapi.testclient import TestClient

from tests.conftest import FAKE_JPEG, make_user, make_worker
from tests.test_advances import ADMIN, _pay, _request
from tests.test_approvals import _confirm
from tests.test_timesheet_approvals import PNG, _attach, _save, _submit
from tests.test_timesheets import SUNDAY

FEED = "/api/feed"


def _by_key(client: TestClient, h: dict) -> dict[str, dict]:
    r = client.get(FEED, headers=h)
    assert r.status_code == 200, r.text
    return {i["key"]: i for i in r.json()}


def test_new_user_is_asked_to_request_pay_rates(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    feed = _by_key(client, h)
    assert list(feed) == ["pay-rates"]
    assert (feed["pay-rates"]["status"], feed["pay-rates"]["next_action"]) == ("missing", "you")

    client.put("/api/timesheets/rates", headers=h, json={"hourly_rate_cents": 2000, "overtime_rate_cents": 3000})
    assert _by_key(client, h)["pay-rates"]["next_action"] == "admin"


def test_timesheet_items_follow_the_approval_flow(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    assert _by_key(client, h) == {}  # approved rates and nothing logged: nothing to report

    _save(client, h, [0, 8, 8])
    draft = _by_key(client, h)[f"timesheet-draft-{SUNDAY}"]
    assert (draft["status"], draft["next_action"], draft["link"]) == ("draft", "you", f"/timesheets?week={SUNDAY}")

    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    feed = _by_key(client, h)
    assert f"timesheet-draft-{SUNDAY}" not in feed
    assert (feed[f"timesheet-{sub_id}"]["status"], feed[f"timesheet-{sub_id}"]["next_action"]) == ("submitted", "admin")
    assert feed[f"timesheet-{sub_id}"]["detail"] == "16h · $320.00"

    client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "Tuesday is wrong"})
    item = _by_key(client, h)[f"timesheet-{sub_id}"]
    assert (item["status_label"], item["next_action"], item["comment"]) == ("Sent back", "you", "Tuesday is wrong")

    # once the days go in again, the sent-back batch no longer asks for anything
    _attach(client, h, PNG + b"2")
    again = _submit(client, h).json()["submissions"][-1]["id"]
    client.post(f"/api/admin/timesheets/{again}/approve", headers=admin_headers)
    feed = _by_key(client, h)
    assert feed[f"timesheet-{sub_id}"]["next_action"] == "none"
    assert (feed[f"timesheet-{again}"]["status"], feed[f"timesheet-{again}"]["next_action"]) == ("approved", "none")


def test_expense_weeks_say_what_is_left_to_do(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _confirm(client, h)
    _confirm(client, h, FAKE_JPEG + b"b")
    week = _by_key(client, h)[f"expenses-{SUNDAY}"]
    assert (week["status"], week["next_action"], week["link"]) == ("confirmed", "you", f"/report?week={SUNDAY}")
    assert week["detail"] == "2 confirmed, not submitted · $20.00"

    client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()})
    week = _by_key(client, h)[f"expenses-{SUNDAY}"]
    assert (week["status"], week["next_action"], week["detail"]) == ("submitted", "none", "2 submitted · $20.00")


def test_advances_show_whose_move_it_is(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _, other = make_worker(client, admin_headers, "v@x.com")
    advance = _request(client, h)
    key = f"advance-{advance['id']}"
    assert _by_key(client, h)[key]["next_action"] == "admin"
    assert key not in _by_key(client, other)  # only your own items

    client.post(f"{ADMIN}/{advance['id']}/approve", headers=admin_headers)
    assert _by_key(client, h)[key]["status"] == "approved"
    _pay(client, admin_headers, advance["id"])
    item = _by_key(client, h)[key]
    assert (item["status"], item["next_action"]) == ("paid", "you") and "$500.00 still to repay" in item["action"]


def test_feed_is_for_employees_only(client: TestClient, admin_headers: dict) -> None:
    assert client.get(FEED).status_code == 401
    assert client.get(FEED, headers=admin_headers).status_code == 403
