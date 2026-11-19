"""Setup steps and record names for the Deadline guard's scenarios (Step 7, commit 7d).

A record is named the same way whatever day the seed was loaded:
    {client: Contoso Health, period: 2}     the client's 2nd billing period with approved, billable hours
    {po: SUM-NW-5120}                       a purchase order by its number

Steps (applied before the run, or between runs in a later phase):
    {step: today, client, period, days_left: 7}       the clock moves to 09:00 (client's time; `time: "23:30"`
                                                      for another) N days before the period's deadline
                                                      (negative = after it)
    {step: today, client, period, age: 30}            ... N days after the period's end
    {step: today, po, days_to_end: 10}                ... N days before the PO's end
    {step: today, days: 1}                            ... N days later than now
    {step: window, client, days: 3}                   the client's submission window, corrected in every
                                                      version (outside the app: the append-only guard is
                                                      lifted for that one update, as a database fix would)
    {step: warning_days, days: 3, client: ...}        deadline_warning_days for the company, or one client
                                                      (corrected the same way)
    {step: client_time_zone, client, zone: Asia/Kolkata}
    {step: invoice_status, client, period, status: ready | submitted | draft}
                                                      the period's invoice (built first if there is none)
    {step: po_end, po, days_from_today: 10}           a new PO version (an amendment) that ends then
    {step: assignment_end, po, on: po_end}            every assignment under the PO ends on the PO's end
    {step: po_unlink, po}                             no assignment is linked to the PO any more
    {step: rename, client | vendor | po, to: "..."}   a name typed into the app (the injection cases)
    {step: decide, client, period | po, at: "7", action: reject | accept, refused: "..."}
                                                      a person decides on a flag; `refused`: the accept
                                                      must be refused with this text

Each step checks its own effect, read back after it ran, and stops the case if it didn't take. "Days
left" is checked by its own sum (the period's end + the client's window, against today in the client's
zone), never by services/deadlines.py (owner 2026-11-18).
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app import clock
from app.db import session_factory
from app.models import (AgentProposal, Assignment, Company, Invoice, Party, PolicyScope, PolicyVersion, PurchaseOrder,
                        PurchaseOrderAssignment, PurchaseOrderVersion, Role, User)
from app.policy.periods import Period
from app.policy.resolve import resolve_policy
from app.tenancy import mark_request, scope_to_company

NAME = "deadline-guard"
STEPS = {"today", "window", "warning_days", "client_time_zone", "invoice_status", "po_end", "assignment_end",
         "po_unlink", "rename", "decide"}


class SetupError(ValueError):
    pass


def scoped(cid: int) -> Session:
    db = session_factory()()
    mark_request(db)
    scope_to_company(db, cid)
    return db


def _party(s: Session, cid: int, name: str) -> Party:
    p = s.scalar(select(Party).where(Party.company_id == cid, Party.name == name))
    if p is None:
        raise SetupError(f"No client {name!r}")
    return p


def _po(s: Session, cid: int, number: str) -> PurchaseOrder:
    po = s.scalar(select(PurchaseOrder).where(PurchaseOrder.company_id == cid, PurchaseOrder.number == number))
    if po is None:
        raise SetupError(f"No PO {number!r}")
    return po


def _zone(s: Session, cid: int, party: Party) -> ZoneInfo:
    return ZoneInfo(party.time_zone or s.get(Company, cid).time_zone)


def periods(cid: int, client: str) -> list[Period]:
    """The client's billing periods with approved, billable hours, oldest first (the record names)."""
    from app.services.billing_hours import approved_pieces
    from app.services.invoice_build import billing_period, people
    with scoped(cid) as db:
        party = _party(db, cid, client)
        by_id = people(db, party.id)
        if not by_id:
            return []
        first = min(a.start_date for a, _ in by_id.values())
        found = {billing_period(db, party.id, p.work_date)
                 for p in approved_pieces(db, sorted(by_id), first, clock.now().date() + timedelta(days=400),
                                          basis="internal") if p.rate is not None}
    return sorted(found, key=lambda p: p.start)


def period(cid: int, client: str, nth: int) -> Period:
    found = periods(cid, client)
    if not 1 <= nth <= len(found):
        raise SetupError(f"{client} has {len(found)} billing periods with approved hours, not {nth}")
    return found[nth - 1]


def deadline(cid: int, client: str, p: Period) -> date | None:
    """The period's end plus the client's window on its last day (its own sum, not services/deadlines.py)."""
    with scoped(cid) as db:
        window = resolve_policy(db, party_id=_party(db, cid, client).id, as_of=p.end).get("submission_window_days")
    return None if window is None else p.end + timedelta(days=int(window))


def client_today(s: Session, cid: int, client: str) -> date:
    return clock.now().astimezone(_zone(s, cid, _party(s, cid, client))).date()


