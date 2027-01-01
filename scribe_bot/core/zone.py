"""Whose clock counts (Brian, 2026-12-31: "reminders in the time of where you are").

The M14 stands at home, he may be travelling. Each browser sends its own time zone (cookie `tz`, set by base.html) and the
web app reads and shows every time in it: `local()`, `today()`. Without that cookie, in the worker and for the nightly
jobs, it is the M14's own clock, as before. The phone's zone is also saved (setting `my_tz`): the quiet hours follow it.
"""
from __future__ import annotations

import contextvars
import sqlite3
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

COOKIE = "tz"
SETTING = "my_tz"
NAMES = {"America/New_York": "Eastern", "America/Chicago": "Central", "America/Denver": "Mountain", "America/Los_Angeles": "Pacific"}
_here: contextvars.ContextVar[ZoneInfo | None] = contextvars.ContextVar("zone", default=None)


@lru_cache(maxsize=64)
def read(name: str | None) -> ZoneInfo | None:
    """The zone with this name, None for anything else (the name comes from a cookie)."""
    if not name or len(name) > 60 or "/" not in name:
        return None
    try:
        return ZoneInfo(name)
    except (ValueError, OSError, KeyError):   # ZoneInfoNotFoundError is a KeyError
        return None


def use(name: str | None) -> ZoneInfo | None:
    """From here on, in this request, times are in this zone (None: the M14's)."""
    z = read(name)
    _here.set(z)
    return z


def local(dt: datetime | None = None) -> datetime:
    """This moment on the reader's clock; without one, now. A time without a zone is meant on the reader's clock."""
    z = _here.get()
    if dt is None:
        return datetime.now(z).astimezone(z)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=z) if z else dt.astimezone()
    return dt.astimezone(z)


def today() -> date:
    return local().date()


def offset_min() -> int:
    """Minutes ahead of world time, for the page (it loads itself once more when the phone's differ)."""
    return int(local().utcoffset().total_seconds() // 60)


def label(z: ZoneInfo | None) -> str:
    return f"{NAMES.get(z.key) or z.key.split('/')[-1].replace('_', ' ')} time" if z else ""


def away() -> str:
    """"Tokyo time" while the reader's clock differs from the M14's, else nothing."""
    z = _here.get()
    return label(z) if z and datetime.now(z).utcoffset() != datetime.now().astimezone().utcoffset() else ""


def phone(conn: sqlite3.Connection) -> ZoneInfo | None:
    return read((conn.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone() or [None])[0])


def on_phone(conn: sqlite3.Connection, at: datetime | None = None) -> datetime:
    """A moment on his phone's clock: what the quiet hours go by."""
    at = at or datetime.now().astimezone()
    z = phone(conn)
    return at.astimezone(z) if z else at


def remember(conn: sqlite3.Connection, z: ZoneInfo) -> None:
    conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (SETTING, z.key))
