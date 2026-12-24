"""C2a Today (Brian picked it 2026-12-08: "C2a looks good, lets try it out to see if I like it"; that evening, after
testing it: "I like the new scribe bot interface, remove the classic one"): chips on top, your day as a timeline,
everything else folded to one line each, Processing as one line. Synthetic data only."""
import re
from datetime import date, datetime, timedelta, timezone

from scribe_bot.core import db
from scribe_bot.web.routes.today import _when_label
from tests.unit.test_public_demo import demo  # noqa: F401  (the fixture)
from tests.unit.test_web_pages import env  # noqa: F401  (the fixture)


def day_section(page: str) -> str:
    return page.split('id="sec-due"', 1)[1].split("</section>", 1)[0]


def add_task(conn, tid, title, due, owner=1, conv=1):
    t = db.now()
    conn.execute("INSERT INTO task (id, conversation_id, title, owner_person_id, due, area, confidence, created_at, updated_at) "
                 "VALUES (?, ?, ?, ?, ?, 'work', 0.9, ?, ?)", (tid, conv, title, owner, due, t, t))


def add_rec(conn, rid, title, status, minutes=10):
    # Arrived at the end of today, so "today at 07_14" is never later than its arrival, whatever time the test runs. (A name
    # that reads later than the arrival means a phone in a time zone ahead, H4: that failed this test just after midnight.)
    got = datetime.combine(date.today(), datetime.max.time()).astimezone().astimezone(timezone.utc).isoformat(timespec="seconds")
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, title, status, duration_s) "
                 "VALUES (?, 'recorder', '/x', ?, ?, ?, ?, ?)", (rid, f"sha{rid}", got, title, status, minutes * 60))


def recorder_name(d: date, hh_mm: str) -> str:   # Google Recorder's file name for a recording made then
    return f"{d:%b} {d.day} at {hh_mm}"


def test_today_layout(env):
    client, conn, _ = env
    page = client.get("/").text
    assert 'class="dash-chips"' in page and 'class="dash-tile' not in page            # L1: chips, not the 4 boxes
    chips = page.split('class="dash-chips"')[1].split("</nav>")[0]   # Second look (2026-12-16): no "All", plain names
    assert ">All</a>" not in chips and "aria-current" not in chips
    plain = re.sub(r"<span[^>]*>|</span>", "", chips)
    for label in ("to process", "due", "owed to you", "unsure tasks"):
        assert f"</b> {label}</a>" in plain, label
    assert "</b> waiting</a>" not in chips and "</b> unsure</a>" not in chips   # "waiting" is for recordings only
    for href in ("/inbox", "#sec-due", "/tasks?tab=waiting", "/tasks?tab=inbox"):
        assert f'href="{href}"><b>' in page, href                                  # each chip still opens its page
    assert "<h2>Your day</h2>" in page and 'class="card tl"' in page                 # L7
    assert "Review the launch deck" in day_section(page)                            # the seeded overdue task
    assert "Needs you<small>3 things" in page                                        # L2: one line, same count as before
    assert 'data-remember="tf-needs"' in page and 'data-remember="tf-week"' in page  # folds stay the way Brian left them
    assert "Recent talks<small>1 talk" in page and "Your week<small>" in page


def test_classic_today_is_gone(env):
    """Brian, 2026-12-08 evening: "I like the new scribe bot interface, remove the classic one." No switch, no Settings
    row, no route; a phone that had picked Classic (old cookie) just gets the one Today."""
    client, conn, _ = env
    page = client.get("/").text
    assert "classic" not in page.lower() and "today-layout" not in page and 'class="dash-tile' not in page
    assert "Today layout" not in client.get("/settings/appearance").text
    assert client.post("/settings/today-layout", data={"layout": "classic"}).status_code in (404, 405)
    client.cookies.set("today", "classic")
    old = client.get("/").text
    assert "<h2>Your day</h2>" in old and 'class="dash-chips"' in old and "<h2>Due</h2>" not in old


