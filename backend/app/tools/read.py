"""The first read tools (Phase 6 Step 3, P6-01a): what the first agents (Deadline guard, Approval
chaser, Invoice checker, PO watcher) and the Ask bar need to look at. Each one wraps the service the
matching screen already uses, so an agent sees exactly what that screen shows, computed the same way.

Numbers come from these tools, never from an AI model (D-24 placeholders rule).
"""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models import ApprovalStatus
from app.schemas import (AgingOut, ClientApprovalOut, ContactOut, InvoiceDetailOut, InvoiceOut, MyAssignmentOut,
                         PartyOut, PeriodToBuildOut, PoOut, TimesheetHistoryRow, TimesheetReview)
from app.services import (aging, client_approvals, clients, contacts, deadlines, invoice_build, invoices,
                          purchase_orders, timesheets)
from app.services.deadlines import DeadlineFactsOut, DeadlineItemOut
from app.tools.context import AgentContext
from app.tools.registry import NoArgs, tool


# ------------------------------------------------------------------ billing (owners, admins, the company's agents)
class InvoiceFilter(BaseModel):
    client_name: str | None = Field(default=None, max_length=200, description="Only this client's invoices (exact name)")
    overdue_only: bool = Field(default=False, description="Only invoices past their due date and not fully paid")


@tool("list_invoices", kind="read", audience="admin", untrusted=("partial_reason",))
def list_invoices(ctx: AgentContext, args: InvoiceFilter) -> list[InvoiceOut]:
    """Invoices of this company, as on Billing > Invoices: client, period, number, status, totals,
    amount paid and still owed, invoice date and due date. Optionally only one client's, or only
    overdue ones."""
    rows = invoices.list_invoices(ctx.db, ctx.actor)
    if args.client_name:
        rows = [i for i in rows if i.client_name == args.client_name]
    if args.overdue_only:
        rows = [i for i in rows if i.display_status == "overdue"]
    return rows


class InvoiceId(BaseModel):
    invoice_id: int = Field(ge=1, description="The invoice's id, from list_invoices")


@tool("get_invoice", kind="read", audience="admin",
      untrusted=("partial_reason", "reason", "text", "description"))
def get_invoice(ctx: AgentContext, args: InvoiceId) -> InvoiceDetailOut:
    """One invoice in full: its lines, every submission to the client (with rejection reasons),
    payments applied and its history."""
    return invoices.detail(ctx.db, ctx.actor, args.invoice_id)


@tool("receivables_aging", kind="read", audience="admin")
def receivables_aging(ctx: AgentContext, args: NoArgs) -> AgingOut:
    """What clients still owe, per client, by how late it is: no due date yet, not yet due, 1-30,
    31-60, 61-90 and over 90 days past the due date (Billing > Payments)."""
    return aging.receivables(ctx.db, ctx.actor)


@tool("unbilled_aging", kind="read", audience="admin")
def unbilled_aging(ctx: AgentContext, args: NoArgs) -> AgingOut:
    """Approved work not yet on an invoice sent to the client, per client, by days since its billing
    period ended, with the hours and any held above a PO cap."""
    return aging.unbilled(ctx.db, ctx.actor)


@tool("periods_to_invoice", kind="read", audience="admin")
def periods_to_invoice(ctx: AgentContext, args: NoArgs) -> list[PeriodToBuildOut]:
    """Billing periods ready to invoice or close to a client's submission deadline (Billing >
    Deadlines)."""
    return invoice_build.to_build(ctx.db, ctx.actor)


@tool("list_purchase_orders", kind="read", audience="admin")
def list_purchase_orders(ctx: AgentContext, args: NoArgs) -> list[PoOut]:
    """Purchase orders with their cap, how much is used and held over the cap, start and end dates,
    terms and open flags (Billing > Assignments and POs)."""
    return purchase_orders.list_pos(ctx.db, ctx.actor)


