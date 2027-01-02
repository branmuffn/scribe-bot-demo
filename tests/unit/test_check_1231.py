"""Fixes from the code check of December 31, 2026 (made-up data only)."""

import os

import re
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_bot.ai import extract
from scribe_bot.backup import restic
from scribe_bot.core import db
from scribe_bot.core.scheduler import Schedule
from scribe_bot.pipeline import merge
from scribe_bot.pipeline.recorder_names import parse_recorder_datetime
from scribe_bot.web import export
from test_auto_deploy import commit, m14  # noqa: F401
from test_backup_restic import FakeRestic
from test_backup_restic import setup as backup_setup
from test_merge import setup as merge_setup
from test_merge import talk
from test_web_pages import env, one  # noqa: F401

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def eastern(monkeypatch):
    tzset = getattr(time, "tzset", lambda: None)   # some Python builds for the Mac don't have it; the system looks at TZ itself
    monkeypatch.setenv("TZ", "America/New_York"); tzset()
    yield ZoneInfo("America/New_York")
    monkeypatch.undo(); tzset()


# ---------- start times from a phone in a zone behind ----------

@pytest.mark.parametrize("name, late_min, want", [
    ("Jan 10 at 10_00", 60, "16:00"),        # 10:00 one zone further west = 11:00 here
    ("20270110 100000", 62, "16:02"),        # the other way of naming, saved a little later
    ("Jan 10 at 10_00", 0, "15:00"),         # this zone, saved at its end
    ("Jan 10 at 10_00", 20, "15:00"),        # this zone, saved 20 minutes after its end
])
def test_start_time_from_a_zone_behind(eastern, name, late_min, want):
    saved = datetime(2027, 1, 10, 10, 0, tzinfo=eastern) + timedelta(minutes=45 + late_min)
    got = parse_recorder_datetime(name, saved.timestamp(), 45 * 60)
    assert got.strftime("%H:%M") == want


# ---------- night jobs when the clocks change ----------

def test_night_jobs_run_once_when_the_clocks_change(eastern):
    brief, week = Schedule("b", hour=7), Schedule("w", hour=18, weekday=6)
    def runs(s, a, b):
        return len(s.times_between(datetime(*a).astimezone(), datetime(*b).astimezone()))
    assert runs(brief, (2026, 10, 31, 7, 0), (2026, 11, 1, 3, 0)) == 0
    assert runs(week, (2026, 10, 25, 18, 0), (2026, 11, 1, 3, 0)) == 0
    assert runs(brief, (2026, 10, 31, 7, 0), (2026, 11, 1, 7, 0)) == 1
    assert runs(week, (2026, 10, 25, 18, 0), (2026, 11, 1, 18, 0)) == 1
    assert runs(brief, (2027, 3, 13, 7, 0), (2027, 3, 14, 7, 0)) == 1
    assert runs(week, (2027, 3, 7, 18, 0), (2027, 3, 14, 18, 0)) == 1


# ---------- people ----------

def test_last_spoken_is_put_right_once(conn):
    conn.execute("INSERT INTO person (id, name, last_spoken_at, created_at) VALUES (50, 'Ana', '2026-10-01T10:00:00+00:00', 'x')")
    for i, at in ((90, "2026-12-01T10:00:00-05:00"), (91, "2026-10-01T10:00:00+00:00")):
        conn.execute("INSERT INTO conversation (id, title, started_at, created_at, updated_at) VALUES (?, 'T', ?, 'x', 'x')", (i, at))
        conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id) VALUES (?, 0, 50)", (i,))
    sql = (Path(db.__file__).parent / "migrations/0044_last_spoken.sql").read_text()
    conn.executescript(sql)
    assert one(conn, "SELECT last_spoken_at FROM person WHERE id = 50") == "2026-12-01T15:00:00+00:00"
    conn.execute("UPDATE person SET last_spoken_at = '2026-12-20T10:00:00+00:00' WHERE id = 50")
    conn.executescript(sql)
    assert one(conn, "SELECT last_spoken_at FROM person WHERE id = 50").startswith("2026-12-20")   # a later date stays


