"""Shared helpers for the pages (split out of routes.py, P4 2026-11-26). Pages and actions (SPEC §3.8, OUTPUT_DESIGN.md v1). Plain forms + redirects; HTMX boosts them (no page reloads)."""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BeforeValidator

from scribe_bot.ai import accounts, costs, extract, jobs as ai_jobs, ledger, prompts, router as ai_router
from scribe_bot.backup.restic import KEEP_MONTHS
from scribe_bot.backup.trash import TRASH_DAYS, purge_due as trash_purge_due
from scribe_bot.core.names import first_name
from scribe_bot.core import cleanup, cleanup_devices, db, queue, machine, people as people_svc, progress, tags as tags_svc, talk, zone
from scribe_bot.discord_bot import notify, sender
from scribe_bot.pipeline import control, identify, ingest, merge as merge_svc, pace, peek, recorder_names, voicememo
from scribe_bot.web import ahead, export, inbox as inbox_svc, undo
from scribe_bot.web.app import (READABLE, area_of, iso_day, local_date, local_datetime, me_label, public_demo, templates,
                                 worker_status)

# Second look (2026-12-16): the machine's name and the demo's shorter names, the same as the pages use (see app.py)
machine_label = templates.env.globals["machine_label"]
demo_names = templates.env.filters["demo_names"]


def _id_or_none(v):
    """A picker's "＋ Someone new" / "Who is it?" choice isn't a number: treat it as no pick, so a typed name decides
    (Brian, 2026-11-22: naming someone new gave "error 422")."""
    if v is None or isinstance(v, int):
        return v
    try:
        return int(str(v).strip())
    except ValueError:
        return None


def _id_list(raw: str) -> list[int]:
    """Ids from a form's "3,5,8" list, in order; anything that isn't a whole number is skipped."""
    return [int(x) for x in raw.split(",") if x.strip().isdecimal()]


def _ids(raw: str) -> list[int]:
    """The same, each id once."""
    return list(dict.fromkeys(_id_list(raw)))


OptId = Annotated[int | None, Form(), BeforeValidator(_id_or_none)]   # a form field; validator inside Annotated so it runs

router = APIRouter()
ME = 1
AUDIO_TYPES = {".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".opus": "audio/ogg",
               ".ogg": "audio/ogg", ".aac": "audio/aac", ".flac": "audio/flac"}
UPLOAD_TYPES = tuple(AUDIO_TYPES)   # the same types the pipeline picks up (paths.AUDIO_EXTS), so nothing is saved and then ignored
DEFAULT_CAP_USD = 10.0


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(request.app.state.cfg.db_path, any_thread=True)
    try:
        yield conn
    finally:
        conn.close()


Conn = Depends(get_conn)


AWAKE = "(r.snoozed_until IS NULL OR r.snoozed_until <= ?)"   # review items not put off until later
REVIEW_FROM = "review_item r LEFT JOIN conversation c ON c.id = r.conversation_id"


# Snooze ("Remind me") choices for Needs you items. Times are on the reader's clock (zone.py); stored as UTC ISO like db.now().
EVENING, MORNING = time(18), time(8)


def snooze_options(now: datetime | None = None) -> list[tuple[str, str]]:
    """(value, label) for the ⋯ menu. "This evening" only while it's still a while away (before 5 PM)."""
    now = zone.local(now)
    there = f", {zone.away()}" if zone.away() else ""   # "8 AM, Tokyo time" while the M14 is elsewhere
    monday = now.date() + timedelta(days=(7 - now.weekday()) % 7 or 7)
    return [("1h", "In 1 hour"), *([("evening", f"This evening (6 PM{there})")] if now.hour < 17 else []),
            ("tomorrow", f"Tomorrow morning (8 AM{there})"), ("monday", f"Next Monday, {monday:%b} {monday.day} (8 AM{there})")]


def snooze_until(choice: str, at: str = "", now: datetime | None = None) -> str:
    """When a snoozed item comes back. choice: 1h, evening, tomorrow, monday, or pick (at = 'YYYY-MM-DDTHH:MM', local)."""
    now = zone.local(now)
    today = now.date()
    if choice == "1h":
        t = now + timedelta(hours=1)
    elif choice == "pick":
        try:
            t = zone.local(datetime.fromisoformat(at))   # naive = local time (DST-aware)
        except ValueError:
            raise HTTPException(400, "Pick a date and time")
        if t <= now:
            raise HTTPException(400, "Pick a time in the future")
    elif choice == "evening" and now.time() < EVENING:
        t = zone.local(datetime.combine(today, EVENING))
    elif choice == "monday":
        t = zone.local(datetime.combine(today + timedelta(days=(7 - today.weekday()) % 7 or 7), MORNING))
    else:   # tomorrow (and "evening" once it's past 6 PM)
        t = zone.local(datetime.combine(today + timedelta(days=1), MORNING))
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


templates.env.globals["snooze_options"] = snooze_options
templates.env.globals["backup_months"] = KEEP_MONTHS


TASKS_PER_PAGE = 100   # the rest behind "Show more": keeps big lists under the page-speed budget
PAGE = 50              # rows per "Show more" step on the other long lists


def paged(conn: sqlite3.Connection, sql: str, args, n: int, step: int = PAGE) -> tuple[list, int]:
    """The first n rows of sql (which has no LIMIT) and how many there are in all, for "Show more · 40 left".
    Counts only when there are more, so a short list costs one query."""
    n = max(step, min(n, 5000))
    rows = conn.execute(f"{sql} LIMIT {n + 1}", args).fetchall()
    if len(rows) <= n:
        return rows, len(rows)
    return rows[:n], conn.execute(f"SELECT count(*) FROM ({sql})", args).fetchone()[0]


def review_scope(area: str) -> tuple[str, list]:
    """The review items that count (Needs you, the Today tab, /review): not from a conversation in Trash, speakers that
    still exist, and the Work/Home toggle (an item uses its conversation's area; unfiled or none: shows under both)."""
    a, args = area_clause(area, "c.area")
    return (f"{live('r')} AND (r.kind != 'speaker' OR EXISTS (SELECT 1 FROM speaker s WHERE s.id = r.ref_id)) "
            "AND (r.kind != 'inbox' OR r.status != 'open' OR NOT EXISTS (SELECT 1 FROM task x WHERE x.id = r.ref_id AND x.status != 'open'))"
            f"{a}"), args


def put_off(conn: sqlite3.Connection, what: str) -> bool:
    """The M14 line or the older-recordings line on Today is snoozed (setting later:<what>)."""
    return setting(conn, f"later:{what}", "") > db.now()


