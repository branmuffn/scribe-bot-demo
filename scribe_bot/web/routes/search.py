"""Pages and actions: search (split out of routes.py, P4 2026-11-26)."""
from scribe_bot.web.routes._shared import *  # noqa: F401,F403  (helpers, router, imports)


# ---------- Search ----------

def fts_query(q: str) -> str:
    """User text -> safe FTS5 query: every word quoted (no operators), prefix match on the last one."""
    words = re.findall(r"[\w'-]+", q)
    if not words:
        return ""
    parts = ['"' + w.replace('"', "") + '"' for w in words]
    parts[-1] += "*"
    return " ".join(parts)


SEARCH_TABS = {"all": "All", "segment": "Lines", "task": "Tasks", "decision": "Decisions", "fact": "Notes", "person": "People"}
SEARCH_GROUPS = 20   # conversations per "Show more" step on Search
HITS_SHOWN = 3       # best hits shown per conversation; "All N in this conversation" opens the rest
HISTORY_SHOWN = 10   # recent searches under the box
COMMON_HITS = 5000   # a word this common ("okay", "the") isn't grouped: the newest 100 hits instead (grouping reads every hit)
SEARCH_FROM = "FROM search_index s LEFT JOIN conversation c ON c.id = s.conversation_id"
SNIPPET = "snippet(search_index, 3, '[[', ']]', ' … ', 12)"
HIT_LINE = (   # where it was said, so a result opens right at that transcript line
    "CASE s.kind WHEN 'segment' THEN (SELECT idx FROM segment g WHERE g.id = s.ref_id) "
    "WHEN 'task' THEN (SELECT g.idx FROM task x JOIN segment g ON g.id = x.source_segment_id WHERE x.id = s.ref_id) "
    "WHEN 'decision' THEN (SELECT g.idx FROM decision x JOIN segment g ON g.id = x.source_segment_id WHERE x.id = s.ref_id) "
    "WHEN 'fact' THEN (SELECT g.idx FROM person_fact x JOIN segment g ON g.id = x.source_segment_id WHERE x.id = s.ref_id) END")
# F130: a line by a voice not named yet says "Speaker N" (the talk's own numbering), not nothing at all
HIT_SPEAKER = ("(SELECT coalesce(p.name, 'Speaker ' || (SELECT count(*) FROM speaker x WHERE x.conversation_id = sp.conversation_id "
               "AND x.id <= sp.id)) FROM segment g JOIN speaker sp ON sp.id = g.speaker_id LEFT JOIN person p ON p.id = sp.person_id "
               "WHERE s.kind = 'segment' AND g.id = s.ref_id)")


def search_where(request: Request, query: str, f: dict) -> tuple[str, list]:
    """The MATCH plus every filter (Work/Home, Trash, with, said by, dates, one conversation); the tab is added by the caller."""
    a, args = area_clause(area_of(request), "c.area")   # unfiled conversations and rows with none (people, captures): both
    where, args = [f"search_index MATCH ? AND (c.deleted_at IS NULL){a}"], [query, *args]
    if f["person"]:
        where.append("(EXISTS (SELECT 1 FROM speaker sp WHERE sp.conversation_id = s.conversation_id AND sp.person_id = ?) "
                     "OR (s.kind = 'person' AND s.ref_id = ?))")
        args += [f["person"], f["person"]]
    if f["said"]:
        where.append("s.kind = 'segment' AND EXISTS (SELECT 1 FROM segment g JOIN speaker sp ON sp.id = g.speaker_id "
                     "WHERE g.id = s.ref_id AND sp.person_id = ?)")
        args.append(f["said"])
    for clause, at in day_clauses(f["start"], f["end"]):   # dates leave out people and captures (they have no meeting date)
        where.append(clause)
        args.append(at)
    if f["conv"]:
        where.append("s.conversation_id = ?")
        args.append(f["conv"])
    return " AND ".join(where), args


