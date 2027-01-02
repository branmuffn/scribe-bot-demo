"""AI jobs for the worker queue: "Re-run AI" on a conversation, and cloud requests Brian approved in Review.

Both go through the 'ai_rerun' job (a one-stage pipeline registered in scribe_bot/worker.py). The payload says which
conversation and whether Brian approved this run; approved=True is what the router needs for Stage 1/2 tasks.
"""
from __future__ import annotations

import json
import sqlite3

from scribe_bot.ai.extract import clear_problem, extract_conversation, report_problem
from scribe_bot.core import queue
from scribe_bot.core.db import now

KIND = "ai_rerun"
COMPARE_KIND = "ai_compare"   # Compare with the other model (extract.other_model); keeps both versions


# M1: when the AI can't be reached, try again after 2 min, 10 min, 30 min and 2 h (2 h 42 min in all, enough for an
# ordinary outage). The job waits without holding up recordings. After that, or when waiting can't help (a wrong key,
# the monthly cap, the offline switch), it's an item under Needs you with Try again. It never looks like success.
RETRY_WAITS = (120, 600, 1800, 7200)
PROBLEM = ("failed", "blocked", "blocked_cap")


def settle(ctx: queue.StageContext, result: dict, what: str) -> None:
    """After an AI step: wait and try again (RetryLater), leave a visible item, or nothing if it worked."""
    if result.get("status") not in PROBLEM:
        return
    tries, why = ctx.payload.get("tries", 0), result.get("error") or "no reason given"
    if result.get("retry") and tries < len(RETRY_WAITS):
        raise queue.RetryLater(RETRY_WAITS[tries], why)
    cid = ctx.payload["conversation_id"]
    if ctx.conn.execute("SELECT 1 FROM conversation WHERE id = ? AND deleted_at IS NULL", (cid,)).fetchone():
        report_problem(ctx.conn, cid, what, (f"Tried {tries + 1} times. " if tries else "") + why)


def queue_rerun(conn: sqlite3.Connection, conversation_id: int, approved: bool = False, late: bool = False) -> int | None:
    """Queue one AI run for a conversation; None if one is already waiting (no double clicks, no double spend).
    late: the first try just failed (a new recording's own AI step), so it starts with the first wait."""
    for row in conn.execute("SELECT payload FROM job WHERE kind = ? AND status IN ('pending', 'running')", (KIND,)):
        if json.loads(row[0]).get("conversation_id") == conversation_id:
            return None
    clear_problem(conn, conversation_id, "rerun")
    return queue.enqueue(conn, KIND, payload={"conversation_id": conversation_id, "approved": approved, **(
        {"tries": 1, "not_before": queue.in_seconds(RETRY_WAITS[0])} if late else {})})


def pending_for(conn: sqlite3.Connection, conversation_id: int) -> bool:
    return any(json.loads(r[0]).get("conversation_id") == conversation_id for r in conn.execute(
        "SELECT payload FROM job WHERE kind = ? AND status IN ('pending', 'running')", (KIND,)))


def pending_ids(conn: sqlite3.Connection) -> set[int]:
    """Talks with Summarize / Re-run AI waiting or running, so lists can show "Working…" on their rows."""
    return {json.loads(r[0]).get("conversation_id") for r in conn.execute(
        "SELECT payload FROM job WHERE kind = ? AND status IN ('pending', 'running')", (KIND,))}


def ready_note(conn: sqlite3.Connection, cid: int, result: dict, what: str = "AI notes") -> None:
    """Brian (2026-11-23): Summarize on an older talk finished with no notification, so it was lost among his talks."""
    if result.get("status") != "done":
        return
    from scribe_bot.discord_bot import notify
    row = conn.execute("SELECT title FROM conversation WHERE id = ? AND deleted_at IS NULL", (cid,)).fetchone()
    if row:
        notify.enqueue(conn, "bot", notify.fit(f"{what} ready: ", row["title"] or "Untitled talk"), f"/conversations/{cid}")


def rerun_stage(ctx: queue.StageContext) -> str:
    cid = ctx.payload["conversation_id"]
    result = extract_conversation(ctx.conn, cid, approved=bool(ctx.payload.get("approved")))
    ready_note(ctx.conn, cid, result)
    if result.get("status") == "pending_approval" and ctx.conn.execute(
            "SELECT 1 FROM review_item WHERE kind = 'approval' AND conversation_id = ? AND status = 'open'",
            (cid,)).fetchone() is None:
        ctx.conn.execute("INSERT INTO review_item (kind, conversation_id, payload, created_at) VALUES ('approval', ?, ?, ?)",
                         (cid, json.dumps({"estimate": result.get("estimate")}), now()))
    settle(ctx, result, "rerun")
    return json.dumps(result)


PIPELINE: queue.Pipeline = [("extract", rerun_stage)]


def queue_compare(conn: sqlite3.Connection, conversation_id: int) -> int | None:
    """Brian confirmed the cost on the confirm step, so the run is approved. None if one is already waiting."""
    if compare_pending(conn, conversation_id):
        return None
    clear_problem(conn, conversation_id, "compare")
    return queue.enqueue(conn, COMPARE_KIND, payload={"conversation_id": conversation_id})


def compare_pending(conn: sqlite3.Connection, conversation_id: int) -> bool:
    return any(json.loads(r[0]).get("conversation_id") == conversation_id for r in conn.execute(
        "SELECT payload FROM job WHERE kind = ? AND status IN ('pending', 'running')", (COMPARE_KIND,)))


def compare_stage(ctx: queue.StageContext) -> str:
    from scribe_bot.ai.extract import other_model
    cid = ctx.payload["conversation_id"]
    result = extract_conversation(ctx.conn, cid, approved=True, chain=[other_model(ctx.conn, cid)], keep=False)
    settle(ctx, result, "compare")
    return json.dumps(result)


COMPARE_PIPELINE: queue.Pipeline = [("compare", compare_stage)]


DETAIL_KIND = "ai_detail"   # Detailed notes (Brian confirmed the cost)


def queue_detail(conn: sqlite3.Connection, conversation_id: int) -> int | None:
    if detail_pending(conn, conversation_id):
        return None
    clear_problem(conn, conversation_id, "detail")
    return queue.enqueue(conn, DETAIL_KIND, payload={"conversation_id": conversation_id})


def detail_pending(conn: sqlite3.Connection, conversation_id: int) -> bool:
    return any(json.loads(r[0]).get("conversation_id") == conversation_id for r in conn.execute(
        "SELECT payload FROM job WHERE kind = ? AND status IN ('pending', 'running')", (DETAIL_KIND,)))


def detail_stage(ctx: queue.StageContext) -> str:
    from scribe_bot.ai.extract import detail_conversation
    cid = ctx.payload["conversation_id"]
    result = detail_conversation(ctx.conn, cid, approved=True)
    ready_note(ctx.conn, cid, result, "Detailed notes")
    settle(ctx, result, "detail")
    return json.dumps(result)


DETAIL_PIPELINE: queue.Pipeline = [("detail", detail_stage)]