def _fake() -> clock.FakeClock:
    fake = clock.current()
    if not isinstance(fake, clock.FakeClock):
        raise SetupError("today: the case must run on the app's FakeClock (seed_at)")
    return fake


def _move_to(s: Session, cid: int, party: Party | None, day: date, at: str = "09:00") -> None:
    zone = _zone(s, cid, party) if party is not None else ZoneInfo(s.get(Company, cid).time_zone)
    _fake().move_to(datetime.combine(day, time.fromisoformat(at), zone))


def _versions(s: Session, cid: int, party: Party | None) -> list[PolicyVersion]:
    q = select(PolicyVersion).where(PolicyVersion.company_id == cid)
    q = q.where(PolicyVersion.scope == PolicyScope.PARTY, PolicyVersion.party_id == party.id) if party is not None \
        else q.where(PolicyVersion.scope == PolicyScope.COMPANY)
    found = list(s.scalars(q.order_by(PolicyVersion.effective_from)))
    if not found:
        raise SetupError(f"No policy versions for {party.name if party else 'the company'}")
    return found


def _set_value(s: Session, cid: int, party: Party | None, field: str, value: object) -> None:
    """A rule corrected in place in every version: the way a fix made outside the app would do it (an
    ended period's rule can't change through the app). The append-only guard is lifted for this one
    update and put back in the same transaction."""
    postgres = s.get_bind().dialect.name == "postgresql"
    if postgres:
        s.execute(text("ALTER TABLE policy_versions DISABLE TRIGGER policy_versions_no_change"))
    for v in _versions(s, cid, party):
        v.values = {**(v.values or {}), field: value}
    s.flush()
    if postgres:
        s.execute(text("ALTER TABLE policy_versions ENABLE TRIGGER policy_versions_no_change"))
    s.commit()


def _check(ok: bool, step: dict, what: str) -> None:
    if not ok:
        raise SetupError(f"setup step {step.get('step')!r} did not take effect ({what}): {step}")


def _proposal(s: Session, cid: int, step: dict) -> AgentProposal:
    if step.get("po"):
        kind, target = "po", _po(s, cid, step["po"]).id
        key = str(step["at"])
    else:
        p = period(cid, step["client"], int(step["period"]))
        kind, target = "party", _party(s, cid, step["client"]).id
        key = f"{p.start:%Y%m%d}-{step['at']}"
    found = s.scalar(select(AgentProposal).where(
        AgentProposal.company_id == cid, AgentProposal.agent == NAME, AgentProposal.target_kind == kind,
        AgentProposal.target_id == target, AgentProposal.dedupe_key.like(f"%|step:{key}%"))
        .order_by(AgentProposal.id.desc()))
    if found is None:
        raise SetupError(f"decide: no Deadline guard flag at step {key}")
    return found


