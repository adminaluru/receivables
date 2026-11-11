"""The monthly AI cost limit per company (P6-14, P6-01c; D-25; owner 2026-11-11).

    Limit       companies.ai_monthly_limit_cents, or the environment's default (none on the laptop,
                $10 in the demo, $25 in production). Set from scripts/platform_admin.py for now; the
                platform screen (P7-06a) adds it later.
    Spent       the cost of every agent run this calendar month, in the company's time zone. A run's
                cost is saved after each model call, so runs in other app copies count at once.
    Checked     before EVERY model call (agents/model.py). At or over the limit the call is not made:
                the doorway returns "AI limit reached" and the run ends as over_budget; the runner
                starts no more runs for that company until the month ends.
    Overshoot   a call already in progress when the limit is reached is allowed to finish. So a
                company can go over its limit by at most ONE model call per job running at that
                moment (one, with a single runner).
    Emails      the owner is emailed once at 80% and once at 100% each month.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AgentRun, Company, Role, User
from app.services import email_outbox


def limit_cents(company: Company) -> int | None:
    return company.ai_monthly_limit_cents if company.ai_monthly_limit_cents is not None \
        else get_settings().ai_limit_cents_default


def _month(company: Company, now: datetime) -> tuple[str, datetime]:
    """("2026-11", the month's first instant in UTC) in the company's time zone."""
    local = now.astimezone(ZoneInfo(company.time_zone))
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return local.strftime("%Y-%m"), start.astimezone(timezone.utc)


def spent_micros(db: Session, company: Company, now: datetime | None = None) -> int:
    """What the company's agent runs cost this month, in millionths of a dollar."""
    _, start = _month(company, now or datetime.now(timezone.utc))
    return int(db.scalar(select(func.coalesce(func.sum(AgentRun.cost_micros), 0))
                         .where(AgentRun.company_id == company.id, AgentRun.started_at >= start)) or 0)


def over_limit(db: Session, company: Company, now: datetime | None = None) -> bool:
    cap = limit_cents(company)
    return cap is not None and spent_micros(db, company, now) >= cap * 10_000


def percent(db: Session, company: Company, now: datetime | None = None) -> float | None:
    cap = limit_cents(company)
    if cap is None:
        return None
    return 100.0 if cap == 0 else spent_micros(db, company, now) / (cap * 10_000) * 100


def alert_if_due(db: Session, company: Company, now: datetime | None = None) -> None:
    """Email the owner at 80% and at 100%, once each a month. Commits the months it emailed for."""
    now = now or datetime.now(timezone.utc)
    pct = percent(db, company, now)
    if pct is None:
        return
    month, _ = _month(company, now)
    owner = db.scalar(select(User).where(User.company_id == company.id, User.role == Role.OWNER,
                                         User.is_active.is_(True)))
    cap = limit_cents(company) or 0
    for level, field in ((100, "ai_alert_100_month"), (80, "ai_alert_80_month")):
        if pct >= level and getattr(company, field) != month:
            setattr(company, field, month)
            if level == 100:
                company.ai_alert_80_month = month  # never a late "80%" after the 100% one
            if owner is not None:
                subject = (f"Agents stopped for this month: the AI limit (${cap / 100:,.2f}) is reached" if level == 100
                           else f"Agents have used {level}% of this month's AI limit (${cap / 100:,.2f})")
                body = (f"Your company's agents have used {pct:.0f}% of the monthly AI limit of ${cap / 100:,.2f} "
                        f"for {month}.\n\n"
                        + ("No more agent runs will start this month. Proposals already waiting can still be "
                           "accepted or rejected.\n" if level == 100 else
                           "At 100% agents stop until next month.\n")
                        + "\nThe limit is set by the Hourwisely platform team; reply to ask for a change.")
                email_outbox.queue_and_send([owner.email], subject, body, "ai_limit", company_id=company.id)
            break
    db.commit()
