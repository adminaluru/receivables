"""Background thread for email: every minute it retries queued emails that failed
(services/email_outbox.py), and sends the Thursday/Friday timesheet reminders to employees
(services/reminders.py) and the Friday-Sunday "waiting for approval" summary to admins
(services/admin_digest.py) when they are due. Off when EMAIL_WORKER_ENABLED=false (the tests call the services directly).
"""
import logging
import threading
import time
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.services import admin_digest, approval_reminders, email_outbox, invoices, reminders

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
    ZoneInfo(s.reminder_timezone)  # a bad REMINDER_TIMEZONE fails at startup, not silently later
    _stopping.clear()
    _worker = threading.Thread(target=_run, name="mail-worker", daemon=True)
    _worker.start()


def stop() -> None:
    global _worker
    _stopping.set()
    if _worker is not None:
        _worker.join(timeout=5)
    _worker = None
