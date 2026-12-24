"""Quick taps on a slow line (Brian, 2026-12-24: "the buttons are quite slow and unresponsive"): pages kept ready by the
phone, never an old one, and one trip for a form (web/ahead.py, static/fast.js)."""

import re
import threading
import time
from pathlib import Path

import pytest

from scribe_bot.core import db, machine
from scribe_bot.web import ahead
from tests.unit.test_web_pages import env  # noqa: F401

TABS = ["/", "/inbox", "/conversations", "/people", "/tasks"]


def rev(client):
    client.get("/ping")
    return client.cookies.get("rev")


@pytest.mark.parametrize("path", TABS)
def test_only_a_page_fetched_ahead_is_kept(env, path):  # noqa: F811
    c = env[0]
    rev(c)
    kept = c.get(path, headers={"X-Ahead": "1"})
    assert kept.headers["cache-control"] == "private, max-age=300" and "Cookie" in kept.headers["vary"]
    assert "max-age" not in c.get(path).headers.get("cache-control", "")


def test_other_pages_and_errors_are_never_kept(env):  # noqa: F811
    c = env[0]
    for path in ("/settings", "/status", "/conversations/99999", "/search?q=a", "/gone?since=0", "/offline/pack.json"):
        assert "max-age" not in c.get(path, headers={"X-Ahead": "1"}).headers.get("cache-control", ""), path


def test_reading_changes_nothing_and_any_change_does(env):  # noqa: F811
    c, cfg = env[0], env[2]
    a = rev(c)
    for path in TABS * 2:
        c.get(path, headers={"X-Ahead": "1"})
    assert rev(c) == a   # else nothing kept would ever count
    c.post("/tasks/1/done", follow_redirects=False)
    b = c.cookies.get("rev")
    assert b != a        # the answer to the tap itself says so
    conn = db.connect(cfg.db_path)   # another program (the worker, the Discord bot)
    with db.transaction(conn):
        conn.execute("UPDATE task SET title = 'Changed elsewhere' WHERE id = 1")
    d = rev(c)
    assert d not in (a, b)
    with db.transaction(conn):       # the worker's housekeeping, every few seconds: the kept pages still count
        conn.execute("INSERT OR REPLACE INTO setting (key, value) VALUES ('worker_heartbeat', 'now')")
    assert rev(c) == d
    conn.close()


