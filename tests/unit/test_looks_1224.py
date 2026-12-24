"""The looks Brian picked on 2026-12-24 (S1 to S8): one line on top, two-line rows, the page's name beside the logo.
Synthetic data only."""
import re
from pathlib import Path

import pytest

from tests.unit.test_public_demo import demo  # noqa: F401  (the demo fixture)

WEB = Path(__file__).parents[2] / "scribe_bot/web"
CSS = (WEB / "static/app.css").read_text()
APP = (WEB / "static/app.js").read_text()
UI = (WEB / "static/ui.js").read_text()


def bar(html: str) -> str:
    return re.search(r'<form [^>]*class="lbar".*?</form>', html, re.S).group(0)


# ---------- the page's name beside the logo ----------

NAMES = {"/": "Today", "/inbox": "Inbox", "/conversations": "Talks", "/conversations?trash=1": "Trash", "/conversations?unsorted=1": "Not sorted",
         "/conversations/3": "Talk", "/people": "People", "/people/1": "Me", "/people/2": "Person", "/tasks": "Tasks", "/tasks?tab=decisions": "Tasks",
         "/search": "Search", "/settings": "Settings", "/settings/ai": "Settings", "/costs": "Costs", "/help": "Help", "/status": "Status", "/more": "More",
         "/processing": "Processing", "/notifications": "Notifications", "/speaking": "Your speaking", "/capture": "Add recording", "/review": "Review",
         "/cleanup": "Clean up"}


@pytest.mark.parametrize("url, name", NAMES.items())
def test_every_page_has_its_name_beside_the_logo(demo, url, name):  # noqa: F811
    html = demo.get(url, headers={"accept": "text/html"}).text
    assert f'<span class="tb-name" aria-hidden="true">{name}</span>' in html
    assert len(re.findall(r"<h1\b", html)) == 1   # screen readers still get one real title


def test_no_page_forgets_its_name():
    """A new page that leaves the name out would say "Scribe Bot" there; only the error page does."""
    for f in (WEB / "templates").glob("*.html"):
        s = f.read_text()
        if '{% extends "base.html" %}' in s and f.name != "error.html":
            assert "{% block bar %}" in s, f.name


def test_a_title_that_only_repeats_the_name_shows_on_computers_only():
    assert "html:not(.in-pane) .h-bar { position: absolute; width: 1px; height: 1px;" in CSS   # hidden to the eye, still read aloud
    for name in ("Today", "Inbox", "Tasks", "Search", "Costs", "Help", "Status"):
        assert f'<h1 class="h-bar">{name}</h1>' in (WEB / f"templates/{name.lower()}.html").read_text(), name


# ---------- S2, S3: one search field above every list ----------

@pytest.mark.parametrize("url, search, sort", [("/conversations", "talks-q", "order"), ("/inbox", "inbox-q", "sort"), ("/people", "people-q", "sort"), ("/tasks", "tasks-q", "sort")])
def test_filter_and_sort_sit_inside_the_search_field(demo, url, search, sort):  # noqa: F811
    html = bar(demo.get(url).text)
    field = html[html.index('<div class="lb-q">'):html.index("</details>")]
    assert f'id="{search}"' in field and 'aria-label="Filter and sort"' in field and f'<select name="{sort}">' in field
    assert html.count(f'name="{sort}"') == 1   # not a second one beside the field


@pytest.mark.parametrize("url, chips", [
    ("/conversations?type=1:1&order=oldest", ["Remove filter: 1:1", "Remove sort: Sort: Oldest"]),
    ("/inbox?sort=longest", ["Remove sort: Sort: Longest"]),
    ("/people?has=open&sort=talked", ["Remove filter: ", "Remove sort: Sort: "]),
    ("/tasks?person=2&sort=talk", ["Remove filter: ", "Remove sort: Sort: Talk"]),
])
def test_what_is_on_shows_as_a_chip_that_takes_it_off(demo, url, chips):  # noqa: F811
    html = bar(demo.get(url).text)
    for c in chips:
        assert f'aria-label="{c}' in html, c
    for href in re.findall(r'<a class="fx-chip" href="([^"]+)"', html):
        r = demo.get(href.replace("&amp;", "&"))
        assert r.status_code == 200 and bar(r.text).count('class="fx-chip"') == len(chips) - 1, href


