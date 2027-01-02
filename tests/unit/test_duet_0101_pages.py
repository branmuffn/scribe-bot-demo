"""Claude Duet's finds of January 1, 2027, in the pages' own code: each run for real in Node with a fake network (made-up data only)."""

import pytest

from tests.unit.jsrun import js
from tests.unit.test_offline_ticks import run as offline
from tests.unit.test_web_pages import env, one  # noqa: F401
from tests.unit.test_web_review_1222 import LIVE, live

POST = {"sec-fetch-site": "same-origin"}


# ---------- Offline: ticks ----------

def test_02_a_third_tap_is_not_lost_when_the_first_had_no_answer():
    r = offline("""W.net = () => "down"; const p = app(); await W.run(10);
      await tick(p, "/tasks/1/done"); await W.run(100); p.sbOffline.add("/tasks/1/reopen"); p.sbOffline.add("/tasks/1/done"); const q = W.queue().map((i) => i.url);
      W.net = () => okTick; W.posts = []; await W.run(120000); return { q, sent: W.sent(), left: W.queue().length };""")
    assert r == {"q": ["/tasks/1/done"], "sent": ["/tasks/1/done"], "left": 0}


def test_02_five_taps_after_a_lost_one_still_end_with_the_last():
    r = offline("""W.net = () => "down"; const p = app(); await W.run(10); await tick(p, "/tasks/1/done"); await W.run(100);
      for (const w of ["reopen", "done", "reopen"]) p.sbOffline.add("/tasks/1/" + w); return W.queue().map((i) => i.url);""")
    assert r == ["/tasks/1/reopen"]


def test_44_a_kept_tick_comes_back_when_the_next_one_gets_an_error():
    r = offline("""let status = 0; W.net = (u) => !isTick(u) ? okPing : status ? { status, text: "" } : "down"; const p = app(); await W.run(10);
      await tick(p, "/tasks/1/reopen"); status = 500; await tick(p, "/tasks/1/done"); const kept = W.queue().map((i) => i.url);
      W.net = () => okTick; W.posts = []; await W.run(120000); return { kept, sent: W.sent(), left: W.queue().length };""")
    assert r == {"kept": ["/tasks/1/reopen"], "sent": ["/tasks/1/reopen"], "left": 0}


def test_44_a_kept_tick_of_a_deleted_task_stays_away():
    r = offline("""let status = 0; W.net = (u) => !isTick(u) ? okPing : status ? { status, text: "" } : "down"; const p = app(); await W.run(10);
      await tick(p, "/tasks/1/reopen"); status = 410; await tick(p, "/tasks/1/done"); return W.queue().length;""")
    assert r == 0


def test_10_the_offline_page_never_leads_to_another_website():
    r = offline("""const out = {}; W.net = () => ({ text: "<html>", headers: { "cache-control": "max-age=300" } });
      for (const f of ["/.//evil.example/x", "/a/..//evil.example", "/%2e//evil.example", "//evil.example", "/tasks?x=1"]) {
        const p = W.page("/offline/?f=" + encodeURIComponent(f), OFFLINE, ["offline.js", "offline-view.js"], { bare: true }); await W.run(9000); out[f] = p.went; W.close(p); }
      return out;""")
    assert r.pop("/tasks?x=1") == ["/tasks?x=1"] and set(map(tuple, r.values())) == {()}, r


def test_46_a_copy_saved_with_a_clock_that_was_ahead_is_replaced():
    r = offline("""W.store["sb-off-saved"] = String(W.now + 864e5); W.net = (u) => isTick(u) ? okTick : u.startsWith("/offline/pack") ? { json: PACK } : okPing;
      const p = app(); await tick(p, "/tasks/1/done"); const told = p.sbOffline.state("1"); await W.run(60000);
      return { told, packs: W.posts.filter((x) => x.url.startsWith("/offline/pack")).length, saved: +W.store["sb-off-saved"] <= W.now };""")
    assert r == {"told": "done", "packs": 1, "saved": True}


def test_48_offline_tasks_counts_only_the_open_ones():
    r = offline("""W.net = () => "down"; const p = copy("#/tasks"), n = () => p.$(".ov-sub").textContent; await W.run(50); const a = n();
      p.$('[data-task="1"]').click(); await W.run(50); const b = n(); p.$('[data-task="1"]').click(); await W.run(50); return [a, b, n()];""")
    assert r == ["2 open", "1 open", "2 open"]


