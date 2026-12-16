from datetime import datetime, timezone


def iso_utc(dt: datetime | None) -> str | None:
    """Serialize a naive-UTC DB datetime as ISO-8601 with a trailing Z."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
