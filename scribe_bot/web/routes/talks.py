"""Pages and actions: talks (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)
from scribe_bot.web.routes._shared import _id_list, _ids, _talk_ids, _unskip, _unskip_rows  # noqa: F401


def conv_where(request: Request, person, type, start, end, unsorted) -> tuple[list[str], list]:
    """The Conversations filters as SQL (the list and its export use the same ones)."""
    area = area_of(request)
    where, args = ["c.deleted_at IS NULL"], []
    if unsorted:   # finished but not filed as Work or Home yet: their own list, one tap to file each
        where.append(UNSORTED)
    elif area != "all":   # still being processed: under both until it's filed
        where.append(f"(c.area = ? OR (c.area IS NULL AND NOT {FINISHED}))"); args.append(area)
    if person:
        where.append("EXISTS (SELECT 1 FROM speaker s WHERE s.conversation_id = c.id AND s.person_id = ?)"); args.append(person)
    if type:
        where.append("c.type = ?"); args.append(type)
    tag = request.query_params.get("tag")
    if tag and tag.isdecimal():   # M4: Filter › Tag
        where.append("EXISTS (SELECT 1 FROM conversation_tag ct WHERE ct.conversation_id = c.id AND ct.tag_id = ?)"); args.append(int(tag))
    for clause, at in day_clauses(start, end):
        where.append(clause); args.append(at)
    q = like_q(request.query_params.get("q"))
    if q:   # N9: the search box above the list (title, summary or a tag)
        where.append("(c.title LIKE ? ESCAPE '\\' OR coalesce(c.short_title, '') LIKE ? ESCAPE '\\' OR coalesce(c.summary, '') LIKE ? ESCAPE '\\' "
                     "OR EXISTS (SELECT 1 FROM conversation_tag ct JOIN tag tg ON tg.id = ct.tag_id WHERE ct.conversation_id = c.id AND tg.name LIKE ? ESCAPE '\\'))")
        args += [q, q, q, q]
    if day := night_day(request):   # just that night's talks; a date = that morning (from Notifications)
        where.append(f"EXISTS (SELECT 1 FROM job j WHERE j.recording_id = c.recording_id AND {NIGHT_JOB})")
        args += night_window_utc(datetime.combine(day, time(12)))
    return where, args


def night_day(request: Request) -> date | None:
    """?night=1 (last night, from the card) or a date. F70: one that can't be (2026-02-30, a mangled link) is ignored."""
    q = request.query_params.get("night", "")
    try:
        return date.today() if q == "1" else date.fromisoformat(q) if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", q) else None
    except ValueError:
        return None


# One Talks row's columns (the list and the single-row refresh use the same SQL, so a refreshed row matches the list)
CONV_ROW_SQL = (
    "SELECT c.*, (SELECT group_concat(name, ', ') FROM (SELECT DISTINCT p.name FROM speaker s JOIN person p ON p.id = s.person_id "
    "             WHERE s.conversation_id = c.id AND p.id != 1)) AS people, "   # DISTINCT: two voices can be one person (Brian, 2026-11-22)
    f"({N_UNNAMED_SQL}) AS n_unnamed, "
    "(SELECT group_concat(t.name, '|') FROM conversation_tag ct JOIN tag t ON t.id = ct.tag_id WHERE ct.conversation_id = c.id) AS tags, "
    "(SELECT min(t.name COLLATE NOCASE) FROM conversation_tag ct JOIN tag t ON t.id = ct.tag_id WHERE ct.conversation_id = c.id) AS first_tag "
    "FROM conversation c")


