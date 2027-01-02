"""Pages and actions: people (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)
from scribe_bot.web.routes._shared import _ids  # noqa: F401
from scribe_bot.web.routes.talks import merge_same_person


# ---------- People ----------

# "You owe X": Brian's open tasks from conversations X spoke in (tasks don't record who they're for).
I_OWE_THEM = "EXISTS (SELECT 1 FROM speaker s WHERE s.conversation_id = t.conversation_id AND s.person_id = ?)"


PEOPLE_SORTS = {"recent": ("Last spoke", "p.last_spoken_at IS NULL, p.last_spoken_at DESC, p.name COLLATE NOCASE"),
                "talked": ("Most talked", "talked DESC, p.name COLLATE NOCASE"), "name": ("Name", "p.name COLLATE NOCASE")}
TALKED = "(SELECT coalesce(sum(s.talk_seconds), 0) FROM speaker s WHERE s.person_id = p.id)"


# Brian, 2026-11-26 ("filter pills for all search bars"): People gets the same Filter pill as the other lists
PEOPLE_HAS = {"open": ("Open items with you", f"EXISTS (SELECT 1 FROM task t WHERE t.status = 'open' AND {LIVE_TASK} AND "
                       f"(t.owner_person_id = p.id OR (t.owner_person_id = {ME} AND {I_OWE_THEM.replace('?', 'p.id')})))"),
              "notes": ("Has notes", f"EXISTS (SELECT 1 FROM person_fact f WHERE f.person_id = p.id AND coalesce(f.confirmed, 1) != 0 AND {live('f')})")}
PEOPLE_WHEN = {"7": ("Last 7 days", 7), "30": ("Last 30 days", 30), "older": ("Not in 30 days", -30)}


@router.get("/people", response_class=HTMLResponse)
def people_page(request: Request, q: str = "", sort: str = "name", has: str = "", when: str = "", n: int = PAGE,
                conn: sqlite3.Connection = Conn):
    """Filter by name or alias, sort by last spoke / most talked / name, a page at a time. The counts are worked out
    only for the people shown, so a long list stays quick."""
    area = area_of(request)
    sort = sort if sort in PEOPLE_SORTS else "name"   # A-Z first (Brian picked the #10 ideas, 2026-11-21)
    where, args = ["1"], []
    if area != "all":
        where.append("p.area IN (?, 'both')"); args.append(area)
    if q.strip():
        # F81: like the other lists' search boxes (N9): "_" or "%" in the box matched every person
        where.append("(p.name LIKE ? ESCAPE '\\' OR p.aliases LIKE ? ESCAPE '\\')"); args += [like_q(q)] * 2
    else:   # Brian, 2026-11-21: "Speaker 2 from ..." placeholders wait in one row at the top, not mixed into the list
        where.append("p.stands_for_speaker IS NULL")
    has = has if has in PEOPLE_HAS else ""
    when = when if when in PEOPLE_WHEN else ""
    if has:
        where.append(PEOPLE_HAS[has][1])
    if when:
        days = PEOPLE_WHEN[when][1]
        cut = (datetime.now(timezone.utc) - timedelta(days=abs(days))).isoformat(timespec="seconds")
        where.append("p.id != 1 AND " + ("p.last_spoken_at >= ?" if days > 0 else "(p.last_spoken_at IS NULL OR p.last_spoken_at < ?)"))
        args.append(cut)
    page, total = paged(conn, f"SELECT p.id, {TALKED} AS talked FROM person p WHERE {' AND '.join(where)} "
                              f"ORDER BY p.id = {ME} DESC, {PEOPLE_SORTS[sort][1]}", args, n)
    ids = [r["id"] for r in page]
    ta = "" if area == "all" else " AND (t.area = ? OR t.area IS NULL)"   # as area_clause: no area yet shows under both
    found = {r["id"]: r for r in conn.execute(
        f"SELECT p.*, {TALKED} AS talked, (SELECT count(*) FROM person_fact f WHERE f.person_id = p.id "
        f"AND coalesce(f.confirmed, 1) != 0 AND {live('f')}) AS n_facts, "
        f"(SELECT count(*) FROM task t WHERE t.owner_person_id = p.id AND t.status = 'open' AND {LIVE_TASK}{ta}) AS n_owed, "
        f"(SELECT count(*) FROM task t WHERE t.owner_person_id = {ME} AND t.status = 'open' AND p.id != {ME} AND {LIVE_TASK}{ta} AND "
        f"{I_OWE_THEM.replace('?', 'p.id')}) AS n_i_owe FROM person p WHERE p.id IN ({','.join('?' * len(ids)) or 'NULL'})",
        ([] if area == "all" else [area, area]) + ids)}
    dups = people_svc.duplicate_suggestions(conn)
    return render(request, "people.html", "people", conn, rows=[found[i] for i in ids if i in found], total=total, q=q, sort=sort,
                  has=has, when=when, people_has=PEOPLE_HAS, people_when=PEOPLE_WHEN,
                  sorts=PEOPLE_SORTS, duplicates=dups[:10], more_duplicates=len(dups) - 10,
                  mentioned=people_svc.mentioned(conn, json.loads(setting(conn, "mentioned_hidden", "[]"))) if not q.strip() else [],
                  everyone=people(conn), unnamed=[] if q.strip() else unnamed_voices(conn))


def unnamed_voices(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Speakers the AI gave tasks or notes to before they had a name (placeholder people), newest talk first."""
    return conn.execute(
        "SELECT p.id AS pid, s.id AS sid, s.clip_path, s.talk_seconds, c.id AS cid, "
        "coalesce(nullif(c.short_title, ''), c.title) AS conv_title, coalesce(c.started_at, c.created_at) AS at, "
        f"(SELECT count(*) FROM task t WHERE t.owner_person_id = p.id AND t.status = 'open' AND {LIVE_TASK}) AS n_tasks, "
        "(SELECT count(*) FROM person_fact f WHERE f.person_id = p.id AND coalesce(f.confirmed, 1) != 0) AS n_facts, "
        "(SELECT count(*) FROM speaker x WHERE x.conversation_id = c.id AND x.id <= s.id) AS num "
        "FROM person p JOIN speaker s ON s.id = p.stands_for_speaker JOIN conversation c ON c.id = s.conversation_id "
        "WHERE c.deleted_at IS NULL ORDER BY at DESC").fetchall()


