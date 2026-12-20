"""Offline copy (Brian, 2026-12-20: "offline versions"; his answers: the last 30 days of talks + open tasks readable on
the phone with no internet, ticking tasks works and is sent when back online).

How it stays fast: the app's own service worker (/sw.js) still has NO fetch handler (2026-11-22: a fetch handler made
Android wake the worker before every page change, once for 172 s). The offline part has its own worker whose scope is
only /offline/, so it never wakes for normal pages. It answers just three things: the offline page, its files, and the
app's start address (/offline/start), which goes straight on to the real Today page whenever the M14 answers.

  GET /offline/pack.json  the saved copy: talks from the last 30 days (summary, tasks, decisions, transcript) + open tasks.
                          The page stores it on the phone (Cache Storage) at most every 10 minutes while online.
  GET /offline/           the offline page: reads that copy, no server needed (offline-view.js).
  GET /offline/start      the installed app's start address: online = Today; offline = the offline page (by the worker).
  GET /offline/sw.js      the offline worker (scope /offline/).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from scribe_bot.core import settings as settings_svc
from scribe_bot.web.app import WEB, public_demo
from scribe_bot.web.routes._shared import Conn, ME, router

OFFLINE_STATIC = WEB / "static"

OFFLINE_DAYS = 30
OFFLINE_MAX_TALKS = 60          # a cap so the copy stays small on the phone (a 45-min talk is about 40 KB of text)
OFFLINE_NO_STORE = {"Cache-Control": "no-store"}


def offline_copy(conn: sqlite3.Connection, now: datetime | None = None, demo: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=OFFLINE_DAYS)).isoformat()
    names = {r[0]: r[1] for r in conn.execute("SELECT id, name FROM person")}
    where = "deleted_at IS NULL" + ("" if demo else " AND coalesce(started_at, created_at) >= ?")
    rows = conn.execute(f"SELECT * FROM conversation WHERE {where} ORDER BY coalesce(started_at, created_at) DESC LIMIT ?",
                        (() if demo else (since,)) + (OFFLINE_MAX_TALKS,)).fetchall()
    talks = []
    for c in rows:
        cid = c["id"]
        spk = {}
        speakers = conn.execute("SELECT id, person_id FROM speaker WHERE conversation_id = ? ORDER BY cluster", (cid,)).fetchall()
        for i, s in enumerate(speakers, 1):
            spk[s["id"]] = names.get(s["person_id"]) or f"Speaker {i}"
        lines = [
            [round(x["start_s"] or 0), spk.get(x["speaker_id"], "Unknown"), x["text"]]
            for x in conn.execute("SELECT start_s, speaker_id, text FROM segment WHERE conversation_id = ? ORDER BY idx", (cid,))]
        try:
            take = json.loads(c["takeaways"] or "[]")
        except ValueError:
            take = []
        talks.append({
            "id": cid, "title": c["title"], "when": c["started_at"] or c["created_at"], "min": round((c["duration_s"] or 0) / 60),
            "area": c["area"], "summary": c["summary"] or "", "takeaways": take if isinstance(take, list) else [],
            "tasks": [_offline_task(t, names) for t in conn.execute(
                "SELECT * FROM task WHERE conversation_id = ? AND archived_at IS NULL ORDER BY status, due IS NULL, due, id", (cid,))],
            "decisions": [d[0] for d in conn.execute("SELECT text FROM decision WHERE conversation_id = ? ORDER BY id", (cid,))],
            "lines": lines,
        })
    titles = {t["id"]: t["title"] for t in talks}
    open_tasks = []
    for t in conn.execute("SELECT t.*, c.title AS ctitle FROM task t LEFT JOIN conversation c ON c.id = t.conversation_id "
                          "WHERE t.status = 'open' AND t.archived_at IS NULL AND coalesce(t.inbox, 0) = 0 "
                          "AND (c.id IS NULL OR c.deleted_at IS NULL) ORDER BY t.due IS NULL, t.due, t.id LIMIT 300"):
        d = _offline_task(t, names)
        d["talk"] = t["ctitle"] or ""
        d["cid"] = t["conversation_id"] if t["conversation_id"] in titles else None
        open_tasks.append(d)
    return {"saved_at": now.isoformat(), "days": OFFLINE_DAYS, "talks": talks, "tasks": open_tasks}


def _offline_task(t, names) -> dict:
    who = "Me" if t["owner_person_id"] == ME else names.get(t["owner_person_id"], "Someone")
    return {"id": t["id"], "title": t["title"], "who": who, "mine": t["owner_person_id"] == ME, "due": t["due"],
            "done": t["status"] == "done"}


@router.get("/offline/pack.json")
def offline_pack(request: Request, conn: sqlite3.Connection = Conn):
    demo = public_demo()
    body = json.dumps(offline_copy(conn, demo=demo), ensure_ascii=False, separators=(",", ":"))
    if demo:   # the public demo shows names without their "DEMO: " / " (demo)" marks, like every other page
        body = settings_svc.demo_display(body, True)
    return Response(body, media_type="application/json", headers=OFFLINE_NO_STORE)


@router.get("/offline/")
def offline_page():
    return FileResponse(OFFLINE_STATIC / "offline.html", media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/offline/start")
def offline_start():
    """Online, the installed app opens Today as before. (Offline, the worker answers this address instead.)"""
    return RedirectResponse("/", status_code=302, headers=OFFLINE_NO_STORE)


@router.get("/offline/sw.js")
def offline_worker():
    return FileResponse(OFFLINE_STATIC / "offline-sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})
