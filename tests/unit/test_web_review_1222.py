"""Web review, 2026-12-22: the app's own pages (offline mode has test_offline.py and test_offline_ticks.py)."""
import re
from datetime import date, timedelta

import pytest

from scribe_bot.web.app import WEB
from tests.unit.jsrun import js
from tests.unit.test_web_pages import env  # noqa: F401  (fixture)

STATIC = WEB / "static"
HOT_DUE = re.compile(r's-pill hot" href="[^"]*"><b>\d+</b> due')
WORDS = ("2 weeks", "10 days", "1-2 weeks", "15th of January")   # as text these sort before "2026-…"


def block(name, inside, start="\n(function () {", end="\n})();"):
    """One self-contained part of a page script: the "(function () { … })();" that has `inside` in it."""
    s = (STATIC / name).read_text()
    assert s.count(inside) == 1, inside
    i = s.index(inside)
    return s[s.rindex(start, 0, i + len(inside)):s.index(end, i) + len(end)]


# ---------- M5: a due date in words is never "Overdue" ----------

@pytest.mark.parametrize("words", WORDS)
def test_a_due_in_words_is_never_overdue(env, words):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE task SET due = ?, inbox = 0", (words,)); conn.commit()
    for url in ("/", "/tasks", "/tasks?tab=waiting", "/tasks?tab=all", "/people/2", "/conversations/1"):
        page = client.get(url).text
        assert "Overdue" not in page, url
    assert " late</span>" not in client.get("/people/2").text
    assert not HOT_DUE.search(client.get("/").text)


