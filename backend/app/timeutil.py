"""Small date/time helpers shared across services."""
from datetime import datetime, timezone


def as_utc(dt: datetime) -> datetime:
    """Return dt in UTC. SQLite returns naive datetimes (taken as UTC); PostgreSQL returns aware ones
    in the session's time zone, which may not be UTC, so those are converted."""
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
