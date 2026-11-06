"""Purchase orders (Phase 3 Step 4): admins and the owner manage them; employees never see them.

A PO belongs to a bill-to party; its number is unique within that party. Its terms are versions
that are never edited: version 1 as issued, then one per amendment. An amendment may move the cap
up or down and the end date later or earlier, change the net terms and add a PDF, but never take
the cap below what approved hours already use, and never end the PO
before a day whose hours it already covers. The number, client, cap type, start date and rate stay
fixed. An assignment is on at most one PO on any day: linking it to, or extending, a PO whose dates
overlap another PO of the same assignment is refused.

The net terms and rate printed on the PO are compared with the client's payment_terms_days and each
linked assignment's bill rate. A difference is a flag for a person to resolve (audited); until
then the policy and the bill rate apply, and no invoice on the PO can reach Ready (Step 7).
Every change is audited.
"""
import hashlib
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app import images, storage
from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    AuditAction, CapType, Party, PoFlagKind, PoFlagResolution, PoStatus, PurchaseOrder,
    PurchaseOrderDocument, PurchaseOrderVersion, User,
)
from app.policy.resolve import resolve_policy
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.purchase_orders import PurchaseOrderRepository
from app.schemas import (
    PoAmendIn, PoAssignmentOut, PoDetailOut, PoFlagOut, PoFlagResolveIn, PoIn, PoOut, PoOverDayOut, PoVersionOut,
)
from app.services import audit, billing_rates
from app.services.billing_hours import Basis, approved_pieces
from app.services.po_usage import Usage, consume
from app.services.policies import company_today
from app.timeutil import as_utc

HOLD, BLOCK = "hold_for_amendment", "block"


def hours(minutes: int) -> str:
    return f"{minutes / 60:g} h"


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _party(db: Session, party_id: int) -> Party:
    party = PartyRepository(db).get(party_id)
    if party is None:
        raise NotFound("Client not found")
    return party


def _po(db: Session, po_id: int) -> PurchaseOrder:
    po = PurchaseOrderRepository(db).get(po_id)
    if po is None:
        raise NotFound("Purchase order not found")
    return po


def _latest(db: Session, po: PurchaseOrder) -> PurchaseOrderVersion:
    return PurchaseOrderRepository(db).versions([po.id])[po.id][-1]


def _label(po: PurchaseOrder, party: Party) -> str:
    return f"PO {po.number} ({party.name})"


# ---------------------------------------------------------------- usage and flags
def usage(db: Session, po: PurchaseOrder, version: PurchaseOrderVersion, assignment_ids: list[int],
          also_submission_ids: tuple[int, ...] = (), *, basis: Basis = "billing",
          also_confirmed: tuple[int, ...] = ()) -> Usage:
    """Billing basis: client-confirmed hours where the client's approval is required (Step 5),
    else internally approved ones. Internal basis: every internally approved hour."""
    pieces = approved_pieces(db, assignment_ids, version.start_date, version.end_date, also_submission_ids,
                             basis=basis, also_confirmed=also_confirmed)
    return consume(pieces, version.cap_minutes, version.cap_cents)


def overrun_behavior(db: Session, party_id: int, today: date) -> str:
    return str(resolve_policy(db, party_id=party_id, as_of=today).get("overrun_behavior"))


def _flags(db: Session, po: PurchaseOrder, version: PurchaseOrderVersion, assignment_ids: list[int],
           names: dict[int, str], today: date) -> list[PoFlagOut]:
    resolutions = PurchaseOrderRepository(db).resolutions([po.id])[po.id]

    def flag(kind: str, assignment_id: int | None, po_value: int, other: int, label: str) -> PoFlagOut:
        done = next((r for r in reversed(resolutions) if (r.kind, r.assignment_id, r.po_value, r.other_value)
                     == (kind, assignment_id, po_value, other)), None)
        return PoFlagOut(kind=kind, assignment_id=assignment_id, label=label, po_value=po_value, other_value=other,
                         resolved=done is not None, note=done.note if done else "",
                         resolved_by_email=done.resolved_by_email if done else "")

    out: list[PoFlagOut] = []
    terms = int(resolve_policy(db, party_id=po.party_id, as_of=today).get("payment_terms_days"))
    if version.net_terms_days is not None and version.net_terms_days != terms:
        out.append(flag(PoFlagKind.TERMS, None, version.net_terms_days, terms,
                        f"The PO says Net {version.net_terms_days}; the client's policy is Net {terms}"))
    if version.rate_cents is not None:
        rates = AssignmentRepository(db).bill_rates(assignment_ids)
        for assignment_id in assignment_ids:
            row = billing_rates.rate_on(rates[assignment_id], today)
            if row is not None and row.rate_cents != version.rate_cents:
                out.append(flag(PoFlagKind.RATE, assignment_id, version.rate_cents, row.rate_cents,
                                f"The PO says {money(version.rate_cents)}/h; {names.get(assignment_id, 'the')} bill rate "
                                f"is {money(row.rate_cents)}/h"))
    return out


