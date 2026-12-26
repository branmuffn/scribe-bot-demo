"""Offline mode on the phone, run for real in Node with a fake network (web review, 2026-12-22): a tick is never lost,
never sent twice, never called sent when it was refused; the offline page always says it's a saved copy; the app notices
by itself that the M14 is off."""
from tests.unit.jsrun import js

NORMAL = ('<html><body><header class="topbar"></header><header class="dtop" style="display:none"></header>'
          '<main id="content"></main></body></html>')
OFFLINE = ('<html><body><header class="ov-top" data-off-host><span id="ov-name"></span><div id="ov-area"></div></header><main id="ov"></main><div id="ov-say"></div>'
           '</body></html>')
PACK = {"v": 1, "saved_at": "2026-12-22T14:00:00+00:00", "days": 30, "talks": [], "tasks": [
    {"id": 1, "title": "Task one", "who": "Me", "mine": True, "due": None, "done": False},
    {"id": 2, "title": "Task two", "who": "Me", "mine": True, "due": None, "done": False}]}

SETUP = """
const W = new World();
W.store["sb-off-saved"] = String(W.now - 3600e3);
W.saved["/offline/pack.json"] = JSON.stringify(PACK);
const okPing = { status: 204 }, okTick = { json: { ok: true } };
const isTick = (u) => u.startsWith("/tasks/");
const wait = (...urls) => { W.store["sb-off-queue"] = JSON.stringify(urls.map((u, i) => ({ url: u, at: W.now - 60000 + i, title: "" }))); };
const strip = (p) => { const s = p.$(".off-strip"); return s ? s.textContent : null; };
const app = (o) => W.page("/tasks", NORMAL, ["offline.js"], o);
const copy = (hash) => W.page("/offline/" + (hash || ""), OFFLINE, ["offline.js", "offline-view.js"], { bare: true });
const row = (p, id) => { const b = p.$('[data-task="' + id + '"]'); if (!b) return null;
  const r = b.closest(".ov-row"); return { done: r.classList.contains("ov-done"), waits: /will send/.test(r.textContent) }; };
const tick = (p, url) => p.fetch(url, { method: "POST", body: new p.FormData(), headers: { "X-Quick": "1" } });
"""


def run(scenario, pack=PACK, **kw):
    return js(SETUP + scenario, NORMAL=NORMAL, OFFLINE=OFFLINE, PACK=pack, **kw)


# ---------- H1: the offline page always says what it is ----------

def test_offline_page_keeps_its_strip_when_the_m14_answers():
    r = run("""W.net = () => okPing; const p = copy(); await W.run(200); const early = strip(p); await W.run(10000);
      return { early, late: strip(p), href: p.$(".off-strip a").getAttribute("href") };""")
    assert "Not live." in r["early"] and r["late"].startswith("Saved copyFrom ") and "Not live." in r["late"]   # look S1: not only for 3 s
    assert "📴 Offline" not in r["late"] and r["href"] == "/" and "Open Scribe Bot" in r["late"]


def test_offline_page_link_opens_the_matching_live_page():
    r = run("""W.net = () => okPing; const p = copy("#/tasks"); await W.run(200); const a = p.$(".off-go").getAttribute("href");
      p.location.hash = "#/talk/7"; await W.run(10); return [a, p.$(".off-go").getAttribute("href")];""")
    assert r == ["/tasks", "/conversations/7"]


def test_offline_page_says_offline_until_the_m14_answers():
    r = run("""W.net = () => "hang"; const p = copy(); await W.run(100); const a = strip(p); await W.run(30000);
      return [a, strip(p)];""")
    assert r[0].startswith("📴 Offline") and r[1].startswith("📴 Offline")


# ---------- H2: no tick is lost ----------