def test_your_day_in_time_order(env):
    client, conn, _ = env
    today = date.today()
    add_task(conn, 20, "Oldest overdue thing", (today - timedelta(days=3)).isoformat())
    add_task(conn, 21, "Due today thing", today.isoformat())
    add_task(conn, 22, "In two days thing", (today + timedelta(days=2)).isoformat())
    add_task(conn, 23, "In ten days thing", (today + timedelta(days=10)).isoformat())
    add_task(conn, 24, "In twenty days thing", (today + timedelta(days=20)).isoformat())
    add_task(conn, 25, "Words due thing", "before the spring offsite")              # a due in words: not on the timeline
    add_task(conn, 26, "Alex owes this", (today - timedelta(days=4)).isoformat(), owner=2)
    add_task(conn, 27, "Alex owes that too", (today - timedelta(days=1)).isoformat(), owner=2)
    add_rec(conn, 30, recorder_name(today, "07_14"), "awaiting_approval", 32)
    add_rec(conn, 31, recorder_name(today, "03_14"), "processing", 26)
    add_rec(conn, 32, recorder_name(today - timedelta(days=1), "09_00"), "awaiting_approval")   # yesterday: not today
    add_rec(conn, 33, recorder_name(today, "05_00"), "declined")                                 # skipped: not shown
    tl = day_section(client.get("/").text)
    order = [tl.index(x) for x in ("Oldest overdue thing", "Alex: Alex owes this", "3:14 AM", "7:14 AM",
                                   'aria-label="Now"', "Due today thing", "In two days thing", "In ten days thing")]
    assert order == sorted(order), order
    assert 'href="/tasks">1 more overdue' in tl                                     # the seeded one, behind "Oldest"
    assert "1 more late" in tl and 'data-copy="#nudge-tl-26"' in tl                 # L8: Nudge is a bell
    assert "recorded · 32 min · waiting" in tl and "recorded · 26 min · processing" in tl
    assert 'href="/inbox"><span class="tl-time">7:14 AM' in tl and 'href="/processing"><span class="tl-time">3:14 AM' in tl
    assert '<span class="tl-time">Today</span>' in tl
    assert f'<span class="tl-time">{today + timedelta(days=2):%a}</span>' in tl
    assert "In twenty days thing" not in tl and "Words due thing" not in tl          # due today + the next 2 only
    others = re.sub(r"(?s)<a[^>]*>(?:(?!</a>).)*Weekly sync with Alex.*?</a>", "", tl)   # that one was recorded now, which may be 9:00
    assert "Weekly sync" in tl and "9:00 AM" not in others and "5:00 AM" not in others
    assert tl.count("Overdue · ") == 0                                               # the label says it once, not twice


def test_when_labels():
    d = date(2026, 12, 8)   # a Tuesday
    assert _when_label("2026-12-08", d) == "Today"
    assert _when_label("2026-12-09", d) == "Wed" and _when_label("2026-12-14", d) == "Mon"
    assert _when_label("2026-12-15", d) == "Dec 15" and _when_label("2027-01-05", d) == "Jan 5, 2027"


def test_trashed_talk_and_escaping(env):
    client, conn, _ = env
    today = date.today()
    add_rec(conn, 40, recorder_name(today, "06_30"), "done")
    t = db.now()
    conn.execute("INSERT INTO conversation (id, recording_id, title, status, area, created_at, updated_at, deleted_at) "
                 "VALUES (40, 40, 'Binned talk', 'done', 'work', ?, ?, ?)", (t, t, t))
    add_task(conn, 41, "<b>Bold</b> plan", today.isoformat())
    tl = day_section(client.get("/").text)
    assert "6:30 AM" not in tl and "Binned talk" not in tl                           # a talk in Trash stays off Today
    assert "&lt;b&gt;Bold&lt;/b&gt; plan" in tl and "<b>Bold</b> plan" not in tl


def test_done_from_the_timeline_refreshes_it(env):
    client, conn, _ = env
    page = client.get("/").text
    assert 'hx-target="#sec-due" hx-select="#sec-due"' in day_section(page)          # Done swaps the timeline itself
    r = client.post("/tasks/1/done", headers={"HX-Request": "true", "referer": "http://testserver/"})
    assert r.status_code in (200, 303)
    after = client.get("/").text
    assert "Review the launch deck" not in day_section(after)


def test_processing_is_one_line_on_the_new_today(demo):
    page = demo.get("/").text
    live = page.split('id="progress-live"', 1)[1].split("</section>", 1)[0]
    assert 'class="card prog-one"' in live and 'href="/processing"' in live and 'class="progress-bar"' not in live
    assert re.search(r"ready ~[0-9:]+ ?[AP]M", live)
    assert 'class="card prog-one"' in demo.get("/progress/active").text              # the 5 s refresh keeps it one line


def test_undated_tasks_fill_your_day_to_three(env):
    """Found live 2026-12-08: Brian's open tasks had no dates, so Your day showed no tasks and the "3 due" chip jumped
    to an empty spot. Like the classic "Next up", undated tasks (or dues in words) now fill the timeline to 3."""
    client, conn, _ = env
    conn.execute("UPDATE task SET status = 'done'")
    add_task(conn, 50, "First undated thing", None)
    add_task(conn, 51, "Second undated thing", None)
    add_task(conn, 52, "Words due thing", "before the spring offsite")
    add_task(conn, 53, "Fourth undated thing", None)
    page = client.get("/").text
    tl = day_section(page)
    assert tl.count('<span class="tl-time">Next</span>') == 3 and 'aria-label="Now"' in tl
    order = [tl.index(x) for x in ("Words due thing", "First undated thing", "Second undated thing")]   # a due first
    assert order == sorted(order) and "Fourth undated thing" not in tl
    assert 'href="#sec-due"><b>3</b>' in page                                       # the chip lands on them
    add_task(conn, 54, "Due today thing", date.today().isoformat())                  # a dated one takes a place
    tl = day_section(client.get("/").text)
    assert '<span class="tl-time">Today</span>' in tl and tl.count('<span class="tl-time">Next</span>') == 2


def test_due_chip_never_jumps_to_an_empty_spot(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET status = 'done'")
    conn.execute("UPDATE recording SET received_at = '2020-01-01T09:00:00+00:00'")   # nothing recorded today either
    page = client.get("/").text
    assert 'href="/tasks"><b>0</b> due</a>' in page
    assert 'href="#sec-due"' not in page and 'id="sec-due"></div>' in page.replace("\n", "")
