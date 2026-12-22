"""Backend review of 2026-12-21: one test (or more) per finding, named by its number. Synthetic data only."""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from pipeline_fakes import FakeEngine, drop_file
from scribe_bot.ai import extract
from scribe_bot.core import db
from scribe_bot.pipeline import ingest, paths, recorder_names, speech
from test_ai import GOOD, factory, make_conversation
from test_web_pages import env, one  # noqa: F401


@pytest.fixture
def fake_speech():
    ingest._seen.clear()
    speech.set_engine(FakeEngine([], [], {}))
    yield
    speech.set_engine(None)
    ingest._seen.clear()


# --- H4: recordings made in a time zone ahead of the M14 ---
# File times are built from the test machine's own clock, so these hold in any zone (time.tzset() isn't on every Python).

def saved(*args) -> float:
    return datetime(*args).timestamp()


def start_of(name: str, mtime: float, secs: float = 600) -> datetime:
    return datetime.fromisoformat(recorder_names.started_at(name, mtime, secs))


@pytest.mark.parametrize("ahead", range(1, 13))
def test_h4_a_phone_ahead_of_the_m14_keeps_the_real_day(ahead):
    """15:00 on the phone, 10 minutes long, saved while the M14's clock shows `ahead` hours earlier: the name looks later
    than the save time. It used to become last year (or last week for weekday names)."""
    end = datetime(2026, 12, 22, 15, 10) - timedelta(hours=ahead)
    real = (end - timedelta(minutes=10)).astimezone(timezone.utc)
    assert start_of("Dec 22 at 15_00", end.timestamp()) == real
    assert start_of("Team sync - Tuesday at 15_00", end.timestamp()) == real       # 2026-12-22 is a Tuesday
    assert start_of("20261222 150000", end.timestamp()) == real                    # Voice Memos names


def test_h4_new_year_and_midnight_abroad():
    """Already January 1 (or Wednesday) on the phone while the M14 is still on December 31 (or Tuesday)."""
    assert start_of("Jan 1 at 09_00", saved(2026, 12, 31, 20, 10)) == datetime(2026, 12, 31, 20, 0).astimezone()
    assert start_of("Wednesday at 09_00", saved(2026, 12, 22, 20, 10)) == datetime(2026, 12, 22, 20, 0).astimezone()


def test_h4_real_older_names_still_go_back():
    assert start_of("Dec 31 at 23_30", saved(2027, 1, 1, 0, 20)) == datetime(2026, 12, 31, 23, 30).astimezone()
    assert start_of("Dec 24 at 15_00", saved(2026, 12, 22, 9, 0)) == datetime(2025, 12, 24, 15, 0).astimezone()   # 2 days ahead: no zone does that
    assert start_of("Friday at 15_00", saved(2026, 12, 22, 9, 0)) == datetime(2026, 12, 18, 15, 0).astimezone()
    assert start_of("Dec 22 at 08_30", saved(2026, 12, 22, 9, 0)) == datetime(2026, 12, 22, 8, 30).astimezone()


def test_h4_the_restart_date_fix_leaves_a_zone_ahead_start_alone(env):
    """fix_recorded_dates runs at every worker start: it must not swap the right start for the name's clock time."""
    _, conn, _ = env
    got = datetime(2026, 12, 22, 2, 10).astimezone(timezone.utc)
    rid = conn.execute("INSERT INTO recording (source, original_path, sha256, received_at, status, title) VALUES "
                       "('upload', '/x/20261222 150000.m4a', 'h4', ?, 'done', '20261222 150000')", (got.isoformat(),)).lastrowid
    start = (got - timedelta(minutes=10)).isoformat()
    cid = conn.execute("INSERT INTO conversation (recording_id, title, started_at, created_at, updated_at) VALUES (?, 'T', ?, ?, ?)",
                       (rid, start, start, start)).lastrowid
    ingest.fix_recorded_dates(conn)
    assert one(conn, "SELECT started_at FROM conversation WHERE id = ?", cid) == start


def test_h4_the_inbox_date_is_never_later_than_when_it_arrived():
    from scribe_bot.web.routes import recorded_at
    got = datetime(2026, 12, 22, 2, 10).astimezone(timezone.utc)
    assert recorded_at("Dec 22 at 15_00", got.isoformat()) == got
    assert recorded_at("20261222 150000", got.isoformat()) == got
    eve = datetime(2026, 12, 31, 20, 10).astimezone(timezone.utc)
    assert recorded_at("Jan 1 at 09_00", eve.isoformat()) == eve                   # not January 1 of the year ending
    assert recorded_at("Dec 30 at 10_00", datetime(2027, 1, 2, 9, 0).astimezone().isoformat()).year == 2026


# --- H1: Cancel puts a recording back in the Inbox, in the mode Brian uses ("auto": no approval item was ever made) ---

def new_recording(conn, cfg, name="Garden plans.m4a", content=b"garden") -> int:
    paths.inbound(cfg).mkdir(parents=True, exist_ok=True)
    ingest.scan_inbound(conn, cfg)                                    # baseline
    drop_file(paths.inbound(cfg), name, content)
    [rid] = ingest.scan_inbound(conn, cfg)
    return rid


def test_h1_cancel_lists_the_recording_in_the_inbox(env, fake_speech):
    client, conn, cfg = env
    rid = new_recording(conn, cfg)
    assert one(conn, "SELECT count(*) FROM review_item WHERE kind = 'approval' AND ref_id = ?", rid) == 0
    client.post("/processing/pause")
    job = one(conn, "SELECT id FROM job WHERE recording_id = ?", rid)
    assert client.post(f"/processing/{job}/cancel", follow_redirects=False).headers["location"] == f"/inbox#rec-{rid}"
    page = client.get("/inbox").text
    assert f'id="rec-{rid}"' in page and "Garden plans" in page
    item = one(conn, "SELECT id FROM review_item WHERE kind = 'approval' AND ref_id = ? AND status = 'open'", rid)
    client.post(f"/review/{item}/approve", data={"ai": "0"})           # and it can be sent again from there
    assert one(conn, "SELECT count(*) FROM job WHERE recording_id = ?", rid) == 1


