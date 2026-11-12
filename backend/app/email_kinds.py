"""Every kind of email the app sends, tagged "chasing" or "transactional" (Phase 6 Step 4, P6-01b;
owner's decision 2026-11-10).

    chasing         asks the client to do something: reminders, escalations, requests to approve
                    hours, to pay, or to issue a PO. These count toward a client contact's limits
                    (services/contact_limits.py), from any sender.
    transactional   delivers or confirms something: invoice delivery, payment receipts, approval
                    confirmations, sign-in and password emails, and every internal email. These
                    never count.

An email kind with no tag can't be queued (services/email_outbox.queue refuses it), so a new kind
of email has to be tagged before it can go out. Only emails sent through Hourwisely are counted:
anything a person sends from their own mailbox is invisible to the app.
"""
from app.models import MessageType

CHASING = "chasing"
TRANSACTIONAL = "transactional"
CATEGORIES = (CHASING, TRANSACTIONAL)

# Client-facing messages (services/client_emails.py), by message type.
CLIENT_MESSAGE_CATEGORY: dict[str, str] = {
    MessageType.PO_REQUEST: CHASING,           # asks the client to issue or amend a PO
    MessageType.APPROVAL_REQUEST: CHASING,     # the request to approve hours, and its reminders
    MessageType.PAYMENT_REMINDER: CHASING,
    MessageType.INVOICE_SUBMISSION: TRANSACTIONAL,  # delivers the invoice
    # The daily email gathering a contact's waiting items (P6-18). Counted as ONE email per contact,
    # as chasing when any item in it chases (services/daily_messages.py says which).
    MessageType.COMBINED: CHASING,
}
assert set(CLIENT_MESSAGE_CATEGORY) == {*MessageType.ALL, MessageType.COMBINED}, "tag every client message type"


def client_kind(message_type: str) -> str:
    """The outbox kind of a client-facing message."""
    return f"client_{message_type}"


EMAIL_CATEGORY: dict[str, str] = {
    **{client_kind(t): c for t, c in CLIENT_MESSAGE_CATEGORY.items()},
    # Internal: to the company's own people or the platform team, never to client contacts.
    "admin_alert": TRANSACTIONAL,
    "admin_security": TRANSACTIONAL,  # an admin's account changed (to the owner)
    "admin_digest": TRANSACTIONAL,
    "timesheet_status": TRANSACTIONAL,
    "timesheet_reminder": TRANSACTIONAL,
    "temporary_password": TRANSACTIONAL,
    "bank_details_changed": TRANSACTIONAL,
    "lead": TRANSACTIONAL,
    "ai_limit": TRANSACTIONAL,        # the owner: agents used 80% / 100% of the month's AI limit
    "agents_stopped": TRANSACTIONAL,  # the owner: an admin pressed the emergency stop
}


class UntaggedEmailKind(ValueError):
    """An email kind with no chasing/transactional tag: tag it in app/email_kinds.py first."""


def category(kind: str) -> str:
    try:
        return EMAIL_CATEGORY[kind]
    except KeyError:
        raise UntaggedEmailKind(f"Email kind {kind!r} has no tag: add it to app/email_kinds.py") from None
