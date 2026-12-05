"""UTC storage with Asia/Kuala_Lumpur display."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

MYT = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fmt_myt(value: str | None) -> str:
    if not value:
        return ""
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(MYT).strftime("%Y-%m-%d %H:%M MYT")


def stamp_myt() -> str:
    return datetime.now(MYT).strftime("%Y%m%d-%H%M%S")
