"""Agent proposals and their guardrails (Phase 6 Step 4, P6-01b; P6-17 items 2-3; the owner's Step 4
review points 1-8 and the chasing/transactional decision, 2026-11-10).

Every test runs on the small default company (no demo seed), with a client "Contoso", its contacts
Pat (can approve) and Accounts Payable, and a second client "Fabrikam" whose name must never appear
in an email to Contoso.
"""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from tests.conftest import ADMIN_EMAIL, capture_mail, make_admin, make_user
from tests.test_clients import _party
from tests.test_companies import OTHER_PASSWORD, make_company
from tests.test_contacts_recipients import _contact

ADMIN = "/api/admin"
PROPOSALS = f"{ADMIN}/agent-proposals"
AGENT = "approval-chaser"
SUBJECT = "Hours waiting for your approval"
BODY = "Hello {{who}}, could you approve the hours we sent last week? Thank you."


# ------------------------------------------------------------------ helpers
def _setup(client: TestClient, headers: dict) -> dict:
    party = _party(client, headers, "Contoso")["id"]
    pat = _contact(client, headers, party, "Pat Lee", "Pat@Contoso.example", can_approve=True)
    ap = _contact(client, headers, party, "Accounts Payable", "ap@contoso.example")
    other = _party(client, headers, "Fabrikam")["id"]
    stranger = _contact(client, headers, other, "Fran Lopez", "fran@fabrikam.example")
    return {"party": party, "pat": pat["id"], "ap": ap["id"], "other": other, "stranger": stranger["id"]}


def _db():
    from app.db import session_factory
    return session_factory()()


def _owner():
    from app.models import User
    with _db() as db:
        owner = db.scalar(select(User).where(User.email == ADMIN_EMAIL))
        db.expunge(owner)
    return owner


def _read(ctx, party: int) -> list:
    """What an agent reads before it proposes: the clients and this client's contacts."""
    from app.tools import call
    call(ctx, "list_clients")
    return call(ctx, "list_client_contacts", {"party_id": party})


def _fact_who(contacts: list, contact_id: int, party: int) -> dict:
    index = next(i for i, c in enumerate(contacts) if c.id == contact_id)
    return {"who": {"tool": "list_client_contacts", "args": {"party_id": party}, "path": f"{index}.name",
                    "format": "text"}}


def _email(s: dict, contacts: list, *, to: str = "pat", message_type: str = "approval_request",
           subject: str = SUBJECT, body: str = BODY, **extra) -> dict:
    return {"target_kind": "party", "target_id": s["party"], "party_id": s["party"], "message_type": message_type,
            "recipient_contact_ids": [s[to]], "subject": subject, "body": body,
            "facts": _fact_who(contacts, s[to], s["party"]), **extra}


def _propose_email(s: dict, *, agent: str = AGENT, to: str = "pat", **kw):
    """A system run of `agent` that reads the client and proposes an email to one contact."""
    from app.tools import REGISTRY, call, system_run
    owner = _owner()
    with system_run(owner.company_id, agent, REGISTRY) as ctx:
        contacts = _read(ctx, s["party"])
        return call(ctx, "propose_client_email", _email(s, contacts, to=to, **kw))


def _refused(s: dict, match: str, **kw) -> None:
    from app.services.proposals import ProposalRefused
    with pytest.raises(ProposalRefused, match=match):
        _propose_email(s, **kw)


