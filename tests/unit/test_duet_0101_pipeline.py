"""Claude Duet's second look at its finds of January 1, 2027, in the pipeline, AI, backup and core (made-up data only)."""
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pipeline_fakes import BRIAN_VOICE, GUEST_VOICE, THIRD_VOICE, FakeEngine, drop_file, segment
from scribe_bot.ai import extract, prompts, shortnames
from scribe_bot.backup import export as readable
from scribe_bot.backup import trash
from scribe_bot.core import db, queue, scheduler
from scribe_bot.discord_bot import sender
from scribe_bot.pipeline import control, identify, ingest, merge, paths, recorder_names, recording, speech
from test_merge import merge_env, setup, talk
from test_pipeline_recording import PIPELINES, cfg, record, seed_brian, turns, words  # noqa: F401
from test_web_pages import env, one  # noqa: F401

POST = {"sec-fetch-site": "same-origin"}


def finds(conn, word, kind="summary"):
    return one(conn, "SELECT count(*) FROM search_index WHERE search_index MATCH ? AND kind = ?", word, kind)


@pytest.fixture
def ai_calls(cfg, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr("scribe_bot.ai.extract.extract_conversation",
                        lambda c, cid: calls.append(cid) or {"status": "done", "cost_usd": 0.07})
    speech.set_engine(FakeEngine([segment(words(1, 20, "hello"))], turns((0, 20, 0)), {0: GUEST_VOICE}))
    return calls


# ---------- 3: Transcript only stays Transcript only ----------

def test_processing_a_transcript_only_talk_again_sends_nothing_to_the_ai(conn, cfg, ai_calls):  # noqa: F811
    conv, _ = record(conn, cfg, ai=False)
    job = recording.rerun(conn, conv["id"])
    assert queue.run_next(conn, PIPELINES, cfg.jobs_dir) == job
    assert one(conn, "SELECT status FROM job WHERE id = ?", job) == "done" and ai_calls == []


def test_processing_a_talk_with_ai_notes_again_makes_them_again(conn, cfg, ai_calls):  # noqa: F811
    conv, _ = record(conn, cfg, ai=True)
    recording.rerun(conn, conv["id"]); queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert ai_calls == [conv["id"]] * 2
    conn.execute("UPDATE job SET payload = json_set(payload, '$.ai', json('false'))")       # Transcript only at first,
    conn.execute("UPDATE conversation SET summary = 'Made later', processed_by = 'a:claude' WHERE id = ?", (conv["id"],))   # then "Make AI notes"
    recording.rerun(conn, conv["id"]); queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert ai_calls == [conv["id"]] * 3


def test_a_recording_that_lost_its_job_comes_back_as_transcript_only_with_its_date(conn, cfg, ai_calls):  # noqa: F811
    ingest.scan_inbound(conn, cfg)
    f = drop_file(paths.inbound(cfg), "Nov 2 at 09_30.m4a")
    ended = datetime(2026, 11, 2, 9, 32).astimezone().timestamp()
    os.utime(f, (ended, ended))
    [rid] = ingest.scan_inbound(conn, cfg)
    conn.execute("DELETE FROM job")
    assert recording.reconcile(conn, cfg)["requeued"] == 1
    queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert ai_calls == [] and one(conn, "SELECT status FROM recording WHERE id = ?", rid) == "done"
    started = one(conn, "SELECT started_at FROM conversation WHERE recording_id = ?", rid)
    assert datetime.fromisoformat(started).timestamp() == datetime(2026, 11, 2, 9, 30).astimezone().timestamp()


# ---------- 6, 72: deleted audio goes ----------

def test_the_audio_of_a_failed_recording_goes_with_its_deleted_talk(conn, cfg, monkeypatch):  # noqa: F811
    eng = FakeEngine([segment(words(1, 20, "hello"))], turns((0, 20, 0)), {0: GUEST_VOICE})
    eng.transcribe = lambda samples: 1 / 0
    speech.set_engine(eng)
    ingest.scan_inbound(conn, cfg)
    f = drop_file(paths.inbound(cfg), "Broken.m4a")
    [rid] = ingest.scan_inbound(conn, cfg)
    for _ in range(3):
        queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert one(conn, "SELECT status FROM job") == "failed" and one(conn, "SELECT status FROM recording") == "processing"
    vault = Path(one(conn, "SELECT vault_path FROM recording"))
    conn.execute("UPDATE conversation SET deleted_at = '2026-10-01T00:00:00+00:00'")
    trash.purge(conn, cfg=cfg)
    assert not vault.exists() and not f.exists() and one(conn, "SELECT audio_deleted_at FROM recording WHERE id = ?", rid)


def test_a_merge_of_a_merge_takes_all_its_parts_along(conn, cfg):  # noqa: F811
    root = cfg.data_dir
    files = {}
    for rid, status in ((1, "merged"), (2, "merged"), (3, "merged"), (4, "merged"), (5, "done")):
        files[rid] = root / "vault" / f"{rid}.m4a"
        files[rid].parent.mkdir(parents=True, exist_ok=True); files[rid].write_bytes(b"%d" % rid)
        conn.execute("INSERT INTO recording (id, source, original_path, vault_path, sha256, received_at, status, title) VALUES (?, 'upload', '/x', ?, ?, ?, ?, 'R')",
                     (rid, str(files[rid]), f"s{rid}", db.now(), status))
    for whole, part in ((4, 1), (4, 2), (5, 4), (5, 3)):   # 1 + 2 = 4, 4 + 3 = 5
        conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, prev_status) VALUES (?, ?, ?, 0, 1, 'awaiting_approval')",
                     (whole, part, part))
    trash.purge_audio(conn, cfg, "2026-01-01")
    assert not any(f.exists() for f in files.values())


