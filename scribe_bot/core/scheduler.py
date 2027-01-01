"""Scheduled jobs with last-success tracking and catch-up (SPEC §3.10, CLAUDE.md rule 5).

Each schedule records its last success in schedule_run. When the scheduler checks (every minute, and at startup),
a job whose most recent scheduled time is after its last success runs once, however many times it was missed.
The job is told how many runs it missed and since when, so e.g. the briefing can send one combined catch-up.
A brand-new schedule starts counting from when it is first seen (installing it doesn't fire a "missed" run).
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class Missed:
    since: datetime          # last success
    count: int               # scheduled times missed (1 = on time)

    @property
    def catching_up(self) -> bool:
        return self.count > 1


@dataclass(frozen=True)
class Schedule:
    name: str
    hour: int
    minute: int = 0
    weekday: int | None = None   # None = every day; 0 = Monday ... 6 = Sunday
    run: Callable[[Missed], None] = lambda missed: None

    def times_between(self, start: datetime, end: datetime) -> list[datetime]:
        """Scheduled times t with start < t <= end, in end's time zone."""
        # By the clock of each day (2026-12-31): with today's offset for all of them, Saturday's jobs looked missed in the
        # night the clocks go back, and ran twice. "now" on this computer has only a fixed offset, so ask the system.
        fixed = isinstance(end.tzinfo, timezone) and end.astimezone().utcoffset() == end.utcoffset()
        day, out = start.astimezone(end.tzinfo).date() - timedelta(days=1), []
        while day <= end.date():
            t = datetime(day.year, day.month, day.day, self.hour, self.minute)
            t = t.astimezone() if fixed else t.replace(tzinfo=end.tzinfo)
            if start.timestamp() < t.timestamp() <= end.timestamp() and self.weekday in (None, day.weekday()):
                out.append(t)
            day += timedelta(days=1)
        return out


def _row(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM schedule_run WHERE job_name = ?", (name,)).fetchone()


# L5: a schedule that fails (or takes the worker down with it) used to start again every 30 seconds, silently.
RETRY_MINUTES = (5, 15, 60)     # after the 1st, 2nd, 3rd... failure in a row (then every hour)
TELL_AFTER = 3


def _tries(conn: sqlite3.Connection, name: str) -> int:
    """Tries in a row that didn't finish. Counted when a try starts, so one that was cut off counts too."""
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (f"schedule_tries:{name}",)).fetchone()
    return int(row[0]) if row else 0


def _too_soon(row: sqlite3.Row, tries: int, now: datetime) -> bool:
    if not tries or not row["last_attempt_at"]:
        return False
    waited = now - datetime.fromisoformat(row["last_attempt_at"])
    return timedelta(0) <= waited < timedelta(minutes=RETRY_MINUTES[min(tries, len(RETRY_MINUTES)) - 1])


def run_due(conn: sqlite3.Connection, schedules: list[Schedule], now: datetime) -> list[tuple[str, Missed]]:
    """Run each schedule that is due, once. Returns what ran. A failed run stays due and is retried after a wait."""
    ran = []
    for s in schedules:
        row = _row(conn, s.name)
        if row is None:
            conn.execute("INSERT INTO schedule_run (job_name, last_success_at, status) VALUES (?, ?, 'new')",
                         (s.name, now.isoformat()))
            continue
        since = datetime.fromisoformat(row["last_success_at"])
        missed = s.times_between(since, now)
        if not missed:
            continue
        tries = _tries(conn, s.name)
        if _too_soon(row, tries, now):
            continue
        if tries == TELL_AFTER:
            from scribe_bot.discord_bot import notify
            notify.enqueue(conn, "alerts", f"🔴 The nightly job “{s.name}” failed {tries} times in a row. Trying again every hour", "/settings/backups")
        info = Missed(since=since, count=len(missed))
        conn.execute("INSERT OR REPLACE INTO setting (key, value) VALUES (?, ?)", (f"schedule_tries:{s.name}", str(tries + 1)))
        conn.execute("UPDATE schedule_run SET last_attempt_at = ?, status = 'running' WHERE job_name = ?",
                     (now.isoformat(), s.name))
        try:
            s.run(info)
        except Exception as e:
            conn.execute("UPDATE schedule_run SET status = ? WHERE job_name = ?", (f"failed: {e}"[:500], s.name))
            continue
        conn.execute("UPDATE schedule_run SET last_success_at = ?, status = 'ok' WHERE job_name = ?",
                     (now.isoformat(), s.name))
        conn.execute("DELETE FROM setting WHERE key = ?", (f"schedule_tries:{s.name}",))
        ran.append((s.name, info))
    return ran