def needs_total(conn: sqlite3.Connection, area: str, m14: list[str]) -> int:
    """The Today tab's number, the same as "Needs you · N": one per row there (each review item, plus the M14 line, the
    older-recordings line and the old-tasks line when they show)."""
    scope, args = review_scope(area)
    n = conn.execute(f"SELECT count(*) FROM {REVIEW_FROM} WHERE r.status = 'open' AND {AWAKE} AND {scope} AND NOT {IS_RECORDING}",
                     [db.now(), *args]).fetchone()[0]
    a, targs = area_clause(area, "t.area")
    n += bool(m14) and not put_off(conn, "m14")
    n += bool(conn.execute(f"SELECT 1 FROM task t WHERE {cleanup.STALE} AND {LIVE_TASK}{a} LIMIT 1", targs).fetchone())
    n += conn.execute(f"SELECT count(*) FROM task t WHERE {REMIND_DUE} AND {LIVE_TASK}{a}", [db.now(), *targs]).fetchone()[0]
    return n


# Recordings waiting for an OK live on the Inbox page (Brian, 2026-11-20), not under Needs you.
IS_RECORDING = "(r.kind = 'approval' AND json_extract(r.payload, '$.recording_id') IS NOT NULL)"


def inbox_count(conn: sqlite3.Connection, n_older: int | None = None) -> int:
    """The Inbox tab's number: recordings waiting for an OK (not snoozed) plus older ones never processed (n_older, when
    the caller already counted them)."""
    if n_older is None:
        n_older = conn.execute("SELECT count(*) FROM recording WHERE status = 'backlog'").fetchone()[0]
    return conn.execute(f"SELECT count(*) FROM review_item r WHERE r.status = 'open' AND {AWAKE} AND {IS_RECORDING}",
                        (db.now(),)).fetchone()[0] + n_older


REMIND_DUE = "t.status = 'open' AND t.remind_at <= ?"   # a task reminder whose time has come (Needs you)


# P2.7 (Brian picked A, 2026-11-26): the All/Work/Home switch only changes these pages; elsewhere (Status, Settings,
# Costs, Inbox, a talk, Trash...) it shows greyed out and can't be tapped, instead of reloading the page for nothing.
AREA_PAGES = {"today.html", "conversations.html", "tasks.html", "people.html", "person.html", "review.html", "search.html"}