def test_undoing_a_tick_while_it_is_being_sent_loses_nothing():
    r = run("""wait("/tasks/1/done", "/tasks/2/done"); let free;
      W.net = (u) => u === "/tasks/1/done" ? new Promise((r) => { free = () => r(okTick); }) : okTick;
      const p = app(); await W.run(10); p.sbOffline.add("/tasks/1/reopen"); await W.run(3000); free(); await W.run(100);
      return { sent: W.sent(), left: W.queue().length, waited: W.posts.filter((x) => x.url === "/tasks/1/reopen")[0].body.waited };""")
    assert sorted(r["sent"]) == ["/tasks/1/done", "/tasks/1/reopen", "/tasks/2/done"] and r["left"] == 0
    assert r["sent"].index("/tasks/1/done") < r["sent"].index("/tasks/1/reopen")
    assert float(r["waited"]) < 1   # tapped before the M14 answered: it must still count as newer than that answer


def test_two_open_pages_send_each_tick_once_and_keep_the_failed_one():
    r = run("""wait("/tasks/1/done", "/tasks/2/done");
      W.net = (u) => u === "/ping" ? "down" : u === "/tasks/2/done" ? "down" : okTick;
      app(); app(); await W.run(200); return { sent: W.sent(), left: W.queue().map((i) => i.url) };""")
    assert r == {"sent": ["/tasks/1/done", "/tasks/2/done"], "left": ["/tasks/2/done"]}


def test_without_locks_two_pages_still_never_drop_a_tick():
    r = run("""wait("/tasks/1/done", "/tasks/2/done"); W.net = (u) => u === "/ping" || u === "/tasks/2/done" ? "down" : okTick;
      app({ locks: false }); app({ locks: false }); await W.run(200);
      return { sent: W.sent().filter((u) => u === "/tasks/1/done").length, left: W.queue().map((i) => i.url) };""")
    assert r == {"sent": 1, "left": ["/tasks/2/done"]}


def test_same_tick_twice_is_not_an_undo_but_the_opposite_is():
    r = run("""W.net = () => "down"; const a = app({ online: false }), b = app({ online: false });
      a.sbOffline.add("/tasks/7/done"); b.sbOffline.add("/tasks/7/done"); const twice = W.queue().map((i) => i.url);
      a.sbOffline.add("/tasks/7/reopen"); return { twice, after: W.queue() };""")
    assert r == {"twice": ["/tasks/7/done"], "after": []}


def test_undo_after_a_send_with_no_answer_is_sent_not_cancelled():
    """The M14 may have got the first one, so cancelling it on the phone would leave the task done."""
    r = run("""W.net = () => "down"; wait("/tasks/7/done"); const p = app(); await W.run(100);
      p.sbOffline.add("/tasks/7/reopen"); return W.queue().map((i) => i.url);""")
    assert r == ["/tasks/7/reopen"]


def test_a_normal_tick_is_written_down_before_it_is_sent():
    """Closing the app while the tick is on its way must not lose it."""
    r = run("""W.net = (u) => isTick(u) ? "hang" : okPing; const p = app(); await W.run(10); tick(p, "/tasks/5/done"); await W.run(1000);
      W.close(p); W.net = () => okTick; app(); await W.run(60000); return { sent: W.sent(), left: W.queue().length };""")
    assert r == {"sent": ["/tasks/5/done", "/tasks/5/done"], "left": 0}   # the first never got an answer


def test_a_normal_tick_that_works_leaves_nothing_waiting():
    r = run("""W.net = () => okTick; const p = app(); await W.run(10);
      const a = await tick(p, "/tasks/5/done").then((x) => x.json()); await W.run(60000);
      return { a, sent: W.sent().length, left: W.queue().length };""")
    assert r == {"a": {"ok": True}, "sent": 1, "left": 0}


def test_a_normal_tick_with_no_answer_is_kept_after_a_few_seconds():
    r = run("""W.net = () => "hang"; const p = app(); await W.run(10); let got = null;
      tick(p, "/tasks/5/done").then((x) => x.json()).then((j) => { got = j; });
      await W.run(20000); return { note: got && got.note, strip: strip(p), left: W.queue().map((i) => i.url) };""")
    assert r["note"].startswith("Saved on this phone") and r["left"] == ["/tasks/5/done"] and "Offline" in r["strip"]