@router.get("/search", response_class=HTMLResponse)
def search_page(request: Request, q: str = "", type: str = "all", person: int | None = None, said: int | None = None,
                start: str = "", end: str = "", sort: str = "best", conv: int | None = None, n: int = SEARCH_GROUPS,
                conn: sqlite3.Connection = Conn):
    """Results grouped by conversation (best hits first, "All N in this conversation" for the rest), tabs per kind with
    their counts, and filters. Two passes over the hits whatever the library size: counts + groups, then snippets."""
    tab = type if type in SEARCH_TABS else "all"
    f = {"person": person, "said": said, "start": start, "end": end, "conv": conv,
         "sort": sort if sort in ("best", "new", "old") else "best"}
    query = fts_query(q)
    if query and n == SEARCH_GROUPS and not conv and remembering(conn):   # a new search, not "Show more" or one conversation
        with db.transaction(conn):
            conn.execute("INSERT INTO search_history (q, last_at) VALUES (?, ?) "
                         "ON CONFLICT (q) DO UPDATE SET q = excluded.q, last_at = excluded.last_at", (q.strip()[:200], db.now()))
    # Recent searches: a drop-down under the box after a search; the list itself (with Show more) on the empty page.
    recent = conn.execute(f"SELECT q FROM search_history ORDER BY last_at DESC LIMIT {HISTORY_SHOWN}").fetchall() if query else []
    ctx = {"q": q, "tab": tab, "f": f, "search_tabs": SEARCH_TABS, "people": people(conn), "counts": {}, "groups": [], "other": [],
           "recent": recent, "history_on": remembering(conn)}
    if not query:
        history, total = paged(conn, "SELECT q, last_at FROM search_history ORDER BY last_at DESC", [],
                               HISTORY_SHOWN if n == SEARCH_GROUPS else n, step=HISTORY_SHOWN)
        return render(request, "search.html", "search", conn, **ctx, history=history, history_total=total)
    where, args = search_where(request, query, f)
    kind, kargs = ("", []) if tab == "all" else (" AND s.kind = ?", [tab])
    n_hits = conn.execute("SELECT count(*) FROM search_index WHERE search_index MATCH ?", (query,)).fetchone()[0]   # index only
    if n_hits > COMMON_HITS and not conv:   # stays fast however common the word: newest first, stops after 100
        hits = conn.execute(f"SELECT s.kind, s.ref_id, s.conversation_id AS cid, coalesce(nullif(c.short_title, ''), c.title) AS conv_title, {SNIPPET} AS snip, "
                            f"{HIT_LINE} AS line, {HIT_SPEAKER} AS said_by {SEARCH_FROM} WHERE {where}{kind} "
                            "ORDER BY s.rowid DESC LIMIT 100", [*args, *kargs]).fetchall()
        return render(request, "search.html", "search", conn, **{**ctx, "common": n_hits, "hits": hits})
    if conv:   # one conversation: every hit, in transcript order
        rows, total = paged(conn, f"SELECT s.kind, s.ref_id, s.conversation_id AS cid, {SNIPPET} AS snip, {HIT_LINE} AS line, "
                            f"{HIT_SPEAKER} AS said_by {SEARCH_FROM} WHERE {where}{kind} ORDER BY line IS NULL, line", [*args, *kargs], n)
        c = conn.execute("SELECT id, title FROM conversation WHERE id = ?", (conv,)).fetchone()
        return render(request, "search.html", "search", conn, **{**ctx, "conv": c, "hits": rows, "total": total})
    per = conn.execute(f"SELECT s.conversation_id AS cid, s.kind, count(*) AS hits, min(s.rank) AS best, c.title, c.area, c.status, "
                       f"coalesce(c.started_at, c.created_at) AS at {SEARCH_FROM} WHERE {where} GROUP BY s.conversation_id, s.kind",
                       args).fetchall()
    counts = {k: sum(r["hits"] for r in per if k in ("all", r["kind"])) for k in SEARCH_TABS}
    groups: dict[int, dict] = {}
    for r in per:
        if r["cid"] is not None and r["kind"] != "person" and tab in ("all", r["kind"]):
            g = groups.setdefault(r["cid"], {"id": r["cid"], "title": r["title"], "at": r["at"], "hits": 0, "best": r["best"], "rows": [],
                                             "area": r["area"], "status": r["status"]})
            g["hits"] += r["hits"]
            g["best"] = min(g["best"], r["best"])
    order = sorted(groups.values(), key=lambda g: g["best"]) if f["sort"] == "best" else \
        sorted(groups.values(), key=lambda g: g["at"] or "", reverse=f["sort"] == "new")
    shown = order[:max(SEARCH_GROUPS, min(n, 1000))]
    if shown:
        ids = [g["id"] for g in shown]
        marks = ",".join("?" * len(ids))
        top = [r[0] for r in conn.execute(
            "SELECT hid FROM (SELECT s.rowid AS hid, row_number() OVER (PARTITION BY s.conversation_id ORDER BY s.rank) AS k "
            f"{SEARCH_FROM} WHERE {where}{kind} AND s.kind != 'person' AND s.conversation_id IN ({marks})) WHERE k <= {HITS_SHOWN}",
            [*args, *kargs, *ids])]
        for h in conn.execute(f"SELECT s.kind, s.ref_id, s.conversation_id AS cid, {SNIPPET} AS snip, {HIT_LINE} AS line, "
                              f"{HIT_SPEAKER} AS said_by FROM search_index s WHERE search_index MATCH ? "
                              f"AND s.rowid IN ({','.join('?' * len(top))}) ORDER BY s.rank", [query, *top]):
            groups[h["cid"]]["rows"].append(h)
        for r in conn.execute("SELECT cid, group_concat(name, ', ') AS names FROM (SELECT DISTINCT s.conversation_id AS cid, p.name FROM speaker s "
                              f"JOIN person p ON p.id = s.person_id WHERE p.id != 1 AND s.conversation_id IN ({marks})) "
                              "GROUP BY cid", ids):
            groups[r["cid"]]["people"] = r["names"]
    other = []   # not in a conversation: people, captures, tasks you added yourself (top of the first page)
    if tab in ("all", "person", "task") and n == SEARCH_GROUPS and not (said or start or end):
        other = conn.execute(f"SELECT s.kind, s.ref_id, {SNIPPET} AS snip {SEARCH_FROM} WHERE {where}{kind} "
                             "AND (s.conversation_id IS NULL OR s.kind = 'person') ORDER BY s.kind != 'person', s.rank LIMIT 10",
                             [*args, *kargs]).fetchall()
    return render(request, "search.html", "search", conn, **{**ctx, "counts": counts, "groups": shown, "n_groups": len(order),
                                                             "other": other})


