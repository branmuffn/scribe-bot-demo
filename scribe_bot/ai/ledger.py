"""Data Ledger (CLAUDE.md rule 2): one row for every outbound call, including blocked and failed ones.

sent_summary describes what was sent ("talk #12 transcript, 240 lines") and never contains the content.
Months are calendar months in UTC, matching the ledger's UTC timestamps.
"""
from __future__ import annotations

import calendar
import sqlite3
from datetime import datetime, timezone

from scribe_bot.core.db import now


def record(conn: sqlite3.Connection, *, provider: str, model: str, task: str, sent_summary: str,
           account_id: int | None = None, conversation_id: int | None = None, tokens_in: int | None = None,
           tokens_out: int | None = None, cost_usd: float = 0.0, training_policy: str | None = None,
           status: str = "ok") -> int:
    cur = conn.execute(
        "INSERT INTO ledger_entry (time, account_id, provider, model, task, conversation_id, sent_summary, tokens_in, "
        "tokens_out, cost_usd, training_policy, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (now(), account_id, provider, model, task, conversation_id, sent_summary, tokens_in, tokens_out, cost_usd,
         training_policy, status),
    )
    return cur.lastrowid


def month_key(at: datetime | None = None) -> str:
    """The month on the M14's clock."""
    return (at.astimezone() if at else datetime.now().astimezone()).strftime("%Y-%m")


def month_bounds(month: str | None = None) -> tuple[str, str]:
    """Start of the month and of the next one on the M14's clock, in UTC as the ledger keeps its times."""
    y, m = map(int, (month or month_key()).split("-"))
    utc = lambda y, m: datetime(y, m, 1).astimezone().astimezone(timezone.utc).isoformat(timespec="seconds")  # noqa: E731
    return utc(y, m), utc(y + m // 12, m % 12 + 1)


def spend(conn: sqlite3.Connection, month: str | None = None, account_id: int | None = None) -> float:
    q = "SELECT coalesce(sum(cost_usd), 0) FROM ledger_entry WHERE time >= ? AND time < ?"
    args: list = [*month_bounds(month)]
    if account_id is not None:
        q += " AND account_id = ?"
        args.append(account_id)
    return round(conn.execute(q, args).fetchone()[0], 6)


def forecast(month_spend: float, at: datetime) -> float:
    """Straight-line month-end estimate from spend so far."""
    days = calendar.monthrange(at.year, at.month)[1]
    elapsed = at.day - 1 + (at.hour * 3600 + at.minute * 60) / 86400
    return round(month_spend * days / max(elapsed, 1), 4)