def open_flags(db: Session, po: PurchaseOrder, today: date) -> list[str]:
    """The PO's terms or rate differences no one has resolved yet: they keep its invoices from Ready."""
    version = _latest(db, po)
    linked = PurchaseOrderRepository(db).assignment_ids([po.id])[po.id]
    return [f.label for f in _flags(db, po, version, linked, _names(db, linked), today) if not f.resolved]


def _names(db: Session, assignment_ids: list[int]) -> dict[int, str]:
    """{assignment id: "Jane Doe's"}, for flag labels and tables."""
    out = {}
    for a, u, _ in AssignmentRepository(db).list_with_names():
        if a.id in assignment_ids:
            out[a.id] = u.full_name or u.email
    return out


def _out(db: Session, po: PurchaseOrder, today: date, detail: bool = False) -> PoOut | PoDetailOut:
    repo = PurchaseOrderRepository(db)
    versions = repo.versions([po.id])[po.id]
    version = versions[-1]
    linked = repo.assignment_ids([po.id])[po.id]
    party = _party(db, po.party_id)
    used = usage(db, po, version, linked)
    names = _names(db, linked)
    flags = _flags(db, po, version, linked, {k: f"{v}'s" for k, v in names.items()}, today)
    base = dict(
        id=po.id, party_id=po.party_id, party_name=party.name, number=po.number, status=po.status,
        version=version.version, cap_type=version.cap_type, cap_minutes=version.cap_minutes,
        cap_cents=version.cap_cents, start_date=version.start_date, end_date=version.end_date,
        net_terms_days=version.net_terms_days, rate_cents=version.rate_cents, assignment_ids=linked,
        used_minutes=used.total.used_minutes, used_cents=used.total.used_cents,
        over_minutes=used.total.over_minutes, over_cents=used.total.over_cents,
        over_label="blocked" if overrun_behavior(db, po.party_id, today) == BLOCK else "held",
        unpriced_minutes=used.unpriced_minutes, open_flags=sum(not f.resolved for f in flags),
    )
    if not detail:
        return PoOut(**base)
    documents = {d.version for d in repo.documents(po.id)}
    assignments = {a.id: a for a, _, _ in AssignmentRepository(db).list_with_names() if a.id in linked}
    rates = AssignmentRepository(db).bill_rates(linked)
    return PoDetailOut(
        **base,
        versions=[PoVersionOut(
            version=v.version, cap_type=v.cap_type, cap_minutes=v.cap_minutes, cap_cents=v.cap_cents,
            start_date=v.start_date, end_date=v.end_date, net_terms_days=v.net_terms_days, rate_cents=v.rate_cents,
            reason=v.reason, created_by_email=v.created_by_email, created_at=as_utc(v.created_at),
            has_document=v.version in documents) for v in reversed(versions)],
        assignments=[PoAssignmentOut(
            assignment_id=a, user_name=names.get(a, ""), start_date=assignments[a].start_date,
            end_date=assignments[a].end_date,
            bill_rate_cents=(row.rate_cents if (row := billing_rates.rate_on(rates[a], today)) else None),
            used_minutes=used.by_assignment[a].used_minutes, used_cents=used.by_assignment[a].used_cents,
            over_minutes=used.by_assignment[a].over_minutes, over_cents=used.by_assignment[a].over_cents)
            for a in linked],
        over_days=[PoOverDayOut(work_date=day, assignment_id=a, user_name=names.get(a, ""), minutes=t.over_minutes,
                                cents=t.over_cents) for (day, a), t in sorted(used.over_days.items())],
        flags=flags,
    )


def list_pos(db: Session, actor: User) -> list[PoOut]:
    today = company_today(db, actor.company_id)
    return [_out(db, po, today) for po in PurchaseOrderRepository(db).all()]


def get_po(db: Session, actor: User, po_id: int) -> PoDetailOut:
    return _out(db, _po(db, po_id), company_today(db, actor.company_id), detail=True)  # type: ignore[return-value]


