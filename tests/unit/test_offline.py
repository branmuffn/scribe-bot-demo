"""Offline mode (Brian, 2026-12-20): the saved copy, the offline page and worker, and that normal pages stay fast."""
from pathlib import Path
import json
from datetime import datetime, timedelta, timezone

from tests.unit.test_web_pages import env, FakeKeys, fake_pmset, seed  # noqa: F401  (the same seeded app)


def test_saved_copy_has_talks_tasks_and_transcript(env):
    client, conn, _ = env
    r = client.get("/offline/pack.json")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    p = r.json()
    assert p["saved_at"] and "lines" not in p["talks"][0]   # the transcripts come on their own (offline_lines)
    talk = p["talks"][0]
    assert talk["title"] == "Weekly sync with Alex" and "zephyr" in talk["summary"] and talk["min"] == 30
    assert talk["decisions"] == ["Launch moves to May"] and talk["takeaways"] == ["Launch moves to May"]
    got = client.get("/offline/lines.json?ids=1,999").json()
    said = [talk["voices"][l[1]][0] for l in got["1"]["lines"]]
    assert said[:3] == ["Alex Example", "Brian", "Alex Example"] and said[3].startswith("Speaker")
    assert got["1"]["lv"] == talk["lv"] and "999" not in got
    titles = {t["title"]: t for t in p["tasks"]}
    assert "Review the launch deck" in titles and titles["Review the launch deck"]["mine"] is True
    assert titles["Send the budget"]["who"] == "Alex Example" and titles["Send the budget"]["mine"] is False
    assert "Maybe book a venue" not in titles   # Inbox tasks aren't sure yet: not in the copy


def test_saved_copy_has_every_talk_but_skips_trash(env):
    """2026-12-22: only the last 30 days were kept, 5 of his 64 talks."""
    client, conn, _ = env
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    conn.execute("UPDATE conversation SET started_at = ? WHERE id = 1", (old,)); conn.commit()
    assert [t["id"] for t in client.get("/offline/pack.json").json()["talks"]] == [1]
    conn.execute("UPDATE conversation SET deleted_at = ? WHERE id = 1", (old,)); conn.commit()
    assert client.get("/offline/pack.json").json()["talks"] == [] and client.get("/offline/lines.json?ids=1").json() == {}


def test_a_phone_with_the_newest_copy_downloads_nothing(env):
    client, conn, _ = env
    code = client.get("/offline/pack.json").headers["x-copy"]
    r = client.get("/offline/pack.json?have=" + code)
    assert r.status_code == 204 and r.content == b""
    client.post("/tasks/1/done")
    r = client.get("/offline/pack.json?have=" + code)
    assert r.status_code == 200 and r.headers["x-copy"] != code


def test_naming_a_voice_does_not_send_the_transcript_again_but_a_corrected_line_does(env):
    client, conn, _ = env
    first = client.get("/offline/pack.json").json()["talks"][0]
    conn.execute("UPDATE person SET name = 'Alexandra Example' WHERE name = 'Alex Example'"); conn.commit()
    named = client.get("/offline/pack.json").json()["talks"][0]
    assert named["lv"] == first["lv"] and "Alexandra Example" in [v[0] for v in named["voices"]]
    conn.execute("UPDATE segment SET text = 'corrected' WHERE conversation_id = 1 AND idx = 0"); conn.commit()
    assert client.get("/offline/pack.json").json()["talks"][0]["lv"] != first["lv"]


def test_very_long_transcripts_stay_off_the_phone_past_the_cap(env, monkeypatch):
    client, conn, _ = env
    monkeypatch.setattr("scribe_bot.web.routes.offline.OFFLINE_MAX_TEXT", 0)
    talk = client.get("/offline/pack.json").json()["talks"][0]
    assert talk["lv"] == "" and talk["summary"]