def test_49_the_offline_page_and_the_live_page_say_the_same_time(env, monkeypatch):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE conversation SET started_at = '2026-12-21T02:12:00+00:00' WHERE id = 1")
    client.cookies.set("tz", "Asia/Tokyo")
    pack = client.get("/offline/pack.json").json()
    monkeypatch.setenv("TZ", "Asia/Tokyo")   # the phone's own clock, for Node
    off = offline("""W.net = () => "down"; const p = copy("#/talk/1"); await W.run(50); return p.$(".ov-sub").textContent;""", pack=pack)
    assert "Dec 21, 11:12 AM" in off.replace("\u202f", " ") and "Dec 21, 11:12 AM" in client.get("/conversations/1").text


# ---------- The app's worker and the preview beside a list ----------

def test_22_a_page_that_came_from_the_copy_has_the_copy_behind_it_again(env):  # noqa: F811
    """While the offline page is still open it is the change-over he asked for; without it the phone brought the page back."""
    from tests.unit.test_offline import MAIN
    r = js(MAIN + """let open = []; w.self.clients.matchAll = async (o) => (o.includeUncontrolled ? open.map((url) => ({ url })) : []); net = hang; const out = {};
      open = ["https://x/offline/?f=%2Ftasks#/tasks"]; out.over = await go("/tasks", 60000, "/offline/?f=%2Ftasks");
      open = ["https://x/people"]; out.back = [await go("/tasks", 3999, "/offline/?f=%2Ftasks"), await go("/tasks", 4000, "/offline/?f=%2Ftasks")];
      net = async () => live; out.live = await go("/tasks", 0, "/offline/?f=%2Ftasks"); return out;""", WORKER=env[0].get("/sw.js").text)
    assert r == {"over": "waiting", "back": ["waiting", "/offline/?f=%2Ftasks#/tasks"], "live": 200}


PANE = """
const W = new World({ net: () => ({ text: "" }) });
const p = W.page("/conversations", `<html data-pane="right"><body><main id="content"><div id="conv-list"><div class="item" data-id="7"><a class="item-link" href="/conversations/7">Talk</a></div></div></main>
  <aside id="rpane" class="empty"><iframe data-rpane-frame></iframe></aside></body></html>`, ["ui.js"], { media: ["min-width"] }); await W.run(50);
const f = p.$("[data-rpane-frame]"), shows = (path) => { f.contentWindow = { location: { pathname: path } }; f.dispatchEvent(new Ev("load")); };
Object.defineProperty(f, "src", { set(v) { f.setAttribute("src", v); } });
p.$(".item-link").click();
const now = () => ({ src: f.getAttribute("src"), shut: p.$("#rpane").classList.contains("empty"), reloads: p.reloads });
"""


def test_21_a_slow_talk_in_the_preview_shows_its_saved_copy_and_then_itself():
    r = js(PANE + """const a = now(); shows("/offline/"); const copy = now(); shows("/conversations/7"); const talk = now(); shows("/conversations"); return { a, copy, talk, left: now() };""")
    on = {"src": "/conversations/7", "shut": False, "reloads": 0}
    assert r["a"] == r["copy"] == r["talk"] == on and r["left"]["shut"] and r["left"]["reloads"] == 1


# ---------- Quick taps (fast.js) ----------

LINE = """p.navigator.sendBeacon = (u, b) => { beacons.push([u, String(b)]); return true; }; const beacons = [];
      p.$("#b1").click(); await W.run(300); p.$("#b2").click(); await W.run(100); """


def test_05_a_second_tap_that_waits_is_sent_when_he_leaves_the_page():
    from tests.unit.test_fast_taps_hunt import CLEANUP, run as taps
    r = taps(CLEANUP.replace("<button id=", "<input type='hidden' name='why' value='a&b'><button id=") + LINE + """press(p, '.tabbar a[href="/tasks"]'); p.dispatchEvent(new Ev("pagehide"));
      p.dispatchEvent(new Ev("pagehide")); await W.run(5000); return { beacons, posts: posts() };""")
    assert r == {"beacons": [["/cleanup/2/done", "why=a%26b"]], "posts": ["/cleanup/1/done"]}