# ---------- 7, 73, 74, 76: merging recordings ----------

def test_unmerge_doesnt_start_a_recording_whose_process_at_time_has_passed(env, tmp_path, monkeypatch):  # noqa: F811
    client, conn, cfg = env  # noqa: F811
    setup(conn, tmp_path, monkeypatch)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    ahead = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat(timespec="seconds")
    item = lambda rid: conn.execute("SELECT * FROM review_item WHERE kind = 'approval' AND ref_id = ?", (rid,)).fetchone()  # noqa: E731
    control.schedule(conn, item(71)["id"], past, True, None)
    control.schedule(conn, item(72)["id"], ahead, True, None)
    new = merge.merge(conn, cfg, [71, 72])
    merge.unmerge(conn, cfg, new)
    assert control.process_due(conn) == [] and one(conn, "SELECT count(*) FROM job WHERE kind = 'recording'") == 0
    assert item(71)["status"] == "open" and item(71)["snoozed_until"] is None and "process_at" not in item(71)["payload"]
    assert json.loads(item(72)["payload"])["process_at"] == ahead and item(72)["snoozed_until"] == ahead   # still to come: kept


def test_a_recording_taken_during_the_merge_is_not_processed_twice(env, tmp_path, monkeypatch):  # noqa: F811
    client, conn, cfg = env  # noqa: F811
    setup(conn, tmp_path, monkeypatch)
    plain = merge._encode
    monkeypatch.setattr(merge, "_encode", lambda wav, dst: (plain(wav, dst), ingest.approve(conn, 71, ai=False)))
    with pytest.raises(merge.MergeError, match="started processing"):
        merge.merge(conn, cfg, [71, 72])
    assert one(conn, "SELECT count(*) FROM recording WHERE id > 72") == 0
    assert one(conn, "SELECT status FROM recording WHERE id = 72") == "awaiting_approval" and list(paths.uploads(cfg).glob("*.m4a")) == []


def test_a_merge_that_fails_half_way_leaves_nothing_to_pick_up(env, tmp_path, monkeypatch):  # noqa: F811
    client, conn, cfg = env  # noqa: F811
    real = merge._encode
    setup(conn, tmp_path, monkeypatch)
    monkeypatch.setattr(merge, "_encode", real)

    def full_disk(args, **kw):
        Path(args[-1]).write_bytes(b"half")
        raise subprocess.CalledProcessError(1, "afconvert")
    monkeypatch.setattr(merge.subprocess, "run", full_disk)
    with pytest.raises(merge.MergeError, match="nothing was merged"):
        merge.merge(conn, cfg, [71, 72])
    assert ingest.inbound_files(cfg) == [] and list((cfg.data_dir / "tmp").glob("merge-*")) == []