def test_every_table_counts_except_the_named_quiet_ones(env):  # noqa: F811
    names = {r[0] for r in env[1].execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    counted = {n for n in names if not ahead.QUIET.fullmatch(n)}
    assert {"conversation", "task", "person", "speaker", "review_item", "recording", "job", "notification", "setting", "tag", "removal"} <= counted


def test_a_talk_fetched_ahead_does_not_count_as_opened(env):  # noqa: F811
    c, cfg = env[0], env[2]
    conn = db.connect(cfg.db_path)
    with db.transaction(conn):
        conn.execute("UPDATE conversation SET opened_at = NULL WHERE id = 1")
    page = c.get("/conversations/1", headers={"X-Ahead": "1"}).text
    assert 'id="mark-opened"' in page
    assert conn.execute("SELECT opened_at FROM conversation WHERE id = 1").fetchone()[0] is None
    c.get("/conversations/1")
    assert conn.execute("SELECT opened_at FROM conversation WHERE id = 1").fetchone()[0]
    conn.close()


def test_a_form_the_page_sends_gets_the_page_in_one_trip(env):  # noqa: F811
    c = env[0]
    hx = {"HX-Request": "true"}
    r = c.post("/tasks/1/done", headers={**hx, "referer": "http://testserver/tasks"}, follow_redirects=False)
    assert r.status_code == 200 and r.headers["x-at"].startswith("/") and 'id="content"' in r.text and 'id="undo-bar"' in r.text
    where = r.headers["x-at"]
    same = c.get(where, headers=hx).text
    strip = lambda t: re.sub(r"\d{4}-\d\d-\d\dT[\d:.+Z]+", "", t)  # noqa: E731
    assert strip(same) == strip(r.text)
    # a plain form (no script) goes there itself, as before
    assert c.post("/tasks/1/reopen", follow_redirects=False).status_code == 303


def test_the_page_in_one_trip_is_as_small_as_any_other(env):  # noqa: F811
    c, h = env[0], {"HX-Request": "true", "Referer": "http://testserver/tasks"}
    r = c.post("/tasks/1/done", headers={**h, "Accept-Encoding": "gzip"}, follow_redirects=False)
    assert r.headers["content-encoding"] == "gzip" and 'id="content"' in r.text   # 164 KB instead of 13 took 4 s from China
    r = c.post("/tasks/1/reopen", headers={**h, "Accept-Encoding": "identity"}, follow_redirects=False)
    assert "content-encoding" not in r.headers


def test_a_redirect_to_another_website_is_left_to_the_browser(env):  # noqa: F811
    r = env[0].post("/help/dismiss", headers={"HX-Request": "true", "referer": "https://example.com/tasks"}, follow_redirects=False)
    assert r.status_code == 303 and "x-at" not in r.headers


def test_a_cookie_set_by_the_form_counts_in_the_page_that_follows(env, monkeypatch):  # noqa: F811
    from scribe_bot.web.app import templates
    c = env[0]
    monkeypatch.setitem(templates.env.globals, "public_demo", True)   # there "hide this" is a cookie
    r = c.post("/help/dismiss", headers={"HX-Request": "true"}, follow_redirects=False)
    cookies = r.headers.get_list("set-cookie")
    assert r.status_code == 200 and any(x.startswith("help_dismissed=1") for x in cookies) and sum(x.startswith("rev=") for x in cookies) == 1


def test_the_change_mark_survives_a_missing_and_a_new_file(tmp_path):
    p = tmp_path / "x.db"
    r = ahead.Rev(p)
    assert r.now() != r.now()   # can't tell: nothing kept counts
    db.migrate(db.connect(p))
    a = r.now()
    assert a == r.now()
    new = tmp_path / "y.db"
    db.migrate(db.connect(new))
    new.replace(p)
    assert r.now() != a


def test_the_m14s_live_readings_are_asked_at_the_same_time():
    seen, lock = [], threading.Lock()

    def run(args, **kw):
        with lock:
            seen.append(args[0])
        time.sleep(0.1)
        raise FileNotFoundError(args[0])
    t = time.perf_counter()
    out = machine.fast(run)
    took = time.perf_counter() - t
    assert took < 0.1 * len(seen) * 0.75 and {"top", "diskutil", "ioreg", "ps"} <= set(seen)
    assert {"cpu_pct", "mem_used_pct", "temp_c", "battery", "smart", "smart_ok", "uptime_s", "procs", "disk_used_pct"} <= set(out)


# ---------- the phone's half (static/fast.js), in the small fake page ----------

FAST = """
const W = new World(), html = `<body><div class="progress"></div><main id="content"><a class="row1" href="/conversations/7">A</a><a class="row1" href="/conversations/8">B</a>
  <form id="f" method="post" action="/people/2/note"><input name="t" value="x"><button>Save</button></form></main>
  <nav class="tabbar"><a href="/" class="on">Today</a><a href="/inbox">Inbox</a><a href="/conversations">Talks</a><a href="/people">People</a><a href="/tasks">Tasks</a></nav></body>`;
let keep = true, hang = false;
W.net = (u, init) => hang ? "hang" : ({ text: "<html>", headers: keep ? { "cache-control": "private, max-age=300" } : {} });
const open = async (cookie, media) => { const p = W.page("/", html, ["fast.js"], { media: media || ["max-width: 959px"] }); p.document.cookie = cookie; p.dispatchEvent(new Ev("load")); return p; };
const asked = () => W.posts.filter((x) => x.headers["X-Ahead"]).map((x) => x.url);
"""


def fast(scenario):
    from tests.unit.jsrun import js
    return js(FAST + scenario)


def test_the_tabs_and_the_first_talks_are_fetched_once_and_again_after_a_change():
    r = fast("""const p = await open("a=1; rev=one"); await W.run(5000); const first = asked(); W.posts = []; await W.run(20000); const idle = asked();
      p.document.cookie = "rev=two"; await W.run(10000); return { first, idle, again: asked().length };""")
    assert sorted(r["first"]) == ["/conversations", "/conversations/7", "/conversations/8", "/inbox", "/people", "/tasks"]
    assert r["first"][:2] == ["/conversations", "/tasks"] and r["idle"] == [] and r["again"] == 6


def test_a_talks_transcript_comes_first():
    r = fast("""const p = W.page("/conversations/7", html.replace("</main>", '<div id="tx-body" hx-get="/conversations/7?part=lines"></div></main>'), ["fast.js"], { media: ["max-width: 959px"] });
      p.document.cookie = "rev=one"; p.dispatchEvent(new Ev("load")); await W.run(4000); return asked();""")
    assert r[0] == "/conversations/7?part=lines" and "/conversations/7" not in r and "/" in r


def test_a_computer_leaves_the_talks_alone_because_they_open_in_the_preview():
    r = fast("""await open("rev=one", ["none"]); await W.run(5000); return asked();""")
    assert sorted(r) == ["/conversations", "/inbox", "/people", "/tasks"]


def test_nobody_there_or_no_answer_means_no_more_fetching():
    r = fast("""keep = false; const p = await open("rev=one"); await W.run(1000); const n = asked().length; W.posts = [];
      p.document.visibilityState = "hidden"; await W.run(30000); const hidden = asked().length; p.document.visibilityState = "visible"; await W.run(300000);
      return { n, hidden, later: asked().length };""")
    assert r["n"] == 3 and r["hidden"] == 0 and r["later"] <= 12   # stops where it is, and stops for good a minute after the last touch


def test_a_change_every_second_does_not_fetch_every_second():
    r = fast("""const p = await open("rev=0"); for (let i = 1; i < 55; i++) { p.document.cookie = "rev=" + i; await W.run(1000); } return asked().length;""")
    assert r <= 7 * 6


def test_a_tapped_tab_lights_up_at_once_and_uses_the_page_that_is_on_its_way():
    r = fast("""hang = true; const p = await open("rev=one"); await W.run(200); const a = p.$('.tabbar a[href="/tasks"]'); let own = 0;
      const e = new Ev("click", { bubbles: true, cancelable: true, button: 0 }); a.dispatchEvent(e); await W.run(10);
      return { on: a.classList.contains("on"), was: p.$('.tabbar a[href="/"]').classList.contains("on"), line: p.$(".progress").classList.contains("htmx-request"),
               held: e.defaultPrevented, went: p.went.length, later: (await W.run(4100), p.went) };""")
    assert r["on"] and not r["was"] and r["line"] and r["held"] and r["went"] == 0 and r["later"] == ["https://x.test/tasks"]


def test_a_button_goes_before_what_is_being_fetched():
    r = fast("""hang = true; const p = await open("rev=one"); await W.run(200); const n = W.posts.length, f = p.$("#f"), b = f.querySelector("button");
      b.style.setProperty = () => {}; b.style.removeProperty = () => {}; const e = new Ev("submit", { bubbles: true, cancelable: true }); e.submitter = b; f.dispatchEvent(e); await W.run(10);
      hang = false; p.document.cookie = "rev=two"; await W.run(1000); return { n, more: W.posts.length };""")
    assert r == {"n": 3, "more": 3}   # stopped, and nothing new while the button waits


def test_a_plain_form_shows_its_ring_at_once_and_is_sent_once():
    r = fast("""const p = await open("rev=one"); const f = p.$("#f"), b = f.querySelector("button"); b.style.setProperty = () => {}; b.style.removeProperty = () => {};
      const tap = () => { const e = new Ev("submit", { bubbles: true, cancelable: true }); e.submitter = b; f.dispatchEvent(e); return e.defaultPrevented; };
      const plain = tap(); return { plain, ring: b.classList.contains("waiting"), line: p.$(".progress").classList.contains("htmx-request") };""")
    assert r == {"plain": False, "ring": True, "line": True}   # without htmx the browser sends it itself


def test_the_circle_of_a_task_is_44_px_to_tap():
    css = (Path(__file__).resolve().parents[2] / "scribe_bot/web/static/app.css").read_text()
    assert ".tick { width: 24px" in css and re.search(r"pointer: coarse\) \{\s*\.tick::after \{[^}]*inset: -12px", css)   # 20 px inside its border + 2 x 12