def day_clauses(start: str | None, end: str | None) -> list[tuple[str, str]]:
    """The From / To date filters as (SQL on conversation c, value). M10: the days are Brian's own (the M14's clock), as
    every list shows them; times are stored in UTC, so an 8:30 PM talk was only found on the next day. A date that isn't
    one is ignored."""
    out = []
    for day, extra, op in ((start, 0, ">="), (end, 1, "<")):
        try:
            midnight = datetime.combine(date.fromisoformat((day or "")[:10]) + timedelta(days=extra), datetime.min.time())
            out.append((f"datetime(coalesce(c.started_at, c.created_at)) {op} ?",
                        zone.local(midnight).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
        except (ValueError, OverflowError):
            continue
    return out


def render(request: Request, name: str, nav: str, conn: sqlite3.Connection | None = None, **ctx) -> HTMLResponse:
    area = area_of(request)
    page = {"nav": nav, "area": area, "area_used": name in AREA_PAGES and not ctx.get("trash"), "today": zone.today().isoformat(), "now_iso": db.now(),
            "toast": NOTES.get(request.query_params.get("note", "")), "today_label": zone.today().strftime("%A, %B %-d")}
    if conn:   # the header, tab bar and sidebar counts every page shows
        m14 = machine.needs_attention(conn)
        notify.tidy(conn)   # done things leave the bell before its count is read
        trash_purge_due(conn, request.app.state.cfg)
        n_older = conn.execute("SELECT count(*) FROM recording WHERE status = 'backlog'").fetchone()[0]
        page.update(undo=None if ahead.wanted(request) else undo.latest(conn),   # a kept page may open minutes later
                     needs_count=needs_total(conn, area, m14), head_alert=bool(m14),
                    ring=status_ring(conn, bool(m14)), n_older=n_older, bell_new=bell_new(conn),
                    n_trash=conn.execute("SELECT (SELECT count(*) FROM conversation WHERE deleted_at IS NOT NULL AND purge_at IS NULL) + "   # and deleted Inbox recordings
                                         "(SELECT count(*) FROM recording r WHERE r.status = 'declined' AND r.audio_deleted_at IS NULL AND EXISTS "
                                         "(SELECT 1 FROM review_item i WHERE i.kind = 'approval' AND i.ref_id = r.id AND i.status = 'dismissed'))"
                                         ).fetchone()[0],
                    demo_tour=tour_conversation(conn) if public_demo() else None, ask_first=ingest.ask_first(conn),
                    inbox_count=inbox_count(conn, n_older), gone_mark=gone_mark(conn))
    else:
        page.update(undo=None, needs_count=0, head_alert=False, ring=None, n_trash=0, n_older=0, bell_new=0,
                    demo_tour=None, ask_first=False, inbox_count=0, gone_mark=0)
    return templates.TemplateResponse(request, name, {**page, **ctx})


def gone_mark(conn: sqlite3.Connection) -> int:
    """B7: the newest removal this page already reflects (base.html hands it to app.js, which asks /gone for newer ones)."""
    return conn.execute("SELECT coalesce(max(id), 0) FROM removal").fetchone()[0]


@router.get("/gone")
def gone(since: int = 0, conn: sqlite3.Connection = Conn) -> JSONResponse:
    """B7 (Brian, 2026-11-25): what was removed since this page was drawn, on any device: kinds and ids only, no
    content. app.js asks every 25 s (it's also the keep-alive) and takes those rows off the screen."""
    mark = gone_mark(conn)
    rows = conn.execute("SELECT id, kind, ref_id FROM removal r WHERE id > ? AND id <= ? AND NOT (CASE kind "   # Undo brought it back: nothing to take away
                        "WHEN 'task' THEN EXISTS (SELECT 1 FROM task WHERE id = r.ref_id AND status != 'dropped') "
                        "WHEN 'talk' THEN EXISTS (SELECT 1 FROM conversation WHERE id = r.ref_id AND deleted_at IS NULL) "
                        "WHEN 'person' THEN EXISTS (SELECT 1 FROM person WHERE id = r.ref_id) ELSE 0 END) ORDER BY id LIMIT 200", (since, mark)).fetchall()
    last = rows[-1][0] if len(rows) == 200 else mark
    return JSONResponse({"last": last, "gone": [{"k": r[1], "id": r[2]} for r in rows]},
                        headers={"Cache-Control": "no-store"})


def status_ring(conn: sqlite3.Connection, alert: bool) -> dict:
    """Top-bar status ring (Brian picked B, 2026-11-21): fills while a talk processes; ❚❚ while paused; a red dot when
    the M14 needs attention. Tapping it opens the status sheet (/status/sheet)."""
    jobs = progress.active_jobs(conn) if conn.execute(
        "SELECT 1 FROM job WHERE kind = 'recording' AND status IN ('running', 'pending') LIMIT 1").fetchone() else []
    run = next((j for j in jobs if j.get("started")), jobs[0] if jobs else None)
    return {"active": bool(jobs), "pct": run["percent"] if run else 0, "n": len(jobs), "alert": alert,
            "paused": control.state(conn)["paused"]}


@router.get("/status/ring", response_class=HTMLResponse)
def status_ring_fragment(request: Request, conn: sqlite3.Connection = Conn):
    m14 = machine.needs_attention(conn)
    return templates.TemplateResponse(request, "_ring.html", {"ring": status_ring(conn, bool(m14))})


@router.get("/status/sheet", response_class=HTMLResponse)
def status_sheet(request: Request, conn: sqlite3.Connection = Conn):
    """The ring's sheet: processing now, the M14, AI costs this month, processing history, Help."""
    jobs = progress.active_jobs(conn)
    m14 = machine.needs_attention(conn)
    d = machine.card(machine.latest(conn))
    cap = float(setting(conn, "global_cap_usd", str(DEFAULT_CAP_USD)))
    last = conn.execute("SELECT j.id, j.updated_at, j.recording_id, r.title, c.title AS ctitle FROM job j "
                        "LEFT JOIN recording r ON r.id = j.recording_id LEFT JOIN conversation c ON c.recording_id = j.recording_id "
                        "WHERE j.kind = 'recording' AND j.status = 'done' ORDER BY j.id DESC LIMIT 1").fetchone()
    took = ""
    if last:
        first = conn.execute("SELECT min(started_at) FROM stage_run WHERE job_id = ?", (last["id"],)).fetchone()[0]
        if first:
            took = progress.duration_label((datetime.fromisoformat(last["updated_at"]) - datetime.fromisoformat(first)).total_seconds())
    return templates.TemplateResponse(request, "_status_sheet.html", {
        "jobs": jobs, "ctl": control.state(conn), "m14": m14, "d": d, "spend": spend(conn, month_start()), "cap": cap,
        "last": last, "took": took, "n_cleanup": cleanup_devices.counts(conn).get("todo", 0)})


@router.get("/cleanup", response_class=HTMLResponse)
def cleanup_page(request: Request, conn: sqlite3.Connection = Conn):
    """Delete-from-your-devices checklist (Brian, 2026-11-21), grouped by device."""
    return render(request, "cleanup.html", "more", conn, rows=cleanup_devices.checklist(conn), devices=cleanup_devices.DEVICES,
                  ask=cleanup_devices.counts(conn).get("ask", 0))


@router.post("/cleanup/answer")
def cleanup_answer(request: Request, keep: int = Form(0), conn: sqlite3.Connection = Conn):
    """The Today pop-up: Add to my cleanup list (keep=0) or Keep them on my devices (keep=1)."""
    with db.transaction(conn):
        cleanup_devices.set_status(conn, None, "kept" if keep else "todo", only="ask")
    return RedirectResponse("/" if keep else "/cleanup", status_code=303)


@router.post("/cleanup/{cid}/{what}")
def cleanup_mark(request: Request, cid: int, what: str, conn: sqlite3.Connection = Conn):
    """Tick (done), untick (todo) or Keep (kept) one row."""
    if what not in ("done", "todo", "kept"):
        raise HTTPException(404)
    with db.transaction(conn):
        cleanup_devices.set_status(conn, [cid], what)
    return back(request, "/cleanup")


def bell_new(conn: sqlite3.Connection) -> int:
    """Notifications since you last opened 🔔 (the dot on the bell)."""
    return conn.execute("SELECT count(*) FROM notification WHERE created_at > ? AND dismissed_at IS NULL",
                        (setting(conn, "notifications_seen_at", ""),)).fetchone()[0]


@router.get("/notifications", response_class=HTMLResponse)
def notifications_page(request: Request, tab: str = "current", sent: int = 0, n: int = PAGE, conn: sqlite3.Connection = Conn):
    """What Scribe Bot sent to Discord, newest first: Current (✕ dismisses) and Dismissed (Restore). Opening it clears
    the bell's dot; the new ones stay marked here."""
    tab = "dismissed" if tab == "dismissed" else "current"
    seen = setting(conn, "notifications_seen_at", "")
    sql = ("SELECT * FROM notification WHERE dismissed_at IS NOT NULL ORDER BY dismissed_at DESC, id DESC" if tab == "dismissed"
           else "SELECT * FROM notification WHERE dismissed_at IS NULL ORDER BY created_at DESC, id DESC")
    rows, total = paged(conn, sql, [], n)
    n_current, n_dismissed = conn.execute("SELECT count(*) - count(dismissed_at), count(dismissed_at) FROM notification").fetchone()
    with db.transaction(conn):
        set_setting(conn, "notifications_seen_at", db.now())
    return render(request, "notifications.html", "more", conn, rows=rows, total=total, seen=seen, tab=tab,
                  n_current=n_current, n_dismissed=n_dismissed, sent=bool(sent),
                  quiet=sender.in_quiet_hours(zone.on_phone(conn)))


@router.post("/notifications/{nid}/dismiss")
def notification_dismiss(request: Request, nid: int, conn: sqlite3.Connection = Conn):
    with db.transaction(conn):
        undo.save(conn, "Notification dismissed", [("notification", nid)])
        conn.execute("UPDATE notification SET dismissed_at = ? WHERE id = ? AND dismissed_at IS NULL", (db.now(), nid))
    return back(request, "/notifications")


@router.get("/notifications/{nid}/open")
def notification_open(nid: int, conn: sqlite3.Connection = Conn):
    """Tapping a notification opens its link and moves it to Dismissed (it's been seen)."""
    n = conn.execute("SELECT link FROM notification WHERE id = ?", (nid,)).fetchone()
    conn.execute("UPDATE notification SET dismissed_at = ? WHERE id = ? AND dismissed_at IS NULL", (db.now(), nid))
    ok = n and n["link"] and n["link"].startswith("/") and not n["link"].startswith(("//", "/\\"))   # R5-14: never off-site
    return RedirectResponse(n["link"] if ok else "/notifications", status_code=303)


@router.post("/notifications/dismiss-all")
def notifications_dismiss_all(request: Request, conn: sqlite3.Connection = Conn):
    ids = [r[0] for r in conn.execute("SELECT id FROM notification WHERE dismissed_at IS NULL")]
    if ids:
        with db.transaction(conn):
            undo.save(conn, f"{len(ids)} notification{'s' if len(ids) != 1 else ''} dismissed", [("notification", i) for i in ids])
            conn.execute("UPDATE notification SET dismissed_at = ? WHERE dismissed_at IS NULL", (db.now(),))
    return back(request, "/notifications")


@router.post("/notifications/{nid}/restore")
def notification_restore(request: Request, nid: int, conn: sqlite3.Connection = Conn):
    with db.transaction(conn):
        conn.execute("UPDATE notification SET dismissed_at = NULL WHERE id = ?", (nid,))
    return back(request, "/notifications?tab=dismissed")


@router.post("/notifications/test")
def notifications_test(request: Request, conn: sqlite3.Connection = Conn):
    """Brian's check that pushes reach his phone: one harmless line to each Discord channel (the worker sends within
    ~5 s; quiet hours hold the #scribe-bot one until 7 AM). No content, like every notification."""
    if stop := demo_stop(request, "send", "/notifications"):
        return stop
    with db.transaction(conn):
        for channel, name in (("bot", "#scribe-bot"), ("alerts", "#alerts")):
            notify.enqueue(conn, channel, f"🔔 Test notification from Scribe Bot ({name})", "/notifications")
    return RedirectResponse("/notifications?sent=1", status_code=303)


def back(request: Request, default: str = "/", note: str | None = None) -> RedirectResponse:
    url = request.headers.get("referer") or default
    return RedirectResponse(with_note(url, note) if note else url, status_code=303)


# Short notes shown in the bar at the bottom after an action that runs in the background (Brian's bug list: an action
# with no visible progress). The page gets only a key (?note=...); the words come from here, never from the address.
NOTES = {
    # U1 (Brian, 2026-11-25): the Summarize note ran off the phone screen. Notes stay short (PREFERENCES §3) and wrap.
    "transcribing": "Started transcribing. It shows under Talks › Processing.",
    "summarizing": "Started summarizing. The talk shows Summarizing until it's ready.",
    "voice-merged": "Named here. The voice can't be learned from a merged talk.",
    # D-11: the public demo (scribe-bot-demo on Vercel) runs none of these; the button ends in one of these notes
    "demo-ai": "Demo: the AI doesn't run here. Nothing was sent or charged.",
    "demo-run": "Demo: nothing is transcribed or summarized here. Nothing was sent.",
    "demo-audio": "Demo: audio isn't processed here, so merging is off.",
    "demo-upload": "Demo: recordings can't be added here. Nothing was uploaded.",
    "demo-keys": "Demo: accounts and keys can't be added or tested here.",
    "demo-send": "Demo: nothing is sent from here.",
}


def demo_stop(request: Request, what: str, default: str = "/") -> RedirectResponse | None:
    """D-11: on the public demo, an action that would transcribe, call an AI, take a recording, use a key or send a
    message does nothing and goes back with a short note (no job is queued, so nothing sits "waiting" forever).
    Returns None everywhere else, so the real app is unchanged."""
    if not public_demo():
        return None
    ref = request.headers.get("referer") or ""
    if urlsplit(ref).path.endswith("/confirm"):   # F12: Confirm left you on the confirm box; go where the real app goes
        return RedirectResponse(with_note(default, f"demo-{what}"), status_code=303)
    return back(request, default, note=f"demo-{what}")


def with_note(url: str, note: str) -> str:
    u = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "note"] + [("note", note)]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), u.fragment))


