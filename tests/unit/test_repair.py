"""The one-time repairs for data saved before the 2026-12-22 fixes (scribe_bot/repair.py). Made-up data only."""
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from scribe_bot import repair
from scribe_bot.core import db, settings
from scribe_bot.pipeline import identify

T = "2026-12-01T12:00:00+00:00"


@pytest.fixture
def old(tmp_path, monkeypatch):
    """A data folder with one of everything that went wrong before the fixes."""
    data = tmp_path / "data"
    monkeypatch.setenv("SCRIBE_BOT_DATA", str(data))
    cfg = settings.load()
    assert cfg.data_dir == data
    conn = db.connect(cfg.db_path)
    db.migrate(conn)
    ids = {}

    def rec(name, saved=None, status="done", source="recorder", exists=True, **more):
        f = data / "inbound" / f"{name}.m4a"
        f.parent.mkdir(parents=True, exist_ok=True)
        if exists:
            f.write_bytes(name.encode())
            os.utime(f, ((saved or datetime(2026, 12, 1, 12)).timestamp(),) * 2)
        row = {"source": source, "original_path": str(f), "sha256": hashlib.sha256((name + status).encode()).hexdigest(), "duration_s": 600,
               "received_at": T, "status": status, "title": name, **more}
        return conn.execute(f"INSERT INTO recording ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())).lastrowid

    def talk(title, rid=None, started=T, status="extracted", **more):
        row = {"recording_id": rid, "title": title, "started_at": started, "status": status, "created_at": T, "updated_at": T, "area": "work", **more}
        return conn.execute(f"INSERT INTO conversation ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())).lastrowid

    def task(cid, title, status="open", **more):
        row = {"conversation_id": cid, "title": title, "status": status, "created_at": T, "updated_at": T, "area": "work", **more}
        return conn.execute(f"INSERT INTO task ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())).lastrowid

    # H1: cancelled, waits, on no list
    ids["lost"] = rec("Lost one", status="awaiting_approval")
    # H2: a Firefox note (Ogg called .webm) and a real .webm
    (data / "uploads").mkdir(parents=True)
    (data / "uploads" / "voice-note.webm").write_bytes(b"OggS and the rest")
    (data / "uploads" / "chrome.webm").write_bytes(b"\x1aE\xdf\xa3 and the rest")
    # L2: a memo kept as -05:00
    ids["memo"] = talk("Memo", started="2026-11-10T13:46:47-05:00")
    # L3: no start time, the file knows
    ids["undated"] = talk("Undated", rec("Garden talk", datetime(2026, 11, 3, 15)), started=None)
    # H4: a year early, a week early, right, and one that can't be told (file gone)
    ahead = datetime(2026, 12, 20, 20, 50)
    ids["year"] = talk("Year", rec("Dec 21 at 08_30", ahead), started=datetime(2025, 12, 21, 8, 30).astimezone(timezone.utc).isoformat(timespec="seconds"))
    monday = datetime(2026, 12, 21, 8, 30)     # a Monday where the phone is; saved Sunday evening on this Mac's clock
    ids["week"] = talk("Week", rec("Monday at 08_30", ahead), started=(monday - timedelta(days=7)).astimezone(timezone.utc).isoformat(timespec="seconds"))
    ids["right"] = talk("Right", rec("Nov 30 at 09_00", datetime(2026, 11, 30, 9, 10)), started=datetime(2026, 11, 30, 9).astimezone(timezone.utc).isoformat(timespec="seconds"))
    ids["unsure"] = talk("Unsure", rec("Nov 24 at 09_00", exists=False), started=datetime(2025, 11, 24, 9).astimezone(timezone.utc).isoformat(timespec="seconds"))
    # H3: finished, then added again by a second run; and one that only looks alike
    ids["dup"] = talk("Doubled", summary="s")
    line = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, text) VALUES (?, 0, 0, 1, 'x')", (ids["dup"],)).lastrowid
    task(ids["dup"], "Send the garden plan", "done"); ids["again"] = task(ids["dup"], "Send the garden plan.")
    task(ids["dup"], "Paint the old fence", "dropped", source_segment_id=line); ids["alike"] = task(ids["dup"], "Paint the old garden fence", source_segment_id=line)
    # M1: the AI step failed without a word
    rid = rec("Quiet failure")
    ids["quiet"] = talk("Quiet failure", rid, status="transcribed")
    job = conn.execute("INSERT INTO job (kind, recording_id, status, created_at, updated_at) VALUES ('recording', ?, 'done', ?, ?)", (rid, T, T)).lastrowid
    conn.execute("INSERT INTO stage_run (job_id, stage, status, finished_at, output) VALUES (?, 'ai_extract', 'done', ?, ?)", (job, T, json.dumps({"status": "failed", "error": "no connection"})))
    # M6: two merges of the same talks share a file; the original's tasks went to Trash with it
    a = rec("Part one")
    ids["orig"] = talk("Part one", a, deleted_at=T, summary="s")
    sp = conn.execute("INSERT INTO speaker (conversation_id, cluster, unknown) VALUES (?, 0, 1)", (ids["orig"],)).lastrowid
    seg = conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, 0, 5.25, 6, ?, 'hello')", (ids["orig"], sp)).lastrowid
    task(ids["orig"], "Speaker 1 calls the vet", source_segment_id=seg); task(ids["orig"], "Buy seeds", "done")
    (data / "archive").mkdir()
    shared = data / "archive" / "merged-talks-1-2.m4a"; shared.write_bytes(b"joined")
    for key, off, summary in (("merged", 3.1, None), ("merged2", 0, "s")):
        r = rec(key, source="merge", exists=False, archive_path=str(shared))
        ids[key] = talk(key, r, summary=summary)
        conn.execute("INSERT INTO recording_part (recording_id, source_id, idx, offset_s, duration_s, title, started_at, prev_status) VALUES (?, ?, 0, ?, 10, 'x', ?, 'done')", (r, a, off, T))
        conn.execute("INSERT INTO speaker (conversation_id, cluster) VALUES (?, 0)", (ids[key],))
        s2 = conn.execute("INSERT INTO speaker (conversation_id, cluster) VALUES (?, 1)", (ids[key],)).lastrowid
        conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, 0, ?, 9, ?, 'hello')", (ids[key], 5.25 + off, s2))
    # M2: Alex's voiceprint holds a voice that isn't his
    alex = conn.execute("INSERT INTO person (name, created_at) VALUES ('Alex Example', ?)", (T,)).lastrowid
    ids["alex"] = alex
    conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, confirmed) VALUES (?, 3, ?, 1)", (ids["dup"], alex))
    identify.save_embeddings(cfg, ids["dup"], {3: [1.0, 0.0]})
    conn.execute("INSERT INTO voiceprint (person_id, embedding, sample_count, updated_at) VALUES (?, ?, 2, ?)", (alex, identify.to_blob([0.7071, 0.7071]), T))
    # Q3: a weak voice match nobody confirmed; a corrected name still in the notes; notes under "Speaker 2 (Robin)"
    dana, eli, fay = (conn.execute("INSERT INTO person (name, created_at) VALUES (?, ?)", (n, T)).lastrowid for n in ("Dana Quill", "Eli Moss", "Fay Reed"))
    ids.update(dana=dana, eli=eli, fay=fay)
    ids["weak"] = talk("Seeds with Dana", summary="Dana Quill will bring seeds. Dana likes peas.")
    ids["weak_sp"] = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, match_score) VALUES (?, 0, ?, 0.51)", (ids["weak"], dana)).lastrowid
    conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, match_score) VALUES (?, 1, ?, 0.72)", (ids["weak"], eli))   # strong enough
    ids["weak_task"] = task(ids["weak"], "Bring seeds", owner_person_id=dana)
    ids["fixed"] = talk("Corrected", summary="Fay said the shed is done.")
    sp = conn.execute("INSERT INTO speaker (conversation_id, cluster, person_id, match_score, confirmed) VALUES (?, 0, ?, 0.58, 1)", (ids["fixed"], eli)).lastrowid
    conn.execute("INSERT INTO segment (conversation_id, idx, start_s, end_s, speaker_id, text) VALUES (?, 0, 0, 1, ?, 'The shed is done, Fayette.')", (ids["fixed"], sp))
    conn.execute("INSERT INTO review_item (kind, conversation_id, ref_id, status, payload, created_at) VALUES ('speaker', ?, ?, 'done', ?, ?)",
                 (ids["fixed"], sp, json.dumps({"guess_id": fay, "score": 0.58}), T))
    conn.execute("INSERT INTO person_fact (person_id, person_name, conversation_id, value, created_at) VALUES (?, 'Fay Reed', ?, 'Has a shed.', ?)", (fay, ids["fixed"], T))
    conn.execute("INSERT INTO person_fact (person_name, conversation_id, value, created_at) VALUES ('Speaker 2 (Eli)', ?, 'Grows peas.', ?)", (ids["weak"], T))
    # M7, M8: what a talk deleted for good left behind
    (data / "clips" / "9999").mkdir(parents=True); (data / "clips" / "9999" / "0.m4a").write_bytes(b"voice")
    conn.execute("INSERT INTO notification (channel, title, link, created_at) VALUES ('bot', 'Ready: Zebra', '/conversations/9999', ?)", (T,))
    conn.execute("INSERT INTO setting (key, value) VALUES ('compare:9999', '{}')")
    conn.execute("INSERT INTO job (kind, payload, status, created_at, updated_at) VALUES ('ai_rerun', '{\"conversation_id\": 9999}', 'pending', ?, ?)", (T, T))
    conn.execute("INSERT INTO person (name, created_at) VALUES ('Speaker 2 from Zebra on Oct 3', ?)", (T,))
    conn.execute("INSERT INTO undo_action (label, snapshot, created_at) VALUES ('Edited', ?, ?)", (json.dumps([{"table": "conversation", "id": 9999, "before": {"summary": "Zebra"}}]), T))
    gone = rec("Zebra", audio_deleted_at=T, exists=False)
    conn.execute("INSERT INTO recording_peek (recording_id, text, made_at) VALUES (?, 'Zebra words', ?)", (gone, T))
    (data / "uploads" / "Zebra.txt").write_text("Zebra words")
    yield conn, cfg, ids
    conn.close()