def test_h1_cancel_after_process_at_stays_cancelled(env, fake_speech):
    """The reopened item still had its old "process at" time, now past, so the worker sent it again (with AI) at once."""
    from scribe_bot.pipeline import control
    client, conn, cfg = env
    rid = new_recording(conn, cfg)
    conn.execute("DELETE FROM job WHERE recording_id = ?", (rid,))
    conn.execute("UPDATE recording SET status = 'awaiting_approval' WHERE id = ?", (rid,))
    ingest.request_approval(conn, rid, "Garden plans", 120, False)
    item = one(conn, "SELECT id FROM review_item WHERE ref_id = ? AND kind = 'approval'", rid)
    control.schedule(conn, item, "2026-01-01T00:00:00+00:00", True, None)
    assert control.process_due(conn) == [rid]
    assert control.cancel(conn, one(conn, "SELECT id FROM job WHERE recording_id = ?", rid), cfg.jobs_dir) == rid
    assert control.process_due(conn) == [] and f'id="rec-{rid}"' in client.get("/inbox").text


def test_h1_the_nightly_check_brings_back_recordings_already_lost(env, fake_speech):
    from scribe_bot.pipeline import recording
    client, conn, cfg = env
    rid = new_recording(conn, cfg)
    conn.execute("DELETE FROM job WHERE recording_id = ?", (rid,))
    conn.execute("UPDATE recording SET status = 'awaiting_approval' WHERE id = ?", (rid,))
    assert f'id="rec-{rid}"' not in client.get("/inbox").text
    out = recording.reconcile(conn, cfg)
    assert out["back_in_inbox"] == 1 and f'id="rec-{rid}"' in client.get("/inbox").text
    assert recording.reconcile(conn, cfg)["back_in_inbox"] == 0


# --- H3: running the AI again keeps what Brian did ---

def ai(conn, cid, **change) -> None:
    assert extract.extract_conversation(conn, cid, factory=factory([{**GOOD, **change}]))["status"] == "done"


def task_id(conn, cid, title) -> int:
    return one(conn, "SELECT id FROM task WHERE conversation_id = ? AND title = ?", cid, title)


def rows(conn, cid) -> list[tuple]:
    return [tuple(r) for r in conn.execute("SELECT title, status FROM task WHERE conversation_id = ? ORDER BY title, status", (cid,))]