@router.get("/conversations/{cid}/row", response_class=HTMLResponse)
def conversation_row(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    """P3-06 (2026-11-26): one Talks row, for the list beside the reading pane after a change in the pane (it used to
    download the whole list page to swap one row)."""
    c = conn.execute(f"{CONV_ROW_SQL} WHERE c.id = ? AND c.deleted_at IS NULL", (cid,)).fetchone()
    if c is None:
        raise HTTPException(404, "That talk isn't here any more")
    return templates.TemplateResponse(request, "_conv_row.html", {"c": c, "ai_busy": ai_jobs.pending_ids(conn)})


@router.get("/conversations", response_class=HTMLResponse)
def conversations_page(request: Request, person: int | None = None, type: str | None = None,
                       start: str | None = None, end: str | None = None, trash: int = 0, unsorted: int = 0, n: int = PAGE,
                       order: str = "newest", conn: sqlite3.Connection = Conn):
    if trash:
        rows = [{**dict(r), "gone_on": gone_on(r["deleted_at"])} for r in conn.execute(
            "SELECT * FROM conversation WHERE deleted_at IS NOT NULL AND purge_at IS NULL ORDER BY deleted_at DESC")]
        skipped = [{**dict(r), "gone_on": gone_on(r["resolved_at"])} for r in conn.execute(   # Inbox Skip lands here too
            "SELECT r.id, r.title, r.duration_s, r.received_at, max(i.resolved_at) AS resolved_at FROM recording r "
            "JOIN review_item i ON i.kind = 'approval' AND i.ref_id = r.id AND i.status = 'dismissed' "
            "WHERE r.status = 'declined' AND r.audio_deleted_at IS NULL GROUP BY r.id ORDER BY resolved_at DESC")]
        # one list, newest first (2026-11-23: an Inbox delete sat in a 2nd group under the deleted talks, off screen on
        # the phone, so Brian thought it wasn't in Trash)
        items = sorted([{**r, "from_inbox": False, "when": r["deleted_at"]} for r in rows] +
                       [{**r, "from_inbox": True, "when": r["resolved_at"]} for r in skipped], key=lambda r: r["when"] or "", reverse=True)
        return render(request, "conversations.html", "conversations", conn, rows=rows, skipped=skipped, items=items, trash=True,
                      trash_days=TRASH_DAYS, f={})
    where, args = conv_where(request, person, type, start, end, unsorted)
    day = night_day(request)
    night = day is not None
    if night and day == date.today() and setting(conn, "overnight_seen", "") != day.isoformat():
        overnight_seen(conn)   # the overnight card (S1): opening this list dismisses it
    now_jobs = [] if unsorted or night else progress.active_jobs(conn)
    if now_jobs:   # Brian (2026-11-21): still processing = only in "Processing now" at the top, not in the dated list too
        where.append("NOT EXISTS (SELECT 1 FROM job j WHERE j.kind = 'recording' AND j.recording_id = c.recording_id "
                     "AND j.status IN ('running', 'pending'))")
    rows, total = paged(conn, f"{CONV_ROW_SQL} WHERE {' AND '.join(where)} ORDER BY {CONV_ORDERS.get(order, CONV_ORDERS['newest'])[1]}", args, n)
    n_unsorted = 0 if unsorted else conn.execute(f"SELECT count(*) FROM conversation c WHERE c.deleted_at IS NULL AND {UNSORTED}").fetchone()[0]
    tag = request.query_params.get("tag", "")
    return render(request, "conversations.html", "conversations", conn, rows=rows, total=total, people=people(conn),
                  unsorted=unsorted, n_unsorted=n_unsorted, all_tags=tags_svc.counts(conn), jobs=now_jobs, night=night,
                  ai_busy=ai_jobs.pending_ids(conn), night_label=("last night" if not night or day == date.today() else "the night before " + day.strftime("%b %-d")),
                  orders=CONV_ORDERS, f={"person": person, "type": type or "", "start": start or "", "end": end or "",
                                         "order": order if order in CONV_ORDERS else "newest", "tag": tag if tag.isdecimal() else "",
                                         "q": (request.query_params.get("q") or "").strip()[:100]})


CONV_ORDERS = {   # Conversations › Sort: key -> (label, ORDER BY); SQL comes from here only, never from the request
    "newest": ("Newest", "coalesce(c.started_at, c.created_at) DESC"),
    "oldest": ("Oldest", "coalesce(c.started_at, c.created_at)"),
    "longest": ("Longest", "coalesce(c.duration_s, 0) DESC, coalesce(c.started_at, c.created_at) DESC"),
    "title": ("A–Z", "c.title COLLATE NOCASE, coalesce(c.started_at, c.created_at) DESC"),
    "tag": ("By tag",   # short so the phone Sort pill never cuts it (2026-11-28)
             "first_tag IS NULL, first_tag COLLATE NOCASE, coalesce(c.started_at, c.created_at) DESC"),   # M4
}
UNSORTED = f"c.area IS NULL AND {FINISHED}"   # finished, not filed as Work or Home yet ("Not sorted")


@router.post("/recordings/{rid}/unskip")
def recording_unskip(request: Request, rid: int, conn: sqlite3.Connection = Conn):
    """Trash › Skipped recordings › Restore: back to the Inbox, as if it had never been skipped. Undo puts it back in
    Trash (2026-11-25)."""
    with db.transaction(conn):
        if _unskip_rows(conn, [rid]):
            undo.add(conn, undo.save(conn, "Restored", []), _unskip_rows(conn, [rid]))
            _unskip(conn, rid)
    return back(request, "/conversations?trash=1")


def gone_on(deleted_at: str | None) -> str | None:
    """When a conversation in Trash is removed for good (the nightly purge after TRASH_DAYS)."""
    return (datetime.fromisoformat(deleted_at) + timedelta(days=TRASH_DAYS)).isoformat() if deleted_at else None


def get_conversation(conn: sqlite3.Connection, cid: int) -> sqlite3.Row:
    c = conn.execute("SELECT * FROM conversation WHERE id = ?", (cid,)).fetchone()
    if c is None or c["purge_at"]:   # purge_at: deleted forever, waiting out its Undo time
        raise HTTPException(404, "That talk isn't here any more (deleted for good, or the link is wrong)")
    return c


def _md(text: str, title: str, fmt: str = "md") -> Response:
    """A file download (.md or .pdf, made on the M14, saved on Brian's device). `attachment` = always a download."""
    body, kind = (export.to_pdf(text, title), "application/pdf") if fmt == "pdf" else (text, "text/markdown; charset=utf-8")
    return Response(body, media_type=kind,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(export.filename(title, fmt))}"})


EXPORT_MAX = 100   # conversations per list export


def _fmt(fmt: str) -> str:
    if fmt not in ("md", "pdf"):
        raise HTTPException(404, "Exports are .md or .pdf")
    return fmt


@router.post("/conversations/{cid}/tags")
def conversation_tag_add(request: Request, cid: int, name: str = Form(...), conn: sqlite3.Connection = Conn):
    get_conversation(conn, cid)
    for n in name.split(","):   # "budget, venue" adds both
        tags_svc.add(conn, cid, n)
    return back(request, f"/conversations/{cid}")


@router.post("/conversations/{cid}/tags/{tid}/remove")
def conversation_tag_remove(request: Request, cid: int, tid: int, conn: sqlite3.Connection = Conn):
    t = conn.execute("SELECT name FROM tag WHERE id = ?", (tid,)).fetchone()
    if not conn.execute("SELECT 1 FROM conversation_tag WHERE conversation_id = ? AND tag_id = ?", (cid, tid)).fetchone():
        return back(request, f"/conversations/{cid}")   # F75: removed already (a second tap): no second Undo of nothing
    with db.transaction(conn):
        if t is not None:   # U12 (Brian, 2026-11-25): Undo on every delete, tags included
            uid = undo.save(conn, "Tag removed", [])
            undo.removed(conn, uid, "tag", "id = ?", (tid,))
            undo.removed(conn, uid, "conversation_tag", "conversation_id = ? AND tag_id = ?", (cid, tid))
        tags_svc.remove(conn, cid, tid)
    return back(request, f"/conversations/{cid}")


@router.post("/conversations/{cid}/tags/{tid}/keep")
def conversation_tag_keep(request: Request, cid: int, tid: int, conn: sqlite3.Connection = Conn):
    tags_svc.keep(conn, cid, tid)
    return back(request, f"/conversations/{cid}")


@router.get("/conversations/export.{fmt}")
def conversations_export(request: Request, fmt: str, person: int | None = None, type: str | None = None, start: str | None = None,
                         end: str | None = None, order: str = "newest", transcript: int = 0, ids: str = "",
                         conn: sqlite3.Connection = Conn):
    """The Conversations list as filtered now, newest first by default; summaries only unless transcript=1. `ids`
    (Brian, 2026-11-20: Select › tick talks › Export) exports just the picked ones."""
    where, args = conv_where(request, person, type, start, end, 0)
    picked = _id_list(ids)[:EXPORT_MAX]
    if picked:
        where = ["c.deleted_at IS NULL", f"c.id IN ({','.join('?' * len(picked))})"]; args = picked
    ids = [r[0] for r in conn.execute(f"SELECT c.id FROM conversation c WHERE {' AND '.join(where)} ORDER BY "
                                      f"{CONV_ORDERS.get(order, CONV_ORDERS['newest'])[1]} LIMIT {EXPORT_MAX}", args)]
    body = "\n\n---\n\n".join(export.conversation_md(conn, i, transcript=bool(transcript)) for i in ids)
    return _md(f"# Scribe Bot export · {len(ids)} talk{'s' if len(ids) != 1 else ''}\n\n" + body, f"Scribe Bot {zone.today().isoformat()}", _fmt(fmt))


@router.get("/conversations/{cid}/export.{fmt}")
def conversation_export(cid: int, fmt: str, transcript: int = 1, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    return _md(export.conversation_md(conn, cid, transcript=bool(transcript)), c["title"], _fmt(fmt))


@router.get("/people/{pid}/export.{fmt}")
def person_export(pid: int, fmt: str, conn: sqlite3.Connection = Conn):
    p = conn.execute("SELECT name FROM person WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    return _md(export.person_md(conn, pid), p["name"], _fmt(fmt))


@router.post("/conversations/{cid}/opened")
def conversation_opened(cid: int, conn: sqlite3.Connection = Conn):
    """A prefetched talk page was actually shown: now it counts as opened."""
    with db.transaction(conn):
        conn.execute(f"UPDATE conversation SET opened_at = ? WHERE id = ? AND status IN {READABLE}", (db.now(), cid))
    return Response(status_code=204)


@router.get("/conversations/{cid}", response_class=HTMLResponse)
def conversation_page(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    unopened = False
    if c["status"] in READABLE and (c["opened_at"] is None or c["opened_at"] < c["updated_at"]):
        # its "New" badge goes and its Ready ping tidies itself (notify.tidy); no write on ordinary re-visits.
        # A prefetch (the phone loading it the moment a finger touches the row, 2026-11-22) isn't an open: the page
        # itself reports the open if it's actually shown (POST /conversations/{id}/opened).
        if "prefetch" in request.headers.get("sec-purpose", "") or request.headers.get("x-ahead"):   # or fast.js did
            unopened = True
        else:
            with db.transaction(conn):
                conn.execute("UPDATE conversation SET opened_at = ? WHERE id = ?", (db.now(), cid))
    if request.query_params.get("part") == "progress":   # the live card asks every 5 s; it doesn't need the whole page
        return render(request, "_conv_progress_part.html", "conversations", conn, processing=progress.latest_for_recording(conn, c["recording_id"]))
    speakers = speakers_of(conn, cid)
    name_of = {s["id"]: s["name"] for s in speakers}
    segments = [{**dict(r), "name": name_of.get(r["speaker_id"], "Unknown")} for r in conn.execute(
        "SELECT * FROM segment WHERE conversation_id = ? ORDER BY idx", (cid,))]
    line = "(SELECT idx FROM segment g WHERE g.id = x.source_segment_id) AS line"
    tasks = conn.execute(
        f"SELECT x.*, p.name AS owner_name, {line} FROM task x JOIN person p ON p.id = x.owner_person_id "
        "WHERE x.conversation_id = ? AND x.status != 'dropped' ORDER BY x.id", (cid,)).fetchall()
    decisions = conn.execute(
        f"SELECT x.*, {line} FROM decision x WHERE x.conversation_id = ? AND coalesce(x.rated, '') != 'wrong' ORDER BY x.id",
        (cid,)).fetchall()
    facts = conn.execute(
        f"SELECT x.*, coalesce(p.name, x.person_name, 'Unknown') AS who, {line} FROM person_fact x "
        "LEFT JOIN person p ON p.id = x.person_id WHERE x.conversation_id = ? AND coalesce(x.confirmed, 1) != 0 "
        "ORDER BY who, x.id", (cid,)).fetchall()
    grouped: dict[str, list] = {}
    for f in facts:
        grouped.setdefault(f["who"], []).append(f)
    rec = conn.execute("SELECT title FROM recording WHERE id = ?", (c["recording_id"],)).fetchone()
    has_audio = playable_audio(conn, cid) is not None
    mine = [t for t in tasks if t["owner_person_id"] == ME]
    theirs = [t for t in tasks if t["owner_person_id"] != ME]
    preview = None if not segments else extract.estimate_cost(conn, cid, ending_private=bool(c["private"]))
    processing = progress.latest_for_recording(conn, c["recording_id"])
    ai_calls = conn.execute(
        "SELECT model, count(*) AS calls, coalesce(sum(cost_usd), 0) AS cost, max(time) AS last FROM ledger_entry "
        "WHERE conversation_id = ? AND status = 'ok' GROUP BY model", (cid,)).fetchall()
    pace = talk.pace_by_speaker(conn, cid)
    parts = merge_svc.parts_of(conn, c["recording_id"])   # a merged talk: where each recording starts
    # Brian, 2026-11-21: a talk with no AI notes (Transcript only / Private) showed 5 empty headings. It now gets one
    # short card instead (topic words + how it starts); the headings come back if AI notes are made later.
    bare = (not c["summary"] and not mine and not theirs and not decisions and not facts and bool(segments)
            and c["status"] != "transcribing")
    topics = inbox_svc.quick_title(" ".join(x["text"] for x in segments), n=6) if bare else ""
    opening = inbox_svc.preview([{"speaker": "", "text": " ".join(x["text"] for x in segments[:60])}], chars=1400) if bare else ""
    part = request.query_params.get("part")
    return render(request, "_tx_part.html" if part == "lines" else "conversation.html", "conversations", conn, c=c, unopened=unopened, parts=parts, bare=bare, topics=topics, opening=opening,
                  tx_inline=request.query_params.get("tx") == "1",
                  tags=tags_svc.of(conn, cid), tag_names=tags_svc.names(conn), detail_pending=ai_jobs.detail_pending(conn, cid),
                  notes_view="detailed" if request.query_params.get("notes") == "detailed" else "short", person_colors=PERSON_COLORS, gone_on=gone_on(c["deleted_at"]),
                  speakers=speakers, segments=segments,
                  mine=mine, theirs=theirs, recording_title=rec["title"] if rec else None,
                  decisions=decisions, facts=grouped, n_facts=len(facts), takeaways=json.loads(c["takeaways"] or "[]"),
                  people=people(conn), has_audio=has_audio, preview=preview, rerun_pending=ai_jobs.pending_for(conn, cid), compare_pending=ai_jobs.compare_pending(conn, cid),
                  compare_ready=extract.compared(conn, cid) is not None, compare_model=model_label(extract.other_model(conn, cid)[1]),
                  compare_queued=request.query_params.get("compare") == "queued",
                  rerun_queued=request.query_params.get("rerun") == "queued", processing=processing, ai_calls=ai_calls,
                  speaking=(sp := talk.speaking(conn, cid)), speaking_tips=talk.tips(sp) if sp else [],
                  others_pace=[(s["name"], w) for s in speakers if s["person_id"] != ME
                               and (w := pace.get(s["id"]))])


@router.get("/conversations/{cid}/rerun/confirm", response_class=HTMLResponse)
def rerun_confirm(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    est = extract.estimate_cost(conn, cid, ending_private=bool(c["private"]))
    return confirm_page(request, conn, "conversations", heading="Re-run the AI on this talk?" if c["summary"] else "Summarize this talk?", cost=est["cost_usd_est"],
                        model=est["model"], tokens=est["tokens_in_est"], blocked=est["blocked"],
                        detail="Sends the transcript text (never the audio). Edits you already made are kept.",
                        action=f"/conversations/{cid}/rerun", cancel=f"/conversations/{cid}")


@router.post("/conversations/{cid}/rerun")
def rerun_ai(request: Request, cid: int, confirm: str = Form(""), end_private: str = Form(""),
             conn: sqlite3.Connection = Conn):
    """Re-run AI, only from the confirm step (Brian saw the cost), so the run counts as approved. A Private conversation
    runs only from its own confirm step, which ends Private first (the AI never runs on a Private one)."""
    c = get_conversation(conn, cid)
    if not confirmed(confirm):
        return RedirectResponse(f"/conversations/{cid}/rerun/confirm", status_code=303)
    if stop := demo_stop(request, "ai", f"/conversations/{cid}"):
        return stop
    if c["private"]:
        if end_private != "1":
            raise HTTPException(400, "Private talks go to the AI only after you end Private on the confirm step")
        with db.transaction(conn):
            conn.execute("UPDATE conversation SET private = 0, updated_at = ? WHERE id = ?", (db.now(), cid))
            if c["recording_id"]:
                conn.execute("UPDATE recording SET private = 0 WHERE id = ?", (c["recording_id"],))
    ai_jobs.queue_rerun(conn, cid, approved=True)
    return RedirectResponse(f"/conversations/{cid}?rerun=queued", status_code=303)


# ---------- Short / Detailed notes (Brian, 2026-11-20) ----------

@router.get("/conversations/{cid}/detail/confirm", response_class=HTMLResponse)
def detail_confirm(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    est = extract.detail_estimate(conn, cid)
    return confirm_page(request, conn, "conversations", heading="Make detailed notes?", cost=est["cost_usd"],
                        model=est["model"], tokens=est["tokens_in"],
                        blocked=f"private: stays on {machine_label()}" if c["private"] else None,
                        detail="A longer version by topic: what was said, reasons, numbers, open questions. Sends the "
                               "transcript text (never the audio). The short notes stay as they are.",
                        action=f"/conversations/{cid}/detail", cancel=f"/conversations/{cid}")


@router.post("/conversations/{cid}/detail")
def detail_make(request: Request, cid: int, confirm: str = Form(""), conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    if not confirmed(confirm):
        return RedirectResponse(f"/conversations/{cid}/detail/confirm", status_code=303)
    if stop := demo_stop(request, "ai", f"/conversations/{cid}"):
        return stop
    if c["private"]:
        raise HTTPException(400, f"Private talks stay on {machine_label()}")
    ai_jobs.queue_detail(conn, cid)
    return RedirectResponse(f"/conversations/{cid}?notes=detailed", status_code=303)


# ---------- Compare with the other model (Brian, 2026-11-19) ----------

@router.get("/conversations/{cid}/compare/confirm", response_class=HTMLResponse)
def compare_confirm(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    est = extract.compare_estimate(conn, cid)
    return confirm_page(request, conn, "conversations", heading=f"Compare with {model_label(est['model'])}?",
                        cost=est["cost_usd"], model=est["model"], tokens=est["tokens_in"],
                        blocked=f"private: stays on {machine_label()}" if c["private"] else None,
                        detail="Runs only the AI step again on this transcript (no audio work). Your current notes stay "
                               "until you pick which version to keep.",
                        action=f"/conversations/{cid}/compare", cancel=f"/conversations/{cid}")


@router.post("/conversations/{cid}/compare")
def compare_ai(request: Request, cid: int, confirm: str = Form(""), conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    if not confirmed(confirm):
        return RedirectResponse(f"/conversations/{cid}/compare/confirm", status_code=303)
    if stop := demo_stop(request, "ai", f"/conversations/{cid}"):
        return stop
    if c["private"]:
        raise HTTPException(400, "Private talks never go to the AI")
    ai_jobs.queue_compare(conn, cid)
    return RedirectResponse(f"/conversations/{cid}?compare=queued", status_code=303)


@router.get("/conversations/{cid}/compare", response_class=HTMLResponse)
def compare_page(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    c = get_conversation(conn, cid)
    other = extract.compared(conn, cid)
    if not other:
        return RedirectResponse(f"/conversations/{cid}", status_code=303)
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM person")}
    current = {
        "by": c["processed_by"], "title": c["title"], "summary": c["summary"],
        "tasks": [(t["title"], names.get(t["owner_person_id"], "")) for t in conn.execute(
            "SELECT title, owner_person_id FROM task WHERE conversation_id = ? AND status != 'dropped' ORDER BY id", (cid,))],
        "decisions": [r[0] for r in conn.execute("SELECT text FROM decision WHERE conversation_id = ? ORDER BY id", (cid,))],
        "facts": [(r[0], r[1]) for r in conn.execute(
            "SELECT coalesce(p.name, x.person_name, 'Unknown'), x.value FROM person_fact x LEFT JOIN person p ON p.id = x.person_id "
            "WHERE x.conversation_id = ? ORDER BY x.id", (cid,))]}
    d = other["data"]
    alt = {"by": other["by"], "title": d.get("title"), "summary": d["summary"],
           "tasks": [(t["title"], t.get("owner") or "") for t in d["tasks"] + d["waiting_on"]],
           "decisions": [x["text"] for x in d["decisions"]], "facts": [(f["person"], f["fact"]) for f in d["people_facts"]]}
    cost = conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM ledger_entry WHERE conversation_id = ? AND status = 'ok' "
                        "AND model = ?", (cid, (c["processed_by"] or "").rsplit(":", 1)[-1])).fetchone()[0]
    return render(request, "compare.html", "conversations", conn, c=c, versions=[
        {"key": "current", "label": ai_label(current["by"]) or "Current", "note": "Now in use", "cost": cost, **current},
        {"key": "other", "label": ai_label(alt["by"]), "note": "New, not used yet", "cost": other["cost_usd"], **alt}])


@router.post("/conversations/{cid}/compare/keep")
def compare_keep(cid: int, which: str = Form(...), conn: sqlite3.Connection = Conn):
    get_conversation(conn, cid)
    if which not in ("current", "other"):
        raise HTTPException(400, "Pick current or other")
    extract.keep_compared(conn, cid, which)
    return RedirectResponse(f"/conversations/{cid}", status_code=303)


@router.post("/conversations/{cid}/summary")
def edit_summary(request: Request, cid: int, title: str | None = Form(None), summary: str | None = Form(None),
                 takeaways: str | None = Form(None), conn: sqlite3.Connection = Conn):
    """Fix the title, summary or key points in place, one field at a time (key points: one per line).
    Fields not sent stay as they are. What he typed stays when the AI runs again (H3)."""
    c = get_conversation(conn, cid)
    if title is not None and not title.strip():
        raise HTTPException(400, "A title is needed")
    points = None if takeaways is None else [
        x for ln in takeaways.splitlines() if (x := re.sub(r"^(?:[-•*]+(?:\s+|$)|•)+", "", ln.strip()).strip())]   # "-5% growth" keeps its minus
    label = "Renamed the talk" if title is not None and summary is None and takeaways is None else "Edited the summary"
    with db.transaction(conn):
        undo.save(conn, label, [("conversation", cid)])
        conn.execute("UPDATE conversation SET title = ?, summary = ?, takeaways = ?, updated_at = ? WHERE id = ?",
                     (title.strip() if title is not None else c["title"],
                      (summary.strip() or None) if summary is not None else c["summary"],
                      json.dumps(points) if points is not None else c["takeaways"], db.now(), cid))
        if summary is not None or points is not None:   # H3: his words stay when the AI runs again
            conn.execute("UPDATE conversation SET summary_chosen = (coalesce(summary, '') != '') WHERE id = ?", (cid,))
        if title is not None and title.strip() != c["title"]:   # Q5: your own name wins; a long one is shortened again by the AI
            conn.execute("UPDATE conversation SET title_chosen = 1, short_title = ? WHERE id = ?",
                         (title.strip() if len(title.strip()) <= 40 else None, cid))
        extract.reindex_ai_text(conn, cid)
    return back(request, f"/conversations/{cid}")


@router.post("/conversations/{cid}/type")
def set_type(request: Request, cid: int, type: str = Form(...), conn: sqlite3.Connection = Conn):
    """F6: the meeting type picks the summary template for the next AI run (nothing re-runs by itself)."""
    if type not in prompts.MEETING_TYPES:
        raise HTTPException(400, "unknown meeting type")
    get_conversation(conn, cid)
    conn.execute("UPDATE conversation SET type = ?, type_chosen = 1, updated_at = ? WHERE id = ?", (type, db.now(), cid))
    return back(request, f"/conversations/{cid}")


@router.post("/settings/templates/{kind}")
def save_template(request: Request, kind: str, text: str = Form(""), reset: str = Form(""), conn: sqlite3.Connection = Conn):
    if kind not in prompts.MEETING_TYPES:
        raise HTTPException(404)
    if reset or text.strip() == prompts.TEMPLATES[kind]:
        conn.execute("DELETE FROM setting WHERE key = ?", (f"template:{kind}",))
    else:
        set_setting(conn, f"template:{kind}", text.strip())
    return RedirectResponse("/settings/templates", status_code=303)


@router.post("/conversations/{cid}/area")
def set_area(request: Request, cid: int, area: str = Form(...), conn: sqlite3.Connection = Conn):
    if area not in ("work", "personal", "school", "other"):
        raise HTTPException(400, "area must be work or personal")
    get_conversation(conn, cid)
    with db.transaction(conn):
        conn.execute("UPDATE conversation SET area = ?, area_confidence = 1, updated_at = ? WHERE id = ?", (area, db.now(), cid))
        conn.execute("UPDATE task SET area = ? WHERE conversation_id = ?", (area, cid))
    return back(request, f"/conversations/{cid}")


@router.post("/conversations/{cid}/delete")
def trash_conversation(cid: int, conn: sqlite3.Connection = Conn):
    """Trash: the conversation and everything from it (tasks, notes, review items) are hidden until restored, or
    removed for good after TRASH_DAYS. Undo works like any other change."""
    get_conversation(conn, cid)   # 404 if missing
    with db.transaction(conn):
        undo.save(conn, "Moved to Trash", [("conversation", cid)])   # Brian, 2026-11-22: the title made it "Moved…"
        # F118: a second tap (double tap, or the other device) leaves the first time alone, so it changes nothing
        conn.execute("UPDATE conversation SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                     (db.now(), db.now(), cid))
    return RedirectResponse("/conversations", status_code=303)


@router.get("/talks-bulk/ai", response_class=HTMLResponse)
def talks_bulk_ai_confirm(request: Request, ids: str = "", conn: sqlite3.Connection = Conn):
    """Talks › Select › AI notes (Brian, 2026-11-22): one confirm with the total cost. Talks that already have AI notes
    are left out (no paying twice)."""
    todo, have = [], 0
    for cid in _talk_ids(ids):
        c = conn.execute("SELECT summary FROM conversation WHERE id = ? AND deleted_at IS NULL", (cid,)).fetchone()
        if c is None:
            continue
        if c["summary"]:
            have += 1
        else:
            todo.append(cid)
    ests = [extract.estimate_cost(conn, cid) for cid in todo]
    n = len(todo)
    return confirm_page(request, conn, "conversations", heading=f"Summarize {n} talk{'s' if n != 1 else ''}?",
                        cost=sum(e["cost_usd_est"] or 0 for e in ests), model=ests[0]["model"] if ests else None,
                        tokens=sum(e["tokens_in_est"] or 0 for e in ests) or None,
                        blocked=None if n else "all of these already have AI notes",
                        detail="Sends each transcript's text (never the audio)."
                               + (f" {have} already ha{'ve' if have != 1 else 's'} AI notes and {'are' if have != 1 else 'is'} left out." if have else ""),
                        action="/talks-bulk", cancel="/conversations", fields={"ids": ",".join(map(str, todo)), "what": "ai"})


@router.post("/talks-bulk")
def talks_bulk(request: Request, ids: str = Form(...), what: str = Form(...), confirm: str = Form(""),
               conn: sqlite3.Connection = Conn):
    """Talks › Select › Delete or AI notes for several at once. Delete is one Undo; AI notes only from the confirm step."""
    cids = [cid for cid in _talk_ids(ids)
            if conn.execute("SELECT 1 FROM conversation WHERE id = ? AND deleted_at IS NULL", (cid,)).fetchone()]
    if what == "trash":
        with db.transaction(conn):
            undo.save(conn, f"Moved {len(cids)} talk{'s' if len(cids) != 1 else ''} to Trash", [("conversation", c) for c in cids])
            for cid in cids:
                conn.execute("UPDATE conversation SET deleted_at = ?, updated_at = ? WHERE id = ?", (db.now(), db.now(), cid))
        return RedirectResponse("/conversations", status_code=303)
    if what == "merge":
        if stop := demo_stop(request, "audio", "/conversations"):
            return stop
        try:
            new = merge_svc.merge_talks(conn, request.app.state.cfg, cids)
        except merge_svc.MergeError as e:
            raise HTTPException(400, str(e))
        return RedirectResponse(f"/conversations/{new}?merged={len(cids)}", status_code=303)
    if what == "ai":
        if not confirmed(confirm):
            return RedirectResponse(f"/talks-bulk/ai?ids={','.join(map(str, cids))}", status_code=303)
        if stop := demo_stop(request, "ai", "/conversations"):
            return stop
        for cid in cids:
            ai_jobs.queue_rerun(conn, cid, approved=True)
        return RedirectResponse("/conversations?note=summarizing", status_code=303)
    raise HTTPException(400, "Pick Summarize, Merge or Delete")


@router.post("/conversations/{cid}/restore")
def restore_conversation(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    """Trash › Restore. Undo puts it back in Trash (2026-11-25)."""
    c = get_conversation(conn, cid)
    if c["deleted_at"]:
        with db.transaction(conn):
            undo.save(conn, "Restored", [("conversation", cid)])
            conn.execute("UPDATE conversation SET deleted_at = NULL, updated_at = ? WHERE id = ?", (db.now(), cid))
    return back(request, f"/conversations/{cid}")


def audio_file(request: Request, path: str | None) -> FileResponse:
    """Only files inside the data folder, and only ones the database points to (no paths from the browser)."""
    if not path:
        raise HTTPException(404, "No audio")
    root = request.app.state.cfg.data_dir.resolve()
    p = Path(path).expanduser().resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise HTTPException(404, "No audio")
    # Kept in this device's cache for a day (Brian, 2026-11-21: audio was slow to start; "no-store" made the phone fetch
    # the start of the file again on every visit). "private" = only Brian's own browser keeps it, never a shared cache.
    return FileResponse(p, media_type=AUDIO_TYPES.get(p.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": "private, max-age=86400"})


def playable_audio(conn: sqlite3.Connection, cid: int) -> str | None:
    """The file a talk plays: the original while it's kept (30 days, D8), then the archive copy. Only formats browsers
    can play, and only a file that's there (R5-15: the player showed for a talk whose audio was gone, and ▶ and every
    timestamp did nothing). The talk page and the audio route both ask this, so they always agree.
    T09 (Brian, 2026-11-28: tapping a line on the Pixel jumped but never played, then the app hung): the archive copy
    comes FIRST. It is about half the size and always has its index at the start; half the phone originals keep it
    at the END, so a jump had to fetch the file's tail first over a slow link (and WAVs are bigger still)."""
    row = conn.execute("SELECT r.archive_path, r.vault_path FROM conversation c JOIN recording r ON r.id = c.recording_id "
                       "WHERE c.id = ?", (cid,)).fetchone()
    return next((p for p in (row or []) if p and Path(p).suffix.lower() in AUDIO_TYPES and Path(p).is_file()), None)


@router.get("/audio/conversation/{cid}")
def conversation_audio(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    return audio_file(request, playable_audio(conn, cid))


@router.get("/audio/speaker/{sid}")
def speaker_clip(request: Request, sid: int, conn: sqlite3.Connection = Conn):
    row = conn.execute("SELECT clip_path FROM speaker WHERE id = ?", (sid,)).fetchone()
    return audio_file(request, row[0] if row else None)


@router.post("/speakers/{sid}/name")
def name_speaker(request: Request, sid: int, person_id: OptId = None, new_name: str = Form(""), special: str = Form(""),
                 conn: sqlite3.Connection = Conn):
    """Name a speaker once; the M2 pipeline then learns their voiceprint so they're recognised next time.
    special: "not" = "Not <name>" (back to its own Speaker N), "idk" = "Don't know" (stop asking) (Brian, 2026-11-22)."""
    sp = conn.execute("SELECT * FROM speaker WHERE id = ?", (sid,)).fetchone()
    if sp is None:
        raise HTTPException(404, "That speaker isn't here any more")
    if special == "not" and not new_name.strip():
        return unassign_speaker(request, sid, conn)
    if special == "idk" and not new_name.strip():
        return speaker_unknown(request, sid, conn)
    if special == "idk_rest" and not new_name.strip():   # B11: "Don't know: this one and the rest"
        cid = conn.execute("SELECT conversation_id FROM speaker WHERE id = ?", (sid,)).fetchone()[0]
        return speakers_unknown_rest(request, cid, conn)
    cid, uid = sp["conversation_id"], None
    with db.transaction(conn):
        new = typed_new(conn, new_name)
        person_id = person_from_form(conn, person_id, new_name)
        if sp["person_id"] not in (None, person_id):   # M2: they were called someone else
            uid = undo.save(conn, "Changed who's speaking", _named_rows(conn, sid, cid))
            if new:
                undo.created(conn, uid, "person", person_id)
            _take_name_off(request, conn, sp, uid)
            undo.voiceprint(conn, uid, person_id)
        elif sp["person_id"] is None:   # the first name can be the wrong one too (Brian, 2027-01-01)
            uid = undo.save(conn, "Named a voice", _named_rows(conn, sid, cid))
            undo.add(conn, uid, [("review_item", r[0]) for r in conn.execute(
                "SELECT id FROM review_item WHERE kind = 'speaker' AND ref_id = ? AND status = 'open'", (sid,))])
            if new:
                undo.created(conn, uid, "person", person_id)
            for r in conn.execute("SELECT id FROM person WHERE stands_for_speaker = ? AND id != ?", (sid, person_id)).fetchall():
                undo.add(conn, uid, people_svc.merge_undo_rows(conn, r[0], person_id))   # its "Speaker N" row is folded into the person below
                undo.removed(conn, uid, "person", "id = ?", (r[0],))
            undo.voiceprint(conn, uid, person_id)
        conn.execute("UPDATE speaker SET person_id = ?, confirmed = 1, unknown = 0 WHERE id = ?", (person_id, sid))
        conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'speaker' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), sid))
    if not (sp["confirmed"] and sp["person_id"] == person_id):   # M2: the same name again must not count the voice twice
        identify.enroll(conn, sid, person_id, cfg=request.app.state.cfg)  # adds their voice to the voiceprint
    merge_same_person(conn, cid, sid, person_id, uid)
    extract.relabel_speakers(conn, cid)
    merged = conn.execute("SELECT 1 FROM conversation c JOIN recording r ON r.id = c.recording_id WHERE c.id = ? AND r.source = 'merge'", (cid,)).fetchone()
    unlearned = merged and identify.speaker_embedding(conn, sid, request.app.state.cfg) is None
    return back(request, "/review", note="voice-merged" if unlearned else None)


def _named_rows(conn: sqlite3.Connection, sid: int, cid: int) -> list[tuple[str, int]]:
    """Every row that taking a name off a speaker can change: the names in this talk's AI text and who owns what.
    (All of the talk's tasks, decisions and notes: the name can be in the text of any of them.)"""
    return [("speaker", sid), ("conversation", cid),
            *((t, r[0]) for t in ("task", "decision", "person_fact")
              for r in conn.execute(f"SELECT id FROM {t} WHERE conversation_id = ?", (cid,)))]


def _take_name_off(request: Request, conn: sqlite3.Connection, sp: sqlite3.Row, uid: int) -> None:
    """The speaker is unnamed again: the voice leaves that person's voiceprint (so it stops matching) and their name
    leaves this talk's summary, tasks and notes (Brian, 2026-11-23). The caller holds the transaction and the undo."""
    # A voice folded into this one (merge_same_person) has no lines but still has the name: it kept the name in the notes
    twins = conn.execute("SELECT * FROM speaker s WHERE conversation_id = ? AND person_id = ? AND id != ? AND NOT EXISTS "
                         "(SELECT 1 FROM segment g WHERE g.speaker_id = s.id)", (sp["conversation_id"], sp["person_id"], sp["id"])).fetchall()
    undo.add(conn, uid, [("speaker", t["id"]) for t in twins])
    learned = [v["id"] for v in (sp, *twins) if v["person_id"] and v["confirmed"]]   # an automatic match was never added to the voiceprint
    if learned:
        undo.voiceprint(conn, uid, sp["person_id"])
    for vid in learned:
        identify.unenroll(conn, vid, sp["person_id"], cfg=request.app.state.cfg)
    for v in (sp, *twins):
        conn.execute("UPDATE speaker SET person_id = NULL, confirmed = 0, match_score = NULL, unknown = 0 WHERE id = ?", (v["id"],))
    if sp["person_id"]:
        extract.unname_in_text(conn, sp["id"], sp["person_id"])


def merge_same_person(conn: sqlite3.Connection, cid: int, sid: int, person_id: int | None, uid: int | None = None) -> int | None:
    """Naming a speaker as someone who already has a speaker in this conversation folds this one into theirs: one
    chip, one color, combined talk time (Brian, 2026-11-20: two "Alex" chips in different colors). Undo splits them.
    uid: the undo of the naming itself, so one Undo takes back both."""
    if not person_id:
        return None
    other = conn.execute("SELECT id FROM speaker WHERE conversation_id = ? AND person_id = ? AND id != ? ORDER BY "
                         "(SELECT min(idx) FROM segment g WHERE g.speaker_id = speaker.id) IS NULL, "
                         "(SELECT min(idx) FROM segment g WHERE g.speaker_id = speaker.id) LIMIT 1",
                         (cid, person_id, sid)).fetchone()
    if other is None:
        return None
    into = other[0]
    sp = conn.execute("SELECT talk_seconds FROM speaker WHERE id = ?", (sid,)).fetchone()
    with db.transaction(conn):
        rows = [("speaker", sid), ("speaker", into),
                *(("segment", r[0]) for r in conn.execute("SELECT id FROM segment WHERE speaker_id = ?", (sid,)))]
        undo.add(conn, uid, rows) if uid else undo.save(conn, "Merged two speakers named the same", rows)
        conn.execute("UPDATE segment SET speaker_id = ? WHERE speaker_id = ?", (into, sid))
        conn.execute("UPDATE speaker SET talk_seconds = coalesce(talk_seconds, 0) + ? WHERE id = ?",
                     (sp["talk_seconds"] or 0, into))
        conn.execute("UPDATE speaker SET talk_seconds = 0 WHERE id = ?", (sid,))
    return into


@router.post("/speakers/{sid}/unassign")
def unassign_speaker(request: Request, sid: int, conn: sqlite3.Connection = Conn):
    """"This isn't X": the speaker goes back to unnamed (and back into Review) so Brian can name them again. Undo (10
    minutes, 2026-11-25) puts the name back everywhere: the line names, the AI notes, tasks, notes and the voiceprint."""
    sp = conn.execute("SELECT * FROM speaker WHERE id = ?", (sid,)).fetchone()
    if sp is None:
        raise HTTPException(404, "That speaker isn't here any more")
    cid = sp["conversation_id"]
    with db.transaction(conn):
        uid = undo.save(conn, "Name taken off", _named_rows(conn, sid, cid))
        stand_in = conn.execute("SELECT id FROM person WHERE stands_for_speaker = ?", (sid,)).fetchone()
        _take_name_off(request, conn, sp, uid)
        if not stand_in and (made := conn.execute("SELECT id FROM person WHERE stands_for_speaker = ?", (sid,)).fetchone()):
            undo.created(conn, uid, "person", made[0])   # the "Speaker N" stand-in their tasks moved to
        if not conn.execute("SELECT 1 FROM review_item WHERE kind = 'speaker' AND ref_id = ? AND status = 'open'",
                            (sid,)).fetchone():
            undo.created(conn, uid, "review_item", conn.execute(
                "INSERT INTO review_item (kind, conversation_id, ref_id, payload, created_at) VALUES ('speaker', ?, ?, ?, ?)",
                (cid, sid, json.dumps({"clip": sp["clip_path"]}), db.now())).lastrowid)
    return back(request, f"/conversations/{cid}")


def _close_speaker_reviews(conn: sqlite3.Connection, sids: list[int]) -> None:
    for sid in sids:
        conn.execute("UPDATE review_item SET status = 'dismissed', resolved_at = ? WHERE kind = 'speaker' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), sid))


@router.post("/speakers/{sid}/unknown")
def speaker_unknown(request: Request, sid: int, conn: sqlite3.Connection = Conn):
    """"Don't know" (Brian, 2026-11-22): stays "Speaker N", no longer asked about anywhere. Naming them later still works."""
    sp = conn.execute("SELECT conversation_id FROM speaker WHERE id = ?", (sid,)).fetchone()
    if sp is None:
        raise HTTPException(404, "That speaker isn't here any more")
    with db.transaction(conn):
        undo.save(conn, "Marked as don't know", [("speaker", sid), *(("review_item", r[0]) for r in conn.execute(
            "SELECT id FROM review_item WHERE kind = 'speaker' AND ref_id = ? AND status = 'open'", (sid,)))])
        conn.execute("UPDATE speaker SET unknown = 1 WHERE id = ? AND person_id IS NULL", (sid,))
        _close_speaker_reviews(conn, [sid])
    return back(request, f"/conversations/{sp['conversation_id']}")


@router.post("/conversations/{cid}/speakers-unknown")
def speakers_unknown_rest(request: Request, cid: int, conn: sqlite3.Connection = Conn):
    """"Don't know the rest" for big group talks: every speaker still unnamed in this talk stops being asked about."""
    sids = [r[0] for r in conn.execute("SELECT id FROM speaker WHERE conversation_id = ? AND person_id IS NULL AND unknown = 0", (cid,))]
    if sids:
        with db.transaction(conn):
            undo.save(conn, f"{len(sids)} marked as don't know", [*(("speaker", i) for i in sids), *(("review_item", r[0]) for r in conn.execute(
                f"SELECT id FROM review_item WHERE kind = 'speaker' AND status = 'open' AND ref_id IN ({','.join('?' * len(sids))})", sids))])
            conn.execute(f"UPDATE speaker SET unknown = 1 WHERE id IN ({','.join('?' * len(sids))})", sids)
            _close_speaker_reviews(conn, sids)
    return back(request, f"/conversations/{cid}")




@router.post("/speakers/{sid}/fold")
def fold_speaker(request: Request, sid: int, into: int = Form(...), conn: sqlite3.Connection = Conn):
    """"Part of someone else": all of this speaker's lines (and talk time) move to another speaker in the same
    conversation. Voiceprints are untouched (a short piece is too little audio to learn from). Undo restores it."""
    sp = conn.execute("SELECT * FROM speaker WHERE id = ?", (sid,)).fetchone()
    if sp is None or into == sid or not conn.execute("SELECT 1 FROM speaker WHERE id = ? AND conversation_id = ?",
                                                     (into, sp["conversation_id"])).fetchone():
        raise HTTPException(400, "Pick another speaker from this talk")
    cid = sp["conversation_id"]
    with db.transaction(conn):
        undo.save(conn, "Moved a short speaker's lines",
                  [("speaker", sid), ("speaker", into),
                   *(("segment", r[0]) for r in conn.execute("SELECT id FROM segment WHERE speaker_id = ?", (sid,))),
                   *(("review_item", r[0]) for r in conn.execute(
                       "SELECT id FROM review_item WHERE kind = 'speaker' AND ref_id = ? AND status = 'open'", (sid,)))])
        conn.execute("UPDATE segment SET speaker_id = ? WHERE speaker_id = ?", (into, sid))
        conn.execute("UPDATE speaker SET talk_seconds = talk_seconds + ? WHERE id = ?", (sp["talk_seconds"] or 0, into))
        conn.execute("UPDATE speaker SET talk_seconds = 0 WHERE id = ?", (sid,))
        conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'speaker' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), sid))
    return back(request, f"/conversations/{cid}")


@router.get("/segments/{seg_id}/edit", response_class=HTMLResponse)
def line_edit_panel(request: Request, seg_id: int, conn: sqlite3.Connection = Conn):
    """A line's ⋯ panel, loaded when first opened (keeps long transcripts light)."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    # a bare fragment (U12): none of the page frame's counts are needed for one panel
    return templates.TemplateResponse(request, "_line_edit.html", {"s": seg, "speakers": speakers_of(conn, seg["conversation_id"])})


@router.post("/segments/{seg_id}/speaker")
def line_speaker(request: Request, seg_id: int, speaker_id: OptId = None, new_name: str = Form(""),
                 ids: str = Form(""), conn: sqlite3.Connection = Conn):
    """Fix who said one line, or a block of lines in a row (`ids`, Brian 2026-11-20: tap the name, pick who). Only
    those lines move (and their talk time); voiceprints are untouched: a few lines are too little audio."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    cid = seg["conversation_id"]
    more = _ids(ids)   # F83: a line listed twice ("5,5") moved its talk time twice
    segs = [seg] + [r for r in (conn.execute("SELECT * FROM segment WHERE id = ? AND conversation_id = ?", (x, cid)).fetchone()
                                for x in more if x != seg_id) if r]
    before, lo, hi = _window(conn, segs)
    with db.transaction(conn):
        n = len(segs)
        uid = undo.save(conn, f"Changed who said line {seg['idx'] + 1}" if n == 1 else f"Changed who said {n} lines",
                        [*(("segment", g["id"]) for g in segs), *_voice_rows(conn, cid)])
        speaker_id = _speaker_from_form(conn, cid, uid, speaker_id, new_name)
        for g in segs:
            if speaker_id != g["speaker_id"]:
                secs = max(0.0, g["end_s"] - g["start_s"])
                conn.execute("UPDATE speaker SET talk_seconds = max(0, talk_seconds - ?) WHERE id = ?", (secs, g["speaker_id"]))
                conn.execute("UPDATE speaker SET talk_seconds = talk_seconds + ? WHERE id = ?", (secs, speaker_id))
                conn.execute("UPDATE segment SET speaker_id = ? WHERE id = ?", (speaker_id, g["id"]))
        _close_empty_voices(conn, cid)
    if _fast(request):
        return _fix_reply(conn, cid, before, lo, hi, uid)
    return back(request, f"/conversations/{cid}?tx=1#L{seg['idx']}")


def _voice_rows(conn: sqlite3.Connection, cid: int) -> list[tuple[str, int]]:
    """For Undo: a talk's voices and their open "who is this?" questions."""
    return [*(("speaker", r[0]) for r in conn.execute("SELECT id FROM speaker WHERE conversation_id = ?", (cid,))),
            *(("review_item", r[0]) for r in conn.execute(
                "SELECT id FROM review_item WHERE kind = 'speaker' AND conversation_id = ? AND status = 'open'", (cid,)))]


def _close_empty_voices(conn: sqlite3.Connection, cid: int) -> None:
    """Nobody left behind a voice whose last line moved: its "who is this?" is answered (2027-01-01)."""
    conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'speaker' AND conversation_id = ? "
                 "AND status = 'open' AND NOT EXISTS (SELECT 1 FROM segment g WHERE g.speaker_id = review_item.ref_id)", (db.now(), cid))


def _fast(request: Request) -> bool:
    """Fixes made by tapping send X-Fast: 1 and get back only the lines that changed (Brian, 2026-11-20: every fix
    reloaded the whole talk page, about 1 KB per line, and the phone rebuilt every word: far too slow)."""
    return request.headers.get("x-fast") == "1"


def _window(conn: sqlite3.Connection, segs: list) -> tuple[set[int], float, float]:
    """The lines a fix can touch (these lines and one either side) and their time span, read before the fix."""
    idxs = [g["idx"] for g in segs]
    cid = segs[0]["conversation_id"]
    rows = conn.execute("SELECT id, start_s, end_s FROM segment WHERE conversation_id = ? AND idx BETWEEN ? AND ?",
                        (cid, min(idxs) - 1, max(idxs) + 1)).fetchall()
    return {r["id"] for r in rows}, min(r["start_s"] for r in rows), max(r["end_s"] for r in rows)


def _fix_reply(conn: sqlite3.Connection, cid: int, before: set[int], lo: float, hi: float, uid: int) -> JSONResponse:
    rows = conn.execute("SELECT id, idx, start_s, end_s, speaker_id, text FROM segment WHERE conversation_id = ? "
                        "AND start_s BETWEEN ? AND ? ORDER BY idx", (cid, lo, hi)).fetchall()
    if uid:   # F75: a fix that changed nothing (a second tap) offers no Undo of its own
        undo.drop_noops(conn, [uid])
    u = conn.execute("SELECT id, label FROM undo_action WHERE id = ?", (uid,)).fetchone() if uid else None
    return JSONResponse({"lines": [dict(r) for r in rows], "removed": sorted(before - {r["id"] for r in rows}),
                         "speakers": [[x["id"], demo_names(x["name"]), x["color"]] for x in speakers_of(conn, cid)],
                         "undo": {"id": u["id"], "label": u["label"]} if u else None})


def _word_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """A selection grown to whole words (a half-selected word counts as selected)."""
    start, end = max(0, min(start, len(text))), max(0, min(end, len(text)))
    if start > end:
        start, end = end, start
    caret = start == end
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    if caret:
        return start, start
    while end < len(text) and not text[end].isspace():
        end += 1
    return start, end


REF_TABLES = undo.REF_TABLES   # rows that point at a transcript line (source_segment_id)


def _other_speaker(conn: sqlite3.Connection, cid: int, current: int | None) -> int | None:
    """In a two-person conversation, the other person (Brian, 2026-11-20: a fix in a 1:1 needs no picking)."""
    ids = [r[0] for r in conn.execute("SELECT DISTINCT speaker_id FROM segment WHERE conversation_id = ? "
                                      "AND speaker_id IS NOT NULL", (cid,))]
    others = [x for x in ids if x != current]
    return others[0] if len(ids) == 2 and len(others) == 1 else None


def _speaker_from_form(conn: sqlite3.Connection, cid: int, uid: int, speaker_id: int | None, new_name: str) -> int:
    if new_name.strip():
        new = typed_new(conn, new_name)
        pid = people_svc.find_or_create(conn, new_name)
        if new:
            undo.created(conn, uid, "person", pid)
        row = conn.execute("SELECT id FROM speaker WHERE conversation_id = ? AND person_id = ? ORDER BY id LIMIT 1",
                           (cid, pid)).fetchone()
        if row:
            return row["id"]
        sid = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, confirmed, talk_seconds) "
                           "VALUES (?, (SELECT coalesce(max(cluster), -1) + 1 FROM speaker WHERE conversation_id = ?), ?, 1, 0)",
                           (cid, cid, pid)).lastrowid
        undo.created(conn, uid, "speaker", sid)
        return sid
    if speaker_id and conn.execute("SELECT 1 FROM speaker WHERE id = ? AND conversation_id = ?", (speaker_id, cid)).fetchone():
        return speaker_id
    raise HTTPException(400, "Pick a speaker or type a name")


def _renumber(conn: sqlite3.Connection, cid: int) -> None:
    """Lines numbered 0, 1, 2... again in time order, after lines were added or joined."""
    ids = [r[0] for r in conn.execute("SELECT id FROM segment WHERE conversation_id = ? ORDER BY idx, start_s, id", (cid,))]
    conn.execute("UPDATE segment SET idx = -id WHERE conversation_id = ?", (cid,))
    conn.executemany("UPDATE segment SET idx = ? WHERE id = ?", list(enumerate(ids)))


def _merge_runs(conn: sqlite3.Connection, cid: int, lo: int, hi: int, any_line: bool = False) -> None:
    """Pieces of one original line that end up said by the same person, next to each other, become one line again
    (Brian, 2026-11-20: no "Brian: How / Brian: are you?" after a fix). Lines that were separate from the start stay
    separate (joining them made a second tap move too much); `any_line` (Join with line above) joins any two.
    Tasks, decisions and notes that pointed at a joined line point at the line it joined."""
    rows = conn.execute("SELECT * FROM segment WHERE conversation_id = ? AND idx BETWEEN ? AND ? ORDER BY idx", (cid, lo, hi)).fetchall()
    keep = None
    for r in rows:
        if keep is not None and r["speaker_id"] == keep["speaker_id"] and (any_line or
                (r["split_of"] or r["id"]) == (keep["split_of"] or keep["id"])):
            text = f"{keep['text']} {r['text']}".strip()
            conn.execute("UPDATE segment SET text = ?, end_s = max(end_s, ?) WHERE id = ?", (text, r["end_s"], keep["id"]))
            for t in REF_TABLES:
                conn.execute(f"UPDATE {t} SET source_segment_id = ? WHERE source_segment_id = ?", (keep["id"], r["id"]))
            conn.execute("DELETE FROM segment WHERE id = ?", (r["id"],))
            unindex(conn, "segment", r["id"])
            index(conn, "segment", keep["id"], cid, text)
            keep = conn.execute("SELECT * FROM segment WHERE id = ?", (keep["id"],)).fetchone()
        else:
            keep = r


def _reassign(conn: sqlite3.Connection, uid: int, seg: sqlite3.Row, a: int, b: int, new_sp: int) -> int:
    """Words a..b (by word number) of one line go to `new_sp`: the line splits into before / those words / after,
    times split by share of characters, talk time follows; then same-speaker neighbours join up. Returns the
    line number to show afterwards."""
    cid, words = seg["conversation_id"], seg["text"].split()
    a, b = max(0, min(a, len(words))), max(0, min(b, len(words)))
    pieces = [(" ".join(words[:a]), seg["speaker_id"]), (" ".join(words[a:b]), new_sp), (" ".join(words[b:]), seg["speaker_id"])]
    pieces = [(t, w) for t, w in pieces if t]
    total = sum(len(t) for t, _ in pieces) or 1
    dur, t0 = max(0.0, seg["end_s"] - seg["start_s"]), seg["start_s"]
    conn.execute("UPDATE segment SET idx = idx + ? WHERE conversation_id = ? AND idx > ?", (10_000_000, cid, seg["idx"]))
    for i, (t, who) in enumerate(pieces):
        t1 = seg["end_s"] if i == len(pieces) - 1 else round(t0 + dur * len(t) / total, 2)
        if i == 0:
            conn.execute("UPDATE segment SET text = ?, end_s = ?, speaker_id = ? WHERE id = ?", (t, t1, who, seg["id"]))
            index(conn, "segment", seg["id"], cid, t)
        else:
            rid = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text, confidence, split_of) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (cid, seg["idx"] + i, t0, t1, who, t, seg["confidence"],
                                                                   seg["split_of"] or seg["id"])).lastrowid
            index(conn, "segment", rid, cid, t)
        if who != seg["speaker_id"]:
            conn.execute("UPDATE speaker SET talk_seconds = max(0, coalesce(talk_seconds, 0) - ?) WHERE id = ?", (t1 - t0, seg["speaker_id"]))
            conn.execute("UPDATE speaker SET talk_seconds = coalesce(talk_seconds, 0) + ? WHERE id = ?", (t1 - t0, who))
        t0 = t1
    _renumber(conn, cid)
    _merge_runs(conn, cid, seg["idx"] - 1, seg["idx"] + len(pieces))
    _renumber(conn, cid)
    t_moved = seg["start_s"] + dur * len(" ".join(words[:a])) / total   # where the moved words start
    at = conn.execute("SELECT idx FROM segment WHERE conversation_id = ? AND start_s <= ? ORDER BY start_s DESC, idx DESC LIMIT 1",
                      (cid, t_moved + 0.001)).fetchone()
    return at["idx"] if at else seg["idx"]


@router.post("/segments/{seg_id}/flip")
def line_flip(request: Request, seg_id: int, at: int = Form(...), end: int | None = Form(None),
              speaker_id: OptId = None, new_name: str = Form(""), conn: sqlite3.Connection = Conn):
    """Fix mode (Brian, 2026-11-20, replaces long-press selecting on the phone): tap the first word someone else
    said. Words `at` to the end of the line (or to `end`) go to that speaker: in a 1:1 the other person, otherwise
    the one picked. Same-speaker neighbours join up. No AI; Undo restores the whole transcript."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    cid = seg["conversation_id"]
    before, lo, hi = _window(conn, [seg])
    with db.transaction(conn):
        uid = undo.save(conn, f"Fixed who said line {seg['idx'] + 1}", _voice_rows(conn, cid))
        undo.transcript(conn, uid, cid)
        if speaker_id or new_name.strip():
            sp = _speaker_from_form(conn, cid, uid, speaker_id, new_name)
        else:
            sp = _other_speaker(conn, cid, seg["speaker_id"])
            if sp is None:
                raise HTTPException(400, "Pick who said it")
        n = len(seg["text"].split())
        idx = _reassign(conn, uid, seg, at, n if end is None else end, sp)
        _close_empty_voices(conn, cid)
    if _fast(request):
        return _fix_reply(conn, cid, before, lo, hi, uid)
    return RedirectResponse(f"/conversations/{cid}?tx=1#L{idx}", status_code=303)


@router.post("/segments/{seg_id}/split")
def line_split(request: Request, seg_id: int, start: int = Form(...), end: int = Form(...),
               speaker_id: OptId = None, new_name: str = Form(""), conn: sqlite3.Connection = Conn):
    """With a mouse (speaker fix A, 2026-11-20): select words, then "Split here" (they become their own line) or
    "Who said this?" (they also move to a speaker). Same-speaker neighbours join up afterwards."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    cid, text = seg["conversation_id"], seg["text"]
    a, b = _word_bounds(text, start, end)
    wa, wb = len(text[:a].split()), len(text[:b].split())
    wants = bool(speaker_id) or bool(new_name.strip())
    if a == b:
        wb = len(text.split())
    if not wants and (wa == 0 and wb == len(text.split())):
        return RedirectResponse(f"/conversations/{cid}?tx=1#L{seg['idx']}", status_code=303)
    before, lo, hi = _window(conn, [seg])
    with db.transaction(conn):
        uid = undo.save(conn, f"Split line {seg['idx'] + 1}", _voice_rows(conn, cid))
        undo.transcript(conn, uid, cid)
        sp = _speaker_from_form(conn, cid, uid, speaker_id, new_name) if wants else seg["speaker_id"]
        if wants:
            idx = _reassign(conn, uid, seg, wa, wb, sp)
            _close_empty_voices(conn, cid)
        else:   # a plain split keeps the speaker, so no joining up afterwards
            words = text.split()
            pieces = [p for p in (" ".join(words[:wa]), " ".join(words[wa:wb]), " ".join(words[wb:])) if p]
            total = sum(map(len, pieces)) or 1
            dur, t0 = max(0.0, seg["end_s"] - seg["start_s"]), seg["start_s"]
            conn.execute("UPDATE segment SET idx = idx + ? WHERE conversation_id = ? AND idx > ?", (10_000_000, cid, seg["idx"]))
            for i, t in enumerate(pieces):
                t1 = seg["end_s"] if i == len(pieces) - 1 else round(t0 + dur * len(t) / total, 2)
                if i == 0:
                    conn.execute("UPDATE segment SET text = ?, end_s = ? WHERE id = ?", (t, t1, seg_id))
                    index(conn, "segment", seg_id, cid, t)
                else:
                    rid = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text, confidence, split_of) "
                                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (cid, seg["idx"] + i, t0, t1, seg["speaker_id"], t,
                                                                           seg["confidence"], seg["split_of"] or seg["id"])).lastrowid
                    index(conn, "segment", rid, cid, t)
                t0 = t1
            _renumber(conn, cid)
            idx = seg["idx"] + (1 if wa > 0 else 0)
    if _fast(request):
        return _fix_reply(conn, cid, before, lo, hi, uid)
    return RedirectResponse(f"/conversations/{cid}?tx=1#L{idx}", status_code=303)


@router.post("/segments/{seg_id}/join")
def line_join(request: Request, seg_id: int, conn: sqlite3.Connection = Conn):
    """"Join with line above": this line's words go onto the end of the line before it (that line's speaker keeps
    them, talk time follows). Undo puts the line back."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    cid = seg["conversation_id"]
    prev = conn.execute("SELECT * FROM segment WHERE conversation_id = ? AND idx < ? ORDER BY idx DESC LIMIT 1",
                        (cid, seg["idx"])).fetchone()
    if prev is None:
        raise HTTPException(400, "The first line has no line above it")
    with db.transaction(conn):
        uid = undo.save(conn, f"Joined line {seg['idx'] + 1} to the line above", _voice_rows(conn, cid))
        undo.transcript(conn, uid, cid)
        secs = max(0.0, seg["end_s"] - seg["start_s"])
        if prev["speaker_id"] != seg["speaker_id"]:
            conn.execute("UPDATE speaker SET talk_seconds = max(0, coalesce(talk_seconds, 0) - ?) WHERE id = ?",
                         (secs, seg["speaker_id"]))
            conn.execute("UPDATE speaker SET talk_seconds = coalesce(talk_seconds, 0) + ? WHERE id = ?",
                         (secs, prev["speaker_id"]))
            conn.execute("UPDATE segment SET speaker_id = ? WHERE id = ?", (prev["speaker_id"], seg_id))
        _merge_runs(conn, cid, prev["idx"], seg["idx"], any_line=True)
        _renumber(conn, cid)
        _close_empty_voices(conn, cid)
    return RedirectResponse(f"/conversations/{cid}?tx=1#L{prev['idx']}", status_code=303)


@router.post("/segments/{seg_id}/text")
def line_text(request: Request, seg_id: int, text: str = Form(...), heard: str = Form(""), correct: str = Form(""),
              conn: sqlite3.Connection = Conn):
    """Fix the words of one line (search follows). Optionally teach the glossary a mis-hearing for future AI runs."""
    seg = conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)).fetchone()
    if seg is None:
        raise HTTPException(404, "That line isn't here any more")
    if not text.strip():
        raise HTTPException(400, "A line can't be empty")
    before, lo, hi = _window(conn, [seg])
    with db.transaction(conn):
        uid = undo.save(conn, f"Edited line {seg['idx'] + 1}", [("segment", seg_id)])
        conn.execute("UPDATE segment SET text = ? WHERE id = ?", (text.strip(), seg_id))
        index(conn, "segment", seg_id, seg["conversation_id"], text.strip())
        if heard.strip() and correct.strip():
            add_glossary_variant(conn, correct.strip(), heard.strip())
    if _fast(request):   # Brian, 2026-11-20: a word fix reloaded the whole talk page and timed out on the phone
        return _fix_reply(conn, seg["conversation_id"], before, lo, hi, uid)
    return back(request, f"/conversations/{seg['conversation_id']}?tx=1#L{seg['idx']}")


def add_glossary_variant(conn: sqlite3.Connection, term: str, heard: str) -> None:
    """Add one mis-hearing to a term, keeping the ones it already has."""
    row = conn.execute("SELECT variants FROM glossary_term WHERE term = ?", (term,)).fetchone()
    variants = json.loads(row["variants"]) if row else []
    if heard.lower() not in (v.lower() for v in variants) and heard.lower() != term.lower():
        variants.append(heard)
    conn.execute("INSERT INTO glossary_term (term, variants, approved, created_at) VALUES (?, ?, 1, ?) "
                 "ON CONFLICT (term) DO UPDATE SET variants = excluded.variants, approved = 1", (term, json.dumps(variants), db.now()))
