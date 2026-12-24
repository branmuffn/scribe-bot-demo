"""Taps that got lost or answered wrongly on a slow line (2026-12-24, after static/fast.js), in the small fake page."""

FAKE = """
const HTMX = `window.htmx = { config: {}, process() {}, trigger(s) { const g = (k) => s.getAttribute(k), body = new FormData(); Object.entries(JSON.parse(g("hx-vals"))).forEach(([k, v]) => body.append(k, v));
  const fire = (el, type, d) => { const e = new CustomEvent(type, { bubbles: true }); e.detail = d; el.dispatchEvent(e); return d; };
  fetch(g("hx-post"), { method: "POST", body }).then((r) => r.text().then((t) => { const cfg = { elt: s }, id = g("hx-target").slice(1), cur = document.getElementById(id);
    const d = fire(cur, "htmx:beforeSwap", { shouldSwap: r.ok, target: cur, requestConfig: cfg, xhr: { getResponseHeader: () => location.pathname, responseURL: "" } });
    if (d.shouldSwap) { cur.innerHTML = new DOMParser().parseFromString(t, "text/html").getElementById(id).innerHTML; fire(cur, "htmx:afterSettle", { target: cur, requestConfig: cfg }); }
    fire(s, "htmx:afterRequest", { elt: s, requestConfig: cfg, successful: r.ok }); })); } };`;
const SENT = `window.addEventListener("submit", function (e) { var f = e.target; if (e.defaultPrevented) return; if (Date.now() - (+f.dataset.sentAt || 0) < 4000) { e.preventDefault(); return; } f.dataset.sentAt = Date.now(); });`;   // app.js R5-10
const W = new World(), nav = `<nav class="tabbar"><a href="/" class="on">Today</a><a href="/people">People</a><a href="/tasks">Tasks</a></nav>`;
const press = (p, sel) => { const e = new Ev("click", { bubbles: true, button: 0 }), a = p.$(sel); a.dispatchEvent(e); return e; };
const lit = (p) => p.$$(".tabbar a.on").map((a) => a.getAttribute("href")).join();
const later = (ms, r) => new Promise((ok) => W.timers.push({ id: ++W.n, at: W.now + ms, fn: () => ok(typeof r === "function" ? r() : r), w: null }));
const HOLD = "function holdBackup() { return { arm: (f) => f }; }\\n";
"""


def run(scenario):
    from tests.unit.jsrun import js
    return js(FAKE + scenario)


CLEANUP = """
const rows = (n) => `<body><div class="progress"></div><main id="content">` + [1, 2, 3].filter((i) => i > n).map((i) => `<form method="post" action="/cleanup/${i}/done"><button id="b${i}">Done</button></form>`).join("") + `</main>${nav}</body>`;
let done = 0; W.net = (u, i) => (i.method === "POST" ? later(900, () => ({ text: rows(++done) })) : { text: "<html>" });
const p = W.page("/cleanup", rows(0), [HTMX, SENT, "fast.js"]), posts = () => W.posts.filter((x) => x.m === "POST").map((x) => x.url);
"""


def test_a_second_tick_while_the_first_is_on_its_way_is_sent_too():
    r = run(CLEANUP + """p.$("#b1").click(); await W.run(300); p.$("#b2").click(); const ring = p.$("#b2").classList.contains("waiting"); p.$("#b2").click();
      await W.run(5000); return { posts: posts(), ring, left: p.$$("#content form").length, stuck: p.$$(".waiting").length };""")
    assert r == {"posts": ["/cleanup/1/done", "/cleanup/2/done"], "ring": True, "left": 1, "stuck": 0}


def test_the_same_button_tapped_twice_is_sent_once():
    assert run(CLEANUP + """p.$("#b1").click(); await W.run(300); p.$("#b1").click(); await W.run(5000); return posts();""") == ["/cleanup/1/done"]


TABS = """W.net = () => "hang"; const p = W.page("/", `<body><div class="progress"></div><main id="content"></main>${nav}</body>`, ["fast.js"]);
p.document.cookie = "rev=one"; p.dispatchEvent(new Ev("load")); await W.run(200);"""


def test_the_last_tab_tapped_wins():
    r = run(TABS + """press(p, '.tabbar a[href="/tasks"]'); await W.run(300); const e = press(p, '.tabbar a[href="/people"]'); await W.run(4500); return { went: p.went, own: !e.defaultPrevented, lit: lit(p) };""")
    assert r == {"went": [], "own": True, "lit": "/people"}   # the browser follows the second tap; the script used to go to the first