def remembering(conn: sqlite3.Connection) -> bool:
    """Not on the public demo: its visitors share one list, so each saw what the others searched (2027-01-01)."""
    return setting(conn, "search_history", "on") == "on" and not public_demo()


@router.get("/search/advanced", response_class=HTMLResponse)
def search_advanced(request: Request, q: str = "", type: str = "all", person: int | None = None, said: int | None = None,
                    start: str = "", end: str = "", sort: str = "best", conn: sqlite3.Connection = Conn):
    """The fields of the desktop advanced search (Brian picked A4, 2026-11-23), loaded when ☷ opens; filled with the
    search being shown, if any."""
    return templates.TemplateResponse(request, "_adv_search.html", {
        "q": q, "tab": type if type in SEARCH_TABS else "all", "search_tabs": SEARCH_TABS, "people": people(conn),
        "f": {"person": person, "said": said, "start": start, "end": end, "sort": sort}})


@router.get("/search/history")
def search_history_page():
    """Recent searches live in Search itself now (old links land there)."""
    return RedirectResponse("/search", status_code=303)


@router.post("/search/history/remove")
def search_history_remove(request: Request, q: str = Form(...), conn: sqlite3.Connection = Conn):
    with db.transaction(conn):
        conn.execute("DELETE FROM search_history WHERE q = ?", (q,))
    return back(request, "/search")


@router.post("/search/history/clear")
def search_history_clear(request: Request, conn: sqlite3.Connection = Conn):
    with db.transaction(conn):
        conn.execute("DELETE FROM search_history")
    return back(request, "/search")


@router.post("/search/history/keep")
def search_history_keep(request: Request, on: str = Form("on"), conn: sqlite3.Connection = Conn):
    """Remember my searches: on, or off (which also clears what's there)."""
    with db.transaction(conn):
        set_setting(conn, "search_history", "on" if on == "on" else "off")
        if on != "on":
            conn.execute("DELETE FROM search_history")
    return back(request, "/search")