def test_05_a_link_that_led_nowhere_does_not_hold_the_waiting_tap_back():
    from tests.unit.test_fast_taps_hunt import CLEANUP, run as taps
    assert taps(CLEANUP + LINE + """press(p, '.tabbar a[href="/tasks"]'); await W.run(20000); return { beacons, posts: posts() };""") == {
        "beacons": [], "posts": ["/cleanup/1/done", "/cleanup/2/done"]}


# ---------- app.js ----------

def test_15_a_deleted_task_brought_back_with_undo_stays(env):  # noqa: F811
    client, conn, _ = env
    mark = client.get("/gone").json()["last"]
    for path, back in (("/tasks/1/delete", "task"), ("/conversations/1/delete", "talk"), ("/people/2/delete", "person")):
        assert client.post(path, headers=POST).status_code < 400
        gone = client.get(f"/gone?since={mark}").json()
        assert back in [g["k"] for g in gone["gone"]] and gone["last"] > mark, path
        client.post(f"/undo/{one(conn, 'SELECT max(id) FROM undo_action')}", headers=POST)
        now = client.get(f"/gone?since={mark}").json()
        assert now == {"last": gone["last"], "gone": []}, path
        mark = now["last"]


# a small htmx: what htmx 2.0.4 does with a form of ours (checked against the real one on January 1, 2027)
HTMX = """
const later = (ms, r) => new Promise((ok) => W.timers.push({ id: ++W.n, at: W.now + ms, fn: () => ok(r()), w: null }));
const mini = (p) => { const d = p.document, fire = (el, type, detail) => { const e = new Ev(type, { bubbles: true, detail }); el.dispatchEvent(e); return detail; };
  const go = (elt, verb, url) => { const g = (k) => elt.getAttribute(k), target = d.querySelector(g("hx-target") || "#" + elt.id), cfg = { elt, verb };
    return p.fetch(url, { method: verb }).then((r) => r.text().then((t) => {
      const b = fire(target, "htmx:beforeSwap", { elt, target, requestConfig: cfg, shouldSwap: r.ok, serverResponse: t, xhr: { status: r.status, responseURL: url, getResponseHeader: () => null } });
      if (b.shouldSwap && target.isConnected) { const n = parse(t).querySelector(g("hx-select")); if (n) { target.replaceWith(n); fire(n, "htmx:afterSettle", { elt, target: n, requestConfig: cfg }); } else target.remove(); }
      fire(elt, "htmx:afterRequest", { elt, requestConfig: cfg, successful: r.ok, xhr: { status: r.status } }); })); };
  d.addEventListener("submit", (e) => { const f = e.target; if (!e.defaultPrevented && f.hasAttribute("hx-post")) { e.preventDefault(); go(f, "POST", f.getAttribute("hx-post")); } });
  p.htmx.go = go; p.htmx.process = (s) => { if (s.getAttribute && s.getAttribute("hx-trigger") === "load") go(s, "GET", s.getAttribute("hx-get")); }; };
"""


@pytest.mark.parametrize("first, second", [(900, 900), (1500, 300)])   # the answers in order, and the second one first
def test_16_two_quick_ticks_on_a_talk_both_stay_ticked(env, first, second):  # noqa: F811
    r = live(env[0], "/conversations/1", HTMX + """mini(p); const page = (done) => { const d = parse(PAGE); done.forEach((id) => { const f = d.getElementById("task-" + id).querySelector("form.tick-f"); f.setAttribute("action", "/tasks/" + id + "/reopen"); });
        return "<html><body>" + d.body.innerHTML + "</body></html>"; };
      const saved = [], ms = { 1: FIRST, 2: SECOND }, was = W.net;
      W.net = (u, i) => { const m = /^\\/tasks\\/(\\d)\\/done$/.exec(u); if (m) { saved.push(m[1]); const t = page(saved); return later(ms[m[1]], () => ({ text: t })); } return u === "/conversations/1" ? { text: page(saved) } : was(u, i); };
      const tickd = (id) => { const f = p.$("#task-" + id + " form.tick-f"), flip = p.$("#task-" + id).classList.contains("qa-flip"); return /reopen$/.test(f.getAttribute("action")) !== flip; };
      p.$("#task-1 form.tick-f").requestSubmit(); await W.run(200); p.$("#task-2 form.tick-f").requestSubmit();
      const seen = []; for (let i = 0; i < 25; i++) { await W.run(100); seen.push(tickd(1) && tickd(2)); } return { saved, seen: [...new Set(seen)], waits: W.queue().length };""",
             FIRST=first, SECOND=second)
    assert r == {"saved": ["1", "2"], "seen": [True], "waits": 0}