def test_back_after_two_taps_lights_the_page_he_is_on():
    r = run(TABS + """press(p, '.tabbar a[href="/tasks"]'); press(p, '.tabbar a[href="/people"]'); const now = lit(p); p.dispatchEvent(new Ev("pageshow", { persisted: true })); return { now, back: lit(p) };""")
    assert r == {"now": "/people", "back": "/"}


def test_an_old_tap_does_not_put_out_the_line_of_a_new_one():
    r = run(TABS + """press(p, '.tabbar a[href="/tasks"]'); await W.run(5000); p.dispatchEvent(new Ev("pageshow", { persisted: true })); await W.run(5000);
      press(p, '.tabbar a[href="/people"]'); await W.run(3000); return { line: p.$(".progress").classList.contains("htmx-request"), lit: lit(p) };""")
    assert r == {"line": True, "lit": "/people"}


def test_back_from_another_app_a_tap_does_not_wait_for_a_dead_line():
    r = run(TABS + """p.document.visibilityState = "hidden"; p.document.dispatchEvent(new Ev("visibilitychange")); await W.run(20000);
      p.document.visibilityState = "visible"; p.document.dispatchEvent(new Ev("visibilitychange")); await W.run(100); return { held: press(p, '.tabbar a[href="/tasks"]').defaultPrevented };""")
    assert r == {"held": False}


def test_a_page_fetched_ahead_gives_up_after_30_s():
    r = run(TABS + """let quiet = false; await W.run(65000); p.sbQuiet().then(() => { quiet = true; }); await W.run(40000); return quiet;""")
    assert r is True   # the offline copy's downloads wait for it


def test_a_link_tapped_during_the_check_after_a_while_away_runs_the_line_at_once():
    r = run("""W.net = (u) => u === "/ping" ? later(3000, { status: 200, text: "ok" }) : { status: 204 };
      const p = W.page("/", `<body><div class="progress"></div><main id="content"></main>${nav}</body>`, ["offline.js", "fast.js"]); await W.run(100);
      const see = (v) => { p.document.visibilityState = v; p.document.dispatchEvent(new Ev("visibilitychange")); }; see("hidden"); await W.run(90000); see("visible");
      const e = press(p, '.tabbar a[href="/tasks"]'), line = () => p.$(".progress").classList.contains("htmx-request"), atOnce = line(); await W.run(3500);
      return { held: e.defaultPrevented, atOnce, lit: lit(p), after: line() };""")
    assert r == {"held": True, "atOnce": True, "lit": "/tasks", "after": True}


def test_an_undo_during_select_keeps_the_picks_in_view_in_the_inbox():
    r = run("""const inner = `<div id="inbox-list">` + [1, 2].map((i) => `<details class="in-row" data-pick-id="${i}"><summary><span data-in-cb role="checkbox"></span>R</summary></details>`).join("") +
      `</div><div class="pk2" id="in-pick" hidden><span class="pick-n"></span><div class="pk-bot"><button>Skip</button></div></div>`;
      const p = W.page("/inbox", `<body><main id="content">${inner}</main></body>`, [HOLD + World.block("app.js", "Inbox (redesign, 2026-11-21)")]);
      p.$("[data-in-cb]").click(); const before = p.$("#in-pick").hidden, c = p.$("#content"); c.innerHTML = inner; c.dispatchEvent(new Ev("htmx:afterSettle", { bubbles: true }));
      return { before, after: p.$("#in-pick").hidden, n: p.$(".pick-n").textContent, on: p.$("#inbox-list").classList.contains("picking") };""")
    assert r == {"before": False, "after": False, "n": "1 selected", "on": True}


def test_an_undo_during_select_keeps_the_picks_in_view_on_talks():
    r = run("""const inner = `<div id="conv-list">` + [1, 2].map((i) => `<div class="item"><span data-row-cb role="checkbox"></span><a class="item-link" href="/conversations/${i}">T</a></div>`).join("") +
      `</div><div class="pick-bar" id="pick-bar" hidden><span class="pick-n"></span></div>`;
      const p = W.page("/conversations", `<body><main id="content">${inner}</main></body>`, [HOLD + World.block("app.js", "function idOf(item)")]);
      p.$("[data-row-cb]").click(); const before = p.$("#pick-bar").hidden, c = p.$("#content"); c.innerHTML = inner; c.dispatchEvent(new Ev("htmx:afterSettle", { bubbles: true }));
      return { before, after: p.$("#pick-bar").hidden, n: p.$(".pick-n").textContent, on: p.$("#conv-list").classList.contains("picking") };""")
    assert r == {"before": False, "after": False, "n": "1 selected", "on": True}