@router.post("/people/mentioned")
def people_mentioned(request: Request, name: str = Form(...), action: str = Form(...), person_id: OptId = 0,
                     conn: sqlite3.Connection = Conn):
    """Mentioned, not added yet: Add (new person; their facts move over), Same as (an existing person; the name
    becomes their nickname), or Hide (never list this name again; the facts stay inside their conversations)."""
    name = name.strip()
    if not name or action not in ("add", "same", "hide"):
        raise HTTPException(400, "Name and action needed")
    with db.transaction(conn):
        if action == "hide":
            hidden = json.loads(setting(conn, "mentioned_hidden", "[]"))
            set_setting(conn, "mentioned_hidden", json.dumps(sorted(set(hidden) | {name})))
            return back(request, "/people")
        ids = people_svc.unlinked_fact_ids(conn, name)
        if action == "add":
            pid = people_svc.find(conn, name)
            uid = undo.save(conn, "Added to People", [("person_fact", i) for i in ids])
            if pid is None:
                pid = people_svc.find_or_create(conn, name)
                undo.created(conn, uid, "person", pid)
            people_svc.link_mentioned(conn, name, pid)
            return RedirectResponse(f"/people/{pid}", status_code=303)
        target = conn.execute("SELECT id, name, aliases FROM person WHERE id = ?", (person_id,)).fetchone()
        if not target:
            raise HTTPException(400, "Pick who it is")
        # Undo moves the facts back and takes the nickname away again
        uid = undo.save(conn, f"{name} is {target['name']}", [*(("person_fact", i) for i in ids), ("person", person_id)])
        people_svc.link_mentioned(conn, name, person_id, as_alias=True)
        undo.after(conn, uid, "person", person_id)
    return back(request, "/people")


