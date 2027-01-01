"""Pages and actions: today (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)


# ---------- Today ----------

def nudge(t) -> str:
    """A ready-to-paste reminder for a late promise: a plain local template (no AI). Brian copies it; nothing is sent."""
    first = first_name(t["owner_name"]) if t["owner_name"] else "there"
    try:
        when = "by " + date.fromisoformat(str(t["due"])[:10]).strftime("%A, %B %-d")
    except ValueError:
        when = str(t["due"])
    return f"Hi {first}, quick check-in on “{t['title'].strip().rstrip('.')}”. We'd said {when}. Any update? Thanks!"


def week(request: Request, conn: sqlite3.Connection) -> dict:
    """Today's "Your week" card (last 7 days): conversations, your tasks done, your speaking. Each tile opens its page."""
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    a, args = area_clause(area_of(request), "c.area")
    ta, targs = area_clause(area_of(request), "t.area")
    first = (zone.today() - timedelta(days=7)).isoformat()
    from_day, at = day_clauses(first, None)[0]   # the same whole days as the list the tile opens
    return {"since": first, "speaking": talk.speaking_trend(conn, 7),
            "conversations": conn.execute("SELECT count(*) FROM conversation c WHERE c.deleted_at IS NULL "
                                          f"AND {from_day}{a}", [at, *args]).fetchone()[0],
            "done": conn.execute(f"SELECT count(*) FROM task t WHERE t.status = 'done' AND t.closed_as IS NULL AND t.owner_person_id = {ME} "
                                 f"AND t.updated_at >= ? AND {LIVE_TASK}{ta}", [since, *targs]).fetchone()[0]}


_iso_day = iso_day   # only a real date can sit on the timeline; a due the AI wrote in words ("before Nov 15") stays in All tasks


def _when_label(day: str, today: date) -> str:
    """Thu for the next 6 days, else Dec 20 (or Dec 20, 2027 in another year)."""
    d = date.fromisoformat(day)
    if d == today:
        return "Today"
    if (d - today).days <= 6:
        return f"{d:%a}"
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != today.year else "")


def your_day(conn: sqlite3.Connection, area: str, overdue_theirs: list[dict], now: datetime | None = None) -> dict:
    """L7 (Brian picked C2a, 2026-12-08): the day in time order. What's late first (your oldest overdue task, the oldest
    late promise to you), then what you recorded today by time, then a Now line, then what's due today and the next 2."""
    now = zone.local(now)
    today = now.date()
    iso = today.isoformat()
    a, args = area_clause(area, "t.area")
    mine = conn.execute(
        "SELECT t.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, "
        "(SELECT idx FROM segment g WHERE g.id = t.source_segment_id) AS line "
        "FROM task t LEFT JOIN conversation c ON c.id = t.conversation_id "
        f"WHERE t.status = 'open' AND t.inbox = 0 AND t.owner_person_id = {ME}{a} "
        f"AND {LIVE_TASK} ORDER BY {DUE_ORDER}, t.id LIMIT 200", args).fetchall()
    dated = [(d, t) for t in mine if (d := _iso_day(t["due"]))]
    overdue = [t for d, t in dated if d < iso]
    later = [(_when_label(d, today), t) for d, t in dated if d == iso]
    later += [(_when_label(d, today), t) for d, t in dated if d > iso][:2]
    # Like the classic Today's "Next up": with fewer than 3 tasks on the timeline, your next tasks without a date (or
    # with a due in words) fill it to 3. Without this a day of undated tasks showed none, and the "due" chip jumped to
    # an empty spot (found live 2026-12-08).
    room = 3 - (1 if overdue else 0) - len(later)
    if room > 0:
        later += [("Next", t) for t in mine if not _iso_day(t["due"])][:room]
    theirs = [{**t, "who": first_name(t["owner_name"]) if t["owner_name"] else "Someone",
               "since": _iso_day(t["due"])} for t in overdue_theirs if _iso_day(t["due"])]
    recs = []
    since = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(timespec="seconds")
    for r in conn.execute(
            "SELECT r.id, r.title, r.received_at, r.duration_s, r.status, pk.text AS peek, c.id AS cid, c.area AS carea, "
            "coalesce(nullif(c.short_title, ''), c.title) AS ctitle FROM recording r "
            "LEFT JOIN recording_peek pk ON pk.recording_id = r.id "
            "LEFT JOIN conversation c ON c.recording_id = r.id AND c.deleted_at IS NULL "
            "WHERE r.received_at >= ? AND r.status NOT IN ('declined', 'merged')", (since,)):
        when = recorded_at(r["title"], r["received_at"]).astimezone(now.tzinfo)
        if when.date() != today or (r["status"] == "done" and not r["cid"]):   # not today, or its talk is in Trash
            continue
        if area != "all" and r["carea"] and r["carea"] != area:
            continue
        if r["cid"]:
            state, href = "ready", f"/conversations/{r['cid']}"
        elif r["status"] in ("queued", "processing"):
            state, href = "processing", "/processing"
        else:
            state, href = "waiting", "/inbox"
        title = r["ctitle"] or progress._quick((r["peek"] or "").strip()) or recorder_title(r["title"]) or "Recording"
        recs.append({"when": when, "time": f"{when:%-I:%M %p}", "title": title, "state": state, "href": href,
                     "minutes": round((r["duration_s"] or 0) / 60)})
    recs.sort(key=lambda x: x["when"])
    return {"overdue": overdue, "theirs": theirs, "recs": recs, "later": later,
            "any": bool(overdue or theirs or recs or later)}


