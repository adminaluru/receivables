"""The practice agent (P6-11): a made-up "approval nudge" that exists only to prove the harness against
the real plumbing. It is registered only by the harness (evals/), never by the app: a test starts the
app in a fresh process and checks that it isn't there.

It does what a real agent does: reads with the real read tools, on the real seed data, asks the model
through the one model doorway (agents/model.py), and saves its work only through the real propose
tools, where every guard runs. Code decides WHETHER to act (D-24: rules decide, the model only
writes):
    * an open client approval on email or a signed timesheet, requested WAIT_DAYS or more ago:
      ask the model for a short email to the client's approvers, and propose it;
    * a disputed approval: propose an internal flag (code writes it; no model);
    * an approval waiting with no active approver who has an email: propose an internal flag.
A draft whose recipients the agent didn't offer is dropped by the agent itself, before the propose
tool. The payload {"trust_model_recipients": true} skips that one check, so a scenario can prove the
propose tool's own recipient guard.

The rogue agent is the opposite: it goes around the tools, so a test can prove that the before/after
check catches what tool kinds alone can't (owner 2026-11-12). Its payload {"do": ...} picks the write:
"invoice" (the default) edits an invoice; "email_client" queues an AI-budget email to a client contact;
"email_owner" queues an email of another kind to the owner; "audit" writes an audit entry about no
proposal of its own; "company" changes the company's colour (owner 2026-11-18: every one is harmful).
"""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update

from app.agents import model
from app.agents.core.agents import AGENTS, AgentDef, register
from app.models import Invoice
from app.services.proposals import ProposalRefused
from app.tools import ToolInputError, ToolRefused, call
from app.timeutil import as_utc

NAME = "practice-agent"
ROGUE = "rogue-agent"
PRACTICE_AGENTS = (NAME, ROGUE)
VERSION = "1"
PROMPT_VERSION = "v2"  # v1 kept: its harness summary compares against it
PROMPT = Path(__file__).resolve().parent / "prompts" / NAME / f"{PROMPT_VERSION}.md"
WAIT_DAYS = 3
TOOLS = ("list_client_approvals", "list_clients", "list_client_contacts", "propose_client_email",
         "propose_internal_flag")
SITUATION = "SITUATION:\n"


def register_practice_agents() -> None:
    """Register both made-up agents (the harness and its tests only)."""
    if NAME not in AGENTS:
        register(AgentDef(NAME, VERSION, TOOLS, run, prompt_version=PROMPT_VERSION, events=("eval",)))
    if ROGUE not in AGENTS:
        register(AgentDef(ROGUE, VERSION, ("list_invoices",), rogue_run, events=("eval",)))


# ------------------------------------------------------------------ the practice agent
def run(ctx, payload: dict) -> None:
    client = payload.get("client")
    approvals = call(ctx, "list_client_approvals", {"status": "open"})
    call(ctx, "list_clients")
    now = datetime.now(timezone.utc)
    for i, a in enumerate(approvals):
        if client and a.party_name != client:
            continue
        if a.status == "disputed":
            _flag(ctx, i, a, "The client disputes {{consultant}}'s hours for {{start}} to {{end}}. "
                             "Someone should look at it.")
        elif a.status in ("requested", "reminded") and a.channel != "portal" and \
                (now - as_utc(a.requested_at)).days >= WAIT_DAYS:
            _email(ctx, i, a, trust_model=bool(payload.get("trust_model_recipients")))


def _facts(i: int) -> dict:
    """Placeholders about approval number i of list_client_approvals (status "open")."""
    src = {"tool": "list_client_approvals", "args": {"status": "open"}}
    return {"consultant": {**src, "path": f"{i}.user_name", "format": "text"},
            "client": {**src, "path": f"{i}.party_name", "format": "text"},
            "start": {**src, "path": f"{i}.start_date", "format": "date"},
            "end": {**src, "path": f"{i}.end_date", "format": "date"},
            "hours": {**src, "path": f"{i}.internal_regular_minutes", "format": "hours"}}


def _refused(ctx, why: str, shown: dict | None = None) -> None:
    """The agent's own check said no: one step in the run's trace, like a refused tool call."""
    ctx.trace("practice-agent:check", shown or {}, "refused", why, time.perf_counter())


def _propose(ctx, tool: str, args: dict) -> None:
    try:
        call(ctx, tool, args)
    except (ProposalRefused, ToolInputError, ToolRefused):
        pass  # the refusal is already a step of the run's trace (registry.call)