@router.post("/people")
def add_person(request: Request, name: str = Form(...), area: str = Form("both"), conn: sqlite3.Connection = Conn):
    if not name.strip():
        raise HTTPException(400, "Name needed")
    with db.transaction(conn):
        pid = conn.execute("INSERT INTO person (name, area, created_at) VALUES (?, ?, ?)",
                           (name.strip(), area if area in ("work", "personal", "school", "other", "both") else "both", db.now())).lastrowid
        index(conn, "person", pid, None, name.strip())
    return RedirectResponse(f"/people/{pid}", status_code=303)


@router.get("/people/merge-many", response_class=HTMLResponse)
def merge_many_page(request: Request, ids: str = "", conn: sqlite3.Connection = Conn):
    """People › Select › Merge (Brian, 2026-11-21, "like selecting emails in Gmail"): pick whose name to keep."""
    picked = [r for r in (conn.execute("SELECT id, name FROM person WHERE id = ?", (i,)).fetchone() for i in _ids(ids)) if r]
    if len(picked) < 2:
        return RedirectResponse("/people", status_code=303)
    keep = next((p["id"] for p in picked if p["id"] == ME), picked[0]["id"])
    # F98 (500 pass): what each one brings, for every row (it was only on the rows not ticked at first, so ticking
    # another name left the counts on the wrong row and the first name had none)
    previews = {p["id"]: people_svc.preview(conn, p["id"], p["id"]) for p in picked}
    return render(request, "merge_many.html", "people", conn, picked=picked, keep=keep, previews=previews,
                  ids=",".join(str(p["id"]) for p in picked))


@router.get("/people/{pid}", response_class=HTMLResponse)
def person_page(request: Request, pid: int, n: int = PAGE, conn: sqlite3.Connection = Conn):
    p = conn.execute("SELECT * FROM person WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    facts = conn.execute(
        "SELECT f.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title FROM person_fact f LEFT JOIN conversation c ON c.id = f.conversation_id "
        f"WHERE f.person_id = ? AND coalesce(f.confirmed, 1) != 0 AND {live('f')} ORDER BY coalesce(f.date, f.created_at) DESC",
        (pid,)).fetchall()
    ta, targs = area_clause(area_of(request), "t.area")
    ca, cargs = area_clause(area_of(request), "c.area")
    open_tasks = ("SELECT t.*, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, (SELECT idx FROM segment g WHERE g.id = t.source_segment_id) AS line "
                  f"FROM task t LEFT JOIN conversation c ON c.id = t.conversation_id WHERE t.status = 'open' AND {LIVE_TASK} AND {{}}" + ta +
                  f" ORDER BY {DUE_ORDER}, t.id")
    they_owe = conn.execute(open_tasks.format("t.owner_person_id = ?"), (pid, *targs)).fetchall()
    i_owe = conn.execute(open_tasks.format(f"t.owner_person_id = {ME} AND {I_OWE_THEM}"),
                         (pid, *targs)).fetchall() if pid != ME else []
    convs, n_convs = paged(conn,
        "SELECT DISTINCT c.* FROM conversation c JOIN speaker s ON s.conversation_id = c.id WHERE s.person_id = ? "
        f"AND c.deleted_at IS NULL{ca} ORDER BY coalesce(c.started_at, c.created_at) DESC", (pid, *cargs), n)
    voice = conn.execute("SELECT sum(sample_count) FROM voiceprint WHERE person_id = ?", (pid,)).fetchone()[0]
    return render(request, "person.html", "people", conn, ai_busy=ai_jobs.pending_ids(conn), p=p, facts=facts, they_owe=they_owe, i_owe=i_owe, convs=convs, n_convs=n_convs,
                  talk_time=talk.with_person(conn, pid) if pid != ME else None,
                  speaking=talk.speaking_trends(conn, (7, 30)) if pid == ME else None,
                  aliases=", ".join(json.loads(p["aliases"] or "[]")), voice=voice, people=people(conn))


@router.get("/people/{pid}/merge", response_class=HTMLResponse)
def merge_preview(request: Request, pid: int, into: int, conn: sqlite3.Connection = Conn):
    """Step 1 of a merge: show what moves before Brian confirms."""
    if pid == ME:
        raise HTTPException(400, "Brian can't be merged into someone else")
    try:
        pv = people_svc.preview(conn, pid, into)
    except LookupError:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    return render(request, "merge.html", "people", conn, pv=pv, from_id=pid, into_id=into)