def test_removing_a_person_from_closed_tasks_keeps_closed(demo):  # noqa: F811
    """The chip (and Clear all) went back to the open tasks."""
    html = bar(demo.get("/tasks?tab=mine&show=closed&person=2").text)
    hrefs = re.findall(r'<a class="(?:fx-chip|btn btn-ghost btn-sm)" href="([^"]+)"', html)
    assert len(hrefs) == 2 and all("show=closed" in h for h in hrefs), hrefs


def test_what_left_the_talks_bar_is_behind_the_dots(demo):  # noqa: F811
    html = bar(demo.get("/conversations").text)
    menu = html[html.index('<details class="row-menu">'):]
    menu = menu[:menu.index("</details>")]
    assert "data-pick-mode" in menu and 'data-opens="talks-export"' in menu and 'href="/conversations?trash=1"' in menu
    assert '<details class="fx-sheet fx-more" id="talks-export">' in html   # beside the menu, so it stays when the menu closes
    people = bar(demo.get("/people").text)
    assert 'data-opens="add-person-sheet"' in people and 'id="add-person-sheet"' in people and 'data-pk-start="people-list"' in people
    inbox = bar(demo.get("/inbox").text)
    assert 'data-inpick="start"' in inbox and 'href="/conversations?trash=1"' in inbox
    assert "[data-opens], [data-pick-mode], [data-pk-start], [data-inpick]" in APP   # tapping one closes the menu first


def test_tasks_has_open_and_closed_beside_the_field_and_the_lists_under_it(demo):  # noqa: F811
    page = demo.get("/tasks").text
    html = bar(page)
    assert html.index("</details>") < html.index('class="seg tk-open"')
    assert page.index('class="lbar"') < page.index('class="seg seg-wide"') < page.index('id="task-list"')
    assert 'data-pk-start="task-list"' in html[:html.index("</details>")]   # Select sits in the filter pop-up
    assert ".lbar + .seg-wide { position: static;" in CSS


def test_the_pause_on_the_processing_card_pauses_the_processing(demo):  # noqa: F811
    """Brian, 2026-12-24: "not sure pause and resume work". Each page with a pause shows the new state after one tap: the button, the
    words and the round status button. app.js swaps exactly these parts, so each needs its id and data-proc."""
    parts = {"/": "progress-live", "/conversations": "talks-now", "/processing": "now", "/status": "proc-row", "/settings/ai": "proc-row"}
    try:
        for url, part in parts.items():
            for act, ring, word in (("/processing/pause", "Status: paused", "Resume"), ("/processing/resume", "% processed", "Pause")):
                demo.post(act, headers={"X-Quick": "1"})
                page = demo.get(url).text
                box = page[page.index(f'id="{part}" data-proc'):]
                form = re.search(r'<form method="post" action="/(?:processing/(?:pause|resume)|settings/pause)">.*?</form>', box, re.S).group(0)
                assert word in form, (url, act)
                assert ring in re.search(r'class="sb-ring[^>]*data-label="([^"]*)"', page).group(1), (url, act)
        demo.post("/processing/pause")
        assert "Processing is paused" in demo.get("/").text.split('id="proc-paused" data-proc')[1]
    finally:
        demo.post("/processing/resume")
    assert "[data-proc]" in APP and "sb-ring" in APP


def test_the_sign_in_the_round_status_button_is_centered():
    """Brian, 2026-12-24: the ❚❚ sat off centre. An icon inside text stands on the line of the letters; a grid centres it."""
    assert re.search(r"\.sb-ring > b \{ position: relative; display: grid; place-items: center", CSS)


