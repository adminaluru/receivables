"""Propose tools (Phase 6 Step 4, P6-01b): the second and last kind of tool. Each only creates a
proposal through services/proposals.create, which runs every check; nothing is sent or changed
until a person accepts it (or, for internal flags set to "act", a code rule does).

Numbers, dates and amounts go in as placeholders ({{name}}) with a fact saying which read tool and
field they come from: the AI never writes one itself.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.agents.core.placeholders import Fact
from app.schemas import AgentProposalOut
from app.services import proposals
from app.services.proposals import EvidenceRef, ProposalDraft
from app.tools.context import AgentContext
from app.tools.registry import tool


class _About(BaseModel):
    target_kind: str = Field(max_length=40, pattern=r"^[a-z][a-z_]*$",
                             description='What it is about, as read in this run, e.g. "invoice" or "po"')
    target_id: int = Field(ge=1, description="That record's id, as read in this run")
    facts: dict[str, Fact] = Field(default_factory=dict, max_length=30,
                                   description="One entry per {{placeholder}} in the text")
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=30,
                                        description="Other records it relies on, each read in this run")
    deadline: datetime | None = Field(default=None, description="When it stops being useful; it expires then "
                                                                "(or after 7 days, if sooner)")


class FlagDraft(_About):
    text: str = Field(min_length=1, max_length=1000,
                      description="The note for the company's admins. Numbers only as {{placeholders}}")
    expires: Literal["default", "at_deadline", "never"] = Field(
        default="default", description='"at_deadline": expires exactly at the deadline; "never": no expiry')
    step: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$",
                             description="The Deadline guard's step: one flag per record per step, not per day")
    standard_wording: Literal["", "checks_failed_twice", "ai_limit_reached", "time_limit_reached", "no_ai_provider",
                              "demo_standard_wording"] = Field(
        default="", description="Set by the agent's code when the text is its fixed sentence, and why")


class ClientEmailDraft(_About):
    party_id: int = Field(ge=1, description="The client, from list_clients")
    message_type: Literal["po_request", "approval_request", "invoice_submission", "payment_reminder"]
    recipient_contact_ids: list[int] = Field(min_length=1, max_length=10,
                                             description="Contact ids from list_client_contacts: never addresses")
    subject: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=4000, description="Numbers, dates and amounts only as {{placeholders}}")


@tool("propose_internal_flag", kind="propose", audience="admin")
def propose_internal_flag(ctx: AgentContext, args: FlagDraft) -> AgentProposalOut:
    """Suggest a note for the company's admins about one record (for example a PO close to its cap).
    Saved as a proposal; nothing is shown to clients."""
    return proposals.create(ctx, ProposalDraft(
        action="internal_flag", target_kind=args.target_kind, target_id=args.target_id, body=args.text,
        facts=args.facts, evidence=args.evidence, deadline=args.deadline, expires=args.expires, step=args.step,
        standard_wording=args.standard_wording))


@tool("propose_client_email", kind="propose", audience="admin")
def propose_client_email(ctx: AgentContext, args: ClientEmailDraft) -> AgentProposalOut:
    """Draft an email to one client's contacts. Saved as a proposal: a person reads, edits or rejects
    it, and only an accepted one is sent. Held back if a contact already had a chasing email today
    or 4 this week."""
    return proposals.create(ctx, ProposalDraft(
        action="client_email", target_kind=args.target_kind, target_id=args.target_id, party_id=args.party_id,
        message_type=args.message_type, recipient_contact_ids=args.recipient_contact_ids, subject=args.subject,
        body=args.body, facts=args.facts, evidence=args.evidence, deadline=args.deadline))