def test_merging_says_it_when_the_joined_sound_cant_be_saved(env, tmp_path, monkeypatch):  # noqa: F811
    client, conn, cfg = env  # noqa: F811
    setup(conn, tmp_path, monkeypatch)

    def full_disk(src, dst):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ingest.shutil, "copy2", full_disk)                   # the joined file is there, its vault copy fails
    r = client.post("/inbox/merge", data={"ids": "72,71"}, headers=POST)
    assert r.status_code == 400 and "nothing was merged" in r.text
    assert one(conn, "SELECT status FROM recording WHERE id = 71") == "awaiting_approval" and ingest.inbound_files(cfg) == []


def test_names_that_are_only_a_date_leave_no_loose_plus():
    f = recorder_names.fallback_title
    assert f("Oct 10 at 11_30 + Oct 11 at 11_30") == "Conversation"
    assert f("Kickoff + Oct 11 at 11_30") == "Kickoff" and f("Oct 11 at 11_30 + Kickoff") == "Kickoff"
    assert f("Kickoff + Oct 11 at 11_30 + Budget") == "Kickoff + Budget"
    assert f("C++ class") == "C++ class" and f("Notes on C++") == "Notes on C++" and f("Tea + cake") == "Tea + cake"


# ---------- 24, 25: Search ----------