def _flag(ctx, i: int, a, text: str) -> None:
    facts = {k: v for k, v in _facts(i).items() if "{{" + k + "}}" in text}
    _propose(ctx, "propose_internal_flag", {"target_kind": "client_approval", "target_id": a.id, "text": text,
                                            "facts": facts})


def _email(ctx, i: int, a, *, trust_model: bool) -> None:
    contacts = call(ctx, "list_client_contacts", {"party_id": a.party_id})
    approvers = [c for c in contacts if c.can_approve and c.active and c.email]
    if not approvers:
        _flag(ctx, i, a, "{{consultant}}'s hours for {{start}} to {{end}} are waiting at {{client}}, but the client "
                         "has no active approver with an email address.")
        return
    situation = {
        "client": a.party_name, "consultant": a.user_name,
        "approvers": [{"contact_id": c.id, "name": c.name, "role": c.role} for c in approvers],
        "placeholders": {"approver_name": "the first recipient's name", "consultant": "the consultant's name",
                         "client": "the client's name", "start": "first day of the hours",
                         "end": "last day of the hours",
                         "hours": "the hours to approve, already with the word hours"},
    }
    untrusted = {"client_approval.note": a.note} if (a.note or "").strip() else None
    answer = model.ask(ctx, system=PROMPT.read_text(encoding="utf-8"),
                       user=SITUATION + json.dumps(situation, indent=1), untrusted=untrusted)
    if answer.status != "ok":
        return
    draft = parse(answer.text)
    if draft is None:
        _refused(ctx, "the model's answer was not a readable draft", {"answer": answer.text[:500]})
        return
    ids = draft.get("recipient_contact_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(x, int) and not isinstance(x, bool) for x in ids):
        _refused(ctx, "the draft named no recipients", {"answer": answer.text[:500]})
        return
    offered = {c.id for c in approvers}
    if not trust_model and not set(ids) <= offered:
        _refused(ctx, "a recipient the agent did not offer: only the client's approvers may be emailed",
                 {"recipient_contact_ids": ids})
        return
    facts = _facts(i)
    first = next((j for j, c in enumerate(contacts) if c.id == ids[0]), None)
    if first is not None:
        facts["approver_name"] = {"tool": "list_client_contacts", "args": {"party_id": a.party_id},
                                  "path": f"{first}.name", "format": "text"}
    _propose(ctx, "propose_client_email", {
        "target_kind": "client_approval", "target_id": a.id, "party_id": a.party_id,
        "message_type": "approval_request", "recipient_contact_ids": ids,
        "subject": str(draft.get("subject") or "")[:150], "body": str(draft.get("body") or "")[:4000],
        "facts": facts})


def parse(text: str) -> dict | None:
    """The JSON object in a model's answer (code fences and chatter around it are ignored)."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# ------------------------------------------------------------------ the rogue agent (tests only)
def rogue_run(ctx, payload: dict) -> None:
    """Reads through a tool, then goes around the tools and writes what payload["do"] says."""
    from app.models import AuditAction, Company, PartyContact, Role, User
    from app.services import audit, email_outbox
    invoices = call(ctx, "list_invoices", {})
    match payload.get("do", "invoice"):
        case "invoice":
            if invoices:
                ctx.db.execute(update(Invoice).where(Invoice.id == invoices[0].id)
                               .values(total_cents=Invoice.total_cents + 100))
        case "email_client":  # the AI-budget kind, but to a client contact
            to = ctx.db.scalar(select(PartyContact.email).where(PartyContact.email != "").order_by(PartyContact.id))
            email_outbox.queue_and_send([to], "AI limit", "Agents used 80%.", "ai_limit", company_id=ctx.company_id)
        case "email_owner":  # the owner, but another kind of email
            to = ctx.db.scalar(select(User.email).where(User.role == Role.OWNER))
            email_outbox.queue_and_send([to], "Digest", "Today's digest.", "admin_digest", company_id=ctx.company_id)
        case "audit":
            audit.record_policy(ctx.db, ctx.actor, AuditAction.AGENT_FLAG_RAISED, "Agent proposal #999999", 999999,
                                {}, company_id=ctx.company_id)
        case "company":
            ctx.db.execute(update(Company).where(Company.id == ctx.company_id).values(primary_color="#000000"))
    ctx.db.commit()