def test_a_normal_tick_the_m14_refuses_is_not_kept():
    """The page itself puts the row back and says why, so nothing may be sent later behind his back."""
    r = run("""W.net = (u) => isTick(u) ? { status: 500, text: "" } : okPing; const p = app(); await W.run(10);
      const s = await tick(p, "/tasks/5/done").then((x) => x.status); await W.run(60000); return [s, W.queue().length, W.sent().length];""")
    assert r == [500, 0, 1]


# ---------- H4 + L5: the offline page after sending ----------

def test_a_tick_from_the_offline_page_stays_done_after_it_is_sent():
    r = run("""let on = false; W.net = (u) => !on ? "down" : isTick(u) ? okTick : okPing;
      const p = copy(); await W.run(100); p.$('[data-task="1"]').click(); const before = row(p, 1); on = true; await W.run(25000);
      const after = row(p, 1); on = false; W.close(p); const q = copy(); await W.run(100);
      return { before, after, sent: W.sent(), again: row(q, 1), other: row(q, 2) };""")
    assert r["before"] == {"done": True, "waits": True} and r["sent"] == ["/tasks/1/done"]
    assert r["after"] == {"done": True, "waits": False}
    assert r["again"] == {"done": True, "waits": False} and r["other"] == {"done": False, "waits": False}


def test_a_tick_on_the_offline_page_is_sent_at_once_when_the_m14_answers():
    r = run("""W.net = (u) => isTick(u) ? okTick : okPing; const p = copy(); await W.run(100);
      p.$('[data-task="1"]').click(); await W.run(100); return { sent: W.sent(), strip: strip(p) };""")
    assert r["sent"] == ["/tasks/1/done"] and "1 change sent" in r["strip"]


def test_a_tick_made_online_shows_done_offline_too():
    r = run("""let on = true; W.net = () => on ? okTick : "down"; const p = app(); await W.run(10);
      await tick(p, "/tasks/2/done"); on = false; await W.run(10); const q = copy(); await W.run(50); return row(q, 2);""")
    assert r == {"done": True, "waits": False}


def test_undo_on_a_sent_tick_shows_offline_too():
    r = run("""let on = true, n = 40; W.net = (u) => !on ? "down" : isTick(u) ? { json: { ok: true, undo: { id: ++n, label: "Marked done" } } } : { json: {} };
      const p = W.page("/tasks", PAGE, ["offline.js"]); await W.run(10); await tick(p, "/tasks/1/done"); await W.run(5); await tick(p, "/tasks/2/done"); await W.run(5);
      p.$("form").requestSubmit(); on = false; const q = copy(); await W.run(50); return [row(q, 1), row(q, 2)];""",
            PAGE=page_with('<form method="post" action="/undo/41"><button>Undo</button></form>'))
    assert r == [{"done": False, "waits": False}, {"done": True, "waits": False}]


def test_a_newer_copy_from_the_m14_wins_over_an_older_tick():
    r = run("""let on = true; W.net = (u) => !on ? "down" : u === "/offline/pack.json" ? { json: PACK } : okTick;
      const p = app(); await W.run(10); await tick(p, "/tasks/2/done"); W.close(p); await W.run(3600e3);
      app(); await W.run(10000); on = false; const q = copy(); await W.run(50); return row(q, 2);""")
    assert r == {"done": False, "waits": False}   # reopened on the computer since; the new copy says so


def test_ticks_another_open_page_sent_show_here_too():
    """Found in the browser check: whichever page sends first, the offline page and the lists in other tabs must follow."""
    r = run("""let on = false; W.net = (u) => !on ? "down" : isTick(u) ? okTick : okPing; const q = copy(), a = app({ online: false }), b = app({ online: false });
      let n = 0; a.sbRefresh = () => { n++; }; b.sbRefresh = () => {}; await W.run(50); q.$('[data-task="1"]').click(); await W.run(50); const before = n;
      on = true; b.sbOffline.probe(); await W.run(200); const after = n; await tick(b, "/tasks/2/done"); await W.run(100);
      return { sent: W.sent(), row: row(q, 1), other: row(q, 2), before, after, own: n };""")
    assert r["sent"] == ["/tasks/1/done", "/tasks/2/done"] and r["row"] == {"done": True, "waits": False}
    assert r["other"] == {"done": True, "waits": False}
    assert r["before"] == 0 and r["after"] == 1 and r["own"] == 1   # an ordinary tick in another tab doesn't redraw this one


