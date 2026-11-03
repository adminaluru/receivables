"""Receipt use cases for a signed-in user: upload → (agent pipeline) → review → confirm → submit.

Every user function takes the acting user's id and only ever touches that user's receipts.
Submitting a week sends its confirmed receipts to the admin and locks them.
"""
import hashlib
import logging
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app import storage
from app.agents import receipt_graph
from app.db import session_factory
from app.errors import Conflict, InvalidInput, NotFound
from app.images import check_receipt_upload, mime_for
from app.models import Receipt, ReceiptStatus
from app.money import allocate_total, week_start_sunday
from app.repositories.receipts import ReceiptRepository
from app.schemas import ReceiptConfirm, SubmitWeekResult, UploadAccepted
from app.services import billable_expenses
from app.services import receipts as receipt_service

logger = logging.getLogger(__name__)

_LOCKED_MESSAGE = "This receipt has been submitted to the admin and can no longer be changed"


def _require_unsubmitted(receipt: Receipt) -> None:
    if receipt.submitted_at is not None:
        raise Conflict(_LOCKED_MESSAGE)


def get_own(db: Session, user_id: int, receipt_id: int) -> Receipt:
    receipt = ReceiptRepository(db).get_for_user(receipt_id, user_id)
    if receipt is None:  # also for other users' receipts, so IDs can't be probed
        raise NotFound("Receipt not found")
    return receipt


def list_own(db: Session, user_id: int, status: str | None = None) -> list[Receipt]:
    return ReceiptRepository(db).list_for_user(user_id, status)


def upload(db: Session, company_id: int, user_id: int, data: bytes, filename: str) -> tuple[UploadAccepted, Receipt | None]:
    """Store the image and create a PROCESSING receipt. Returns the receipt to process, or None
    for a duplicate. Idempotent per user + image bytes (prevents double-counting spend)."""
    _mime, ext = check_receipt_upload(data)

    repo = ReceiptRepository(db)
    digest = hashlib.sha256(data).hexdigest()
    existing = repo.find_by_image_hash(user_id, digest)
    if existing is not None:
        return UploadAccepted(receipt_id=existing.id, status=existing.status, duplicate=True), None

    key = storage.save_image(company_id, user_id, digest, ext, data)
    receipt = repo.add(Receipt(
        user_id=user_id,
        status=ReceiptStatus.PROCESSING,
        image_path=key,
        image_sha256=digest,
        original_filename=filename[:255],
        pipeline_thread_id=uuid.uuid4().hex,
    ))
    return UploadAccepted(receipt_id=receipt.id, status=receipt.status), receipt


def run_pipeline(receipt_id: int, thread_id: str, image_path: str) -> None:
    """Background job: run the agent until it pauses for review. If the graph itself crashes,
    the receipt must not stay 'processing' forever."""
    try:
        receipt_graph.start_pipeline(receipt_id, thread_id, image_path, mime_for(image_path))
    except Exception:  # boundary: log full traceback, surface as FAILED
        logger.exception("Pipeline crashed for receipt %s", receipt_id)
        with session_factory()() as db:
            receipt_service.record_failure(db, receipt_id, "Processing failed unexpectedly. You can retry or enter it manually.")


def confirm(db: Session, user_id: int, receipt_id: int, body: ReceiptConfirm) -> Receipt:
    """Approve reviewed data; also edits a confirmed receipt or completes a failed one by hand.
    If the agent is paused waiting for review, resume it so its `save` node persists the data."""
    receipt = get_own(db, user_id, receipt_id)
    _require_unsubmitted(receipt)
    if receipt.status == ReceiptStatus.PROCESSING:
        raise Conflict("Still processing — try again shortly")
    allocated = allocate_total([li.amount_cents for li in body.line_items], body.total_cents)
    billable_expenses.check(db, user_id, body.receipt_date,
                            [(li.category.value, cents) for li, cents in zip(body.line_items, allocated, strict=True)],
                            receipt.currency, body.bill_assignment_id)

    if receipt.status == ReceiptStatus.NEEDS_REVIEW and receipt_graph.is_waiting_for_review(receipt.pipeline_thread_id):
        receipt_graph.resume_pipeline(receipt.pipeline_thread_id, body)
        db.expire_all()  # the graph wrote through its own session
        return get_own(db, user_id, receipt_id)
    return receipt_service.save_confirmed(db, receipt, body)


def prepare_retry(db: Session, user_id: int, receipt_id: int) -> Receipt:
    receipt = get_own(db, user_id, receipt_id)
    if receipt.status != ReceiptStatus.FAILED:
        raise Conflict("Only failed receipts can be retried")
    receipt.status = ReceiptStatus.PROCESSING
    receipt.error = ""
    receipt.pipeline_thread_id = uuid.uuid4().hex  # fresh run, fresh checkpoint thread
    ReceiptRepository(db).save(receipt)
    return receipt


def image_path(db: Session, user_id: int, receipt_id: int) -> Path:
    receipt = get_own(db, user_id, receipt_id)
    if not storage.image_exists(receipt.image_path):
        raise NotFound("Image file missing")
    return storage.path_for(receipt.image_path)


def delete(db: Session, user_id: int, receipt_id: int) -> None:
    """Remove a receipt and its image (any state except processing or submitted).
    Re-uploading the same photo afterwards starts a fresh receipt."""
    receipt = get_own(db, user_id, receipt_id)
    _require_unsubmitted(receipt)
    if receipt.status == ReceiptStatus.PROCESSING:
        raise Conflict("Still processing — try again shortly")
    path = receipt.image_path
    ReceiptRepository(db).delete(receipt)
    storage.delete_image(path)


def submit_week(db: Session, user_id: int, week_start: date) -> SubmitWeekResult:
    """Send every confirmed, not-yet-submitted receipt in the week to the admin and lock it.
    Idempotent: calling again submits only receipts confirmed since, or nothing (count 0)."""
    if week_start_sunday(week_start) != week_start:
        raise InvalidInput("week_start must be a Sunday")
    repo = ReceiptRepository(db)
    receipts = repo.list_confirmed_in_week(user_id, week_start, submitted=False)
    now = datetime.now(timezone.utc)
    for receipt in receipts:
        receipt.submitted_at = now
    repo.save()
    return SubmitWeekResult(week_start=week_start, submitted_count=len(receipts))


# ---- admin: read-only access to SUBMITTED receipts (never drafts or unsubmitted ones) ----
def list_submitted(db: Session, user_id: int, week_start: date) -> list[Receipt]:
    return ReceiptRepository(db).list_confirmed_in_week(user_id, week_start_sunday(week_start), submitted=True)


def get_submitted(db: Session, user_id: int, receipt_id: int) -> Receipt:
    receipt = ReceiptRepository(db).get_submitted_for_user(receipt_id, user_id)
    if receipt is None:
        raise NotFound("Receipt not found")
    return receipt


def submitted_image_path(db: Session, user_id: int, receipt_id: int) -> Path:
    receipt = get_submitted(db, user_id, receipt_id)
    if not storage.image_exists(receipt.image_path):
        raise NotFound("Image file missing")
    return storage.path_for(receipt.image_path)


def reset_unfinished(db: Session) -> list[int]:
    """Receipts left PROCESSING by a restart get a fresh pipeline run id (their half-finished run is
    abandoned) and are returned oldest-first so the queue can read them again."""
    repo = ReceiptRepository(db)
    receipts = repo.list_processing()
    for r in receipts:
        r.pipeline_thread_id = uuid.uuid4().hex
    repo.save()
    return [r.id for r in receipts]