def test_an_old_page_changes_only_its_own_field(env):  # noqa: F811
    client, conn, _ = env
    tid = one(conn, "SELECT id FROM task WHERE owner_person_id = 1 LIMIT 1")
    page = client.get("/tasks").text
    row = page[page.index(f'action="/tasks/{tid}/edit"') if f'action="/tasks/{tid}/edit"' in page else page.index(f'"/tasks/{tid}/edit"'):][:1500]
    assert 'name="owner"' not in row and 'name="only" value="due"' in row
    conn.execute("UPDATE task SET owner_person_id = 2, title = 'New title' WHERE id = ?", (tid,)); conn.commit()   # on another device
    client.post(f"/tasks/{tid}/edit", data={"only": "due", "due": "2027-02-01"})
    client.post(f"/tasks/{tid}/edit", data={"only": "title", "title": "Better title"})
    assert tuple(conn.execute("SELECT title, owner_person_id, due FROM task WHERE id = ?", (tid,)).fetchone()) == ("Better title", 2, "2027-02-01")
    client.post(f"/tasks/{tid}/edit", data={"only": "due", "due": ""})
    assert one(conn, "SELECT due FROM task WHERE id = ?", tid) is None

    conn.execute("UPDATE person SET notes = 'from the phone', area = 'school' WHERE id = 2"); conn.commit()
    name = one(conn, "SELECT name FROM person WHERE id = 2")
    client.post("/people/2/edit", data={"only": "aliases", "name": "Old", "aliases": "Al", "area": "work", "notes": "old"})
    assert tuple(conn.execute("SELECT name, aliases, area, notes FROM person WHERE id = 2").fetchone()) == (name, '["Al"]', "school", "from the phone")
    client.post("/people/2/edit", data={"name": name, "aliases": "", "area": "work", "notes": "all"})   # without JavaScript: everything
    assert tuple(conn.execute("SELECT aliases, area, notes FROM person WHERE id = 2").fetchone()) == ("[]", "work", "all")
    assert "data-only" in client.get("/people/2").text


def test_names_that_are_words(conn):
    fix = lambda t: extract._name_pattern("Will").sub("Bill", t)  # noqa: E731
    assert fix("Will is here. Will you come? I asked Will about it.") == "Bill is here. Will you come? I asked Bill about it."
    assert fix("- Will needs the plan\n- Will there be food?") == "- Bill needs the plan\n- Will there be food?"
    assert extract._name_pattern("Ana").sub("Eva", "Ana you know") == "Eva you know"


# ---------- talks ----------