WANT = {"inbox": 1, "firefox_notes": 1, "utc_times": 1, "no_date": 1, "wrong_dates": 2, "merged_audio": 1, "merged_notes": 3, "doubled_tasks": 1,
        "silent_ai": 1, "corrected_names": 1, "unsure_names": 1, "speaker_notes": 1}


def snapshot(cfg):
    conn = sqlite3.connect(cfg.db_path)
    rows = list(conn.iterdump())
    conn.close()
    files = {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for p in cfg.data_dir.rglob("*") if p.is_file() and not p.name.startswith("scribe-bot.db")}
    return rows, files


def test_looking_changes_nothing_and_prints_counts_only(old, capsys):
    conn, cfg, ids = old
    before = snapshot(cfg)
    assert repair.main([]) == 0
    assert snapshot(cfg) == before
    out = capsys.readouterr().out
    assert "nothing was changed" in out
    for word in ("Zebra", "garden", "Garden", "Alex", "vet", "Lost one"):
        assert word not in out
    got = repair.look(cfg)
    assert {k: got[k] for k in WANT} == WANT
    assert got["voices"] == 1 and got["leftovers"] == 8
    assert (got["real_webm"], got["similar_tasks"], got["unsure_dates"], got["wrong_order"]) == (1, 1, 1, 0)