def test_17_a_link_opened_in_a_new_tab_leaves_this_page_alone(env):  # noqa: F811
    r = live(env[0], "/conversations/1", """const out = {};
      for (const key of ["metaKey", "ctrlKey", "shiftKey", ""]) { const q = W.page("/tasks", PAGE, [], {}); q.navigator.sendBeacon = () => true; q.htmx = { config: {} };
        q.document.currentScript = null; require("vm").runInContext(World.block("app.js", 'Speed log (Brian'), q);
        const a = q.$('a[href="/people"]'); a.dispatchEvent(new Ev("click", { bubbles: true, [key]: true })); await W.run(12000); out[key] = q.went; }
      return out;""")
    assert r == {"metaKey": [], "ctrlKey": [], "shiftKey": [], "": ["https://x.test/people"]}


RECORD = """
const mics = [], made = []; let ups = 0, answer = () => "hang";
const W = new World({ net: (u) => { if (u !== "/capture/upload") return { status: 204 }; ups++; return answer(); } });
const p = W.page("/capture", '<body><main id="content"><button id="record" hidden>Record</button></main></body>', [], {});
p.MediaRecorder = class { constructor() { this.state = "inactive"; made.push(this); } static isTypeSupported() { return true; } start() { this.state = "recording"; } stop() { this.state = "inactive"; this.onstop(); } };
p.navigator.mediaDevices = { getUserMedia: async () => { mics.push(1); return { getTracks: () => [{ stop() {} }] }; } };
p.FormData = class { append() {} };
p.htmx = { config: {} }; p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p); p.document.dispatchEvent(new Ev("DOMContentLoaded")); await W.run(50);
const b = p.$("#record"), tap = async () => { b.click(); await W.run(50); }, now = () => ({ says: b.textContent, mics: mics.length, ups });
"""


def test_18_a_tap_while_a_voice_note_uploads_starts_no_new_one():
    r = js(RECORD + """b.click(); b.click(); await W.run(50); const on = now(); await tap(); const up = now(); await tap(); await tap(); return { on, up, after: now(), went: p.went };""")
    assert r["on"] == {"says": "■ Stop and save", "mics": 1, "ups": 0}   # two quick taps open the microphone once
    assert r["up"] == r["after"] == {"says": "Uploading", "mics": 1, "ups": 1} and r["went"] == []


def test_85_tap_to_try_again_sends_the_same_voice_note():
    r = js(RECORD + """answer = () => "down"; await tap(); await tap(); const no = now(); answer = () => ({ text: "ok" }); await tap(); return { no, yes: now(), went: p.went };""")
    assert r["no"] == {"says": "Didn't save · Tap to try again", "mics": 1, "ups": 1}
    assert r["yes"]["mics"] == 1 and r["yes"]["ups"] == 2 and r["went"] == ["/capture?saved=audio"]


def test_19_an_open_talk_shows_itself_when_it_is_ready(env):  # noqa: F811
    client, conn, _ = env
    part = client.get("/conversations/1?part=progress").text   # done: nothing left to show
    assert "conv-progress" not in part
    page = client.get("/conversations/1").text
    page = page.replace('<div class="conv-items">', '<div class="conv-items"><div id="conv-progress" hx-target="#conv-progress" hx-select="#conv-progress" hx-trigger="every 5s">busy</div>')
    r = js(LIVE + "const p = await open('/conversations/1', null);" + HTMX + """mini(p); const card = () => p.$("#conv-progress"), ask = async (t) => { const was = W.net; W.net = () => ({ text: t }); p.htmx.go(card(), "GET", "/x"); await W.run(10); W.net = was; return [!!card(), p.reloads]; };
      const still = await ask('<div id="conv-progress" hx-select="#conv-progress">more</div>'), box = p.document.createElement("textarea"); p.$("#content").appendChild(box); box.value = "typed";
      const typing = await ask(DONE); box.remove(); const a = p.$("#player") || p.document.createElement("audio"); a.id = "player"; p.$("#content").appendChild(a); a.paused = false; const plays = await ask(DONE); a.paused = true; return { still, typing, plays, free: await ask(DONE), again: await ask(DONE) };""", PAGE=page, DONE=part)
    assert r == {"still": [True, 0], "typing": [True, 0], "plays": [True, 0], "free": [True, 1], "again": [True, 1]}