def test_copied_summary_lists_only_what_is_open(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE conversation SET summary = 'S' WHERE id = 1")
    conn.execute("DELETE FROM task WHERE conversation_id = 1")
    for title, status, closed in (("Open one", "open", None), ("Finished one", "done", None), ("Dropped one", "done", "not_needed")):
        conn.execute("INSERT INTO task (conversation_id, title, owner_person_id, status, closed_as, created_at, updated_at) VALUES (1, ?, 1, ?, ?, 'x', 'x')", (title, status, closed))
    conn.commit()
    text = re.search(r'<textarea id="recap"[^>]*>(.*?)</textarea>', client.get("/conversations/1").text, re.S).group(1)
    assert "will:\n- Open one\n" in text and "Done:\n- Finished one\n" in text and "Dropped one" not in text
    conn.execute("UPDATE task SET status = 'done', closed_as = 'not_needed' WHERE conversation_id = 1"); conn.commit()
    text = re.search(r'<textarea id="recap"[^>]*>(.*?)</textarea>', client.get("/conversations/1").text, re.S).group(1)
    assert "will:" not in text and "Done:" not in text


def test_the_live_card_is_fetched_alone(env):  # noqa: F811
    client, _, _ = env
    part = client.get("/conversations/1?part=progress")
    assert part.status_code == 200 and "transcript" not in part.text and len(part.text) < len(client.get("/conversations/1").text) / 3


def test_merging_the_same_talks_twice_makes_one(env, tmp_path, monkeypatch):  # noqa: F811
    client, conn, cfg = env
    merge_setup(conn, tmp_path, monkeypatch)
    ids = [r if isinstance(r := talk(conn, cfg, n, 2), int) else r[0] for n in (1, 2)]
    monkeypatch.setattr(merge, "_to_wav", lambda src, dst: dst.write_bytes(Path(src).read_bytes()))
    real, inside = merge._join, []

    def join(work, items):
        out = real(work, items)
        if not inside:
            inside.append(1)
            inside.append(merge.merge_talks(conn, cfg, ids))   # the other device is faster
            work.mkdir(parents=True, exist_ok=True)
            out = real(work, items)
        return out
    monkeypatch.setattr(merge, "_join", join)
    with pytest.raises(merge.MergeError, match="meanwhile"):
        merge.merge_talks(conn, cfg, ids)
    assert one(conn, "SELECT count(*) FROM recording WHERE source = 'merge'") == 1
    assert len(list((Path(cfg.data_dir)).rglob("merged-talks-*.m4a"))) == 1


def test_a_recording_without_sound_is_not_restored(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("INSERT INTO recording (id, source, original_path, sha256, received_at, status, title, audio_deleted_at) VALUES (77, 'recorder', '/x', 'g77', 'x', 'declined', 'Gone', ?)", (db.now(),))
    rid = conn.execute("INSERT INTO review_item (kind, ref_id, payload, status, resolved_at, created_at) VALUES ('approval', 77, '{\"recording_id\": 77}', 'dismissed', ?, ?)", (db.now(), db.now())).lastrowid
    conn.commit()
    page = client.get("/review?tab=dismissed").text
    assert "sound deleted" in page and f"/review/{rid}/restore" not in page
    assert client.post(f"/review/{rid}/restore").status_code == 409
    assert one(conn, "SELECT status FROM recording WHERE id = 77") == "declined"


def test_pdf_says_when_letters_are_missing(monkeypatch):
    from fpdf import FPDF
    said = []
    real = FPDF.multi_cell
    monkeypatch.setattr(FPDF, "multi_cell", lambda self, w, h, text="", **kw: (said.append(text), real(self, w, h, text, **kw))[1])
    export.to_pdf("# Talk\n\nHello? “Fine” – yes", "Talk")
    assert not any("can't be shown" in t for t in said)
    export.to_pdf("# Talk\n\n你好", "Talk")
    assert any("can't be shown" in t for t in said)


# ---------- backups ----------

def test_a_hanging_backup_ends_as_failed(tmp_path):
    cfg, conn = backup_setup(tmp_path, n_dest=1)

    def hangs(args, **kw):
        if args[1] == "backup":
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        return subprocess.CompletedProcess(args, 0, "", "")
    assert restic.run_backup(conn, cfg, hangs)[0]["error"] == "restic backup stopped: no end after 3 h"


@pytest.mark.parametrize("same", [True, False])
def test_the_restore_test_tries_a_sound_too(tmp_path, monkeypatch, same):
    cfg, conn = backup_setup(tmp_path, n_dest=1)
    from scribe_bot.pipeline import paths
    f = paths.archive(cfg) / "2026" / "a.m4a"
    f.parent.mkdir(parents=True); f.write_bytes(b"sound")
    fake = FakeRestic()

    def run(args, **kw):
        if args[1] == "ls":
            return subprocess.CompletedProcess(args, 0, f"snapshot 1 of [x]\n{f.parent}\n{f}\n", "")
        if args[1] == "restore" and args[-1] == str(f):
            back = Path(args[args.index("--target") + 1]) / f.relative_to(f.anchor)
            back.parent.mkdir(parents=True, exist_ok=True); back.write_bytes(b"sound" if same else b"other")
            return subprocess.CompletedProcess(args, 0, "", "")
        return fake(args, **kw)
    restic.run_backup(conn, cfg, run)
    r = restic.restore_test(conn, cfg, run)[0]
    assert r["ok"] is same and (same or "not the same" in r["error"])


# ---------- scripts ----------

def test_a_failed_update_is_told(m14):  # noqa: F811
    new = commit(m14.github, "b")
    (m14.home / "deploy_fails").write_text("")
    m14.run(); m14.run()
    q = (m14.data / "health/queue.txt").read_text()
    assert m14.calls() == [new] and q.count("\n") == 1 and f"update {new[:7]} failed" in q


def test_a_failed_download_gets_one_more_try(m14):  # noqa: F811
    new = commit(m14.github, "b")
    m14.deploy.write_text('#!/bin/bash\necho "$1" >> "$HOME/deploy_calls"\necho "fatal: Could not resolve host: github.com"\nexit 1\n')
    m14.run(); m14.run()
    assert m14.calls() == [new] and not (m14.data / "health/queue.txt").exists()
    m14.run(AUTO_DEPLOY_RETRY_S="0")
    m14.run(AUTO_DEPLOY_RETRY_S="0")
    assert m14.calls() == [new, new] and "failed" in (m14.data / "health/queue.txt").read_text()


@pytest.mark.parametrize("watcher", [True, False])
def test_only_one_program_repairs_the_wifi(tmp_path, watcher):
    home, bin_ = tmp_path / "home", tmp_path / "bin"
    page = home / "Library/Application Support/m14-health/page.json"
    page.parent.mkdir(parents=True); bin_.mkdir(); (home / "scribe-bot-data/health").mkdir(parents=True)
    page.write_text("{}")
    if not watcher:
        os.utime(page, (time.time() - 3600,) * 2)
    (home / "scribe-bot-data/health/net_down_since").write_text(str(int(time.time()) - 400))
    for name, body in {"ping": "exit 1", "curl": "exit 1", "sleep": "exit 0", "security": "exit 1", "pmset": "echo \"Now drawing from 'AC Power' 100%\"",
                       "networksetup": f'echo "$*" >> {tmp_path}/net'}.items():
        (bin_ / name).write_text(f"#!/bin/bash\n{body}\n"); (bin_ / name).chmod(0o755)
    subprocess.run(["bash", str(REPO / "scripts/health_watch.sh")], env={"HOME": str(home), "PATH": f"{bin_}:/usr/bin:/bin"}, timeout=30, capture_output=True)
    net = (tmp_path / "net").read_text() if (tmp_path / "net").exists() else ""
    assert net.count("-setairportpower") == (0 if watcher else 2)
