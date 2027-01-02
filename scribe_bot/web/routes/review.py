"""Pages and actions: review (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)
from scribe_bot.web.routes._shared import _id_list, _talk_ids  # noqa: F401


@router.get("/review", response_class=HTMLResponse)
def review_page(request: Request, tab: str = "open", n: int = PAGE, conn: sqlite3.Connection = Conn):
    """Review is the log, like an email inbox: nothing just disappears. Open = exactly Today's Needs you; Snoozed (with
    when each comes back); Done and Dismissed (when each was resolved; dismissed ones can be restored)."""
    area = area_of(request)
    tab = tab if tab in REVIEW_TABS else "open"
    scope, args = review_scope(area)
    needs = needs_you(conn, area)
    counts = {k: conn.execute(f"SELECT count(*) FROM {REVIEW_FROM} WHERE r.status = ? AND {scope}", [k, *args]).fetchone()[0]
              for k in ("done", "dismissed")}
    counts["snoozed"] = len(needs["snoozed"])          # "open" is the Today tab's number (needs_count in every page)
    ctx = {"tab": tab, "counts": counts, "people": people(conn)}
    if tab == "open":
        return render(request, "review.html", "review", conn, **ctx, **needs)
    if tab == "snoozed":
        data = review_data(conn, area, snoozed=True)
        return render(request, "review.html", "review", conn, **ctx, **data,
                      lines=[x for x in needs["snoozed"] if x["now"].startswith(("/needs/", "/tasks/"))])
    rows, total = paged(conn, f"SELECT r.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM {REVIEW_FROM} WHERE r.status = ? AND {scope} "
                        "ORDER BY coalesce(r.resolved_at, r.created_at) DESC", [tab, *args], n)
    return render(request, "review.html", "review", conn, **ctx, log=[log_row(conn, r) for r in rows], total=total)


def _local_day(ts) -> str:
    try:
        return zone.local(datetime.fromisoformat(str(ts))).date().isoformat()
    except (TypeError, ValueError):
        return ""


@router.get("/inbox", response_class=HTMLResponse)
def inbox_page(request: Request, sort: str = "newest", show: str = "all", has: str = "", length: str = "", kind: str = "",
               source: str = "", min_m: str = "", max_m: str = "", start: str = "", end: str = "", q: str = "",
               conn: sqlite3.Connection = Conn):
    """Recordings waiting to be processed: quick titles and previews, sort, and the Filter panel (FX-A: dropdowns,
    several at once, each shown as a chip you can ✕), with the same Transcribe + AI / Transcript Only / Skip buttons."""
    sort = sort if sort in inbox_svc.SORTS else "newest"
    asked = {"has": has, "length": length, "kind": kind, "source": source}
    if show in inbox_svc.OLD_SHOW:   # old links (?show=long) still work
        k, v = inbox_svc.OLD_SHOW[show]
        asked[k] = asked[k] or v
    chosen = {k: v for k, v in asked.items() if v and v in inbox_svc.FX[k][1]}
    data = review_data(conn, "all")
    items = inbox_items(request, conn, data)
    # M3 A (Brian picked, 2026-11-20): length from/to (slider + number boxes) and recorded from/to dates
    lo = int(min_m) if min_m.isdecimal() else None
    hi = int(max_m) if max_m.isdecimal() else None
    start = start if re.fullmatch(r"\d{4}-\d{2}-\d{2}", start or "") else ""
    end = end if re.fullmatch(r"\d{4}-\d{2}-\d{2}", end or "") else ""

    def in_range(x) -> bool:
        m, d = (x["duration_s"] or 0) / 60, _local_day(x["when"])
        return ((lo is None or m >= lo) and (hi is None or m <= hi) and (not start or (d and d >= start))
                and (not end or (d and d <= end)))
    q = q.strip()[:100]
    words = q.lower()

    def found(x) -> bool:   # N9: the search box above the list (the title, the quick title or the opening words)
        return not words or any(words in (x.get(k) or "").lower() for k in ("title", "quick_title", "preview_full", "preview"))
    ranged = [x for x in items if in_range(x) and found(x)]
    shown = inbox_svc.sort(inbox_svc.fx_filter(ranged, chosen), sort)
    counts = {k: {v: sum(inbox_svc.fx_match(x, k, v) for x in inbox_svc.fx_filter(items, {a: b for a, b in chosen.items() if a != k}))
                  for v in opts} for k, (_, opts) in inbox_svc.FX.items()}
    rng = {"min_m": str(lo) if lo is not None else "", "max_m": str(hi) if hi is not None else "", "start": start, "end": end, "q": q}

    def url(**change):
        q = {**chosen, **rng, "sort": sort, **change}
        return "/inbox" + ("?" + urlencode({k: v for k, v in q.items() if v and not (k == "sort" and v == "newest")}) if any(
            v and not (k == "sort" and v == "newest") for k, v in q.items()) else "")
    chips = [(inbox_svc.FX[k][1][v], url(**{k: ""})) for k, v in chosen.items()]
    if lo is not None or hi is not None:
        chips.append((f"{lo or 0}–{hi if hi is not None else '∞'} min", url(min_m="", max_m="")))
    if start or end:
        chips.append((f"{start or '…'} to {end or 'now'}", url(start="", end="")))
    if sort != "newest":   # Sort sits inside the search field now (S2), so another order shows as a chip too
        chips.append((f"Sort: {inbox_svc.SORTS[sort]}", url(sort="newest")))
    longest = max([int((x["duration_s"] or 0) / 60) + 1 for x in items] or [60])
    return render(request, "inbox.html", "inbox", conn, items=shown, total=len(items), counts=counts, sort=sort,
                  rng=rng, longest=longest, n_on=len(chosen) + (lo is not None or hi is not None) + bool(start or end),
                  chosen=chosen, fx=inbox_svc.FX, chips=chips, clear_url=url(**{k: "" for k in [*chosen, *rng]}),
                  sorts=inbox_svc.SORTS, hours=sum(x["duration_s"] or 0 for x in items) / 3600,
                  m14_wait=data["m14_wait"],
                  recordings_total=data["recordings_total"], n_ready=len(data["recordings"]))


@router.post("/inbox/merge")
def inbox_merge(request: Request, ids: str = Form(...), conn: sqlite3.Connection = Conn):
    """Merge before processing (Brian, 2026-11-21): the picked recordings become one, waiting in the Inbox."""
    if stop := demo_stop(request, "audio", "/inbox"):
        return stop
    try:
        new_id = merge_svc.merge(conn, request.app.state.cfg, _id_list(ids))
    except merge_svc.MergeError as e:
        raise HTTPException(400, str(e))
    with db.transaction(conn):   # Undo splits it back while it's still waiting (2026-11-25), like Unmerge
        n = conn.execute("SELECT count(*) FROM recording_part WHERE recording_id = ?", (new_id,)).fetchone()[0]
        undo.created(conn, undo.save(conn, f"{n} recordings merged", []), "inbox_merge", new_id)
    return RedirectResponse(f"/inbox#rec-{new_id}", status_code=303)


@router.post("/inbox/{rec_id}/unmerge")
def inbox_unmerge(request: Request, rec_id: int, conn: sqlite3.Connection = Conn):
    try:
        merge_svc.unmerge(conn, request.app.state.cfg, rec_id)
    except merge_svc.MergeError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse("/inbox", status_code=303)


def inbox_items(request: Request, conn: sqlite3.Connection, data: dict) -> list[dict]:
    rows = {r["id"]: r for r in conn.execute("SELECT id, source, original_path, title, duration_s, received_at FROM recording "
                                            "WHERE status IN ('awaiting_approval', 'backlog')")}
    folders = {request.app.state.cfg.data_dir / "inbound"} | {Path(r["original_path"]).parent for r in rows.values()
                                                               if r["original_path"] and r["original_path"] != "/x"}
    uploads = request.app.state.cfg.data_dir / "uploads"   # first: a transcript added by hand wins over a synced one
    index = inbox_svc.transcript_index([uploads, *sorted(folders - {uploads})])
    quick = peek.peeks(conn)
    items = []
    for x in data["recordings"]:
        items.append({"rec_id": x["payload"]["recording_id"], "x": x, "older": False, "when": x["when"],
                      "title": x["payload"].get("title"), "duration_s": (x["payload"].get("minutes") or 0) * 60})
    for r in data["older"]:
        items.append({"rec_id": r["id"], "r": r, "older": True, "when": recorded_at(r["title"], r["received_at"]),
                      "title": r["title"], "duration_s": r["duration_s"], "ai_cost": ai_cost(r["duration_s"])})
    merged = {}
    for r in conn.execute("SELECT recording_id, count(*) AS n, group_concat(title, ' + ') AS t FROM recording_part GROUP BY recording_id"):
        merged[r["recording_id"]] = {"n": r["n"], "titles": r["t"]}
    for it in items:
        it["merged"] = merged.get(it["rec_id"])
        rec = rows.get(it["rec_id"])
        if rec and rec["duration_s"]:
            it["duration_s"] = rec["duration_s"]
        it["source"] = inbox_svc.SOURCES.get(rec["source"], rec["source"]) if rec else ""
        path = inbox_svc.find(index, it["title"], rec["original_path"] if rec else None)
        if not path and rec and rec["original_path"] and voicememo.words(Path(rec["original_path"])):
            path = Path(rec["original_path"])   # an Apple Voice Memo: its transcript is inside the .m4a
            it["source"] = "Voice Memos"
        it["transcript"] = path
        it["quick_title"] = it["preview"] = it["preview_full"] = ""
        it["peek"] = False
        if not path and it["rec_id"] in quick:   # T1: from the first 2 minutes (a Recorder .txt, T2, wins when there is one)
            it["quick_title"] = inbox_svc.quick_title(quick[it["rec_id"]], min_count=1)
            it["preview"] = inbox_svc.preview([{"speaker": "", "text": quick[it["rec_id"]]}])
            it["preview_full"] = inbox_svc.preview([{"speaker": "", "text": quick[it["rec_id"]]}], chars=4000)
            it["peek"] = True
        if path:
            try:
                text = inbox_svc.read(path, 200_000)
                it["quick_title"] = inbox_svc.quick_title(text)
                it["preview"] = inbox_svc.preview(inbox_svc.parse(text))
                it["preview_full"] = inbox_svc.preview(inbox_svc.parse(text), chars=1800)
            except OSError:
                it["transcript"] = None
    return items


@router.get("/inbox/{rid}/transcript", response_class=HTMLResponse)
def inbox_transcript(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    """The whole Recorder transcript for a waiting recording, unedited, on one clean page (Brian, 2026-11-20)."""
    it = next((x for x in inbox_items(request, conn, review_data(conn, "all")) if x["rec_id"] == rid), None)
    if not it or not it["transcript"]:
        raise HTTPException(404, "No transcript for that recording")
    text = inbox_svc.read(it["transcript"])
    return render(request, "inbox_transcript.html", "inbox", conn, it=it, turns=inbox_svc.parse(text),
                  words=len(text.split()))


@router.post("/inbox/{rid}/transcript")
def inbox_add_transcript(request: Request, rid: int, text: str = Form(""), file: UploadFile | None = File(None),
                         conn: sqlite3.Connection = Conn):
    """Add (or replace) a waiting recording's transcript by pasting it or picking a .txt (Apple Voice Memos, Recorder,
    anything; Brian, 2026-11-20). Saved as uploads/<recording name>.txt, so it wins over the 2-minute guess and over a
    synced .txt. Only the Inbox title, preview and "Read transcript" use it: processing still makes its own."""
    rec = conn.execute("SELECT original_path, title FROM recording WHERE id = ? AND status IN ('awaiting_approval', 'backlog')",
                       (rid,)).fetchone()
    if rec is None:
        raise HTTPException(404, "That recording isn't waiting in the Inbox")
    body = text.strip()
    if not body and file is not None and file.filename:
        if Path(file.filename).suffix.lower() not in (".txt", ".text", ".md"):
            raise HTTPException(400, "Pick a .txt file, or paste the text")
        body = file.file.read(2_000_000).decode("utf-8", errors="replace").strip()
    if not body:
        raise HTTPException(400, "Paste the transcript or pick a .txt file")
    stem = Path(rec["original_path"]).stem if rec["original_path"] else (rec["title"] or f"recording {rid}")
    dest = request.app.state.cfg.data_dir / "uploads" / f"{re.sub(r'[^\w .()-]', '_', stem).strip() or rid}.txt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text((body[:2000] if public_demo() else body) + "\n", encoding="utf-8")   # the public demo's disk is small
    return RedirectResponse(f"/inbox#rec-{rid}", status_code=303)


@router.get("/inbox/{rid}/transcript.txt")
def inbox_transcript_txt(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    it = next((x for x in inbox_items(request, conn, review_data(conn, "all")) if x["rec_id"] == rid), None)
    if not it or not it["transcript"]:
        raise HTTPException(404)
    if it["transcript"].suffix.lower() != ".txt":   # a Voice Memo's transcript, from inside the .m4a
        return Response(inbox_svc.read(it["transcript"]), media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(it['transcript'].stem + '.txt')}"})   # R5-05
    return FileResponse(it["transcript"], media_type="text/plain; charset=utf-8", filename=it["transcript"].name)


REVIEW_TABS = {"open": "Open", "snoozed": "Snoozed", "done": "Done", "dismissed": "Dismissed"}


def log_row(conn: sqlite3.Connection, r: sqlite3.Row) -> dict:
    """One resolved review item for the log: what, which, what Brian did and when, and where it led."""
    what, title = review_label(conn, r)
    payload = json.loads(r["payload"] or "{}")
    recording = r["kind"] == "approval" and payload.get("recording_id")
    did = {"speaker": ("Named", "Skipped"), "inbox": ("Kept", "Removed"), "glossary": ("Added", "Dismissed"),
           "approval": ("Approved", "Deleted" if recording else "Declined")}[r["kind"]][r["status"] == "dismissed"]
    cid = r["conversation_id"] or (recording and (conn.execute("SELECT id FROM conversation WHERE recording_id = ? "
                                                              "AND deleted_at IS NULL", (payload["recording_id"],)).fetchone() or [None])[0])
    return {"id": r["id"], "what": what, "title": title, "did": did, "at": r["resolved_at"] or r["created_at"],
            "href": f"/conversations/{cid}" if cid else "/settings/glossary" if r["kind"] == "glossary" else None,
            "status": r["status"],
            "gone": bool(r["kind"] == "approval" and not r["conversation_id"] and r["ref_id"] and _sound_gone(conn, r["ref_id"]))}


def _sound_gone(conn: sqlite3.Connection, rec_id: int) -> bool:
    return conn.execute("SELECT 1 FROM recording WHERE id = ? AND audio_deleted_at IS NOT NULL", (rec_id,)).fetchone() is not None


@router.post("/review/{rid}/later")
def review_later(request: Request, rid: int, until: str = Form("tomorrow"), at: str = Form(""),
                 conn: sqlite3.Connection = Conn):
    """Remind me later: the item moves to Snoozed (still listed on Today and in Review) until the time Brian picked."""
    review_or_404(conn, rid)
    conn.execute("UPDATE review_item SET snoozed_until = ? WHERE id = ?", (snooze_until(until, at), rid))
    return back(request, "/")


@router.post("/review/{rid}/process-at")
def review_process_at(request: Request, rid: int, when: str = Form("tonight"), at: str = Form(""), ai: str = Form("0"),
                      meeting_type: str = Form(""), conn: sqlite3.Connection = Conn):
    """Process at a set time (Brian, 2026-11-21): the recording waits, then is sent at that time with AI notes or
    Transcript only. AI notes here count as confirmed: the sheet shows the cost on the same line."""
    r = review_or_404(conn, rid)
    if r["kind"] != "approval" or r["conversation_id"] or not r["ref_id"]:
        raise HTTPException(400, "Only a waiting recording can be processed later")
    if stop := demo_stop(request, "run", "/inbox"):
        return stop
    at_utc = (control.tonight().astimezone(timezone.utc).isoformat(timespec="seconds") if when == "tonight"
              else snooze_until("pick", at))
    control.schedule(conn, rid, at_utc, ai == "1", meeting_type if meeting_type in prompts.MEETING_TYPES else None)
    return back(request, "/inbox")


@router.post("/review/{rid}/process-at/cancel")
def review_process_at_cancel(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    review_or_404(conn, rid)
    control.unschedule(conn, rid)
    return back(request, "/inbox")


@router.post("/review/{rid}/now")
def review_now(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    review_or_404(conn, rid)
    conn.execute("UPDATE review_item SET snoozed_until = NULL WHERE id = ?", (rid,))
    return back(request, "/review")


NEEDS_LINES = ("m14", "older")   # Today lines that aren't review items: the M14's health and the older recordings


@router.post("/needs/{what}/later")
def needs_later(request: Request, what: str, until: str = Form("tomorrow"), at: str = Form(""),
                conn: sqlite3.Connection = Conn):
    """Snooze the M14-health line or the older-recordings line on Today, like any Needs you item."""
    if what not in NEEDS_LINES:
        raise HTTPException(404)
    set_setting(conn, f"later:{what}", snooze_until(until, at))
    return back(request, "/")


@router.post("/needs/{what}/now")
def needs_now(request: Request, what: str, conn: sqlite3.Connection = Conn):
    if what not in NEEDS_LINES:
        raise HTTPException(404)
    conn.execute("DELETE FROM setting WHERE key = ?", (f"later:{what}",))
    return back(request, "/")


@router.get("/inbox-bulk/ai", response_class=HTMLResponse)
def inbox_bulk_ai_confirm(request: Request, ids: str = "", conn: sqlite3.Connection = Conn):
    """R5-24: Inbox › swipe › Summarize and Inbox › Select › Summarize sent recordings to the paid AI without showing the
    cost (the select bar even said "the cost is confirmed per recording"). One confirm with the total, as on Talks.
    Private recordings stay on the M14 (transcript only) and aren't counted."""
    todo, cost, minutes, private = [], 0.0, 0.0, 0
    for rec_id in _talk_ids(ids):
        rec = conn.execute("SELECT status, duration_s, private FROM recording WHERE id = ?", (rec_id,)).fetchone()
        r = conn.execute("SELECT payload FROM review_item WHERE kind = 'approval' AND status = 'open' AND ref_id = ? "
                         "AND conversation_id IS NULL ORDER BY id DESC LIMIT 1", (rec_id,)).fetchone()
        if rec is None or (r is None and rec["status"] != "backlog"):
            continue   # already sent or gone
        p = json.loads(r["payload"] or "{}") if r else {}
        todo.append(rec_id)
        if p.get("private") or rec["private"]:
            private += 1
            continue
        cost += p["ai_cost"] if r and p.get("ai_cost") is not None else ai_cost(rec["duration_s"])
        minutes += (rec["duration_s"] or 0) / 60
    n = len(todo)
    model = ai_router.task_config(conn, "extract")["chain"][0][1]
    return confirm_page(request, conn, "inbox", heading=f"Summarize {n} recording{'s' if n != 1 else ''}?", cost=cost,
                        model=model, tokens=round(minutes * TOKENS_PER_AUDIO_MINUTE + 2000 * (n - private), -2) if minutes else None,
                        blocked=None if n else "these were already sent or are gone",
                        detail=f"Speech-to-text runs on {machine_label()}. Then each transcript's text goes to "
                               f"{model_label(model)} for the summary and tasks. The audio never leaves {machine_label()}."
                               + (f" {private} Private recording{'s stay' if private != 1 else ' stays'} on {machine_label()} (transcript only)." if private else ""),
                        action="/inbox/bulk", cancel="/inbox", fields={"ids": ",".join(map(str, todo)), "what": "ai"})


