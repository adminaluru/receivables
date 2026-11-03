"""Receipt state changes. Used by BOTH the agent pipeline nodes and the workflow service,
so the rules live in exactly one place."""
import json
import logging

from sqlalchemy.orm import Session

from app.models import ExpenseKind, LineItem, Receipt, ReceiptStatus
from app.money import allocate_total, week_start_sunday
from app.repositories.receipts import ReceiptRepository
from app.schemas import ReceiptConfirm, ReceiptDraft, ReceiptOut

logger = logging.getLogger(__name__)


def save_confirmed(db: Session, receipt: Receipt, data: ReceiptConfirm) -> Receipt:
    """Write user-approved values and mark the receipt CONFIRMED.

    Tax/tip/fees are folded into each item's category in proportion to its amount, so the
    category totals add up to exactly what was paid.
    Idempotent: line items are replaced, not appended — retries leave identical rows.
    """
    allocated = allocate_total([li.amount_cents for li in data.line_items], data.total_cents)

    receipt.merchant = data.merchant.strip()
    receipt.receipt_date = data.receipt_date
    receipt.week_start = week_start_sunday(data.receipt_date)
    receipt.subtotal_cents = data.subtotal_cents
    receipt.tax_cents = data.tax_cents
    receipt.tip_cents = data.tip_cents
    receipt.total_cents = data.total_cents
    # The tag was checked against the client's policy before (services/billable_expenses.check).
    receipt.bill_assignment_id = data.bill_assignment_id
    receipt.expense_kind = ExpenseKind.REIMBURSABLE if data.bill_assignment_id is None else ExpenseKind.BILLABLE
    receipt.status = ReceiptStatus.CONFIRMED
    receipt.draft_json = ""
    receipt.error = ""

    repo = ReceiptRepository(db)
    repo.replace_line_items(receipt, [
        LineItem(company_id=receipt.company_id, position=pos, description=li.description.strip(),
                 amount_cents=li.amount_cents, category=li.category.value, allocated_cents=alloc)
        for pos, (li, alloc) in enumerate(zip(data.line_items, allocated, strict=True))
    ])
    repo.save(receipt)
    return receipt


# ---- id-based variants for agent nodes (they hold an id, not an ORM object) ----
def record_draft(db: Session, receipt_id: int, draft: ReceiptDraft, warnings: list[str]) -> None:
    repo = ReceiptRepository(db)
    receipt = repo.get(receipt_id)
    if receipt is None:
        logger.warning("Receipt %s vanished before its draft was saved", receipt_id)
        return
    receipt.draft_json = draft.model_dump_json()
    receipt.warnings_json = json.dumps(warnings)
    receipt.status = ReceiptStatus.NEEDS_REVIEW
    receipt.error = ""
    repo.save()


def record_failure(db: Session, receipt_id: int, error: str) -> None:
    repo = ReceiptRepository(db)
    receipt = repo.get(receipt_id)
    if receipt is None:
        return
    receipt.status = ReceiptStatus.FAILED
    receipt.error = error[:2000]
    repo.save()


def record_confirmed(db: Session, receipt_id: int, data: ReceiptConfirm) -> None:
    receipt = ReceiptRepository(db).get(receipt_id)
    if receipt is not None:
        save_confirmed(db, receipt, data)


def to_out(receipt: Receipt) -> ReceiptOut:
    out = ReceiptOut.model_validate(receipt)
    try:
        out.warnings = json.loads(receipt.warnings_json or "[]")
    except json.JSONDecodeError:
        logger.warning("Corrupt warnings_json on receipt %s", receipt.id)
        out.warnings = []
    if receipt.draft_json:
        out.draft = ReceiptDraft.model_validate_json(receipt.draft_json)
    return out