def test_saved_copy_has_the_people_and_the_work_home_choice(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET area = 'work' WHERE id = 1")
    conn.execute("INSERT INTO person_fact (person_id, type, value, created_at) SELECT id, 'work', 'Runs the launch', created_at FROM person WHERE name = 'Alex Example'")
    conn.execute("INSERT INTO person_fact (person_id, type, value, confirmed, created_at) SELECT id, 'other', 'Not true', 0, created_at FROM person WHERE name = 'Alex Example'")
    conn.commit()
    p = client.get("/offline/pack.json").json()
    people = {x["name"]: x for x in p["people"]}
    assert "Runs the launch" in people["Alex Example"]["facts"] and "Not true" not in people["Alex Example"]["facts"]
    assert "Brian" not in people and not [n for n in people if n.startswith("Speaker ")]
    assert {t["id"]: t["area"] for t in p["tasks"]}[1] == "work"


def test_offline_page_worker_and_start_address(env):
    client = env[0]
    page = client.get("/offline/")
    assert page.status_code == 200 and "/static/offline-view.js" in page.text and "/static/offline.js" in page.text
    w = client.get("/offline/sw.js")
    assert w.status_code == 200 and 'addEventListener("fetch"' in w.text and "/offline/start" in w.text
    r = client.get("/offline/start", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    m = client.get("/manifest.webmanifest").json()
    assert m["start_url"] == "/offline/start" and m["scope"] == "/"
    for f in ("offline.css", "offline.js", "offline-view.js"):
        assert client.get("/static/" + f).status_code == 200


def test_normal_pages_stay_fast_and_load_the_offline_strip(env):
    """The app's own worker keeps the offline copy on update, and is kept awake so that taps never wait for it (2026-12-26)."""
    client = env[0]
    sw = client.get("/sw.js").text
    assert 'startsWith("sb-off-")' in sw and "race-network-and-fetch-handler" in sw
    page = client.get("/").text
    assert "/static/offline.js?v=" in page
    js = client.get("/static/offline.js").text
    assert 'register("/offline/sw.js", { scope: "/offline/" })' in js
    assert 'postMessage("awake")' in js
    assert "QUEUEABLE = /^\\/tasks\\/(\\d+)\\/(done|reopen)$/" in js   # only ticks are ever kept to send later
    css = client.get("/static/app.css").text
    assert ".off-strip.off-fold" in css and ".off-strip.off-ok" in css


def test_a_tick_sent_later_still_works(env):
    """What the phone sends when it's back online: the same quick post as a normal tick."""
    client, conn, _ = env
    r = client.post("/tasks/1/done", headers={"X-Quick": "1"})
    assert r.status_code == 200
    assert conn.execute("SELECT status FROM task WHERE id = 1").fetchone()[0] == "done"


# ---------- Web review (2026-12-22) ----------

def test_saved_copy_leaves_out_what_the_talk_page_leaves_out(env):
    """M4: a deleted task, a task never kept and a decision marked wrong came back on the offline talk page."""
    client, conn, _ = env
    conn.execute("INSERT INTO task (id, conversation_id, title, owner_person_id, status, closed_as, created_at, updated_at) "
                 "SELECT 9, 1, 'Closed without doing it', 1, 'done', 'not_needed', created_at, updated_at FROM task WHERE id = 1")
    conn.execute("INSERT INTO decision (id, conversation_id, text, created_at) SELECT 2, 1, 'Never decided', created_at FROM decision")
    conn.commit()
    client.post("/tasks/1/delete"), client.post("/decisions/2/wrong")
    talk = client.get("/offline/pack.json").json()["talks"][0]
    assert {t["title"]: t["closed_as"] for t in talk["tasks"]} == {"Send the budget": None, "Closed without doing it": "not_needed"}
    assert talk["decisions"] == ["Launch moves to May"]


def test_saved_copy_has_a_format_number_and_short_due_words(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET due = 'before November 15th' WHERE id = 1")
    conn.execute("UPDATE person SET name = 'Speaker 2 from Weekly sync with Alex on Nov 13' WHERE id = 2"); conn.commit()
    p = client.get("/offline/pack.json").json()
    tasks = {t["id"]: t for t in p["tasks"]}
    js = client.get("/static/offline-view.js").text
    assert p["v"] == 2 and f"READS = {p['v']};" in js              # raise both together when the copy's format changes
    assert tasks[1]["due_text"] == "by Nov 15" and tasks[1]["due"] == "before November 15th"
    assert tasks[2]["due_text"] is None and tasks[2]["who"] == "Speaker 2"   # L13: the short name, like the task lists


def test_offline_worker_is_new_after_every_deploy(env):
    """M8: its saved page and scripts were only replaced when someone raised a number by hand."""
    from scribe_bot.web.app import WEB, templates
    v = templates.env.globals["asset_v"]
    w = env[0].get("/offline/sw.js").text
    assert f'"{v}"' in w and "__ASSET_V__" not in w
    names = {f.name for f in (WEB / "static").iterdir()}      # asset_v is made from every file in static/
    assert {"offline.html", "offline.css", "offline.js", "offline-view.js", "offline-sw.js"} <= names
    assert 'cache: "reload"' in w                              # never the browser's own older copy


SW = """
const H = {}, kept = {}, asked = []; let net = () => new Promise(() => {}), now = 0; const timers = [];
const w = { self: { addEventListener: (k, f) => { H[k] = f; }, skipWaiting() {}, clients: { claim() {} }, registration: {} }, location: { origin: "https://x" }, URL, Error, Promise, Response,
  Request: class { constructor(u, o) { this.url = u; Object.assign(this, o); } }, setTimeout: (f, ms) => { timers.push([now + ms, f]); },
  fetch: (r) => { asked.push(r.url || r); return net(r.url || r); },
  caches: { keys: async () => Object.keys(kept), delete: async (k) => delete kept[k], match: async (k) => { for (const c of Object.values(kept)) if (c[k.url || k]) return c[k.url || k]; },
    open: async (n) => { const c = kept[n] = kept[n] || {}; return { match: async (k) => c[k.url || k], put: async (k, v) => { c[k.url || k] = v; }, addAll: async (rs) => { rs.forEach((r) => { c[r.url || r] = "kept " + (r.url || r) + (r.cache ? " " + r.cache : ""); }); } }; } } };
w.self.caches = w.caches; const vm = require("vm"); vm.createContext(w); vm.runInContext(WORKER, w);
const tick = () => new Promise((r) => setImmediate(r));
const life = async (k) => { let p; H[k]({ waitUntil: (x) => { p = x; } }); await p; };
const go = async (path, preloadResponse, ms) => { let out = "waiting"; const e = { request: { url: "https://x" + path, method: "GET" }, preloadResponse, waitUntil() {}, respondWith: (p) => { p.then((r) => { out = r; }, () => { out = "failed"; }); } };
  H.fetch(e); await tick(); now += ms; timers.filter((t) => t[0] <= now).forEach((t) => t[1]()); await tick(); await tick(); return typeof out === "string" ? out : { status: out.status, type: out.type }; };
await life("install");
"""


def test_offline_worker_never_waits_longer_than_a_moment(env):
    """M3: with Tailscale off the browser's own early request (preload) could hang for a minute; and the page's own files
    waited another 4 s. Firefox has no such request here: the same must hold without it."""
    from tests.unit.jsrun import js
    r = js(SW + """const hang = new Promise(() => {});
      const out = { preload: await go("/offline/start", hang, 800), without: await go("/offline/start", undefined, 800),
        css: await go("/static/offline.css", undefined, 0), page: await go("/offline/", undefined, 0) };
      net = async () => ({ status: 0, type: "opaqueredirect" }); out.online = await go("/offline/start", undefined, 0);
      out.preloaded = await go("/offline/start", Promise.resolve({ status: 0, type: "opaqueredirect" }), 0);
      net = async () => { throw new TypeError("net"); }; out.refused = await go("/offline/start", undefined, 0);
      net = async () => ({ status: 502, type: "basic", ok: false }); out.broken = await go("/offline/start", undefined, 0); return out;""",
           WORKER=env[0].get("/offline/sw.js").text)
    page = "kept /offline/ reload"
    assert r["preload"] == r["without"] == r["page"] == r["refused"] == r["broken"] == page
    assert r["css"] == "kept /static/offline.css reload"
    assert r["online"] == r["preloaded"] == {"status": 0, "type": "opaqueredirect"}   # straight on to Today


MAIN = """
const H = {}, timers = []; let now = 0, net, had = true;
const w = { self: { addEventListener: (k, f) => { H[k] = f; }, skipWaiting() {}, clients: { claim() {} } }, location: { origin: "https://x" }, URL, Promise, Boolean,
  Response: { redirect: (to) => ({ to }) }, setTimeout: (f, ms) => { timers.push([now + ms, f]); }, fetch: () => net(),
  caches: { keys: async () => (had ? ["sb-off-shell-v1", "sb-off-data"] : []), match: async () => (had ? "pack" : undefined) } };
const vm = require("vm"); vm.createContext(w); vm.runInContext(WORKER, w);
const tick = () => new Promise((r) => setImmediate(r)), live = { status: 200 }, hang = () => new Promise(() => {}), dead = async () => { throw new Error("no line"); };
const go = async (path, ms, from, more) => { let out = "waiting"; timers.length = 0; const at = now;
  H.fetch({ request: { url: "https://x" + path, method: "GET", mode: "navigate", referrer: from ? "https://x" + from : "", ...more }, respondWith: (p) => p.then((r) => { out = r.to || r.status; }, () => { out = "browser error"; }) , notOurs: true });
  for (let i = 0; i < 6; i++) await tick(); now = at + ms; timers.filter((t) => t[0] <= now).forEach((t) => t[1]()); for (let i = 0; i < 6; i++) await tick(); return out; };
"""


def test_every_page_opens_without_a_connection(env):
    """Brian, 2026-12-26: "even when I open from home screen icon, it fails with vpn off". The phone brought back the page he
    had open (Talks), and only the start address had a saved copy behind it."""
    from tests.unit.jsrun import js
    r = js(MAIN + """const out = {}; net = dead;
      for (const p of ["/", "/conversations", "/conversations/7", "/tasks", "/people", "/people/2", "/search?q=a%20b", "/status", "/conversations?trash=1"]) out[p] = await go(p, 0);
      had = false; out.none = await go("/", 0); had = true; net = hang;
      out.icon = [await go("/tasks?area=work", 799), await go("/tasks?area=work", 800)];
      out.tap = [await go("/tasks", 3999, "/"), await go("/tasks", 4000, "/")];
      out.asked = await go("/tasks", 60000, "/offline/?f=x"); out.unsaved = await go("/status", 60000);
      had = false; out.empty = await go("/", 60000); had = true;
      net = async () => live; out.live = await go("/", 0); net = async () => ({ status: 502 }); out.broken = await go("/", 0);
      net = async () => ({ status: 500 }); out.own = await go("/", 0);
      out.post = await go("/", 0, "", { method: "POST" }); out.file = await go("/static/a.js", 0, "", { mode: "no-cors" }); return out;""",
           WORKER=env[0].get("/sw.js").text)
    o = "/offline/"
    assert [r[p] for p in ("/", "/conversations", "/conversations/7", "/tasks", "/people", "/people/2", "/search?q=a%20b", "/status", "/conversations?trash=1")] == [
        o + "#/", o + "#/talks", o + "#/talk/7", o + "#/tasks", o + "#/people", o + "#/person/2", o + "#/find/a%20b", o + "#/", o + "#/"]
    assert r["none"] == "browser error"
    assert r["icon"] == ["waiting", o + "?f=%2Ftasks%3Farea%3Dwork#/tasks"] and r["tap"] == ["waiting", o + "?f=%2Ftasks#/tasks"]
    assert r["asked"] == r["unsaved"] == r["empty"] == "waiting"      # never sent back to the copy he just left; nothing saved to show
    assert r["live"] == 200 and r["broken"] == o + "#/" and r["own"] == 500
    assert r["post"] == r["file"] == "waiting"                         # not touched: the browser does those itself


def test_offline_worker_drops_the_older_page_but_keeps_the_saved_copy(env):
    from tests.unit.jsrun import js
    r = js(SW + """kept["sb-off-shell-old"] = {}; kept["sb-off-shell-v1"] = {}; kept["sb-off-data"] = {}; kept.other = {};
      await life("activate"); return Object.keys(kept).sort();""", WORKER=env[0].get("/offline/sw.js").text)
    from scribe_bot.web.app import templates
    assert r == sorted(["other", "sb-off-data", "sb-off-shell-" + templates.env.globals["asset_v"]])


def test_manifest_says_it_is_the_same_app_as_before(env):
    """M11: without an id, the new start address made it a different app, so an icon added earlier never got offline mode."""
    m = env[0].get("/manifest.webmanifest").json()
    assert m["id"] == "/" and m["start_url"] == "/offline/start"
    page = env[0].get("/help").text
    assert "Already have the icon" in page


def ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def late(client, tid, what, waited):
    return client.post(f"/tasks/{tid}/{what}", data={"waited": str(waited)}, headers={"X-Quick": "1"})


def status(conn, tid=1):
    return conn.execute("SELECT status, closed_as FROM task WHERE id = ?", (tid,)).fetchone()[:]


def test_a_late_tick_never_brings_back_a_deleted_task(env):
    """M9: ticked on the phone while offline, deleted on the computer meanwhile."""
    client, conn, _ = env
    client.post("/tasks/1/delete")
    for what in ("done", "reopen"):
        for r in (late(client, 1, what, 600), late(client, 1, what, 0), client.post(f"/tasks/1/{what}", headers={"X-Quick": "1"})):
            assert r.status_code == 410 and "deleted" in r.json()["detail"]
    assert status(conn) == ("dropped", None)


def test_a_late_tick_does_not_overrule_a_newer_change(env):
    client, conn, _ = env
    client.post("/tasks/1/not-needed")
    r = late(client, 1, "done", 600)
    assert r.status_code == 409 and "Not needed" in r.json()["detail"] and status(conn) == ("done", "not_needed")
    r = late(client, 1, "reopen", 600)                        # closed after he tapped reopen: stays closed
    assert r.status_code == 409 and "after you ticked it" in r.json()["detail"] and status(conn) == ("done", "not_needed")
    conn.execute("UPDATE task SET status = 'open', closed_as = NULL, title = 'New words', updated_at = ? WHERE id = 1", (ago(60),)); conn.commit()
    assert late(client, 1, "done", 600).status_code == 409 and status(conn) == ("open", None)


def test_a_late_tick_still_counts_when_nothing_changed_since(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET updated_at = ?", (ago(7200),)); conn.commit()
    r = late(client, 1, "done", 3600)
    assert r.status_code == 200 and status(conn) == ("done", None)
    r = late(client, 1, "done", 3601)                         # sent again because the answer got lost: fine, and no second Undo
    assert r.status_code == 200 and conn.execute("SELECT count(*) FROM undo_action").fetchone()[0] == 1
    assert late(client, 1, "reopen", 0).status_code == 200 and status(conn) == ("open", None)
    assert late(client, 1, "reopen", 3600).status_code == 200   # already open: nothing to change


def test_a_late_tick_for_a_task_that_is_gone(env):
    r = late(env[0], 999, "done", 60)
    assert r.status_code == 404 and r.json()["detail"] == "That task isn't here any more"


def test_the_offline_page_wears_the_online_look():
    """His pick, 2026-12-26: the same colours (they are written in both files), the same five places, Inbox greyed."""
    import re
    web = Path(__file__).parents[2] / "scribe_bot/web"
    app, off, html = ((web / "static" / f).read_text() for f in ("app.css", "offline.css", "offline.html"))
    same = {"bg": "bg", "card": "surface", "ink": "ink", "ink-2": "ink-2", "muted": "muted", "line": "line", "line-ctl": "line-ctl", "brand": "acc", "red": "bad"}

    def colour(name, css, dark):
        found = re.findall(rf"--{name}: ?(#[0-9a-f]{{3,6}})", css)
        value = found[1 if dark else 0]
        return "#" + "".join(c * 2 for c in value[1:]) if len(value) == 4 else value
    for mine, theirs in same.items():
        for dark in (False, True):
            assert colour(mine, off, dark) == colour(theirs, app, dark), (mine, dark)
    assert re.findall(r"</svg>(\w+)</", html) == ["Today", "Inbox", "Talks", "People", "Tasks"]
    assert '<button type="button" class="ov-no" aria-disabled="true">' in html and 'href="#/inbox"' not in html


def test_the_offline_page_goes_on_only_to_this_site():
    """2026-12-30: "/\\evil.com" passed the old check, and a browser reads it as another site."""
    import re, shutil, subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("no node here")
    js = (Path(__file__).parents[2] / "scribe_bot/web/static/offline.js").read_text()
    fn = re.search(r"  function ownPage\(f\) \{.*?\n  \}\n", js, re.S).group(0)
    ask = ["/\\evil.com", "/\t/evil.com", "//evil.com", "https://evil.com", "javascript:alert(1)", "/offline/?f=/", "", "/talks/3?at=5#line"]
    out = subprocess.run([node, "-e", f"var location = {{ origin: 'https://own.example' }};\n{fn}\nconsole.log(JSON.stringify({json.dumps(ask)}.map(ownPage)))"], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [""] * 7 + ["/talks/3?at=5#line"]