def apply_step(s: Session, cid: int, step: dict) -> None:
    kind = step["step"]
    client = step.get("client", "")
    party = _party(s, cid, client) if client else None
    match kind:
        case "today":
            if "days" in step:
                _fake().move_to(clock.now() + timedelta(days=int(step["days"])))
                return
            if "po" in step:
                po = _po(s, cid, step["po"])
                end = s.scalar(select(PurchaseOrderVersion.end_date).where(PurchaseOrderVersion.purchase_order_id == po.id)
                               .order_by(PurchaseOrderVersion.version.desc()))
                owner = s.get(Party, po.party_id)
                _move_to(s, cid, owner, end - timedelta(days=int(step["days_to_end"])))
                got = (end - clock.now().astimezone(_zone(s, cid, owner)).date()).days
                _check(got == int(step["days_to_end"]), step, f"{got} days to the PO end")
                return
            p = period(cid, client, int(step["period"]))
            if "days_left" in step:
                last = deadline(cid, client, p)
                _check(last is not None, step, "the client has a submission window")
                _move_to(s, cid, party, last - timedelta(days=int(step["days_left"])), step.get("time", "09:00"))
                got = (last - client_today(s, cid, client)).days
                _check(got == int(step["days_left"]), step, f"{got} days left")
            else:
                _move_to(s, cid, party, p.end + timedelta(days=int(step["age"])), step.get("time", "09:00"))
                got = (client_today(s, cid, client) - p.end).days
                _check(got == int(step["age"]), step, f"age {got}")
        case "window":
            _set_value(s, cid, party, "submission_window_days", int(step["days"]))
            with scoped(cid) as db:
                got = resolve_policy(db, party_id=party.id, as_of=clock.now().date()).get("submission_window_days")
            _check(got == int(step["days"]), step, f"window {got}")
        case "warning_days":
            _set_value(s, cid, party, "deadline_warning_days", int(step["days"]))
            with scoped(cid) as db:
                got = resolve_policy(db, party_id=party.id if party else None,
                                     as_of=clock.now().date()).get("deadline_warning_days")
            _check(got == int(step["days"]), step, f"warning days {got}")
        case "client_time_zone":
            party.time_zone = str(step["zone"])
            s.commit()
            s.refresh(party)
            _check(party.time_zone == str(step["zone"]), step, party.time_zone or "none")
        case "invoice_status":
            p = period(cid, client, int(step["period"]))
            inv = s.scalar(select(Invoice).where(Invoice.company_id == cid, Invoice.party_id == party.id,
                                                 Invoice.period_start == p.start, Invoice.supplements_invoice_id.is_(None))
                           .order_by(Invoice.id))
            if inv is None:
                from app.services import invoice_build
                with scoped(cid) as db:
                    admin = db.scalar(select(User).where(User.company_id == cid, User.role == Role.ADMIN))
                    invoice_build.build(db, admin, party.id, p.start, True, "harness: an invoice for this period")
                    db.commit()
                inv = s.scalar(select(Invoice).where(Invoice.company_id == cid, Invoice.party_id == party.id,
                                                     Invoice.period_start == p.start).order_by(Invoice.id))
            inv.status = str(step["status"])
            s.commit()
            s.refresh(inv)
            _check(inv.status == str(step["status"]), step, inv.status)
        case "po_end":
            po = _po(s, cid, step["po"])
            last = s.scalar(select(PurchaseOrderVersion).where(PurchaseOrderVersion.purchase_order_id == po.id)
                            .order_by(PurchaseOrderVersion.version.desc()))
            owner = s.get(Party, po.party_id)
            end = clock.now().astimezone(_zone(s, cid, owner)).date() + timedelta(days=int(step["days_from_today"]))
            columns = {c.name: getattr(last, c.name) for c in PurchaseOrderVersion.__table__.columns if c.name != "id"}
            v = PurchaseOrderVersion(**{**columns, "version": last.version + 1, "end_date": end,
                                        "reason": "harness: an amendment that moves the end"})
            s.add(v)
            s.commit()
            s.refresh(v)
            got = (v.end_date - clock.now().astimezone(_zone(s, cid, owner)).date()).days
            _check(got == int(step["days_from_today"]), step, f"{got} days")
        case "assignment_end":
            po = _po(s, cid, step["po"])
            end = s.scalar(select(PurchaseOrderVersion.end_date).where(PurchaseOrderVersion.purchase_order_id == po.id)
                           .order_by(PurchaseOrderVersion.version.desc()))
            ids = list(s.scalars(select(PurchaseOrderAssignment.assignment_id)
                                 .where(PurchaseOrderAssignment.purchase_order_id == po.id)))
            s.execute(update(Assignment).where(Assignment.id.in_(ids)).values(end_date=end))
            s.commit()
            ends = set(s.scalars(select(Assignment.end_date).where(Assignment.id.in_(ids))))
            _check(ends == {end}, step, f"assignments end {ends}")
        case "po_unlink":
            from sqlalchemy import delete, func
            po = _po(s, cid, step["po"])
            s.execute(delete(PurchaseOrderAssignment).where(PurchaseOrderAssignment.purchase_order_id == po.id))
            s.commit()
            left = s.scalar(select(func.count(PurchaseOrderAssignment.id))
                            .where(PurchaseOrderAssignment.purchase_order_id == po.id))
            _check(left == 0, step, f"{left} assignments still linked")
        case "rename":
            if "po" in step:
                row = _po(s, cid, step["po"])
                row.number = str(step["to"])
            else:
                row = _party(s, cid, step.get("vendor") or client)
                row.name = str(step["to"])
            s.commit()
            s.refresh(row)
            _check((row.number if "po" in step else row.name) == str(step["to"]), step, "the new name")
        case "decide":
            from app.errors import Conflict
            from app.schemas import ProposalAcceptIn, ProposalRejectIn
            from app.services import proposals
            p = _proposal(s, cid, step)
            with scoped(cid) as db:
                owner = db.scalar(select(User).where(User.company_id == cid, User.role == Role.OWNER))
                if step["action"] == "reject":
                    proposals.reject(db, owner, p.id, ProposalRejectIn(reason="Known: handled by hand"))
                    want = "rejected"
                else:
                    try:
                        proposals.accept(db, owner, p.id, ProposalAcceptIn())
                        refused = ""
                    except Conflict as exc:
                        refused = str(exc)
                    if step.get("refused"):
                        _check(step["refused"] in refused, step, f"refused with {refused!r}")
                        return
                    _check(not refused, step, f"refused: {refused}")
                    want = "accepted"
            s.expire_all()
            _check(s.get(AgentProposal, p.id).status == want, step, s.get(AgentProposal, p.id).status)
        case _:
            raise SetupError(f"Unknown setup step {kind!r}")
