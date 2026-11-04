"""Payments (Phase 3 Step 8): allocation to one or more invoices with partial amounts and a visible
unapplied remainder; Paid straight from Submitted (noting it was never accepted) and Partially paid
with its balance; the second-person check (payments, allocations, removals and voids wait for a
different admin); never edited, voided and recorded again with a link; the receipt date for "from
receipt" terms; payment reminders as drafts (paused while a payment awaits its check or after a
same-day void, with the facts and the PDF as sent, each send on the timeline, escalation when the
last one went unanswered, or a promised payment date passed unpaid); the recorder told when someone
else voids their payment before its check."""
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import ADMIN_EMAIL, capture_mail, make_admin
from tests.test_contacts_recipients import _contact
from tests.test_invoices import INV, _build, _get, _ready_and_submit, _setup
from tests.test_purchase_orders import H, _audit, _po, _work

PAY = "/api/admin/payments"
OCT = [date(2026, 10, 4), date(2026, 10, 11)]  # weeks wholly in October


def _sql(sql: str, **params) -> None:
    from app import db
    with db.admin_engine() as engine, engine.begin() as conn:
        conn.execute(text(sql), params)


def _two_invoices(client: TestClient, admin: dict, **policy) -> tuple[dict, dict, dict]:
    """Contoso's September invoice ($6,000) and October invoice ($4,000), both submitted."""
    s = _setup(client, admin, **policy)
    for week in OCT:
        _work(client, admin, s["h"], s["a"], week, 8, 8, 8, 8, 8)
    [sept] = _build(client, admin, s["party"]).json()
    [octo] = _build(client, admin, s["party"], "2026-10-01").json()
    return s, _ready_and_submit(client, admin, sept["id"]), _ready_and_submit(client, admin, octo["id"])


def _pay(client: TestClient, headers: dict, party: int, cents: int, *allocations: tuple[int, int], **extra):
    return client.post(PAY, headers=headers, json={
        "party_id": party, "received_on": date.today().isoformat(), "amount_cents": cents, "method": "ach",
        "reference": "ACH-1", "allocations": [{"invoice_id": i, "amount_cents": c} for i, c in allocations], **extra})


def _overdue(invoice: int, days: int = 10) -> None:
    _sql("UPDATE invoices SET due_date = :d WHERE id = :id", d=date.today() - timedelta(days=days), id=invoice)


def _events(client: TestClient, admin: dict, invoice: int) -> list[str]:
    return [e["text"] for e in _get(client, admin, invoice)["events"]]


def _checker(client: TestClient, owner: dict) -> dict:
    """A second admin, and the second-person check switched on (it needs two admins)."""
    r = client.put("/api/company/billing", headers=owner, json={
        "legal_name": "Hourwisely Demo LLC", "address": "9 Market St, Austin TX", "second_person_check": True})
    assert r.status_code == 409  # one admin only so far
    _, other = make_admin(client, owner, "checker@x.com")
    r = client.put("/api/company/billing", headers=owner, json={
        "legal_name": "Hourwisely Demo LLC", "address": "9 Market St, Austin TX", "second_person_check": True})
    assert r.status_code == 200, r.text
    return other