# ---------------------------------------------------------------- checks
def _caps(cap_type: str, cap_minutes: int | None, cap_cents: int | None) -> tuple[int | None, int | None]:
    need_hours, need_amount = cap_type in (CapType.HOURS, CapType.BOTH), cap_type in (CapType.AMOUNT, CapType.BOTH)
    if need_hours and cap_minutes is None:
        raise InvalidInput("Enter the PO's cap in hours")
    if need_amount and cap_cents is None:
        raise InvalidInput("Enter the PO's cap amount")
    return (cap_minutes if need_hours else None), (cap_cents if need_amount else None)


def _assignments(db: Session, po: PurchaseOrder, ids: list[int], start: date, end: date) -> list[int]:
    """The assignments, checked: each billed to the PO's party, and on no other PO whose dates overlap."""
    ids = sorted(set(ids))
    repo = AssignmentRepository(db)
    po_repo = PurchaseOrderRepository(db)
    others = po_repo.pos_of_assignments(ids)
    for assignment_id in ids:
        assignment = repo.get(assignment_id)
        if assignment is None:
            raise NotFound("Assignment not found")
        if assignment.party_id != po.party_id:
            raise InvalidInput("Every assignment on a PO must be billed to the PO's client")
        for other_id in others[assignment_id]:
            if other_id == po.id:
                continue
            other = po_repo.get(other_id)
            v = _latest(db, other) if other else None
            if other is not None and v is not None and v.start_date <= end and v.end_date >= start:
                raise Conflict(f"This assignment is already on PO {other.number} from {v.start_date.isoformat()} to "
                               f"{v.end_date.isoformat()}. POs of one assignment can't overlap")
    return ids


def _version(po: PurchaseOrder, number: int, cap_type: str, caps: tuple[int | None, int | None], start: date,
             end: date, net_terms: int | None, rate: int | None, reason: str, actor: User) -> PurchaseOrderVersion:
    if end < start:
        raise InvalidInput("The PO can't end before it starts")
    return PurchaseOrderVersion(
        purchase_order_id=po.id, version=number, cap_type=cap_type, cap_minutes=caps[0], cap_cents=caps[1],
        start_date=start, end_date=end, net_terms_days=net_terms, rate_cents=rate, reason=reason.strip(),
        created_by_id=actor.id, created_by_email=actor.email)


def _terms_dict(v: PurchaseOrderVersion) -> dict[str, object]:
    return {"cap_minutes": v.cap_minutes, "cap_cents": v.cap_cents, "end_date": v.end_date.isoformat(),
            "net_terms_days": v.net_terms_days}


# ---------------------------------------------------------------- changes
def stage_po(db: Session, actor: User, body: PoIn) -> tuple[PurchaseOrder, PurchaseOrderVersion, list[int]]:
    """Check everything, then stage the PO, its first version, its assignments and the audit entry.
    Nothing is staged when a check fails. The caller commits (or rolls back)."""
    party = _party(db, body.party_id)
    number = body.number.strip()
    if not number:
        raise InvalidInput("Enter the PO number")
    repo = PurchaseOrderRepository(db)
    if repo.find(party.id, number) is not None:
        raise Conflict(f"{party.name} already has PO {number}")
    caps = _caps(body.cap_type, body.cap_minutes, body.cap_cents)
    if body.end_date < body.start_date:
        raise InvalidInput("The PO can't end before it starts")
    po = PurchaseOrder(party_id=party.id, number=number, status=PoStatus.OPEN, created_by_email=actor.email)
    linked = _assignments(db, po, body.assignment_ids, body.start_date, body.end_date)
    repo.stage(po)
    version = _version(po, 1, body.cap_type, caps, body.start_date, body.end_date, body.net_terms_days,
                       body.rate_cents, body.reason, actor)
    repo.stage(version)
    repo.replace_assignments(po.id, linked)
    audit.record_policy(db, actor, AuditAction.PO_CREATED, _label(po, party), po.id, {
        "number": number, "cap_type": body.cap_type, **_terms_dict(version), "start_date": body.start_date.isoformat(),
        "rate_cents": body.rate_cents, "assignment_ids": linked, "reason": version.reason})
    return po, version, linked


def create_po(db: Session, actor: User, body: PoIn) -> PoDetailOut:
    po, _, _ = stage_po(db, actor, body)
    db.commit()
    return get_po(db, actor, po.id)