@router.get("/speaking", response_class=HTMLResponse)
def speaking_page(request: Request, conn: sqlite3.Connection = Conn):
    """Your speaking: pace, longest stretch, questions and fillers over the last 7 and 30 days (no AI)."""
    return render(request, "speaking.html", "more", conn, speaking=talk.speaking_trends(conn, (7, 30)))


@router.post("/overnight/dismiss")
def overnight_dismiss(request: Request, conn: sqlite3.Connection = Conn):
    overnight_seen(conn)
    return back(request, "/")


@router.get("/", response_class=HTMLResponse)
def today_page(request: Request, conn: sqlite3.Connection = Conn):
    area = area_of(request)
    a, args = area_clause(area, "t.area")
    today = zone.today().isoformat()
    due = conn.execute(
        "SELECT t.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, "
        "(SELECT idx FROM segment g WHERE g.id = t.source_segment_id) AS line "   # F96: its link jumped to "#L" (no line)
        "FROM task t LEFT JOIN conversation c ON c.id = t.conversation_id "
        f"WHERE t.status = 'open' AND t.inbox = 0 AND t.owner_person_id = 1{a} "
        f"AND {LIVE_TASK} ORDER BY {DUE_ORDER}, t.id LIMIT 50", args).fetchall()
    late = [t for t in due if (d := iso_day(t["due"])) and d <= today]
    due = late + [t for t in due if t not in late][:max(0, 3 - len(late))]   # Next up: everything due, topped up to 3
    overdue_theirs = conn.execute(   # promises to Brian that are now late: worth a nudge (drafted by Brian, never sent for him)
        "SELECT t.*, p.name AS owner_name, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, (SELECT idx FROM segment g WHERE g.id = t.source_segment_id) "
        "AS line FROM task t JOIN person p ON p.id = t.owner_person_id LEFT JOIN conversation c ON c.id = t.conversation_id "
        f"WHERE t.status = 'open' AND t.inbox = 0 AND t.owner_person_id != 1 AND t.due LIKE '____-__-__%' AND t.due < ?{a} "
        f"AND {LIVE_TASK} ORDER BY t.due", [today, *args]).fetchall()
    overdue_theirs = [{**dict(t), "nudge": nudge(t)} for t in overdue_theirs]
    cap = float(setting(conn, "global_cap_usd", str(DEFAULT_CAP_USD)))
    month = spend(conn, month_start())
    needs = needs_you(conn, area)
    inbox_hours = (conn.execute("SELECT coalesce(sum(duration_s), 0) FROM recording WHERE status IN "
                                "('awaiting_approval', 'backlog')").fetchone()[0] or 0) / 3600
    ca, cargs = area_clause(area, "c.area")
    recent = conn.execute(   # redesign (Brian, 2026-11-21): the last few talks, one line each
        "SELECT c.id, c.title, c.started_at, c.created_at, c.duration_s, c.area, c.type, "
        "(SELECT count(*) FROM task t WHERE t.conversation_id = c.id AND t.status != 'dropped') AS n_tasks "
        f"FROM conversation c WHERE c.deleted_at IS NULL AND {FINISHED}{ca} "
        "ORDER BY coalesce(c.started_at, c.created_at) DESC LIMIT 3", cargs).fetchall()
    n_waiting = conn.execute(f"SELECT count(*) FROM task t WHERE t.status = 'open' AND t.inbox = 0 AND t.owner_person_id != 1{a} "
                             f"AND {LIVE_TASK}", args).fetchone()[0]
    return render(request, "today.html", "today", conn, overnight=overnight_card(conn), due=due, overdue_theirs=overdue_theirs, **needs, week=week(request, conn),
                  recent=recent, n_waiting=n_waiting,
                  day=your_day(conn, area, overdue_theirs),
                  inbox_hours=inbox_hours, people=people(conn), cleanup=cleanup_devices.counts(conn),
                  cleanup_ask=conn.execute("SELECT device, title FROM device_cleanup WHERE status = 'ask' ORDER BY recorded_at").fetchall(),
                  jobs=progress.active_jobs(conn), month_spend=month, cap=cap,
                  spend_alert=cap and month / cap >= 0.8, worker=worker_status(request.app.state.cfg),
                  demo_mode=request.app.state.cfg.demo,
                  paused=setting(conn, "pipeline_paused", "0") == "1", show_help=show_help(request, conn),
                  tour_conv=tour_conversation(conn))