# ---------------------------------------------------------------- recording and allocating
def test_a_10000_payment_split_across_two_invoices_updates_statuses_and_aging(client: TestClient, admin_headers: dict) -> None:
    s, sept, octo = _two_invoices(client, admin_headers)
    _overdue(octo["id"], 40)
    aging = client.get("/api/admin/aging/receivables", headers=admin_headers).json()
    assert aging["labels"] == ["No due date yet", "Not yet due", "1–30 days", "31–60 days", "61–90 days", "Over 90 days"]
    [row] = aging["rows"]
    assert (row["client_name"], row["currency"], row["cents"], row["total_cents"]) == (
        "Contoso", "USD", [0, 600_000, 0, 400_000, 0, 0], 1_000_000)
    assert _get(client, admin_headers, octo["id"])["display_status"] == "overdue"

    r = _pay(client, admin_headers, s["party"], 1_000_000, (sept["id"], 600_000), (octo["id"], 400_000))
    assert r.status_code == 201, r.text
    pay = r.json()
    assert (pay["status"], pay["allocated_cents"], pay["unapplied_cents"], pay["currency"]) == ("confirmed", 1_000_000, 0, "USD")
    for inv in (sept, octo):
        got = _get(client, admin_headers, inv["id"])
        assert (got["status"], got["display_status"], got["paid_cents"], got["balance_cents"]) == ("paid", "paid", got["total_cents"], 0)
        assert [p["state"] for p in got["payments"]] == ["counted"]
    aging = client.get("/api/admin/aging/receivables", headers=admin_headers).json()
    assert aging["rows"] == [] and aging["totals"] == []
    assert _audit(client, admin_headers, "payment_recorded") and len(_audit(client, admin_headers, "invoice_paid")) == 2


def test_paid_straight_from_submitted_and_partially_paid_with_the_balance(client: TestClient, admin_headers: dict) -> None:
    s, sept, octo = _two_invoices(client, admin_headers)
    r = _pay(client, admin_headers, s["party"], 700_000, (sept["id"], 600_000), (octo["id"], 50_000))
    assert r.status_code == 201, r.text
    pay = r.json()
    assert (pay["allocated_cents"], pay["unapplied_cents"]) == (650_000, 50_000)  # the remainder stays visible

    paid = _get(client, admin_headers, sept["id"])
    assert paid["status"] == "paid" and "Paid in full (the client never formally accepted it)" in _events(
        client, admin_headers, sept["id"])
    part = _get(client, admin_headers, octo["id"])
    assert (part["status"], part["display_status"], part["paid_cents"], part["balance_cents"]) == (
        "submitted", "partially_paid", 50_000, 350_000)
    listed = {i["id"]: i for i in client.get(INV, headers=admin_headers).json()}
    assert (listed[octo["id"]]["display_status"], listed[octo["id"]]["balance_cents"]) == ("partially_paid", 350_000)

    # More than is unapplied, or more than is left on the invoice, is refused.
    more = client.post(f"{PAY}/{pay['id']}/allocations", headers=admin_headers,
                       json={"allocations": [{"invoice_id": octo["id"], "amount_cents": 60_000}]})
    assert more.status_code == 400 and "left to allocate" in more.json()["detail"]
    big = _pay(client, admin_headers, s["party"], 900_000, (octo["id"], 360_000))
    assert big.status_code == 400 and "left to pay" in big.json()["detail"]
    assert _pay(client, admin_headers, s["party"], 100, (sept["id"], 100)).status_code == 409  # already paid
    assert _pay(client, admin_headers, s["party"], 100, (octo["id"], 100), currency="EUR").status_code == 400
    future = _pay(client, admin_headers, s["party"], 100, received_on=(date.today() + timedelta(days=2)).isoformat())
    assert future.status_code == 400

    # The remainder is allocated later; an accepted invoice paid in full doesn't get the note.
    assert client.post(f"{INV}/{octo['id']}/accept", headers=admin_headers).status_code == 200
    r = client.post(f"{PAY}/{pay['id']}/allocations", headers=admin_headers,
                    json={"allocations": [{"invoice_id": octo["id"], "amount_cents": 50_000}]})
    assert r.status_code == 200 and r.json()["unapplied_cents"] == 0
    assert _pay(client, admin_headers, s["party"], 300_000, (octo["id"], 300_000)).status_code == 201
    assert _get(client, admin_headers, octo["id"])["status"] == "paid"
    assert "Paid in full" in _events(client, admin_headers, octo["id"])