@router.post("/people/{pid}/merge")
def merge_people(pid: int, into: int = Form(...), conn: sqlite3.Connection = Conn):
    """Merge two people. Undo (10 minutes, 2026-11-25) brings the merged-away person back with everything they had."""
    try:
        with db.transaction(conn):
            uid = undo.save(conn, "People merged", [])
            _merge_with_undo(conn, uid, pid, into)
            undo.after(conn, uid, "person", into)
    except LookupError:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return RedirectResponse(f"/people/{into}", status_code=303)


@router.post("/people/{pid}/not-same")
def people_not_same(pid: int, into: int = Form(...), later: int = Form(0), conn: sqlite3.Connection = Conn):
    """A "Possibly the same person" suggestion: Don't merge (never suggest the pair again) or ✕ (hide it for 30 days).
    Undo brings the suggestion back."""
    if pid == into:
        raise HTTPException(400, "Pick two different people")
    if not all(conn.execute("SELECT 1 FROM person WHERE id = ?", (i,)).fetchone() for i in (pid, into)):
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    # F76: a second tap (or the other device) added the pair again, so one Undo brought nothing back. Already hidden
    # for good, or hidden for 30 days and ✕ tapped again: nothing to do.
    if conn.execute("SELECT 1 FROM person_not_same WHERE a = ? AND b = ? AND (until IS NULL OR (? AND until > ?))",
                    (min(pid, into), max(pid, into), 1 if later else 0, db.now())).fetchone():
        return RedirectResponse("/people", status_code=303)
    with db.transaction(conn):
        uid = undo.save(conn, "Suggestion hidden for 30 days" if later else "Marked as different people", [])
        undo.created(conn, uid, "person_not_same", people_svc.not_same(conn, pid, into, 30 if later else None))
    return RedirectResponse("/people", status_code=303)


@router.post("/people/merge-many")
def merge_many(ids: str = Form(...), into: int = Form(...), conn: sqlite3.Connection = Conn):
    """People › Select › Merge: one Undo brings them all back (2026-11-25)."""
    others = [i for i in _ids(ids) if i != into and conn.execute("SELECT 1 FROM person WHERE id = ?", (i,)).fetchone()]
    if ME in others:
        raise HTTPException(400, "You can't be merged into someone else; keep your own name")
    if not conn.execute("SELECT 1 FROM person WHERE id = ?", (into,)).fetchone():
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    if others:
        with db.transaction(conn):
            uid = undo.save(conn, f"{len(others) + 1} people merged", [])
            for pid in others:
                _merge_with_undo(conn, uid, pid, into)
            undo.after(conn, uid, "person", into)
    return RedirectResponse(f"/people/{into}", status_code=303)


def _merge_with_undo(conn: sqlite3.Connection, uid: int, pid: int, into: int) -> None:
    """Merge person `pid` into `into` inside the caller's transaction, saving what Undo needs first: the rows that move,
    the person who goes, and both voiceprints (merge combines them into one)."""
    undo.add(conn, uid, people_svc.merge_undo_rows(conn, pid, into))
    undo.removed(conn, uid, "person", "id = ?", (pid,))
    first = not any(d.get("table") == "voiceprint_clear" and d.get("person_id") == into
                    for d in json.loads(conn.execute("SELECT removed FROM undo_action WHERE id = ?", (uid,)).fetchone()[0]))
    if first:   # the kept person's voiceprint as it was before the first merge
        undo.voiceprint(conn, uid, into)
    undo.voiceprint(conn, uid, pid)
    people_svc.merge(conn, pid, into, own_transaction=False)