def test_an_open_offline_page_takes_the_newer_copy_another_page_saved():
    """Found in the browser check: the old copy stayed on screen, and the tick sent since then jumped back to open."""
    r = run("""let on = false; W.net = (u) => !on ? "down" : u === "/offline/pack.json" ? { json: { ...PACK, tasks: [PACK.tasks[1]] } } : isTick(u) ? okTick : okPing;
      const q = copy(), a = app({ online: false }); await W.run(50); const b = q.$('[data-task="2"]'); q.$('[data-task="1"]').click(); q.$('[data-task="2"]').focus(); on = true;
      a.sbOffline.probe(); await W.run(20000); return { fresh: W.posts.filter((x) => x.url === "/offline/pack.json").length, one: row(q, 1), two: row(q, 2), focus: q.document.activeElement.dataset.task };""")
    assert r == {"fresh": 1, "one": None, "two": {"done": False, "waits": False}, "focus": "2"}


def test_a_fresh_copy_is_saved_after_waiting_ticks_were_sent():
    r = run("""W.store["sb-off-saved"] = String(W.now - 60000); W.net = (u) => u === "/offline/pack.json" ? { json: PACK } : okTick;
      wait("/tasks/1/done"); app(); await W.run(10000); return W.posts.filter((x) => x.url === "/offline/pack.json").length;""")
    assert r == 1


# ---------- M1, M2, M9: refused, and errors on the M14 ----------

def test_a_refused_tick_is_not_called_sent_and_says_why():
    r = run("""wait("/tasks/9/done"); W.net = (u) => isTick(u) ? { status: 404, json: { detail: "That task isn't here any more" } } : okPing;
      const p = app(); await W.run(100); const a = { strip: strip(p), notes: p.notes, left: W.queue().length };
      wait("/tasks/9/done"); const q = copy(); await W.run(100); return { a, offline: strip(q) };""")
    assert "sent" not in (r["a"]["strip"] or "") and r["a"]["left"] == 0
    assert r["a"]["notes"] == ["1 change couldn't be made: that task isn't here any more."]
    assert "couldn't be made: that task isn't here any more" in r["offline"] and "change sent" not in r["offline"]


def test_several_refused_ticks_give_one_sentence():
    r = run("""wait("/tasks/8/done", "/tasks/9/done", "/tasks/1/done");
      W.net = (u) => u === "/tasks/1/done" ? okTick : isTick(u) ? { status: 410, json: { detail: "That task was deleted" } } : okPing;
      const p = app(); await W.run(100); return { notes: p.notes, strip: strip(p) };""")
    assert r["notes"] == ["2 changes couldn't be made: those tasks were deleted or changed on another device."]
    assert "1 change sent" in r["strip"]


def test_a_deleted_task_leaves_the_offline_page():
    r = run("""wait("/tasks/1/done"); W.net = (u) => isTick(u) ? { status: 410, json: { detail: "That task was deleted" } } : okPing;
      const p = copy(); await W.run(100); return [row(p, 1), row(p, 2)];""")
    assert r == [None, {"done": False, "waits": False}]


def test_an_error_on_the_m14_is_not_offline_and_does_not_hold_up_the_rest():
    r = run("""wait("/tasks/1/done", "/tasks/2/done"); W.net = (u) => u === "/tasks/1/done" ? { status: 500, text: "" } : u === "/ping" ? okPing : okTick;
      const p = app(); await W.run(1000); const a = { down: p.sbOffline.down(), left: W.queue().map((i) => i.url), sent: W.sent() };
      await W.run(3600e3); return { ...a, tries: W.sent().filter((u) => u === "/tasks/1/done").length, still: W.queue().length, notes: p.notes };""")
    assert r["down"] is False and r["left"] == ["/tasks/1/done"] and "/tasks/2/done" in r["sent"]
    assert 5 <= r["tries"] <= 9 and r["still"] == 1        # a growing pause, not every 20 s
    assert len(r["notes"]) == 1 and "stays on this phone" in r["notes"][0]


