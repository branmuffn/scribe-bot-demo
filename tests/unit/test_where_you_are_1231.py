"""Brian, 2026-12-31: reminders in the time of where you are, and the tidy-ups he said yes to. Made-up data only."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from scribe_bot.backup import restic, trash
from scribe_bot.core import db, settings, zone
from scribe_bot.discord_bot import notify, sender
from scribe_bot.pipeline import paths, recording
from scribe_bot.web.app import create_app, day_label, local_datetime, when_back
from scribe_bot.web.routes import snooze_options, snooze_until

PHONE = "Mozilla/5.0 (Android 16; Mobile; rv:146.0) Gecko/146.0 Firefox/146.0"


@pytest.fixture(autouse=True)
def back_home():
    yield
    zone.use(None)


@pytest.fixture
def cfg(tmp_path):
    return settings.Settings(data_dir=tmp_path)


@pytest.fixture
def conn(cfg):
    c = db.connect(cfg.db_path)
    db.migrate(c)
    yield c
    c.close()


def test_a_reminder_picked_in_tokyo_means_tokyo():
    zone.use("Asia/Tokyo")
    day = (zone.today() + timedelta(days=2)).isoformat()
    at = snooze_until("pick", f"{day}T18:00")
    assert at == f"{day}T09:00:00+00:00"
    assert "6:00 PM" in local_datetime(at) and "6:00 PM" in when_back(at)
    assert datetime.fromisoformat(snooze_until("tomorrow")).hour == 23   # 8 AM there
    assert all("Tokyo time" in text for value, text in snooze_options() if value != "1h")


def test_today_changes_at_midnight_there(monkeypatch):
    zone.use("Pacific/Kiritimati")
    east = zone.today()
    zone.use("Pacific/Niue")   # 25 hours apart: always another day
    assert zone.today() < east
    assert day_label(zone.today().isoformat()) == "today" and day_label(east.isoformat()) != "today"


@pytest.mark.parametrize("bad", [None, "", "../../etc/passwd", "Nowhere/Else", "x" * 200, "/etc/passwd"])
def test_a_made_up_zone_changes_nothing(bad):
    assert zone.use(bad) is None
    assert zone.local().utcoffset() == datetime.now().astimezone().utcoffset()
    assert zone.away() == "" and "time" not in dict(snooze_options())["tomorrow"]


def test_the_quiet_hours_follow_his_phone(conn):
    zone.remember(conn, zone.read("Asia/Tokyo"))
    sent = []
    go = lambda utc: sender.send_pending(conn, at=datetime(2026, 12, 31, utc, 30, tzinfo=timezone.utc),   # noqa: E731
                                         post=lambda url, text: sent.append(text), webhook=lambda c: "https://x.test")
    notify.enqueue(conn, "bot", "Ready: one", "/")
    conn.execute("UPDATE notification SET status = 'queued'")
    assert go(15)["held"] == 1 and not sent      # 12:30 AM there
    assert go(5)["sent"] == 1 and sent           # 2:30 PM there, the middle of the night in America


def test_pages_go_by_the_cookie_and_only_the_phone_moves_the_quiet_hours(conn, cfg):
    app = create_app(cfg, run=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("x")))
    with TestClient(app, base_url="http://localhost") as c:
        c.cookies.set("tz", "Asia/Tokyo")
        assert "!==540&&" in c.get("/tasks").text
        assert zone.phone(conn) is None, "a computer"
        c.get("/tasks", headers={"user-agent": PHONE})
        assert zone.phone(conn).key == "Asia/Tokyo"
        assert "Quiet hours 11 PM–7 AM, Tokyo time." in c.get("/settings/backups").text
        assert "Locked backups keep a copy for up to 24 months." in c.get("/help").text
        assert "Locked backups keep a copy for up to 24 months." in c.get("/conversations?trash=1").text
    assert str(restic.KEEP_MONTHS) in restic.KEEP


def test_old_undo_steps_go_and_young_ones_stay(conn, cfg):
    now = datetime.now(timezone.utc)
    for days in (8, 0):
        conn.execute("INSERT INTO undo_action (label, snapshot, created_at) VALUES (?, '[]', ?)", (str(days), (now - timedelta(days=days)).isoformat(timespec="seconds")))
    trash.purge(conn, cfg=cfg)
    assert [r[0] for r in conn.execute("SELECT label FROM undo_action")] == ["0"]


def test_the_second_copy_of_an_upload_goes_once_the_archive_is_there(conn, cfg, tmp_path):
    up, inbound = paths.uploads(cfg), tmp_path / "inbound"
    up.mkdir(parents=True, exist_ok=True); inbound.mkdir(exist_ok=True)
    old, new = ((datetime.now(timezone.utc) - timedelta(days=d)).isoformat(timespec="seconds") for d in (31, 1))
    def add(name, folder, archived, at, gone=None, same=False):
        f = folder / name; f.write_bytes(b"x")
        arch = f if same else tmp_path / f"{name}.caf"
        if archived and not same:
            arch.write_bytes(b"opus")
        conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, archive_path, original_deleted_at) VALUES ('web', ?, ?, ?, ?, ?)",
                     (str(f), name, at, str(arch), gone))
        return f
    goes = [add("a.m4a", up, True, old), add("b.m4a", up, True, old, gone=old)]
    stays = [add("c.m4a", up, False, old), add("d.m4a", up, True, new), add("e.m4a", inbound, True, old), add("f.m4a", up, True, old, same=True)]
    recording.cleanup_originals(conn, cfg)
    assert not any(f.exists() for f in goes) and all(f.exists() for f in stays)
    assert (tmp_path / "a.m4a.caf").exists()


@pytest.mark.skipif(not shutil.which("restic"), reason="restic is not installed")
def test_a_backup_of_moved_folders_holds_the_data_and_not_only_a_link(tmp_path):
    real = tmp_path / "new-place/data"
    real.mkdir(parents=True)
    (tmp_path / "old-place").symlink_to(real)
    cfg = settings.Settings(data_dir=tmp_path / "old-place")
    c = db.connect(cfg.db_path)
    db.migrate(c)
    sound = paths.archive(cfg) / "2026" / "talk.caf"
    sound.parent.mkdir(parents=True)
    sound.write_bytes(b"made-up sound")
    (real / "tmp").mkdir(exist_ok=True)
    (real / "tmp/scrap").write_bytes(b"x" * 999)
    restic.add_destination(c, "here", "made-up:", "a@example.com")

    def run(args, env=None, **k):   # the real restic, with a folder here instead of a drive
        env = {x: y for x, y in (env or os.environ).items() if x != "RESTIC_PASSWORD_COMMAND"}
        return subprocess.run(args, env={**env, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD": "made-up"}, **k)
    results = restic.run_backup(c, cfg, run=run)
    assert results[0]["ok"], results
    tested = restic.restore_test(c, cfg, run=run)
    assert tested[0]["ok"], tested
    listed = run(["restic", "ls", "latest"], capture_output=True, text=True).stdout
    assert "talk.caf" in listed and "scrap" not in listed
    c.close()