def test_apply_fixes_them_once(old, capsys):
    conn, cfg, ids = old
    one = lambda q, *a: conn.execute(q, a).fetchone()[0]  # noqa: E731
    leftovers = one("SELECT count(*) FROM undo_action")
    assert repair.main(["--apply"]) == 0
    assert len(list(cfg.data_dir.glob("before-repair-*.db"))) == 1                        # the way back
    assert one("SELECT count(*) FROM review_item WHERE kind = 'approval' AND ref_id = ? AND status = 'open'", ids["lost"]) == 1
    assert (cfg.data_dir / "uploads" / "voice-note.ogg").read_bytes().startswith(b"OggS") and (cfg.data_dir / "uploads" / "voice-note.webm").exists()
    start = lambda k: one("SELECT started_at FROM conversation WHERE id = ?", ids[k])  # noqa: E731
    assert start("memo") == "2026-11-10T18:46:47+00:00"
    assert datetime.fromisoformat(start("undated")) == datetime(2026, 11, 3, 14, 50).astimezone()
    for k in ("year", "week"):
        assert datetime.fromisoformat(start(k)) == datetime(2026, 12, 20, 20, 40).astimezone()   # saved 8:50 PM, 10 minutes long
    assert datetime.fromisoformat(start("right")) == datetime(2026, 11, 30, 9).astimezone()
    assert start("unsure").startswith("2025-11-24")
    assert one("SELECT status FROM task WHERE id = ?", ids["again"]) == "dropped" and one("SELECT status FROM task WHERE id = ?", ids["alike"]) == "open"
    assert json.loads(one("SELECT payload FROM review_item WHERE conversation_id = ?", ids["quiet"]))["again"] == f"/conversations/{ids['quiet']}/rerun/confirm"
    tasks = lambda k: {tuple(r) for r in conn.execute("SELECT title, status FROM task WHERE conversation_id = ?", (ids[k],))}  # noqa: E731
    assert tasks("merged") == {("Speaker 2 calls the vet", "open"), ("Buy seeds", "done")}
    assert tasks("merged2") == {("Buy seeds", "done")}                                     # summarized since: only what Brian touched
    assert tasks("orig") == {("Speaker 1 calls the vet", "open"), ("Buy seeds", "done")}    # the original keeps its own
    paths = [r[0] for r in conn.execute("SELECT archive_path FROM recording WHERE source = 'merge'")]
    assert len(set(paths)) == 2 and all(open(p, "rb").read() == b"joined" for p in paths)
    # Q3: the weak name is off (text, task, speaker), the 72% one stays; the corrected name is right everywhere
    assert one("SELECT summary FROM conversation WHERE id = ?", ids["weak"]) == "Speaker 1 will bring seeds. Speaker 1 likes peas."
    assert one("SELECT person_id FROM speaker WHERE id = ?", ids["weak_sp"]) is None
    assert one("SELECT p.stands_for_speaker FROM task t JOIN person p ON p.id = t.owner_person_id WHERE t.id = ?", ids["weak_task"]) == ids["weak_sp"]
    assert one("SELECT count(*) FROM speaker WHERE conversation_id = ? AND person_id = ?", ids["weak"], ids["eli"]) == 1
    assert one("SELECT summary FROM conversation WHERE id = ?", ids["fixed"]) == "Eli said the shed is done."
    assert one("SELECT person_name FROM person_fact WHERE value = 'Has a shed.' AND person_id = ?", ids["eli"]) == "Eli Moss"
    assert one("SELECT person_id FROM person_fact WHERE value = 'Grows peas.'") == ids["eli"]
    # not asked for, so not touched
    assert one("SELECT sample_count FROM voiceprint") == 2 and (cfg.data_dir / "clips" / "9999" / "0.m4a").exists()
    assert one("SELECT count(*) FROM undo_action") == leftovers
    # a second run finds nothing
    again = repair.look(cfg)
    assert {k: again[k] for k in WANT} == dict.fromkeys(WANT, 0)


