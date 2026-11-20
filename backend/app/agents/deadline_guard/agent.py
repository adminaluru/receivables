"""The Deadline guard (P6-02, Step 7): every day, for each company, internal flags about billing
deadlines, approved hours not billed, and POs that end while someone is still assigned past them.

Code decides everything except the wording (D-24: rules decide, the model only writes):

    1. Re-check: each of this company's open Deadline guard flags that is no longer true is closed
       (status closed, reason resolved): the invoice was submitted, the hours were billed, the PO
       end moved or no one is assigned past it.
    2. Read what to flag today (upcoming_deadlines, services/deadlines.py), most urgent first.
    3. Skip a record whose step was already raised (only a closed flag frees its step). Unbilled
       ageing is only ever listed for clients with no submission window (services/deadlines.py): for a
       windowed client the due and overdue flags are the warning (owner 2026-11-19).
    4. For each of the rest: ask the model for the wording (agents/core/drafting.py: checks, one
       retry, the fixed sentence as a fallback) and raise the flag through propose_internal_flag,
       with every fact of its kind (stable ones compared at accept; counts worked out when viewed).
    5. Limits, never silent: at the daily cap it stops and logs cap_reached with the number not
       raised; when less than one model call's time is left it raises the rest with their fixed
       sentences and logs time_limit_reached with that number.
    6. In the public demo every flag gets its fixed sentence (demo_standard_wording), no model call.

The model never sees a name: the request lists only the kind, the step and the placeholders.
"""
import time
from datetime import date, datetime, time as day_time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app import clock
from app.agents.core import drafting
from app.agents.core.agents import AgentDef, prompt, register
from app.agents.deadline_guard.drafts import SPECS
from app.config import get_settings
from app.models import AgentProposal, ProposalAction, ProposalStatus
from app.services import deadlines, proposals
from app.services.deadlines import DeadlineItemOut
from app.services.proposals import CapReached, ProposalRefused
from app.tools import call

NAME = "deadline-guard"
VERSION = "1.0"
PROMPT_VERSION = "v1"
TOOLS = ("upcoming_deadlines", "deadline_facts", "propose_internal_flag")
# Facts the app itself can never change for a flag that exists (an ended period's deadline uses the
# rule of its last day, and a new rule starts today or later): a change means a correction made
# outside the app, logged as fact_changed_outside_app when an accept is refused for it.
OUTSIDE_APP_FACTS = frozenset({"deadline", "period"})
# The public demo (APP_ENV=demo) shows standard wording only, with its own reason, until the Ollama
# run meets its targets (owner 2026-11-19): no model call at all. Only this agent; switching AI
# wording on in the demo is a later, separate change. The eval harness refuses to run as the demo.
DEMO_WORDING = "demo_standard_wording"

# placeholder -> (field of deadline_facts, format, counted from today)
_PERIOD = {"client_name": ("client_name", "text", None), "period": ("period", "text", None),
           "deadline": ("deadline", "date", None), "late_effect": ("late_effect", "text", None)}
_FACTS = {
    "submission_due": {**_PERIOD, "days_left": ("deadline", "days_left", "until")},
    "submission_overdue": {**_PERIOD, "days_overdue": ("deadline", "days", "since")},
    "unbilled_aging": {"client_name": ("client_name", "text", None), "period": ("period", "text", None),
                       "unbilled_hours": ("unbilled_minutes", "hours", None),
                       "age_days": ("period_end", "days", "since")},
    "po_ending": {"po_number": ("po_number", "text", None), "po_issuer": ("po_issuer", "text", None),
                  "po_end": ("po_end", "date", None), "people_past_end": ("people_past_end", "people", None),
                  "client_name": ("client_name", "text", None)},
}
_MEANING = {
    "client_name": "the client", "period": "the billing period", "deadline": "the last day to submit the invoice",
    "days_left": 'time left before the deadline, e.g. "3 days"', "days_overdue": 'how late it is, e.g. "4 days"',
    "late_effect": "what the client's rules say happens to a late invoice",
    "unbilled_hours": 'approved hours not yet billed, e.g. "8.5 hours"',
    "age_days": 'days since the period ended, e.g. "30 days"', "po_number": "the purchase order number",
    "po_issuer": "who issued the PO", "po_end": "the PO's last day",
    "people_past_end": 'people still assigned past the PO end, e.g. "1 person"',
}


def _record(item: DeadlineItemOut) -> dict:
    if item.kind == "po_ending":
        return {"po_id": item.po_id}
    return {"party_id": item.party_id, "period_start": item.period_start.isoformat()}


def _target(item: DeadlineItemOut) -> tuple[str, int]:
    return ("po", item.po_id) if item.kind == "po_ending" else ("party", item.party_id)


def _step_words(item: DeadlineItemOut) -> str:
    match item.kind:
        case "submission_due":
            return "the last day or 1 day left" if item.step.split("-", 1)[1] == "1" else "within the warning period"
        case "submission_overdue":
            return "the deadline has passed"
        case "unbilled_aging":
            return f"not billed {item.bucket} days or more after the period ended"
    return "the PO ends soon"


def request(item: DeadlineItemOut, facts: deadlines.DeadlineFactsOut) -> str:
    """The model's request for one flag: kind, step and placeholders. No name and no record data."""
    spec = SPECS[item.kind]
    lines = [f"Kind of note: {item.kind.replace('_', ' ')}", f"Step: {_step_words(item)}", "Placeholders you may use:"]
    lines += [f"- {{{{{n}}}}}: {_MEANING[n]}" for n in sorted(spec.allowed)]
    need = [" or ".join(f"{{{{{n}}}}}" for n in sorted(group)) for group in spec.required]
    lines.append("It must contain: " + "; and ".join(need))
    if item.kind in ("submission_due", "submission_overdue"):
        void = facts.late_effect == deadlines.LATE_EFFECTS["void"]
        lines.append("The client will not pay an invoice submitted late: " + ("yes" if void else "no"))
    return "\n".join(lines)


