"""Offline copy (Brian, 2026-12-20: "offline versions"; his answers: the last 30 days of talks + open tasks readable on
the phone with no internet, ticking tasks works and is sent when back online).

Two workers. The app's own (/sw.js) looks only at pages being opened: it sends him to the saved copy when the M14 can't be
reached or is slow (2026-12-26), and is kept awake while he uses the app, because Android can be slow to wake one
(2026-11-22, once 172 s). The offline part has its own worker whose scope is only /offline/. It answers just three things: the offline page, its files, and the
app's start address (/offline/start), which goes straight on to the real Today page whenever the M14 answers.

  GET /offline/pack.json  the saved copy: every talk (summary, tasks, decisions), the people and the open tasks, without
                          the transcripts. The page stores it on the phone (Cache Storage) at most every 10 minutes while
                          online, and gets an empty "nothing changed" (204) when it already has the newest one.
  GET /offline/lines.json the transcripts of the talks asked for (?ids=1,2,3). Each talk in the copy carries a short code
                          of its transcript ("lv"), so the phone only asks for the ones it doesn't have yet (2026-12-22:
                          only the last 30 days were kept, 5 of 64 talks; all of them in one file would be sent every time).
  GET /offline/           the offline page: reads that copy, no server needed (offline-view.js).
  GET /offline/start      the installed app's start address: online = Today; offline = the offline page (by the worker).
  GET /offline/sw.js      the offline worker (scope /offline/). It carries the page code's fingerprint, so every deploy
                          gives the phone a new worker and with it the new offline page.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse, Response

from scribe_bot.core import settings as settings_svc
from scribe_bot.web.app import WEB, iso_day, public_demo, short_due, templates
from scribe_bot.web.routes._shared import DUE_ORDER, LIVE_TASK, Conn, ME, live, router

OFFLINE_STATIC = WEB / "static"

OFFLINE_FORMAT = 2              # raise it (and READS in offline-view.js) when the copy changes so that the older page can't read it
OFFLINE_MAX_TALKS = 500         # a cap so the copy stays small on the phone (without transcripts a talk is about 1 KB)
OFFLINE_MAX_TEXT = 6_000_000    # transcripts, newest talks first, until about this many characters (a 45-min talk: 40,000)
OFFLINE_LINES_AT_ONCE = 10
OFFLINE_NO_STORE = {"Cache-Control": "no-store"}


def _offline_lines(conn: sqlite3.Connection, cid: int) -> dict:
    """One talk's transcript: who speaks (a number per voice) and what. The names are in the copy, so naming a voice
    later doesn't mean sending the transcript again."""
    order = {r[0]: i for i, r in enumerate(conn.execute("SELECT id FROM speaker WHERE conversation_id = ? ORDER BY cluster", (cid,)))}
    lines = [[round(x["start_s"] or 0), order.get(x["speaker_id"], -1), x["text"]]
             for x in conn.execute("SELECT start_s, speaker_id, text FROM segment WHERE conversation_id = ? ORDER BY idx", (cid,))]
    code = hashlib.sha1(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()[:10] if lines else ""
    return {"lv": code, "lines": lines}


def offline_copy(conn: sqlite3.Connection) -> dict:
    who = templates.env.filters["who"]   # "Speaker 2 from <talk>…" -> "Speaker 2", like the task lists
    full, areas = {}, {}
    for p in conn.execute("SELECT id, name, area FROM person"):
        full[p["id"]], areas[p["id"]] = p["name"], p["area"]
    names = {pid: who(name) for pid, name in full.items()}
    rows = conn.execute("SELECT * FROM conversation WHERE deleted_at IS NULL ORDER BY coalesce(started_at, created_at) DESC LIMIT ?",
                        (OFFLINE_MAX_TALKS,)).fetchall()
    talks, room, seen = [], OFFLINE_MAX_TEXT, set()
    for c in rows:
        cid = c["id"]
        voices = [(names.get(s["person_id"]) or f"Speaker {i}", s["person_id"]) for i, s in enumerate(conn.execute(
            "SELECT person_id FROM speaker WHERE conversation_id = ? ORDER BY cluster", (cid,)), 1)]
        seen.update(pid for _, pid in voices if pid)
        said = _offline_lines(conn, cid) if room > 0 else {"lv": "", "lines": []}
        room -= sum(len(x[2] or "") for x in said["lines"])
        try:
            take = json.loads(c["takeaways"] or "[]")
        except ValueError:
            take = []
        talks.append({
            "id": cid, "title": c["title"], "when": c["started_at"] or c["created_at"], "min": round((c["duration_s"] or 0) / 60),
            "area": c["area"], "summary": c["summary"] or "", "takeaways": take if isinstance(take, list) else [],
            "tasks": [_offline_task(t, names) for t in conn.execute(
                "SELECT * FROM task WHERE conversation_id = ? AND archived_at IS NULL AND status != 'dropped' AND coalesce(inbox, 0) = 0 "
                "ORDER BY status = 'done', due IS NULL, due, id", (cid,))],
            "decisions": [d[0] for d in conn.execute(
                "SELECT text FROM decision WHERE conversation_id = ? AND coalesce(rated, '') != 'wrong' ORDER BY id", (cid,))],
            "voices": voices, "lv": said["lv"],
        })
    titles = {t["id"]: t["title"] for t in talks}
    open_tasks = []
    for t in conn.execute("SELECT t.*, c.title AS ctitle FROM task t LEFT JOIN conversation c ON c.id = t.conversation_id "
                          "WHERE t.status = 'open' AND t.archived_at IS NULL AND coalesce(t.inbox, 0) = 0 "
                          f"AND {LIVE_TASK} ORDER BY " + DUE_ORDER + ", t.id LIMIT 500"):
        d = _offline_task(t, names)
        d["talk"] = t["ctitle"] or ""
        d["cid"] = t["conversation_id"] if t["conversation_id"] in titles else None
        open_tasks.append(d)
        seen.add(t["owner_person_id"])
    known: dict[int, list[str]] = {}
    for f in conn.execute("SELECT f.person_id, f.value FROM person_fact f WHERE f.person_id IS NOT NULL AND coalesce(f.confirmed, 1) != 0 "
                          f"AND {live('f')} ORDER BY coalesce(f.date, f.created_at) DESC"):
        known.setdefault(f[0], []).append(f[1])
    people = [{"id": pid, "name": name, "area": areas[pid], "facts": known.get(pid, [])} for pid, name in names.items()   # not the unnamed voices
              if pid != ME and name == full[pid] and (pid in seen or pid in known)]
    people.sort(key=lambda p: p["name"].lower())
    return {"v": OFFLINE_FORMAT, "saved_at": datetime.now(timezone.utc).isoformat(), "talks": talks, "tasks": open_tasks, "people": people}


def _offline_task(t, names) -> dict:
    who = "Me" if t["owner_person_id"] == ME else names.get(t["owner_person_id"], "Someone")
    due = t["due"] or None
    in_words = due and not iso_day(due)   # "before November 15th": the app's own short form of it
    return {"id": t["id"], "title": t["title"], "who": who, "mine": t["owner_person_id"] == ME, "pid": t["owner_person_id"], "area": t["area"], "due": due,
            "due_text": (short_due(due) or None) if in_words else None,
            "done": t["status"] == "done", "closed_as": t["closed_as"]}


def _offline_json(request: Request, data: dict, tag: str) -> Response:
    demo = public_demo()
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if demo:   # the public demo shows names without their "DEMO: " / " (demo)" marks, like every other page
        body = settings_svc.demo_display(body, True)
    return Response(body, media_type="application/json", headers={**OFFLINE_NO_STORE, "X-Copy": tag})


@router.get("/offline/pack.json")
def offline_pack(request: Request, have: str = "", conn: sqlite3.Connection = Conn):
    """have: the code (X-Copy) of the copy the phone already holds. The same one = 204, with nothing to download."""
    data = offline_copy(conn)
    tag = hashlib.sha1(json.dumps({**data, "saved_at": ""}, ensure_ascii=False).encode()).hexdigest()[:16]
    if have == tag:
        return Response(status_code=204, headers={**OFFLINE_NO_STORE, "X-Copy": tag})
    return _offline_json(request, data, tag)


@router.get("/offline/lines.json")
def offline_lines(request: Request, ids: str = "", conn: sqlite3.Connection = Conn):
    """The transcripts of up to 10 talks, by talk number. A talk that is gone or in Trash is left out."""
    wanted = [int(i) for i in ids.split(",") if i.strip().isdecimal()][:OFFLINE_LINES_AT_ONCE]
    there = [i for i in wanted if conn.execute("SELECT 1 FROM conversation WHERE id = ? AND deleted_at IS NULL", (i,)).fetchone()]
    return _offline_json(request, {str(i): _offline_lines(conn, i) for i in there}, "")


@router.get("/offline/")
def offline_page():
    return FileResponse(OFFLINE_STATIC / "offline.html", media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/offline/start")
def offline_start():
    """Online, the installed app opens Today as before. (Offline, the worker answers this address instead.)"""
    return RedirectResponse("/", status_code=302, headers=OFFLINE_NO_STORE)


@router.get("/offline/sw.js")
def offline_worker():
    js = (OFFLINE_STATIC / "offline-sw.js").read_text().replace("__ASSET_V__", templates.env.globals["asset_v"])
    return Response(js, media_type="text/javascript", headers={"Cache-Control": "no-cache"})