def area_clause(area: str, col: str) -> tuple[str, list]:
    """Work/Personal filter. Items with no area yet (e.g. Inbox tasks the AI couldn't file) show under both."""
    return ("", []) if area == "all" else (f" AND ({col} = ? OR {col} IS NULL)", [area])


def live(alias: str) -> str:
    """Rows from a conversation in Trash are hidden everywhere until it's restored (rows with no conversation stay)."""
    return f"NOT EXISTS (SELECT 1 FROM conversation z WHERE z.id = {alias}.conversation_id AND z.deleted_at IS NOT NULL)"


LIVE_TASK = live("t")
DUE_ORDER = "t.due IS NULL, t.due NOT LIKE '____-__-__%', t.due"   # real dates first, then dates said in words, then none


def setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (key, value))


def index(conn: sqlite3.Connection, kind: str, ref_id: int, conversation_id: int | None, text: str) -> None:
    unindex(conn, kind, ref_id)
    conn.execute("INSERT INTO search_index (kind, ref_id, conversation_id, text) VALUES (?, ?, ?, ?)",
                 (kind, ref_id, conversation_id, text))


def unindex(conn: sqlite3.Connection, kind: str, ref_id: int) -> None:
    conn.execute("DELETE FROM search_index WHERE kind = ? AND ref_id = ?", (kind, ref_id))


def local_midnight() -> str:
    """The start of today on the M14's clock, as UTC ISO: what "today" means on Costs and in Settings."""
    return zone.local(datetime.combine(zone.today(), time())).astimezone(timezone.utc).isoformat(timespec="seconds")


def month_start() -> str:
    """The 1st on the M14's clock, as the monthly cap counts it (until 2027-01-01 it turned over at midnight in London)."""
    return ledger.month_bounds()[0]


def spend(conn: sqlite3.Connection, since: str) -> float:
    return conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM ledger_entry WHERE time >= ?", (since,)).fetchone()[0]


