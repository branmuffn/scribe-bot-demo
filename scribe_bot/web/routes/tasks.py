"""Pages and actions: tasks (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)
from scribe_bot.web.routes._shared import _ids, _unskip, _unskip_rows  # noqa: F401


# ---------- Tasks ----------

TABS = {"mine": "t.owner_person_id = 1 AND t.inbox = 0", "waiting": "t.owner_person_id != 1 AND t.inbox = 0",
        "inbox": "t.inbox = 1"}




def task_counts(request: Request, conn: sqlite3.Connection) -> dict[str, int]:
    """Open tasks per tab, for the Work/Personal toggle in effect (the tab numbers must match the lists)."""
    a, args = area_clause(area_of(request), "t.area")
    return {k: conn.execute(f"SELECT count(*) FROM task t WHERE {v} AND t.status = 'open' AND {LIVE_TASK}{a}", args).fetchone()[0]
            for k, v in TABS.items()}


@router.get("/tasks", response_class=HTMLResponse)
def tasks_page(request: Request, tab: str = "mine", person: int | None = None, show: str = "open", n: int = TASKS_PER_PAGE,
               sort: str = "due", conn: sqlite3.Connection = Conn):
    if tab == "decisions":
        counts = task_counts(request, conn)
        decisions, total = decision_rows(request, conn, n)
        return render(request, "tasks.html", "tasks", conn, tab=tab, counts=counts, decisions=decisions, total=total)
    tab = tab if tab in TABS else "mine"
    a, args = area_clause(area_of(request), "t.area")
    where = ("t.inbox = 0" if show == "old" else TABS[tab]) + f" AND {LIVE_TASK}" + a   # Old: everyone's flagged tasks in one list
    if person:
        where += " AND (t.owner_person_id = ? OR EXISTS (SELECT 1 FROM speaker s WHERE s.conversation_id = t.conversation_id "
        where += "AND s.person_id = ?))"
        args += [person, person]
    q = like_q(request.query_params.get("q"))
    if q:   # N9: the search box above the list
        where += " AND (t.title LIKE ? ESCAPE '\\' OR coalesce(t.short_title, '') LIKE ? ESCAPE '\\')"
        args += [q, q]
    archived = request.query_params.get("archived") == "1"
    base, base_args = where, list(args)   # this tab, area and person, before the Open / Done / Old choice
    if show == "old":
        where += f" AND {cleanup.STALE}"
    elif show in ("done", "closed", "not_needed"):   # Closed view: All / Done / Not needed (N1)
        where += " AND t.status = 'done'" + ("" if archived else " AND t.archived_at IS NULL")
        where += {"done": " AND t.closed_as IS NULL", "not_needed": " AND t.closed_as = 'not_needed'"}.get(show, "")
    else:
        where += " AND t.status = 'open'"
    rows, total = paged(conn,
        "SELECT t.*, p.name AS owner_name, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, (SELECT idx FROM segment g WHERE g.id = t.source_segment_id) AS line, "
        "(SELECT min(tg.name COLLATE NOCASE) FROM conversation_tag ct JOIN tag tg ON tg.id = ct.tag_id WHERE ct.conversation_id = t.conversation_id) AS first_tag "
        "FROM task t JOIN person p ON p.id = t.owner_person_id LEFT JOIN conversation c ON c.id = t.conversation_id "
        f"WHERE {where} ORDER BY " + ("t.updated_at DESC" if show in ("done", "closed", "not_needed") else "t.created_at DESC" if sort == "added"
                                    # by talk / by tag (Brian picked A, 2026-11-22 night): newest talk first, then due date
                                    else "t.conversation_id IS NULL, coalesce(c.started_at, c.created_at) DESC, t.conversation_id, " + DUE_ORDER if sort == "talk"
                                    else "first_tag IS NULL, first_tag COLLATE NOCASE, " + DUE_ORDER if sort == "tag"
                                    else DUE_ORDER + ", t.created_at DESC"),   # Sort (Brian, 2026-11-22)
        args, n, TASKS_PER_PAGE)
    counts = task_counts(request, conn)
    n_archived = conn.execute(f"SELECT count(*) FROM task t WHERE {base} AND t.status = 'done' AND t.archived_at IS NOT NULL",
                              base_args).fetchone()[0] if show in ("done", "closed", "not_needed") and not archived else 0
    return render(request, "tasks.html", "tasks", conn, rows=rows, tab=tab, counts=counts, people=people(conn), person=person, show=show,
                  n_archived=n_archived, total=total, sort=sort if sort in ("added", "talk", "tag") else "due",
                  q=(request.query_params.get("q") or "").strip()[:100])


@router.post("/tasks")
def add_task(request: Request, title: str = Form(...), owner: str = Form(""), due: str = Form(""), area: str = Form(""),
             conn: sqlite3.Connection = Conn):
    if not title.strip():
        raise HTTPException(400, "Title needed")
    if not owner.isdecimal() or not conn.execute("SELECT 1 FROM person WHERE id = ?", (int(owner),)).fetchone():
        raise HTTPException(400, "Pick who it's for")
    owner = int(owner)
    t = db.now()
    with db.transaction(conn):
        tid = conn.execute("INSERT INTO task (title, owner_person_id, due, area, confidence, created_at, updated_at) "
                           "VALUES (?, ?, ?, ?, 1, ?, ?)",
                           (title.strip(), owner, due or None, area if area in ("work", "personal", "school", "other") else None, t, t)).lastrowid
        index(conn, "task", tid, None, title.strip())
    return back(request, "/tasks")


def task_or_404(conn: sqlite3.Connection, tid: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM task WHERE id = ?", (tid,)).fetchone()
    if row is None:
        raise HTTPException(404, "That task isn't here any more")
    return row


def live_task(conn: sqlite3.Connection, tid: int) -> sqlite3.Row:
    """For changes from a page that may be old: a deleted task comes back only through Undo or Restore (2027-01-01)."""
    t = task_or_404(conn, tid)
    if t["status"] == "dropped":
        raise HTTPException(410, "That task was deleted on another device")
    return t


def _already_ticked(conn: sqlite3.Connection, t: sqlite3.Row, done: bool, waited: str) -> bool:
    """Web review (2026-12-22): is there nothing left to change? Raises when this tick may not be made.
    A deleted task never comes back through a tick (Undo and Restore do that). `waited` comes only with a tick the phone
    kept while offline: seconds since he tapped it. It's sent once more when its answer got lost, so ticking what's
    already so is fine; a change made on another device after his tap wins, and he's told."""
    if t["status"] == "dropped":
        raise HTTPException(410, "That task was deleted on another device")
    try:
        ago = float(waited) if waited else None
    except ValueError:
        ago = None
    if ago is None or not 0 <= ago < 1e9:
        return False
    if done and t["closed_as"] == "not_needed" and t["status"] == "done":
        raise HTTPException(409, "That task was marked Not needed on another device")
    if (t["status"] == "done") == done:
        return True
    tapped = datetime.now(timezone.utc) - timedelta(seconds=ago)   # Undo puts an older updated_at back, so it's asked itself
    if datetime.fromisoformat(t["updated_at"]) > tapped or undo.undone_since(conn, "task", t["id"], tapped.isoformat(timespec="seconds")):
        raise HTTPException(409, "That task was changed on another device after you ticked it")
    return False


