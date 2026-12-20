"""Offline mode (Brian, 2026-12-20): the saved copy, the offline page and worker, and that normal pages stay fast."""
import json
from datetime import datetime, timedelta, timezone

from tests.unit.test_web_pages import env, FakeKeys, fake_pmset, seed  # noqa: F401  (the same seeded app)


def test_saved_copy_has_talks_tasks_and_transcript(env):
    client, conn, _ = env
    r = client.get("/offline/pack.json")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    p = r.json()
    assert p["days"] == 30 and p["saved_at"]
    talk = p["talks"][0]
    assert talk["title"] == "Weekly sync with Alex" and "zephyr" in talk["summary"] and talk["min"] == 30
    assert talk["decisions"] == ["Launch moves to May"] and talk["takeaways"] == ["Launch moves to May"]
    assert [l[1] for l in talk["lines"]][:3] == ["Alex Example", "Brian", "Alex Example"]
    assert talk["lines"][3][1].startswith("Speaker")
    titles = {t["title"]: t for t in p["tasks"]}
    assert "Review the launch deck" in titles and titles["Review the launch deck"]["mine"] is True
    assert titles["Send the budget"]["who"] == "Alex Example" and titles["Send the budget"]["mine"] is False
    assert "Maybe book a venue" not in titles   # Inbox tasks aren't sure yet: not in the copy


def test_saved_copy_keeps_only_the_last_30_days_and_skips_trash(env):
    client, conn, _ = env
    old = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    conn.execute("UPDATE conversation SET started_at = ? WHERE id = 1", (old,)); conn.commit()
    assert client.get("/offline/pack.json").json()["talks"] == []
    conn.execute("UPDATE conversation SET started_at = ?, deleted_at = ? WHERE id = 1", (datetime.now(timezone.utc).isoformat(), old))
    conn.commit()
    assert client.get("/offline/pack.json").json()["talks"] == []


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
    """The app's own worker still has no fetch handler (2026-11-22: slow taps), and keeps the offline copy on update."""
    client = env[0]
    sw = client.get("/sw.js").text
    assert 'addEventListener("fetch"' not in sw and 'startsWith("sb-off-")' in sw
    page = client.get("/").text
    assert "/static/offline.js?v=" in page
    js = client.get("/static/offline.js").text
    assert 'register("/offline/sw.js", { scope: "/offline/" })' in js
    assert "QUEUEABLE = /^\\/tasks\\/(\\d+)\\/(done|reopen)$/" in js   # only ticks are ever kept to send later
    css = client.get("/static/app.css").text
    assert ".off-strip.off-fold" in css and ".off-strip.off-ok" in css


def test_a_tick_sent_later_still_works(env):
    """What the phone sends when it's back online: the same quick post as a normal tick."""
    client, conn, _ = env
    r = client.post("/tasks/1/done", headers={"X-Quick": "1"})
    assert r.status_code == 200
    assert conn.execute("SELECT status FROM task WHERE id = 1").fetchone()[0] == "done"
