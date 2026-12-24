"""Bugs found by reading the server side (2026-12-24): kept pages that went stale without the mark changing, counts that
didn't match their list, and actions that left something behind. All data made up."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from scribe_bot.core import db
from scribe_bot.web import ahead
from tests.unit.test_web_pages import env  # noqa: F401


def rev(c):
    c.get("/ping")
    return c.cookies.get("rev")


def needs(c):
    m = re.search(r"Needs you<small>(\d+)", c.get("/").text)
    return int(m[1]) if m else 0


def utc(**ago):
    return (datetime.now(timezone.utc) - timedelta(**ago)).isoformat(timespec="seconds")


def test_the_m14_line_changes_the_mark(env):  # noqa: F811
    c, conn, _ = env
    a, n = rev(c), needs(c)
    conn.execute("INSERT INTO machine_sample (ts, on_battery) VALUES (?, 0)", (utc(seconds=9),))
    assert rev(c) == a                    # a normal sample, every 5 minutes: kept pages still count
    conn.execute("INSERT INTO machine_sample (ts, on_battery) VALUES (?, 1)", (utc(),))
    assert needs(c) == n + 1 and rev(c) != a


@pytest.mark.parametrize("sql", ["UPDATE task SET remind_at = ? WHERE id = 1",
                                 "UPDATE review_item SET snoozed_until = ? WHERE kind = 'glossary'",
                                 "INSERT INTO setting (key, value) VALUES ('later:m14', ?)"])
def test_a_reminder_or_snooze_whose_time_comes_changes_the_mark(env, monkeypatch, sql):  # noqa: F811
    c, conn, _ = env
    conn.execute(sql, (utc(hours=-1),))
    a = rev(c)
    assert rev(c) == a

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(hours=2)
    monkeypatch.setattr(ahead, "datetime", Later)
    assert rev(c) != a


def test_midnight_changes_the_mark(env, monkeypatch):  # noqa: F811
    c = env[0]
    a = rev(c)

    class Tomorrow(ahead.date):
        @classmethod
        def today(cls):
            return ahead.datetime.now().date() + timedelta(days=1)
    monkeypatch.setattr(ahead, "date", Tomorrow)
    assert rev(c) != a


def test_a_new_quick_title_changes_the_mark(env):  # noqa: F811
    c, conn, _ = env
    a = rev(c)
    conn.execute("INSERT INTO recording_peek (recording_id, text, made_at) VALUES (1, 'zebra garden plans', ?)", (utc(),))
    assert rev(c) != a


def test_a_page_fetched_ahead_has_no_undo_bar(env):  # noqa: F811
    c = env[0]
    c.post("/tasks/1/done", follow_redirects=False)
    assert "Marked done" in c.get("/people").text
    assert "Marked done" not in c.get("/people", headers={"X-Ahead": "1"}).text   # it may open 4 minutes later


@pytest.mark.parametrize("what", ["done", "not-needed"])
def test_an_unsure_task_ticked_off_leaves_needs_you(env, what):  # noqa: F811
    c, conn, _ = env
    n = needs(c)
    c.post(f"/tasks/3/{what}", follow_redirects=False)
    assert needs(c) == n - 1 and "Maybe book a venue" not in c.get("/review").text
    c.post(f"/undo/{conn.execute('SELECT max(id) FROM undo_action').fetchone()[0]}", follow_redirects=False)
    assert needs(c) == n and "Maybe book a venue" in c.get("/review").text


def test_a_task_cannot_lose_its_title(env):  # noqa: F811
    c, conn, _ = env
    assert c.post("/tasks/1/edit", data={"title": "   "}, follow_redirects=False).status_code == 400
    assert conn.execute("SELECT title FROM task WHERE id = 1").fetchone()[0] == "Review the launch deck"


def test_an_old_done_task_reopened_is_a_normal_task_again(env):  # noqa: F811
    c, conn, _ = env
    conn.execute("UPDATE task SET status = 'done', archived_at = ? WHERE id = 1", (db.now(),))
    c.post("/tasks/1/reopen", follow_redirects=False)
    assert 1 in [t["id"] for t in c.get("/offline/pack.json").json()["tasks"]]
    c.post("/tasks/1/done", follow_redirects=False)
    assert "Review the launch deck" in c.get("/tasks?show=done").text


def test_has_notes_lists_only_people_with_a_note(env):  # noqa: F811
    c = env[0]
    assert 'href="/people/2"' in c.get("/people?has=notes").text
    c.post("/facts/1/confirm", data={"ok": 0}, follow_redirects=False)
    assert 'href="/people/2"' not in c.get("/people?has=notes").text


def test_search_knows_a_moved_note_by_its_new_person(env):  # noqa: F811
    c, conn, _ = env
    c.post("/facts/1/person", data={"new_name": "Zoe Zed"}, follow_redirects=False)
    assert [r[0] for r in conn.execute("SELECT text FROM search_index WHERE kind = 'fact'")] == ["Zoe Zed: Has a dog named Biscuit"]


def test_your_week_counts_the_talks_its_link_opens(env):  # noqa: F811
    c, conn, _ = env
    early = (datetime.now().astimezone() - timedelta(days=7)).replace(hour=0, minute=0, second=1)
    conn.execute("UPDATE conversation SET started_at = ?", (early.astimezone(timezone.utc).isoformat(timespec="seconds"),))
    page = c.get("/").text
    link = re.search(r"/conversations\?start=[\d-]+", page)[0]
    assert "Weekly sync with Alex" in c.get(link).text and re.search(r"Your week<small>1 talk", page)


@pytest.mark.parametrize("path", ["/inbox?min_m=²", "/conversations?tag=²", "/people/merge-many?ids=²"])
def test_a_digit_that_is_not_a_number_is_ignored(env, path):  # noqa: F811
    assert env[0].get(path).status_code == 200


@pytest.mark.parametrize("typed, ok", [("1,234.50", True), ("$12", True), ("nan", False), ("inf", False)])
def test_console_spend_takes_a_comma_and_no_non_numbers(env, typed, ok):  # noqa: F811
    c = env[0]
    to = c.post("/costs/console", data={"spent": typed}, follow_redirects=False).headers["location"]
    assert ("matched=bad" not in to) == ok
    assert c.get("/costs").status_code == 200


def test_a_due_date_that_does_not_exist_does_not_break_today(env):  # noqa: F811
    c, conn, _ = env
    conn.execute("UPDATE task SET due = '2099-11-31'")
    assert all(c.get(p).status_code == 200 for p in ("/", "/tasks", "/people/2", "/conversations/1", "/offline/pack.json"))


def test_a_tag_counts_only_talks_the_list_shows(env):  # noqa: F811
    c, conn, _ = env
    c.post("/conversations/1/tags", data={"name": "budget"}, follow_redirects=False)
    assert "budget · 1<" in c.get("/conversations").text
    c.post("/conversations/1/delete", follow_redirects=False)
    assert "budget · 0<" in c.get("/conversations").text


def test_trash_counts_deleted_inbox_recordings_too(env):  # noqa: F811
    c, conn, _ = env
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, title, duration_s, status) "
                 "VALUES (9, 'recorder', '/x', 'q', ?, 'Rec nine', 600, 'awaiting_approval')", (utc(),))
    conn.execute("INSERT INTO review_item (id, kind, ref_id, payload, created_at) VALUES (50, 'approval', 9, '{\"recording_id\": 9}', ?)", (utc(),))
    c.post("/review/50/dismiss", follow_redirects=False)
    assert "Rec nine" in c.get("/conversations?trash=1").text and 'aria-label="Trash, 1 items"' in c.get("/conversations").text


def test_a_mangled_night_link_opens_the_list(env):  # noqa: F811
    assert all(env[0].get(f"/conversations?night={d}").status_code == 200 for d in ("9999-12-31", "0001-01-01", "2026-12-20"))


def test_several_periods_come_from_one_read_with_the_same_numbers(env):  # noqa: F811
    from scribe_bot.core import talk
    conn = env[1]
    conn.execute("UPDATE conversation SET started_at = ? WHERE id = (SELECT min(id) FROM conversation)", (utc(days=12),))
    asked = []
    conn.set_trace_callback(asked.append)
    both = talk.speaking_trends(conn, (7, 30))
    conn.set_trace_callback(None)
    assert sum("FROM segment" in q for q in asked) == 1
    assert both == {7: talk.speaking_trend(conn, 7), 30: talk.speaking_trend(conn, 30)} and both[30]
