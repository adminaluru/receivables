"""Background thread for email: every minute it retries queued emails that failed
(services/email_outbox.py), and sends each company's timesheet reminders to employees
(services/reminders.py) and "waiting for approval" summary to admins (services/admin_digest.py)
when they are due in that company's time zone. Client approval reminders that come due wait for
the daily client email (services/daily_messages.py), which goes out at each client's send time. Off when EMAIL_WORKER_ENABLED=false (the tests call the services directly).
"""
import logging
import threading
import time

from app.config import get_settings
from app.services import admin_digest, approval_reminders, daily_messages, email_outbox, invoices, reminders

logger = logging.getLogger(__name__)

_CHECK_EVERY_SECONDS = 60

_worker: threading.Thread | None = None
_stopping = threading.Event()
EXPIRY_CHECK_SECONDS = 15 * 60  # invoices past their client's window are recorded as expired this often
_expiries_checked = float("-inf")


def _tick() -> None:
    try:
        reminders.send_if_due()
    except Exception:  # never let one bad check stop future reminders or retries
        logger.exception("Timesheet reminder check failed")
    try:
        admin_digest.send_if_due()
    except Exception:
        logger.exception("Admin summary check failed")
    try:
        approval_reminders.send_due()
    except Exception:
        logger.exception("Client approval reminder check failed")
    try:
        daily_messages.send_due()  # after the reminders, so one that just came due can go at once
    except Exception:
        logger.exception("Daily client email check failed")
    try:
        email_outbox.deliver_due()
    except Exception:
        logger.exception("Email retry check failed")
    global _expiries_checked
    if time.monotonic() - _expiries_checked >= EXPIRY_CHECK_SECONDS:
        _expiries_checked = time.monotonic()
        try:
            invoices.record_expiries()
        except Exception:
            logger.exception("Invoice expiry check failed")


def _run() -> None:
    while not _stopping.is_set():
        _tick()
        _stopping.wait(_CHECK_EVERY_SECONDS)


def start() -> None:
    global _worker
    s = get_settings()
    if not s.email_worker_enabled or (_worker is not None and _worker.is_alive()):
        return
    _stopping.clear()
    _worker = threading.Thread(target=_run, name="mail-worker", daemon=True)
    _worker.start()


def stop() -> None:
    global _worker
    _stopping.set()
    if _worker is not None:
        _worker.join(timeout=5)
    _worker = None