def _send_by_hand(client: TestClient, headers: dict, party: int, message_type: str, to: list[str]) -> dict:
    draft = client.post(f"{ADMIN}/parties/{party}/emails", headers=headers,
                        json={"message_type": message_type, "subject": "About your account"}).json()
    r = client.put(f"{ADMIN}/client-emails/{draft['id']}", headers=headers, json={
        "to": to, "cc": [], "bcc": [], "subject": "About your account", "body": "Please have a look."})
    assert r.status_code == 200, r.text
    r = client.post(f"{ADMIN}/client-emails/{draft['id']}/send", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _automatic(party: int, to: list[str], message_type: str = "approval_request") -> None:
    """What the Phase 3 approval reminders do: an email with no draft, from the app itself."""
    from app.models import MessageSource
    from app.services import client_emails
    from app.tenancy import scope_to_company
    with _db() as db:
        scope_to_company(db, _owner().company_id)
        client_emails.send_now(db, "system (approval reminders)", party, message_type, to, [], [], "Reminder",
                               "Please approve the hours.", source=MessageSource.AUTOMATIC)


def _daily_send() -> list[dict]:
    """Run the client's daily send (P6-18) at the time the waiting items go out; the emails sent."""
    from app.models import WaitingMessage
    from app.services import daily_messages
    from app.tenancy import scope_to_company
    with _db() as db:
        scope_to_company(db, _owner().company_id)
        items = db.scalars(select(WaitingMessage).where(WaitingMessage.status == "waiting")).all()
        at = max(daily_messages.out(db, i).sends_at for i in items)
    with capture_mail() as sent:
        daily_messages.send_due(at)
    return sent


def _waiting() -> list:
    from app.models import WaitingMessage
    from app.tenancy import scope_to_company
    with _db() as db:
        scope_to_company(db, _owner().company_id)
        return [w.id for w in db.scalars(select(WaitingMessage).where(WaitingMessage.status == "waiting"))]


def _sender() -> str:
    """How the daily send signs the company's emails."""
    from app.models import Company
    from app.services.company_settings import sender_for
    with _db() as db:
        return sender_for(db.get(Company, _owner().company_id))


def _counts(contact_id: int):
    from app.services import contact_limits
    with _db() as db:
        return contact_limits.counts(db, _owner().company_id, [contact_id])[0]


# ------------------------------------------------------------------ email tags (chasing / transactional)
def test_every_email_kind_is_tagged_and_an_untagged_one_is_refused(client: TestClient) -> None:
    from app import email_kinds
    from app.models import MessageType, OutgoingEmail
    from app.services import email_outbox
    assert set(email_kinds.CLIENT_MESSAGE_CATEGORY) == {*MessageType.ALL, MessageType.COMBINED}
    assert email_kinds.CLIENT_MESSAGE_CATEGORY["invoice_submission"] == email_kinds.TRANSACTIONAL
    assert {email_kinds.CLIENT_MESSAGE_CATEGORY[t] for t in ("po_request", "approval_request", "payment_reminder")} == {
        email_kinds.CHASING}
    # every kind the code sends is tagged: scan the services for the kinds they pass
    folder = Path(__file__).resolve().parents[1] / "app" / "services"
    used = set()
    for path in folder.glob("*.py"):
        if path.name == "feed.py":
            continue  # its kind= names feed cards, not emails
        src = path.read_text(encoding="utf-8")
        used |= set(re.findall(r'kind="([a-z_]+)"', src))
        used |= set(re.findall(r'queue_and_send\([^)]*?"([a-z_]+)",\s*\n?\s*company_id', src, re.S))
    used -= {"read", "propose", "date", "number"}  # not email kinds
    from app.services import admin_digest
    used.add(admin_digest.KIND)  # passed as kind=KIND
    assert used and used <= set(email_kinds.EMAIL_CATEGORY), used - set(email_kinds.EMAIL_CATEGORY)

    with capture_mail():
        with pytest.raises(email_kinds.UntaggedEmailKind):
            email_outbox.queue(["someone@example.com"], "s", "b", "brand_new_kind", company_id=None)
        email_id = email_outbox.queue(["someone@example.com"], "s", "b", "client_payment_reminder", company_id=None)
    with _db() as db:
        assert db.get(OutgoingEmail, email_id).category == "chasing"
        assert db.scalar(select(OutgoingEmail).where(OutgoingEmail.kind == "brand_new_kind")) is None


def test_an_invoice_email_does_not_use_up_the_limit(client: TestClient, admin_headers: dict) -> None:
    from app.models import ContactMessage
    s = _setup(client, admin_headers)
    with capture_mail():
        _send_by_hand(client, admin_headers, s["party"], "invoice_submission", ["pat@contoso.example"])
        assert (_counts(s["pat"]).today, _counts(s["pat"]).this_week) == (0, 0)
        p = _propose_email(s)  # not held back: the invoice was transactional
    assert p.status == "proposed"
    with _db() as db:  # recorded, for the record, but as transactional
        assert [(m.contact_id, m.category, m.source) for m in db.scalars(select(ContactMessage))] == [
            (s["pat"], "transactional", "person")]


# ------------------------------------------------------------------ the shared per-contact count
def test_people_and_phase3_reminders_count_but_are_never_held_back(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    with capture_mail() as sent:
        notes = [_send_by_hand(client, admin_headers, s["party"], "po_request", [addr])["limit_note"]
                 for addr in ("pat@contoso.example", "PAT@CONTOSO.EXAMPLE", "Pat@Contoso.Example")]
        _automatic(s["party"], ["pat@contoso.example"])
        fifth = _send_by_hand(client, admin_headers, s["party"], "payment_reminder", ["pat@contoso.example"])
    assert len(sent) == 5  # every one went out: a person and Phase 3 are never held back
    assert notes == ["", "", ""]  # under the weekly limit: no note
    assert "Agents will pause" in fifth["limit_note"] and "Pat Lee" in fifth["limit_note"]
    # counted by contact id, whatever the address looked like
    assert (_counts(s["pat"]).today, _counts(s["pat"]).this_week) == (5, 5)
    _refused(s, "Held back: Pat Lee was already sent a chasing email today")


def _pin_clock(monkeypatch: pytest.MonkeyPatch, local_noon: str) -> datetime:
    """Fix "now" for the per-contact counts (services/contact_limits.py) at noon on a given day in the
    company's time zone, so a test about weeks gives the same answer on any day it runs (P6-23)."""
    from app.services import contact_limits
    with _db() as db:
        zone = contact_limits._zone(db, _owner().company_id)
    pinned = datetime.fromisoformat(f"{local_noon}T12:00").replace(tzinfo=zone).astimezone(timezone.utc)

    class _Pinned(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return pinned if tz is None else pinned.astimezone(tz)

    monkeypatch.setattr(contact_limits, "datetime", _Pinned)
    return pinned


@pytest.mark.parametrize(("today", "weekday", "this_week", "note"), [
    ("2026-11-18", 2, 3, True),   # a Wednesday: yesterday's 3 emails are this week, so the 4th is over
    ("2026-11-16", 0, 0, False),  # a Monday: yesterday was last week, so the week starts empty
])
def test_the_4th_email_this_week_shows_the_note_and_holds_agents_until_next_week(
        client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch,
        today: str, weekday: int, this_week: int, note: bool) -> None:
    from app.models import ContactMessage
    s = _setup(client, admin_headers)
    now = _pin_clock(monkeypatch, today)
    with _db() as db:
        from app.services import contact_limits
        assert now.astimezone(contact_limits._zone(db, _owner().company_id)).weekday() == weekday
    with capture_mail():
        for _ in range(3):
            _send_by_hand(client, admin_headers, s["party"], "po_request", ["ap@contoso.example"])
    with _db() as db:  # move them to yesterday, so today is clear
        for r in db.scalars(select(ContactMessage)).all():
            r.sent_at = now - timedelta(days=1)
        db.commit()
    c = _counts(s["ap"])
    assert (c.today, c.this_week) == (0, this_week)
    with capture_mail():
        fourth = _send_by_hand(client, admin_headers, s["party"], "po_request", ["ap@contoso.example"])
    assert ("4 or more chasing emails this week" in fourth["limit_note"]) is note


def test_an_agent_is_held_back_after_a_phase3_reminder_the_same_day(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    with capture_mail():
        _automatic(s["party"], ["ap@contoso.example"])
    assert _counts(s["ap"]).today == 1
    _refused(s, "Held back", to="ap")
    assert _propose_email(s, to="pat").status == "proposed"  # another contact is not affected


# ------------------------------------------------------------------ checks when a proposal is made
def test_a_proposal_is_refused_by_every_check_before_anyone_sees_it(client: TestClient, admin_headers: dict) -> None:
    from app.services.proposals import ProposalRefused
    from app.tools import REGISTRY, call, system_run
    s = _setup(client, admin_headers)
    owner = _owner()
    _refused(s, "number outside a placeholder", body="Hello {{who}}, the 37.5 hours from last week are waiting.")
    _refused(s, "No fact for total", body="Hello {{who}}, {{total}} is due.")
    _refused(s, "Not allowed in this message: 'discount'", body="Hello {{who}}, approve now and get a discount.")
    _refused(s, "names another client", body="Hello {{who}}, as with Fabrikam, please approve.")
    _refused(s, "email address", body="Hello {{who}}, or write to boss@contoso.example.")
    from app.agents.core import checks
    from app.tools import ToolInputError
    with pytest.raises(ToolInputError, match="at most 4000 characters"):  # the tool's own input limit
        _propose_email(s, body="Hello {{who}}. " + "Please approve. " * 300)
    assert any("longer than 1000" in x for x in checks.problems(  # a flag's limit, after placeholders are filled
        AGENT, subject="", body="Please look. " * 90, to_client=False))
    with system_run(owner.company_id, AGENT, REGISTRY) as ctx:
        contacts = _read(ctx, s["party"])
        draft = _email(s, contacts)
        # a contact of another client, even though it was read in this run
        call(ctx, "list_client_contacts", {"party_id": s["other"]})
        with pytest.raises(ProposalRefused, match="not an active contact of this client"):
            call(ctx, "propose_client_email", {**draft, "recipient_contact_ids": [s["stranger"]]})
    with system_run(owner.company_id, AGENT, REGISTRY) as ctx:
        # records only from this run: nothing read yet
        with pytest.raises(ProposalRefused, match="Not read in this run"):
            call(ctx, "propose_client_email", draft)
    with system_run(owner.company_id, AGENT, ["list_clients", "propose_client_email"]) as ctx:
        call(ctx, "list_clients")
        ctx.seen.add(("contact", s["pat"]))
        with pytest.raises(ProposalRefused, match="Fact who"):  # its fact needs a tool this agent may not use
            call(ctx, "propose_client_email", draft)


def test_off_switches_an_action_off_and_act_is_refused_for_client_emails(client: TestClient, admin_headers: dict) -> None:
    from app.errors import InvalidInput
    from app.policy.fields import clean
    with pytest.raises(InvalidInput, match="client_email can't be set to act"):
        clean({"agent_autonomy": {"client_email": "act"}}, "company")
    assert clean({"agent_autonomy": {"internal_flag": "act", "client_email": "suggest", "po_flag": "draft"}},
                 "company") == {"agent_autonomy": {"client_email": "propose", "internal_flag": "act", "po_flag": "propose"}}
    s = _setup(client, admin_headers)
    _set_autonomy(client, admin_headers, {"client_email": "off"})
    _refused(s, "switched off")


def _set_autonomy(client: TestClient, headers: dict, levels: dict) -> None:
    from app.services.policies import company_today
    with _db() as db:
        today = company_today(db, _owner().company_id)
    r = client.post(f"{ADMIN}/policies/company/versions", headers=headers, json={
        "changes": {"agent_autonomy": levels}, "reset": [], "effective_from": today.isoformat(),
        "reason": "Agents for the test"})
    assert r.status_code == 201, r.text


def test_at_most_fifty_a_day_and_one_per_record_and_recipients_a_day(
        client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.models import AgentProposal
    from app.services import proposals
    s = _setup(client, admin_headers)
    first = _propose_email(s)
    _refused(s, "already made today")  # same agent, action, record, recipients, day
    with _db() as db:  # the database itself refuses a second row with the same key
        row = db.get(AgentProposal, first.id)
        copy = AgentProposal(**{c.name: getattr(row, c.name) for c in AgentProposal.__table__.columns if c.name != "id"})
        db.add(copy)
        with pytest.raises(IntegrityError):
            db.flush()
    monkeypatch.setattr(proposals, "PER_AGENT_PER_DAY", 2)
    assert _propose_email(s, to="ap").status == "proposed"
    _refused(s, "already made 2 proposals today", agent=AGENT, to="pat", subject="Another subject")


# ------------------------------------------------------------------ accepting, editing, rejecting
def test_accepting_sends_once_through_the_outbox_and_is_audited(client: TestClient, admin_headers: dict) -> None:
    """Accepted, the email waits for the client's daily send (P6-18), then goes out once."""
    from app.models import AuditEntry, ContactMessage, OutgoingEmail
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    assert (p.status, p.body) == ("proposed", "Hello Pat Lee, could you approve the hours we sent last week? Thank you.")
    listed = client.get(PROPOSALS, headers=admin_headers).json()
    assert [x["id"] for x in listed] == [p.id] and listed[0]["recipients"][0]["email"] == "pat@contoso.example"
    with capture_mail() as sent:
        r = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
        assert r.status_code == 200, r.text
        again = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
    assert again.status_code == 409 and "already decided" in again.text
    done = r.json()
    assert (done["status"], done["decided_by_email"], done["edited"]) == ("accepted", ADMIN_EMAIL, False)
    assert sent == [] and done["applied_at"] is None and done["sends_at"] is not None  # waiting
    sent = _daily_send()
    assert [(m["to"], m["subject"], m["body"]) for m in sent] == [
        (["pat@contoso.example"], SUBJECT, f"{p.body}\n\n{_sender()}")]  # the daily send signs it (P6-18)
    assert client.get(f"{PROPOSALS}/{p.id}", headers=admin_headers).json()["applied_at"] is not None
    assert _waiting() == []  # sent: nothing left waiting
    with _db() as db:
        entry = db.scalar(select(AuditEntry).where(AuditEntry.action == "agent_proposal_accepted"))
        assert entry.actor_email == ADMIN_EMAIL and p.run_id in entry.changes
        outbox = db.scalars(select(OutgoingEmail)).all()
        assert [(o.kind, o.category, o.status) for o in outbox] == [("client_approval_request", "chasing", "sent")]
        assert [(m.contact_id, m.source, m.proposal_id) for m in db.scalars(select(ContactMessage))] == [
            (s["pat"], "agent", p.id)]


def test_two_accepts_at_the_same_moment_carry_it_out_once(
        client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.errors import Conflict
    from app.models import User
    from app.schemas import ProposalAcceptIn
    from app.services import proposals
    from app.tenancy import mark_request, scope_to_company
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    owner = _owner()

    def session():
        db = _db()
        mark_request(db)
        scope_to_company(db, owner.company_id)
        return db, db.scalar(select(User).where(User.id == owner.id))

    real, raced = proposals._check_text, []

    def second_click_lands_first(*args, **kw):
        real(*args, **kw)
        if not raced:  # the first click passed every check; before it moves, the second goes all the way through
            raced.append(True)
            db2, me2 = session()
            with db2:
                proposals.accept(db2, me2, p.id, ProposalAcceptIn())

    monkeypatch.setattr(proposals, "_check_text", second_click_lands_first)
    db1, me1 = session()
    with capture_mail() as sent, db1:
        with pytest.raises(Conflict, match="already decided"):
            proposals.accept(db1, me1, p.id, ProposalAcceptIn())
    assert raced and sent == [] and len(_waiting()) == 1  # queued once
    assert len(_daily_send()) == 1


def test_data_changed_since_it_was_proposed_refuses_the_accept(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    r = client.put(f"{ADMIN}/contacts/{s['pat']}", headers=admin_headers,
                   json={"name": "Patricia Lee", "email": "pat@contoso.example", "active": True, "can_approve": True})
    assert r.status_code == 200, r.text
    with capture_mail() as sent:
        r = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
    assert r.status_code == 409 and "data changed since this was proposed" in r.text
    assert sent == [] and client.get(f"{PROPOSALS}/{p.id}", headers=admin_headers).json()["status"] == "proposed"


def test_an_expired_proposal_is_refused_at_accept(client: TestClient, admin_headers: dict) -> None:
    from app.models import AgentProposal
    s = _setup(client, admin_headers)
    p = _propose_email(s, deadline=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    assert p.expires_at - p.proposed_at < timedelta(days=2, minutes=1)  # the deadline, as it is sooner than 7 days
    with _db() as db:
        db.execute(update(AgentProposal).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        db.commit()
    with capture_mail() as sent:
        r = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
    assert r.status_code == 409 and "expired" in r.text and sent == []
    assert client.get(f"{PROPOSALS}/{p.id}", headers=admin_headers).json()["status"] == "expired"


def test_a_persons_edit_is_checked_again_and_recorded(client: TestClient, admin_headers: dict) -> None:
    from app.models import AuditEntry
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    url = f"{PROPOSALS}/{p.id}/accept"
    for bad, why in (("Hello {{who}}, we can offer a discount.", "discount"),
                     ("Hello {{who}}, Fabrikam approved theirs.", "another client"),
                     ("Hello {{nope}}.", "placeholder")):
        r = client.post(url, headers=admin_headers, json={"body": bad})
        assert r.status_code in (400, 409) and why in r.text, r.text
    edit = "Hello {{who}}, the 2 weeks ending Nov 7 are waiting for your approval. Thanks, Sam"
    with capture_mail():  # a person may write digits: the number rule is for the AI's text only
        r = client.post(url, headers=admin_headers, json={"body": edit})
    assert r.status_code == 200, r.text
    sent = _daily_send()
    done = r.json()
    assert (done["status"], done["edited"], done["draft_body"]) == ("edited", True, BODY)
    assert done["body"] == "Hello Pat Lee, the 2 weeks ending Nov 7 are waiting for your approval. Thanks, Sam"
    assert sent[0]["body"] == f"{done['body']}\n\n{_sender()}"  # the daily send signs every email (P6-18)
    with _db() as db:
        entry = db.scalar(select(AuditEntry).where(AuditEntry.action == "agent_proposal_edited"))
        assert entry.actor_email == ADMIN_EMAIL and "the 2 weeks ending" in entry.changes and BODY in entry.changes


def test_a_rejection_needs_a_reason_and_is_final(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    assert client.post(f"{PROPOSALS}/{p.id}/reject", headers=admin_headers, json={"reason": ""}).status_code == 422
    assert client.post(f"{PROPOSALS}/{p.id}/reject", headers=admin_headers, json={"reason": "   "}).status_code == 400
    r = client.post(f"{PROPOSALS}/{p.id}/reject", headers=admin_headers, json={"reason": "Pat is on leave"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["decision_reason"]) == ("rejected", "Pat is on leave")
    with capture_mail() as sent:
        assert client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={}).status_code == 409
    assert sent == []


def test_an_email_given_up_marks_the_proposal_failed(client: TestClient, admin_headers: dict) -> None:
    from app import mailer
    from app.models import OutgoingEmail
    from app.services import email_outbox
    s = _setup(client, admin_headers)
    p = _propose_email(s)

    def down(*_a, **_k):
        raise ConnectionError("mail server down")

    # Swapped and put back INSIDE capture_mail: patching it with the test's own monkeypatch would put
    # capture_mail's stand-in back at the end, and every later test would send nothing.
    with capture_mail():
        r = client.post(f"{PROPOSALS}/{p.id}/accept", headers=admin_headers, json={})
    assert r.status_code == 200 and r.json()["status"] == "accepted"  # waiting for the daily send
    with capture_mail(), pytest.MonkeyPatch.context() as mp:
        mp.setattr(mailer, "send", down)
        _daily_send()  # queued in the outbox: applied, retried later
        with _db() as db:
            outbox = db.scalar(select(OutgoingEmail))
            outbox.attempts, outbox.status = email_outbox.MAX_ATTEMPTS - 1, "pending"
            db.commit()
            outbox_id = outbox.id
        assert email_outbox.deliver(outbox_id) is False  # the last attempt fails: given up
    failed = client.get(f"{PROPOSALS}/{p.id}", headers=admin_headers).json()
    assert failed["status"] == "failed" and "mail server down" in failed["error"]


# ------------------------------------------------------------------ autonomy
def test_act_accepts_an_internal_flag_at_once_but_never_in_the_demo(
        client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.core import autonomy
    from app.models import AuditEntry
    from app.tools import REGISTRY, call, system_run
    s = _setup(client, admin_headers)
    _set_autonomy(client, admin_headers, {"internal_flag": "act"})
    flag = {"target_kind": "party", "target_id": s["party"], "text": "Contoso has not approved last week's hours."}
    owner = _owner()
    with system_run(owner.company_id, "deadline-guard", REGISTRY) as ctx:
        call(ctx, "list_clients")
        done = call(ctx, "propose_internal_flag", flag)
    assert (done.status, done.decided_by_email) == ("accepted", "agent:deadline-guard") and done.applied_at
    with _db() as db:
        entry = db.scalar(select(AuditEntry).where(AuditEntry.action == "agent_flag_raised"))
        assert entry.actor_email == "agent:deadline-guard" and done.run_id == entry.run_id

    class Demo:
        is_demo = True

    monkeypatch.setattr(autonomy, "get_settings", lambda: Demo())
    with system_run(owner.company_id, "po-watcher", REGISTRY) as ctx:
        call(ctx, "list_clients")
        waiting = call(ctx, "propose_internal_flag", flag)
    assert waiting.status == "proposed"  # in the demo a person always decides
    assert not autonomy.may_act("client_email", reaches_client=True)
    assert not autonomy.may_act("internal_flag", reaches_client=True)  # never anything that reaches a client


def test_old_autonomy_values_get_a_new_version_and_past_versions_never_change(client: TestClient) -> None:
    from alembic import command
    from app import db
    from app.migrations import _config
    from app.policy.resolve import resolve_policy
    from app.services.policies import company_today
    from app.tenancy import scope_to_company
    company_id = _owner().company_id
    with db.admin_engine() as engine:
        with engine.begin() as conn:
            command.downgrade(_config(conn), "0032")
        with engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(text("SELECT set_config('app.system', 'on', true)"))
            version = conn.execute(text("SELECT COALESCE(MAX(version), 0) + 1 FROM policy_versions "
                                        "WHERE company_id = :c AND scope_key = 'company'"), {"c": company_id}).scalar()
            conn.execute(text(
                "INSERT INTO policy_versions (company_id, scope, scope_key, version, \"values\", effective_from, reason, "
                "created_by_email, created_at) VALUES (:c, 'company', 'company', :v, :vals, '2026-01-05', 'old levels', "
                "'owner@example.com', CURRENT_TIMESTAMP)"),
                {"c": company_id, "v": version,
                 "vals": '{"agent_autonomy": {"client_email": "draft", "internal_flag": "suggest"}}'})
        with engine.begin() as conn:
            command.upgrade(_config(conn), "head")  # 0033 converts; later migrations only add
        with engine.begin() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(text("SELECT set_config('app.system', 'on', true)"))
            rows = conn.execute(text("SELECT version, \"values\", created_by_email FROM policy_versions WHERE "
                                     "company_id = :c AND scope_key = 'company' AND version >= :v ORDER BY version"),
                                {"c": company_id, "v": version}).all()
    values = [r[1] if isinstance(r[1], dict) else __import__("json").loads(r[1]) for r in rows]
    assert values[0]["agent_autonomy"] == {"client_email": "draft", "internal_flag": "suggest"}  # untouched
    assert values[1]["agent_autonomy"] == {"client_email": "propose", "internal_flag": "propose"}
    assert [r[2] for r in rows] == ["owner@example.com", "system (migration 0033)"]
    with _db() as session:  # and an old value reads as propose wherever it is still in force
        scope_to_company(session, company_id)
        levels = resolve_policy(session, as_of=company_today(session, company_id)).get("agent_autonomy")
    assert set(levels.values()) == {"propose"}


# ------------------------------------------------------------------ isolation and no AI in the core
def test_another_company_never_sees_or_decides_a_proposal(client: TestClient, admin_headers: dict) -> None:
    from app.services.proposals import ProposalRefused
    from app.tools import REGISTRY, call, system_run
    from tests.conftest import login
    s = _setup(client, admin_headers)
    p = _propose_email(s)
    acme_id = make_company("acme", "boss@acme.example")
    acme = login(client, "boss@acme.example", OTHER_PASSWORD)
    assert client.get(PROPOSALS, headers=acme).json() == []
    assert client.get(f"{PROPOSALS}/{p.id}", headers=acme).status_code == 404
    assert client.post(f"{PROPOSALS}/{p.id}/accept", headers=acme, json={}).status_code == 404
    assert client.post(f"{PROPOSALS}/{p.id}/reject", headers=acme, json={"reason": "no"}).status_code == 404
    with system_run(acme_id, AGENT, REGISTRY) as ctx:  # Acme's agent can't aim at Kalven's client
        assert call(ctx, "list_clients") == []
        with pytest.raises(ProposalRefused, match="Not read in this run"):
            call(ctx, "propose_client_email", {
                "target_kind": "party", "target_id": s["party"], "party_id": s["party"],
                "message_type": "approval_request", "recipient_contact_ids": [s["pat"]], "subject": SUBJECT,
                "body": "Please approve the hours."})
    # an employee of the same company can't reach them at all; an admin can
    _, employee = make_user(client, admin_headers, "helper@example.com")
    assert client.get(PROPOSALS, headers=employee).status_code == 403
    _, other_admin = make_admin(client, admin_headers, "second.admin@example.com")
    assert [x["id"] for x in client.get(PROPOSALS, headers=other_admin).json()] == [p.id]


def test_the_agent_core_imports_no_ai_library() -> None:
    banned = re.compile(r"^\s*(from|import)\s+(langchain|langgraph|anthropic|openai|google\.genai|ollama)\b", re.M)
    root = Path(__file__).resolve().parents[1] / "app"
    for path in [*(root / "agents" / "core").glob("*.py"), root / "services" / "proposals.py",
                 root / "services" / "contact_limits.py", root / "email_kinds.py"]:
        assert not banned.search(path.read_text(encoding="utf-8")), path.name