def test_20_a_new_search_opens_at_the_top_and_a_saved_form_where_he_was():
    r = js("""const W = new World({ net: () => ({ status: 204 }) }), out = {}, kept = {};
      for (const m of ["get", "GET", "", "post"]) { const go = async (at) => { const p = W.page("/conversations", `<body><main id="content"><form id="f" ${m && `method="${m}"`} action="/conversations"><button>Show</button></form></main></body>`, [], {});
          p.sessionStorage = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; }, removeItem: (k) => { delete kept[k]; } }; p.scrollY = at; p.htmx = { config: {} };
          p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p); p.document.dispatchEvent(new Ev("DOMContentLoaded")); await W.run(50); return p; };
        const p = await go(0); p.scrollY = 2400; p.$("#f").requestSubmit(); W.close(p); out[m] = (await go(0)).scrollY; delete kept.scroll; }
      return out;""")
    assert r == {"get": 0, "GET": 0, "": 0, "post": 2400}


MERGE = """
const rows = '<div id="inbox-list">' + [1, 2].map((i) => `<details class="in-row" id="rec-${i}" data-pick-id="${i}"><summary><span data-in-cb></span><span class="r1-t">R${i}</span></summary></details>`).join("") + '</div>';
const merged = '<div id="inbox-list"><details class="in-row" id="rec-9"><summary>R1 + R2</summary></details></div>';
let list = () => ({ text: merged }); const W = new World({ net: (u, i) => u === "/inbox/merge" ? ((i.headers || {})["X-Quick"] ? { json: { ok: true, to: "/inbox#rec-9" } } : list()) : u === "/inbox" ? list() : { status: 204 } });
const p = W.page("/inbox", `<body><main id="content">${rows}<div id="in-pick" hidden><span class="pick-n"></span><div class="pk-bot"><button data-inpick="merge"><span class="pk-l">Merge</span></button></div></div></main></body>`, [], {});
const notes = []; p.htmx = { config: {}, process() {} }; p.document.currentScript = null; p.sbSmooth = () => "auto"; require("vm").runInContext(World.file("app.js"), p); p.sbNote = (t) => notes.push(t); await W.run(50);
const go = async () => { p.$$("[data-in-cb]").forEach((c) => c.click()); p.$('[data-inpick="merge"]').click(); await W.run(100); return { rows: p.$$(".in-row").filter((r) => !r.hidden).map((r) => r.id), says: p.$$(".in-merging").map((x) => x.textContent), notes }; };
"""


def test_51_a_saved_merge_never_looks_failed():
    assert js(MERGE + "return go();") == {"rows": ["rec-9"], "says": [], "notes": []}
    r = js(MERGE + "list = () => 'down'; return go();")
    assert r["rows"] == [] and r["notes"] == [] and "Merged. Reload the page to see it." in r["says"][0]


def test_51_a_merge_that_was_refused_still_puts_the_rows_back():
    r = js(MERGE.replace('{ json: { ok: true, to: "/inbox#rec-9" } }', '{ status: 400, json: { detail: "Pick two" } }') + "return go();")
    assert r == {"rows": ["rec-1", "rec-2"], "says": [], "notes": ["Pick two"]}


def test_52_the_panel_of_a_line_fixed_before_is_filled_once(env):  # noqa: F811
    r = live(env[0], "/conversations/1?tx=1", """answer = () => ({ json: { lines: [{ id: 1, start_s: 0, end_s: 4, speaker_id: 1, text: "Fixed words" }], removed: [], undo: null } });
      p.$("#player").pause = () => {}; const el = p.$("#transcript .line [data-edit-url]"); p.ScribeEdit(el); p.$("form.inline-edit textarea").value = "Fixed words"; p.$("form.inline-edit").requestSubmit(); await W.run(500);
      const d = p.$('#transcript .line[data-seg="1"] details.line-edit'), before = W.posts.length; d.open = true; d.dispatchEvent(new Ev("toggle")); await W.run(50);
      return { asks: d.hasAttribute("hx-get"), words: d.querySelector('textarea[name="text"]').value, to: d.querySelector("form.le-words").getAttribute("hx-post"), more: W.posts.slice(before).filter((x) => /segments/.test(x.url)).length };""")
    assert r == {"asks": False, "words": "Fixed words", "to": "/segments/1/text", "more": 0}