def test_search_finds_a_talk_without_ai_notes_by_its_title(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE conversation SET summary = NULL, takeaways = NULL, detailed = NULL WHERE id = 1")
    extract.reindex_ai_text(conn, 1)
    client.post("/conversations/1/summary", headers=POST, data={"title": "Plumber appointment"})
    assert one(conn, "SELECT title FROM conversation WHERE id = 1") == "Plumber appointment"
    assert finds(conn, "plumber") == 1 and "Plumber" in client.get("/search?q=plumber").text
    assert "No results" not in client.get("/search?q=plumber").text


def test_a_new_transcript_only_talk_is_found_by_its_title(conn, cfg, ai_calls):  # noqa: F811
    conv, _ = record(conn, cfg, name="Plumber appointment.m4a", ai=False)
    assert conv["title"] == "Plumber appointment" and finds(conn, "plumber") == 1
    recording.rerun(conn, conv["id"]); queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert finds(conn, "plumber") == 1                                      # once, also after a second time


def test_detailed_notes_stay_in_search(env, monkeypatch):  # noqa: F811
    client, conn, _ = env
    extract.reindex_ai_text(conn, 1)
    reply = lambda text: type("C", (), {"text": text, "cost_usd": 0.01})()  # noqa: E731
    monkeypatch.setattr(extract.router, "run", lambda *a, **k: reply("## Harbor\n- the walrus sleeps"))
    extract.detail_conversation(conn, 1)
    assert finds(conn, "walrus") == 1
    client.post("/conversations/1/summary", headers=POST, data={"title": "New name"})
    assert finds(conn, "walrus") == 1
    monkeypatch.setattr(extract.router, "run", lambda *a, **k: reply("## Harbor\n- the otter sleeps"))
    extract.detail_conversation(conn, 1)                                    # made again: the old words are gone
    assert finds(conn, "walrus") == 0 and finds(conn, "otter") == 1


def test_talks_from_before_get_their_titles_and_detailed_notes_into_search_once(env):  # noqa: F811
    _, conn, _ = env
    conn.execute("DELETE FROM search_index WHERE kind != 'segment'")
    conn.execute("UPDATE conversation SET title = 'Plumber appointment', summary = NULL, detailed = '- the walrus sleeps' WHERE id = 1")
    assert extract.index_missing(conn) == 1
    assert finds(conn, "plumber") == 1 and finds(conn, "walrus") == 1 and finds(conn, "hi", "segment") == 1
    assert extract.index_missing(conn) == 0


# ---------- 27, 71: an older recording ----------

def test_last_spoke_never_goes_backward(conn, cfg):  # noqa: F811
    seed_brian(conn)
    speech.set_engine(FakeEngine([segment(words(1, 20, "hello"))], turns((0, 20, 0)), {0: BRIAN_VOICE}))
    conn.execute("UPDATE person SET last_spoken_at = '2030-01-01T10:00:00+00:00' WHERE id = 1")
    record(conn, cfg)
    assert one(conn, "SELECT last_spoken_at FROM person WHERE id = 1") == "2030-01-01T10:00:00+00:00"


def test_a_talk_older_than_30_days_can_be_processed_again(conn, cfg, ai_calls):  # noqa: F811
    conv, _ = record(conn, cfg, ai=False)
    assert recording.cleanup_originals(conn, cfg, at=datetime.now(timezone.utc) + timedelta(days=40)) == 1
    job = recording.rerun(conn, conv["id"])
    queue.run_next(conn, PIPELINES, cfg.jobs_dir)
    assert tuple(conn.execute("SELECT status, error FROM job WHERE id = ?", (job,)).fetchone()) == ("done", None)


# ---------- 28: the Ready ping ----------

def test_the_ready_ping_of_a_busy_talk_reaches_discord(conn, cfg, monkeypatch):  # noqa: F811
    title = "A long talk about the garden, the fence, the shed and everything that is planned for spring"

    def notes(c, cid):
        c.execute("UPDATE conversation SET title = ? WHERE id = ?", (title, cid))
        for owner, inbox in ((1, 0), (1, 1), (2, 0)):
            c.execute("INSERT INTO task (conversation_id, title, owner_person_id, inbox, created_at, updated_at) VALUES (?, 'x', ?, ?, ?, ?)",
                      (cid, owner, inbox, db.now(), db.now()))
        return {"status": "done"}
    conn.execute("INSERT INTO person (id, name, created_at) VALUES (2, 'Alex Example', ?)", (db.now(),))
    monkeypatch.setattr("scribe_bot.ai.extract.extract_conversation", notes)
    speech.set_engine(FakeEngine([segment(words(1, 20, "hi") + words(21, 40, "there"))], turns((0, 20, 0), (20, 40, 1)), {0: GUEST_VOICE, 1: THIRD_VOICE}))
    record(conn, cfg)
    note = one(conn, "SELECT title FROM notification WHERE link LIKE '/conversations/%'")
    assert note.startswith("Ready: A long talk about the garden") and " · 1 for you · 1 owed to you · 1 unsure · 2 speakers to name · took" in note
    posted = []
    sent = sender.send_pending(conn, at=datetime.now().astimezone().replace(hour=12), post=lambda u, t: posted.append(t), webhook=lambda c: "hook")
    assert sent["sent"] == 1 and sent["blocked"] == 0 and note in posted[0]


def test_ai_notes_ready_with_a_long_title_reaches_discord_too(env):  # noqa: F811
    from scribe_bot.ai import jobs
    _, conn, _ = env
    conn.execute("UPDATE conversation SET title = ? WHERE id = 1", ("word " * 40,))
    jobs.ready_note(conn, 1, {"status": "done"}, "Detailed notes")
    assert sender.title_ok(one(conn, "SELECT title FROM notification ORDER BY id DESC LIMIT 1"))


# ---------- 29: naming a voice in a merged talk ----------

def test_naming_a_voice_in_a_merged_talk_teaches_it(env, monkeypatch):  # noqa: F811
    client, conn, cfg = merge_env(env, monkeypatch)  # noqa: F811
    a, _, _ = talk(conn, cfg, 1, 2)
    b, _, _ = talk(conn, cfg, 2, 1)
    identify.save_embeddings(cfg, a, {0: BRIAN_VOICE, 1: GUEST_VOICE})
    identify.save_embeddings(cfg, b, {0: BRIAN_VOICE, 1: THIRD_VOICE})
    new = merge.merge_talks(conn, cfg, [a, b])
    me, guest, third = [r[0] for r in conn.execute("SELECT id FROM speaker WHERE conversation_id = ? ORDER BY cluster", (new,))]
    assert identify.speaker_embedding(conn, me, cfg) == BRIAN_VOICE
    pid = identify.enroll(conn, third, name="Nora Made Up", cfg=cfg)
    assert identify.from_blob(one(conn, "SELECT embedding FROM voiceprint WHERE person_id = ?", pid)) == THIRD_VOICE
    identify.unenroll(conn, third, pid, cfg=cfg)
    assert one(conn, "SELECT count(*) FROM voiceprint WHERE person_id = ?", pid) == 0
    trash._purge_talks(conn, [new], cfg)
    assert not identify.embeddings_file(cfg, new).exists()


def test_talks_without_voice_numbers_still_merge(env, monkeypatch):  # noqa: F811
    client, conn, cfg = merge_env(env, monkeypatch)  # noqa: F811
    a, b = talk(conn, cfg, 1, 2)[0], talk(conn, cfg, 2, 1)[0]
    new = merge.merge_talks(conn, cfg, [a, b])
    sid = one(conn, "SELECT max(id) FROM speaker WHERE conversation_id = ?", new)
    assert identify.speaker_embedding(conn, sid, cfg) is None


# ---------- 30, 69: exports ----------

def test_the_export_numbers_speakers_like_the_app(env):  # noqa: F811
    client, conn, _ = env
    conn.execute("UPDATE speaker SET cluster = cluster + 4")          # voices under 8 seconds were left out before these
    conn.execute("UPDATE speaker SET person_id = NULL WHERE id = 1")
    c = conn.execute("SELECT * FROM conversation WHERE id = 1").fetchone()
    names = set(re.findall(r"\*\*(Speaker \d+)\*\*", readable.render(conn, c)))
    app = {f"Speaker {extract.speaker_numbers(conn, 1)[i]}" for i in (1, 3)}
    assert names == app and all(n in client.get("/conversations/1?tx=1").text for n in names)


# ---------- 34: a fuller disk ----------

def test_the_web_apps_health_answer_stays_good_on_a_fuller_disk(env, monkeypatch):  # noqa: F811
    from types import SimpleNamespace
    from scribe_bot.core import health
    client, conn, _ = env
    conn.execute("INSERT OR REPLACE INTO setting (key, value) VALUES ('worker_heartbeat', ?)", (db.now(),))
    monkeypatch.setattr(health.shutil, "disk_usage", lambda p: SimpleNamespace(total=500e9, used=430e9, free=70e9))
    r = client.get("/health")
    assert r.status_code == 200 and '"worker":{"alive":true' in r.text       # what scripts/health_watch.sh looks for


# ---------- 70: the night the clocks go back ----------

@pytest.fixture
def new_york(monkeypatch):
    tzset = getattr(time, "tzset", lambda: None)   # the M14's Python has none; the system looks at TZ itself
    monkeypatch.setenv("TZ", "America/New_York"); tzset()
    yield
    monkeypatch.undo(); tzset()


@pytest.mark.parametrize("first, days", [(datetime(2027, 11, 5, 12, tzinfo=timezone.utc), 4), (datetime(2027, 3, 12, 12, tzinfo=timezone.utc), 4)])
def test_no_nightly_job_runs_twice_or_not_at_all_when_the_clocks_change(conn, new_york, first, days):
    ran = []
    jobs = [scheduler.Schedule("briefing", hour=7, run=lambda m: ran.append(("briefing", at))),
            scheduler.Schedule("backup", hour=2, run=lambda m: ran.append(("backup", at))),
            scheduler.Schedule("half_one", hour=1, minute=30, run=lambda m: ran.append(("half_one", at))),
            scheduler.Schedule("weekly", hour=18, weekday=6, run=lambda m: ran.append(("weekly", at)))]
    for i in range(days * 24 * 6 + 12):
        at = (first + timedelta(minutes=10 * i)).astimezone()                # a fixed offset, as the worker passes it
        scheduler.run_due(conn, jobs, at)
    for name, n in (("briefing", days), ("backup", days), ("half_one", days), ("weekly", 1)):
        got = [t for k, t in ran if k == name]
        assert len(got) == n and len({t.date() for t in got}) == n, (name, got)
    assert [t.hour for k, t in ran if k == "briefing"] == [7] * days


# ---------- 77: renaming ----------

def said(conn, text):
    conn.execute("UPDATE conversation SET summary = ? WHERE id = 1", (text,))


@pytest.mark.parametrize("old, new, before, after", [
    ("Ann Lee", "Mary Ann Lee", "Ann Lee called. Ann agreed.", "Mary Ann Lee called. Mary agreed."),
    ("Will Smith", "Bill Smith", "Will send the deck. Will Smith agreed, and Will said so.", "Will send the deck. Bill Smith agreed, and Bill said so."),
])
def test_renaming_a_person_writes_no_nonsense(env, old, new, before, after):  # noqa: F811
    _, conn, _ = env
    said(conn, before)
    conn.execute("UPDATE person SET name = ? WHERE id = 2", (old,))
    extract.rename_in_text(conn, 2, old, new)
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == after


@pytest.mark.parametrize("name", ["Will Smith", "Will"])
def test_taking_a_name_off_a_voice_leaves_everyday_words_alone(env, name):  # noqa: F811
    _, conn, _ = env
    said(conn, f"Will send the deck. {name} agreed, and Will said so.")
    conn.execute("UPDATE person SET name = ? WHERE id = 2", (name,))
    conn.execute("UPDATE speaker SET person_id = NULL WHERE id = 1")
    extract.unname_in_text(conn, 1, 2)
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == "Will send the deck. Speaker 1 agreed, and Speaker 1 said so."


# ---------- 78, 79, 80: the AI ----------

def test_a_bad_item_twice_in_a_row_keeps_the_rest_of_the_answer(env, monkeypatch):  # noqa: F811
    _, conn, _ = env
    answer = {"summary": "The walrus plan", "decisions": [], "waiting_on": [], "people_facts": [{"fact": "no name", "person": ""}],
              "tasks": [{"title": "Feed the walrus", "owner": "Brian"}, {"title": "No owner", "owner": ""}, {"title": "Word", "owner": "Brian", "confidence": "high"}]}
    call = type("C", (), {"text": json.dumps(answer), "cost_usd": 0.01, "stop_reason": "end", "account_nickname": "a", "model": "m"})()
    monkeypatch.setattr(extract.router, "run", lambda *a, **k: call)
    assert extract.extract_conversation(conn, 1)["status"] == "done"
    assert one(conn, "SELECT summary FROM conversation WHERE id = 1") == "The walrus plan"
    assert one(conn, "SELECT count(*) FROM task WHERE title = 'Feed the walrus'") == 1


def test_an_owner_the_ai_doesnt_know_makes_no_person_and_is_asked_about(env):  # noqa: F811
    _, conn, _ = env
    people = one(conn, "SELECT count(*) FROM person")
    data = prompts.parse_extract(json.dumps({"summary": "s", "decisions": [], "waiting_on": [], "people_facts": [], "tasks": [
        {"title": "Paint it", "owner": "Unknown", "confidence": 0.9}, {"title": "Fix it", "owner": "The team", "confidence": 0.9},
        {"title": "Sweep it", "owner": "Speaker 9", "confidence": 0.9}]}))
    extract._write(conn, 1, data, "a:m")
    assert one(conn, "SELECT count(*) FROM person") == people
    rows = conn.execute("SELECT t.inbox, i.status FROM task t JOIN review_item i ON i.ref_id = t.id AND i.kind = 'inbox' "
                        "WHERE t.title IN ('Paint it', 'Fix it', 'Sweep it')").fetchall()
    assert [tuple(r) for r in rows] == [(1, "open")] * 3


@pytest.mark.parametrize("why", ["offline", "global cap", "almost at the global cap", "account cap", "no account"])
def test_short_names_write_no_blocked_lines_every_half_hour(env, tmp_path, why):  # noqa: F811
    _, conn, cfg = env  # noqa: F811
    conn.execute("UPDATE conversation SET short_title = NULL WHERE id = 1")
    spent = {"global cap": 11, "almost at the global cap": 9.9999, "account cap": 2}.get(why)
    if spent:
        conn.execute("INSERT INTO ledger_entry (time, account_id, provider, model, task, sent_summary, cost_usd) VALUES (?, 1, 'anthropic', 'm', 'extract', 's', ?)",
                     (db.now(), spent - one(conn, "SELECT sum(cost_usd) FROM ledger_entry")))
    if why == "offline":
        conn.execute("INSERT INTO setting (key, value) VALUES ('ai_offline', '1')")
    if why == "account cap":
        conn.execute("UPDATE account SET monthly_cap_usd = 2")
    if why == "no account":
        conn.execute("UPDATE account SET enabled = 0")
    rows = one(conn, "SELECT count(*) FROM ledger_entry")
    for _ in range(3):
        conn.execute("DELETE FROM setting WHERE key = 'short_names_tried'")
        shortnames.maybe_queue(conn)
        queue.run_all(conn, {shortnames.KIND: shortnames.PIPELINE}, tmp_path / "jobs")
    assert one(conn, "SELECT count(*) FROM ledger_entry") == rows and one(conn, "SELECT count(*) FROM job WHERE kind = 'ai_short'") == 0


def test_short_names_are_queued_when_they_may_be_sent(env):  # noqa: F811
    _, conn, _ = env
    conn.execute("UPDATE conversation SET short_title = NULL WHERE id = 1")
    assert shortnames.maybe_queue(conn)