def cap_overrun_warning(db: Session, po: PurchaseOrder, version: PurchaseOrderVersion, linked: list[int],
                        today: date) -> str:
    """For a new PO whose cap is already below the hours approved on its assignments: what that
    means under the client's overrun_behavior. "" when everything fits."""
    used = usage(db, po, version, linked).total
    if not (used.over_minutes or used.over_cents):
        return ""
    if version.cap_minutes is not None and used.over_minutes:
        already, beyond = hours(used.used_minutes + used.over_minutes), hours(used.over_minutes)
    else:
        already, beyond = money(used.used_cents + used.over_cents), money(used.over_cents)
    if overrun_behavior(db, po.party_id, today) == BLOCK:
        return (f"{already} already used exceed this cap; {beyond} can't be client-confirmed or invoiced "
                "until the PO is amended")
    return f"{already} already used exceed this cap; {beyond} will be held until the PO is amended"


def staged_flags(db: Session, po: PurchaseOrder, version: PurchaseOrderVersion, linked: list[int],
                 today: date) -> list[str]:
    """The terms and rate differences a new PO would open (they keep its invoices from Ready)."""
    return [f.label for f in _flags(db, po, version, linked, _names(db, linked), today)]


def _open(po: PurchaseOrder) -> None:
    if po.status != PoStatus.OPEN:
        raise Conflict("This PO is closed. Reopen it to change it")


def amend(db: Session, actor: User, po_id: int, body: PoAmendIn) -> PoDetailOut:
    po = _po(db, po_id)
    _open(po)
    party = _party(db, po.party_id)
    repo = PurchaseOrderRepository(db)
    current = _latest(db, po)
    caps = _caps(current.cap_type, body.cap_minutes, body.cap_cents)
    version = _version(po, current.version + 1, current.cap_type, caps, current.start_date, body.end_date,
                       body.net_terms_days, current.rate_cents, body.reason, actor)
    if _terms_dict(version) == _terms_dict(current):
        raise InvalidInput("Nothing changed")
    linked = repo.assignment_ids([po.id])[po.id]
    used = usage(db, po, current, linked)
    # Never below what is already used (Step 7 adds what is invoiced).
    if caps[0] is not None and caps[0] < used.total.used_minutes:
        raise InvalidInput(f"Approved hours already use {hours(used.total.used_minutes)} of this PO: "
                           "the cap can't go below that")
    if caps[1] is not None and caps[1] < used.total.used_cents:
        raise InvalidInput(f"Approved hours already use {money(used.total.used_cents)} of this PO: "
                           "the cap can't go below that")
    if body.end_date < current.end_date:
        covered = approved_pieces(db, linked, body.end_date + timedelta(days=1), current.end_date, basis="internal")
        if covered:
            raise InvalidInput(f"There are approved hours on this PO after {body.end_date.isoformat()} "
                               f"(from {covered[0].work_date.isoformat()}): it can't end before them")
    if body.end_date > current.end_date:
        _assignments(db, po, linked, current.start_date, body.end_date)  # an extension must not overlap another PO
    repo.stage(version)
    changes = audit.diff(**{k: (v, _terms_dict(version)[k]) for k, v in _terms_dict(current).items()})
    reduced = [k for k in ("cap_minutes", "cap_cents") if (getattr(version, k) or 0) < (getattr(current, k) or 0)]
    if body.end_date < current.end_date:
        reduced.append("end_date")
    audit.record_policy(db, actor, AuditAction.PO_AMENDED, _label(po, party), po.id, {
        "version": version.version, **changes, "reduced": reduced, "reason": version.reason})
    db.commit()
    return get_po(db, actor, po.id)


def set_assignments(db: Session, actor: User, po_id: int, assignment_ids: list[int]) -> PoDetailOut:
    po = _po(db, po_id)
    _open(po)
    current = _latest(db, po)
    repo = PurchaseOrderRepository(db)
    before = repo.assignment_ids([po.id])[po.id]
    linked = _assignments(db, po, assignment_ids, current.start_date, current.end_date)
    if linked == before:
        return get_po(db, actor, po.id)
    repo.replace_assignments(po.id, linked)
    audit.record_policy(db, actor, AuditAction.PO_ASSIGNMENTS_SET, _label(po, _party(db, po.party_id)), po.id,
                        {"assignment_ids": {"from": before, "to": linked}})
    db.commit()
    return get_po(db, actor, po.id)


def set_status(db: Session, actor: User, po_id: int, status: str) -> PoDetailOut:
    po = _po(db, po_id)
    if po.status != status:
        before, po.status = po.status, status
        audit.record_policy(db, actor, AuditAction.PO_STATUS_SET, _label(po, _party(db, po.party_id)), po.id,
                            {"status": {"from": before, "to": status}})
        db.commit()
    return get_po(db, actor, po.id)