def test_a_new_recording_waits_while_paused_and_a_timed_pause_ends(tmp_path, monkeypatch):
    import logging
    from scribe_bot import worker
    from scribe_bot.core import db, queue
    from scribe_bot.core.settings import Settings
    from scribe_bot.pipeline import control
    cfg = Settings(tmp_path); conn = db.connect(cfg.db_path); db.migrate(conn)
    ran, found = [], []
    monkeypatch.setattr(worker, "PIPELINES", {"recording": [("only", lambda ctx: ran.append(ctx.recording_id))]})
    monkeypatch.setattr(worker.sender, "send_pending", lambda c: {})
    monkeypatch.setattr(worker.ingest, "scan_inbound", lambda *a: found.append(1) or [])
    monkeypatch.setattr(worker.pace, "holds_new_work", lambda c: False)
    add = lambda n: (conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status, title) VALUES (?, 'recorder', ?, ?, ?, "  # noqa: E731
                                  "'processing', 'Made up')", (n, f"/x/{n}.m4a", f"s{n}", db.now())), queue.enqueue(conn, "recording", n))
    tick = lambda: worker.tick(conn, cfg, logging.getLogger("test"))   # noqa: E731
    control.pause(conn); add(1); tick()
    assert ran == [] and found == []            # nothing is processed, and new files aren't picked up either
    control.resume(conn); tick()
    assert ran == [1] and found == [1]
    control.resume(conn, "tonight"); add(2); tick()
    assert ran == [1] and control.state(conn)["resume_at"]
    conn.execute("UPDATE setting SET value = '2000-01-01T00:00:00+00:00' WHERE key = 'pipeline_resume_at'"); tick()   # the time has come
    assert ran == [1, 2] and not control.state(conn)["paused"]
    conn.close()


# ---------- S1, S6: rows ----------

def test_a_talk_row_has_one_line_under_its_title(demo):  # noqa: F811
    html = demo.get("/conversations").text
    rows = html.split('class="item tap-row conv-row"')[1:]
    assert len(rows) > 5 and "cr-line" not in html
    for r in rows:
        line = r[r.index('class="cr-l2"'):]
        assert line.index('class="item-sub"') < line.index('class="cr-end"')
    assert any(re.search(r'class="cr-end">.*?class="cr-name".*?class="badge badge-', r, re.S) for r in rows)   # "1 to name", then the pill
    assert 'html[data-density="compact"] .cr-' not in CSS   # Compact hides nothing now


def test_people_show_what_is_owed_first_and_letters_beside_names(demo):  # noqa: F811
    html = demo.get("/people").text
    subs = [re.sub(r"<[^>]+>", "|", s) for s in re.findall(r'<div class="item-sub">(.*?)</div>', html.split('id="people-list"')[1], re.S)]
    owed = [s for s in subs if "you owe" in s or "owes you" in s]
    assert owed
    for s in owed:
        first = [x.strip() for x in s.split("|") if x.strip()][0]
        assert first.startswith(("you owe", "owes you")), s
    heads = re.findall(r'<h2 class="list-head pl-head" id="g-(\w)">(\w)</h2>', html)
    letters = [x for x in re.findall(r'<span class="pl-letter" aria-hidden="true">(\w?)</span>', html) if x]
    assert [h[1] for h in heads] == letters and len(letters) == len(set(letters)) > 3
    assert "pl-letter" not in demo.get("/people?sort=talked").text


# ---------- S4, S5, S7, S8 ----------

def test_a_talk_starts_with_one_line_of_facts(demo):  # noqa: F811
    html = demo.get("/conversations/3").text
    pills = html[html.index('id="tags"'):]
    assert pills.index('class="cv-when"') < pills.index('aria-label="Area"') < pills.index('aria-label="Meeting type"')
    assert "conv-meta" not in html and "check-strip" not in html


def test_today_counts_leave_out_a_word_on_phones_only():
    t = (WEB / "templates/today.html").read_text()
    assert 'owed <span class="w-full">to </span>you' in t and 'unsure<span class="w-full"> tasks</span>' in t
    assert "@media (max-width: 559px) { .dash-chips" in CSS and ".dash-chips .w-full { display: none } }" in CSS


def test_the_back_arrow_shares_the_search_line(demo):  # noqa: F811
    html = demo.get("/search?q=launch").text
    row = html[html.index('<div class="sb-row">'):]
    assert row.index('aria-label="Back to Today"') < row.index('class="searchbar"')


def test_today_fills_the_empty_pane_until_a_task_is_picked(demo):  # noqa: F811
    html = demo.get("/").text
    assert re.search(r'id="needs-you" data-remember="tf-needs" data-pane-open', html)
    assert "body.dp-on:has(.task-row details.task-sheet[open]) .tfold-sec.in-dp { visibility: hidden }" in CSS
    assert 'load("fold:" + d.dataset.remember) === null' in UI       # a line he folded himself stays folded
    assert "delete d.dataset.autoOpen; return;" in APP                 # and opening them for the pane isn't remembered as his