@router.post("/inbox/bulk")
def inbox_bulk(request: Request, ids: str = Form(...), what: str = Form(...), meeting_type: str = Form(""),
               confirm: str = Form(""), conn: sqlite3.Connection = Conn):
    """Several Inbox recordings at once (Brian, 2026-11-22: picking older ones and tapping Transcript did nothing, they
    needed "Get it ready" first). An older recording is got ready on the way, so AI notes / Transcript only / Delete
    work on any mix. AI notes only from a button that shows the cost (confirm=1) or the confirm step (R5-24)."""
    if what not in ("ai", "local", "skip"):
        raise HTTPException(400, "Pick Summarize, Transcribe or Delete")
    if what == "ai" and not confirmed(confirm):
        return RedirectResponse(f"/inbox-bulk/ai?ids={','.join(x.strip() for x in ids.split(',') if x.strip().isdecimal())}", status_code=303)
    if what != "skip" and (stop := demo_stop(request, "run", "/inbox")):
        return stop
    gone = []
    for rec_id in dict.fromkeys(_id_list(ids)):
        ingest.backlog_to_review(conn, rec_id, request.app.state.cfg)   # does nothing unless it's an older recording
        r = conn.execute("SELECT id FROM review_item WHERE kind = 'approval' AND status = 'open' AND ref_id = ? "
                         "AND conversation_id IS NULL ORDER BY id DESC LIMIT 1", (rec_id,)).fetchone()
        if not r:
            continue
        if what == "skip":
            gone += [("review_item", r["id"]), ("recording", rec_id)]
        else:
            review_approve(request, r["id"], ai="1" if what == "ai" else "0", confirm="1", meeting_type=meeting_type, conn=conn)
    if gone:   # one Undo brings them all back (2027-01-01: it brought back only the last one)
        n = len(gone) // 2
        with db.transaction(conn):
            undo.save(conn, "Moved to Trash" if n == 1 else f"{n} recordings moved to Trash", gone)
            for table, i in gone:
                conn.execute("UPDATE review_item SET status = 'dismissed', resolved_at = ? WHERE id = ?" if table == "review_item" else
                             "UPDATE recording SET status = 'declined' WHERE id = ? AND status = 'awaiting_approval'",
                             (db.now(), i) if table == "review_item" else (i,))
    return back(request, "/inbox", note=None if what == "skip" else "transcribing")