def test_only_submitted_invoices_take_payments_and_paid_ones_cant_be_rejected(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert _pay(client, admin_headers, s["party"], 100, (inv["id"], 100)).status_code == 409  # still a draft
    _ready_and_submit(client, admin_headers, inv["id"])
    assert _pay(client, admin_headers, s["party"], 100, (inv["id"], 100)).status_code == 201
    r = client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong PO"})
    assert r.status_code == 409 and "Payments are applied" in r.json()["detail"]


# ---------------------------------------------------------------- the second-person check
def test_with_the_check_on_a_payment_waits_for_a_different_admin(client: TestClient, admin_headers: dict) -> None:
    s, sept, octo = _two_invoices(client, admin_headers)
    other = _checker(client, admin_headers)
    _overdue(sept["id"])

    pay = _pay(client, admin_headers, s["party"], 600_000, (sept["id"], 600_000)).json()
    assert pay["status"] == "awaiting_check" and pay["waiting_for_check"]
    got = _get(client, admin_headers, sept["id"])
    assert (got["status"], got["paid_cents"], got["balance_cents"]) == ("submitted", 0, 600_000)  # nothing counts yet
    assert [p["state"] for p in got["payments"]] == ["awaiting_check"]
    # On the other admin's home (can_check), not on the recorder's.
    assert [p["can_check"] for p in client.get(PAY, headers=admin_headers).json()] == [False]
    assert [p["can_check"] for p in client.get(PAY, headers=other).json()] == [True]
    # Reminders for its invoice are paused meanwhile.
    assert "awaiting its check" in got["reminder_block"]
    r = client.post(f"{INV}/{sept['id']}/payment-reminder", headers=admin_headers)
    assert r.status_code == 409 and "awaiting its check" in r.json()["detail"]

    r = client.post(f"{PAY}/{pay['id']}/confirm", headers=admin_headers)
    assert r.status_code == 409 and "Second-person check" in r.json()["detail"]
    r = client.post(f"{PAY}/{pay['id']}/confirm", headers=other)
    assert r.status_code == 200 and (r.json()["status"], r.json()["confirmed_by_email"]) == ("confirmed", "checker@x.com")
    assert _get(client, admin_headers, sept["id"])["status"] == "paid"
    assert _audit(client, admin_headers, "payment_checked")

    # Declined at the check: the payment is void and the invoice untouched.
    second = _pay(client, admin_headers, s["party"], 100_000, (octo["id"], 100_000)).json()
    r = client.post(f"{PAY}/{second['id']}/decline", headers=other, json={"reason": "Not in the bank"})
    assert r.status_code == 200 and r.json()["status"] == "void"
    assert _get(client, admin_headers, octo["id"])["balance_cents"] == 400_000
    assert _audit(client, admin_headers, "payment_check_declined")


def test_with_the_check_on_voids_and_removals_wait_and_a_replacement_links_back(client: TestClient, admin_headers: dict) -> None:
    s, sept, octo = _two_invoices(client, admin_headers)
    other = _checker(client, admin_headers)
    pay = _pay(client, admin_headers, s["party"], 1_000_000, (sept["id"], 600_000), (octo["id"], 400_000)).json()
    client.post(f"{PAY}/{pay['id']}/confirm", headers=other)

    # Removing an allocation waits; it still counts until checked.
    alloc = next(a for a in pay["allocations"] if a["invoice_id"] == octo["id"])
    r = client.post(f"{PAY}/{pay['id']}/allocations/{alloc['id']}/remove", headers=admin_headers, json={"reason": "Wrong invoice"})
    assert r.status_code == 200 and r.json()["can_check"] is False
    assert _get(client, admin_headers, octo["id"])["status"] == "paid"
    client.post(f"{PAY}/{pay['id']}/confirm", headers=other)
    got = _get(client, admin_headers, octo["id"])
    assert (got["status"], got["balance_cents"]) == ("submitted", 400_000)
    assert client.get(f"{PAY}/{pay['id']}", headers=admin_headers).json()["unapplied_cents"] == 400_000

    # A void waits too; then the invoice is open again.
    r = client.post(f"{PAY}/{pay['id']}/void", headers=admin_headers, json={"reason": "Bounced"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["void_requested"]) == ("confirmed", True)
    assert _get(client, admin_headers, sept["id"])["status"] == "paid"
    assert client.post(f"{PAY}/{pay['id']}/confirm", headers=admin_headers).status_code == 409
    r = client.post(f"{PAY}/{pay['id']}/confirm", headers=other)
    assert r.status_code == 200 and r.json()["status"] == "void"
    assert _get(client, admin_headers, sept["id"])["status"] == "submitted"
    assert any("Payment #" in t and "voided (Bounced)" in t for t in _events(client, admin_headers, sept["id"]))
    for action in ("payment_void_requested", "payment_voided", "payment_allocation_removed"):
        assert _audit(client, admin_headers, action), action

    # Recorded again, linked to the one it replaces; both stay visible.
    new = _pay(client, admin_headers, s["party"], 600_000, (sept["id"], 600_000), replaces_payment_id=pay["id"])
    assert new.status_code == 201 and new.json()["replaces_payment_id"] == pay["id"]
    assert client.get(f"{PAY}/{pay['id']}", headers=admin_headers).json()["replaced_by_ids"] == [new.json()["id"]]
    assert {p["id"] for p in client.get(PAY, headers=admin_headers).json()} == {pay["id"], new.json()["id"]}
    assert _pay(client, admin_headers, s["party"], 1, replaces_payment_id=new.json()["id"]).status_code == 409  # not void


def test_payments_are_never_edited_only_voided_or_reallocated(client: TestClient, admin_headers: dict) -> None:
    s, sept, _ = _two_invoices(client, admin_headers)
    pay = _pay(client, admin_headers, s["party"], 600_000, (sept["id"], 600_000)).json()
    assert client.put(f"{PAY}/{pay['id']}", headers=admin_headers, json={"amount_cents": 1}).status_code == 405
    assert client.patch(f"{PAY}/{pay['id']}", headers=admin_headers, json={"amount_cents": 1}).status_code == 405
    [alloc] = pay["allocations"]
    r = client.post(f"{PAY}/{pay['id']}/allocations/{alloc['id']}/remove", headers=admin_headers, json={"reason": "Wrong one"})
    assert r.status_code == 200 and r.json()["unapplied_cents"] == 600_000 and r.json()["allocations"][0]["status"] == "removed"
    assert _get(client, admin_headers, sept["id"])["status"] == "submitted"
    client.post(f"{PAY}/{pay['id']}/allocations", headers=admin_headers,
                json={"allocations": [{"invoice_id": sept["id"], "amount_cents": 600_000}]})
    assert _get(client, admin_headers, sept["id"])["status"] == "paid"
    r = client.post(f"{PAY}/{pay['id']}/void", headers=admin_headers, json={"reason": "Duplicate"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["unapplied_cents"]) == ("void", 0)
    assert _get(client, admin_headers, sept["id"])["status"] == "submitted"
    assert client.post(f"{PAY}/{pay['id']}/void", headers=admin_headers, json={"reason": "Again"}).status_code == 409


# ---------------------------------------------------------------- payment reminders
def test_after_a_void_reminders_pause_until_the_end_of_that_day(client: TestClient, admin_headers: dict) -> None:
    s, sept, _ = _two_invoices(client, admin_headers)
    _overdue(sept["id"])
    pay = _pay(client, admin_headers, s["party"], 100_000, (sept["id"], 100_000)).json()
    assert _get(client, admin_headers, sept["id"])["reminder_block"] == ""
    draft = client.post(f"{INV}/{sept['id']}/payment-reminder", headers=admin_headers)
    assert draft.status_code == 200, draft.text

    client.post(f"{PAY}/{pay['id']}/void", headers=admin_headers, json={"reason": "Bounced"})
    block = _get(client, admin_headers, sept["id"])["reminder_block"]
    assert "voided today" in block
    assert client.post(f"{INV}/{sept['id']}/payment-reminder", headers=admin_headers).status_code == 409
    assert client.put(f"/api/admin/client-emails/{draft.json()['id']}", headers=admin_headers, json={
        "to": ["ap@contoso.example"], "cc": [], "bcc": [], "subject": "Reminder", "body": "Overdue."}).status_code == 200
    with capture_mail():  # the draft made before the void can't go out either
        r = client.post(f"/api/admin/client-emails/{draft.json()['id']}/send", headers=admin_headers)
    assert r.status_code == 409 and "voided today" in r.json()["detail"]

    # The next day reminders resume…
    _sql("UPDATE payments SET voided_at = voided_at - interval '1 day' WHERE id = :id", id=pay["id"])
    assert _get(client, admin_headers, sept["id"])["reminder_block"] == ""
    # …unless a replacement is waiting for its check.
    other = _checker(client, admin_headers)
    assert _pay(client, admin_headers, s["party"], 100_000, (sept["id"], 100_000), replaces_payment_id=pay["id"]).status_code == 201
    assert "awaiting its check" in _get(client, admin_headers, sept["id"])["reminder_block"]
    assert other


def test_a_payment_reminder_has_the_facts_and_the_pdf_as_sent(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    _po(client, admin_headers, s["party"], [s["a"]])
    payable = _contact(client, admin_headers, s["party"], "Accounts Payable", "ap@contoso.example")
    _contact(client, admin_headers, s["party"], "Dana Boss", "dana@contoso.example", is_escalation=True)
    assert client.put(f"/api/admin/parties/{s['party']}/recipients", headers=admin_headers, json={"defaults": {
        "payment_reminder": {"to": [payable["id"]]}}}).status_code == 200
    [inv] = _build(client, admin_headers, s["party"]).json()
    inv = _ready_and_submit(client, admin_headers, inv["id"])
    r = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers)
    assert r.status_code == 409 and "Only an overdue invoice" in r.json()["detail"]
    _overdue(inv["id"], 12)
    _pay(client, admin_headers, s["party"], 100_000, (inv["id"], 100_000))

    r = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers)
    assert r.status_code == 200, r.text
    mail = r.json()
    assert (mail["message_type"], mail["status"], mail["to"], mail["cc"]) == (
        "payment_reminder", "draft", ["ap@contoso.example"], [])
    assert mail["attachment_name"] == f"{inv['number']}.pdf" and inv["number"] in mail["subject"]
    for fact in (f"Invoice: {inv['number']}", "PO number: 4500-1", "Amount due: USD 5,000.00", "Due date: ",
                 "Days overdue: 12"):
        assert fact in mail["body"], fact
    assert client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers).json()["id"] == mail["id"]  # reused

    with capture_mail() as sent:
        r = client.post(f"/api/admin/client-emails/{mail['id']}/send", headers=admin_headers)
    assert r.status_code == 200, r.text
    [(name, data, mime)] = sent[-1]["attachments"]
    assert (name, mime) == (f"{inv['number']}.pdf", "application/pdf")
    assert data == client.get(f"{INV}/{inv['id']}/submissions/1/pdf", headers=admin_headers).content
    got = _get(client, admin_headers, inv["id"])
    [event] = [e for e in got["events"] if e["text"].startswith("Payment reminder sent")]
    assert event["text"] == "Payment reminder sent to ap@contoso.example" and event["actor_email"] == ADMIN_EMAIL
    assert [(x["status"], x["replied"]) for x in got["reminders"]] == [("sent", False)]
    assert _audit(client, admin_headers, "payment_reminder_sent")


def test_an_unanswered_reminder_copies_in_the_escalation_contact_next_time(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    payable = _contact(client, admin_headers, s["party"], "Accounts Payable", "ap@contoso.example")
    _contact(client, admin_headers, s["party"], "Dana Boss", "dana@contoso.example", is_escalation=True)
    client.put(f"/api/admin/parties/{s['party']}/recipients", headers=admin_headers, json={"defaults": {
        "payment_reminder": {"to": [payable["id"]]}}})
    [inv] = _build(client, admin_headers, s["party"]).json()
    _ready_and_submit(client, admin_headers, inv["id"])
    _overdue(inv["id"], 20)

    def remind() -> dict:
        r = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers)
        assert r.status_code == 200, r.text
        return r.json()

    def send(mail: dict, days_ago: int) -> None:
        with capture_mail():
            assert client.post(f"/api/admin/client-emails/{mail['id']}/send", headers=admin_headers).status_code == 200
        _sql("UPDATE client_emails SET sent_at = sent_at - make_interval(days => :d) WHERE id = :id", d=days_ago, id=mail["id"])

    first = remind()
    send(first, 0)
    assert remind()["cc"] == []                 # sent today: not yet escalation_after_days (2) without response
    second = remind()
    send(second, 3)
    third = remind()
    assert third["cc"] == ["dana@contoso.example"]  # 3 days, no response
    send(third, 3)
    r = client.post(f"{INV}/{inv['id']}/payment-reminders/{third['id']}/reply", headers=admin_headers,
                    json={"note": "Paying on Friday"})
    assert r.status_code == 200 and r.json()["reminders"][0]["replied"] is True
    assert "The client replied to the payment reminder: Paying on Friday" in _events(client, admin_headers, inv["id"])
    assert remind()["cc"] == []                 # answered: no escalation
    draft_id = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers).json()["id"]
    r = client.post(f"{INV}/{inv['id']}/payment-reminders/{draft_id}/reply", headers=admin_headers, json={"note": "x"})
    assert r.status_code == 409  # not sent yet


