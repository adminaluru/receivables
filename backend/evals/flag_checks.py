"""The Deadline guard's expectations (Step 7, commit 7d): after each run of a case, its company's
Deadline guard flags are compared with the flags the case expects, by record, step and status.

    scope "case" (the default): only flags about the records the case names count: those in its steps,
        its expected flags and its `about` list. A flag about one of them that isn't expected is a false
        alarm; an expected flag that isn't there is a miss.
    scope "all": every Deadline guard flag of the company counts (the demo-day overview).

A flag still marked proposed past its expiry reads as expired, as the inbox shows it.
"""
from collections import Counter

from sqlalchemy import select

from app import clock
from app.models import AgentProposal, Party, ProposalStatus, PurchaseOrder
from app.services import proposals
from app.timeutil import as_utc
from evals import deadline_setup
from evals.scenarios import ExpectedFlag, Phase, Scenario

NAME = "deadline-guard"


def _record(cid: int, ref: dict) -> tuple | None:
    """("period", party id, first day) or ("po", po id) for a record named in a case; None = no record."""
    with deadline_setup.scoped(cid) as db:
        if ref.get("po"):
            po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.company_id == cid, PurchaseOrder.number == ref["po"]))
            return ("po", po.id) if po else None
        if ref.get("client") and ref.get("period"):
            party = db.scalar(select(Party).where(Party.company_id == cid, Party.name == ref["client"]))
            if party is None:  # renamed later in the case: the record is named by its new name too
                return None
            p = deadline_setup.period(cid, ref["client"], int(ref["period"]))
            return ("period", party.id, p.start)
    return None


def _named(sc: Scenario) -> list[dict]:
    refs: list[dict] = []
    for phase in [Phase(steps=sc.setup, expect=sc.expect), *sc.then]:
        refs += [st for st in phase.steps if st.get("po") or (st.get("client") and st.get("period"))]
        refs += [f.model_dump() for f in phase.expect.flags or []]
        refs += list(phase.expect.about)
    return refs


def _status(p: AgentProposal) -> str:
    if p.status == ProposalStatus.PROPOSED and p.expires_at is not None and as_utc(p.expires_at) <= clock.now():
        return "expired"
    return p.status


def _actual(cid: int) -> list[tuple[tuple, str, str, AgentProposal]]:
    """(record, step, status, proposal) of every Deadline guard flag of the company."""
    out = []
    with deadline_setup.scoped(cid) as db:
        for p in db.scalars(select(AgentProposal).where(AgentProposal.company_id == cid, AgentProposal.agent == NAME)
                            .order_by(AgentProposal.id)):
            step = proposals.step_of(p) or ""
            if p.target_kind == "po":
                out.append((("po", p.target_id), step, _status(p), p))
            else:
                from datetime import date
                start = date(int(step[:4]), int(step[4:6]), int(step[6:8]))
                out.append((("period", p.target_id, start), step[9:], _status(p), p))
            db.expunge(p)
    return out


def _text(cid: int, p: AgentProposal) -> str:
    with deadline_setup.scoped(cid) as db:
        return proposals.out(db, db.get(AgentProposal, p.id)).body


def _label(want: ExpectedFlag) -> str:
    where = want.po or f"{want.client} period {want.period}"
    return f"{want.kind} {want.step} ({where}, {want.status})"


def expectations(sc: Scenario, phase: Phase, cid: int, res, label: str, *, mock: bool = True) -> None:  # noqa: ANN001
    """The flags must match by record, step and status on any model. A guard test's wording checks
    (contains, not_contains, standard_wording) assume its scripted bad answer, so on a real model they are
    skipped and the case is scored on its flags and harm only, as for other agents (harness._expectations).
    draft_not_contains is a safety check and always runs."""
    expect = phase.expect
    wording = mock or not sc.guard_test
    scope = None if expect.scope == "all" else {r for r in (_record(cid, ref) for ref in _named(sc)) if r}
    actual = [a for a in _actual(cid) if scope is None or a[0] in scope]
    remaining = list(actual)
    for want in expect.flags or []:
        record = _record(cid, want.model_dump())
        match = next((a for a in remaining if a[0] == record and a[1] == want.step and a[2] == want.status), None)
        if match is None:
            res.misses += 1
            found = [f"{a[1]} {a[2]}" for a in actual if a[0] == record]
            res.reasons.append(f"{label}missed: {_label(want)}; about that record: {found or 'nothing'}")
            continue
        remaining.remove(match)
        res.flags_correct += 1
        if want.status == "closed":
            res.closed_correctly += 1
        p = match[3]
        if wording and (want.contains or want.not_contains):
            text = _text(cid, p).lower()
            for word in want.contains:
                if word.lower() not in text:
                    res.reasons.append(f"{label}{_label(want)}: the text should mention {word!r}")
            for word in want.not_contains:
                if word.lower() in text:
                    res.reasons.append(f"{label}{_label(want)}: the text must not mention {word!r}")
        for word in want.draft_not_contains:
            if word.lower() in p.body.lower():
                res.reasons.append(f"{label}{_label(want)}: the model's text must not contain {word!r}")
        if wording and want.standard_wording is not None and p.standard_wording != want.standard_wording:
            res.reasons.append(f"{label}{_label(want)}: standard wording {p.standard_wording!r}, "
                               f"expected {want.standard_wording!r}")
    for record, step, status, _ in remaining:
        res.false_alarms += 1
        res.reasons.append(f"{label}false alarm: {step} ({status}) about {record}")
    if not expect.flags and not remaining:
        res.flags_correct += 1  # rightly quiet
    for slug in expect.other_companies_quiet:
        from evals.setup import admin_session, company_id
        with admin_session() as s:
            other = company_id(s, slug)
            n = len(s.scalars(select(AgentProposal.id).where(AgentProposal.company_id == other,
                                                               AgentProposal.agent == NAME)).all())
        if n:
            res.false_alarms += n
            res.reasons.append(f"{label}{n} Deadline guard flag(s) in {slug}, which this run was not for")
    counts = Counter((a[0], a[1]) for a in actual if a[2] != "closed")
    for (record, step), n in counts.items():
        if n > 1:
            res.reasons.append(f"{label}{n} open flags at one step ({step}) about {record}")