VOICES = """
const W = new World({ net: () => ({ status: 204 }) }), heard = []; let wait = [];
const p = W.page("/conversations/1", '<body><button data-voice="/a"><span class="vb-t">Voice</span></button><button data-voice="/b"><span class="vb-t">Voice</span></button></body>', [], {}), notes = []; p.sbNote = (t) => notes.push(t);
p.sbBgSwap = () => false;
p.Audio = class { constructor() { this.l = {}; } addEventListener(k, f) { this.l[k] = f; } pause() { this.on = null; wait.splice(0).forEach((x) => x.no(new Error("AbortError"))); }
  set src(v) { this._s = v; } play() { const s = this._s; return new Promise((ok, no) => wait.push({ no, ok: () => { heard.push(s); this.on = s; ok(); } })); } };
require("vm").runInContext(World.block("app.js", "R4-18: a speaker's Voice button"), p); const [a, b] = p.$$("[data-voice]"), on = () => p.$$(".playing").map((x) => x.dataset.voice);
"""


def test_53_a_second_voice_tapped_while_the_first_loads_plays():
    r = js(VOICES + """a.click(); b.click(); await W.run(10); const now = on(); wait.splice(0).forEach((x) => x.ok()); await W.run(10);
      a.click(); a.click(); a.click(); await W.run(10); return { now, heard, again: on() };""")
    assert r == {"now": ["/b"], "heard": ["/b"], "again": ["/a"]}
    assert js(VOICES + "a.click(); wait.splice(0).forEach((x) => x.no(new Error('no'))); await W.run(10); return on();") == []


def test_54_show_all_stays_open_after_a_tick():
    r = js("""const W = new World({ net: () => ({ status: 204 }) }), list = (k) => `<section id="sec-${k}"><div class="card" data-limit="5">${[1,2,3,4,5,6,7,8].map((i) => `<div class="item">${k}${i}</div>`).join("")}</div></section>`;
      const p = W.page("/conversations/1", `<body><main id="content"><div id="sec-owe">${list("mine")}${list("theirs")}</div></main></body>`, [], {}); p.htmx = { config: {} };
      p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p); await W.run(50);
      const n = () => ["mine", "theirs"].map((k) => p.$$("#sec-" + k + " .item:not(.show-all)").filter((x) => !x.hidden).length), a = n(); p.$("#sec-mine .show-all").onclick(); const b = n();
      p.$("#sec-owe").innerHTML = list("mine") + list("theirs"); p.$("#sec-owe").dispatchEvent(new Ev("htmx:afterSettle", { bubbles: true, detail: {} })); return [a, b, n()];""")
    assert r == [[5, 5], [8, 5], [8, 5]]


def test_56_space_on_a_folds_title_opens_the_fold():
    r = js("""const W = new World({ net: () => ({ status: 204 }) });
      const p = W.page("/conversations/1", '<body><main id="content"><audio id="player"></audio><details><summary id="s">How</summary></details><button id="b">B</button><div id="d"></div></main></body>', [], {}); p.htmx = { config: {} };
      const a = p.$("#player"); a.paused = true; let plays = 0; a.play = () => { plays++; }; p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p); await W.run(50); const out = {};
      for (const id of ["s", "b", "d"]) { const el = p.$("#" + id), was = plays; el.focus(); const e = new Ev("keydown", { bubbles: true, key: " " }); el.dispatchEvent(e); out[id] = [e.defaultPrevented, plays - was]; } return out;""")
    assert r == {"s": [False, 0], "b": [False, 0], "d": [True, 1]}


