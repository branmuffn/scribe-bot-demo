"""Five things that matter and that no test ever started (found 2026-12-31). Everything here is made up."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from scribe_bot.ai import shortnames
from scribe_bot.backup import jobs
from scribe_bot.core import queue
from scribe_bot.core.settings import Settings
from scribe_bot.discord_bot import briefing
from scribe_bot.pipeline.speech import SAMPLE_RATE, quiet_cuts


def test_a_long_talk_is_cut_in_the_silences_and_loses_nothing():
    talk = np.random.default_rng(1).normal(0, 0.3, 70 * SAMPLE_RATE).astype(np.float32)
    for quiet in (24, 50):
        talk[quiet * SAMPLE_RATE:(quiet + 1) * SAMPLE_RATE] = 0
    pieces = quiet_cuts(talk)
    assert pieces[0][0] == 0 and pieces[-1][1] == len(talk)
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:], strict=False))   # no gap, nothing twice
    assert all(0 < end - start <= 28 * SAMPLE_RATE for start, end in pieces)
    cuts = [end / SAMPLE_RATE for _, end in pieces[:-1]]
    assert len(cuts) == 2 and 24 <= cuts[0] <= 25 and 50 <= cuts[1] <= 51
    assert quiet_cuts(talk[:5 * SAMPLE_RATE]) == [(0, 5 * SAMPLE_RATE)]


def test_a_failed_monthly_restore_test_alerts_once_and_a_good_one_waits_a_month(conn, tmp_path, monkeypatch):
    at, due, answer = datetime.now().astimezone(), [True], [{"destination": "disk", "ok": False, "error": "no key"}]
    monkeypatch.setattr(jobs.restic, "restore_tests_due", lambda c, when: ["A"] if due[0] and when == at else [])
    monkeypatch.setattr(jobs.restic, "restore_test", lambda c, cfg, only: answer)
    alerts = lambda: [r[0] for r in conn.execute("SELECT title FROM notification WHERE channel = 'alerts'")]  # noqa: E731
    jobs.monthly_restore_test(conn, Settings(tmp_path), at=at)
    assert len(alerts()) == 1 and "Monthly restore test from disk failed (no key)" in alerts()[0]
    answer[0] = {"destination": "disk", "ok": True}
    assert jobs.monthly_restore_test(conn, Settings(tmp_path), at=at) == answer
    due[0] = False
    assert jobs.monthly_restore_test(conn, Settings(tmp_path), at=at) == []
    assert len(alerts()) == 1   # a pass is never announced


def test_the_sunday_message_is_one_line_in_the_app(conn):
    assert len(briefing.send_weekly(conn, at=datetime(2026, 12, 27, 18, 0).astimezone())) == 1
    rows = conn.execute("SELECT channel, title FROM notification").fetchall()
    assert len(rows) == 1 and rows[0][0] == "bot" and rows[0][1].strip()


def test_short_names_ask_the_ai_at_most_every_half_hour(conn, monkeypatch):
    monkeypatch.setattr(shortnames, "backlog", lambda c: [1])
    first = shortnames.maybe_queue(conn)
    assert first and shortnames.maybe_queue(conn) is None   # one is waiting
    conn.execute("UPDATE job SET status = 'done' WHERE id = ?", (first,))
    assert shortnames.maybe_queue(conn) is None             # done, but only just asked
    old = (datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat()
    conn.execute("UPDATE setting SET value = ? WHERE key = 'short_names_tried'", (old,))
    assert shortnames.maybe_queue(conn) not in (None, first)
    monkeypatch.setattr(shortnames, "backlog", lambda c: [])
    conn.execute("UPDATE job SET status = 'done'")
    conn.execute("UPDATE setting SET value = ? WHERE key = 'short_names_tried'", (old,))
    assert shortnames.maybe_queue(conn) is None             # nothing without a name


@pytest.mark.parametrize(("before", "reloads"), [(2, True), (1, False)])
def test_the_talks_page_reloads_when_a_talk_is_done(tmp_path, before, reloads):
    from fastapi.testclient import TestClient

    from scribe_bot.core import db, progress
    from scribe_bot.web.app import create_app
    cfg = Settings(tmp_path)
    c = db.connect(cfg.db_path)
    db.migrate(c)
    queue.enqueue(c, "recording")
    assert len(progress.active_jobs(c)) == 1
    answer = TestClient(create_app(cfg)).get(f"/progress/talks?n={before}")
    c.close()
    assert answer.status_code == 200 and (answer.headers.get("HX-Refresh") == "true") is reloads