def _flag_facts(item: DeadlineItemOut) -> dict:
    record = _record(item)
    out = {}
    for name, (path, fmt, counted) in _FACTS[item.kind].items():
        out[name] = {"tool": "deadline_facts", "args": record, "path": path, "format": fmt}
        if counted:
            out[name] |= {"counted": counted, "zone_path": "time_zone"}
    return out


def _expiry(item: DeadlineItemOut, facts: deadlines.DeadlineFactsOut) -> dict:
    """Due: at the end of its deadline day in the client's zone. PO ending: at the end of the PO's last
    day. Overdue and ageing: never (they stay useful until someone acts)."""
    last = item.deadline if item.kind == "submission_due" else facts.po_end if item.kind == "po_ending" else None
    if last is None:
        return {"expires": "never"}
    end = datetime.combine(last + timedelta(days=1), day_time(), ZoneInfo(facts.time_zone)).astimezone(timezone.utc)
    return {"expires": "at_deadline", "deadline": end.isoformat()}


def _open_flags(db, company_id: int) -> list[AgentProposal]:
    return list(db.scalars(select(AgentProposal).where(
        AgentProposal.company_id == company_id, AgentProposal.agent == NAME,
        AgentProposal.status == ProposalStatus.PROPOSED)))


def no_longer_true(db, p: AgentProposal) -> str | None:
    """Why one of this agent's flags no longer holds; None while it still does."""
    step = proposals.step_of(p) or ""
    try:
        if p.target_kind == "po":
            f = deadlines.facts(db, po_id=p.target_id)
            if f.people_past_end == 0:
                return "no one is assigned past the PO end any more"
            lead = deadlines.po_lead_days(db, f.party_id)
            if f.po_end is not None and (f.po_end - deadlines.today_for(db, f.party_id)).days > lead:
                return "the PO end moved later"
            return None
        start = date(int(step[:4]), int(step[4:6]), int(step[6:8]))
        f = deadlines.facts(db, party_id=p.target_id, period_start=start)
    except (ValueError, deadlines.NotFound):
        return "its record no longer exists"
    if "-aging-" in step:
        return "the hours were billed" if f.unbilled_minutes == 0 else None
    return "the invoice was submitted" if f.submitted else None


def _blocked(db, company_id: int) -> set[str]:
    """Dedupe keys this agent may not raise again: every flag not closed as resolved."""
    return set(db.scalars(select(AgentProposal.dedupe_key).where(
        AgentProposal.company_id == company_id, AgentProposal.agent == NAME,
        AgentProposal.status != ProposalStatus.CLOSED)))


def run(ctx, payload: dict) -> None:
    db = ctx.db
    # 1. close what is no longer true
    for p in _open_flags(db, ctx.company_id):
        why = no_longer_true(db, p)
        if why and proposals.close_resolved(db, p, why):
            ctx.trace("closed_resolved", {"proposal_id": p.id}, "ok", why, time.perf_counter())
    db.commit()
    # 2-3. what to raise today
    items = call(ctx, "upcoming_deadlines")
    blocked = _blocked(db, ctx.company_id)
    system = prompt(NAME, PROMPT_VERSION)
    limit = get_settings().agent_model_call_seconds
    demo = get_settings().is_demo
    short_of_time = 0
    todo = [item for item in items  # a step already raised stays raised until it is closed as resolved
            if proposals.step_key(NAME, ProposalAction.INTERNAL_FLAG, *_target(item), item.step) not in blocked]
    for i, item in enumerate(todo):
        kind, target_id = _target(item)
        facts = call(ctx, "deadline_facts", _record(item))
        spec = SPECS[item.kind]
        if demo:  # the public demo: standard wording only, no model call (owner 2026-11-19)
            ctx.trace("template_fallback", {"kind": spec.kind, "why": DEMO_WORDING}, "ok", "", time.perf_counter())
            text, wording = spec.fallback, DEMO_WORDING
        elif short_of_time or (ctx.deadline is not None and ctx.deadline - clock.monotonic() < limit):
            short_of_time += 1  # 5. no time for the model: the fixed sentence, counted below
            text, wording = spec.fallback, "time_limit_reached"
        else:
            draft = drafting.draft(ctx, spec, system=system, user=request(item, facts))
            text, wording = draft.text, draft.why_fallback
        try:
            call(ctx, "propose_internal_flag", {
                "target_kind": kind, "target_id": target_id, "text": text, "step": item.step,
                "standard_wording": wording,
                "facts": _flag_facts(item), **_expiry(item, facts)})
        except CapReached:
            ctx.trace("cap_reached", {"not_raised": len(todo) - i}, "refused",
                      "the daily limit of proposals was reached", time.perf_counter())
            break
        except ProposalRefused:
            continue  # raised by another run meanwhile, or refused by a check: traced by the tool call
    if short_of_time:
        ctx.trace("time_limit_reached", {"fixed_sentences": short_of_time}, "ok",
                  "raised with their fixed sentences: not enough time left for the AI", time.perf_counter())


AGENT = register(AgentDef(name=NAME, version=VERSION, tools=TOOLS, run=run, prompt_version=PROMPT_VERSION,
                          daily=True, no_longer_true=no_longer_true, outside_app_facts=OUTSIDE_APP_FACTS,
                          off_in_production=True))