def people(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, name FROM person WHERE stands_for_speaker IS NULL ORDER BY id = 1 DESC, name").fetchall()


@router.get("/people/pick")
def people_pick(request: Request, sid: int = 0, cid: int = 0, conn: sqlite3.Connection = Conn) -> JSONResponse:
    """The person picker (Brian picked A, 2026-11-22 night): everyone A-Z with how often they appear, plus up to 5
    suggestions: a voice match for this speaker, people from talks the same week, then the people named most often."""
    rows = conn.execute(
        "SELECT p.id, p.name, count(DISTINCT c.id) AS n, max(coalesce(c.started_at, c.created_at)) AS last "
        "FROM person p LEFT JOIN speaker s ON s.person_id = p.id LEFT JOIN conversation c ON c.id = s.conversation_id AND c.deleted_at IS NULL "
        "WHERE p.stands_for_speaker IS NULL GROUP BY p.id ORDER BY p.name COLLATE NOCASE").fetchall()
    def sub(r):
        return (f"In {r['n']} talk{'s' if r['n'] != 1 else ''}" + (f" · last {local_date(r['last'])}" if r["last"] else "")) if r["n"] else "Not in a talk yet"
    everyone = [{"id": r["id"], "name": me_label(r["name"]) if r["id"] == ME else demo_names(r["name"]), "sub": sub(r)} for r in rows]
    by_id = {p["id"]: p for p in everyone}
    sug: list[dict] = []
    def add(pid, why):
        if pid in by_id and pid not in [x["id"] for x in sug] and len(sug) < 5:
            sug.append({**by_id[pid], "sub": why})
    if sid:   # voice match: this speaker's voice against everyone's voiceprint
        try:
            emb = identify.speaker_embedding(conn, sid, request.app.state.cfg)
            if emb:
                scores = sorted(((identify.cosine(emb, v), pid) for pid, v in identify.known_prints(conn).items()), reverse=True)
                for sc, pid in scores[:2]:
                    if sc >= 0.45:
                        add(pid, f"Voice match {round(sc * 100)}%")
        except Exception:   # no embeddings for this talk: just skip the voice suggestion
            pass
    if cid:   # people from talks within a week of this one
        for r in conn.execute(
                "SELECT s.person_id, count(*) AS k, max(coalesce(nullif(c.short_title, ''), c.title)) AS t FROM speaker s JOIN conversation c ON c.id = s.conversation_id "
                "JOIN conversation me ON me.id = ? WHERE c.id != me.id AND c.deleted_at IS NULL AND s.person_id IS NOT NULL AND s.person_id != 1 "
                "AND abs(julianday(coalesce(c.started_at, c.created_at)) - julianday(coalesce(me.started_at, me.created_at))) <= 7 "
                "GROUP BY s.person_id ORDER BY k DESC LIMIT 3", (cid,)):
            add(r["person_id"], f"Same week: {demo_names(r['t'])}")
    for r in sorted((x for x in rows if x["id"] != ME), key=lambda x: -x["n"])[:5]:
        add(r["id"], sub(r))
    return JSONResponse({"suggested": sug, "all": everyone})


# "N to name", the same everywhere (B10/B12, 2026-11-25): the Talks list counted speakers by a stored talk time of 20 s
# or more, the talk page counted every speaker who still has lines, so a talk could say "3 to name" in the list and
# "2 to name" on its page. Both now count unnamed speakers (not marked "Don't know") who still have lines.
N_UNNAMED_SQL = ("SELECT count(*) FROM speaker s WHERE s.conversation_id = c.id AND s.person_id IS NULL AND s.unknown = 0 "
                 "AND EXISTS (SELECT 1 FROM segment g WHERE g.speaker_id = s.id)")


SHORT_SPEAKER_SECONDS = 30   # less talk than this: probably a split-off piece of another speaker (F7, 2026-10-21)
SHORT_SPEAKER_SHARE = 0.15   # ...and under this share of the talk (P5-04)


def speakers_of(conn: sqlite3.Connection, conversation_id: int) -> list[dict]:
    """Speakers in order of first appearance, named by person or 'Speaker N'."""
    rows = conn.execute(
        "SELECT s.*, p.name AS person_name, (SELECT min(idx) FROM segment g WHERE g.speaker_id = s.id) AS first_idx "
        "FROM speaker s LEFT JOIN person p ON p.id = s.person_id WHERE s.conversation_id = ? "
        "ORDER BY first_idx IS NULL, first_idx", (conversation_id,)).fetchall()
    stats = talk.by_speaker(conn, conversation_id)          # from the lines, so re-assigned lines count (F10)
    secs = {r["id"]: stats[r["id"]]["seconds"] if stats else r["talk_seconds"] for r in rows if not stats or r["id"] in stats}
    total = sum(secs.values()) or 1
    nums = extract.speaker_numbers(conn, conversation_id)   # same "Speaker N" as the AI's summary uses
    # Colors come from each speaker's place among ALL speakers, so hiding an emptied one (merged into another, below)
    # doesn't shift everyone else's color. Speakers left with no lines are hidden (Undo brings them back).
    # Brian, 2026-11-21: colors by each speaker's id order (not order of first words), so a split that changes who talks
    # first no longer repaints everyone (the top chips and the lines disagreed until a reload).
    palette = list(PERSON_COLORS)
    rank = {sid: i for i, sid in enumerate(sorted(r["id"] for r in rows))}
    out = [{**dict(r), "color": OLD_PERSON_COLORS.get(r["color"], r["color"]) or palette[rank[r["id"]] % len(palette)],
            "name": r["person_name"] or f"Speaker {nums[r['id']]}", "seconds": secs.get(r["id"], 0),
            "share": secs.get(r["id"], 0) / total, "turns": stats.get(r["id"], {}).get("turns", 0)}
           for r in rows]
    out = [s for s in out if not stats or s["id"] in stats] or out
    # P5-04 (2026-11-26): "Merge?" only for a small piece: under 30 s AND under 15% of the talk, while someone else
    # talked more. A 45-second talk between two people no longer asks to merge both of them.
    top = max((s["seconds"] for s in out), default=0)
    for s in out:
        s["maybe_part"] = (len(out) > 1 and s["seconds"] < SHORT_SPEAKER_SECONDS and s["share"] < SHORT_SPEAKER_SHARE
                           and s["seconds"] < top)
    return out


def night_window_utc(now: datetime | None = None) -> tuple[str, str]:
    """Last night, 9 PM to 7 AM (local), as UTC ISO strings. Talks count for the night they FINISHED in, not when they
    were queued (2026-11-23: 19 memos queued at 12:04 AM and done by 5:13 AM showed as "nothing" with a 1-7 AM queue
    window)."""
    now = (now or datetime.now()).astimezone()
    day = now.date() if now.hour >= 1 else now.date() - timedelta(days=1)
    start = datetime.combine(day - timedelta(days=1), time(21)).astimezone()
    end = datetime.combine(day, time(7)).astimezone()
    return tuple(x.astimezone(timezone.utc).isoformat(timespec="seconds") for x in (start, end))


# a recording job that finished (done or failed) inside a night window; args: start, end
NIGHT_JOB = "j.kind = 'recording' AND j.status IN ('done', 'failed') AND j.updated_at >= ? AND j.updated_at < ?"


def overnight_card(conn: sqlite3.Connection, now: datetime | None = None) -> dict | None:
    """S1 (Brian picked A, 2026-11-22): what ran last night (1-7 AM local), shown on Today until he dismisses it."""
    now = (now or datetime.now()).astimezone()
    start = now.replace(hour=1, minute=0, second=0, microsecond=0)
    if now < start:
        return None
    s_utc, e_utc = night_window_utc(now)
    if setting(conn, "overnight_seen", "") == now.date().isoformat():
        return None
    r = conn.execute("SELECT count(*) AS n, sum(j.status = 'done' AND EXISTS (SELECT 1 FROM conversation c WHERE c.recording_id = j.recording_id "
                     "AND c.deleted_at IS NULL)) AS ok, sum(j.status = 'failed') AS bad, max(j.updated_at) AS last, "
                     "coalesce(sum(r.duration_s), 0) AS secs FROM job j LEFT JOIN recording r ON r.id = j.recording_id "
                     f"WHERE {NIGHT_JOB}", (s_utc, e_utc)).fetchone()   # ok = talks still in Talks, so it matches the list
    if not r["n"]:
        return None
    ok, bad = r["ok"] or 0, r["bad"] or 0
    return {"n": r["n"], "ok": ok, "bad": bad, "headline": overnight_headline(ok, bad), "hours": round(r["secs"] / 3600, 1),
            "last": local_datetime(r["last"]).split(", ")[-1] if r["last"] else ""}


def overnight_headline(ok: int, bad: int) -> str:
    """Second look (2026-12-16): "0 recordings transcribed" beside "1 failed" read as a contradiction. With some
    transcribed it says how many (the failed count follows on the card); with none, it leads with what failed."""
    if ok:
        return f"{ok} recording{'s' if ok != 1 else ''} transcribed"
    if bad:
        return f"{bad} recording{'s' if bad != 1 else ''} failed, none transcribed"
    return "no recordings transcribed"


def overnight_seen(conn: sqlite3.Connection) -> None:
    """The card leaves Today, and a copy goes to Notifications › Dismissed so it can be opened again later
    (Brian, 2026-11-22). App only, never Discord; once per morning."""
    card = overnight_card(conn)
    if card:   # only what was there: at 12:10 AM it is still yesterday's, and the morning's card has to come
        set_setting(conn, "overnight_seen", date.today().isoformat())
        nid = notify.enqueue(conn, "bot", f"Overnight: {card['headline']} ({card['hours']} h of audio)"
                             + (f", {card['bad']} failed" if card["bad"] and card["ok"] else ""),
                             f"/conversations?night={date.today().isoformat()}", discord=False)
        conn.execute("UPDATE notification SET dismissed_at = ? WHERE id = ?", (db.now(), nid))


def needs_you(conn: sqlite3.Connection, area: str) -> dict:
    """What Today's Needs you and Review › Open show (same rows, same count as the Today tab), plus what's snoozed
    (Today's Snoozed group, Review › Snoozed): snoozed review items and the snoozed M14 / older-recordings lines."""
    review, m14 = review_data(conn, area), machine.needs_attention(conn)
    snoozed = snoozed_rows(conn, area)
    if put_off(conn, "m14"):
        if m14:
            snoozed.append({"what": f"{machine_label('name')} health", "title": f"{machine_label('The')} needs attention", "until": setting(conn, "later:m14"),
                            "now": "/needs/m14/now"})
        m14 = []
    a, args = area_clause(area, "t.area")
    stale = conn.execute(f"SELECT count(*) FROM task t WHERE {cleanup.STALE} AND {LIVE_TASK}{a}", args).fetchone()[0]
    now, reminders = db.now(), []
    for t in conn.execute(   # task reminders: due ones under Needs you, later ones in Snoozed
            "SELECT t.*, p.name AS owner_name, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, (SELECT idx FROM segment g WHERE g.id = t.source_segment_id) "
            "AS line FROM task t JOIN person p ON p.id = t.owner_person_id LEFT JOIN conversation c ON c.id = t.conversation_id "
            f"WHERE t.status = 'open' AND t.remind_at IS NOT NULL AND {LIVE_TASK}{a} ORDER BY t.remind_at", args):
        if t["remind_at"] <= now:
            reminders.append(t)
        else:
            snoozed.append({"what": "Task reminder", "title": t["title"], "until": t["remind_at"], "now": f"/tasks/{t['id']}/remind/now"})
    return {**review, "m14": m14, "stale": stale, "reminders": reminders, "snoozed": sorted(snoozed, key=lambda x: x["until"])}


def tour_conversation(conn: sqlite3.Connection) -> int | None:
    """The talk the tour's two talk steps open: the DEMO one if loaded, else the newest FINISHED talk, preferring one with
    AI notes and speakers. T3 (Brian, 2026-12-08): it took the newest talk even while it was still processing, so
    "what matters first" and "Speakers" pointed at a half-loaded page. None (no finished talk yet) = the tour skips
    those two steps."""
    row = conn.execute(f"SELECT c.id FROM conversation c WHERE c.deleted_at IS NULL AND {FINISHED} ORDER BY "
                       "c.title LIKE 'DEMO:%' DESC, c.status != 'transcribed' DESC, "
                       "EXISTS (SELECT 1 FROM speaker s WHERE s.conversation_id = c.id) DESC, "
                       "coalesce(c.started_at, c.created_at) DESC LIMIT 1").fetchone()
    return row[0] if row else None


# ---------- Conversations ----------

def like_q(raw: str | None) -> str:
    """A list's search box (N9, Brian picked ⭐ 2026-11-25): the words as a LIKE pattern, % and _ taken literally."""
    q = (raw or "").strip()[:100]
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" if q else ""
# Finished talks: 'extracted' (AI notes; 'done' in older and demo talks: H5, it only looked for 'done', which the pipeline
# never writes, so talks with AI notes were never "Not sorted" nor marked opened) or 'transcribed' once its processing is over (Transcript only stays 'transcribed' for
# good; it only checked 'done', so transcript-only talks were never "Not sorted", never on Today's recent list and showed
# under every area filter). 'transcribed' while the AI step still runs is not finished yet.
# P3-01 (2026-11-26): a talk merged from parts where one had no audio has no recording at all (recording_id NULL), so it
# never counted as finished (every area filter, never "Not sorted"). No recording = nothing left to process = finished.
FINISHED = ("(c.status IN ('extracted', 'done') OR (c.status = 'transcribed' AND (c.recording_id IS NULL OR EXISTS (SELECT 1 FROM recording fr "
            "WHERE fr.id = c.recording_id AND fr.status = 'done'))))")


def _unskip_rows(conn: sqlite3.Connection, rids: list[int]) -> list[tuple[str, int]]:
    """What restoring skipped recordings changes (for Undo): each recording and its newest Inbox ask."""
    rows = []
    for rid in rids:
        if conn.execute("SELECT 1 FROM recording WHERE id = ? AND status = 'declined' AND audio_deleted_at IS NULL",
                        (rid,)).fetchone():
            rows.append(("recording", rid))
            item = conn.execute("SELECT id FROM review_item WHERE kind = 'approval' AND ref_id = ? ORDER BY id DESC LIMIT 1",
                                (rid,)).fetchone()
            if item:
                rows.append(("review_item", item[0]))
    return rows


def _unskip(conn: sqlite3.Connection, rid: int) -> None:
    if conn.execute("UPDATE recording SET status = 'awaiting_approval' WHERE id = ? AND status = 'declined' "
                    "AND audio_deleted_at IS NULL", (rid,)).rowcount:
        ingest.reopen_approval(conn, rid)


# ---------- Confirm before spending (two steps on the server: the first tap only shows the cost) ----------

MODEL_LABELS = (("claude-sonnet", "Claude Sonnet"), ("claude-haiku", "Claude Haiku"), ("claude-opus", "Claude Opus"),
                ("gemini", "Gemini"), ("gpt", "OpenAI"))
TOKENS_PER_AUDIO_MINUTE = 175   # ~130 spoken words a minute; plus ~2k tokens of instructions


def model_label(model: str | None) -> str:
    m = (model or "").lower()
    return next((label for key, label in MODEL_LABELS if m.startswith(key)), model or "")


def ai_label(processed_by: str | None) -> str:
    """'brian:claude-sonnet-4-5' (account:model, how the pipeline records it) -> 'Claude Sonnet'."""
    return model_label((processed_by or "").rsplit(":", 1)[-1])


def recorder_title(name: str | None) -> str:
    """Recorder file names use '_' for the time ("Oct 19 at 16_40"); show it as a time ("Oct 19 at 16:40")."""
    name = re.sub(r"\s_\s", " - ", name or "")          # Recorder saves "A - B" as "A _ B" in file names
    when = voicememo.name_date(name)
    if when:   # Apple Voice Memos names files by date: "20261113 201200" -> "Nov 13 at 20:12"
        name = voicememo.NAME_DATE.sub(f"{when:%b} {when.day} at {when:%H:%M}", name)
    return re.sub(r"\b(\d{1,2})_(\d{2})\b", r"\1:\2", name)


# F87 (500 pass): Costs and the Data Ledger showed the code's own words: task "extract", status "ok", "$0.0000", and
# token counts without commas ("24879 / 2306") beside the By talk list's "24,879 / 2,306".
LEDGER_TASKS = {"extract": "AI notes", "ping": "Key test", "console_match": "Matched to the Anthropic console"}
LEDGER_STATUS = {"ok": "Sent", "blocked": "Blocked, not sent", "failed": "Failed", "adjustment": "Matched"}


def usd(v, places: int = 2) -> str:
    """$0.0291 at 4 places; nothing spent is "$0", not "$0.0000"."""
    return f"${v:.{places}f}" if v else "$0"


templates.env.filters["model_label"] = model_label
templates.env.filters["ai_label"] = ai_label
templates.env.filters["ledger_task"] = lambda t: LEDGER_TASKS.get(t, (t or "").replace("_", " ").capitalize())
templates.env.filters["ledger_status"] = lambda s: LEDGER_STATUS.get(s, (s or "").capitalize())
templates.env.filters["usd"] = usd
templates.env.filters["or_list"] = lambda xs: " or ".join([", ".join(xs[:-1]), xs[-1]] if len(xs) > 2 else xs)   # F90: "A, B or C"
templates.env.filters["recorder_title"] = recorder_title
templates.env.globals["speaking_levels"] = talk.levels
templates.env.filters["area_label"] = lambda a: {"work": "Work", "personal": "Home", "school": "School", "other": "Other"}.get(a, a or "")   # Q2: "Home" everywhere
templates.env.globals["chart_keys"] = {c[0] for c in machine.CHARTS}   # M14 tiles that open their history chart


def fragment_request(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def confirm_page(request: Request, conn: sqlite3.Connection, nav: str, *, heading: str, cost: float, model: str | None,
                 tokens: int | None, detail: str, action: str, cancel: str, fields: dict | None = None,
                 blocked: str | None = None, type_pick: str | None = None) -> HTMLResponse:
    frag = fragment_request(request)
    return render(request, "confirm.html", nav, conn, layout="_bare.html" if frag else "base.html", fragment=frag,
                  heading=heading, cost=cost or 0.0, model=model_label(model), tokens=f"{round(tokens):,}" if tokens else None,
                  detail=detail, action=action, cancel=cancel, fields=fields or {}, blocked=blocked,
                  type_pick=type_pick)


def confirmed(confirm: str) -> bool:
    return confirm == "1"


def _talk_ids(ids: str) -> list[int]:
    return _id_list(ids)[:200]


def typed_new(conn: sqlite3.Connection, new_name: str) -> bool:
    """Will this typed name make a new person? Then Undo takes the person away again (2027-01-01: a wrong name stayed)."""
    return bool(new_name.strip()) and people_svc.find(conn, new_name.strip()) is None


def person_from_form(conn: sqlite3.Connection, person_id: int | None, new_name: str) -> int:
    """A "Change person" / "Who is this?" form: a typed name wins (matched to an existing person, else created)."""
    if new_name.strip():
        return people_svc.find_or_create(conn, new_name)
    if not person_id or not conn.execute("SELECT 1 FROM person WHERE id = ?", (person_id,)).fetchone():
        raise HTTPException(400, "Pick a person or type a name")
    return person_id


# The same 8 colors the talk-time bar uses automatically (app.css .talk), so a picked color never clashes.
# V5-5 (2026-12-08): orange, green, teal and gold are one shade darker, so white names on them read (4.5:1).
PERSON_COLORS = {"#2563eb": "Blue", "#c2410c": "Orange", "#15803d": "Green", "#9333ea": "Purple", "#db2777": "Pink",
                 "#0e7490": "Teal", "#a16207": "Gold", "#dc2626": "Red"}
# A color saved before V5 shows as its darker twin (the saved value itself is left alone).
OLD_PERSON_COLORS = {"#ea580c": "#c2410c", "#16a34a": "#15803d", "#0891b2": "#0e7490", "#ca8a04": "#a16207"}


# ---------- Review ----------

def recorded_at(title: str | None, received_at: str | None) -> datetime:
    """When a recording was made, for sorting (Brian, 2026-11-20: the waiting list looked random because files
    synced together share one received time). The date in its name, read the way the pipeline reads it (H4: one set of
    rules for years, weekdays, AM/PM and phones in a zone ahead); anything else falls back to when it arrived."""
    try:
        got = datetime.fromisoformat(received_at) if received_at else datetime.now(timezone.utc)
    except ValueError:
        got = datetime.now(timezone.utc)
    if got.tzinfo is None:
        got = got.replace(tzinfo=timezone.utc)
    if not received_at:   # no arrival time to compare with: a name with its full date still says when
        return voicememo.name_date(title) or got
    named = recorder_names.parse_recorder_datetime(title or "", got.timestamp())
    return named.astimezone() if named else got


def review_data(conn: sqlite3.Connection, area: str = "all", snoozed: bool = False) -> dict:
    """Open review items grouped by kind, ready to act on: the awake ones (Needs you), or the snoozed ones."""
    scope, args = review_scope(area)
    items = conn.execute(
        f"SELECT r.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM {REVIEW_FROM} WHERE r.status = 'open' AND {scope} "
        f"AND {'NOT ' if snoozed else ''}{AWAKE} ORDER BY r.created_at", [*args, db.now()]).fetchall()
    speakers, inbox, approvals, glossary, recordings = [], [], [], [], []
    rt = None   # F79: the M14's step times, read once for every card (they were read again for each recording)
    for r in items:
        payload = json.loads(r["payload"] or "{}")
        if r["kind"] == "speaker":
            s = conn.execute("SELECT * FROM speaker WHERE id = ?", (r["ref_id"],)).fetchone()
            if s:
                speakers.append({"r": r, "s": s, "payload": payload})
        elif r["kind"] == "inbox":
            t = conn.execute("SELECT t.*, (SELECT idx FROM segment g WHERE g.id = t.source_segment_id) AS line FROM task t "
                             "WHERE t.id = ?", (r["ref_id"],)).fetchone()
            inbox.append({"r": r, "t": t, "payload": payload})
        elif r["kind"] == "approval" and payload.get("recording_id"):
            dur = conn.execute("SELECT duration_s, title, received_at FROM recording WHERE id = ?",
                               (payload["recording_id"],)).fetchone()
            d = dur[0] if dur and dur[0] else (payload.get("minutes") or 0) * 60
            rt = rt or progress.rates(conn)
            recordings.append({"r": r, "payload": payload,
                               "when": recorded_at(payload.get("title") or (dur["title"] if dur else None),
                                                   dur["received_at"] if dur else None),
                               "est": {**progress.choices(conn, [d], rt)[0],
                                                                   "cost": payload.get("ai_cost") or ai_cost(d)},
                               "type_guess": "learning" if LEARNING_WORDS.search(payload.get("title") or "") else ""})
        elif r["kind"] == "approval":
            est = payload.get("estimate") or {}
            approvals.append({"r": r, "payload": payload, "cost": est.get("cost_usd", estimate(conn, r["conversation_id"]))})
        else:
            g = conn.execute("SELECT * FROM glossary_term WHERE id = ?", (r["ref_id"],)).fetchone()
            glossary.append({"r": r, "g": g, "payload": payload, "variants": json.loads(g["variants"] or "[]") if g else []})
    recordings.sort(key=lambda x: x["when"], reverse=True)   # newest recording first
    older = [] if snoozed else sorted(
        (dict(r) for r in conn.execute("SELECT id, title, duration_s, received_at FROM recording WHERE status = 'backlog' "
                                       "ORDER BY received_at DESC, id DESC")),
        key=lambda r: recorded_at(r["title"], r["received_at"]), reverse=True)
    if recordings or older:
        rt = rt or progress.rates(conn)
    for r, e in zip(older, progress.choices(conn, [r["duration_s"] for r in older], rt) if older else []):
        r["est"] = {**e, "cost": ai_cost(r["duration_s"])}
    return {"speakers": speakers, "inbox": inbox, "approvals": approvals, "glossary": glossary, "recordings": recordings,
            "older": older, "recordings_total": totals(recordings), "older_total": totals(older),
            "m14_wait": progress.queue_wait_s(conn, r=rt) if recordings or older else 0}


def review_label(conn: sqlite3.Connection, r: sqlite3.Row) -> tuple[str, str]:
    """(what it is, which one) for a review item in the Snoozed group and the Review log."""
    payload = json.loads(r["payload"] or "{}")
    if r["kind"] == "speaker":
        return "Speaker to name", r["conv_title"] or "Conversation"
    if r["kind"] == "inbox":
        t = conn.execute("SELECT title FROM task WHERE id = ?", (r["ref_id"],)).fetchone()
        return "Unsure task", t[0] if t else payload.get("title") or "Task"
    if r["kind"] == "approval" and payload.get("recording_id"):
        return "Recording waiting for your OK", recorder_title(payload.get("title")) or "Recording"
    if r["kind"] == "approval":
        return "Cloud approval", r["conv_title"] or payload.get("task") or "AI run"
    g = conn.execute("SELECT term FROM glossary_term WHERE id = ?", (r["ref_id"],)).fetchone()
    return "Glossary suggestion", g[0] if g else payload.get("term") or "Term"


def snoozed_rows(conn: sqlite3.Connection, area: str) -> list[dict]:
    """Snoozed review items for Today's Snoozed group: still in view, with when each comes back."""
    scope, args = review_scope(area)
    rows = conn.execute(f"SELECT r.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM {REVIEW_FROM} WHERE r.status = 'open' AND NOT {AWAKE} "
                        f"AND {scope} ORDER BY r.snoozed_until", [db.now(), *args]).fetchall()
    return [{"what": what, "title": title, "until": r["snoozed_until"], "now": f"/review/{r['id']}/now"}
            for r in rows for what, title in [review_label(conn, r)]]


def ai_cost(duration_s: float | None) -> float:
    """The AI summary's estimated cost for a recording this long (the same rate the ask-first request uses)."""
    return round((duration_s or 0) / 60 * ingest.AI_USD_PER_AUDIO_MINUTE, 3)


def totals(rows: list[dict]) -> dict | None:
    """All of these together ("All 14: ~4 h 10 min · ~$0.80"), when there's more than one."""
    if len(rows) < 2:
        return None
    return {k: sum(r["est"][k] for r in rows) for k in ("ai_s", "local_s", "cost")}


def estimate(conn: sqlite3.Connection, conversation_id: int | None) -> float | None:
    """Cost preview before a cloud run."""
    if conversation_id is None:
        return None
    return extract.estimate_cost(conn, conversation_id)["cost_usd_est"]


# A Recorder title with one of these words starts the approve step's type picker on Learning (Brian can change it).
LEARNING_WORDS = re.compile(r"\b(class|lecture|sermon|podcast|talk|training|course|seminar|webinar|lesson|learning)\b", re.I)
