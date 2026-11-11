"""The ONLY way the platform pages see across companies: the database functions of migration 0035.
Each returns counts, totals and the agreed fields per company, nothing else; the request itself never
turns on the "every company" mode.

On SQLite (development and tests without PostgreSQL: no row-level security, no functions) the same
numbers come from plain queries here, so the pages still work.
"""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.timeutil import as_utc


@dataclass(frozen=True)
class CompanyNumbers:
    company_id: int
    name: str
    slug: str
    status: str
    created_at: datetime | None
    owner_name: str
    owner_email: str
    owners: int
    admins: int
    employees: int
    ai_limit_cents: int | None   # the company's own; None = the environment's default
    ai_spent_micros: int         # this calendar month, in the company's time zone
    agents_stopped: bool
    agents_stopped_count: int


@dataclass(frozen=True)
class Health:
    companies_active: int
    companies_suspended: int
    runs_24h: int
    runs_failed_24h: int
    jobs_waiting: int
    emails_waiting: int
    emails_given_up_7d: int


def _postgres(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def company_list(db: Session) -> list[CompanyNumbers]:
    if _postgres(db):
        rows = db.execute(text("SELECT * FROM platform_company_list()")).mappings().all()
        return [CompanyNumbers(**{**row, "owner_name": row["owner_name"] or "",
                                  "owner_email": row["owner_email"] or ""}) for row in rows]
    return _company_list_sqlite(db)


def health(db: Session) -> Health:
    if _postgres(db):
        return Health(**db.execute(text("SELECT * FROM platform_health()")).mappings().one())
    return _health_sqlite(db)


def email_taken(db: Session, email: str) -> bool:
    if _postgres(db):
        return bool(db.scalar(text("SELECT platform_email_taken(:e)"), {"e": email}))
    return bool(db.scalar(text("SELECT 1 FROM users WHERE lower(email) = lower(:e)"), {"e": email}))


def slug_taken(db: Session, slug: str) -> bool:
    if _postgres(db):
        return bool(db.scalar(text("SELECT platform_slug_taken(:s)"), {"s": slug}))
    return bool(db.scalar(text("SELECT 1 FROM companies WHERE slug = lower(:s)"), {"s": slug}))


# ---------------------------------------------------------------- SQLite only (no row-level security)
def _count(db: Session, sql: str, **params: object) -> int:
    return int(db.scalar(text(sql), params) or 0)


def _company_list_sqlite(db: Session) -> list[CompanyNumbers]:
    now = datetime.now(timezone.utc)
    out = []
    for c in db.execute(text("SELECT id, name, slug, status, created_at, time_zone, ai_monthly_limit_cents, "
                             "agents_stopped, agents_stopped_list FROM companies ORDER BY lower(name), id")).mappings():
        owner = db.execute(text("SELECT full_name, email FROM users WHERE company_id = :c AND role = 'owner' "
                                "ORDER BY is_active DESC, id LIMIT 1"), {"c": c["id"]}).first()
        local = now.astimezone(ZoneInfo(c["time_zone"]))
        month_start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        spent = 0
        for (cost, started) in db.execute(text("SELECT cost_micros, started_at FROM agent_runs WHERE company_id = :c"),
                                          {"c": c["id"]}):
            started = datetime.fromisoformat(started) if isinstance(started, str) else started
            if as_utc(started) >= month_start:
                spent += int(cost or 0)
        stopped_list = c["agents_stopped_list"]
        if isinstance(stopped_list, str):
            stopped_list = json.loads(stopped_list or "[]")
        created = c["created_at"]
        created = datetime.fromisoformat(created) if isinstance(created, str) else created
        roles = {role: _count(db, "SELECT count(*) FROM users WHERE company_id = :c AND role = :r AND is_active",
                              c=c["id"], r=role) for role in ("owner", "admin", "user")}
        out.append(CompanyNumbers(
            company_id=c["id"], name=c["name"], slug=c["slug"], status=c["status"], created_at=created,
            owner_name=owner[0] if owner else "", owner_email=owner[1] if owner else "",
            owners=roles["owner"], admins=roles["admin"], employees=roles["user"],
            ai_limit_cents=c["ai_monthly_limit_cents"], ai_spent_micros=spent,
            agents_stopped=bool(c["agents_stopped"]),
            agents_stopped_count=len(stopped_list) if isinstance(stopped_list, list) else 0))
    return out


def _health_sqlite(db: Session) -> Health:
    now = datetime.now(timezone.utc)
    day, week = now - timedelta(hours=24), now - timedelta(days=7)
    return Health(
        companies_active=_count(db, "SELECT count(*) FROM companies WHERE status = 'active'"),
        companies_suspended=_count(db, "SELECT count(*) FROM companies WHERE status <> 'active'"),
        runs_24h=_count(db, "SELECT count(*) FROM agent_runs WHERE started_at >= :d", d=day),
        runs_failed_24h=_count(db, "SELECT count(*) FROM agent_runs WHERE started_at >= :d AND status = 'failed'", d=day),
        jobs_waiting=_count(db, "SELECT count(*) FROM agent_jobs WHERE status = 'queued'"),
        emails_waiting=_count(db, "SELECT count(*) FROM email_outbox WHERE status IN ('pending', 'sending')"),
        emails_given_up_7d=_count(db, "SELECT count(*) FROM email_outbox WHERE status = 'failed' AND created_at >= :w",
                                  w=week),
    )
