"""platform_audit: every platform sign-in, failed try, sign-out and action, from the web or the
server scripts. Only ever added to: the app's database login can't change or delete a row
(migration 0035)."""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import PlatformAdmin, PlatformAuditEntry


def record(db: Session, action: str, admin: PlatformAdmin | None = None, *, ip: str = "",
           **detail: object) -> None:
    """Stage one entry (the caller commits). `ip` is "command line" for the server scripts."""
    db.add(PlatformAuditEntry(created_at=datetime.now(timezone.utc), admin_id=admin.id if admin else None,
                              admin_email=admin.email if admin else "", action=action[:40],
                              detail={k: v for k, v in detail.items() if v is not None}, ip=ip[:64]))