def test_voices_and_leftovers_only_when_asked(old):
    conn, cfg, ids = old
    assert repair.main(["--apply", "--voices", "--leftovers"]) == 0
    v = conn.execute("SELECT embedding, sample_count FROM voiceprint").fetchone()
    assert identify.from_blob(v["embedding"]) == [1.0, 0.0] and v["sample_count"] == 1
    assert not (cfg.data_dir / "clips" / "9999").exists() and not (cfg.data_dir / "uploads" / "Zebra.txt").exists()
    assert (cfg.data_dir / "clips" / str(ids["dup"]) / "embeddings.json").exists()
    for q in ("SELECT count(*) FROM notification WHERE link = '/conversations/9999'", "SELECT count(*) FROM setting WHERE key = 'compare:9999'",
              "SELECT count(*) FROM job WHERE kind = 'ai_rerun'", "SELECT count(*) FROM person WHERE name LIKE 'Speaker 2 from%'",
              "SELECT count(*) FROM undo_action", "SELECT count(*) FROM recording_peek"):
        assert conn.execute(q).fetchone()[0] == 0, q
    got = repair.look(cfg)
    assert got["voices"] == got["leftovers"] == 0


def test_it_waits_for_a_running_job_and_for_the_deploy(old, capsys):
    conn, cfg, _ = old
    conn.execute("UPDATE job SET status = 'running' WHERE kind = 'recording'")
    before = snapshot(cfg)
    assert repair.main(["--apply"]) == 1 and "being processed" in capsys.readouterr().out
    conn.execute("UPDATE job SET status = 'done' WHERE kind = 'recording'")
    conn.execute("DELETE FROM schema_migrations WHERE version = (SELECT max(version) FROM schema_migrations)")
    assert repair.main(["--apply"]) == 1 and "Deploy the new version first" in capsys.readouterr().out
    assert len(snapshot(cfg)[1]) == len(before[1])