@tool("upcoming_deadlines", kind="read", audience="admin")
def upcoming_deadlines(ctx: AgentContext, args: NoArgs) -> list[DeadlineItemOut]:
    """What the Deadline guard flags today, most urgent first: billing periods past or close to the
    client's submission deadline, approved hours not billed for 30, 60 or 90 days, and POs ending
    soon while someone is assigned past their end. Each with its step (one flag per record per step)."""
    return deadlines.upcoming(ctx.db)


class DeadlineRecord(BaseModel):
    party_id: int | None = Field(default=None, ge=1, description="A client's billing period: the client")
    period_start: date | None = Field(default=None, description="A client's billing period: its first day")
    po_id: int | None = Field(default=None, ge=1, description="Or a PO")

    @model_validator(mode="after")
    def _one_record(self) -> "DeadlineRecord":
        if (self.po_id is None) == (self.party_id is None or self.period_start is None) or (
                self.po_id is not None and (self.party_id or self.period_start)):
            raise ValueError("Give party_id and period_start (a billing period), or po_id (a PO)")
        return self


@tool("deadline_facts", kind="read", audience="admin")
def deadline_facts(ctx: AgentContext, args: DeadlineRecord) -> DeadlineFactsOut:
    """One billing period's or PO's facts, whatever its state: client, period, deadline, what a late
    invoice means, whether it was submitted or expired, hours not billed; or the PO's number,
    issuer, end and how many people are assigned past it."""
    return deadlines.facts(ctx.db, party_id=args.party_id, period_start=args.period_start, po_id=args.po_id)


class ApprovalFilter(BaseModel):
    status: Literal["requested", "reminded", "received", "confirmed", "disputed", "withdrawn", "open"] = Field(
        default="open", description='One status, or "open" for everything not yet confirmed or withdrawn')


@tool("list_client_approvals", kind="read", audience="admin", untrusted=("note", "filename"))
def list_client_approvals(ctx: AgentContext, args: ApprovalFilter) -> list[ClientApprovalOut]:
    """Requests to clients to confirm hours: who, which dates, the hours on each side, the status,
    and when it was requested and answered."""
    statuses = ApprovalStatus.OPEN if args.status == "open" else (args.status,)
    return client_approvals.list_approvals(ctx.db, statuses)


@tool("timesheets_waiting", kind="read", audience="admin", untrusted=("admin_comment", "original_filename"))
def timesheets_waiting(ctx: AgentContext, args: NoArgs) -> list[TimesheetReview]:
    """Timesheets submitted by employees and waiting for an admin's approval (Work > Approvals)."""
    return timesheets.review_queue(ctx.db)


@tool("list_clients", kind="read", audience="admin", untrusted=("address",))
def list_clients(ctx: AgentContext, args: NoArgs) -> list[PartyOut]:
    """Clients, prime vendors and sub-vendors of this company, with legal names and addresses."""
    return [PartyOut.model_validate(p) for p in clients.list_parties(ctx.db)]


class PartyId(BaseModel):
    party_id: int = Field(ge=1, description="The client's id, from list_clients")


@tool("list_client_contacts", kind="read", audience="admin")
def list_client_contacts(ctx: AgentContext, args: PartyId) -> list[ContactOut]:
    """One client's contacts: name, email, role, and whether they may approve hours or are the
    escalation contact. Agents may only ever address emails to these people."""
    return [ContactOut.model_validate(c) for c in contacts.list_contacts(ctx.db, args.party_id)]


# ------------------------------------------------------------------ the person's own records (delegated runs)
@tool("my_timesheets", kind="read", audience="self")
def my_timesheets(ctx: AgentContext, args: NoArgs) -> list[TimesheetHistoryRow]:
    """The asking person's own timesheets, newest week first: status, hours and any comment from
    the admin. Never anyone else's."""
    assert ctx.person is not None  # the registry only offers "self" tools to delegated runs
    return timesheets.history(ctx.db, ctx.person.id)


@tool("my_assignments", kind="read", audience="self")
def my_assignments(ctx: AgentContext, args: NoArgs) -> list[MyAssignmentOut]:
    """The asking person's own client assignments and their dates (never rates)."""
    assert ctx.person is not None
    return timesheets.my_assignments(ctx.db, ctx.person.id)