@router.post("/tasks/{tid}/remind")
def task_remind(request: Request, tid: int, until: str = Form("tomorrow"), at: str = Form(""), conn: sqlite3.Connection = Conn):
    """Remind me about this task: at that time it shows under Needs you on Today (Snoozed until then)."""
    when = snooze_until(until, at)
    with db.transaction(conn):
        if not conn.execute("UPDATE task SET remind_at = ? WHERE id = ? AND status = 'open'", (when, tid)).rowcount:
            raise HTTPException(404, "That task isn't open any more")
    return back(request, "/tasks")


@router.post("/tasks/{tid}/remind/{what}")
def task_remind_now_or_clear(request: Request, tid: int, what: str, conn: sqlite3.Connection = Conn):
    """now: bring the reminder back under Needs you now. clear ("Got it"): drop the reminder; the task stays open."""
    if what not in ("now", "clear"):
        raise HTTPException(404)
    with db.transaction(conn):
        conn.execute("UPDATE task SET remind_at = ? WHERE id = ?", (db.now() if what == "now" else None, tid))
    return back(request, "/")


def show_help(request: Request, conn: sqlite3.Connection) -> bool:
    """Today's "How to use Scribe Bot" card. Second look (Brian, 2026-12-16): never on the public demo (the welcome card
    says what the app does there); in the private app until "Got it, hide this"."""
    if templates.env.globals.get("public_demo"):
        return False
    return setting(conn, "help_dismissed") != "1"


@router.post("/help/dismiss")
def dismiss_help(request: Request, conn: sqlite3.Connection = Conn):
    if templates.env.globals.get("public_demo"):
        # Second look (2026-12-16): the demo is shared by every visitor, so "hide this" is kept in this browser only
        # (a cookie), never in the server's settings, where one visitor's tap would hide it for the others.
        r = back(request, "/")
        r.set_cookie("help_dismissed", "1", max_age=365 * 24 * 3600, samesite="lax")
        return r
    set_setting(conn, "help_dismissed", "1")
    return back(request, "/")


@router.get("/help", response_class=HTMLResponse)
def help_page(request: Request, conn: sqlite3.Connection = Conn):
    demo = conn.execute("SELECT id FROM conversation WHERE title LIKE 'DEMO:%' AND deleted_at IS NULL").fetchone()
    from scribe_bot.web import test_inbox
    return render(request, "help.html", "help", conn, demo_id=demo[0] if demo else None, tour_conv=tour_conversation(conn),
                  test_recs=len(test_inbox.ours(conn, request.app.state.cfg)))


@router.post("/test-inbox/add")
def test_inbox_add(request: Request, more: str = Form(""), conn: sqlite3.Connection = Conn):
    """M7 (Brian, 2026-11-25): three labelled, made-up recordings in the Inbox to try its buttons on; R4-24: more=1
    adds 30 short ones so the Inbox has enough to scroll."""
    from scribe_bot.web import test_inbox
    test_inbox.add(conn, request.app.state.cfg, more=bool(more))
    return RedirectResponse("/inbox", status_code=303)


