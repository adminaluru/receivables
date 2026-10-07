"""Small date/time helpers shared across services."""
from datetime import datetime, timezone


def as_utc(dt: datetime) -> datetime:
    """Treat a naive datetime as UTC. SQLite returns naive datetimes; PostgreSQL returns aware ones."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