def test_55_files_added_during_an_upload_join_the_line():
    r = js("""const sent = [], W = new World({ net: () => ({ json: { known: {} } }) }), p = W.page("/capture", '<body><main id="content"></main></body>', [], {});
      p.htmx = { config: {} }; p.XMLHttpRequest = class { constructor() { this.upload = {}; } open() {} setRequestHeader() {} send(fd) { sent.push(fd.get("file")); this.status = 200; this.responseText = JSON.stringify({ results: [{ result: "audio" }] }); W.timers.push({ id: ++W.n, at: W.now + 1000, fn: () => this.onload(), w: null }); } };
      p.FormData = class { constructor() { this.v = {}; } append(k, v) { this.v[k] = v.name || v; } get(k) { return this.v[k]; } };
      p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p); await W.run(50); const f = (name) => ({ name, size: 10 });
      p.ScribeUpload([f("a.txt")], false); await W.run(500); p.ScribeUpload([f("b.txt")]); await W.run(5000); return { sent, rows: p.$$(".up-row").map((x) => x.querySelector(".up-st").textContent) };""")
    assert r["sent"] == ["a.txt", "b.txt"] and len(r["rows"]) == 2, r


FORMS = """
const W = new World({ net: () => ({ status: 204 }) }), went = [];
const p = W.page("/tasks", `<body><main id="content"><form id="ask" method="post" action="/x" data-confirm="Delete forever?"><button>Delete</button></form><form id="add" method="post" action="/tasks/add"><button>Add task</button></form></main>
  <dialog id="ask-box"></dialog></body>`.replace('<dialog id="ask-box"></dialog>', `<dialog id="ask"><p id="ask-text"></p><button type="button" data-ask="yes"></button><button type="button" data-ask="no"></button></dialog>`).replace('<form id="ask"', '<form id="del"'), [], {});
const box = p.$("#ask"); box.showModal = () => { box.open = true; }; box.close = () => { box.open = false; }; p.htmx = { config: {} };
p.document.currentScript = null; require("vm").runInContext(World.file("app.js"), p);
p.addEventListener("submit", (e) => { if (!e.defaultPrevented) went.push(e.target.id); });   // what the browser would really send
await W.run(50);
"""


def test_38_cancel_in_the_question_box_sends_nothing():
    r = js(FORMS + """const out = {}; for (const [k, act] of [["cancel", () => p.$('[data-ask="no"]').onclick()], ["escape", () => box.onclose()], ["beside", () => box.onclick({ target: box })], ["yes", () => p.$('[data-ask="yes"]').onclick()]]) {
        p.$("#del").requestSubmit(p.$("#del button")); const asks = box.open && p.$("#ask-text").textContent; act(); await W.run(50); out[k] = [asks, box.open, went.splice(0)]; } return out;""")
    q = "Delete forever?"
    assert r == {"cancel": [q, False, []], "escape": [q, False, []], "beside": [q, False, []], "yes": [q, False, ["del"]]}


def test_40_a_plain_form_goes_once_on_a_double_tap():
    r = js(FORMS + """const tap = () => p.$("#add").requestSubmit(p.$("#add button")), n = () => went.splice(0).length;
      tap(); tap(); await W.run(1000); tap(); const twice = n(); await W.run(4000); tap(); const later = n(); tap(); p.dispatchEvent(new Ev("pageshow", { persisted: true })); tap(); return { twice, later, back: n() };""")
    assert r == {"twice": 1, "later": 1, "back": 1}


def test_50_merging_people_says_that_undo_works(env):  # noqa: F811
    client, conn, _ = env
    a, b = (conn.execute("INSERT INTO person (name, created_at) VALUES (?, '2026-12-01')", (n,)).lastrowid for n in ("Pat Made Up", "Sam Made Up"))
    for url in (f"/people/{a}/merge?into={b}", f"/people/merge-many?ids={a},{b}"):
        text = client.get(url).text.replace("&#39;", "'")
        assert "You can Undo for 10 minutes" in text and "can't be undone" not in text, url
    for path, data in ((f"/people/{a}/merge", {"into": b}), ("/people/merge-many", {"ids": f"{a},{b}", "into": b})):
        assert client.post(path, headers=POST, data=data).status_code < 400
        assert one(conn, "SELECT count(*) FROM person WHERE id IN (?, ?)", a, b) == 1
        client.post(f"/undo/{one(conn, 'SELECT max(id) FROM undo_action')}", headers=POST)
        assert one(conn, "SELECT count(*) FROM person WHERE id IN (?, ?)", a, b) == 2, path