def resolve_flag(db: Session, actor: User, po_id: int, body: PoFlagResolveIn) -> PoDetailOut:
    """Record a person's decision on an open mismatch, for its current values."""
    po = _po(db, po_id)
    detail = get_po(db, actor, po.id)
    flag = next((f for f in detail.flags if f.kind == body.kind and f.assignment_id == body.assignment_id), None)
    if flag is None or flag.resolved:
        raise InvalidInput("There is no open mismatch like that on this PO")
    note = body.note.strip()
    if not note:
        raise InvalidInput("Say how the mismatch was resolved")
    PurchaseOrderRepository(db).stage(PoFlagResolution(
        purchase_order_id=po.id, kind=flag.kind, assignment_id=flag.assignment_id, po_value=flag.po_value,
        other_value=flag.other_value, note=note, resolved_by_email=actor.email))
    audit.record_policy(db, actor, AuditAction.PO_FLAG_RESOLVED, _label(po, _party(db, po.party_id)), po.id, {
        "kind": flag.kind, "assignment_id": flag.assignment_id, "po_value": flag.po_value,
        "other_value": flag.other_value, "note": note})
    db.commit()
    return get_po(db, actor, po.id)


# ---------------------------------------------------------------- documents
def add_document(db: Session, actor: User, po_id: int, version: int, data: bytes, filename: str) -> PoDetailOut:
    """The PDF of one version (the PO as issued, or an amendment). PDF only, one per version."""
    po = _po(db, po_id)
    repo = PurchaseOrderRepository(db)
    if version not in {v.version for v in repo.versions([po.id])[po.id]}:
        raise NotFound("PO version not found")
    if version in {d.version for d in repo.documents(po.id)}:
        raise Conflict(f"Version {version} already has its document")
    images.check_pdf_upload(data)
    key = storage.save_company_file(
        po.company_id, f"purchase-orders/{po.id}/v{version}-{hashlib.sha256(data).hexdigest()[:16]}.pdf", data)
    repo.stage(PurchaseOrderDocument(purchase_order_id=po.id, version=version, file_key=key,
                                     filename=Path(filename or "po.pdf").name[:255], created_by_email=actor.email))
    audit.record_policy(db, actor, AuditAction.PO_DOCUMENT_ADDED, _label(po, _party(db, po.party_id)), po.id,
                        {"version": version, "filename": filename})
    db.commit()
    return get_po(db, actor, po.id)


def document(db: Session, po_id: int, version: int) -> storage.StoredFile:
    po = _po(db, po_id)
    doc = next((d for d in PurchaseOrderRepository(db).documents(po.id) if d.version == version), None)
    file = storage.read_file(doc.file_key, "application/pdf") if doc else None
    if file is None:
        raise NotFound("Document not found")
    return file


# ---------------------------------------------------------------- timesheet approval warnings
def approval_warnings(db: Session, submission_id: int, pending: bool, first: date | None, last: date | None,
                      assignment_ids: list[int], today: date) -> list[str]:
    """What these hours do to their POs: hours of theirs beyond a cap. Approval for pay is never
    stopped; the warning says what happens on the billing side. `pending`: count the submission
    as if approved (shown before the admin approves)."""
    if not assignment_ids or first is None or last is None:
        return []
    repo = PurchaseOrderRepository(db)
    po_ids = sorted({p for ids in repo.pos_of_assignments(assignment_ids).values() for p in ids})
    out: list[str] = []
    for po_id in po_ids:
        po = repo.get(po_id)
        if po is None:
            continue
        version = _latest(db, po)
        if version.end_date < first or version.start_date > last:
            continue
        linked = repo.assignment_ids([po.id])[po.id]
        # Internal basis: what these hours will do once the client confirms them.
        used = usage(db, po, version, linked, (submission_id,) if pending else (), basis="internal")
        over = sum(t.over_minutes for (day, a), t in used.over_days.items()
                   if a in assignment_ids and first <= day <= last)
        if not over:
            continue
        party = _party(db, po.party_id)
        cap = " and ".join(x for x in (hours(version.cap_minutes) if version.cap_minutes is not None else "",
                                       money(version.cap_cents) if version.cap_cents is not None else "") if x)
        then = ("can't be client-confirmed or invoiced until the PO is amended"
                if overrun_behavior(db, po.party_id, today) == BLOCK else "are held off invoices until the PO is amended")
        out.append(f"{_label(po, party)}: {hours(over)} of these hours are beyond its {cap} cap. "
                   f"They are approved for pay, but {then}.")
    return out