def test_h3_finished_deleted_and_edited_tasks_do_not_come_back(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    client.post(f"/tasks/{task_id(conn, cid, 'Book the hall')}/done")
    client.post(f"/tasks/{task_id(conn, cid, 'Check parking')}/delete")
    client.post(f"/tasks/{task_id(conn, cid, 'Send the budget')}/edit", data={"title": "Send me the final numbers", "owner": 1})
    want = [("Book the hall", "done"), ("Check parking", "dropped"), ("Send me the final numbers", "open")]
    ai(conn, cid)
    assert rows(conn, cid) == want
    # the AI words two of them a little differently the next time, on the same lines, and finds a new one there
    ai(conn, cid, tasks=[{"title": "Book the hall for the fair", "owner": "Brian", "confidence": 0.9, "line": 2},
                         {"title": "check parking.", "owner": "Brian", "confidence": 0.9, "line": 1},
                         {"title": "Print the flyers", "owner": "Brian", "confidence": 0.9, "line": 2}])
    assert rows(conn, cid) == sorted([*want, ("Print the flyers", "open")])


def test_h3_reminders_and_looks_right_stay(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    hall, parking = task_id(conn, cid, "Book the hall"), task_id(conn, cid, "Check parking")
    conn.execute("UPDATE task SET remind_at = '2099-01-01T00:00:00+00:00' WHERE id = ?", (hall,))
    client.post(f"/tasks/{parking}/sure")
    ai(conn, cid)
    assert one(conn, "SELECT remind_at FROM task WHERE id = ?", hall) == "2099-01-01T00:00:00+00:00"
    assert tuple(conn.execute("SELECT inbox, confidence FROM task WHERE id = ?", (parking,)).fetchone()) == (0, 1)
    assert len(rows(conn, cid)) == 3
    assert one(conn, "SELECT count(*) FROM review_item WHERE kind = 'inbox' AND status = 'open' AND conversation_id = ?", cid) == 0
    # kept tasks can still be found (their search rows used to go with the AI's)
    assert one(conn, "SELECT count(*) FROM search_index WHERE kind = 'task' AND ref_id = ?", hall) == 1


def test_h3_undo_of_looks_right_lets_the_ai_replace_it_again(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    parking = task_id(conn, cid, "Check parking")
    client.post(f"/tasks/{parking}/sure")
    client.post(f"/undo/{one(conn, 'SELECT max(id) FROM undo_action')}")
    assert one(conn, "SELECT kept FROM task WHERE id = ?", parking) == 0


def test_h3_the_name_and_summary_brian_typed_stay(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid, title="Spring fair planning", short_title="Spring fair")
    assert one(conn, "SELECT title FROM conversation WHERE id = ?", cid) == "Spring fair planning"
    client.post(f"/conversations/{cid}/summary", data={"title": "Fair with Alex"})
    ai(conn, cid, title="Something else", short_title="Else", summary="A new summary.")
    assert tuple(conn.execute("SELECT title, short_title, summary FROM conversation WHERE id = ?", (cid,)).fetchone()) == \
        ("Fair with Alex", "Fair with Alex", "A new summary.")                   # only the name was his
    client.post(f"/conversations/{cid}/summary", data={"summary": "My own words."})
    ai(conn, cid, title="Something else", summary="Again a new summary.")
    assert one(conn, "SELECT summary FROM conversation WHERE id = ?", cid) == "My own words."


def test_h3_undoing_a_rename_gives_the_name_back_to_the_ai(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    client.post(f"/conversations/{cid}/summary", data={"title": "Oops"})
    client.post(f"/undo/{one(conn, 'SELECT max(id) FROM undo_action')}")
    ai(conn, cid, title="Spring fair planning")
    assert one(conn, "SELECT title FROM conversation WHERE id = ?", cid) == "Spring fair planning"


def test_h3_picking_the_other_version_uses_its_summary(env):
    """Compare > keep the other one is a choice Brian makes after his edit, so that summary wins; his talk name stays."""
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    client.post(f"/conversations/{cid}/summary", data={"title": "Fair with Alex", "summary": "My own words."})
    extract.extract_conversation(conn, cid, approved=True, keep=False, factory=factory([{**GOOD, "title": "T", "summary": "The other one."}]))
    client.post(f"/conversations/{cid}/compare/keep", data={"which": "other"})
    assert tuple(conn.execute("SELECT title, summary FROM conversation WHERE id = ?", (cid,)).fetchone()) == ("Fair with Alex", "The other one.")


def test_h3_removed_and_edited_decisions_and_people_notes_do_not_come_back(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    did = one(conn, "SELECT id FROM decision WHERE conversation_id = ?", cid)
    fid = one(conn, "SELECT id FROM person_fact WHERE conversation_id = ?", cid)
    client.post(f"/decisions/{did}/edit", data={"text": "The fair is on the 14th"})
    client.post(f"/facts/{fid}/confirm", data={"ok": 0})
    ai(conn, cid)
    assert [r[0] for r in conn.execute("SELECT text FROM decision WHERE conversation_id = ?", (cid,))] == ["The fair is on the 14th"]
    assert [r[0] for r in conn.execute("SELECT confirmed FROM person_fact WHERE conversation_id = ?", (cid,))] == [0]


def test_h3_a_change_made_while_the_ai_is_working_stays(env):
    """The AI call takes a minute; a rename in that time was written over."""
    client, conn, _ = env
    cid, _ = make_conversation(conn, area=None)

    class Slow:
        def call(self, model, system, user, max_tokens=16000):
            client.post(f"/conversations/{cid}/summary", data={"title": "Typed meanwhile"})
            client.post(f"/conversations/{cid}/area", data={"area": "school"})
            return factory([{**GOOD, "title": "AI name", "area": "work", "area_confidence": 0.99}])(None).call(model, system, user)
    extract.extract_conversation(conn, cid, factory=lambda account: Slow())
    assert tuple(conn.execute("SELECT title, area FROM conversation WHERE id = ?", (cid,)).fetchone()) == ("Typed meanwhile", "school")
    assert {r[0] for r in conn.execute("SELECT area FROM task WHERE conversation_id = ?", (cid,))} == {"school"}


def test_h3_naming_a_speaker_also_updates_the_wording_used_to_match(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid, tasks=[{"title": "Call Speaker 1 about parking", "owner": "Brian", "confidence": 0.9, "line": 2}])
    tid = task_id(conn, cid, "Call Speaker 1 about parking")
    client.post(f"/tasks/{tid}/edit", data={"title": "Parking", "owner": 1})
    import re
    extract._patch_text(conn, cid, [(re.compile("Speaker 1"), "Casey")])
    ai(conn, cid, tasks=[{"title": "Call Casey about parking", "owner": "Brian", "confidence": 0.9, "line": 9}])
    assert ("Call Casey about parking", "open") not in rows(conn, cid)


def test_h3_words_in_other_alphabets_are_compared_too():
    kept = [{"texts": ["预订大厅"], "line": 2}]
    assert extract._already_handled("预订大厅", 2, kept) and not extract._already_handled("发送预算", 2, kept)


def test_migration_0041_on_a_database_with_talks_and_edits(tmp_path, monkeypatch):
    """A made-up database at version 40 with the kinds of rows Brian's has: nothing is lost, and his past renames,
    edits and "Looks right" ticks are recognized."""
    from pathlib import Path
    real = db.MIGRATIONS_DIR
    old = tmp_path / "old"; old.mkdir()
    for f in real.glob("*.sql"):
        if int(f.name[:4]) <= 40:
            (old / f.name).write_text(f.read_text())
    monkeypatch.setattr(db, "MIGRATIONS_DIR", Path(old))
    conn = db.connect(tmp_path / "m.db"); db.migrate(conn)
    t0, t1, t2 = ("2026-12-01T10:00:00+00:00", "2026-12-02T10:00:00+00:00", "2026-12-03T10:00:00+00:00")
    for cid, title, summary, status in ((1, "Typed name", "AI summary", "extracted"), (2, "AI name", "His summary", "extracted"),
                                        (3, "AI name after", "S", "extracted"), (4, "Plain", None, "transcribed"), (5, "Untouched", "S", "done")):
        conn.execute("INSERT INTO conversation (id, title, summary, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (cid, title, summary, status, t0, t0))
    for tid, title, status, rated in ((1, "Edited wording", "open", "wrong"), (2, "Deleted", "dropped", "wrong"), (3, "Ticked", "open", None), (4, "Plain", "open", None)):
        conn.execute("INSERT INTO task (id, conversation_id, title, status, rated, confidence, created_at, updated_at) VALUES (?, 1, ?, ?, ?, 1, ?, ?)",
                     (tid, title, status, rated, t0, t0))
    conn.execute("INSERT INTO decision (id, conversation_id, text, rated, created_at) VALUES (1, 1, 'His decision', 'right', ?)", (t0,))
    conn.execute("INSERT INTO person_fact (id, conversation_id, value, confirmed, created_at) VALUES (1, 1, 'His note', 1, ?)", (t0,))

    def act(label, table, rid, before, at=t1, undone=None):
        conn.execute("INSERT INTO undo_action (label, snapshot, created_at, undone_at) VALUES (?, ?, ?, ?)",
                     (label, json.dumps([{"table": table, "id": rid, "before": before}]), at, undone))
    act("Renamed the talk", "conversation", 1, {"title": "AI name", "summary": "AI summary"})
    act("Edited the summary", "conversation", 2, {"title": "AI name", "summary": "AI summary"})
    act("Renamed the talk", "conversation", 3, {"title": "First name", "summary": "S"})            # the AI ran again after it
    act("Renamed the talk", "conversation", 5, {"title": "Untouched before", "summary": "S"}, undone=t2)
    conn.execute("INSERT INTO ledger_entry (time, provider, model, task, sent_summary, conversation_id, status) "
                 "VALUES (?, 'anthropic', 'm', 'extract', 'x', 3, 'ok')", (t2,))
    act("Task edited", "task", 1, {"title": "AI wording"})
    act("Marked as right", "task", 3, {"title": "Ticked"})
    act("Edited a decision", "decision", 1, {"text": "AI decision"})
    act("Edited a note", "person_fact", 1, {"value": "AI note"})
    tables = ("conversation", "task", "decision", "person_fact", "undo_action", "review_item", "ledger_entry")
    before = {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in tables}
    monkeypatch.setattr(db, "MIGRATIONS_DIR", real)
    assert 41 in db.migrate(conn)
    for t in tables:   # every old column of every row is exactly as it was (opened_at aside, see H5)
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})")][:len(before[t][0]) if before[t] else 0]
        if before[t]:
            keep = [i for i, c in enumerate(cols) if c != "opened_at"]
            assert [tuple(r)[i] for r in conn.execute(f"SELECT * FROM {t}") for i in keep] == [r[i] for r in before[t] for i in keep], t
    assert [r[0] for r in conn.execute("SELECT id FROM conversation WHERE title_chosen = 1")] == [1]
    assert [r[0] for r in conn.execute("SELECT id FROM conversation WHERE summary_chosen = 1")] == [2]
    assert [r[0] for r in conn.execute("SELECT id FROM task WHERE kept = 1")] == [3]
    assert [r[0] for r in conn.execute("SELECT ai_text FROM task ORDER BY id")] == ["AI wording", "Deleted", "Ticked", "Plain"]
    assert one(conn, "SELECT ai_text FROM decision") == "AI decision" and one(conn, "SELECT ai_text FROM person_fact") == "AI note"
    conn.close()


# --- H5: a talk with AI notes is finished ---

def test_h5_a_talk_with_ai_notes_counts_as_finished(env):
    from scribe_bot.discord_bot import notify
    client, conn, _ = env
    cid, _ = make_conversation(conn, area=None)
    ai(conn, cid)                                                                 # the real AI step: status 'extracted'
    assert one(conn, "SELECT status FROM conversation WHERE id = ?", cid) == "extracted"
    row = f'data-id="{cid}"'
    page = client.get("/conversations").text
    assert row in client.get("/conversations?unsorted=1").text and "Not sorted · 1" in page          # asks where it belongs
    assert 'badge-new">New<' in page.split(row)[1].split("data-id=")[0]
    client.cookies.set("area", "work")
    assert row not in client.get("/conversations").text                          # not under every area any more
    client.cookies.clear()
    nid = notify.enqueue(conn, "bot", "Ready: Synthetic planning call", f"/conversations/{cid}")
    assert client.get(f"/conversations/{cid}").status_code == 200
    assert one(conn, "SELECT opened_at FROM conversation WHERE id = ?", cid)
    notify.tidy(conn)
    assert one(conn, "SELECT dismissed_at FROM notification WHERE id = ?", nid)   # its Ready note tidies itself
    assert 'badge-new">New<' not in client.get("/conversations").text.split(row)[1].split("data-id=")[0]


def test_h5_a_prefetched_talk_is_marked_when_shown(env):
    client, conn, _ = env
    cid, _ = make_conversation(conn)
    ai(conn, cid)
    client.get(f"/conversations/{cid}", headers={"sec-purpose": "prefetch"})
    assert one(conn, "SELECT opened_at FROM conversation WHERE id = ?", cid) is None
    client.post(f"/conversations/{cid}/opened")
    assert one(conn, "SELECT opened_at FROM conversation WHERE id = ?", cid)


def test_h5_old_talks_do_not_all_turn_new(conn):
    """Migration 0042: talks finished before the fix count as opened (like 0013 did), so no wave of "New" badges."""
    from pathlib import Path
    t = "2026-12-01T10:00:00+00:00"
    for cid, status, opened in ((1, "extracted", None), (2, "transcribed", None), (3, "extracted", "2026-12-05T10:00:00+00:00")):
        conn.execute("INSERT INTO conversation (id, title, status, opened_at, created_at, updated_at) VALUES (?, 'T', ?, ?, ?, ?)",
                     (cid, status, opened, t, t))
    conn.executescript(next(Path(db.MIGRATIONS_DIR).glob("0042_*.sql")).read_text())
    assert [r[0] for r in conn.execute("SELECT opened_at FROM conversation ORDER BY id")] == [t, None, "2026-12-05T10:00:00+00:00"]


# --- H2: a recording is either processed or refused with a reason, never "saved" and then ignored ---

JSON = {"accept": "application/json"}


def test_h2_every_type_the_app_accepts_is_one_the_pipeline_picks_up():
    from scribe_bot.web.routes import AUDIO_TYPES, UPLOAD_TYPES
    assert set(UPLOAD_TYPES) == paths.AUDIO_EXTS == set(AUDIO_TYPES)


@pytest.mark.parametrize("name", ["Voice note 2026-12-22 02_10.ogg", "Voice note 2026-12-22 02_10.m4a"])
def test_h2_a_voice_note_becomes_a_recording(env, fake_speech, name):
    client, conn, cfg = env
    ingest.scan_inbound(conn, cfg)
    r = client.post("/capture/upload", headers=JSON, files=[("file", (name, b"note", "audio/ogg"))])
    assert r.json()["results"][0]["result"] == "audio"
    old = datetime.now().timestamp() - 120
    os.utime(cfg.data_dir / "uploads" / name, (old, old))
    [rid] = ingest.scan_inbound(conn, cfg)
    assert one(conn, "SELECT status FROM recording WHERE id = ?", rid) == "queued"


def test_h2_webm_is_refused_with_one_clear_sentence(env):
    client, conn, cfg = env
    webm = ("file", ("Note.webm", b"x", "audio/webm"))
    said = "Scribe Bot can't read webm files, so “Note.webm” wasn't saved. Use m4a, mp3, wav, opus, ogg, aac or flac."
    r = client.post("/capture/upload", headers=JSON, files=[webm, ("file", ("Good.m4a", b"y", "audio/mp4"))])
    assert [x["result"] for x in r.json()["results"]] == ["badtype", "audio"] and r.json()["results"][0]["why"] == said
    r = client.post("/capture/upload", files=[webm])
    assert r.status_code == 400 and said in r.json()["detail"]
    for name, kind in (("Note.webm", "audio/webm"), ("Note.webm", "video/webm"), ("Memo.amr", "audio/amr")):   # the phone's share sheet
        r = client.post("/capture/share", files=[("files", (name, b"x", kind))])
        assert r.status_code == 400 and "wasn't saved" in r.json()["detail"], name
    assert [p.name for p in (cfg.data_dir / "uploads").iterdir()] == ["Good.m4a"]
    assert one(conn, "SELECT count(*) FROM capture") == 0
    # Firefox's voice notes were called .webm but are Ogg, which the M14 reads: kept, under the right name
    r = client.post("/capture/upload", headers=JSON, files=[("file", ("Voice note 1.webm", b"OggS rest", "audio/webm"))])
    assert r.json()["results"][0]["result"] == "audio" and (cfg.data_dir / "uploads" / "Voice note 1.ogg").read_bytes() == b"OggS rest"
    page = client.get("/capture").text
    assert "Not WebM" in page and "or webm" not in page


def test_h2_the_recorder_asks_for_a_format_the_m14_reads():
    """Chrome: AAC in .m4a. Firefox (Brian's phone): Ogg. Neither: it says so and records nothing."""
    import re
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed here")
    src = (Path(db.__file__).parents[1] / "web" / "static" / "app.js").read_text()
    fn = re.search(r"  function recType\(\) \{.*?\n  \}\n", src, re.S)[0]
    code = fn + """
      var got = [["audio/webm", "audio/mp4;codecs=mp4a.40.2"], ["audio/webm", "audio/ogg;codecs=opus"], ["audio/webm", "audio/mp4;codecs=opus"]].map(function (can) {
        global.MediaRecorder = { isTypeSupported: function (t) { return can.indexOf(t) >= 0; } }; global.window = { MediaRecorder: MediaRecorder };
        return recType(); });
      console.log(JSON.stringify(got));"""
    out = subprocess.run([node, "-"], input=code, capture_output=True, text=True, timeout=30)
    assert json.loads(out.stdout) == ["audio/mp4;codecs=mp4a.40.2", "audio/ogg;codecs=opus", None], out.stderr
    assert "audio/webm" not in src[src.index("function bindRecorder"):src.index("function netNote")]


# --- M1: an AI call that fails is tried again, and if it never works Brian can see it ---

class Clock:
    """Runs the worker's queue at made-up times: `later(s)` moves on."""
    def __init__(self, monkeypatch):
        from scribe_bot.core import queue
        self.at = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        monkeypatch.setattr(queue, "now", lambda: self.at.isoformat(timespec="seconds"))

    def later(self, seconds):
        self.at += timedelta(seconds=seconds)


def down(status=None):
    from scribe_bot.ai import providers
    return providers.ProviderError("no connection", status)


def use_ai(monkeypatch, replies):
    """Every AI call in the app gets these made-up replies (an Exception is raised instead); never the network."""
    from scribe_bot.ai import router
    real, make = router.run, factory(replies)
    monkeypatch.setattr(router, "run", lambda *a, **k: real(*a, **{**k, "factory": make}))


def run_ai_jobs(conn, tmp_path, kinds=None):
    from scribe_bot import worker
    from scribe_bot.core import queue
    return queue.run_all(conn, worker.PIPELINES, tmp_path / "jobs")


def problems(conn) -> list[dict]:
    return [json.loads(r[0]) for r in conn.execute("SELECT payload FROM review_item WHERE kind = 'inbox' AND status = 'open' AND ref_id IS NULL")]


def test_m1_a_short_outage_ends_with_notes(env, monkeypatch, tmp_path):
    from scribe_bot.ai import jobs
    client, conn, _ = env
    conn.execute("DELETE FROM review_item")
    cid, _ = make_conversation(conn)
    clock = Clock(monkeypatch)
    use_ai(monkeypatch, [down(), down(529), GOOD])
    job = jobs.queue_rerun(conn, cid, approved=True)
    assert run_ai_jobs(conn, tmp_path) == [job] and run_ai_jobs(conn, tmp_path) == []     # waits, and doesn't hold the queue
    assert "Summary on its way" in client.get(f"/conversations/{cid}").text
    clock.later(121); run_ai_jobs(conn, tmp_path)
    clock.later(121); assert run_ai_jobs(conn, tmp_path) == []                            # the second wait is longer
    clock.later(600); run_ai_jobs(conn, tmp_path)
    assert one(conn, "SELECT summary FROM conversation WHERE id = ?", cid) == GOOD["summary"]
    assert one(conn, "SELECT status FROM job WHERE id = ?", job) == "done" and problems(conn) == []
    assert one(conn, "SELECT count(*) FROM notification WHERE title LIKE 'AI notes ready:%'") == 1


def test_m1_a_long_outage_leaves_a_visible_item_with_try_again(env, monkeypatch, tmp_path):
    from scribe_bot.ai import jobs
    client, conn, _ = env
    conn.execute("DELETE FROM review_item")
    cid, _ = make_conversation(conn)
    clock = Clock(monkeypatch)
    replies = [down() for _ in range(20)]
    use_ai(monkeypatch, replies)
    jobs.queue_rerun(conn, cid, approved=True)
    for _ in range(12):
        run_ai_jobs(conn, tmp_path); clock.later(8000)
    assert len(replies) == 20 - 1 - len(jobs.RETRY_WAITS)                                 # it stops trying
    [p] = problems(conn)
    assert p["title"] == "AI notes didn't work" and p["again"] == f"/conversations/{cid}/rerun/confirm"
    page = client.get("/review").text
    assert "AI notes didn&#39;t work" in page and f'href="/conversations/{cid}/rerun/confirm"' in page and "Try again" in page
    jobs.queue_rerun(conn, cid, approved=True)                                            # tapped: the item goes while it runs
    assert problems(conn) == []


def test_m1_a_wrong_key_or_the_cap_is_said_at_once(env, monkeypatch, tmp_path):
    from scribe_bot.ai import jobs, ledger, router
    client, conn, _ = env
    conn.execute("DELETE FROM review_item")
    cid, _ = make_conversation(conn)
    Clock(monkeypatch)
    use_ai(monkeypatch, [down(401), GOOD])
    jobs.queue_rerun(conn, cid, approved=True)
    run_ai_jobs(conn, tmp_path)
    assert len(problems(conn)) == 1 and run_ai_jobs(conn, tmp_path) == []                 # trying again can't help
    router.set_offline(conn, True)
    jobs.queue_detail(conn, cid); run_ai_jobs(conn, tmp_path)
    assert [p["title"] for p in problems(conn)] == ["AI notes didn't work", "Detailed notes didn't work"]
    assert "offline" in problems(conn)[1]["reason"]


def test_m1_processing_says_ai_notes_only_when_there_are_some(env):
    client, conn, _ = env
    rec = one(conn, "SELECT recording_id FROM conversation WHERE id = 1")
    conn.execute("DELETE FROM job")
    conn.execute("INSERT INTO job (kind, recording_id, payload, status, created_at, updated_at) VALUES ('recording', ?, '{\"ai\": true}', 'done', ?, ?)",
                 (rec, db.now(), db.now()))
    assert "<dd>AI notes</dd>" in client.get("/processing").text
    conn.execute("UPDATE conversation SET summary = NULL WHERE id = 1")
    page = client.get("/processing").text
    assert "<dd>Transcript only</dd>" in page and "<dd>AI notes</dd>" not in page


def test_m1_a_new_recording_says_the_notes_are_late_not_just_ready(conn, tmp_path, monkeypatch, fake_speech):
    from pipeline_fakes import segment
    from scribe_bot import worker
    from scribe_bot.ai import router
    from scribe_bot.core import queue, settings
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(tmp_path / "data"))
    cfg = settings.load()
    clock = Clock(monkeypatch)
    use_ai(monkeypatch, [down(), GOOD])
    speech.set_engine(FakeEngine([segment([(i, "hello") for i in range(1, 20)])], [{"start": 0, "end": 20, "speaker": 0}], {0: [0.0, 1.0, 0.0]}))
    ingest.want_ai(conn, hashlib.sha256(b"garden").hexdigest())                           # "Transcribe + AI notes" on the upload card
    ingest.scan_inbound(conn, cfg)
    drop_file(paths.uploads(cfg), "Weekly sync.m4a", b"garden"); ingest.scan_inbound(conn, cfg)
    queue.run_all(conn, worker.PIPELINES, cfg.jobs_dir)
    cid = one(conn, "SELECT id FROM conversation")
    first = one(conn, "SELECT title FROM notification WHERE link = ?", f"/conversations/{cid}")
    assert first.startswith("Transcript ready: Weekly sync") and "AI notes will follow" in first
    assert one(conn, "SELECT status FROM recording") == "done"                            # nothing hangs on the AI
    clock.later(121); queue.run_all(conn, worker.PIPELINES, cfg.jobs_dir)
    assert one(conn, "SELECT status FROM conversation WHERE id = ?", cid) == "extracted"
    # with the offline switch on nothing will follow by itself: it says so and leaves the item
    router.set_offline(conn, True)
    ingest.want_ai(conn, hashlib.sha256(b"two").hexdigest())
    drop_file(paths.uploads(cfg), "Second.m4a", b"two"); ingest.scan_inbound(conn, cfg)
    queue.run_all(conn, worker.PIPELINES, cfg.jobs_dir)
    assert "AI notes didn't work" in one(conn, "SELECT title FROM notification ORDER BY id DESC LIMIT 1")
    assert problems(conn)[0]["title"] == "AI notes didn't work"


# --- M4: a step that kills the worker stops after 3 tries, and the next recording runs ---

def test_m4_a_job_that_keeps_killing_the_worker_gives_up(conn, tmp_path):
    from scribe_bot.core import queue
    ran = []

    class Killed(BaseException):
        """Stands in for the process dying: nothing after it runs."""

    def boom(ctx):
        ran.append(ctx.job_id)
        if ctx.job_id == bad:
            raise Killed()
    bad, good = queue.enqueue(conn, "recording"), queue.enqueue(conn, "recording")
    for _ in range(6):
        try:
            queue.run_all(conn, {"recording": [("transcribe", boom)]}, tmp_path)
        except Killed:
            continue
    assert ran == [bad, bad, bad, good]
    assert one(conn, "SELECT status FROM job WHERE id = ?", good) == "done"
    status, error = conn.execute("SELECT status, error FROM job WHERE id = ?", (bad,)).fetchone()
    assert status == "failed" and "stopped 3 times" in error
    assert queue.retry(conn, bad) and one(conn, "SELECT status FROM job WHERE id = ?", bad) == "pending"   # Try again still works



# --- M3: one bad file doesn't stop the worker ---

def test_m3_one_bad_file_does_not_stop_the_others_or_the_schedules(env, fake_speech, monkeypatch):
    import logging
    from scribe_bot import worker
    from scribe_bot.core import scheduler
    _, conn, cfg = env
    ingest._bad.clear()
    ingest.scan_inbound(conn, cfg)
    drop_file(paths.inbound(cfg), "A bad one.m4a", b"bad"); drop_file(paths.inbound(cfg), "Good one.m4a", b"good")
    real, tried = ingest.sha256, []

    def sha256(p):
        if p.name == "A bad one.m4a":
            tried.append(p)
            raise PermissionError(13, "Permission denied")
        return real(p)
    monkeypatch.setattr(ingest, "sha256", sha256)
    ran = []
    monkeypatch.setattr(worker, "PIPELINES", {"recording": [("only", lambda ctx: ran.append("job"))]})
    monkeypatch.setattr(worker, "SCHEDULES", [scheduler.Schedule("nightly", hour=2, run=lambda missed: ran.append("schedule"))])
    long_ago = (datetime.now().astimezone() - timedelta(days=2)).isoformat()
    conn.execute("INSERT INTO schedule_run (job_name, last_success_at, status) VALUES ('nightly', ?, 'ok')", (long_ago,))
    for _ in range(3):
        worker.tick(conn, cfg, logging.getLogger("test"))
    assert ran == ["schedule", "job"] and one(conn, "SELECT count(*) FROM recording WHERE title = 'Good one'") == 1
    assert len(tried) == 1                                                        # not read again every 30 seconds
    notes = [r[0] for r in conn.execute("SELECT title FROM notification WHERE channel = 'alerts'")]
    assert notes == ["“A bad one.m4a” can't be added: Permission denied. Trying again every 10 minutes"]
    conn.execute("UPDATE notification SET dismissed_at = created_at"); ingest._bad.clear()   # dismissed and still bad: quiet for a day
    worker.tick(conn, cfg, logging.getLogger("test"))
    assert len(tried) == 2 and one(conn, "SELECT count(*) FROM notification WHERE channel = 'alerts'") == 1
    monkeypatch.setattr(ingest, "sha256", real)                                   # readable again: added after the wait
    ingest._bad.clear()
    worker.tick(conn, cfg, logging.getLogger("test"))
    assert one(conn, "SELECT count(*) FROM recording WHERE title = 'A bad one'") == 1


def test_m3_schedules_run_even_if_the_whole_scan_fails(env, monkeypatch):
    import logging
    from scribe_bot import worker
    from scribe_bot.core import queue, scheduler
    _, conn, cfg = env
    ran = []
    monkeypatch.setattr(ingest, "scan_inbound", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(worker, "PIPELINES", {"demo": [("only", lambda ctx: ran.append("job"))]})
    monkeypatch.setattr(worker, "SCHEDULES", [scheduler.Schedule("nightly", hour=2, run=lambda missed: ran.append("schedule"))])
    long_ago = (datetime.now().astimezone() - timedelta(days=2)).isoformat()
    conn.execute("INSERT INTO schedule_run (job_name, last_success_at, status) VALUES ('nightly', ?, 'ok')", (long_ago,))
    queue.enqueue(conn, "demo")
    worker.tick(conn, cfg, logging.getLogger("test"))
    assert ran == ["schedule", "job"]


# --- M2: changing a wrong speaker name takes the voice and the name back from the wrong person ---

def voices(conn, cfg):
    """Made-up voice numbers for talk 1's speakers, and Alex's voiceprint from one other talk."""
    from scribe_bot.pipeline import identify
    clusters = {r["cluster"]: [1.0 if i == n else 0.0 for i in range(4)]
                for n, r in enumerate(conn.execute("SELECT cluster FROM speaker WHERE conversation_id = 1 ORDER BY id"))}
    identify.save_embeddings(cfg, 1, clusters)
    conn.execute("DELETE FROM voiceprint")
    return identify


def print_of(conn, pid):
    from scribe_bot.pipeline import identify
    r = conn.execute("SELECT embedding, sample_count FROM voiceprint WHERE person_id = ?", (pid,)).fetchone()
    return ([round(x, 3) for x in identify.from_blob(r["embedding"])], r["sample_count"]) if r else None


def test_m2_a_corrected_name_leaves_the_wrong_person(env):
    client, conn, cfg = env
    voices(conn, cfg)
    client.post("/speakers/3/name", data={"new_name": "Wrong Person"})
    wrong = one(conn, "SELECT id FROM person WHERE name = 'Wrong Person'")
    conn.execute("UPDATE conversation SET summary = 'Wrong Person sends the notes.' WHERE id = 1")
    conn.execute("UPDATE task SET owner_person_id = ?, title = 'Wrong sends notes' WHERE id = 2", (wrong,))
    assert print_of(conn, wrong)[1] == 1
    client.post("/speakers/3/name", data={"new_name": "Right Person"})
    right = one(conn, "SELECT id FROM person WHERE name = 'Right Person'")
    assert print_of(conn, wrong) is None and print_of(conn, right)[1] == 1
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == "Right Person sends the notes."
    assert tuple(conn.execute("SELECT owner_person_id, title FROM task WHERE id = 2").fetchone()) == (right, "Right Person sends notes")
    # Undo puts all of it back
    uid = one(conn, "SELECT max(id) FROM undo_action WHERE undone_at IS NULL")
    client.post(f"/undo/{uid}")
    assert one(conn, "SELECT person_id FROM speaker WHERE id = 3") == wrong
    assert print_of(conn, wrong)[1] == 1 and print_of(conn, right) is None
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == "Wrong Person sends the notes."
    assert tuple(conn.execute("SELECT owner_person_id, title FROM task WHERE id = 2").fetchone()) == (wrong, "Wrong sends notes")


def test_m2_the_same_name_again_does_not_count_twice(env):
    client, conn, cfg = env
    voices(conn, cfg)
    for _ in range(3):
        client.post("/speakers/3/name", data={"new_name": "Sam Sample"})
    sam = one(conn, "SELECT id FROM person WHERE name = 'Sam Sample'")
    assert print_of(conn, sam)[1] == 1


def test_m2_a_guess_that_was_wrong_never_touches_their_voiceprint(env):
    """An automatic match (not confirmed) never went into the voiceprint, so nothing is taken out of it."""
    client, conn, cfg = env
    identify = voices(conn, cfg)
    conn.execute("INSERT INTO voiceprint (person_id, embedding, sample_count, updated_at) VALUES (2, ?, 4, ?)",
                 (identify.to_blob([0.0, 0.0, 0.0, 1.0]), db.now()))
    conn.execute("UPDATE speaker SET person_id = 2, confirmed = 0, match_score = 0.7 WHERE id = 3")
    client.post("/speakers/3/name", data={"new_name": "Sam Sample"})
    assert print_of(conn, 2) == ([0.0, 0.0, 0.0, 1.0], 4)


def test_m2_undo_of_not_x_puts_every_text_back(env):
    client, conn, _ = env
    conn.execute("UPDATE decision SET text = 'Alex Example moves the launch' WHERE id = 1")
    client.post("/speakers/1/unassign")
    assert "Alex" not in one(conn, "SELECT text FROM decision WHERE id = 1")
    client.post(f"/undo/{one(conn, 'SELECT max(id) FROM undo_action')}")
    assert one(conn, "SELECT text FROM decision WHERE id = 1") == "Alex Example moves the launch"


# --- M9: exports leave out what Brian removed ---

def test_m9_removed_tasks_and_decisions_are_not_exported(env):
    client, conn, _ = env
    conn.execute("UPDATE task SET title = 'Zebra task', status = 'dropped' WHERE id = 2")
    conn.execute("UPDATE decision SET text = 'Zebra decision', rated = 'wrong' WHERE id = 1")
    from scribe_bot.web import export
    md = export.conversation_md(conn, 1)
    assert "Zebra" not in md and "Tasks" in md
    # a person's export leaves out talks in Trash
    t = db.now()
    cid = conn.execute("INSERT INTO conversation (title, status, deleted_at, created_at, updated_at) VALUES ('Trashed', 'extracted', ?, ?, ?)", (t, t, t)).lastrowid
    conn.execute("INSERT INTO task (conversation_id, title, owner_person_id, status, created_at, updated_at) VALUES (?, 'Yak task', 2, 'open', ?, ?)", (cid, t, t))
    conn.execute("INSERT INTO person_fact (conversation_id, person_id, value, created_at) VALUES (?, 2, 'Yak note', ?)", (cid, t))
    conn.execute("INSERT INTO task (title, owner_person_id, status, created_at, updated_at) VALUES ('Typed by hand', 2, 'open', ?, ?)", (t, t))
    md = export.person_md(conn, 2)
    assert "Yak" not in md and "Typed by hand" in md


# --- M10: the date filters use Brian's day ---

def test_m10_an_evening_talk_is_found_on_its_own_day(env):
    from scribe_bot.ai.extract import reindex_ai_text
    from scribe_bot.backup import export
    client, conn, _ = env
    evening = datetime(2026, 12, 10, 23, 30).astimezone()            # late evening on this computer's clock
    early = datetime(2026, 12, 10, 0, 10).astimezone()
    for title, at in (("Zebra evening", evening), ("Zebra morning", early)):
        cid = conn.execute("INSERT INTO conversation (title, summary, started_at, status, area, created_at, updated_at) VALUES (?, 'zebra words', ?, 'extracted', 'work', ?, ?)",
                           (title, at.astimezone(timezone.utc).isoformat(timespec="seconds"), db.now(), db.now())).lastrowid
        reindex_ai_text(conn, cid)
        assert export.filename(conn.execute("SELECT * FROM conversation WHERE id = ?", (cid,)).fetchone()).startswith("2026-12-10-")
    for url in ("/conversations?area=all&", "/search?area=all&q=zebra&"):
        on = client.get(f"{url}start=2026-12-10&end=2026-12-10").text
        assert "Zebra evening" in on and "Zebra morning" in on, url
        for day in ("2026-12-09", "2026-12-11"):
            page = client.get(f"{url}start={day}&end={day}").text
            assert "Zebra evening" not in page and "Zebra morning" not in page, (url, day)
        assert client.get(f"{url}start=nonsense").status_code == 200


# --- L1: glossary fixes are whole words ---

@pytest.mark.parametrize("text,fixes,want", [
    ("Brian met ian. Ian's plan, IAN!", {"ian": "Iain"}, "Brian met Iain. Iain's plan, Iain!"),
    ("the C plus plus team", {"c plus plus": "C++"}, "the C++ team"),
    ("ask about a\\b", {"a\\b": r"\\1 \\g<0>"}, r"ask about \\1 \\g<0>"),
    ("José and Jos", {"jos": "Joss"}, "José and Joss"),
    ("我们明天见李雷吧", {"李雷": "李磊"}, "我们明天见李磊吧"),
    ("我和ian说", {"ian": "Iain"}, "我和Iain说"),
])
def test_l1_glossary(text, fixes, want):
    from scribe_bot.ai import prompts
    assert prompts.apply_glossary(text, fixes) == want


# --- L8: an upload that breaks off leaves nothing behind ---

def test_l8_a_cut_off_upload_is_not_a_recording(tmp_path):
    from types import SimpleNamespace
    from scribe_bot.web.routes import capture

    class Full:
        n = 0

        def read(self, size):
            self.n += 1
            if self.n > 1:
                raise OSError(28, "No space left on device")
            return b"half"
    with pytest.raises(OSError):
        capture.save_upload(tmp_path, SimpleNamespace(filename="Garden.m4a", file=Full()))
    assert list(tmp_path.iterdir()) == []
    import io
    saved = [capture.save_upload(tmp_path, SimpleNamespace(filename="Garden.m4a", file=io.BytesIO(b))) for b in (b"one", b"two")]
    assert [p.name for p in saved] == ["Garden.m4a", "Garden (1).m4a"] and [p.read_bytes() for p in saved] == [b"one", b"two"]
    assert len(list(tmp_path.iterdir())) == 2