# ---------- H3: the M14 is off while the phone has internet ----------

META = ('<html><head><meta name="sb-gone" content="5"></head><body><header class="topbar"></header><main id="content">'
        '<a href="/tasks">T</a><a href="/people">P</a></main></body></html>')
LIVE = """
let on = true, dead = "down"; W.net = (u) => !on ? dead : u.startsWith("/gone") ? { json: { last: 5, gone: [] } } : okPing;
const p = W.page("/tasks", META, ["offline.js", World.block("app.js", "Keep-alive: on a flaky network")]);
"""


def test_the_app_notices_the_m14_is_off():
    r = run(LIVE + """await W.run(12000); const before = strip(p); on = false; await W.run(10000);
      const off = strip(p); p.$('a[href="/tasks"]').click(); const went = p.went.slice(); on = true; await W.run(6000);
      return { before, off, went, down: p.sbOffline.down() };""", META=META)
    assert r["before"] is None and r["off"].startswith("📴 Offline")
    assert r["went"] == ["/offline/#/tasks"] and r["down"] is False


def test_the_app_notices_when_nothing_answers_at_all():
    """The M14 is off but Tailscale is on: requests just hang."""
    r = run(LIVE + 'dead = "hang"; await W.run(12000); on = false; await W.run(16000); return strip(p);', META=META)
    assert r and r.startswith("📴 Offline")


# ---------- L6, L8: honest messages ----------

def test_never_says_saved_when_the_phone_could_not_save_it():
    r = run("""W.net = () => "down"; const p = app({ online: false }); W.full = true; let failed = false;
      await tick(p, "/tasks/5/done").catch((e) => { failed = e instanceof p.TypeError; });
      const q = copy(); await W.run(50); q.$('[data-task="1"]').click(); await W.run(10); return { failed, strip: strip(q), row: row(q, 1) };""")
    assert r["failed"] is True and r["row"] == {"done": False, "waits": False} and "couldn't save that tick" in r["strip"]


def page_with(html):
    return NORMAL.replace('<main id="content">', '<main id="content">' + html)


def test_links_to_pages_that_are_not_saved_say_so():
    page = page_with('<a href="/people/3">P</a><a href="/conversations?trash=1">T</a><a href="/conversations/4">C</a><a href="/">H</a>')
    r = run("""W.net = () => "down"; const p = W.page("/tasks", PAGE, ["offline.js"], { online: false }); await W.run(10);
      p.$$("main a").forEach((a) => a.click()); return { went: p.went, notes: p.notes };""", PAGE=page)
    assert r["went"] == ["/offline/#/person/3", "/offline/#/talk/4", "/offline/#/"]
    assert r["notes"] == ["Trash isn't saved for offline. Today, Talks, People and Tasks are."]


def test_a_link_never_leads_to_an_error_page_when_nothing_was_saved():
    r = run("""W.net = () => "down"; const none = { serviceWorker: { getRegistration: async () => undefined } };
      const p = W.page("/", PAGE, ["offline.js"], { online: false, navigator: none }); await W.run(10);
      p.$("main a").click(); return { went: p.went, notes: p.notes };""", PAGE=page_with('<a href="/tasks">T</a>'))
    assert r["went"] == [] and len(r["notes"]) == 1 and "No saved copy on this phone yet" in r["notes"][0]


def test_a_plain_form_keeps_what_was_typed_when_offline():
    page = page_with('<form method="post" action="/tasks"><input name="title"><button>Add</button></form>'
                     '<form method="dialog"><button>Close</button></form>')
    r = run("""W.net = () => "down"; const p = W.page("/tasks", PAGE, ["offline.js"], { online: false }); await W.run(10);
      const f = p.$$("form"); return { stopped: f[0].requestSubmit().defaultPrevented, dialog: f[1].requestSubmit().defaultPrevented, notes: p.notes.length };""", PAGE=page)
    assert r == {"stopped": True, "dialog": False, "notes": 1}