@router.post("/test-inbox/remove")
def test_inbox_remove(request: Request, conn: sqlite3.Connection = Conn):
    from scribe_bot.web import test_inbox
    test_inbox.remove(conn, request.app.state.cfg)
    return RedirectResponse("/help#test-recordings", status_code=303)


@router.post("/demo/load")
def demo_load(conn: sqlite3.Connection = Conn):
    from scribe_bot.web import demo
    return RedirectResponse(f"/conversations/{demo.load(conn)}", status_code=303)


@router.post("/demo/remove")
def demo_remove(conn: sqlite3.Connection = Conn):
    from scribe_bot.web import demo
    demo.remove(conn)
    return RedirectResponse("/help", status_code=303)


@router.get("/progress/active", response_class=HTMLResponse)
def progress_fragment(request: Request, conn: sqlite3.Connection = Conn):
    """The Today page's live Processing card (HTMX polls this every 15 s while something is running)."""
    return templates.TemplateResponse(request, "_progress.html", {"jobs": progress.active_jobs(conn)})


@router.get("/progress/talks", response_class=HTMLResponse)
def talks_now_fragment(request: Request, n: int = 0, conn: sqlite3.Connection = Conn):
    """Talks page "Processing now" (Brian, 2026-11-21). Fewer jobs than last time = one finished: reload the page so the
    finished talk moves into its date group."""
    jobs = progress.active_jobs(conn)
    if len(jobs) < n:
        return HTMLResponse("", headers={"HX-Refresh": "true"})
    return templates.TemplateResponse(request, "_talks_now.html", {"jobs": jobs})


@router.get("/processing", response_class=HTMLResponse)
def processing_history(request: Request, conn: sqlite3.Connection = Conn):
    """Processing history (Brian, 2026-11-21: "I tapped one, something else was processing and I couldn't tell what"):
    every recording job, newest first: what it was (quick title + first words), when you sent it, when it finished, how
    long it took, AI notes or transcript only."""
    rows = []
    active = {p["job_id"]: p for p in progress.active_jobs(conn)}   # B39: queue-aware times
    for j in conn.execute("SELECT j.id, j.status, j.payload, j.created_at, j.updated_at, j.recording_id, r.title AS rec_title, "
                          "r.duration_s, r.status AS rec_status, r.audio_deleted_at, c.id AS cid, c.title, c.private, c.deleted_at, c.purge_at, c.summary, pk.text AS peek FROM job j "
                          "LEFT JOIN recording r ON r.id = j.recording_id LEFT JOIN conversation c ON c.recording_id = j.recording_id "
                          "LEFT JOIN recording_peek pk ON pk.recording_id = j.recording_id "   # F88: was 2 reads a row
                          "WHERE j.kind = 'recording' ORDER BY j.id DESC LIMIT 60"):
        pay = json.loads(j["payload"] or "{}")
        first = conn.execute("SELECT min(started_at) FROM stage_run WHERE job_id = ?", (j["id"],)).fetchone()[0]
        p = active.get(j["id"]) if j["status"] in ("running", "pending") else None
        rows.append({"id": j["id"], "status": j["status"], "gone": bool(j["audio_deleted_at"] or j["purge_at"]) or (j["rec_status"] == "done" and j["cid"] is None), "cid": j["cid"] if not j["deleted_at"] else None,
                     "title": j["title"] or progress._quick((j["peek"] or "").strip()) or j["rec_title"] or "Recording",
                     "preview": progress._preview((j["peek"] or "").strip()), "minutes": round((j["duration_s"] or 0) / 60),
                     "ai": bool(j["summary"]) or (j["status"] != "done" and pay.get("ai") is not False and not j["private"]), "sent": j["created_at"], "started": first,
                     "finished": j["updated_at"] if j["status"] in ("done", "failed") else None, "p": p,
                     "took": progress.duration_label((datetime.fromisoformat(j["updated_at"]) - datetime.fromisoformat(first)).total_seconds())
                     if first and j["status"] == "done" else ""})
    return render(request, "processing.html", "more", conn, rows=rows, ctl=control.state(conn), speed=pace.mode(conn),
                  pace_label=setting(conn, "processing_pace") or "", heat=pace.heat_paused(conn))


@router.get("/more", response_class=HTMLResponse)
def more_page(request: Request, conn: sqlite3.Connection = Conn):
    return render(request, "more.html", "more", conn)