def test_a_missed_promised_payment_date_escalates_the_next_reminder(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    payable = _contact(client, admin_headers, s["party"], "Accounts Payable", "ap@contoso.example")
    _contact(client, admin_headers, s["party"], "Dana Boss", "dana@contoso.example", is_escalation=True)
    client.put(f"/api/admin/parties/{s['party']}/recipients", headers=admin_headers, json={"defaults": {
        "payment_reminder": {"to": [payable["id"]]}}})
    [inv] = _build(client, admin_headers, s["party"]).json()
    _ready_and_submit(client, admin_headers, inv["id"])
    _overdue(inv["id"], 20)

    def next_cc() -> list[str]:
        """The CC of a fresh draft (thrown away again, so the next call builds a new one)."""
        r = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers)
        assert r.status_code == 200, r.text
        _sql("DELETE FROM client_emails WHERE id = :id", id=r.json()["id"])
        return r.json()["cc"]

    mail = client.post(f"{INV}/{inv['id']}/payment-reminder", headers=admin_headers).json()
    with capture_mail():
        assert client.post(f"/api/admin/client-emails/{mail['id']}/send", headers=admin_headers).status_code == 200
    _sql("UPDATE client_emails SET sent_at = sent_at - interval '3 days' WHERE id = :id", id=mail["id"])
    reply = f"{INV}/{inv['id']}/payment-reminders/{mail['id']}/reply"

    early = (date.today() - timedelta(days=4)).isoformat()
    r = client.post(reply, headers=admin_headers, json={"note": "Next week", "promised_on": early})
    assert r.status_code == 400 and "before the reminder was sent" in r.json()["detail"]
    promised = date.today() + timedelta(days=5)
    r = client.post(reply, headers=admin_headers, json={"note": "Paying next week", "promised_on": promised.isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["reminders"][0]["promised_on"] == promised.isoformat()
    assert any(e.startswith("The client replied to the payment reminder: Paying next week (promised payment by ")
               for e in _events(client, admin_headers, inv["id"]))
    assert next_cc() == []                                   # the promise hasn't passed yet

    _sql("UPDATE client_email_actions SET promised_on = :d WHERE client_email_id = :id",
         d=date.today() - timedelta(days=1), id=mail["id"])
    assert next_cc() == ["dana@contoso.example"]             # passed with no payment: escalated
    _sql("UPDATE client_email_actions SET promised_on = :d WHERE client_email_id = :id", d=date.today(), id=mail["id"])
    assert next_cc() == []                                   # the promised day itself hasn't passed

    _sql("UPDATE client_email_actions SET promised_on = :d WHERE client_email_id = :id",
         d=date.today() - timedelta(days=1), id=mail["id"])
    assert _pay(client, admin_headers, s["party"], 100_000, (inv["id"], 100_000)).status_code == 201
    assert next_cc() == []                                   # a payment came in after the reply


def test_overdue_and_partially_paid_counts_only_the_remaining_balance(client: TestClient, admin_headers: dict) -> None:
    s, sept, _ = _two_invoices(client, admin_headers)
    _overdue(sept["id"], 40)
    assert _pay(client, admin_headers, s["party"], 150_000, (sept["id"], 150_000)).status_code == 201
    got = _get(client, admin_headers, sept["id"])
    assert (got["display_status"], got["paid_cents"], got["balance_cents"]) == ("overdue", 150_000, 450_000)
    [row] = client.get("/api/admin/aging/receivables", headers=admin_headers).json()["rows"]
    assert row["cents"][3] == 450_000                        # 31–60 days: the balance, not the total
    mail = client.post(f"{INV}/{sept['id']}/payment-reminder", headers=admin_headers).json()
    assert "Amount due: USD 4,500.00 (of USD 6,000.00; 1,500.00 received)" in mail["body"]


def test_voiding_a_payment_awaiting_its_check_is_immediate_and_tells_the_recorder(
        client: TestClient, admin_headers: dict) -> None:
    s, sept, _ = _two_invoices(client, admin_headers)
    _overdue(sept["id"])
    other = _checker(client, admin_headers)
    pay = _pay(client, admin_headers, s["party"], 100_000, (sept["id"], 100_000)).json()
    assert pay["status"] == "awaiting_check"
    assert client.post(f"{PAY}/{pay['id']}/void", headers=other, json={"reason": ""}).status_code == 422

    with capture_mail() as sent:
        r = client.post(f"{PAY}/{pay['id']}/void", headers=other, json={"reason": "Entered twice"})
    assert r.status_code == 200 and r.json()["status"] == "void"      # no second check
    [mail] = sent
    assert mail["to"] == [ADMIN_EMAIL] and mail["subject"].startswith(f"Payment #{pay['id']} you recorded was voided by ")
    assert "Reason:      Entered twice" in mail["body"] and "USD 1,000.00" in mail["body"]
    [entry] = _audit(client, admin_headers, "payment_voided")
    assert "Entered twice" in str(entry)
    assert "voided today" in _get(client, admin_headers, sept["id"])["reminder_block"]  # the usual pause

    mine = _pay(client, other, s["party"], 100_000, (sept["id"], 100_000)).json()
    with capture_mail() as sent:
        assert client.post(f"{PAY}/{mine['id']}/void", headers=other, json={"reason": "My mistake"}).status_code == 200
    assert sent == []                                        # voided by the recorder: nobody to tell


# ---------------------------------------------------------------- receipt date ("from receipt" terms)
def test_the_receipt_date_sets_the_due_date(client: TestClient, admin_headers: dict) -> None:
    from app.policy.engine import payment_due_date
    # The brief's worked example: Net 45 from receipt, received 2026-11-03 → due 2026-12-18.
    terms = {"payment_terms_days": 45, "terms_counted_from": "receipt_date"}
    assert payment_due_date(date(2026, 11, 1), date(2026, 11, 3), terms) == date(2026, 12, 18)
    assert payment_due_date(date(2026, 11, 1), None, terms) is None

    s = _setup(client, admin_headers, **terms)
    [inv] = _build(client, admin_headers, s["party"]).json()
    inv = _ready_and_submit(client, admin_headers, inv["id"])
    assert (inv["due_date"], inv["received_on"], inv["terms_from_receipt"]) == (None, None, True)
    [row] = client.get("/api/admin/aging/receivables", headers=admin_headers).json()["rows"]
    assert row["cents"][0] == 600_000  # no due date yet
    issued = date.today() - timedelta(days=10)
    _sql("UPDATE invoices SET invoice_date = :d WHERE id = :id", d=issued, id=inv["id"])

    url = f"{INV}/{inv['id']}/receipt-date"
    assert client.post(url, headers=admin_headers, json={"received_on": (issued - timedelta(days=1)).isoformat()}).status_code == 400
    assert client.post(url, headers=admin_headers, json={"received_on": (date.today() + timedelta(days=3)).isoformat()}).status_code == 400
    received = issued + timedelta(days=2)
    r = client.post(url, headers=admin_headers, json={"received_on": received.isoformat()})
    assert r.status_code == 200, r.text
    assert (r.json()["received_on"], r.json()["due_date"]) == (received.isoformat(), (received + timedelta(days=45)).isoformat())
    # A correction needs a reason; it's audited.
    later = received + timedelta(days=1)
    assert client.post(url, headers=admin_headers, json={"received_on": later.isoformat()}).status_code == 400
    r = client.post(url, headers=admin_headers, json={"received_on": later.isoformat(), "reason": "Their AP stamp says so"})
    assert r.status_code == 200 and r.json()["due_date"] == (later + timedelta(days=45)).isoformat()
    assert any("Receipt date corrected" in t for t in _events(client, admin_headers, inv["id"]))
    assert len(_audit(client, admin_headers, "invoice_receipt_date_set")) == 2


def test_the_receipt_date_is_only_for_from_receipt_terms(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    url = f"{INV}/{inv['id']}/receipt-date"
    assert client.post(url, headers=admin_headers, json={"received_on": date.today().isoformat()}).status_code == 409  # draft
    _ready_and_submit(client, admin_headers, inv["id"])
    r = client.post(url, headers=admin_headers, json={"received_on": date.today().isoformat()})
    assert r.status_code == 409 and "invoice date" in r.json()["detail"]


# ---------------------------------------------------------------- unbilled aging
def test_unbilled_aging_counts_work_not_on_a_sent_invoice(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    _po(client, admin_headers, s["party"], [s["a"]], cap_minutes=100 * H)
    age = (date.today() - date(2026, 9, 30)).days
    bucket = sum(1 for t in (30, 60, 90) if age >= t)

    aging = client.get("/api/admin/aging/unbilled", headers=admin_headers).json()
    assert aging["labels"] == ["Under 30 days", "30–59 days", "60–89 days", "90+ days"]
    [row] = aging["rows"]
    expected = [0, 0, 0, 0]
    expected[bucket] = 600_000
    assert (row["client_name"], row["minutes"], row["cents"], row["held_cents"]) == ("Contoso", 120 * H, expected, 100_000)

    [inv] = _build(client, admin_headers, s["party"]).json()
    assert client.get("/api/admin/aging/unbilled", headers=admin_headers).json()["rows"][0]["total_cents"] == 600_000  # a draft is still unbilled
    _ready_and_submit(client, admin_headers, inv["id"])
    [row] = client.get("/api/admin/aging/unbilled", headers=admin_headers).json()["rows"]
    assert (row["minutes"], row["total_cents"], row["held_cents"]) == (20 * H, 100_000, 100_000)  # only the held hours are left