# ---------- M5, M8 on the offline page ----------

def test_due_dates_in_words_are_shown_as_words():
    dues = [("Friday", "due Friday"), ("2 weeks", "2 wks"), ("10 days", None), ("2026-12-20", None), ("2026-12-25", None)]
    tasks = [dict(PACK["tasks"][0], id=i, due=d, due_text=t) for i, (d, t) in enumerate(dues, 1)]
    r = run("""W.net = () => "down"; const p = copy("#/tasks"); await W.run(50); return p.$$(".ov-row .m").map((m) => m.textContent);""",
            pack=dict(PACK, tasks=tasks))
    assert r[:3] == ["Due Friday", "2 wks", "10 days"]
    assert r[3].startswith("Overdue · due ") and r[4].startswith("Due ") and "Invalid" not in " ".join(r)


def test_not_needed_tasks_do_not_look_finished_offline():
    talk = {"id": 4, "title": "Talk", "when": "2026-12-21T10:00:00+00:00", "min": 5, "summary": "", "takeaways": [], "decisions": [],
            "lines": [], "tasks": [dict(PACK["tasks"][0], done=True, closed_as="not_needed"), dict(PACK["tasks"][1], done=True)]}
    r = run("""W.net = () => "down"; const p = copy("#/talk/4"); await W.run(50);
      return p.$$(".ov-row").map((x) => [x.classList.contains("ov-done"), x.textContent.includes("Not needed")]);""", pack=dict(PACK, talks=[talk]))
    assert r == [[False, True], [True, False]]


def test_a_copy_from_a_newer_version_says_so_instead_of_breaking():
    r = run("""W.net = () => "down"; const p = copy(); await W.run(50); return p.$("#ov").textContent;""", pack={"v": 99, "stuff": []})
    assert "newer version" in r and "undefined" not in r


# ---------- L9: keyboard and screen readers ----------

def test_ticking_on_the_offline_page_keeps_the_keyboard_on_the_same_circle():
    r = run("""W.net = () => "down"; const p = copy(); await W.run(50); const b = p.$('[data-task="2"]'); b.focus(); b.click();
      return { at: p.document.activeElement.dataset.task, said: p.$("#ov-say").textContent };""")
    assert r["at"] == "2" and "Marked done" in r["said"]


def test_the_strip_folds_with_a_real_button():
    r = run("""W.net = () => "down"; const p = app({ online: false }); await W.run(10); const b = p.$(".off-strip button");
      const a = b.getAttribute("aria-expanded"); b.focus(); b.click(); const c = p.$(".off-strip button");
      return { a, b: c.getAttribute("aria-expanded"), folded: p.$(".off-strip").classList.contains("off-fold"), focus: p.document.activeElement === c };""")
    assert r == {"a": "true", "b": "false", "folded": True, "focus": True}


# ---------- M7: pinned rows sit under the strip ----------

def test_pinned_rows_move_down_by_the_strips_height():
    r = run("""let on = false; W.net = () => on ? okPing : "down"; const p = app({ online: false }); await W.run(10);
      const st = p.document.documentElement.style, a = st.getPropertyValue("--off-h"); on = true; await W.run(30000);
      return [a, st.getPropertyValue("--off-h"), strip(p)];""")
    assert r == ["40px", "", None]


# ---------- M8: a deploy reaches the offline page without waiting for him to open it ----------

def test_a_new_deploy_updates_the_offline_page_once():
    r = run("""W.net = () => okPing; let n = 0; const sw = () => ({ serviceWorker: { register: async () => ({ update: async () => { n++; } }), getRegistration: async () => ({ active: {} }) } });
      const seen = []; for (const version of ["a", "a", "b", "b"]) { app({ version, navigator: sw() }); await W.run(50); seen.push(n); } return seen;""")
    assert r == [1, 1, 2, 2]