def test_real_dates_are_still_overdue(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE task SET due = ?, inbox = 0", ((date.today() - timedelta(days=2)).isoformat(),)); conn.commit()
    assert "Overdue · " in client.get("/tasks").text and " late</span>" in client.get("/people/2").text
    assert HOT_DUE.search(client.get("/").text)


# ---------- M13: an empty search says so, not "you have none" ----------

@pytest.mark.parametrize("url, says", [
    ("/conversations?q=zzqq", "No talks match “zzqq”"), ("/tasks?tab=all&q=zzqq", "No tasks match “zzqq”"),
    ("/tasks?tab=waiting&q=zzqq", "No tasks match “zzqq”"), ("/tasks?show=done&q=zz%3Cb%3E", "No tasks match “zz&lt;b&gt;”"),
    ("/tasks?show=done&person=2", "No tasks match"), ("/conversations?type=interview", "No talks match")])
def test_an_empty_search_or_filter_says_so(env, url, says):  # noqa: F811
    page = env[0].get(url).text
    assert says in page and "Try clearing" in page
    assert "All clear" not in page and "No conversations yet" not in page and "Nobody owes" not in page and "Nothing done" not in page


def test_an_empty_list_without_a_search_reads_as_before(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE task SET status = 'dropped'"); conn.execute("UPDATE conversation SET deleted_at = created_at"); conn.commit()
    assert "All clear" in client.get("/tasks").text and "No conversations yet" in client.get("/conversations").text


# ---------- M14: a talk or tag name can't put code on the page ----------

def test_the_page_outline_shows_names_as_plain_text():
    names = [{"id": 'g-#-q"><svg/onload=alert(1)>', "t": '# q"><svg/onload=alert(1)>'}, {"id": "g-r&d", "t": "# R&D"},
             {"id": "g-x", "t": "# <img src=x>"}]
    r = js("""const W = new World(), p = W.page("/conversations", '<html><body><main id="content"><div id="conv-list"></div></main></body></html>', []);
      for (const n of NAMES) { const h = p.document.createElement("h2"); h.className = "list-head"; h.id = n.id; h.textContent = n.t; p.$("#conv-list").appendChild(h); }
      p.document.documentElement.scrollHeight = 5000; require("vm").runInContext(RAIL, p); await W.run(500); const out = p.$(".rail-out");
      return { links: p.$$(".rail-out > a").map((a) => [a.getAttribute("href"), a.textContent]), tags: [...new Set(out.querySelectorAll("*").map((e) => e.tagName))].sort() };""",
           NAMES=names, RAIL=block("app.js", "function sideScrolls()"))
    assert r["tags"] == ["A", "I"]
    assert r["links"][1:] == [["#" + n["id"], n["t"]] for n in names]


# ---------- L3, L4: Firefox double-tap, and a sheet left hanging ----------

def test_double_tap_selects_a_word_in_firefox_too():
    """Firefox has no caretRangeFromPoint; only the transcript's tap-to-play knew the other way."""
    code = (STATIC / "ui.js").read_text()
    assert "document.caretRangeFromPoint" not in code and "sbCaret(" in code
    r = js("""const W = new World(), p = W.page("/", "<main>x</main>", []), n = { n: 1 }; require("vm").runInContext(CARET, p); const none = p.sbCaret(1, 2);
      p.document.caretPositionFromPoint = (x, y) => ({ offsetNode: n, offset: x + y }); const ff = p.sbCaret(1, 2);
      delete p.document.caretPositionFromPoint; p.document.caretRangeFromPoint = (x, y) => ({ startContainer: n, startOffset: x * 10 });
      return [none, ff, p.sbCaret(1, 2)];""", CARET=block("app.js", "window.sbCaret = ", start="window.sbCaret = ", end="\n};"))
    assert r == [None, {"node": {"n": 1}, "offset": 3}, {"node": {"n": 1}, "offset": 10}]


def test_a_sheet_drag_the_phone_takes_over_springs_back():
    r = js("""const W = new World(), p = W.page("/", '<details class="fx-sheet" open><div class="fx-body"><div class="fx-grab"></div></div></details>', []);
      require("vm").runInContext(DRAG, p); const b = p.$(".fx-body"), g = p.$(".fx-grab"); b.scrollTop = 0; b._h = 300;
      const t = (type, y) => g.dispatchEvent(new Ev(type, { bubbles: true, touches: [{ clientY: y }] }));
      t("touchstart", 0); t("touchmove", 200); const mid = b.style.transform; t("touchcancel", 200); await W.run(1000);
      const after = [b.style.transform, p.$("details").open]; t("touchstart", 0); t("touchmove", 200); t("touchend", 200); await W.run(1000);
      return [mid, after, p.$("details").open];""", DRAG=block("app.js", "d = { b: b, y: e.touches[0].clientY"))
    assert r == ["translateY(200px)", ["", True], False]


# ---------- The app's real pages with its real scripts (Node, fake network) ----------

LIVE = """
let answer = () => ({ json: { ok: true, undo: { id: 41, label: "Marked done" } } }), on = true;
const W = new World(); W.net = (u, init) => !on ? "down" : (init.method || "GET") === "POST" ? answer(u, init) : u === "/ping" ? { status: 204 } : u.startsWith("/gone") ? { json: { last: 0, gone: [] } } : { text: PAGE };
const asked = [];   // htmx itself isn't run: this notes the refreshes the page asks it for
const open = async (url, nav) => { const p = W.page(url, PAGE, [], { nav }); p.htmx = { config: {}, process: (e) => { if (e.getAttribute && e.getAttribute("hx-trigger") === "load") asked.push(e); }, ajax: (m, u, o) => asked.push(o) };
  p.sbNote = undefined; for (const f of ["app.js", "ui.js", "offline.js"]) { p.document.currentScript = null; require("vm").runInContext(World.file(f), p); }
  await W.run(50); return p; };
const note = (p) => { const n = p.$("#net-note"); return n && !n.hidden ? n.textContent : null; };
const bar = (p) => { const b = p.$("#undo-bar"); return b && !b.hidden ? b.querySelector(".undo-label").textContent : null; };
const htmxDone = (p, f, status) => {   // like htmx 2.0.4: after a good answer the new rows are in place first, so the form has left the page
  if (status === 200) f.closest(".item").remove();
  const xhr = { status, responseText: "" }, d = { elt: f, xhr, successful: status >= 200 && status < 400 };
  f.dispatchEvent(new Ev("htmx:afterRequest", { bubbles: true, detail: d })); if (!status) f.dispatchEvent(new Ev("htmx:sendError", { bubbles: true, detail: d })); else if (status >= 400) f.dispatchEvent(new Ev("htmx:responseError", { bubbles: true, detail: d })); };
"""


def live(client, url, scenario, **kw):
    return js(LIVE + f"const p = await open({url!r}, null);\n" + scenario, PAGE=client.get(url).text, **kw)


# ---------- M6, L7: ticks on a talk's own page, and Undo while offline ----------

def test_a_tick_on_a_talk_page_is_kept_offline(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """on = false; p.sbOffline.probe(); await W.run(100);
      const f = p.$('#task-1 form.tick-f'), row = p.$("#task-1"), sub = f.requestSubmit(); await W.run(10);
      const a = { stopped: sub.defaultPrevented, filled: row.classList.contains("qa-flip"), queue: W.queue().map((i) => i.url), bar: bar(p) };
      p.$("#undo-bar form").requestSubmit(); await W.run(10);
      const b = { filled: row.classList.contains("qa-flip"), queue: W.queue().length }; f.requestSubmit(); f.requestSubmit(); await W.run(10);
      return { a, b, twice: [row.classList.contains("qa-flip"), W.queue().length], posts: W.sent().length };""")
    assert r["a"] == {"stopped": True, "filled": True, "queue": ["/tasks/1/done"],
                      "bar": "Saved on this phone. It will be sent when you're back online."}
    assert r["b"] == {"filled": False, "queue": 0} and r["twice"] == [False, 0] and r["posts"] == 0


def test_a_talk_page_tick_with_no_answer_is_kept_not_flipped_back(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """const f = p.$('#task-1 form.tick-f'), sub = f.requestSubmit(); on = false; const early = W.queue().map((i) => i.url);
      htmxDone(p, f, 0); await W.run(100); return { stopped: sub.defaultPrevented, early, late: W.queue().map((i) => i.url), filled: p.$("#task-1").classList.contains("qa-flip"), note: note(p), bar: bar(p) };""")
    assert r["stopped"] is False and r["early"] == r["late"] == ["/tasks/1/done"]
    assert r["filled"] is True and r["note"] is None and r["bar"].startswith("Saved on this phone")


def test_a_talk_page_tick_the_m14_refuses_flips_back_and_says_why(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """const f = p.$('#task-1 form.tick-f'); f.requestSubmit(); htmxDone(p, f, 500); await W.run(100);
      const no = { filled: p.$("#task-1").classList.contains("qa-flip"), left: W.queue().length, note: note(p) }; f.requestSubmit(); const sending = W.queue().length;
      htmxDone(p, f, 200); await W.run(60000); return { no, sending, left: W.queue().length, posts: W.sent().length };""")
    assert r["no"]["filled"] is False and r["no"]["left"] == 0 and "Something went wrong" in r["no"]["note"]
    assert r["sending"] == 1 and r["left"] == 0 and r["posts"] == 0   # htmx sent it: never a second time by the queue


def test_undo_on_an_offline_tick_on_tasks(env):  # noqa: F811
    r = live(env[0], "/tasks", """on = false; p.sbOffline.probe(); await W.run(100); p.$('#task-1 form.tick-f').requestSubmit(); await W.run(1000);
      const gone = !p.$("#task-1"), q = W.queue().map((i) => i.url); p.$("#undo-bar form").requestSubmit(); await W.run(1000);
      return { gone, q, back: !!p.$("#task-1"), left: W.queue().length, posts: W.sent().length, reloads: p.reloads };""")
    assert r == {"gone": True, "q": ["/tasks/1/done"], "back": True, "left": 0, "posts": 0, "reloads": 0}


def test_undo_of_a_sent_tick_counts_offline_too(env):  # noqa: F811
    r = live(env[0], "/tasks", """p.$('#task-1 form.tick-f').requestSubmit(); await W.run(1000); const a = p.sbOffline.state("1");
      p.$("#undo-bar form").requestSubmit(); await W.run(1000); return [a, p.sbOffline.state("1"), W.posts.filter((x) => x.m === "POST").map((x) => x.url)];""")
    assert r == ["done", "", ["/tasks/1/done", "/undo/41"]]


# ---------- M10: a failed send never throws away the page or what he typed ----------

def test_a_failed_undo_keeps_the_page_and_offers_undo_again(env):  # noqa: F811
    r = live(env[0], "/tasks", """p.$('#task-1 form.tick-f').requestSubmit(); await W.run(1000); answer = () => ({ status: 500, text: "" });
      p.$("#undo-bar form").requestSubmit(); await W.run(1000); const no = { row: !!p.$("#task-1"), note: note(p), bar: bar(p) };
      answer = () => ({ json: { ok: true } }); p.$("#undo-bar form").requestSubmit(); await W.run(5000); return { no, back: !!p.$("#task-1"), reloads: p.reloads };""")
    assert r["no"]["row"] is False and "Something went wrong" in r["no"]["note"] and r["no"]["bar"] == "Marked done"
    assert r["back"] is True and r["reloads"] == 0


def test_a_tick_refused_because_the_task_is_gone_refreshes_the_list(env):  # noqa: F811
    r = live(env[0], "/tasks", """answer = () => ({ status: 410, json: { detail: "That task was deleted on another device" } });
      p.$('#task-1 form.tick-f').requestSubmit(); await W.run(1000); return { note: note(p), asked: asked.map((e) => e.getAttribute("hx-select")), reloads: p.reloads };""")
    assert r == {"note": "That task was deleted on another device", "asked": ["#content"], "reloads": 0}


FIX = """const el = p.$("#transcript .line [data-edit-url]"), before = el.textContent; p.ScribeEdit(el); const box = () => p.$("form.inline-edit textarea");
  box().value = "The words he typed"; p.$("form.inline-edit").requestSubmit(); await W.run(50);
"""


def test_a_line_fix_that_fails_keeps_the_typed_words(env):  # noqa: F811
    r = live(env[0], "/conversations/1?tx=1", "answer = () => 'down';" + FIX + """await W.run(5000);
      const a = { typed: box() && box().value, line: el.textContent === before, reloads: p.reloads, note: note(p), says: p.$("form.inline-edit").textContent, focus: p.document.activeElement === p.document.body };
      answer = () => ({ json: { lines: [], undo: null } }); p.$("form.inline-edit .edit-again").click(); await W.run(50);
      return { a, sent: W.posts.filter((x) => x.m === "POST").map((x) => x.body.text), open: !!box(), shown: el.textContent };""")
    a = r["a"]
    assert a["typed"] == "The words he typed" and a["line"] is True and a["reloads"] == 0
    assert "Can't reach" in a["note"] and "Didn't save" in a["says"] and a["focus"] is True   # never pulls the keyboard up by itself
    assert r["sent"] == ["The words he typed"] * 2 and r["open"] is False and r["shown"] == "The words he typed"


def test_a_failed_speaker_fix_goes_back_without_a_reload(env):  # noqa: F811
    r = live(env[0], "/conversations/1?tx=1", """answer = () => ({ status: 500, text: "" }); const l = p.$("#transcript .line"), sp = l.dataset.sp, name = l.querySelector(".who").textContent;
      l.querySelector(".who").click(); await W.run(20); const other = p.$$(".fix-menu [data-sp]").find((b) => b.dataset.sp !== sp); other.click(); const mid = l.dataset.sp !== sp; await W.run(5000);
      return { mid, back: l.dataset.sp === sp && l.querySelector(".who").textContent === name, reloads: p.reloads, note: note(p) };""")
    assert r["mid"] and r["back"] and r["reloads"] == 0 and "Something went wrong" in r["note"]


def test_a_tag_that_fails_to_save_keeps_the_word(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """answer = () => "down"; const f = p.$('#tags form[action$="/tags"]'), i = f.querySelector("[name=name]"); i.value = "budget"; f.requestSubmit();
      const pending = p.$$(".tag-pending").length; await W.run(3000); return { pending, left: p.$$(".tag-pending").length, word: i.value, reloads: p.reloads, note: note(p) };""")
    assert r["pending"] == 1 and r["left"] == 0 and r["word"] == "budget" and r["reloads"] == 0 and "Can't reach" in r["note"]


# ---------- M10, M12: lists catch up in place, and never while he types ----------

def test_going_back_to_a_list_brings_it_up_to_date(env):  # noqa: F811
    r = live(env[0], "/tasks", """p.dispatchEvent(new Ev("pageshow", { persisted: true })); await W.run(100); const e = asked[0];
      return { n: asked.length, url: e.getAttribute("hx-get"), sel: e.getAttribute("hx-select"), swap: e.getAttribute("hx-swap"), silent: e.hasAttribute("data-quiet"), reloads: p.reloads };""")
    assert r == {"n": 1, "url": "/tasks", "sel": "#content", "swap": "outerHTML", "silent": True, "reloads": 0}


def test_a_refresh_that_arrives_while_he_types_is_dropped_and_asked_again(env):  # noqa: F811
    r = live(env[0], "/tasks", """p.sbRefresh(); await W.run(100); const s = asked[0], c = p.$("#content"), i = c.querySelector("input[name=q]"); i.focus();
      const d = { requestConfig: { elt: s }, elt: c, target: c, xhr: { status: 200 }, shouldSwap: true }; c.dispatchEvent(new Ev("htmx:beforeSwap", { bubbles: true, detail: d })); await W.run(3000); const n = asked.length;
      i.blur(); await W.run(3000); const e = { requestConfig: { elt: s }, elt: c, target: c, xhr: { status: 200 }, shouldSwap: true }; c.dispatchEvent(new Ev("htmx:beforeSwap", { bubbles: true, detail: e }));
      return { first: d.shouldSwap, n, later: asked.length, second: e.shouldSwap, own: p.sbBgSwap({ detail: d }) };""")
    assert r == {"first": False, "n": 1, "later": 2, "second": True, "own": True}


def test_a_refreshed_list_keeps_its_place(env):  # noqa: F811
    """Found in the browser check at computer size: the page jumped, and the row open in the preview lost its colour."""
    r = live(env[0], "/conversations", """p.sbRefresh(); await W.run(100); const s = asked[0], c = p.$("#content"), fresh = c.cloneNode(true), row = p.$("#conv-list .item"); row.classList.add("current"); p.scrollY = 300;
      const x = p.document.createElement("details"); x.id = "folded"; x.open = true; c.appendChild(x); const y = x.cloneNode(true); y.open = false; fresh.appendChild(y);
      const ev = (type, el) => el.dispatchEvent(new Ev(type, { bubbles: true, detail: { requestConfig: { elt: s }, elt: el, target: c, xhr: { status: 200 }, shouldSwap: true } }));
      ev("htmx:beforeSwap", c); c.replaceWith(fresh); p.scrollY = 2948; ev("htmx:afterSwap", fresh); const mid = p.scrollY; p.scrollY = 310; ev("htmx:afterSettle", fresh); const soon = p.scrollY; p.scrollY = 254; await W.run(100);   // the list's own scripts moved things after
      return { mid, soon, y: p.scrollY, row: p.$$("#conv-list .item.current").length, open: p.$("#folded").open };""")
    assert r == {"mid": 300, "soon": 300, "y": 300, "row": 1, "open": True}


def test_a_list_waits_while_he_types_or_has_a_sheet_open(env):  # noqa: F811
    r = live(env[0], "/tasks", """const i = p.$('#content input[type=search], #content input[name=q]'); i.focus(); p.sbRefresh(); await W.run(6000); const typing = asked.length; i.blur(); i.value = "bud"; await W.run(6000);
      const text = asked.length; i.value = ""; const d = p.$("details.fx-sheet"); d.open = true; await W.run(6000); const sheet = asked.length; d.open = false; await W.run(6000);
      return [typing, text, sheet, asked.length];""")
    assert r == [0, 0, 0, 1]


def test_a_talk_page_only_refreshes_its_task_lists(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """p.sbRefresh(); await W.run(100); const e = asked.filter((x) => x.getAttribute)[0]; return [e.getAttribute("hx-select"), e.getAttribute("hx-select-oob"), p.reloads];""")
    assert r[0] == "#sec-owe" and r[1] in ("#check-strip", None) and r[2] == 0


def test_waiting_ticks_sent_in_the_background_do_not_reload_the_page(env):  # noqa: F811
    page = env[0].get("/tasks").text
    r = js(LIVE + """W.store["sb-off-queue"] = JSON.stringify([{ url: "/tasks/2/done", at: W.now - 60000 }]); const p = await open("/tasks", null); await W.run(3000);
      return { sent: W.sent(), reloads: p.reloads, asked: asked.length, strip: p.$(".off-strip") ? 1 : 0 };""", PAGE=page)
    assert r["sent"] == ["/tasks/2/done"] and r["reloads"] == 0 and r["asked"] == 1


# ---------- L1, L2: the bulk buttons on Talks and Inbox ----------

def test_a_failed_bulk_button_on_talks_goes_back_to_normal(env):  # noqa: F811
    r = live(env[0], "/conversations?q=sync", """answer = () => "down"; p.$("[data-pick-start], [data-pick-mode]").click(); p.$("[data-pick-all]").click(); const b = p.$('[data-pick-act="trash"]'), lab = b.querySelector("span").textContent;
      b.click(); await W.run(200); const a = { label: b.querySelector("span").textContent === lab, busy: b.classList.contains("busy"), off: b.disabled, note: note(p) };
      answer = () => ({ text: "ok" }); b.click(); await W.run(200); return { a, went: p.went, reloads: p.reloads };""")
    assert r["a"] == {"label": True, "busy": False, "off": False, "note": "Can't reach the M14. Check Tailscale is on, then try again."}
    assert r["went"] == ["https://x.test/conversations?q=sync"] or r["reloads"] == 1   # his search stays


def test_a_failed_bulk_button_on_inbox_says_why():
    code = (STATIC / "app.js").read_text(); i = code.index('fetch("/inbox/bulk"')
    after = code[i:i + 700]
    assert "sbFail(0)" in after and 'classList.remove("busy")' in after and "Try again" not in after


# ---------- Second look, 2026-12-23: an offline tick never lands on another task ----------

def test_a_tick_kept_offline_is_refused_when_its_task_was_replaced(env):  # noqa: F811
    client, conn, _ = env
    old = conn.execute("SELECT max(id) FROM task").fetchone()[0]
    conn.execute("DELETE FROM task WHERE id = ?", (old,))   # the AI ran again on that talk: its tasks are replaced
    conn.execute("INSERT INTO task (title, confidence, created_at, updated_at) VALUES ('Email the landlord', 1, 'x', 'x')"); conn.commit()
    r = client.post(f"/tasks/{old}/done", data={"waited": "3600"}, headers={"X-Quick": "1"})
    assert r.status_code == 404 and "isn't here any more" in r.json()["detail"]
    assert conn.execute("SELECT status FROM task WHERE title = 'Email the landlord'").fetchone()[0] == "open"