@router.post("/tasks/{tid}/done")
def task_done(request: Request, tid: int, waited: str = Form(""), conn: sqlite3.Connection = Conn):
    if _already_ticked(conn, task_or_404(conn, tid), True, waited):
        return back(request, "/tasks")
    with db.transaction(conn):
        undo.save(conn, "Marked done", [("task", tid)])
        conn.execute("UPDATE task SET status = 'done', closed_as = NULL, closed_note = NULL, rated = coalesce(rated, 'right'), "
                     "updated_at = ? WHERE id = ?", (db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks/{tid}/not-needed")
def task_not_needed(request: Request, tid: int, note: str = Form(""), conn: sqlite3.Connection = Conn):
    """N1 (Brian, 2026-11-20): closed without being done (the event passed...). Kept in history, marked "Not needed",
    never counted as finished, no rating for the AI (it wasn't wrong). Undo or Reopen brings it back."""
    live_task(conn, tid)
    with db.transaction(conn):
        undo.save(conn, "Marked not needed", [("task", tid)])
        conn.execute("UPDATE task SET status = 'done', closed_as = 'not_needed', closed_note = ?, updated_at = ? WHERE id = ?",
                     (note.strip()[:200] or None, db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks/{tid}/keep")
def task_keep(request: Request, tid: int, conn: sqlite3.Connection = Conn):
    """"Still need it": answers the weekly cleanup's question (asked again only after another month untouched)."""
    live_task(conn, tid)
    conn.execute("UPDATE task SET kept = 1, updated_at = ? WHERE id = ?", (db.now(), tid))
    return back(request, "/tasks?show=old")


@router.post("/tasks/{tid}/reopen")
def task_reopen(request: Request, tid: int, waited: str = Form(""), conn: sqlite3.Connection = Conn):
    if _already_ticked(conn, task_or_404(conn, tid), False, waited):
        return back(request, "/tasks")
    conn.execute("UPDATE task SET status = 'open', closed_as = NULL, closed_note = NULL, archived_at = NULL, kept = 1, updated_at = ? WHERE id = ?", (db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks/{tid}/edit")
def task_edit(request: Request, tid: int, title: str = Form(""), owner: int = Form(ME), due: str = Form(""),
              only: str = Form(""), conn: sqlite3.Connection = Conn):
    """only: the one field this form changes ("title" or "due"). The others stay as they are now, not as they were when the
    page was drawn (2026-12-31: a page left open put an old owner back). Without it (an older page) all three are set."""
    t = live_task(conn, tid)
    if only:
        title, due = title if only == "title" else t["title"], due if only == "due" else t["due"] or ""
    if not title.strip():
        raise HTTPException(400, "A task needs a title")
    if only:
        owner = t["owner_person_id"]
    elif not conn.execute("SELECT 1 FROM person WHERE id = ?", (owner,)).fetchone():   # R5-03: merged/deleted elsewhere
        raise HTTPException(409, "That person was merged or removed on another device. Reload and pick again.")
    changed = (title.strip(), owner, due or None) != (t["title"], t["owner_person_id"], t["due"])
    with db.transaction(conn):
        undo.save(conn, "Task edited", [("task", tid)])
        conn.execute("UPDATE task SET title = ?, owner_person_id = ?, due = ?, rated = ?, updated_at = ? WHERE id = ?",
                     (title.strip(), owner, due or None, "wrong" if changed and t["conversation_id"] else t["rated"],
                      db.now(), tid))
        if title.strip() != t["title"]:   # Q5: a short edit is its own short name; a long one shows in full (2 lines)
            conn.execute("UPDATE task SET short_title = ? WHERE id = ?", (title.strip() if len(title.strip()) <= 60 else None, tid))
        index(conn, "task", tid, t["conversation_id"], title.strip())
    return back(request, "/tasks")


@router.post("/tasks/{tid}/owner")
def task_owner(request: Request, tid: int, person_id: OptId = None, new_name: str = Form(""),
               conn: sqlite3.Connection = Conn):
    """Change person: moves the task between You owe and They owe you. An AI task given to the wrong person counts as wrong."""
    t = task_or_404(conn, tid)
    with db.transaction(conn):
        new = typed_new(conn, new_name)
        owner = person_from_form(conn, person_id, new_name)
        if owner != t["owner_person_id"]:
            name = conn.execute("SELECT name FROM person WHERE id = ?", (owner,)).fetchone()[0]
            uid = undo.save(conn, f"Moved to {'you' if owner == ME else name}", [("task", tid)])
            if new:
                undo.created(conn, uid, "person", owner)
            conn.execute("UPDATE task SET owner_person_id = ?, rated = ?, updated_at = ? WHERE id = ?",
                         (owner, "wrong" if t["conversation_id"] else t["rated"], db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks/{tid}/delete")
def task_delete(request: Request, tid: int, conn: sqlite3.Connection = Conn):
    task_or_404(conn, tid)
    with db.transaction(conn):
        undo.save(conn, "Task removed", [("task", tid), *(("review_item", r[0]) for r in conn.execute(   # Undo reopens it
            "SELECT id FROM review_item WHERE kind = 'inbox' AND ref_id = ? AND status = 'open'", (tid,)))])
        conn.execute("UPDATE task SET status = 'dropped', rated = 'wrong', inbox = 0, updated_at = ? WHERE id = ?", (db.now(), tid))
        unindex(conn, "task", tid)
        conn.execute("UPDATE review_item SET status = 'dismissed', resolved_at = ? WHERE kind = 'inbox' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks-bulk/{what}")
def tasks_bulk(request: Request, what: str, ids: str = Form(...), conn: sqlite3.Connection = Conn):
    """N4 / A3.2 (Brian, 2026-11-25): Tasks › pick several › Done, Not needed or Delete. One Undo brings them all back."""
    tids = [r[0] for r in (conn.execute("SELECT id FROM task WHERE id = ? AND status != 'dropped'", (i,)).fetchone()
                           for i in _ids(ids)) if r]
    if not tids or what not in ("done", "not-needed", "delete"):
        return back(request, "/tasks")
    n = f"{len(tids)} task{'s' if len(tids) != 1 else ''}"
    marks = ",".join("?" * len(tids))
    with db.transaction(conn):
        label = {"done": f"Marked {n} done", "not-needed": f"Marked {n} not needed", "delete": f"Removed {n}"}[what]
        items = [r[0] for r in conn.execute(
            f"SELECT id FROM review_item WHERE kind = 'inbox' AND status = 'open' AND ref_id IN ({marks})", tids)]
        undo.save(conn, label, [("task", t) for t in tids] + [("review_item", r) for r in items])
        if what == "done":
            conn.execute(f"UPDATE task SET status = 'done', closed_as = NULL, closed_note = NULL, rated = coalesce(rated, 'right'), "
                         f"updated_at = ? WHERE id IN ({marks})", (db.now(), *tids))
        elif what == "not-needed":
            conn.execute(f"UPDATE task SET status = 'done', closed_as = 'not_needed', closed_note = NULL, updated_at = ? "
                         f"WHERE id IN ({marks})", (db.now(), *tids))
        else:
            conn.execute(f"UPDATE task SET status = 'dropped', rated = 'wrong', inbox = 0, updated_at = ? WHERE id IN ({marks})",
                         (db.now(), *tids))
            for t in tids:
                unindex(conn, "task", t)
        if what != "done" or items:
            conn.execute(f"UPDATE review_item SET status = 'dismissed', resolved_at = ? WHERE kind = 'inbox' AND status = 'open' "
                         f"AND ref_id IN ({marks})", (db.now(), *tids))
    return back(request, "/tasks")


@router.post("/trash-bulk/{what}")
def trash_bulk(request: Request, what: str, ids: str = Form(...), conn: sqlite3.Connection = Conn):
    """N4 / A3.3 (Brian, 2026-11-25): Trash › pick several › Restore or Delete forever. Ids look like c12 (a talk) or r5
    (a recording skipped in the Inbox). Skipped recordings leave by themselves after 30 days, so Delete forever leaves
    them as they are. Both can be undone (Brian, 2026-11-25: "what if I do need to undo it"): Delete forever takes the
    talks out of Trash at once and deletes them for good once the Undo time is over (trash.purge_due; their audio goes
    in the nightly clean-up)."""
    picked = [x.strip() for x in ids.split(",")]
    cids = [int(x[1:]) for x in picked if x[:1] == "c" and x[1:].isdecimal()]
    rids = [int(x[1:]) for x in picked if x[:1] == "r" and x[1:].isdecimal()]
    cids = [c for c in dict.fromkeys(cids) if conn.execute(
        "SELECT 1 FROM conversation WHERE id = ? AND deleted_at IS NOT NULL AND purge_at IS NULL", (c,)).fetchone()]
    if what == "restore":
        rows = _unskip_rows(conn, list(dict.fromkeys(rids)))
        n = len(cids) + sum(1 for t, _ in rows if t == "recording")
        if n:
            with db.transaction(conn):
                uid = undo.save(conn, "Restored" if n == 1 else f"{n} items restored", [("conversation", c) for c in cids])
                undo.add(conn, uid, rows)
                for c in cids:
                    conn.execute("UPDATE conversation SET deleted_at = NULL, updated_at = ? WHERE id = ?", (db.now(), c))
                for t, r in rows:
                    if t == "recording":
                        _unskip(conn, r)
    elif what == "forever" and cids:
        at = (datetime.fromisoformat(db.now()) + timedelta(seconds=undo.UNDO_WITHIN_S + 60)).isoformat(timespec="seconds")
        with db.transaction(conn):
            undo.save(conn, "Deleted forever" if len(cids) == 1 else f"{len(cids)} talks deleted forever",
                      [("conversation", c) for c in cids])
            for c in cids:
                conn.execute("UPDATE conversation SET purge_at = ? WHERE id = ?", (at, c))
    return RedirectResponse("/conversations?trash=1", status_code=303)


@router.post("/tasks/{tid}/sure")
def task_sure(request: Request, tid: int, conn: sqlite3.Connection = Conn):
    """"Unsure" → Looks right: the tag goes and the task leaves the Inbox."""
    task_or_404(conn, tid)
    with db.transaction(conn):
        undo.save(conn, "Marked as right", [("task", tid), *(("review_item", r[0]) for r in conn.execute(   # F74: Undo
            "SELECT id FROM review_item WHERE kind = 'inbox' AND ref_id = ? AND status = 'open'", (tid,)))])   # reopens it
        conn.execute("UPDATE task SET confidence = 1, inbox = 0, kept = 1, updated_at = ? WHERE id = ?", (db.now(), tid))
        conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'inbox' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), tid))
    return back(request, "/tasks")


@router.post("/tasks/{tid}/file")
def task_file(request: Request, tid: int, area: str = Form(""), conn: sqlite3.Connection = Conn):
    """Inbox -> filed: Brian confirms the task (and optionally its area)."""
    task_or_404(conn, tid)
    with db.transaction(conn):
        conn.execute("UPDATE task SET inbox = 0, kept = 1, area = coalesce(?, area), updated_at = ? WHERE id = ?",
                     (area if area in ("work", "personal", "school", "other") else None, db.now(), tid))
        conn.execute("UPDATE review_item SET status = 'done', resolved_at = ? WHERE kind = 'inbox' AND ref_id = ? "
                     "AND status = 'open'", (db.now(), tid))
    return back(request, "/tasks?tab=inbox")


# ---------- Decisions ----------

def decision_rows(request: Request, conn: sqlite3.Connection, n: int = TASKS_PER_PAGE) -> tuple[list, int]:
    a, args = area_clause(area_of(request), "c.area")
    return paged(conn,
        "SELECT d.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, coalesce(c.started_at, c.created_at) AS at, "
        "(SELECT idx FROM segment g WHERE g.id = d.source_segment_id) AS line "
        "FROM decision d JOIN conversation c ON c.id = d.conversation_id "
        f"WHERE c.deleted_at IS NULL AND coalesce(d.rated, '') != 'wrong'{a} ORDER BY at DESC", args, n, TASKS_PER_PAGE)


@router.get("/decisions")
def decisions_page():
    return RedirectResponse("/tasks?tab=decisions", status_code=302)


def decision_or_404(conn: sqlite3.Connection, did: int) -> sqlite3.Row:
    """F77: Remove / Looks right on a decision that's gone (an old page) answered as if it worked."""
    d = conn.execute("SELECT * FROM decision WHERE id = ?", (did,)).fetchone()
    if d is None:
        raise HTTPException(404, "That decision isn't here any more")
    return d


@router.post("/decisions/{did}/wrong")
def decision_wrong(request: Request, did: int, conn: sqlite3.Connection = Conn):
    decision_or_404(conn, did)
    with db.transaction(conn):
        undo.save(conn, "Removed a decision", [("decision", did)])
        conn.execute("UPDATE decision SET rated = 'wrong' WHERE id = ?", (did,))
        unindex(conn, "decision", did)
    return back(request, "/decisions")


@router.post("/decisions/{did}/edit")
def decision_edit(request: Request, did: int, text: str = Form(...), conn: sqlite3.Connection = Conn):
    """Fix a decision's wording. Saved as rated 'right' (Brian's version), so a later AI re-run keeps it."""
    d = decision_or_404(conn, did)
    if not text.strip():
        raise HTTPException(400, "A decision can't be empty")
    with db.transaction(conn):
        undo.save(conn, "Edited a decision", [("decision", did)])
        conn.execute("UPDATE decision SET text = ?, rated = 'right' WHERE id = ?", (text.strip(), did))
        index(conn, "decision", did, d["conversation_id"], text.strip())
    return back(request, "/decisions")


@router.post("/decisions/{did}/right")
def decision_right(request: Request, did: int, conn: sqlite3.Connection = Conn):
    decision_or_404(conn, did)
    conn.execute("UPDATE decision SET rated = 'right' WHERE id = ?", (did,))
    return back(request, "/decisions")