def test_pinned_rows_use_the_top_bars_real_height():
    """The search row, the player and the tabs all sit at var(--top-h): it has to include the strip (offline.js --off-h)."""
    import re

    from scribe_bot.web.app import WEB
    css = (WEB / "static" / "app.css").read_text()
    assert "--top-h: calc(57px + var(--off-h, 0px));" in css
    assert not re.search(r"top: (57|64)px", css)


def test_offline_page_follows_the_light_or_dark_choice():
    from scribe_bot.web.app import WEB
    html, css = ((WEB / "static" / f).read_text() for f in ("offline.html", "offline.css"))
    assert "theme=(light|dark)" in html and html.index("theme=(light|dark)") < html.index("offline.css")   # before anything is drawn
    assert ':root[data-theme="dark"] {' in css and ':root[data-theme="dark"] .off-strip' in css
    assert css.count("prefers-color-scheme: dark") == css.count('prefers-color-scheme: dark) { :root:not([data-theme="light"])')


# ---------- the saved copy stays on the phone (Brian, 2026-12-22) ----------

PROTECT = """
const FOX = "Mozilla/5.0 (Android 15; Mobile; rv:146.0) Gecko/146.0 Firefox/146.0", asks = [];
const phone = (o) => W.page("/tasks", PAGE, ["offline.js"], { media: o && o.mouse ? [] : ["(pointer: coarse)"], navigator: { userAgent: FOX,
  storage: { persisted: async () => !!(o && o.kept), persist: () => { asks.push(1); return o ? Promise.resolve(o.answer) : new Promise(() => {}); } } } });
W.net = (u) => u === "/offline/pack.json" ? { json: PACK } : okPing;
const asked = () => W.store["sb-off-asked"];
"""


def protect(scenario):
    return run(PROTECT + scenario, PAGE=page_with('<p id="t">Text</p><a id="l" href="/people">P</a><button id="b">B</button>'))


def test_firefox_is_asked_once_to_keep_the_saved_copy():
    r = protect("""let p = phone({ answer: true }); await W.run(10); const before = asks.length; p.$("#t").click(); await W.run(10);
      const first = [asks.length, asked()]; p.$("#t").click(); p = phone({ answer: true }); await W.run(10); p.$("#t").click(); await W.run(10);
      return { before, first, all: asks.length, notes: p.notes.length };""")
    assert r["before"] == 0 and r["first"] == [1, "yes"] and r["all"] == 1


def test_a_no_is_remembered_and_not_asked_again():
    r = protect("""for (let i = 0; i < 3; i++) { const p = phone({ answer: false }); await W.run(10); p.$("#t").click(); await W.run(10); }
      return [asks.length, asked()];""")
    assert r == [1, "no"]


def test_an_unanswered_question_is_asked_at_most_three_times():
    r = protect("""for (let i = 0; i < 6; i++) { const p = phone(); await W.run(10); p.$("#t").click(); await W.run(10); }
      return [asks.length, asked()];""")
    assert r == [3, "3"]


def test_a_tap_that_opens_a_page_does_not_ask():
    r = protect("""const p = phone({ answer: true }); await W.run(10); p.$("#l").click(); await W.run(10); const link = asks.length;
      p.$("#b").click(); await W.run(10); return [link, asks.length];""")
    assert r == [0, 1]


def test_no_question_without_a_copy_on_a_computer_or_when_already_kept():
    r = protect("""const at = W.store["sb-off-saved"]; delete W.store["sb-off-saved"]; let p = phone({ answer: true }); await W.run(10);
      p.$("#t").click(); await W.run(10); const none = asks.length; W.store["sb-off-saved"] = at;
      p = phone({ answer: true, mouse: true }); await W.run(10); p.$("#t").click(); await W.run(10); const computer = asks.length;
      p = phone({ answer: true, kept: true }); await W.run(10); p.$("#t").click(); await W.run(10);
      return [none, computer, asks.length, asked()];""")
    assert r == [0, 0, 0, "yes"]
