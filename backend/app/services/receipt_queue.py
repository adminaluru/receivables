"""Receipt reading queue: ONE background worker reads receipts one at a time, in upload order.

Why: a local vision model handles one image at a time. Starting a job per upload made five
uploads race each other — each job's timeout ran while it waited, so later ones failed.
Now a receipt's timeout only starts when the worker actually begins reading it.

Durability: the queue itself is the database — every receipt with status PROCESSING is waiting
or being read. Only receipt ids pass through memory, so after a restart `requeue_unfinished()`
puts the unfinished ones back in line instead of failing them.
"""
import logging
import queue
import threading

from app.config import get_settings
from app.db import session_factory
from app.models import ReceiptStatus
from app.repositories.receipts import ReceiptRepository
from app.services import receipt_workflow

logger = logging.getLogger(__name__)

_STOP = object()
_jobs: "queue.Queue[object]" = queue.Queue()
_worker: threading.Thread | None = None
_stopping = threading.Event()


def _process(receipt_id: int) -> None:
    with session_factory()() as db:
        receipt = ReceiptRepository(db).get(receipt_id)
        if receipt is None or receipt.status != ReceiptStatus.PROCESSING:
            return  # deleted, or already handled
        thread_id, image_path = receipt.pipeline_thread_id, receipt.image_path
    receipt_workflow.run_pipeline(receipt_id, thread_id, image_path)  # never raises; failures mark the receipt


def _run() -> None:
    while True:
        job = _jobs.get()
        try:
            if job is _STOP or _stopping.is_set():
                return  # shutting down: queued receipts stay PROCESSING and resume on next start
            _process(int(job))  # type: ignore[arg-type]
        except Exception:  # boundary: one bad job must never kill the worker
            logger.exception("Receipt worker failed on job %s", job)
        finally:
            _jobs.task_done()


def start() -> None:
    """Start the single worker thread (no-op in inline mode or if already running)."""
    global _worker
    if get_settings().receipt_queue_mode != "thread" or (_worker is not None and _worker.is_alive()):
        return
    _stopping.clear()
    while not _jobs.empty():  # ids left from a previous run in this process; requeue_unfinished re-adds them
        _jobs.get_nowait()
        _jobs.task_done()
    _worker = threading.Thread(target=_run, name="receipt-worker", daemon=True)
    _worker.start()
    logger.info("Receipt worker started (one receipt at a time)")


def stop(timeout: float = 5.0) -> bool:
    """Stop taking new receipts. Returns True if the worker has finished, False if it is still
    reading one (it is a daemon thread: the process exits anyway, and that receipt stays
    PROCESSING, so it is read again on the next start). The caller must not close resources the
    worker uses (the agent graph) unless this returns True."""
    global _worker
    _stopping.set()
    if _worker is None or not _worker.is_alive():
        _worker = None
        return True
    _jobs.put(_STOP)
    _worker.join(timeout)
    if _worker.is_alive():
        logger.warning("Receipt worker still reading a receipt at shutdown; it will be read again on next start")
        return False
    _worker = None
    return True


def enqueue(receipt_id: int) -> None:
    """Queue a PROCESSING receipt for reading. Inline mode (tests) reads it immediately."""
    if get_settings().receipt_queue_mode == "inline":
        _process(receipt_id)
    else:
        _jobs.put(receipt_id)


def waiting() -> int:
    """Receipts queued and not yet started (approximate; for logs/diagnostics)."""
    return _jobs.qsize()


def requeue_unfinished() -> int:
    """After a restart: put receipts that were waiting or mid-read back in line (oldest first)."""
    with session_factory()() as db:
        ids = receipt_workflow.reset_unfinished(db)
    for rid in ids:
        enqueue(rid)
    return len(ids)