@router.post("/recordings/{rec_id}/review")
def older_to_review(request: Request, rec_id: int, conn: sqlite3.Connection = Conn):
    """Older recordings: put one in Review like a new recording (nothing runs until Brian approves it there)."""
    if not ingest.backlog_to_review(conn, rec_id, request.app.state.cfg):
        raise HTTPException(404, "Not an older recording (already processed or missing)")
    return back(request, "/review")


def review_or_404(conn: sqlite3.Connection, rid: int) -> sqlite3.Row:
    r = conn.execute("SELECT * FROM review_item WHERE id = ?", (rid,)).fetchone()
    if r is None:
        raise HTTPException(404, "That item isn't waiting any more")
    return r


@router.post("/review/{rid}/restore")
def review_restore(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    """Dismissed by mistake: back under Needs you as it was. A skipped recording waits for its OK again; a removed Inbox
    task comes back to the Inbox."""
    r = review_or_404(conn, rid)
    if r["status"] != "dismissed":
        raise HTTPException(400, "Only dismissed items can be restored")
    with db.transaction(conn):
        if r["kind"] == "approval" and not r["conversation_id"] and r["ref_id"]:
            if _sound_gone(conn, r["ref_id"]):
                raise HTTPException(409, "Its sound was deleted after 30 days, so it can't come back")
            if not conn.execute("UPDATE recording SET status = 'awaiting_approval' WHERE id = ? AND status = 'declined'",
                                (r["ref_id"],)).rowcount:
                raise HTTPException(409, "That recording has been processed since, so there's nothing to restore")
        if r["kind"] == "inbox" and r["ref_id"]:
            t = conn.execute("SELECT * FROM task WHERE id = ?", (r["ref_id"],)).fetchone()
            if t and t["status"] == "dropped":
                conn.execute("UPDATE task SET status = 'open', inbox = 1, rated = NULL, updated_at = ? WHERE id = ?",
                             (db.now(), t["id"]))
                index(conn, "task", t["id"], t["conversation_id"], t["title"])
        conn.execute("UPDATE review_item SET status = 'open', resolved_at = NULL, snoozed_until = NULL WHERE id = ?", (rid,))
    return back(request, "/review?tab=dismissed")


@router.post("/review/{rid}/dismiss")
def review_dismiss(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    r = review_or_404(conn, rid)
    if r["status"] == "dismissed":   # F75: a second tap (or an old page): skipped already, no second Undo of nothing
        return back(request, "/review")
    if r["status"] != "open":   # F75: an old page: it was approved or answered since; Skip would rewrite that as skipped
        raise HTTPException(409, "That was already done on another page or device. Reload to see where it is now.")
    with db.transaction(conn):
        undo.save(conn, "Moved to Trash" if r["kind"] == "approval" else "Skipped", [("review_item", rid)] + ([("recording", r["ref_id"])] if r["kind"] == "approval" and r["ref_id"] else []))
        if r["kind"] == "approval" and not r["conversation_id"] and r["ref_id"]:  # a waiting recording: leave it unprocessed
            conn.execute("UPDATE recording SET status = 'declined' WHERE id = ? AND status = 'awaiting_approval'", (r["ref_id"],))
        conn.execute("UPDATE review_item SET status = 'dismissed', resolved_at = ? WHERE id = ?", (db.now(), rid))
    return back(request, "/review")


def spends_money(r: sqlite3.Row, ai: str) -> bool:
    """Approving this review item would send text to a paid AI."""
    if r["kind"] != "approval":
        return False
    return bool(r["conversation_id"]) or ai != "0"


@router.get("/review/{rid}/confirm", response_class=HTMLResponse)
def review_confirm(request: Request, rid: int, meeting_type: str = "", conn: sqlite3.Connection = Conn):
    r = review_or_404(conn, rid)
    if r["status"] != "open":   # F82: Back, or an old link, asked again to pay for one that was sent or skipped since
        raise HTTPException(409, "Already approved: Today shows how far along it is." if r["status"] == "done" else
                            "That was moved to Trash since. Restore it there first." if r["kind"] == "approval"
                            and not r["conversation_id"] else "That was dismissed since. Restore it under Review › Dismissed first.")
    if not spends_money(r, "1"):
        raise HTTPException(400, "Nothing to confirm")
    if r["conversation_id"]:
        est = extract.estimate_cost(conn, r["conversation_id"])
        return confirm_page(request, conn, "review", heading="Run the AI on this talk?", cost=est["cost_usd_est"],
                            model=est["model"], tokens=est["tokens_in_est"], blocked=est["blocked"],
                            detail="Sends the transcript text (never the audio).", action=f"/review/{rid}/approve", cancel="/review")
    payload = json.loads(r["payload"] or "{}")
    model = ai_router.task_config(conn, "extract")["chain"][0][1]
    minutes = payload.get("minutes") or 0
    dur = conn.execute("SELECT duration_s FROM recording WHERE id = ?", (r["ref_id"],)).fetchone()
    m14 = round(progress.estimate(conn, dur[0])["total_s"] / 60) if dur and dur[0] else payload.get("m14_minutes")
    return confirm_page(request, conn, "review", heading="Transcribe and summarise with AI?", cost=payload.get("ai_cost") or 0.0,
                        model=model, tokens=round(minutes * TOKENS_PER_AUDIO_MINUTE + 2000, -2) if minutes else None,
                        detail=f"Speech-to-text runs on {machine_label()} (about {m14} min). Then the transcript text goes to "
                               f"{model_label(model)} for the summary and tasks. The audio never leaves {machine_label()}.",
                        action=f"/review/{rid}/approve", cancel="/review", fields={"ai": "1"},
                        type_pick=meeting_type if meeting_type in prompts.MEETING_TYPES else "")


@router.post("/review/{rid}/approve")
def review_approve(request: Request, rid: int, ai: str = Form("1"), confirm: str = Form(""), meeting_type: str = Form(""),
                   conn: sqlite3.Connection = Conn):
    """Glossary suggestion -> approved term. Cloud approval -> the AI run is queued as approved (dismiss = transcript only).
    Waiting recording (ask-first mode) -> processing queued; ai=0 means transcript only. Anything that spends money must
    come from the confirm step (confirm=1), otherwise Brian is sent there first."""
    r = review_or_404(conn, rid)
    if r["status"] == "done":   # F72: a second tap or an old page: it was sent already, so nothing is queued (or paid) twice
        return back(request, "/review")
    if r["status"] != "open":
        raise HTTPException(409, "That recording was moved to Trash since. Restore it there first."
                            if r["kind"] == "approval" and not r["conversation_id"] else "That was dismissed since. Restore it under Review › Dismissed first.")
    if spends_money(r, ai) and not confirmed(confirm):
        return RedirectResponse(f"/review/{rid}/confirm", status_code=303)
    if r["kind"] == "approval" and (stop := demo_stop(request, "ai" if r["conversation_id"] else "run", "/review")):
        return stop
    with db.transaction(conn):
        if r["kind"] == "approval" and not r["conversation_id"] and r["ref_id"]:
            control.approve_recording(conn, r, ai != "0", meeting_type if meeting_type in prompts.MEETING_TYPES else None)
        if r["kind"] == "glossary" and r["ref_id"]:
            conn.execute("UPDATE glossary_term SET approved = 1 WHERE id = ?", (r["ref_id"],))
        if r["kind"] == "approval" and r["conversation_id"]:
            ai_jobs.queue_rerun(conn, r["conversation_id"], approved=True)
        conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE id = ?", (db.now(), rid))
    note = ("transcribing" if r["kind"] == "approval" and not r["conversation_id"] and r["ref_id"]
            else "summarizing" if r["kind"] == "approval" and r["conversation_id"] else None)
    return back(request, "/review", note=note)
