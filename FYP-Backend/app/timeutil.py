"""Time helpers. All times are UTC. SQLite forgets the time zone when it stores a time, so `as_utc` puts it back."""
from datetime import datetime, timezone


def now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def iso(d: datetime | None) -> str | None:
    """2026-12-15T10:15:00Z, the timestamp format in api.md."""
    d = as_utc(d)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None