@router.post("/people/delete-many")
def delete_many(ids: str = Form(...), conn: sqlite3.Connection = Conn):
    """People › Select › Remove: one Undo brings them all back (10 minutes)."""
    pids = [i for i in _ids(ids) if i != ME and conn.execute("SELECT 1 FROM person WHERE id = ?", (i,)).fetchone()]
    if not pids:
        return RedirectResponse("/people", status_code=303)
    with db.transaction(conn):
        rows = [r for pid in pids for r in people_svc.undo_rows(conn, pid)]
        uid = undo.save(conn, f"Removed {len(pids)} {'person' if len(pids) == 1 else 'people'}", rows)
        for pid in pids:
            _delete_with_undo(conn, uid, pid)
    return RedirectResponse("/people", status_code=303)


@router.post("/people/{pid}/delete")
def delete_person(pid: int, conn: sqlite3.Connection = Conn):
    """Delete a person (people.delete says what happens to their lines and tasks). Undo works for 10 minutes."""
    p = conn.execute("SELECT name FROM person WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    if pid == ME:
        raise HTTPException(400, "You can't delete yourself")
    with db.transaction(conn):
        _delete_with_undo(conn, undo.save(conn, "Person deleted", people_svc.undo_rows(conn, pid)), pid)
    return RedirectResponse("/people", status_code=303)


def _delete_with_undo(conn: sqlite3.Connection, uid: int, pid: int) -> None:
    """Delete one person, keeping their row and voiceprint in Undo action uid."""
    undo.removed(conn, uid, "person", "id = ?", (pid,))
    undo.removed(conn, uid, "voiceprint", "person_id = ?", (pid,))
    people_svc.delete(conn, pid)


@router.post("/speakers/{sid}/color")
def speaker_color(request: Request, sid: int, color: str = Form(""), conn: sqlite3.Connection = Conn):
    """A speaker's color in this one conversation (talk bar + chip). Empty = automatic."""
    row = conn.execute("SELECT conversation_id FROM speaker WHERE id = ?", (sid,)).fetchone()
    if row is None:
        raise HTTPException(404, "That speaker isn't here any more")
    conn.execute("UPDATE speaker SET color = ? WHERE id = ?", (color if color in PERSON_COLORS else None, sid))
    return back(request, f"/conversations/{row[0]}")


@router.post("/people/{pid}/edit")
def edit_person(request: Request, pid: int, name: str = Form(...), aliases: str = Form(""), area: str = Form("both"),
                notes: str = Form(""), only: str = Form(""), conn: sqlite3.Connection = Conn):
    """only: the fields changed on this page ("notes,area"); the others keep what they are now (2026-12-31: a page left
    open put old ones back). Without it (no JavaScript, an older page) all are set."""
    if not name.strip():
        raise HTTPException(400, "A name is needed")
    alias_list = [a.strip() for a in aliases.split(",") if a.strip()]
    p = conn.execute("SELECT name, stands_for_speaker, aliases, area, notes FROM person WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404, "That person isn't here any more (merged or deleted)")
    if only:
        mine = only.split(",")
        name = name if "name" in mine else p["name"]
        alias_list = alias_list if "aliases" in mine else json.loads(p["aliases"] or "[]")
        area = area if "area" in mine else p["area"]
        notes = notes if "notes" in mine else p["notes"] or ""
    named_speaker = None
    if p["stands_for_speaker"] and name.strip() != p["name"]:
        # A placeholder ("Speaker 2 from Budget sync on Oct 20") given a real name: that names the speaker, everywhere.
        named_speaker = p["stands_for_speaker"]
        cid = conn.execute("SELECT conversation_id FROM speaker WHERE id = ?", (named_speaker,)).fetchone()[0]
        other = people_svc.find(conn, name)
        if other is not None and other != pid:   # someone who already exists: their tasks, notes and decisions join them
            people_svc.merge(conn, pid, other)
            identify.enroll(conn, named_speaker, other, cfg=request.app.state.cfg)
            merge_same_person(conn, cid, named_speaker, other)   # as naming them on the talk does
            extract.relabel_speakers(conn, cid)
            if request.headers.get("HX-Request"):   # Edit autosaves in the background: tell the page to go there itself
                return Response(headers={"HX-Redirect": f"/people/{other}"})
            return RedirectResponse(f"/people/{other}", status_code=303)   # this page is gone
    with db.transaction(conn):
        conn.execute("UPDATE person SET name = ?, aliases = ?, area = ?, notes = ? WHERE id = ?",
                     (name.strip(), json.dumps(alias_list), area if area in ("work", "personal", "school", "other", "both") else "both",
                      notes.strip() or None, pid))
        index(conn, "person", pid, None, " ".join([name.strip(), *alias_list, notes.strip()]))
        if named_speaker:
            conn.execute("UPDATE person SET stands_for_speaker = NULL WHERE id = ?", (pid,))
        else:   # the new name replaces the old one in earlier summaries, tasks and notes too (no AI)
            extract.rename_in_text(conn, pid, p["name"], name)
    if named_speaker:
        identify.enroll(conn, named_speaker, pid, cfg=request.app.state.cfg)
        extract.relabel_speakers(conn, cid)
    return back(request, f"/people/{pid}")


@router.post("/facts/{fid}/confirm")
def confirm_fact(request: Request, fid: int, ok: int = Form(...), conn: sqlite3.Connection = Conn):
    if not conn.execute("SELECT 1 FROM person_fact WHERE id = ?", (fid,)).fetchone():   # F77: an old page said nothing
        raise HTTPException(404, "That note isn't here any more")
    with db.transaction(conn):
        if not ok:
            undo.save(conn, "Removed a note", [("person_fact", fid)])
        conn.execute("UPDATE person_fact SET confirmed = ? WHERE id = ?", (1 if ok else 0, fid))
        if not ok:
            unindex(conn, "fact", fid)
    return back(request)


@router.post("/facts/{fid}/edit")
def fact_edit(request: Request, fid: int, value: str = Form(...), conn: sqlite3.Connection = Conn):
    """Fix the wording of a people note in place."""
    f = conn.execute("SELECT * FROM person_fact WHERE id = ?", (fid,)).fetchone()
    if f is None:
        raise HTTPException(404, "That note isn't here any more")
    if not value.strip():
        raise HTTPException(400, "A note can't be empty")
    with db.transaction(conn):
        undo.save(conn, "Edited a note", [("person_fact", fid)])
        conn.execute("UPDATE person_fact SET value = ?, confirmed = 1 WHERE id = ?", (value.strip(), fid))
        index(conn, "fact", fid, f["conversation_id"], f"{f['person_name'] or ''}: {value.strip()}")
    return back(request)


@router.post("/facts/{fid}/kind")
def fact_kind(request: Request, fid: int, kind: str = Form(...), conn: sqlite3.Connection = Conn):
    """Change what kind of note it is (Birthday, Family, ...) from the note's pop-up."""
    if kind not in prompts.FACT_TYPES:
        raise HTTPException(400, "Pick one of the kinds in the list")
    if not conn.execute("SELECT 1 FROM person_fact WHERE id = ?", (fid,)).fetchone():
        raise HTTPException(404, "That note isn't here any more")
    with db.transaction(conn):
        undo.save(conn, "Changed a note's kind", [("person_fact", fid)])
        conn.execute("UPDATE person_fact SET type = ? WHERE id = ?", (kind, fid))
    return back(request)


@router.post("/facts/{fid}/person")
def fact_person(request: Request, fid: int, person_id: OptId = None, new_name: str = Form(""),
                conn: sqlite3.Connection = Conn):
    """Change person on a people note (the AI attached it to the wrong person). The note stays kept."""
    f = conn.execute("SELECT value, conversation_id FROM person_fact WHERE id = ?", (fid,)).fetchone()
    if f is None:
        raise HTTPException(404, "That note isn't here any more")
    with db.transaction(conn):
        new = typed_new(conn, new_name)
        pid = person_from_form(conn, person_id, new_name)
        name = conn.execute("SELECT name FROM person WHERE id = ?", (pid,)).fetchone()[0]
        uid = undo.save(conn, f"Moved a note to {name}", [("person_fact", fid)])
        if new:
            undo.created(conn, uid, "person", pid)
        conn.execute("UPDATE person_fact SET person_id = ?, person_name = ? WHERE id = ?", (pid, name, fid))
        index(conn, "fact", fid, f["conversation_id"], f"{name}: {f['value']}")   # search says the new name too
    return back(request)
